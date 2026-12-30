import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.database.agent_job_repository import AgentJobRepository
from app.database.development_session_repository import DevelopmentSessionRepository
from app.orchestration.collaboration_engine import CollaborationEngine
from app.security.api_key import bind_principal_id, reset_principal_id


logger = logging.getLogger(__name__)


class AgentJobWorker:
    """Process queued collaboration and workspace-repair jobs without retries."""

    def __init__(
        self,
        repository: AgentJobRepository,
        engine: CollaborationEngine,
        timeout_seconds: int = 900,
        workspace_repair_handler: Callable[[dict], Awaitable[dict]] | None = None,
        development_session_repository: DevelopmentSessionRepository | None = None,
        development_scheduler=None,
        workspace_task_handler: Callable[[dict], Awaitable[dict]] | None = None,
        artifact_pipeline_handler: Callable[[dict], Awaitable[dict]] | None = None,
    ):
        self.repository = repository
        self.engine = engine
        self.timeout_seconds = timeout_seconds
        self.workspace_repair_handler = workspace_repair_handler
        self.development_sessions = development_session_repository
        self.development_scheduler = development_scheduler
        self.workspace_task_handler = workspace_task_handler
        self.artifact_pipeline_handler = artifact_pipeline_handler
        self._running_tasks: dict[str, asyncio.Task] = {}
        self._cancel_reasons: dict[str, str] = {}

    async def cancel_session_task(self, job_id: str, action: str) -> bool:
        if action not in {"pause", "cancel"}:
            raise ValueError("Running session jobs can only be paused or cancelled.")
        task = self._running_tasks.get(job_id)
        if task is None or task.done():
            return False
        self._cancel_reasons[job_id] = action
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return True

    async def control_running_job(self, job_id: str, action: str) -> bool:
        """Pause or cancel an active durable job at its async task boundary."""
        if action not in {"pause", "cancel"}:
            raise ValueError("Running jobs can only be paused or cancelled.")
        task = self._running_tasks.get(job_id)
        if task is None or task.done():
            return False
        self._cancel_reasons[job_id] = action
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return True

    async def run_next(self) -> bool:
        for expired_id, expired_payload in self.repository.recover_expired():
            if self.development_sessions is not None and expired_payload.get("session_id"):
                self.development_sessions.finish_task(
                    expired_payload["session_id"],
                    expired_payload["session_task_id"],
                    expired_id,
                    "interrupted",
                    error="The application stopped while this task was running.",
                )
        job = self.repository.claim_next(self.timeout_seconds + 60)
        if job is None:
            return False

        job_id, payload = job
        payload.pop("priority", None)
        payload.pop("priority_history", None)
        budgets = payload.get("budgets") or {}
        try:
            job_timeout = max(1, min(self.timeout_seconds, int(budgets.get("execution_timeout_seconds", self.timeout_seconds))))
        except (TypeError, ValueError):
            job_timeout = self.timeout_seconds
        current_task = asyncio.current_task()
        if current_task is not None:
            self._running_tasks[job_id] = current_task
        principal_token = bind_principal_id(payload.get("budget_user_id"))
        try:
            if payload.get("job_type") in {"workspace_repair", "workspace_development_task"}:
                payload["job_id"] = job_id
            session_id = payload.get("session_id")
            session_task_id = payload.get("session_task_id")
            if session_id and (
                self.development_sessions is None
                or not self.development_sessions.start_task(session_id, session_task_id, job_id)
            ):
                self.repository.finish(
                    job_id,
                    "cancelled",
                    "Development session is not active.",
                    clear_snapshot=payload.get("job_type") in {"workspace_repair", "workspace_development_task"},
                    lease_id=payload.get("_lease_id"),
                )
                return True
            if payload.get("job_type") == "artifact_pipeline":
                if self.artifact_pipeline_handler is None:
                    raise RuntimeError("Artifact pipeline job handler is unavailable.")
                payload["job_id"] = job_id
                result = await asyncio.wait_for(
                    self.artifact_pipeline_handler(payload), job_timeout,
                )
                self.repository.finish(
                    job_id, "completed" if result.get("success") else "failed", result=result,
                    lease_id=payload.get("_lease_id"),
                )
            elif payload.get("job_type") == "workspace_repair":
                if self.workspace_repair_handler is None:
                    raise RuntimeError("Workspace repair job handler is unavailable.")
                result = await asyncio.wait_for(
                    self.workspace_repair_handler(payload), job_timeout,
                )
                status = {
                    "proposed": "completed",
                    "already_passing": "completed",
                    "repair_not_validated": "partial",
                }.get(result.get("status"), "failed")
                self.repository.finish(
                    job_id,
                    status,
                    result=self._workspace_repair_summary(payload, result),
                    clear_snapshot=True,
                    lease_id=payload.get("_lease_id"),
                )
                if session_id:
                    task_status = (
                        "review_required"
                        if result.get("status") == "proposed" and result.get("proposals", result.get("proposal"))
                        else "completed"
                        if result.get("status") == "already_passing"
                        else "failed"
                    )
                    self.development_sessions.finish_task(
                        session_id, session_task_id, job_id, task_status,
                        result=self._workspace_repair_summary(payload, result),
                    )
            elif payload.get("job_type") == "workspace_development_task":
                if self.workspace_task_handler is None:
                    raise RuntimeError("Development task handler is unavailable.")
                result = await asyncio.wait_for(self.workspace_task_handler(payload), job_timeout)
                summary = self._development_task_summary(payload, result)
                task_status = (
                    "review_required" if result.get("status") == "proposed" and result.get("proposals")
                    else "completed" if result.get("status") == "completed" else "failed"
                )
                self.repository.finish(
                    job_id, "completed" if task_status in {"completed", "review_required"} else "failed",
                    result=summary, clear_snapshot=True,
                    lease_id=payload.get("_lease_id"),
                )
                if session_id:
                    self.development_sessions.finish_task(
                        session_id, session_task_id, job_id, task_status, result=summary,
                        error=result.get("error"),
                    )
            else:
                if payload.get("job_type") not in {None, "collaboration"}:
                    raise RuntimeError("Agent job type is unsupported.")
                collaboration_payload = {
                    key: value for key, value in payload.items()
                    if key not in {"job_type", "budget_user_id", "reassignment_history", "_lease_id"}
                }
                result = await asyncio.wait_for(
                    self.engine.run(run_id=job_id, **collaboration_payload),
                    job_timeout,
                )
                status = result["status"]
                if status not in {"completed", "partial", "failed"}:
                    raise RuntimeError("Collaboration returned an invalid job status.")
                self.repository.finish(
                    job_id, status, result={"run_id": job_id, "status": status},
                    lease_id=payload.get("_lease_id"),
                )
        except asyncio.CancelledError:
            action = self._cancel_reasons.pop(job_id, None)
            if action:
                message = "Task paused by operator." if action == "pause" else "Task cancelled by operator."
                self.repository.finish(
                    job_id, "interrupted" if action == "pause" else "cancelled", message,
                    clear_snapshot=payload.get("job_type") in {"workspace_repair", "workspace_development_task"},
                    lease_id=payload.get("_lease_id"),
                )
                if payload.get("session_id") and self.development_sessions is not None:
                    self.development_sessions.finish_task(
                        payload["session_id"], payload["session_task_id"], job_id,
                        "pending" if action == "pause" else "cancelled", error=message,
                        session_state="paused" if action == "pause" else "cancelled",
                    )
                return True
            self.repository.finish(
                job_id, "interrupted", "Worker shut down.",
                clear_snapshot=payload.get("job_type") in {"workspace_repair", "workspace_development_task"},
                lease_id=payload.get("_lease_id"),
            )
            if payload.get("session_id") and self.development_sessions is not None:
                self.development_sessions.finish_task(
                    payload["session_id"], payload["session_task_id"], job_id,
                    "interrupted", error="Worker shut down.",
                )
            raise
        except asyncio.TimeoutError:
            failure_evidence = self._model_attempt_failure_evidence(
                payload, "Job reached its execution deadline.",
            )
            if failure_evidence is None:
                failure_evidence = {"failure_kind": "TimeoutError"}
            else:
                failure_evidence["failure_kind"] = "TimeoutError"
            self.repository.finish(
                job_id,
                "interrupted" if payload.get("job_type") == "artifact_pipeline" else "failed",
                "Job reached its execution deadline.",
                result=failure_evidence,
                clear_snapshot=payload.get("job_type") in {"workspace_repair", "workspace_development_task"},
                lease_id=payload.get("_lease_id"),
            )
            if payload.get("session_id") and self.development_sessions is not None:
                self.development_sessions.finish_task(
                    payload["session_id"], payload["session_task_id"], job_id,
                    "failed", error="Job reached its execution deadline.",
                    result=failure_evidence,
                )
        except Exception as error:
            logger.error("Agent job %s failed (%s).", job_id, type(error).__name__)
            failure_evidence = self._model_attempt_failure_evidence(
                payload, "Job could not complete.",
            )
            if failure_evidence is None:
                failure_evidence = {"failure_kind": type(error).__name__}
            else:
                failure_evidence["failure_kind"] = type(error).__name__
            self.repository.finish(
                job_id, "failed", "Job could not complete.",
                result=failure_evidence,
                clear_snapshot=payload.get("job_type") == "workspace_repair",
                lease_id=payload.get("_lease_id"),
            )
            if payload.get("session_id") and self.development_sessions is not None:
                self.development_sessions.finish_task(
                    payload["session_id"], payload["session_task_id"], job_id,
                    "failed", error="Job could not complete.",
                    result=failure_evidence,
                )
        finally:
            self._running_tasks.pop(job_id, None)
            self._cancel_reasons.pop(job_id, None)
            reset_principal_id(principal_token)
        return True

    @staticmethod
    def _model_attempt_failure_evidence(payload: dict, message: str) -> dict | None:
        """Retain bounded selected-model identity so retry routing can exclude it."""
        if payload.get("job_type") != "workspace_development_task":
            return None
        allocation = payload.get("allocation")
        if not isinstance(allocation, dict) or not allocation.get("model_id"):
            return None
        evidence = {
            "task_type": str(payload.get("task_type", ""))[:80],
            "agent_role": str(payload.get("session_task", {}).get("agent_role", ""))[:80],
            "status": "failed",
            "model_id": str(allocation["model_id"])[:160],
            "provider": str(allocation.get("provider", ""))[:100],
            "error": message[:240],
        }
        reassignment = payload.get("model_reassignment")
        if isinstance(reassignment, dict):
            evidence["model_reassignment"] = reassignment
        return evidence

    @staticmethod
    def _workspace_repair_summary(payload: dict, report: dict) -> dict:
        def test_summary(test: dict) -> dict:
            return {
                key: test.get(key)
                for key in ("status", "exit_code", "output_truncated")
            }

        proposals = report.get("proposals") or ([report["proposal"]] if report.get("proposal") else [])
        return {
            "workspace_id": payload.get("workspace_id"),
            "tested_paths": payload.get("request", {}).get("paths", []),
            "repaired_paths": payload.get("request", {}).get("paths_to_repair") or [
                payload.get("request", {}).get("path")
            ],
            "status": report.get("status", "failed"),
            "initial_test": test_summary(report.get("initial_test", {})),
            "attempts": [
                {"attempt": item.get("attempt"), **test_summary(item)}
                for item in report.get("attempts", [])
            ],
            "proposals": [
                {
                    key: proposal.get(key)
                    for key in ("proposal_id", "path", "status", "content_sha256")
                    if proposal.get(key) is not None
                }
                for proposal in proposals
            ],
            "usage": report.get("usage"),
        }

    @staticmethod
    def _development_task_summary(payload: dict, result: dict) -> dict:
        allocation = payload.get("allocation") or {}
        summary = {
            "task_type": payload.get("task_type"),
            "agent_role": (payload.get("session_task") or {}).get("agent_role"),
            "status": result.get("status"),
        }
        if allocation.get("model_id"):
            summary["model_id"] = str(allocation["model_id"])[:160]
        if allocation.get("provider"):
            summary["provider"] = str(allocation["provider"])[:100]
        if payload.get("model_reassignment"):
            summary["model_reassignment"] = payload["model_reassignment"]
        for key in ("tested_paths", "validated_requirements", "unvalidated_requirements", "dependency_inspection", "plan_id", "plan_sha256", "analysis_characters", "context_event_saved", "unchanged_paths", "unchanged_files", "duplicate_identical_paths", "failure_fingerprint", "failure_category", "repair_strategy", "repair_escalation", "repair_outcome", "repair_diagnosis", "repair_target_paths", "repair_role_usage", "usage"):
            if key in result:
                summary[key] = result[key]
        if result.get("initial_test"):
            summary["initial_test"] = {
                key: result["initial_test"].get(key)
                for key in ("status", "exit_code", "output_truncated")
            }
            if result["initial_test"].get("status") == "failed":
                diagnostic = result["initial_test"].get("output")
                if isinstance(diagnostic, str):
                    summary["initial_test"]["output"] = diagnostic[-2000:]
        if result.get("proposals"):
            summary["proposals"] = [
                {key: proposal.get(key) for key in ("proposal_id", "path", "content_sha256", "status")}
                for proposal in result["proposals"]
            ]
            if result.get("tested_paths"):
                summary["repaired_paths"] = [proposal["path"] for proposal in summary["proposals"]]
        if result.get("error"):
            summary["error"] = str(result["error"])[:240]
        return summary

    async def run_forever(self) -> None:
        # Keep all worker-driven inference single-flight until an operator
        # explicitly enables a separately verified parallel execution policy.
        concurrency = 1

        async def worker_loop():
            while True:
                try:
                    if self.development_scheduler is not None:
                        await self.development_scheduler.schedule_next()
                    running_job = asyncio.create_task(self.run_next())
                    if await running_job:
                        continue
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    logger.error("Agent queue is unavailable (%s).", type(error).__name__)
                await asyncio.sleep(2)

        await asyncio.gather(*(worker_loop() for _ in range(concurrency)))
