"""Fit existing allocation candidates to a typed graph without running inference."""
from pydantic import BaseModel, Field

from app.intelligence.io_compatibility import io_compatibility_evaluator
from app.intelligence.model_allocator import model_allocator
from app.intelligence.model_registry import model_registry
from app.security.api_key import get_current_principal_id
from app.database.financial_policy_repository import FinancialPolicyError, financial_policy_repository
from app.workspaces.artifact_dispatch import ArtifactDispatchError


class StageGoal(BaseModel):
    model_config = {"extra": "forbid"}
    role: str | None = Field(None, max_length=100)
    output_format: str = Field(min_length=1, max_length=120)
    output_content_kind: str = Field(min_length=1, max_length=80)
    voice: str | None = Field(None, max_length=128)
    capabilities: list[str] = Field(default_factory=list, max_length=16)
    benchmark: str | None = Field(None, max_length=100)
    depends_on: list[int] = Field(default_factory=list, max_length=3)
    pinned: str | None = Field(None, max_length=512)
    require_agreement: bool = False


class TeamGoal(BaseModel):
    model_config = {"extra": "forbid"}
    input_format: str = Field(min_length=1, max_length=120)
    input_content_kind: str = Field(min_length=1, max_length=80)
    stages: list[StageGoal] = Field(min_length=2, max_length=8)
    local_only: bool = True
    min_context_length: int | None = Field(None, ge=1, le=10000000)
    project_id: str | None = Field(None, min_length=1, max_length=512)


async def recommend_team(goal, service, benchmarks):
    graph = service.validate_stage_dependencies(len(goal.stages), [s.depends_on for s in goal.stages])
    manager = service.providers
    owner = get_current_principal_id()
    policy = (
        model_allocator.selection_policy_repository.get_policy(owner, project_id=goal.project_id)
        if goal.project_id is not None else model_allocator.selection_policy_repository.get_policy(owner)
    )
    preferred = policy["preferred_model_ids"]
    teams = []
    different = {}
    samples = {}
    for stage in goal.stages:
        if stage.require_agreement:
            if len(stage.depends_on) < 2 or len({goal.stages[i].output_format for i in stage.depends_on}) != 1:
                raise ArtifactDispatchError("Independent agreement requires matching parent formats.")
            for i in stage.depends_on:
                different.setdefault(i, set()).update(set(stage.depends_on) - {i})
    for index, stage in enumerate(goal.stages):
        parents = graph[index]
        inputs = [(goal.stages[i].output_content_kind, goal.stages[i].output_format) for i in parents]
        inputs = inputs or [(goal.input_content_kind, goal.input_format)]
        kinds = [kind for kind, _ in inputs]
        target = service._adapter_for(stage.output_content_kind, stage.output_format)
        if not getattr(target, "supports_output", True):
            raise ArtifactDispatchError("No output transport for this target.")
        operation = {"audio": "speech_generation", "video": "video_generation", "embedding": "embeddings"}.get(
            target.content_kind, "audio_transcription" if "audio" in kinds else "generation")
        candidates = model_allocator.allocate(
            stage.capabilities, preferred_model_id=stage.pinned,
            min_context_length=goal.min_context_length, required_operation=operation,
            require_execution_adapter=True, include_candidates=True,
            project_id=goal.project_id,
        )["candidates"]
        scored = []
        measured = {r["model_id"]: r for r in benchmarks.compare(
            [c["model_id"] for c in candidates], category=stage.benchmark, owner_id=owner,
        )} if stage.benchmark else {}
        for candidate in candidates:
            mid = candidate["model_id"]
            model = model_registry.get(mid)
            provider = manager.get_provider(candidate["provider"])
            if not model or not provider or manager.recent_availability(model.provider) is False:
                continue
            local = provider.execution_scope == "local"
            if goal.local_only and not local:
                continue
            if goal.project_id:
                try:
                    financial_policy_repository.authorize_project(
                        project_id=goal.project_id, user_id=owner,
                        provider=model.provider, model_id=mid, external=not local,
                    )
                except FinancialPolicyError:
                    continue
            if io_compatibility_evaluator.evaluate(model, [f for _, f in inputs], [target.format])["state"] != "compatible":
                continue
            try:
                manager._verify_extension(provider)
                if provider.authentication_status() == "required":
                    continue
                service.check_operation(model, kinds, target.content_kind, target.format, stage.voice)
                for direction, formats in (("input", inputs), ("output", [(target.content_kind, target.format)])):
                    for kind, fmt in formats:
                        adapter = service._adapter_for(kind, fmt)
                        contract = service._contract(model, direction, fmt)
                        if direction == "input" and not (contract and contract.supports_artifact_reference):
                            raise ArtifactDispatchError("Input lacks reference support.")
                        if contract and contract.media_type not in (None, adapter.media_type):
                            raise ArtifactDispatchError("Media type mismatch.")
                        adapter.validate_contract(service, contract, direction)
            except (ArtifactDispatchError, PermissionError):
                continue
            control = getattr(manager, "runtime_control", None)
            availability = manager.recent_availability(model.provider)
            if control and mid not in samples:
                try:
                    samples[mid] = await control.assess(provider, mid, control.policy(model.provider),
                                                        goal.min_context_length or 2048)
                except (RuntimeError, ValueError, OSError, TimeoutError):
                    samples[mid] = {"eligible": False}
            resource = samples.get(mid, {})
            if resource.get("eligible") is False:
                continue
            stats = measured.get(mid, {})
            quality, delay = stats.get("average_score_percent"), stats.get("average_duration_ms")
            price = (model.cost_per_million_input_tokens, model.cost_per_million_output_tokens)
            cost = 0 if local else sum(price) if None not in price else None
            evidence = {name: model.capability_evidence_status(name) for name in stage.capabilities}
            if any(status not in {"declared", "verified"} for status in evidence.values()):
                continue
            rank = (preferred.index(mid) if mid in preferred else len(preferred), availability is not True,
                    -quality if quality is not None else 1, -list(evidence.values()).count("verified"),
                    not resource.get("loaded"), cost is None, cost or 0, delay is None, delay or 0, mid)
            scored.append((rank, dict(model_id=mid, provider=model.provider, operation=operation, evidence=evidence,
                                       availability=availability, local=local, resource=resource, benchmark=stats,
                                       input_output_rates_usd=price, context=candidate["context_length"],
                                       reasons=candidate["reasons"] + ["Compatible artifact references and output transport."])))
        scored.sort(key=lambda item: item[0])
        if not scored:
            raise ArtifactDispatchError(f"No eligible compatible model for stage {index + 1}. Check its contracts, policy and resources.")
        teams.append([item for _, item in scored])

    # At most eight slots. Prefer constrained roles first to avoid starving a pinned verifier.
    chosen = {}
    remaining = 4096
    order = sorted(range(len(teams)), key=lambda i: len(teams[i]))

    def assign(offset):
        nonlocal remaining
        if offset == len(order):
            return True
        i = order[offset]
        for option in teams[i]:
            remaining -= 1
            if remaining < 0:
                return False
            if any(chosen.get(j, {}).get("model_id") == option["model_id"] for j in different.get(i, ())):
                continue
            chosen[i] = option
            if assign(offset + 1):
                return True
            chosen.pop(i)
        return False

    if not assign(0):
        raise ArtifactDispatchError("Could not allocate distinct verification models within the search budget.")
    return {"confirmation_required": True, "stages": [
        dict(index=i, role=stage.role or chosen[i]["operation"], depends_on=graph[i],
             selected=chosen[i], eligible_count=len(teams[i])) for i, stage in enumerate(goal.stages)
    ]}
