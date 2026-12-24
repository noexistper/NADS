# NADS Project Handover

Updated: 2026-12-24

## Verified checkpoint

Provider adapter contract checks now prevent unimplemented capability flags from being reported as supported; full stream/cancel/report dispatch remains pending. Scoped provider/model/project budgets include recurring UTC lifetime, daily, and monthly windows, with additive schema/key migrations, atomic reservation links, automatic cap carry-forward, collision-safe arbitrary IDs, and retained prior-window usage.

The latest source work extends financial policy with additive persistent provider/model/project ceilings. Reservations are linked to all configured matching scopes and update them atomically with the global ceiling. Workspace-bound planning, artifact dispatch, file generation, repair, and lifecycle execution pass the workspace identifier into this gate. Unknown costs remain held across all scopes until operator reconciliation. Scoped budgets support recurring lifetime, daily, and monthly UTC windows; new windows inherit the latest configured cap while preserving prior usage records. Per-user budgets and project scope for generic non-workspace calls remain open work. A `ProviderManager` integration regression confirms an exhausted model scope prevents adapter dispatch. Latest full regression: **357 passed, 10 expected skips**.

- Branch: `main`
- Latest committed checkpoint: `5fb2119 Make periodic budget keys collision safe`; prior recurring-budget checkpoint: `c4f4edf`; adapter contract checkpoint: `e79454c`; financial dispatch checkpoint: `99fbcdd`; prior model evaluation checkpoint: `6fa3e13`.
- Latest full regression: **357 passed, 10 expected skips**. Financial scoped-budget tests: **14 passed**; provider-manager/adapter/custom-provider suite: **36 passed**; workspace/artifact/task-executor suite: **59 passed**. Live restricted Docker runtime tests: **9 passed**; Ollama `0.40.25` and Docker Engine `29.10.2` health checks responded. `node --check frontend/app.js` passed.
- Persistent artifact storage and central external-execution authorization are committed as `7dfc00d`. Lifecycle transition history has deduplicated persistent events and paged retrieval. Per-model pricing and reported/estimated/unknown execution costs persist in execution history. A declared text/plain artifact dispatch path validates contracts and consent and stores opaque output refs. Cost summaries separate reported, estimated, local API-fee and unknown records. A persistent global external-execution toggle and USD ceiling now gate provider dispatch with reservations, settlement, unknown-cost holds, operator reconciliation, and policy history; targeted financial/API/provider tests passed 92. No live paid-provider calls or downloads were made.
- Local concurrency policy remains one inference job. No paid calls or unauthorized downloads were used.
- Prior generated acceptance workspaces and failed Qwen evidence remain untouched.
- Workspace runtime source under `backend/app/workspaces/*.py` is tracked explicitly; the root user-data `workspaces/` directory and runtime images/databases remain ignored.
- Deterministic model evaluation snapshots now persist with deduplication and paged history. They are metadata/capability evidence and do not represent live benchmarks or model inference.

## Completion checklist

| Area | State | Verified implementation / outstanding work |
| --- | --- | --- |
| Existing provider execution | Implemented | Built-in local/cloud/Hugging Face/custom adapters, normalized execution, history and provider manager registration. Cloud live calls remain unverified in this phase. |
| Universal model registry | Partial | Dynamic IDs, open provider/runtime labels, custom capability keys, arbitrary input/output format labels, persistence, custom endpoint registration, and durable operator-managed selection preferences. Need duplicate deployment identity policy, per-user preferences, provenance and richer sync/reactivation history. |
| Discovery and execution compatibility | Partial | Discovery result, adapter registration, authentication configuration, cached connectivity and readiness are distinguishable. Discovery is not execution proof. Provider connectivity cache is not durable; model-level execution test evidence is limited. |
| Provider/runtime/plugin adapters | Partial | `BaseProvider` and `ProviderManager.register` are extension seams; workspace runtimes use a registry. Need explicit trusted plugin packaging/loading, streaming/cancel/resource/rate-limit contracts and external-agent adapter. No untrusted plugin auto-loading. |
| Capabilities and evaluation | Partial | Open vocabulary declarations, evidence-aware evaluation and custom task mapping extension exist. Need measured custom evaluations, unsupported state, persistent evidence/version/date/resource/cost history, authorization gates for paid benchmarking. |
| Selection and recommendations | Partial | Auto allocation, explicit pinned selection, persisted manual/recommend-confirm/authorized-auto modes, provider/model constraints and local-only enforcement. Need per-user/project scopes and explainable multi-factor team recommendations with alternatives and evidence. |
| General orchestration | Partial | Persistent collaboration/development jobs, configurable roles, bounded retries and recovery. Need generic dependency workflows, heterogeneous modality handover, conflict resolution, model replacement and full pause/resume/reassign controls. |
| Lifecycle and resources | Partial | Host/model/container/resource snapshots and admission limits exist. Lifecycle transitions and deterministic evidence-based model evaluation snapshots persist with deduplicated paged history. Provider evaluation, model residency decisions and provider rate-limit controls remain. |
| Financial controls | Partial | Per-model rates, reported/estimated/unknown accounting, persistent per-call reservations, cross-connection budget serialization, global spend policy, central per-request authorization and operator reconciliation are verified. Per-project/provider periods and richer cost evidence remain. |
| Multimodal execution and artifacts | Partial | Workspace artifact storage is persistent, scoped, bounded and hash-verified; declared text/plain adapter dispatch is available with explicit data-sharing consent and bounded string-schema/byte validation. Full JSON Schema, other types, conversions and multi-model handover remain. |
| Dashboard | Partial | Dynamic inventory, model lifecycle, provider state, tasks, collaborations, workspaces and histories. Financial policy, one-request approval, reservation visibility/reconciliation, and model-selection policy controls work. Multi-project relationship graph and broad pause/resume/cancel/reassign/replace controls remain. |
| Security and approvals | Partial | API scopes, endpoint validation, isolated workspace runtimes, dependency approvals and audit histories. Need plugin trust model, credential vault, prompt-injection controls, artifact ACLs and further egress/budget acceptance. |
| Acceptance | Partial | Deterministic regression and synthetic heterogeneous team tests; prior local language demos remain separate evidence. Need deterministic general-purpose dependency/artifact/recovery/security/control acceptance and explicitly authorized live Ollama check when needed. |
| Documentation and recovery | Partial | Roadmap/setup plus this handover. Need complete API/adapter/security/backup docs and durable persisted completion/recovery history. |

## Current task and order

1. Persist confirmed teams and provider/model-version measured evaluation provenance with additive changes; deterministic model evidence snapshots and global model-selection/financial policy histories are persisted.
2. Extend artifact support beyond text/plain with trusted schema/runtime adapters and explicit multi-model handover; the text path has bounded schema validation.
3. Add per-project/provider budgets. Global policy, serialized reservations, pricing, cost provenance and bounded dashboard summaries now exist. The central explicit paid-provider authorization gate is enforced on execution entry points and records decisions in execution history. The dashboard exposes one-request consent separately from the persistent policy and supports operator-gated reservation reconciliation. Model-selection policy constraints are persisted and enforced centrally.
4. Complete the adapter contract with trusted explicit plugin discovery and executable streaming/cancellation/resource/usage interfaces.
5. Extend persistent general-purpose dependency orchestration and dashboard lifecycle controls.
6. Complete resource/rate-limit governance and deterministic recovery/security/budget acceptance.
7. Run authorized local integration checks only when relevant; do not retry exhausted Qwen coding sessions.

## Safety and external blockers

- Never inspect `.env` contents or return credential material. Authentication APIs return state only.
- Do not make paid provider calls or download models/images/packages without explicit authorization.
- Do not auto-load untrusted plugins. Any future plugin discovery must use an explicit trust/allowlist boundary.
- Do not execute generated content on the host; retain isolated runtime and approval rules.
- Keep services loopback-bound and local inference concurrency at one.
- Live cloud usage, extra package/image acquisition, deployment and destructive data operations require authorization.
- No blocker prevents deterministic implementation and tests at this checkpoint.
