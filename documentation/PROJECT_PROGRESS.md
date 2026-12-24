# NADS Project Progress

Updated: 2026-12-24

## Overall completion

**Previous checkpoint estimate:** 61.13% (trusted artifact adapter registry)
**Current verified estimate:** 61.13% (61.125 weighted points)
**Remaining:** 38.88% (38.875 weighted points)

The estimate uses fixed weights that sum to 100. Each component has four acceptance criteria scored 0%, 25%, 50%, 75%, or 100% based on implementation and evidence. A criterion is complete only when its behavior exists and has automated or live evidence. Regression test counts do not directly increase completion. For a component, completion is the mean of its four criteria; overall completion is the sum of `weight × component completion`. The previous document's displayed total did not equal the sum of its component rows; that arithmetic was corrected in the last checkpoint. Financial reservations carry a stable one-way API-credential identity and per-credential ceilings; common execution APIs accept optional project scope, while remaining workflow and registry linkage is incomplete.

| Major component | Weight | Criterion scores (four equally weighted) | Component | Weighted points |
| --- | ---: | --- | ---: | ---: |
| Universal model registry | 12 | dynamic identity/provider/capabilities 100%; persistence 100%; lifecycle/config/preferences 50%; provenance/duplicate deployment handling 25% | 68.75% | 8.25 |
| Provider, runtime and plugin connectivity | 10 | common adapter contract 75% (optional interfaces and truthful implementation checks); discovery/auth/connectivity separation 50%; trusted plugin and external-agent protocol 0%; stream/cancel/resource/usage/pricing dispatch 75% (reported request limits are enforced when an adapter can provide verified remaining capacity; built-in usage/pricing implementations remain) | 50% | 5.00 |
| Lifecycle and execution readiness | 8 | independent snapshot dimensions 75%; non-invasive health observation 75%; durable lifecycle/evaluation history with deduplication and paging 75%; model-specific capability/authorization/resource readiness 25% | 62.5% | 5.00 |
| Generic I/O and artifact handling | 10 | extensible formats/contracts 75% (trusted injectable format adapters verified against an unknown synthetic type; external plugin onboarding remains); compatibility preflight 50%; persistent workspace-scoped, operator-gated, hash-verified artifact store 100%; text dispatch with consent, opaque refs and bounded schema/byte validation 100% | 81.25% | 8.13 |
| Capability evaluation and benchmarking | 8 | declared/inferred/verified evidence 75%; open capability registration 75%; custom measured evaluation history 25%; authorized multimodal/resource/cost evaluation 0% | 43.75% | 3.50 |
| Recommendations and user policies | 8 | automatic allocation evidence 50%; manual pinning 75%; recommend/confirm team 75%; persisted selection and external-execution/spend policies with audit history 75% | 68.75% | 5.50 |
| General-purpose orchestration | 10 | multi-model collaboration 75%; persistent jobs/recovery 75%; general dependency/artifact workflows 25%; dynamic controls/conflict/verification across modalities 25% (basic job pause/resume/cancel exists; replacement, reassignment, checkpoints and cross-modal conflict/verification remain) | 50% | 5.00 |
| Resource management | 8 | host/container monitoring/history 75%; resource admission/single inference 75%; provider limits/reservations/residency 25%; adaptive resource-aware concurrency 0% | 43.75% | 3.50 |
| Financial controls | 10 | token/rate metadata 50%; reported/estimated/unknown cost ledger with persistent per-execution records and bounded aggregate summary 100%; central explicit authorization on provider execution paths 100%; persistent global/provider/model/workspace/user lifetime, daily, and monthly ceilings, atomic reservations, credential attribution, reconciliation and history 75% (generic non-workspace project identity remains) | 81.25% | 8.13 |
| Unified dashboard | 6 | dynamic model/provider manager 75%; model lifecycle and team recommendation/confirmation 50%; live multi-project task graph and controls 25%; financial cost summary, reservation visibility and operator reconciliation 75% | 56.25% | 3.38 |
| Persistence, security and recovery | 6 | durable inventory/jobs/history 75%; API/operator/approval/isolation controls 75%; artifact scope, integrity and authorization controls 75%; broad failure/migration/recovery acceptance 25% | 62.5% | 3.75 |
| Acceptance, documentation and delivery | 4 | deterministic regression coverage 75%; local/live integration evidence 50%; accurate roadmap/setup/handover 75%; general-purpose acceptance and final audit 0% | 50% | 2.00 |
| **Total** | **100** |  |  | **61.13%** |

Overall completion increased by 0.625 points because the extensible formats criterion advanced from 50% to 75%: a trusted injectable registry routes an unknown synthetic content type through custom input/output adapters without core dispatcher changes. External plugin onboarding, full JSON Schema, binary/multimodal types and cross-model handover remain. This score change is based on acceptance evidence, not test count. This is not a claim of production readiness.

## Completed

- Universal registry accepts unknown model identities, custom provider/runtime labels and open-vocabulary capability names; records persist through SQLite.
- Synthetic heterogeneous providers and custom capabilities are covered by regression tests.
- Lifecycle snapshot separates inventory, configuration, authentication, cached connectivity, capabilities and readiness; it makes no provider call when viewed.
- Provider adapters expose protocol and operation metadata; team recommendations can be inspected and explicitly confirmed.
- Generic input/output format declarations, bounded envelopes, artifact-reference metadata and compatibility preflight exist.
- Persistent workspace-scoped artifact storage enforces per-artifact/workspace byte limits, SHA-256 and length checks on retrieval, operator-gated API access, opaque references and no delete route. A text/plain dispatch path negotiates declared input/output formats, requires explicit artifact data-sharing consent, verifies reference scope/hash and stores model output as an opaque artifact.
- Provider execution defaults to denying external providers unless explicitly authorized. Text, embeddings, image/audio/video, benchmarks, collaboration and workspace entry points carry the opt-in, and a persistent global external-call policy plus spend ceiling is also required. Reservations are made before dispatch, costs settle against them, and unknown costs hold reservations until operator reconciliation. Policy changes are durably attributed to the operator role. Background project automation remains local-only by default.
- The dashboard exposes a distinct operator-only, one-request external execution authorization control. The authorization is cleared as soon as an execution request is composed, and recommendation-only requests do not carry it.
- Persistent financial reservations use SQLite `BEGIN IMMEDIATE` around budget read/modify/write operations, so separate server connections cannot reserve against the same stale remaining balance. A two-repository concurrent reservation test verifies the spending ceiling.
- Operator-configured provider, model, and project/workspace budgets persist in additive tables and support recurring lifetime, daily, and monthly UTC windows. Each new daily/monthly window inherits the most recently configured cap; prior usage remains in history. The central external-call reservation checks each matching configured scope in the same transaction as the global policy. Workspace-bound generation, repair, planning, artifact dispatch, and lifecycle tasks supply their workspace scope. Settlement/reconciliation updates linked scopes; unknown costs hold all reservations. An additive migration preserves older scoped rows as lifetime records.
- Financial dashboard and protected API list and configure scoped ceilings. API tests verify read-only writes are denied. Reservations are attributed to a one-way hash of the authenticated API credential; operators can configure per-credential ceilings and read-only callers see only their own credential budget/reservations. Human account management, project identity propagation through remaining generic workflows, and project registry linkage remain unavailable.
- General execution API requests now accept an optional bounded `budget_scope_id` for text, streaming, embeddings, vision, audio transcription, speech and video; each provided scope is carried into the existing atomic reservation path. Workspace and collaboration scopes remain supported. Other workflow endpoints and durable project identity/registry integration remain incomplete.
- Financial dashboard now lists persisted external execution reservations and offers operator-only reconciliation for active or unknown-held reservations. Reconciliation requires an amount and explicit evidence basis; read-only users cannot submit it.
- Operator-managed model-selection policy persists selection mode, allowed providers, preferred and pinned model IDs, exclusions and local-only scope, with actor-attributed history. The allocator honors constraints/preferences, central provider execution fails closed if policy denies a model/provider, and manual/recommend-confirm modes require an explicit model/team before execution.
- Evidence-based evaluator snapshots are durably stored per model with a stable fingerprint, method, result and timestamp. Identical repeated assessments are deduplicated; changed capability/evaluation results create a new history item. Evaluation does not invoke inference, and the dashboard shows current evidence plus persisted history.
- The text/plain artifact adapter validates supported JSON-schema string constraints (`type`, `const`, `enum`, `minLength`, `maxLength`), input/output contract byte limits and media types. Artifact references require model-declared support; unsupported schema keywords fail closed before provider execution.
- Artifact dispatch also supports declared `structured_data:application/json` input and explicitly requested JSON output. JSON is serialized for the text provider transport, validated as JSON, and persisted as a typed artifact. Artifact-backed JSON input requires explicit sharing approval and the same workspace/hash checks as text.
- Artifact dispatch uses an injectable registry keyed by open-vocabulary content-kind and format labels. Built-in text and JSON adapters retain existing byte, contract, consent and integrity checks; a synthetic private format verifies trusted adapters can be registered without modifying the dispatch engine. Registration is in-process and does not dynamically import external plugin code.
- Operator-configured per-model USD rates feed a common cost accountant. Execution records distinguish provider-reported, rate-based estimated, local API-fee and unknown costs; token/rate/cost evidence is persisted in execution history when recording is enabled. A bounded aggregate summary separates each cost basis and is visible in the dashboard.
- Existing isolated Python/JavaScript/TypeScript/Rust runtimes, collaboration queues, API scopes, resource monitor and operator gates are preserved.
- `BaseProvider` exposes optional streaming, cancellation, resource, usage, and pricing report interfaces. `adapter_contract()` warns when an adapter declares a capability without implementing its interface; third-party plugins are not automatically loaded.
- ProviderManager dispatches normalized streaming start/delta/completed/failed events, enforces the existing external authorization and financial reservation gates, caps stream event and output size, persists a final execution record, and routes operator cancellation to active provider streams. Ollama implements newline-delimited local generation streaming; OpenAI implements Responses SSE streaming. Both normalize text deltas, token counts and completion metadata. Manager-level cancellation closes a stream even without a provider-side cancellation method; provider-side cancellation is best-effort and bounded. Operator-only provider resource/usage/pricing report routes verify declared adapter support and bound/redact returned data. Synthetic adapters verify these dispatch paths; other built-in providers do not yet implement stream/report operations.
- API responses preserve distinct provider rate-limit errors as HTTP 429 across provider-backed execution routes. An exhausted or indeterminate adapter report still blocks dispatch before model execution; other authorization denials remain HTTP 403.
- General persistent agent jobs now expose operator-gated pause, resume, and cancel controls in the API and dashboard. Running pause/cancel reaches the worker task boundary. Resume requeues from the beginning rather than claiming a mid-inference checkpoint; external-provider resume requires fresh explicit authorization and does not reuse the previous job's authorization bit.

## Partially implemented

- Provider/runtime/plugin registration works through existing adapter registries. Local Ollama streaming/resource reports and manager-level cancellation are verified. ProviderManager blocks dispatch when a rate-reporting adapter says capacity is exhausted or cannot establish remaining request capacity. Providers that do not implement rate reporting remain unenforced by provider-specific limits. Trusted package discovery, external-agent contracts, and built-in usage/pricing reports remain.
- Model lifecycle transitions and evidence-based model-evaluation snapshots persist with deduplication and paged retrieval. Provider evaluation history, measured evaluation provenance and per-user selection/privacy policy history remain incomplete.
- Selection and financial policies are global operator-managed settings because current authentication identifies role, not individual users. Per-user and per-project preference scopes, privacy/data-sharing policies and revocation history remain incomplete.
- Artifact dispatch supports declared text/plain and structured application/json formats. General JSON Schema, binary/multimodal adapters, format conversion, custom adapter registration and model-to-model handover are not implemented.
- Global and provider/model/project-workspace/user-credential ceilings are persistent and audited, with pre-execution reservations, cross-connection serialization, and operator reconciliation in API and dashboard. Common generic execution endpoints accept explicit project scope; other workflow APIs, project registry linkage, and per-user model-selection/privacy policies remain.
- Resource admission and local single-inference safety exist; adaptive multi-provider concurrency and residency management remain.
- Existing dashboards expose actual API-backed functions but do not yet provide the full live multi-project control centre.

## Pending milestones

1. Add registered extensible artifact adapters, full schema validation, additional typed/multimodal formats, and explicit model-to-model handover; never convert binary content implicitly. Text and JSON dispatch are available, with JSON schema validation limited to the existing text string subset.
2. Extend durable lifecycle history to provider/model evaluation evidence; add per-user policy changes and approvals as an auditable timeline.
3. Extend global selection policy with user/project/provider scopes, privacy/data-sharing policy and revocation; global constraints and per-request external execution authorization are enforced.
4. Add user-aware budgets and propagate reliable project identity through remaining non-workspace workflow APIs and project registry linkage; common execution APIs, collaboration, and provider/model/workspace lifetime, daily, and monthly budgets are implemented.
5. Trusted explicit plugin mechanism, external-agent interfaces, provider-specific admission for adapters without reports, and more built-in adapter implementations for provider features.
6. General-purpose task graph, typed artifact handover, conflict handling and live dashboard controls.
7. Deterministic security/resource/budget/recovery acceptance, authorized local Ollama integration, final audit and delivery documentation.

## Current milestone

Text and declared JSON artifact dispatch, trusted custom adapter registration, provider-reported request admission with HTTP 429 mapping, local Ollama and OpenAI streaming, resident-resource reporting, manager-level cancellation, dashboard resource polling, persistent job controls, credential-scoped financial attribution, and project budget attribution for multi-model collaborations are verified. Common text/stream/multimodal execution APIs now accept optional project budget scope and pass it into atomic reservations. Paid execution authorization reaches collaboration decomposition, each agent, and synthesis; each stage also carries project scope. External plugin onboarding, JSON schemas beyond the bounded text string subset, binary/multimodal artifact adapters, remaining workflow project attribution, durable project registry linkage, and cross-model handover remain open. Artifact/I/O/API/custom-adapter/JSON-null targeted tests: **17 passed**; provider streaming/manager/API targeted tests: **44 passed**; provider/finance/execution targeted tests: **47 passed**; project attribution API/finance/orchestration targeted tests: **43 passed**; latest full regression: **381 passed, 10 expected skips**. `node --check frontend/app.js` and `git diff --check` passed. Live Ollama resource reporting showed zero resident models; no inference was started. Pause/resume still restarts a collaboration from the beginning. Next work: typed artifact handover between heterogeneous models, remaining workflow project attribution, workflow recovery, trusted plugin onboarding, and live dashboard controls.

## Test and integration status

- Regression at original directive checkpoint: **317 passed, 10 expected skips**.
- Latest targeted selection-policy/allocator/orchestration/financial/execution regression: **52 passed**. Latest financial repository/API subset: **7 passed**.
- Latest targeted model-evaluation/lifecycle/allocator/API-security regression: **17 passed**, including concurrent deduplication.
- Provider dispatch/API/security tests: **47 passed** at the provider-dispatch checkpoint; targeted provider manager/API tests: **16 passed**; targeted persistent job/control tests: **31 passed**; targeted auth/finance/job batch: **55 passed**; targeted stream/provider batch: **42 passed**; targeted dashboard/provider tests: **19 passed**; targeted orchestration/job/migration tests: **52 passed**. Latest artifact/I/O/API/custom-adapter/JSON-null suite: **17 passed**; provider adapter/stream suite: **44 passed**; latest provider/finance/execution suite: **47 passed**. Project attribution API/finance/orchestration targeted suite: **43 passed**. Latest full regression: **381 passed, 10 expected skips**. Financial scoped-budget suite: **14 passed**. Live Docker runtime smoke: **9 passed** at the earlier checkpoint. Live Ollama resource report succeeded with zero resident models; no inference was started. `node --check frontend/app.js` and `git diff --check` passed.
- No paid provider requests, model/image/dependency downloads, or deployment were performed.

## Latest Git checkpoint

- Latest verified implementation checkpoint: `8ede5a2 Accept explicit JSON null input`; latest full regression: 381 passed, 10 expected skips. OpenAI stream checkpoint `1070aa9` remains preserved.
- Latest documentation checkpoint: `7dc4104 Document extensible artifact adapters`; this streaming and JSON-null update is pending.
- Parent checkpoint: `928f405 Record universal I/O handover checkpoint`.
- Branch: `main`; no remote push or deployment was performed.
- No remote push or deployment was performed.

## Known limitations and blockers

- Full schema validation, binary/multimodal adapters, conversions, custom adapter registration and cross-agent handover are pending; JSON dispatch is currently bounded to declared JSON media and valid JSON without full schema enforcement.
- Central per-request authorization is enforced and auditable. Per-model pricing and cost accounting plus global/provider/model/workspace/user-credential lifetime, daily, and monthly reservations and reconciliation are implemented. Common generic execution requests can supply a project scope, but remaining workflow endpoints and durable project registry linkage are unavailable. No paid calls were made.
- Lifecycle transition history, model-evaluation snapshots and global model-selection/financial policy histories are persistent. Per-user policy identities, measured/custom evaluation evidence provenance and privacy/data-sharing policy timelines are not yet implemented.
- User accounting is keyed to the SHA-256 digest of the configured bearer credential, not to a human account. Sharing one credential shares a budget, and rotating a credential creates a new budget identity; there is no user provisioning or budget migration workflow.
- Generic content schemas do not yet support full JSON Schema validation or perform conversions.
- Existing cloud live-provider and failed software-development acceptance evidence remain as documented; exhausted Qwen runs will not be repeated.
- No external blocker prevents deterministic implementation. Live paid-provider validation, external downloads and deployment remain authorization-gated.

## Production readiness

**Not production-ready.** Significant work remains in per-user workspace artifact ACLs, human account management, complete project attribution, trusted plugin boundaries, durable model-selection/privacy policy, multimodal artifact dispatch, general workflow recovery, rate-limit governance, live provider feature verification, and end-to-end security acceptance.
