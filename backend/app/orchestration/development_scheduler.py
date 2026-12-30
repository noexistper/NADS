import asyncio
import hashlib
import json
import logging
import math
import os
import re

from app.database.agent_job_repository import AgentJobRepository
from app.database.development_session_repository import DevelopmentSessionRepository
from app.intelligence.model_allocator import ModelAllocator
from app.intelligence.model_resource_policy import LocalModelResourcePolicy
from app.intelligence.model_registry import model_registry
from app.providers.provider_manager import ProviderManager
from app.security.api_key import get_current_principal_id
from app.orchestration.development_task_executor import MODEL_TASKS
from app.orchestration.repair_diagnostics import analyze_failure, choose_repair_strategy, select_repair_paths
from app.workspaces.context import WorkspaceContextRetriever
from app.workspaces.service import WorkspaceNotFoundError, WorkspaceService
from app.workspaces.test_runner import TestRunnerUnavailable, WorkspaceTestRunner


logger = logging.getLogger(__name__)
MAX_ADDITIONAL_REPAIR_CYCLES = 2


def _coding_probe_passed(response: str) -> bool:
    """Accept harmless Markdown/formatting around the exact probe function."""
    code = response.strip()
    if code.startswith("```"):
        code = re.sub(r"^```(?:python)?\s*|\s*```$", "", code, flags=re.IGNORECASE).strip()
    return bool(re.search(
        r"def\s+nads_coding_probe\s*\(\s*value\s*:\s*int\s*\)\s*->\s*int\s*:\s*"
        r"return\s+value\s*\+\s*1\b",
        code,
        re.DOTALL,
    ))


def _focused_repair_targets(source_paths: list[str], test_paths: list[str], diagnostic: str) -> list[str]:
    """Keep assertion failures on implementation code; isolate known parse errors to one test file."""
    generated_test_defect = (
        ("SyntaxError" in diagnostic and any(path.casefold() in diagnostic.casefold() for path in test_paths))
        or
        ("SyntaxError:" in diagnostic and "already been declared" in diagnostic)
        or ("requested module" in diagnostic and "export named" in diagnostic)
        or ("does not provide an export named" in diagnostic)
        or ("ok.rejects" in diagnostic and "createTask" in diagnostic)
        or ("ReferenceError" in diagnostic and "require is not defined" in diagnostic)
        or ("ReferenceError" in diagnostic and re.search(
            r"\b(?:beforeAll|afterAll|before|after|beforeEach|afterEach|suite|test|it|describe|setup|teardown) is not defined", diagnostic,
        ))
        # A generated test using another runtime's test API is a harness defect,
        # not evidence that the application implementation should change.
        or ("ReferenceError" in diagnostic and re.search(
            r"\bDeno(?:\.test)? is not defined", diagnostic,
        ))
        or ("ReferenceError" in diagnostic and re.search(
            r"\b(?:__dirname|__filename) is not defined", diagnostic,
        ))
        or ("ERR_MODULE_NOT_FOUND" in diagnostic and ".test.ts" in diagnostic and ".js" in diagnostic)
    )
    if generated_test_defect:
        affected = [path for path in test_paths
                    if path.casefold().startswith("tests/") and path.casefold() in diagnostic.casefold()]
        if affected:
            return affected[:2]
    return list(source_paths)


def _failed_isolated_test_diagnostics(tasks: list[dict], limit: int = 2600) -> str:
    """Return the latest failed test run, excluding stale failures from earlier repairs."""
    for task in reversed(tasks):
        if task.get("task_type") != "isolated_test" or task.get("status") != "completed":
            continue
        result = task.get("result") or {}
        test_result = result.get("initial_test") or {}
        if test_result.get("status") != "failed":
            continue
        output = str(test_result.get("output", "")).strip()
        if output:
            return f"[{task.get('task_id', 'isolated_test')}]\n{output[-limit:]}"
    return ""


class DevelopmentTaskScheduler:
    """Queue one dependency-ready, explicitly configured workspace task at a time."""

    def __init__(
        self,
        sessions: DevelopmentSessionRepository,
        jobs: AgentJobRepository,
        workspace_service: WorkspaceService,
        providers: ProviderManager,
        allocator: ModelAllocator,
        test_runner: WorkspaceTestRunner,
        resource_policy: LocalModelResourcePolicy | None = None,
    ):
        self.sessions = sessions
        self.jobs = jobs
        self.workspaces = workspace_service
        self.providers = providers
        self.allocator = allocator
        self.test_runner = test_runner
        self.resource_policy = resource_policy or LocalModelResourcePolicy()
        self.context_retriever = WorkspaceContextRetriever(max_files=3, max_file_chars=600)
        self._coding_probe_verified: set[str] = set()
        # Keep local inference single-flight until resource admission has
        # accumulated production history and concurrency-specific validation.
        self.max_local_concurrency = 1
        self._schedule_lock = asyncio.Lock()

    def _is_local_inference_job(self, payload: dict) -> bool:
        provider_names = set()
        if payload.get("job_type") == "workspace_repair":
            provider_name = (payload.get("request") or {}).get("provider")
        elif payload.get("job_type") == "workspace_development_task":
            provider_name = (payload.get("allocation") or {}).get("provider")
        else:
            provider_name = None
        if isinstance(provider_name, str):
            provider_names.add(provider_name)
        agents = payload.get("agents") or []
        provider_names.update(item.get("provider") for item in agents
                              if isinstance(item, dict) and isinstance(item.get("provider"), str))
        for key in ("provider", "synthesizer_provider"):
            if isinstance(payload.get(key), str):
                provider_names.add(payload[key])
        return any(
            (adapter := self.providers.get_provider(name)) is not None
            and getattr(adapter, "execution_scope", "external") == "local"
            for name in provider_names
        )

    @staticmethod
    def _session_token_usage(session: dict) -> int:
        def tokens(usage: dict) -> int:
            reported = usage.get("total_tokens")
            if reported is None:
                reported = (usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0)
            return int(reported + (usage.get("estimated_tokens_reserved") or 0))

        task_usage = sum(
            tokens((task.get("result") or {}).get("usage") or {})
            for task in session.get("tasks", [])
        )
        first_execution = next((task.get("execution") or {} for task in session.get("tasks", [])
                                if task.get("execution")), {})
        planner = (first_execution.get("budgets") or {}).get("planning_usage") or {}
        planner_tokens = tokens(planner)
        return int(task_usage + planner_tokens)

    async def schedule_next(self) -> bool:
        async with self._schedule_lock:
            active_local = sum(self._is_local_inference_job(item) for item in self.jobs.active_payloads())
            if active_local >= self.max_local_concurrency:
                return False
            for session in self.sessions.list_active():
                if any(task.get("status") in {"queued", "running", "review_required"} for task in session["tasks"]):
                    continue
                if self.sessions.append_repair_cycle(session["session_id"], MAX_ADDITIONAL_REPAIR_CYCLES):
                    session = self.sessions.get(session["session_id"]) or session
                self._complete_redundant_file_tasks(session)
                session = self.sessions.get(session["session_id"]) or session
                completed = {task["task_id"] for task in session["tasks"] if task.get("status") == "completed"}
                task = next((
                    item for item in session["tasks"]
                    if item.get("execution")
                    and item.get("status") in {"pending", "failed", "interrupted"}
                    and item.get("attempts", 0) < item.get("max_attempts", 2)
                    and set(item.get("depends_on", [])) <= completed
                ), None)
                if task is None:
                    continue
                if await self._queue_task(session, task):
                    return True
            return False

    def _complete_redundant_file_tasks(self, session: dict) -> None:
        """Skip overlapping file tasks only when current bytes match completed approved output."""
        file_types = {"file_generation", "implementation", "documentation", "delivery"}
        completed_hashes = {}
        for producer in session.get("tasks", []):
            if producer.get("status") != "completed" or producer.get("task_type") not in file_types:
                continue
            result = producer.get("result") or {}
            for item in result.get("unchanged_files", []):
                if isinstance(item, dict) and item.get("path") and item.get("content_sha256"):
                    completed_hashes[item["path"].casefold()] = item
            for proposal in result.get("proposals", []):
                proposal_id = proposal.get("proposal_id") if isinstance(proposal, dict) else None
                if not proposal_id:
                    continue
                try:
                    saved = self.workspaces.get_file_change_proposal(session["workspace_id"], proposal_id)
                except (WorkspaceNotFoundError, ValueError, KeyError):
                    continue
                if saved.get("status") == "applied" and saved.get("path") and saved.get("content_sha256"):
                    completed_hashes[saved["path"].casefold()] = {
                        "path": saved["path"], "content_sha256": saved["content_sha256"],
                    }
        if not completed_hashes:
            return
        for task in session.get("tasks", []):
            if (task.get("task_type") not in file_types or task.get("status") not in
                    {"pending", "failed", "interrupted", "blocked"}):
                continue
            targets = task.get("target_paths", [])
            if not targets or len(targets) > 10:
                continue
            unchanged = []
            for path in targets:
                evidence = completed_hashes.get(path.casefold())
                if evidence is None:
                    break
                try:
                    current = self.workspaces.read_file(session["workspace_id"], path)
                except (WorkspaceNotFoundError, ValueError):
                    break
                if current["sha256"] != evidence["content_sha256"]:
                    break
                unchanged.append({"path": path, "content_sha256": current["sha256"]})
            if len(unchanged) == len(targets):
                self.sessions.complete_redundant_file_task(session["session_id"], task["task_id"], unchanged)

    async def _queue_task(self, session: dict, task: dict) -> bool:
        workspace_id = session["workspace_id"]
        execution = task["execution"]
        task_type = task.get("task_type", "debug_repair")
        if task_type not in MODEL_TASKS | {"dependency_inspection", "isolated_test", "debug_repair", "requirement_validation", "delivery"}:
            self.sessions.note_task_blocker(session["session_id"], task["task_id"], "Unsupported task type.")
            return False
        needs_snapshot = task_type in {"isolated_test", "debug_repair"}
        language = execution.get("language", "python")
        snapshot = b"{}"
        if needs_snapshot:
            try:
                self.test_runner.settings() if language == "python" else self.test_runner.settings(language)
                snapshot = self.test_runner.snapshot(
                    self.workspaces, workspace_id, execution["test_paths"],
                ) if language == "python" else self.test_runner.snapshot(
                    self.workspaces, workspace_id, execution["test_paths"], language,
                )
            except (TestRunnerUnavailable, ValueError, OSError) as error:
                self.sessions.note_task_blocker(session["session_id"], task["task_id"], str(error))
                return False
        try:
            context_budget = int(os.getenv("NADS_OLLAMA_NUM_CTX", "4096"))
        except ValueError:
            context_budget = 4096
        context_summary = next((
            item.get("message", "") for item in reversed(session.get("logs", []))
            if item.get("event") == "context_summary_saved"
        ), "")
        task_description = f"{task['title']}\n{task.get('description', '')}".strip()
        retrieved = {"files": [], "characters": 0}
        if task_type in MODEL_TASKS - {"debug_repair"}:
            retrieved = self.context_retriever.retrieve(
                self.workspaces, workspace_id, task_description,
                set(execution.get("test_paths", [])) | set(execution.get("source_paths", []))
                | set(task.get("target_paths", [])), 1600,
            )
        summary_context = context_summary[:500] if task_type == "debug_repair" else context_summary[:1200]
        target_chars = 0
        for path in task.get("target_paths", []):
            try:
                target_chars += len(self.workspaces.read_file(workspace_id, path)["content"])
            except WorkspaceNotFoundError:
                continue
        repair_source_chars = 0
        if task_type == "debug_repair":
            for path in execution.get("source_paths", []):
                try:
                    repair_source_chars += len(self.workspaces.read_file(workspace_id, path)["content"])
                except WorkspaceNotFoundError:
                    continue
        prompt_chars = (
            (min(repair_source_chars, 5600) + 4000 if task_type == "debug_repair" else len(snapshot))
            + len(summary_context) + retrieved["characters"]
            + (0 if task_type == "debug_repair" else target_chars)
            + len(task_description) + len(session["objective"])
            + sum(len(item) for item in session.get("requirements", []))
        )
        # JSON/code snapshots commonly average close to four characters per
        # token. Reserve 400 tokens for instructions and output framing; the
        # previous 3.5 ratio plus 700-token envelope rejected valid 4k prompts.
        estimated_context = math.ceil(prompt_chars / 4) + 400
        budgets = dict(execution.get("budgets") or {})
        provider_policy = budgets.get("provider_policy", "local_only")
        if provider_policy not in {"local_only", "authorized_provider"}:
            self.sessions.note_task_blocker(session["session_id"], task["task_id"],
                "Session provider policy is invalid; no model call was started.")
            return False
        paid_execution_authorized = bool(execution.get("paid_execution_authorized"))
        if provider_policy == "authorized_provider" and not paid_execution_authorized:
            self.sessions.note_task_blocker(session["session_id"], task["task_id"],
                "Hosted provider execution lacks explicit session authorization.")
            return False
        project_limit = budgets.get("project_token_limit")
        project_used = self._session_token_usage(session)
        remaining = None if project_limit is None else max(0, int(project_limit) - project_used)
        task_limit = budgets.get("task_token_limit")
        if remaining is not None:
            task_limit = remaining if task_limit is None else min(int(task_limit), remaining)
        if task_type in MODEL_TASKS and task_limit is not None and int(task_limit) < estimated_context + 128:
            self.sessions.note_task_blocker(
                session["session_id"], task["task_id"],
                "Token budget is insufficient for the estimated task context; scheduling will retry only if the project budget changes.",
            )
            return False
        budgets["task_token_limit"] = int(task_limit) if task_type in MODEL_TASKS and task_limit is not None else None
        allocation = {"provider": "local", "model_id": None, "confirmed_coding": False}
        repair_history = list(task.get("repair_history", [])) if task_type == "debug_repair" else []
        benchmark_category = (
            "reasoning" if task_type in {"requirements_analysis", "architecture", "debug_repair", "requirement_validation", "delivery"}
            else "summarisation" if task_type == "documentation"
            else "coding"
        )
        model_reassignment = None
        repair_escalation = None
        if task_type in MODEL_TASKS:
            last_repair = repair_history[-1] if repair_history else {}
            model_attempts = list(task.get("model_attempt_history", []))
            last_model_attempt = model_attempts[-1] if model_attempts else {}
            failed_repair_models = list(dict.fromkeys(
                repair.get("model_id")
                for repair in repair_history
                if task_type == "debug_repair"
                and repair.get("stage") == "diagnosed"
                and repair.get("repair_outcome") in {"proposed", "unchanged", "failed"}
                and isinstance(repair.get("model_id"), str) and repair["model_id"]
            ))
            previous_model_id = (
                last_model_attempt.get("model_id")
                if last_model_attempt.get("status") in {"failed", "interrupted"}
                else last_repair.get("model_id")
                if task_type == "debug_repair" and last_repair.get("model_id") in failed_repair_models
                else None
            )
            def category_for(task_kind: str) -> str:
                if task_kind in {
                    "requirements_analysis", "architecture", "debug_repair",
                    "requirement_validation", "delivery",
                }:
                    return "reasoning"
                if task_kind == "documentation":
                    return "summarisation"
                return "coding"

            category_failed_models = list(dict.fromkeys(
                attempt.get("model_id")
                for related in session.get("tasks", [])
                if category_for(related.get("task_type", "")) == benchmark_category
                for attempt in related.get("model_attempt_history", [])
                if isinstance(attempt, dict)
                and attempt.get("status") in {"failed", "interrupted"}
                and isinstance(attempt.get("model_id"), str) and attempt["model_id"]
            ))
            excluded_models = list(dict.fromkeys([
                *category_failed_models, *failed_repair_models,
                *([previous_model_id] if previous_model_id else []),
            ]))
            if excluded_models:
                allocated = await self._allocate_coding_model(
                    estimated_context, excluded_models, session.get("project_id"),
                    benchmark_category=benchmark_category,
                    provider_policy=provider_policy,
                    paid_execution_authorized=paid_execution_authorized,
                )
                if allocated.get("status") == "allocated":
                    model_reassignment = {
                        "status": "alternate_model_selected",
                        "from_model": previous_model_id or excluded_models[-1],
                        "reason": "A prior bounded attempt or verified repair in this session failed for the same task category; the next eligible model is selected from measured evidence and resource policy.",
                    }
                else:
                    model_reassignment = {
                        "status": "all_eligible_models_failed_for_task_category",
                        "from_model": previous_model_id or excluded_models[-1],
                        "reason": "Every currently eligible model already failed this task category in the current session; no unsuccessful model is retried.",
                    }
                    self.sessions.note_task_blocker(
                        session["session_id"], task["task_id"],
                        "All eligible models already failed this task category in the current session; no model was repeated.",
                    )
                    return False
            else:
                allocated = await self._allocate_coding_model(
                    estimated_context, project_id=session.get("project_id"),
                    benchmark_category=benchmark_category,
                    provider_policy=provider_policy,
                    paid_execution_authorized=paid_execution_authorized,
                )
            if task_type == "debug_repair" and model_reassignment:
                repair_escalation = model_reassignment
            selected = allocated.get("selected_model")
            if allocated.get("status") != "allocated" or selected is None:
                if allocated.get("status") in {"manual_selection_required", "selection_confirmation_required"}:
                    self.sessions.note_task_blocker(
                        session["session_id"], task["task_id"],
                        "Saved model-selection policy requires a model choice or confirmation before autonomous inference.",
                    )
                    return False
                if allocated.get("resource_blocked"):
                    self.sessions.note_task_blocker(
                        session["session_id"], task["task_id"],
                        "Task is waiting for sufficient local RAM/VRAM or lower CPU load; scheduling will retry automatically.",
                    )
                    return False
                self.sessions.note_task_blocker(session["session_id"], task["task_id"],
                    "No available model has confirmed coding capability and sufficient context.")
                return False
            selected_context = selected.get("context_length")
            if not isinstance(selected_context, int) or selected_context < estimated_context:
                self.sessions.note_task_blocker(
                    session["session_id"], task["task_id"],
                    "Selected model context metadata is missing or below the measured task requirement.",
                )
                return False
            selected_adapter = self.providers.get_provider(selected.get("provider"))
            if selected_adapter is not None and getattr(selected_adapter, "execution_scope", "external") == "local" \
                    and estimated_context > context_budget:
                self.sessions.note_task_blocker(
                    session["session_id"], task["task_id"],
                    f"Task snapshot needs about {estimated_context} context tokens; configured local budget is {context_budget}.",
                )
                return False
            # Do not poll the provider on every resource-blocked scheduler
            # retry. Admission is checked first; availability is needed only
            # after a model is otherwise eligible to run.
            provider_name = selected.get("provider")
            provider = self.providers.get_provider(provider_name) if isinstance(provider_name, str) else None
            health = await self.providers.check_provider(provider_name) if provider is not None else None
            if provider is None or not health or not health.get("available"):
                self.sessions.note_task_blocker(session["session_id"], task["task_id"], "Selected local provider is unavailable.")
                return False
            allocation = {
                "provider": provider_name, "model_id": selected["model_id"],
                "context_length": selected.get("context_length"), "estimated_context": estimated_context,
                "confirmed_coding": True, "candidate_count": allocated.get("candidate_count", 0),
                "role": task.get("agent_role", "developer"), "resource": allocated.get("resource"),
                "runtime": execution.get("language", "python"),
            }
        dependency_id = execution.get("dependency_environment_id")
        if task_type == "debug_repair":
            task_instructions = task_description[:400]
            if summary_context:
                task_instructions += f"\n\nProject handover summary:\n{summary_context[:500]}"
            repair_targets = list(execution.get("source_paths", []))
            diagnostic = ""
            failure_analysis = {}
            repair_history = list(task.get("repair_history", []))
            repair_strategy = "minimal_behavior_preserving_patch"
            repair_scope = "repair implementation only"
            request = {
                "paths": execution["test_paths"], "path": execution["source_paths"][0],
                "paths_to_repair": repair_targets, "provider": allocation["provider"],
                "model": allocation["model_id"], "max_attempts": 2,
                "token_budget": budgets.get("task_token_limit"),
            }
            if session.get("project_id"):
                request["project_id"] = session["project_id"]
            if dependency_id:
                request["dependency_environment_id"] = dependency_id
            if language != "python":
                diagnostic = _failed_isolated_test_diagnostics(session.get("tasks", []))
                if diagnostic:
                    failure_analysis = analyze_failure(
                        language, diagnostic,
                        list(dict.fromkeys(execution.get("source_paths", []) + execution.get("test_paths", []))),
                    )
                    repair_strategy = choose_repair_strategy(repair_history, failure_analysis)
                    # A compiler-reported syntax error in a generated test must
                    # target that test file; behavioral assertions remain on source.
                    syntax_error = (
                        failure_analysis.get("category") == "syntax"
                        and any(item.get("path") in execution.get("test_paths", [])
                                for item in failure_analysis.get("locations", []))
                    )
                    export_mismatch = ("requested module" in diagnostic and "export named" in diagnostic) or (
                        "does not provide an export named" in diagnostic
                    )
                    sync_rejection_mismatch = "ok.rejects" in diagnostic and "createTask" in diagnostic
                    esm_require_mismatch = "ReferenceError" in diagnostic and "require is not defined" in diagnostic
                    esm_path_mismatch = "ReferenceError" in diagnostic and bool(
                        re.search(r"\b(?:__dirname|__filename) is not defined", diagnostic)
                    )
                    missing_node_hook = bool(
                        "ReferenceError" in diagnostic
                        and re.search(
                            r"\b(?:beforeAll|afterAll|before|after|beforeEach|afterEach|suite|test|it|describe|setup|teardown|Deno(?:\.test)?) is not defined",
                            diagnostic,
                        )
                    )
                    typescript_extension_mismatch = (
                        "ERR_MODULE_NOT_FOUND" in diagnostic and ".test.ts" in diagnostic and ".js" in diagnostic
                    )
                    if (syntax_error or export_mismatch or sync_rejection_mismatch or esm_require_mismatch
                            or esm_path_mismatch or missing_node_hook or typescript_extension_mismatch):
                        repair_targets = _focused_repair_targets(
                            execution.get("source_paths", []), execution.get("test_paths", []), diagnostic,
                        )
                        if repair_targets and repair_targets != execution.get("source_paths", []):
                            request["path"] = repair_targets[0]
                            request["paths_to_repair"] = repair_targets
                            if syntax_error:
                                task_instructions += (
                                    "\nThis is a generated test syntax error. Fix only the reported syntax issue; "
                                    "preserve every assertion and requirement check."
                                )
                                repair_scope = "fix the reported test syntax issue; preserve its assertions"
                            elif export_mismatch:
                                task_instructions += (
                                    "\nThe generated test imports names the implementation does not export. "
                                    "Inspect the source's actual module/export style and align the entire test file "
                                    "to that existing public API. If the source is CommonJS, use require-based "
                                    "imports consistently (including node:test hooks); do not assume named ES "
                                    "module exports or convert the implementation. Retain every assertion."
                                )
                                repair_scope = "align test module syntax to existing source exports while retaining assertions"
                            elif sync_rejection_mismatch:
                                task_instructions += (
                                    "\nThe generated test applies an asynchronous rejection assertion to a "
                                    "synchronous function. Check the same error with a synchronous assertion "
                                    "and preserve all requirement checks."
                                )
                                repair_scope = "correct the sync/async assertion mismatch without weakening checks"
                            elif esm_require_mismatch:
                                task_instructions += (
                                    "\nThe generated test uses CommonJS require in an ES module. Use the "
                                    "matching Node.js module syntax consistently across the entire test file: "
                                    "convert all require calls to imports if retaining ES module mode, or remove "
                                    "ES module syntax and use require consistently if retaining CommonJS. Do not "
                                    "rename files or change package module mode. Preserve all assertions and "
                                    "use only built-in modules."
                                )
                                repair_scope = "correct the module import without weakening test assertions"
                            elif esm_path_mismatch:
                                task_instructions += (
                                    "\nThis ES module test uses CommonJS-only __dirname or __filename. Keep its "
                                    "current ES module mode and resolve paths from import.meta.url with Node's "
                                    "fileURLToPath or URL APIs. Preserve all test behavior; do not rename files "
                                    "or change package mode."
                                )
                                repair_scope = "correct ESM-relative path construction while preserving all assertions"
                            elif missing_node_hook:
                                task_instructions += (
                                    "\nThe generated test uses a test-runner global that Node does not provide "
                                    "automatically. Use only the built-in node:test API; replace Mocha-style "
                                    "suite/setup/teardown globals with imported describe/before/after equivalents "
                                    "where needed, and map beforeAll/afterAll to node:test before/after. "
                                    "Preserve each file's current CommonJS or ES module style: for CommonJS, "
                                    "load node:test with require(); for ES modules, use import syntax consistently. "
                                    "Do not mix module syntaxes, rename files, change package.json module mode, "
                                    "or alter application code to compensate for test-runner globals. "
                                    "Preserve every test and assertion; do not add dependencies."
                                )
                                repair_scope = "adapt only test-runner scaffolding to node:test; preserve assertions"
                            else:
                                task_instructions += (
                                    "\nThis TypeScript test imports a JavaScript extension that does not exist. "
                                    "Use the matching local .ts module path supported by Node type stripping; "
                                    "preserve all test assertions."
                                )
                                repair_scope = "correct the TypeScript module extension and preserve assertions"
                    else:
                        repair_targets = select_repair_paths(
                            execution.get("source_paths", []), execution.get("test_paths", []), failure_analysis,
                        )
                    prior_outcomes = [str(item.get("repair_outcome", "")) for item in repair_history[-3:]]
                    if repair_history:
                        task_instructions += (
                            f"\nRepair strategy: {repair_strategy}. Previous bounded repair outcomes: "
                            f"{prior_outcomes}. Do not repeat an unchanged patch. Inspect the reported compiler/test "
                            "locations and trace the affected public API through the supplied source and test context."
                        )
                    task_instructions += (
                        f"\n\nIsolated test failure output (untrusted diagnostic data; {repair_scope}; "
                        f"category={failure_analysis.get('category', 'unknown')}; "
                        f"fingerprint={failure_analysis.get('fingerprint', '')}):\n"
                        + diagnostic[-1700:]
                    )
                    if repair_targets:
                        request["path"] = repair_targets[0]
                        request["paths_to_repair"] = repair_targets
        else:
            task_instructions = task_description[:700]
            if context_summary:
                task_instructions += f"\n\nProject handover summary:\n{context_summary[:900]}"
            if retrieved["files"]:
                excerpts = "\n\n".join(
                    f"[{item['path']} sha256={item['sha256']}]\n{item['excerpt']}"
                    for item in retrieved["files"]
                )
                task_instructions += f"\n\nRelevant workspace context:\n{excerpts}"
            request = {}
        worker_task = dict(task)
        if task_type == "debug_repair":
            # Keep test and manifest snapshots immutable during automatic
            # repair. A debugger may propose source changes using the failed
            # test output, but changing the test oracle requires a separate
            # implementation/review task.
            worker_task["target_paths"] = list(request.get("paths_to_repair", []))
        payload = {
            "job_type": "workspace_repair" if task_type == "debug_repair" and language == "python" else "workspace_development_task",
            "task": f"{task['task_id']}: {task_description}"[:500],
            "workspace_id": workspace_id,
            "request": request,
            "snapshot": json.loads(snapshot) if language == "python" else None,
            "snapshot_sha256": hashlib.sha256(snapshot).hexdigest() if needs_snapshot and language != "python" else None,
            "session_id": session["session_id"],
            "session_task_id": task["task_id"],
            "task_type": task_type,
            "session_task": worker_task,
            "session_task_instructions": task_instructions[:3000],
            "execution": execution,
            "objective": session["objective"],
            "requirements": session["requirements"],
            "context": retrieved["files"],
            "session_context_summary": summary_context,
            "allocation": allocation,
            "budgets": budgets,
            "paid_execution_authorized": paid_execution_authorized,
            "budget_user_id": session.get("owner_id"),
            "project_id": session.get("project_id"),
        }
        if model_reassignment:
            payload["model_reassignment"] = model_reassignment
        if task_type == "debug_repair":
            payload.update({
                "diagnostic_analysis": failure_analysis,
                "repair_history": repair_history,
                "repair_strategy": repair_strategy,
                "repair_escalation": repair_escalation,
                "repair_context_paths": list(dict.fromkeys(
                    execution.get("source_paths", []) + execution.get("test_paths", [])
                ))[:8],
                "repair_inference_model": allocation.get("model_id"),
            })
        queued = self.jobs.enqueue(payload)
        if not self.sessions.queue_task(session["session_id"], task["task_id"], queued["job_id"]):
            self.jobs.cancel(queued["job_id"])
            return False
        return True

    async def _allocate_coding_model(
        self, estimated_context: int, excluded_model_ids: list[str] | None = None,
        project_id: str | None = None,
        benchmark_category: str | None = None,
        provider_policy: str = "local_only",
        paid_execution_authorized: bool = False,
    ) -> dict:
        try:
            owner_id = get_current_principal_id()
            selection_policy = (
                self.allocator.selection_policy_repository.get_policy(owner_id, project_id=project_id)
                if project_id is not None else self.allocator.selection_policy_repository.get_policy(owner_id)
            )
        except Exception:
            return {"status": "selection_policy_unknown", "selected_model": None}
        selection_mode = selection_policy.get("selection_mode", "authorized_auto")
        if selection_mode != "authorized_auto":
            return {"status": "selection_confirmation_required", "selected_model": None,
                    "saved_selection_mode": selection_mode}
        execution_scope = "external" if provider_policy == "authorized_provider" else "local"
        if execution_scope == "external" and not paid_execution_authorized:
            return {"status": "authorization_required", "selected_model": None}
        resource_policy = self.resource_policy if execution_scope == "local" else None
        allocated = self.allocator.allocate(
            required_capabilities=["coding"], min_context_length=estimated_context,
            excluded_model_ids=excluded_model_ids, resource_policy=resource_policy,
            require_execution_adapter=True, execution_scope=execution_scope, required_operation="generation",
            project_id=project_id, benchmark_category=benchmark_category,
        )
        if allocated.get("status") == "allocated":
            return allocated
        candidates = sorted(
            (item for item in model_registry.list_all()
             if item.status.value in {"available", "deployed"}
             and (adapter := self.providers.get_provider(item.provider)) is not None
             and getattr(adapter, "execution_scope", "external") == execution_scope
             and ((item.metadata.context_length or 0) >= estimated_context
                  or execution_scope == "external" and item.metadata.context_length is None)
             and item.model_id not in set(excluded_model_ids or [])
             and item.model_id not in set(selection_policy.get("excluded_model_ids", []))
             and (not selection_policy.get("pinned_model_ids")
                  or item.model_id in set(selection_policy["pinned_model_ids"]))
             and (not selection_policy.get("allowed_provider_names")
                  or item.provider.casefold() in {name.casefold() for name in selection_policy["allowed_provider_names"]})
             and (not selection_policy.get("local_only") or getattr(adapter, "execution_scope", "external") == "local")
             and item.model_id not in self._coding_probe_verified),
            key=lambda item: (item.metadata.context_length or 0, item.model_id),
            reverse=True,
        )
        resource_state = self.resource_policy.sampler() if execution_scope == "local" else None
        viable = []
        resource_rejections = []
        for candidate in candidates:
            assessment = (self.resource_policy.evaluate(candidate, estimated_context, resource_state)
                          if execution_scope == "local" else {"eligible": True, "reasons": []})
            if assessment["eligible"]:
                viable.append(candidate)
            else:
                resource_rejections.extend(assessment["reasons"])
        candidates = viable
        if not candidates and resource_rejections:
            return {"status": "no_suitable_model", "selected_model": None,
                    "candidate_count": 0, "resource_blocked": True,
                    "resource_reasons": sorted(set(resource_rejections))}
        for candidate in candidates:
            try:
                probe = await self.providers.generate(
                    provider_name=candidate.provider, model=candidate.model_id,
                    prompt="Write exactly one Python function: def nads_coding_probe(value: int) -> int: return value + 1",
                    instructions="Return only the requested Python function. Do not include Markdown or explanation.",
                    max_output_tokens=64, record_history=False,
                    paid_execution_authorized=paid_execution_authorized,
                    budget_scope_id=project_id,
                )
            except (ValueError, OSError):
                continue
            if not probe.success or not _coding_probe_passed(probe.response):
                # Do not cache a failed confirmation: transient or harmless
                # formatting differences must not permanently exclude a model
                # from this scheduler instance.
                continue
            self._coding_probe_verified.add(candidate.model_id)
            verified_metadata = candidate.metadata
            if execution_scope == "external" and verified_metadata.context_length is None:
                # Unknown hosted context is not treated as unlimited. The live
                # probe proves only this request size; later larger prompts are
                # independently filtered against their measured requirement.
                verified_metadata = verified_metadata.model_copy(update={"context_length": estimated_context})
            verified = candidate.model_copy(update={
                "capabilities": candidate.capabilities.model_copy(update={"coding": True}),
                "capability_evidence": {**candidate.capability_evidence, "coding": "verified"},
                "metadata": verified_metadata,
            })
            model_registry.register(verified)
            allocated = self.allocator.allocate(
                required_capabilities=["coding"], min_context_length=estimated_context,
                preferred_model_id=candidate.model_id, resource_policy=resource_policy,
                require_execution_adapter=True, execution_scope=execution_scope, required_operation="generation",
                project_id=project_id, benchmark_category=benchmark_category,
            )
            if allocated.get("status") == "allocated":
                return allocated
        return allocated


