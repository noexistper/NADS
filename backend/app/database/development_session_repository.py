from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.database.connection import SessionLocal
from app.database.models.development_session import DevelopmentSession


SESSION_STATES = {"active", "paused", "validation_required", "completed", "cancelled", "interrupted"}
TASK_STATES = {
    "pending", "queued", "running", "review_required", "completed", "failed", "blocked", "interrupted", "cancelled",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DevelopmentSessionRepository:
    def __init__(self, session_factory=SessionLocal):
        self.sessions = session_factory

    @staticmethod
    def _serialize(session: DevelopmentSession) -> dict[str, Any]:
        validation = DevelopmentSessionRepository._requirement_validation(
            session.requirements or [], session.tasks or [],
        )
        return {
            "session_id": session.session_id,
            "workspace_id": session.workspace_id,
            "owner_id": session.owner_id,
            "project_id": session.project_id,
            "objective": session.objective,
            "requirements": session.requirements,
            "requirement_validation": validation,
            "tasks": session.tasks,
            "status": session.status,
            "current_job_id": session.current_job_id,
            "logs": session.logs,
            "created_at": session.created_at,
            "updated_at": session.updated_at,
            "completed_at": session.completed_at,
            "error": session.error,
        }

    @staticmethod
    def _test_status(task: dict) -> str | None:
        result = task.get("result") or {}
        if result.get("status") == "already_passing":
            return (result.get("initial_test") or {}).get("status")
        attempts = result.get("attempts") or []
        if attempts:
            return attempts[-1].get("status")
        return (result.get("initial_test") or {}).get("status")

    @classmethod
    def _requirement_validation(cls, requirements: list[str], tasks: list[dict]) -> list[dict]:
        validation = []
        for index, requirement in enumerate(requirements, start=1):
            requirement_id = f"R{index}"
            linked = [task for task in tasks
                      if requirement_id in task.get("requirement_ids", [])
                      and task.get("task_type") != "requirement_validation"]
            task_states = [task.get("status", "pending") for task in linked]
            evidence = [
                {
                    "task_id": task.get("task_id"),
                    "task_status": task.get("status"),
                    "job_id": task.get("job_id"),
                    "test_status": cls._test_status(task),
                    "tested_paths": (task.get("result") or {}).get("tested_paths", []),
                    "repaired_paths": (task.get("result") or {}).get("repaired_paths", []),
                    "proposal_ids": [
                        proposal.get("proposal_id")
                        for proposal in (task.get("result") or {}).get("proposals", [])
                        if proposal.get("proposal_id")
                    ],
                }
                for task in linked
            ]
            if not linked:
                status = "unverified"
            elif any(state in {"failed", "blocked"} for state in task_states):
                status = "failed"
            elif all(state == "completed" for state in task_states) and any(
                cls._test_status(task) == "passed" for task in linked
            ):
                status = "validated"
            elif any(state in {"queued", "running", "review_required"} for state in task_states):
                status = "in_progress"
            elif "interrupted" in task_states:
                status = "blocked"
            elif any(
                task.get("status") == "pending"
                and any(
                    next((dependency for dependency in tasks if dependency.get("task_id") == dep), {}).get("status") != "completed"
                    for dep in task.get("depends_on", [])
                )
                for task in linked
            ):
                status = "blocked"
            else:
                status = "incomplete"
            validation.append({
                "requirement_id": requirement_id,
                "text": requirement,
                "mandatory": True,
                "status": status,
                "task_ids": [task.get("task_id") for task in linked],
                "evidence": evidence,
            })
        return validation

    @classmethod
    def _completion_status(cls, requirements: list[str], tasks: list[dict]) -> str:
        if not all(task.get("status") == "completed" for task in tasks):
            return "active"
        validation = cls._requirement_validation(requirements, tasks)
        return "completed" if all(item["status"] == "validated" for item in validation) else "validation_required"

    def create(
        self, workspace_id: str, objective: str, requirements: list[str], tasks: list[dict],
        owner_id: str | None = None, project_id: str | None = None,
    ) -> dict:
        now = _now()
        session = DevelopmentSession(
            session_id=uuid4().hex,
            workspace_id=workspace_id,
            owner_id=owner_id,
            project_id=project_id,
            objective=objective,
            requirements=requirements,
            tasks=[{
                **task,
                "task_type": task.get("task_type", "debug_repair"),
                "agent_role": task.get("agent_role", "developer"),
                "target_paths": task.get("target_paths", []),
                "status": "pending",
                "attempts": 0,
                "max_attempts": task.get("max_attempts", 2),
                "job_id": None,
                "result": None,
                "execution": None,
            } for task in tasks],
            status="active",
            logs=[{"at": now, "event": "session_created", "message": "Development plan saved."}],
            created_at=now,
            updated_at=now,
        )
        with self.sessions.begin() as db:
            db.add(session)
            db.flush()
            return self._serialize(session)

    def get(self, session_id: str) -> dict | None:
        with self.sessions() as db:
            session = db.get(DevelopmentSession, session_id)
            return self._serialize(session) if session else None

    def save_handover_summary(self, session_id: str, summary: str) -> dict | None:
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None:
                return None
            now = _now()
            session.updated_at = now
            self._append_log(session, now, "context_summary_saved", summary[:4000])
            return self._serialize(session)

    def list_for_workspace(self, workspace_id: str, limit: int = 50) -> list[dict]:
        query = (
            select(DevelopmentSession)
            .where(DevelopmentSession.workspace_id == workspace_id)
            .order_by(DevelopmentSession.updated_at.desc(), DevelopmentSession.session_id.desc())
            .limit(max(1, min(limit, 100)))
        )
        with self.sessions() as db:
            return [self._serialize(item) for item in db.scalars(query)]

    def list_active(self, limit: int = 100) -> list[dict]:
        query = (
            select(DevelopmentSession)
            .where(DevelopmentSession.status == "active")
            .order_by(DevelopmentSession.updated_at, DevelopmentSession.session_id)
            .limit(max(1, min(limit, 500)))
        )
        with self.sessions() as db:
            return [self._serialize(item) for item in db.scalars(query)]

    def list_recent(self, limit: int = 500) -> list[dict]:
        query = (
            select(DevelopmentSession)
            .order_by(DevelopmentSession.updated_at.desc(), DevelopmentSession.session_id.desc())
            .limit(max(1, min(limit, 1000)))
        )
        with self.sessions() as db:
            return [self._serialize(item) for item in db.scalars(query)]

    def configure_auto_run(
        self, session_id: str, execution: dict, max_attempts: int,
    ) -> tuple[dict | None, str | None]:
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None:
                return None, "Development session not found."
            if session.status != "active":
                return self._serialize(session), "Development session must be active to start automatic scheduling."
            tasks = [dict(item) for item in session.tasks]
            if any(task.get("status") in {"queued", "running", "review_required"} for task in tasks):
                return self._serialize(session), "Finish or review active tasks before starting automatic scheduling."
            for task in tasks:
                if task.get("status") == "completed":
                    continue
                if task.get("status") == "blocked" and task.get("attempts", 0) < max_attempts:
                    task["status"] = "failed"
                    task["error"] = None
                task["execution"] = dict(execution)
                task["max_attempts"] = max_attempts
            session.tasks = tasks
            now = _now()
            session.updated_at = now
            self._append_log(session, now, "automatic_scheduling_enabled", "Bounded local task scheduling enabled.")
            return self._serialize(session), None

    def note_task_blocker(self, session_id: str, task_id: str, message: str) -> None:
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None:
                return
            tasks = [dict(item) for item in session.tasks]
            task = next((item for item in tasks if item.get("task_id") == task_id), None)
            if task is None or task.get("status") not in {"pending", "failed", "interrupted"}:
                return
            bounded = message[:240]
            if task.get("error") == bounded:
                return
            task["error"] = bounded
            session.tasks = tasks
            session.updated_at = _now()
            self._append_log(session, session.updated_at, "task_blocked", bounded, task_id)

    def can_queue_task(self, session_id: str, task_id: str) -> tuple[bool, str]:
        session = self.get(session_id)
        if session is None:
            return False, "Development session not found."
        if session["status"] != "active":
            return False, "Development session must be active to queue a task."
        task = next((item for item in session["tasks"] if item["task_id"] == task_id), None)
        if task is None:
            return False, "Development task not found."
        if task["status"] not in {"pending", "failed", "interrupted"}:
            return False, "Development task is already queued or complete."
        if task.get("attempts", 0) >= task.get("max_attempts", 2):
            return False, "Development task reached its retry limit and requires operator review."
        by_id = {item["task_id"]: item for item in session["tasks"]}
        if any(by_id[dependency]["status"] != "completed" for dependency in task["depends_on"]):
            return False, "Complete the task dependencies before queueing this task."
        if any(item["status"] in {"queued", "running"} for item in session["tasks"]):
            return False, "This development session already has an active task."
        return True, ""

    def queue_task(self, session_id: str, task_id: str, job_id: str) -> bool:
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None or session.status != "active":
                return False
            tasks = [dict(item) for item in session.tasks]
            task = next((item for item in tasks if item["task_id"] == task_id), None)
            if task is None or task["status"] not in {"pending", "failed", "interrupted"}:
                return False
            if task.get("attempts", 0) >= task.get("max_attempts", 2):
                return False
            by_id = {item["task_id"]: item for item in tasks}
            if any(by_id[dependency]["status"] != "completed" for dependency in task["depends_on"]):
                return False
            if any(item["status"] in {"queued", "running"} for item in tasks):
                return False
            now = _now()
            task.update(
                status="queued", job_id=job_id, result=None,
                attempts=task.get("attempts", 0) + 1, error=None,
            )
            session.tasks = tasks
            session.current_job_id = job_id
            session.updated_at = now
            self._append_log(session, now, "task_queued", f"Queued task {task_id}.", task_id)
            return True

    def start_task(self, session_id: str, task_id: str, job_id: str) -> bool:
        return self._update_task(session_id, task_id, job_id, "running")

    def finish_task(
        self, session_id: str, task_id: str, job_id: str, status: str,
        result: dict | None = None, error: str | None = None, session_state: str | None = None,
    ) -> None:
        if status not in {"pending", "review_required", "completed", "failed", "interrupted", "cancelled"}:
            raise ValueError("Invalid development task result status.")
        if session_state not in {None, "paused", "cancelled"}:
            raise ValueError("Invalid operator-requested session state.")
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None:
                return
            tasks = [dict(item) for item in session.tasks]
            task = next((item for item in tasks if item["task_id"] == task_id), None)
            if task is None or task.get("job_id") != job_id:
                return
            now = _now()
            task_status = status
            task_error = error
            if status == "pending":
                task["attempts"] = max(0, task.get("attempts", 0) - 1)
                task_error = None
            if task.get("task_type") == "debug_repair" and isinstance(result, dict):
                history = list(task.get("repair_history", []))
                attempt = task.get("attempts", 0)
                record = next((item for item in reversed(history) if item.get("attempt") == attempt), None)
                if record is None:
                    record = {"attempt": attempt, "at": now}
                    history.append(record)
                record.update({
                    "repair_outcome": result.get("repair_outcome") or status,
                    "repair_strategy": result.get("repair_strategy"),
                    "failure_fingerprint": result.get("failure_fingerprint"),
                    "changed_paths": [item.get("path") for item in result.get("proposals", [])
                                      if isinstance(item, dict) and item.get("path")],
                    "unchanged_paths": list(result.get("unchanged_paths", [])),
                    "proposal_ids": [item.get("proposal_id") for item in result.get("proposals", [])
                                     if isinstance(item, dict) and item.get("proposal_id")],
                    "finished_at": now,
                })
                task["repair_history"] = history[-8:]
            if isinstance(result, dict) and result.get("model_id"):
                history = list(task.get("model_attempt_history", []))
                history.append({
                    "attempt": int(task.get("attempts", 0)),
                    "job_id": job_id,
                    "model_id": str(result.get("model_id"))[:160],
                    "provider": str(result.get("provider", ""))[:100],
                    "status": status,
                    "error": str(error or result.get("error") or "")[:240],
                    "model_reassignment": result.get("model_reassignment"),
                    "finished_at": now,
                })
                task["model_attempt_history"] = history[-8:]
            if status in {"failed", "interrupted"} and task.get("attempts", 0) >= task.get("max_attempts", 2):
                task_status = "blocked"
                task_error = "Retry limit reached; operator review is required."
            task.update(status=task_status, result=result, error=task_error)
            session.tasks = tasks
            session.current_job_id = None
            session.updated_at = now
            if session_state is not None:
                session.status = session_state
                if session_state == "cancelled":
                    session.completed_at = now
            elif task_status == "interrupted":
                session.status = "interrupted"
            elif all(item["status"] == "completed" for item in tasks):
                session.status = self._completion_status(session.requirements or [], tasks)
                session.completed_at = now if session.status == "completed" else None
            elif session.status != "paused":
                session.status = "active"
            session.error = task_error
            event = "task_escalated" if task_status == "blocked" else f"task_{status}"
            message = (
                f"Task {task_id} is blocked after exhausting its retry limit."
                if task_status == "blocked" else f"Task {task_id} {status}."
            )
            details = None
            if task_status == "blocked" and task.get("task_type") == "debug_repair":
                history = list(task.get("repair_history", []))
                last = history[-1] if history else {}
                details = {
                    "escalation": {"reason": "bounded_repair_attempts_exhausted",
                                   "failure_fingerprint": last.get("failure_fingerprint"),
                                   "last_model_id": last.get("model_id"),
                                   "repair_escalation": last.get("repair_escalation"),
                                   "attempts": task.get("attempts", 0)},
                }
            self._append_log(session, now, event, message, task_id, details)

    def record_repair_diagnosis(
        self, session_id: str, task_id: str, job_id: str, diagnosis: dict,
    ) -> bool:
        """Persist the debugger stage before code generation begins."""
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None or session.status != "active":
                return False
            tasks = [dict(item) for item in session.tasks]
            task = next((item for item in tasks if item.get("task_id") == task_id), None)
            if task is None or task.get("job_id") != job_id or task.get("status") != "running":
                return False
            history = list(task.get("repair_history", []))
            entry = {
                "attempt": int(task.get("attempts", 0)),
                "at": _now(),
                "stage": "diagnosed",
                "failure_fingerprint": str(diagnosis.get("failure_fingerprint", ""))[:64],
                "failure_category": str(diagnosis.get("failure_category", "unknown"))[:40],
                "repair_strategy": str(diagnosis.get("repair_strategy", "minimal_behavior_preserving_patch"))[:80],
                "diagnosis": str(diagnosis.get("diagnosis", ""))[:1400],
                "model_id": str(diagnosis.get("model_id", ""))[:160],
                "repair_escalation": diagnosis.get("repair_escalation"),
            }
            history.append(entry)
            task["repair_history"] = history[-8:]
            session.tasks = tasks
            session.updated_at = _now()
            self._append_log(session, session.updated_at, "repair_diagnosed",
                             f"Debugger diagnosed {entry['failure_category']} failure using {entry['repair_strategy']}.", task_id,
                             {"failure_fingerprint": entry["failure_fingerprint"],
                              "model_id": entry["model_id"], "attempt": entry["attempt"],
                              "repair_escalation": entry["repair_escalation"]})
            return True

    def complete_reviewed_task(self, session_id: str, task_id: str) -> tuple[dict | None, bool]:
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None:
                return None, False
            tasks = [dict(item) for item in session.tasks]
            task = next((item for item in tasks if item["task_id"] == task_id), None)
            if task is None or task["status"] != "review_required":
                return self._serialize(session), False
            now = _now()
            task["status"] = "completed"
            session.tasks = tasks
            session.updated_at = now
            session.error = None
            if all(item["status"] == "completed" for item in tasks):
                session.status = self._completion_status(session.requirements or [], tasks)
                session.completed_at = now if session.status == "completed" else None
            proposals = [item for item in (task.get("result") or {}).get("proposals", []) if isinstance(item, dict)]
            proposal_ids = [item.get("proposal_id") for item in proposals if item.get("proposal_id")]
            intervention = {"type": "proposal_approval", "proposal_ids": proposal_ids,
                            "paths": [item.get("path") for item in proposals if item.get("path")],
                            "action": "approved_and_applied"}
            history = list(task.get("repair_history", []))
            if history:
                history[-1] = {**history[-1], "operator_intervention": intervention}
                task["repair_history"] = history[-8:]
                session.tasks = tasks
            self._append_log(session, now, "task_completed_after_review", f"Task {task_id} proposals were applied.",
                             task_id, {"operator_intervention": intervention})
            return self._serialize(session), True

    def link_requirement_task(
        self, session_id: str, requirement_id: str, task_id: str,
    ) -> tuple[dict | None, str | None]:
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None:
                return None, "Development session not found."
            try:
                requirement_index = int(requirement_id[1:]) - 1 if requirement_id.startswith("R") else -1
            except ValueError:
                requirement_index = -1
            if requirement_index < 0 or requirement_index >= len(session.requirements or []):
                return self._serialize(session), "Development requirement not found."
            tasks = [dict(item) for item in session.tasks]
            task = next((item for item in tasks if item.get("task_id") == task_id), None)
            if task is None:
                return self._serialize(session), "Development task not found."
            if task.get("status") != "completed" or self._test_status(task) != "passed":
                return self._serialize(session), "Only a completed task with passing isolated test evidence can validate a requirement."
            links = list(task.get("requirement_ids", []))
            if requirement_id in links:
                return self._serialize(session), "Requirement is already linked to this task."
            links.append(requirement_id)
            task["requirement_ids"] = links
            session.tasks = tasks
            session.status = self._completion_status(session.requirements or [], tasks)
            session.completed_at = _now() if session.status == "completed" else None
            session.updated_at = _now()
            self._append_log(
                session, session.updated_at, "requirement_linked",
                f"Requirement {requirement_id} linked to validated task {task_id}.", task_id,
            )
            return self._serialize(session), None

    def reset_task(self, session_id: str, task_id: str, job_id: str) -> bool:
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None:
                return False
            tasks = [dict(item) for item in session.tasks]
            task = next((item for item in tasks if item["task_id"] == task_id), None)
            if task is None or task.get("job_id") != job_id or task["status"] != "queued":
                return False
            now = _now()
            task.update(status="pending", job_id=None)
            session.tasks = tasks
            session.current_job_id = None
            session.updated_at = now
            self._append_log(session, now, "task_unqueued", f"Returned task {task_id} to pending.", task_id)
            return True

    def complete_redundant_file_task(
        self, session_id: str, task_id: str, unchanged_files: list[dict],
    ) -> bool:
        """Complete a file task when another approved task already produced identical bytes."""
        if not unchanged_files or len(unchanged_files) > 10:
            return False
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None or session.status != "active" or session.current_job_id is not None:
                return False
            tasks = [dict(item) for item in session.tasks]
            task = next((item for item in tasks if item.get("task_id") == task_id), None)
            if (task is None or task.get("task_type") not in {"file_generation", "implementation", "documentation", "delivery"}
                    or task.get("status") not in {"pending", "failed", "interrupted", "blocked"}):
                return False
            target_paths = {str(path).casefold() for path in task.get("target_paths", [])}
            matched = {str(item.get("path", "")).casefold() for item in unchanged_files
                       if isinstance(item, dict) and isinstance(item.get("content_sha256"), str)}
            if not target_paths or not target_paths <= matched:
                return False
            now = _now()
            task.update(
                status="completed", error=None,
                result={"task_type": task["task_type"], "status": "completed",
                        "unchanged_paths": [item["path"] for item in unchanged_files],
                        "unchanged_files": unchanged_files,
                        "reason": "Existing workspace files match approved output from completed tasks."},
            )
            session.tasks = tasks
            session.status = self._completion_status(session.requirements or [], tasks)
            session.completed_at = now if session.status == "completed" else None
            session.error = None
            session.updated_at = now
            self._append_log(
                session, now, "task_reused_approved_output",
                f"Task {task_id} reused identical files from a completed task without model execution.", task_id,
            )
            return True

    def append_repair_cycle(self, session_id: str, max_cycles: int = 2) -> bool:
        """Add one persisted repair/verification pair after a post-repair test failure."""
        max_cycles = max(0, min(int(max_cycles), 3))
        if not max_cycles:
            return False
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None or session.status != "active" or session.current_job_id is not None:
                return False
            tasks = [dict(item) for item in session.tasks]
            if any(item.get("status") in {"queued", "running", "review_required"} for item in tasks):
                return False
            cycles = len({item.get("repair_cycle") for item in tasks if item.get("repair_cycle")})
            by_id = {item.get("task_id"): item for item in tasks}
            eligible_failure = None
            for test in reversed(tasks):
                result = test.get("result") or {}
                initial = result.get("initial_test") or {}
                if (test.get("task_type") != "isolated_test" or test.get("status") != "completed"
                        or initial.get("status") != "failed"):
                    continue
                has_following_repair = any(
                    candidate.get("task_type") == "debug_repair"
                    and test.get("task_id") in candidate.get("depends_on", [])
                    for candidate in tasks
                )
                if not has_following_repair:
                    eligible_failure = test
                    break
            if eligible_failure is None:
                return False
            if cycles >= max_cycles:
                already_escalated = any(
                    item.get("event") == "repair_escalated"
                    and item.get("failed_test_task_id") == eligible_failure["task_id"]
                    for item in (session.logs or [])
                )
                if not already_escalated:
                    session.updated_at = _now()
                    self._append_log(
                        session, session.updated_at, "repair_escalated",
                        "The configured autonomous repair-cycle limit was reached; operator review is required.",
                        None, {"failed_test_task_id": eligible_failure["task_id"],
                               "repair_cycles": cycles, "reason": "repair_cycle_limit_reached"},
                    )
                return False
            execution = dict(eligible_failure.get("execution") or {})
            source_paths = list(execution.get("source_paths", []))
            test_paths = list(execution.get("test_paths", []))
            if not source_paths or not test_paths:
                return False
            cycle = cycles + 1
            repair_id = f"repair-cycle-{cycle}-debug"
            verification_id = f"repair-cycle-{cycle}-verify"
            if repair_id in by_id or verification_id in by_id:
                return False
            requirement_ids = list(eligible_failure.get("requirement_ids", []))
            prior_repairs = [item for item in tasks if item.get("task_type") == "debug_repair"]
            inherited_history = list((prior_repairs[-1].get("repair_history") or [])[-3:]) if prior_repairs else []
            max_attempts = max(1, min(3, int(eligible_failure.get("max_attempts", 2))))
            tasks.extend([
                {
                    "task_id": repair_id, "title": f"Repair cycle {cycle}: diagnose and repair isolated failure",
                    "description": "Use compiler/test evidence and prior repair history to make a focused, behavior-preserving repair.",
                    "depends_on": [eligible_failure["task_id"]], "requirement_ids": requirement_ids,
                    "task_type": "debug_repair", "agent_role": "debugger", "target_paths": source_paths,
                    "status": "pending", "attempts": 0, "max_attempts": max_attempts,
                    "job_id": None, "result": None, "execution": execution,
                    "repair_cycle": cycle, "repair_history": inherited_history,
                },
                {
                    "task_id": verification_id, "title": f"Verify repair cycle {cycle} in isolation",
                    "description": "Rerun the complete selected language-specific test suite after approved repair changes.",
                    "depends_on": [repair_id], "requirement_ids": requirement_ids,
                    "task_type": "isolated_test", "agent_role": "tester", "target_paths": test_paths,
                    "status": "pending", "attempts": 0, "max_attempts": 1,
                    "job_id": None, "result": None, "execution": execution,
                    "repair_cycle": cycle,
                },
            ])
            for task in tasks:
                if task.get("task_type") == "requirement_validation":
                    dependencies = list(task.get("depends_on", []))
                    if verification_id not in dependencies:
                        dependencies.append(verification_id)
                    task["depends_on"] = dependencies
                    if task.get("status") in {"failed", "blocked"}:
                        task.update(status="pending", attempts=0, error=None, job_id=None, result=None)
                        self._append_log(
                            session, _now(), "requirement_revalidation_reopened",
                            "New isolated repair verification evidence requires requirement validation to run again.",
                            task.get("task_id"), {"repair_cycle": cycle, "verification_task_id": verification_id},
                        )
            session.tasks = tasks
            session.updated_at = _now()
            self._append_log(
                session, session.updated_at, "repair_cycle_scheduled",
                f"Scheduled bounded repair cycle {cycle} after isolated test {eligible_failure['task_id']} failed.",
                repair_id, {"repair_cycle": cycle, "failed_test_task_id": eligible_failure["task_id"],
                            "verification_task_id": verification_id},
            )
            return True

    def transition(self, session_id: str, target: str) -> tuple[dict | None, str | None]:
        if target not in SESSION_STATES:
            raise ValueError("Invalid development session state.")
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None:
                return None, None
            if any(item["status"] in {"queued", "running"} for item in session.tasks):
                return self._serialize(session), "Cancel or finish the active task before changing session state."
            allowed = {
                "pause": {"active"},
                "resume": {"paused", "interrupted", "validation_required"},
                "cancel": {"active", "paused", "interrupted", "validation_required"},
            }
            event = next((name for name, states in allowed.items() if target in SESSION_STATES and session.status in states and (
                (name == "pause" and target == "paused")
                or (name == "resume" and target == "active")
                or (name == "cancel" and target == "cancelled")
            )), None)
            if event is None:
                return self._serialize(session), f"Cannot transition session from {session.status} to {target}."
            now = _now()
            session.status = target
            session.updated_at = now
            if target == "cancelled":
                session.completed_at = now
            self._append_log(session, now, f"session_{target}", f"Session {target}.")
            return self._serialize(session), None

    def _update_task(self, session_id: str, task_id: str, job_id: str, status: str) -> bool:
        with self.sessions.begin() as db:
            session = db.get(DevelopmentSession, session_id)
            if session is None or session.status != "active" or session.current_job_id != job_id:
                return False
            tasks = [dict(item) for item in session.tasks]
            task = next((item for item in tasks if item["task_id"] == task_id), None)
            if task is None or task.get("job_id") != job_id or task["status"] != "queued":
                return False
            now = _now()
            task["status"] = status
            session.tasks = tasks
            session.updated_at = now
            self._append_log(session, now, "task_running", f"Task {task_id} is running.", task_id)
            return True

    @staticmethod
    def _append_log(session: DevelopmentSession, at: str, event: str, message: str,
                    task_id: str | None = None, details: dict | None = None):
        logs = list(session.logs or [])
        item = {"at": at, "event": event, "message": message}
        if task_id:
            item["task_id"] = task_id
        if details:
            item.update(details)
        logs.append(item)
        session.logs = logs[-200:]


development_session_repository = DevelopmentSessionRepository()
