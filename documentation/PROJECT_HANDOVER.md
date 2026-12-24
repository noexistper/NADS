# NADS Project Handover

Updated: 2026-12-24

## Verified checkpoint

Typed workspace artifact dispatch supports declared `text/plain` and `application/json` inputs/outputs. The bounded sequential pipeline passes each persisted output to the next compatible model as an opaque artifact reference. JSON input is serialized over the existing text provider contract; output must parse as JSON before it is persisted as an `application/json` artifact. Artifact-backed input requires explicit data-sharing approval and workspace/hash validation. Generic trusted adapter registration is available in-process. Full JSON Schema, binary/multimodal conversion and durable pipeline recovery remain unimplemented.

Provider adapter contract checks prevent false support claims. ProviderManager enforces reported request capacity before text, streaming, embedding, transcription, speech and video dispatch: declared rate reporters must provide non-negative integer `remaining_requests`, and zero/unknown capacity fails closed. Providers without the optional report retain current behavior; no built-in adapter supplies request capacity, and this is not a configured local quota. Ollama provides newline-delimited streaming with usage/timing normalization and `/api/ps` resident model/VRAM reports. The live local report currently shows zero resident models. Manager-level cancellation closes streams even without provider-side cancellation; adapter cancellation is a bounded best-effort optimization. External stream requests retain per-request approval and global/scoped reservations. Operator-only stream/report routes are exposed, and provider cards include report controls. Other built-in providers do not yet advertise streaming/report operations; synthetic adapters verify generic report paths. Scoped provider/model/project budgets include recurring UTC lifetime, daily, and monthly windows with collision-safe keys and retained history.

A deterministic platform acceptance exercises recommend (provider call count stays zero), explicit team confirmation, persistent queueing, operator pause, assignment replacement, resume, synthetic agent/synthesis execution, and result inspection. Read-only controls remain denied. A separate bounded artifact pipeline now hands persisted typed text/JSON outputs between compatible models after explicit data-sharing consent; each stage remains under ordinary provider authorization and budget enforcement. Neither feature establishes live cloud, multimodal, or production acceptance.

ProviderManager now rejects a second adapter for an occupied normalized provider ID unless trusted application code sets `replace=True`; registration of the identical object is idempotent. This avoids silent adapter takeover and does not dynamically load plugins.

OpenAI Responses SSE streaming is now normalized through the same provider stream contract as Ollama: text deltas, input/output token counts, finish status and bounded response metadata. Verification used mocked HTTP events only; no cloud request was sent. JSON inline `null` is also treated as an explicit payload while serialized artifact references remain valid.

Artifact dispatch now uses an injectable adapter registry keyed by open content-kind and format labels. Built-in text and JSON adapters retain the previous validation and approval behavior; a synthetic custom format passes through the registry without changing the dispatcher. Adapters are trusted in-process implementations; external package loading and plugin sandboxing are not implemented.

Financial policy provides persistent provider/model/project/user-credential ceilings and links reservations to all configured scopes. Reservations store a one-way hash of the authenticated API credential, and queued jobs restore that identity for accounting. Workspace-bound model calls carry server-selected project scope; collaboration and common text/stream/multimodal execution APIs can carry an optional project scope, while all calls are also attributed to the authenticated credential. Unknown cost holds reservations until operator reconciliation. Provider stream, cancellation and bounded/redacted report dispatch are verified. General persistent jobs have operator pause/resume/cancel controls; collaboration resume reuses completed agent stages, retries unfinished or failed stages, and requires fresh external authorization. Paused/interrupted collaboration jobs support audited participant/synthesizer reassignment; completed agent stages are immutable. Project registry linkage and attribution on remaining workflow APIs, plus human account management, remain open.

Provider-reported request capacity is checked before all six provider execution families. A declared reporter must return `remaining_requests`; zero, malformed, or failed reports deny that dispatch. This is conditional on adapter reporting and does not supply a local quota for adapters without the feature. The dashboard now polls resource reports every 15 seconds for locally scoped providers with declared resource-report support while an operator is connected and the dashboard is visible.

Multi-model collaboration requests accept an optional `budget_scope_id`. The scope is used by the decomposition/planning step, each agent call, and synthesis, is persisted in collaboration history, and survives through the queued-job payload. Existing collaborations without an ID retain current behavior. Common execution endpoints now also accept an optional `budget_scope_id`; other workflow endpoints still need project-scope propagation.

The explicit paid-execution authorization flag is forwarded through the collaboration planner, agent calls, and synthesis. This preserves the existing per-request approval across every stage of a multi-model run.

Common text, stream, embedding, vision, audio transcription, speech, video, benchmark and objective-execution requests accept optional `budget_scope_id`; when provided it flows into the existing atomic project-scope reservation and settlement. Workspace scopes continue to be selected server-side. Other workflow APIs and durable project registry linkage still need attribution propagation.

- Branch: `main`
- Latest implementation checkpoint: `1d9b4c0 Add secure typed model handover pipeline`; rate-limit, financial, registry and artifact checkpoints remain preserved. The project environment is `backend/venv`.
- Latest targeted artifact pipeline/API suite: **17 passed**. Latest full regression: **387 passed, 10 expected skips**. Provider adapter/stream suite: **44 passed**; provider/finance/execution tests: **47 passed**; collaboration recovery/job/database/reassignment suite: **54 passed**; project attribution API/finance/orchestration tests: **43 passed**. Live restricted Docker runtime tests: **9 passed** at the earlier checkpoint; live Ollama resource report showed zero resident models.
- Overall weighted completion is **62.63%** (previous checkpoint: **62.00%**); **37.37%** remains. General dependency/artifact workflow evidence advanced to 50% based on typed sequential text/JSON handover with contract preflight, explicit sharing approval and operator-gated API coverage. Durable graph/pipeline recovery, multimodal adapters, live cloud, final security acceptance, and broader project ownership remain. Deterministic general-purpose recommendation/confirmation/queue acceptance is still 25%.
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
| Provider/runtime/plugin adapters | Partial | `BaseProvider` and `ProviderManager` expose capability-checked streaming/cancel/resource/usage/pricing/rate-limit report interfaces and dispatch; provider-reported remaining request capacity is enforced. Ollama implements local streaming and resident-resource reports, which are polled by the dashboard. Custom protocol/provider IDs remain open. Need configurable quotas for adapters without reports, trusted plugin onboarding, external-agent adapters, and more built-in stream/report implementations. No untrusted plugin auto-loading. |
| Capabilities and evaluation | Partial | Open vocabulary declarations, evidence-aware evaluation and custom task mapping extension exist. Need measured custom evaluations, unsupported state, persistent evidence/version/date/resource/cost history, authorization gates for paid benchmarking. |
| Selection and recommendations | Partial | Auto allocation, explicit pinned selection, persisted manual/recommend-confirm/authorized-auto modes, provider/model constraints and local-only enforcement. Need per-user/project scopes and explainable multi-factor team recommendations with alternatives and evidence. |
| General orchestration | Partial | Persistent collaboration/development jobs, configurable roles, bounded retries and recovery. General jobs now have operator pause/resume/cancel routes. Running pause cancels the current job and resume reruns it from the beginning with fresh external authorization; checkpoints, model replacement, reassignment, generic dependency workflows and heterogeneous modality handover remain. |
| Lifecycle and resources | Partial | Host/model/container/resource snapshots and admission limits exist. Lifecycle transitions and deterministic evidence-based model evaluation snapshots persist with deduplicated paged history. Provider evaluation, model residency decisions and enforceable provider rate-limit controls remain. |
| Financial controls | Partial | Per-model rates, reported/estimated/unknown accounting, persistent per-call reservations, cross-connection budget serialization, global/provider/model/project/user-credential lifetime/daily/monthly ceilings, central per-request authorization and operator reconciliation are implemented. Credential IDs are one-way key hashes, not human accounts. Generic workflow project attribution remains. |
| Multimodal execution and artifacts | Partial | Workspace artifact storage is persistent, scoped, bounded and hash-verified; declared text/plain adapter dispatch is available with explicit data-sharing consent and bounded string-schema/byte validation. Full JSON Schema, other types, conversions and multi-model handover remain. |
| Dashboard | Partial | Dynamic inventory, model lifecycle, provider state, tasks, collaborations, workspaces and histories. Financial policy, one-request approval, reservation visibility/reconciliation, and model-selection policy controls work. Multi-project relationship graph and broad pause/resume/cancel/reassign/replace controls remain. |
| Security and approvals | Partial | API scopes, endpoint validation, isolated workspace runtimes, dependency approvals and audit histories. Need plugin trust model, credential vault, prompt-injection controls, artifact ACLs and further egress/budget acceptance. |
| Acceptance | Partial | Deterministic regression and synthetic heterogeneous team tests; prior local language demos remain separate evidence. Need deterministic general-purpose dependency/artifact/recovery/security/control acceptance and explicitly authorized live Ollama check when needed. |
| Documentation and recovery | Partial | Roadmap/setup plus this handover. Need complete API/adapter/security/backup docs and durable persisted completion/recovery history. |

## Current task and order

1. Extend informational rate-limit reports into policy-aware request admission. Keep discovery separate from execution proof and deny unsupported/unknown limit states safely.
2. Add trusted explicit provider/runtime/plugin onboarding and external-agent interop without auto-loading packages.
3. Extend typed artifact contracts and secure multi-model handover beyond text/plain.
4. Add reliable project attribution for generic workflows; credential-scoped budgets, reservation attribution, atomic enforcement and no-paid-call defaults are verified.
5. Expand team replacement/reassignment, dependency orchestration and durable failure recovery; make resume checkpoint-aware where safe.
6. Improve resource residency, reuse, idle detection, safe unloading and resource-aware scheduling under the current one-inference laptop policy.
7. Complete dashboard controls, deterministic general-purpose acceptance, security verification and final project audit.
8. Run authorized local integration checks only when relevant; do not retry exhausted Qwen coding sessions.

## Safety and external blockers

- Never inspect `.env` contents or return credential material. Authentication APIs return state only.
- Do not make paid provider calls or download models/images/packages without explicit authorization.
- Do not auto-load untrusted plugins. Any future plugin discovery must use an explicit trust/allowlist boundary.
- Do not execute generated content on the host; retain isolated runtime and approval rules.
- Keep services loopback-bound and local inference concurrency at one.
- Live cloud usage, extra package/image acquisition, deployment and destructive data operations require authorization.
- No blocker prevents deterministic implementation and tests at this checkpoint.
