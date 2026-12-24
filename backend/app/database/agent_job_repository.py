from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, or_, select, update

from app.database.connection import SessionLocal
from app.database.models.agent_job import AgentJob
from app.security.api_key import get_current_principal_id


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AgentJobRepository:
    def __init__(self, session_factory=SessionLocal):
        self.sessions = session_factory

    @staticmethod
    def _pipeline_stages(job: AgentJob) -> list[dict]:
        planned = job.payload.get("stages", [])
        completed = {
            item.get("index"): item
            for item in job.payload.get("completed_stages", [])
            if isinstance(item, dict)
        }
        summary = []
        completed_indexes = set(completed)
        planned_stages = planned if isinstance(planned, list) else []

        def dependencies_for(index: int, stage: dict) -> list[int]:
            dependencies = stage.get("depends_on")
            if dependencies is None:
                return [index - 1] if index else []
            return dependencies if isinstance(dependencies, list) else []

        running_index = next((index for index, stage in enumerate(planned if isinstance(planned, list) else [])
                              if index not in completed_indexes and all(
                                  dependency in completed_indexes for dependency in dependencies_for(
                                      index, stage if isinstance(stage, dict) else {},
                                  )
                              )), None)
        for index, stage in enumerate(planned_stages):
            result = completed.get(index)
            dependencies = dependencies_for(index, stage if isinstance(stage, dict) else {})
            if result:
                state = "completed"
                output = result.get("output")
            elif job.status == "running" and index == running_index:
                state = "running"
                output = None
            elif job.status in {"paused", "interrupted"}:
                state = "paused"
                output = None
            elif job.status == "failed" and index == running_index:
                state = "failed"
                output = None
            elif job.status == "completed":
                state = "completed"
                output = None
            else:
                state = "queued" if job.status == "queued" and all(
                    dependency in completed_indexes for dependency in dependencies
                ) else "waiting"
                output = None
            summary.append({
                "index": index,
                "depends_on": list(dependencies),
                "provider": stage.get("provider") if isinstance(stage, dict) else None,
                "model_id": stage.get("model_id") if isinstance(stage, dict) else None,
                "state": state,
                "output": output,
                "role": stage.get("role") or f"Stage {index + 1}",
                "verification": result.get("verification") if result else None,
                "usage": result.get("usage") if result else None,
                "cost": result.get("cost") if result else None,
                "execution_time_ms": result.get("execution_time_ms") if result else None,
            })
        return summary

    @staticmethod
    def _summary(job: AgentJob) -> dict:
        return {
            "job_id": job.job_id,
            "job_type": job.payload.get("job_type", "collaboration"),
            "workspace_id": job.payload.get("workspace_id"),
            "project_id": job.payload.get("budget_scope_id") or job.payload.get("workspace_id"),
            "priority": job.payload.get("priority", 0),
            "priority_history": job.payload.get("priority_history", []),
            "task_excerpt": str(
                job.payload.get("task")
                or job.payload.get("session_task", {}).get("title")
                or job.payload.get("task_type")
                or ("Model pipeline" if job.payload.get("job_type") == "artifact_pipeline" else None)
                or "Development task"
            )[:200],
            "status": job.status,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "run_id": job.run_id,
            "error": job.error,
            "result": job.result,
            "agents": [
                {key: item.get(key) for key in ("role", "provider", "model")}
                for item in job.payload.get("agents", [])
                if isinstance(item, dict)
            ],
            "task_dependencies": job.payload.get("task_dependencies", {}),
            "synthesizer_provider": job.payload.get("synthesizer_provider"),
            "synthesizer_model": job.payload.get("synthesizer_model"),
            "reassignment_history": list(job.payload.get("reassignment_history", []))[-20:],
            "completed_stages": len(job.payload.get("completed_stages", [])),
            "stage_count": len(job.payload.get("stages", [])),
            "resume_count": job.payload.get("resume_count", 0),
            "pipeline_stages": AgentJobRepository._pipeline_stages(job)
            if job.payload.get("job_type") == "artifact_pipeline" else [],
            "pipeline_reassignment_history": list(
                job.payload.get("pipeline_reassignment_history", [])
            )[-20:],
        }

    def enqueue(self, payload: dict) -> dict:
        payload = dict(payload)
        principal_id = get_current_principal_id()
        if principal_id:
            payload["budget_user_id"] = principal_id
        with self.sessions.begin() as db:
            job = AgentJob(
                job_id=uuid4().hex,
                status="queued",
                payload=payload,
                created_at=utc_now().isoformat(),
            )
            db.add(job)
            return self._summary(job)

    def get(self, job_id: str) -> dict | None:
        with self.sessions() as db:
            job = db.get(AgentJob, job_id)
            return self._summary(job) if job is not None else None

    def get_payload(self, job_id: str) -> dict | None:
        with self.sessions() as db:
            job = db.get(AgentJob, job_id)
            return dict(job.payload) if job is not None else None

    def owner_id(self, job_id: str) -> str | None:
        """Return private credential ownership without including it in job views."""
        payload = self.get_payload(job_id)
        owner_id = payload.get("budget_user_id") if payload else None
        return owner_id if isinstance(owner_id, str) else None

    def checkpoint_pipeline_stage(self, job_id: str, lease_id: str, stage: dict) -> bool:
        """Persist a bounded artifact-reference stage result while its job lease is active."""
        if (
            not isinstance(stage, dict)
            or isinstance(stage.get("index"), bool)
            or not isinstance(stage.get("index"), int)
        ):
            return False
        with self.sessions.begin() as db:
            job = db.get(AgentJob, job_id)
            if (
                job is None or job.status != "running" or job.lease_id != lease_id
                or job.payload.get("job_type") != "artifact_pipeline"
            ):
                return False
            payload = dict(job.payload)
            completed = list(payload.get("completed_stages", []))
            planned = payload.get("stages", [])
            if not 0 <= stage["index"] < len(planned):
                return False
            expected = planned[stage["index"]]
            if (
                not isinstance(expected, dict)
                or stage.get("model_id") != expected.get("model_id")
                or stage.get("provider") != expected.get("provider")
                or stage.get("success") is not True
            ):
                return False
            if stage["index"] in {item.get("index") for item in completed if isinstance(item, dict)}:
                return next((item for item in completed if item.get("index") == stage["index"]), None) == stage
            if len(completed) >= 8:
                return False
            dependencies = expected.get("depends_on")
            if dependencies is None:
                dependencies = [stage["index"] - 1] if stage["index"] else []
            completed_indexes = {item.get("index") for item in completed if isinstance(item, dict)}
            if not isinstance(dependencies, list) or any(item not in completed_indexes for item in dependencies):
                return False
            # Checkpoints contain only bounded metadata and opaque artifact refs, never file content.
            import json
            encoded = json.dumps(stage, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            if len(encoded.encode("utf-8")) > 32_000:
                return False
            completed.append(stage)
            completed.sort(key=lambda item: item.get("index", -1))
            payload["completed_stages"] = completed
            job.payload = payload
            return True

    def list_all(
        self, limit: int, offset: int, status: str | None,
        workspace_id: str | None = None, unscoped: bool = False,
        owner_id: str | None = None, project_id: str | None = None,
    ) -> list[dict]:
        query = select(AgentJob)
        if project_id:
            query = query.where(AgentJob.payload["budget_scope_id"].as_string() == project_id)
        if status is not None:
            query = query.where(AgentJob.status == status)
        if workspace_id is not None:
            query = query.where(AgentJob.payload["workspace_id"].as_string() == workspace_id)
        elif unscoped:
            query = query.where(AgentJob.payload["workspace_id"].as_string().is_(None))
        if owner_id is not None:
            owner = AgentJob.payload["budget_user_id"].as_string()
            query = query.where(or_(owner == owner_id, owner.is_(None)))
        query = query.order_by(AgentJob.created_at.desc(), AgentJob.job_id.desc())
        with self.sessions() as db:
            return [
                self._summary(job)
                for job in db.scalars(query.offset(offset).limit(limit))
            ]

    def active_payloads(self) -> list[dict]:
        with self.sessions() as db:
            return [
                {**dict(job.payload), "job_id": job.job_id, "status": job.status}
                for job in db.scalars(
                    select(AgentJob).where(AgentJob.status.in_({"queued", "running"}))
                )
            ]

    def set_priority(self, job_id, priority, actor):
        with self.sessions.begin() as db:
            if db.get_bind().dialect.name == "sqlite":
                db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            job = db.get(AgentJob, job_id)
            if job is None or job.status != "queued" or type(priority) is not int or not 0 <= priority <= 9:
                return False
            payload = dict(job.payload)
            history = list(payload.get("priority_history", []))
            history.append({"at": utc_now().isoformat(), "actor": actor,
                            "previous": payload.get("priority", 0), "priority": priority})
            job.payload = {**payload, "priority": priority, "priority_history": history[-20:]}
            return True

    def claim_next(self, lease_seconds: int) -> tuple[str, dict] | None:
        now = utc_now()
        lease_id = uuid4().hex
        next_id = (
            select(AgentJob.job_id)
            .where(AgentJob.status == "queued")
            .order_by(func.coalesce(AgentJob.payload["priority"].as_integer(), 0).desc(),
                      AgentJob.created_at, AgentJob.job_id)
            .limit(1)
            .scalar_subquery()
        )
        claim = (
            update(AgentJob)
            .where(AgentJob.job_id == next_id, AgentJob.status == "queued")
            .values(
                status="running",
                started_at=now.isoformat(),
                expires_at=(now + timedelta(seconds=lease_seconds)).isoformat(),
                run_id=AgentJob.job_id,
                lease_id=lease_id,
            )
            .returning(AgentJob.job_id, AgentJob.payload, AgentJob.lease_id)
        )
        with self.sessions.begin() as db:
            row = db.execute(claim).first()
            if row is None:
                return None
            return (row.job_id, {**dict(row.payload), "_lease_id": row.lease_id})

    def finish(
        self, job_id: str, status: str, error: str | None = None,
        result: dict | None = None,
        clear_snapshot: bool = False,
        lease_id: str | None = None,
    ) -> None:
        with self.sessions.begin() as db:
            values = {
                "status": status,
                "error": error,
                "result": result,
                "finished_at": utc_now().isoformat(),
                "lease_id": None,
            }
            if clear_snapshot:
                job = db.get(AgentJob, job_id)
                if job is not None and "snapshot" in job.payload:
                    payload = dict(job.payload)
                    payload.pop("snapshot", None)
                    values["payload"] = payload
            query = update(AgentJob).where(AgentJob.job_id == job_id, AgentJob.status == "running")
            if lease_id is not None:
                query = query.where(AgentJob.lease_id == lease_id)
            db.execute(query.values(**values))

    def cancel(self, job_id: str) -> bool:
        with self.sessions.begin() as db:
            job = db.get(AgentJob, job_id)
            if job is None or job.status not in {"queued", "paused", "interrupted"}:
                return False
            payload = dict(job.payload)
            payload.pop("snapshot", None)
            result = db.execute(
                update(AgentJob)
                .where(AgentJob.job_id == job_id, AgentJob.status == job.status)
                .values(
                    status="cancelled",
                    payload=payload,
                    finished_at=utc_now().isoformat(),
                )
            )
            return result.rowcount == 1

    def pause(self, job_id: str) -> bool:
        """Pause a not-yet-claimed job without discarding its payload."""
        with self.sessions.begin() as db:
            result = db.execute(
                update(AgentJob)
                .where(AgentJob.job_id == job_id, AgentJob.status == "queued")
                .values(status="paused", finished_at=utc_now().isoformat())
            )
            return result.rowcount == 1

    def resume(self, job_id: str, *, paid_execution_authorized: bool = False) -> bool:
        """Requeue a paused job or an interrupted collaboration with its payload."""
        with self.sessions.begin() as db:
            job = db.get(AgentJob, job_id)
            if job is None or (
                job.status not in {"paused", "interrupted"}
                and not (job.status == "failed" and job.payload.get("job_type") == "artifact_pipeline")
            ):
                return False
            if job.status == "interrupted" and job.payload.get("job_type") not in {
                None, "collaboration", "artifact_pipeline",
            }:
                return False
            payload = dict(job.payload)
            if payload.get("job_type") == "artifact_pipeline":
                resume_count = payload.get("resume_count", 0)
                if isinstance(resume_count, bool) or not isinstance(resume_count, int) or resume_count < 0:
                    return False
                if resume_count >= 2:
                    return False
                payload["resume_count"] = resume_count + 1
            # Authorization belongs to a single resumed dispatch, never to the
            # durable job's historical payload.
            payload["paid_execution_authorized"] = bool(paid_execution_authorized)
            result = db.execute(
                update(AgentJob)
                .where(AgentJob.job_id == job_id, AgentJob.status == job.status)
                .values(
                    status="queued", started_at=None, finished_at=None, expires_at=None,
                    run_id=None, lease_id=None, error=None, result=None, payload=payload,
                )
            )
            return result.rowcount == 1

    def reassign_collaboration(
        self,
        job_id: str,
        agents: list[dict],
        synthesizer_provider: str | None = None,
        synthesizer_model: str | None = None,
    ) -> bool:
        """Replace model identities on a paused collaboration and audit the change."""
        with self.sessions.begin() as db:
            job = db.get(AgentJob, job_id)
            if (
                job is None
                or job.status not in {"paused", "interrupted"}
                or job.payload.get("job_type") not in {None, "collaboration"}
            ):
                return False
            payload = dict(job.payload)
            current_agents = payload.get("agents")
            if not isinstance(current_agents, list) or len(current_agents) != len(agents):
                return False
            if [item.get("role") for item in current_agents] != [item["role"] for item in agents]:
                return False
            current_synth_provider = payload.get("synthesizer_provider")
            current_synth_model = payload.get("synthesizer_model")
            if (synthesizer_provider is None) != (synthesizer_model is None):
                return False
            if synthesizer_provider is not None and not current_synth_provider:
                return False
            old_assignments = {
                "agents": [
                    {key: item.get(key) for key in ("role", "provider", "model")}
                    for item in current_agents
                ],
                "synthesizer_provider": current_synth_provider,
                "synthesizer_model": current_synth_model,
            }
            payload["agents"] = [dict(item) for item in agents]
            if synthesizer_provider is not None:
                payload["synthesizer_provider"] = synthesizer_provider
                payload["synthesizer_model"] = synthesizer_model
            history = payload.get("reassignment_history")
            history = list(history) if isinstance(history, list) else []
            history.append({
                "at": utc_now().isoformat(),
                "actor_id": get_current_principal_id(),
                "from": old_assignments,
                "to": {
                    "agents": [dict(item) for item in agents],
                    "synthesizer_provider": payload.get("synthesizer_provider"),
                    "synthesizer_model": payload.get("synthesizer_model"),
                },
            })
            payload["reassignment_history"] = history[-19:]
            job.payload = payload
            return True

    def reassign_pipeline_stages(self, job_id: str, assignments: list[dict]) -> bool:
        """Replace only incomplete stages of a recoverable pipeline and retain an audit trail."""
        if not isinstance(assignments, list) or not assignments or len(assignments) > 8:
            return False
        indexes = [item.get("stage_index") for item in assignments if isinstance(item, dict)]
        if (
            len(indexes) != len(assignments)
            or any(isinstance(value, bool) or not isinstance(value, int) for value in indexes)
            or len(set(indexes)) != len(indexes)
        ):
            return False
        with self.sessions.begin() as db:
            job = db.get(AgentJob, job_id)
            if (
                job is None or job.status not in {"paused", "interrupted", "failed"}
                or job.payload.get("job_type") != "artifact_pipeline"
                or isinstance(job.payload.get("resume_count", 0), bool)
                or not isinstance(job.payload.get("resume_count", 0), int)
                or job.payload.get("resume_count", 0) >= 2
            ):
                return False
            payload = dict(job.payload)
            stages = [dict(stage) for stage in payload.get("stages", [])]
            completed = list(payload.get("completed_stages", []))
            completed_indexes = {
                item.get("index") for item in completed if isinstance(item, dict)
            }
            old = []
            changed = []
            for assignment in assignments:
                index = assignment["stage_index"]
                model_id = assignment.get("model_id")
                provider = assignment.get("provider")
                if (
                    not isinstance(model_id, str) or not model_id.strip()
                    or not isinstance(provider, str) or not provider.strip()
                    or index in completed_indexes or index >= len(stages)
                ):
                    return False
                stage = stages[index]
                old.append({
                    "stage_index": index,
                    "provider": stage.get("provider"),
                    "model_id": stage.get("model_id"),
                })
                changed.append({
                    "stage_index": index,
                    "provider": provider,
                    "model_id": model_id,
                })
                stage["provider"] = provider
                stage["model_id"] = model_id
            payload["stages"] = stages
            history = payload.get("pipeline_reassignment_history")
            history = list(history) if isinstance(history, list) else []
            history.append({
                "at": utc_now().isoformat(),
                "actor_id": get_current_principal_id(),
                "from": old,
                "to": changed,
            })
            payload["pipeline_reassignment_history"] = history[-20:]
            job.payload = payload
            return True

    def recover_expired(self) -> list[tuple[str, dict]]:
        now = utc_now().isoformat()
        recovered = []
        with self.sessions.begin() as db:
            jobs = db.scalars(
                select(AgentJob).where(
                    AgentJob.status == "running", AgentJob.expires_at <= now,
                )
            )
            for job in jobs:
                payload = dict(job.payload)
                recovered.append((job.job_id, payload))
                payload.pop("snapshot", None)
                job.payload = payload
                job.status = "interrupted"
                job.lease_id = None
                job.error = (
                    "Worker lease expired; verified pipeline stages can be resumed."
                    if payload.get("job_type") == "artifact_pipeline"
                    else "Worker lease expired. Submit a new job to run it again."
                )
                job.finished_at = now
        return recovered


agent_job_repository = AgentJobRepository()
