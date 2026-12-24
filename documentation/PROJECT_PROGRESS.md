# NADS Project Progress

Updated: 2026-12-24

## Overall completion

**Previous checkpoint estimate:** 59.88% (local resource dashboard polling)
**Current verified estimate:** 59.88% (59.875 weighted points; collaboration budget attribution did not complete another full weighted criterion)
**Remaining:** 40.13% (40.125 weighted points)

The estimate uses fixed weights that sum to 100. Each component has four acceptance criteria scored 0%, 25%, 50%, 75%, or 100% based on implementation and evidence. A criterion is complete only when its behavior exists and has automated or live evidence. Regression test counts do not directly increase completion. For a component, completion is the mean of its four criteria; overall completion is the sum of `weight × component completion`. The previous document's displayed total did not equal the sum of its component rows; that arithmetic was corrected in the last checkpoint. Financial reservations now carry a stable one-way API-credential identity and support per-credential ceilings; project identity for generic workflows remains incomplete.

| Major component | Weight | Criterion scores (four equally weighted) | Component | Weighted points |
| --- | ---: | --- | ---: | ---: |
| Universal model registry | 12 | dynamic identity/provider/capabilities 100%; persistence 100%; lifecycle/config/preferences 50%; provenance/duplicate deployment handling 25% | 68.75% | 8.25 |
| Provider, runtime and plugin connectivity | 10 | common adapter contract 75% (optional interfaces and truthful implementation checks); discovery/auth/connectivity separation 50%; trusted plugin and external-agent protocol 0%; stream/cancel/resource/usage/pricing dispatch 75% (reported request limits are enforced when an adapter can provide verified remaining capacity; built-in usage/pricing implementations remain) | 50% | 5.00 |
| Lifecycle and execution readiness | 8 | independent snapshot dimensions 75%; non-invasive health observation 75%; durable lifecycle/evaluation history with deduplication and paging 75%; model-specific capability/authorization/resource readiness 25% | 62.5% | 5.00 |
| Generic I/O and artifact handling | 10 | extensible formats/contracts 50%; compatibility preflight 50%; persistent workspace-scoped, operator-gated, hash-verified artifact store 100%; text/plain dispatch with consent, opaque refs and bounded schema/byte validation 75% | 68.75% | 6.88 |
| Capability evaluation and benchmarking | 8 | declared/inferred/verified evidence 75%; open capability registration 75%; custom measured evaluation history 25%; authorized multimodal/resource/cost evaluation 0% | 43.75% | 3.50 |
| Recommendations and user policies | 8 | automatic allocation evidence 50%; manual pinning 75%; recommend/confirm team 75%; persisted selection and external-execution/spend policies with audit history 75% | 68.75% | 5.50 |
| General-purpose orchestration | 10 | multi-model collaboration 75%; persistent jobs/recovery 75%; general dependency/artifact workflows 25%; dynamic controls/conflict/verification across modalities 25% (basic job pause/resume/cancel exists; replacement, reassignment, checkpoints and cross-modal conflict/verification remain) | 50% | 5.00 |
| Resource management | 8 | host/container monitoring/history 75%; resource admission/single inference 75%; provider limits/reservations/residency 25%; adaptive resource-aware concurrency 0% | 43.75% | 3.50 |
| Financial controls | 10 | token/rate metadata 50%; reported/estimated/unknown cost ledger with persistent per-execution records and bounded aggregate summary 100%; central explicit authorization on provider execution paths 100%; persistent global/provider/model/workspace/user lifetime, daily, and monthly ceilings, atomic reservations, credential attribution, reconciliation and history 75% (generic non-workspace project identity remains) | 81.25% | 8.13 |
| Unified dashboard | 6 | dynamic model/provider manager 75%; model lifecycle and team recommendation/confirmation 50%; live multi-project task graph and controls 25%; financial cost summary, reservation visibility and operator reconciliation 75% | 56.25% | 3.38 |
| Persistence, security and recovery | 6 | durable inventory/jobs/history 75%; API/operator/approval/isolation controls 75%; artifact scope, integrity and authorization controls 75%; broad failure/migration/recovery acceptance 25% | 62.5% | 3.75 |
| Acceptance, documentation and delivery | 4 | deterministic regression coverage 75%; local/live integration evidence 50%; accurate roadmap/setup/handover 75%; general-purpose acceptance and final audit 0% | 50% | 2.00 |
| **Total** | **100** |  |  | **59.88%** |

Rounded project estimate remains **59.88%** because this checkpoint added live local provider-resource polling without satisfying another complete weighted acceptance criterion. The 40.13% remaining work is unchanged. Adapters without rate reports still have no provider-specific request quota, and trusted plugins, other built-in adapter feature support, and broader orchestration acceptance remain. This is not a claim of production readiness.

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
- Financial dashboard and protected API list and configure scoped ceilings. API tests verify read-only writes are denied. Reservations are attributed to a one-way hash of the authenticated API credential; operators can configure per-credential ceilings and read-only callers see only their own credential budget/reservations. Human account management and project identity for generic non-workspace workflows remain unavailable.
- Financial dashboard now lists persisted external execution reservations and offers operator-only reconciliation for active or unknown-held reservations. Reconciliation requires an amount and explicit evidence basis; read-only users cannot submit it.
- Operator-managed model-selection policy persists selection mode, allowed providers, preferred and pinned model IDs, exclusions and local-only scope, with actor-attributed history. The allocator honors constraints/preferences, central provider execution fails closed if policy denies a model/provider, and manual/recommend-confirm modes require an explicit model/team before execution.
- Evidence-based evaluator snapshots are durably stored per model with a stable fingerprint, method, result and timestamp. Identical repeated assessments are deduplicated; changed capability/evaluation results create a new history item. Evaluation does not invoke inference, and the dashboard shows current evidence plus persisted history.
- The text/plain artifact adapter validates supported JSON-schema string constraints (`type`, `const`, `enum`, `minLength`, `maxLength`), input/output contract byte limits and media types. Artifact references require model-declared support; unsupported schema keywords fail closed before provider execution.
- Operator-configured per-model USD rates feed a common cost accountant. Execution records distinguish provider-reported, rate-based estimated, local API-fee and unknown costs; token/rate/cost evidence is persisted in execution history when recording is enabled. A bounded aggregate summary separates each cost basis and is visible in the dashboard.
- Existing isolated Python/JavaScript/TypeScript/Rust runtimes, collaboration queues, API scopes, resource monitor and operator gates are preserved.
- `BaseProvider` exposes optional streaming, cancellation, resource, usage, and pricing report interfaces. `adapter_contract()` warns when an adapter declares a capability without implementing its interface; third-party plugins are not automatically loaded.
- ProviderManager dispatches normalized streaming start/delta/completed/failed events, enforces the existing external authorization and financial reservation gates, caps stream event and output size, persists a final execution record, and routes operator cancellation to active provider streams. Ollama now implements newline-delimited local generation streaming with token counts, finish reason, and timing metadata. Manager-level cancellation closes a stream even without a provider-side cancellation method; provider-side cancellation is best-effort and bounded. Operator-only provider resource/usage/pricing report routes verify declared adapter support and bound/redact returned data. Synthetic adapters verify these dispatch paths; other built-in providers do not yet implement stream/report operations.
- General persistent agent jobs now expose operator-gated pause, resume, and cancel controls in the API and dashboard. Running pause/cancel reaches the worker task boundary. Resume requeues from the beginning rather than claiming a mid-inference checkpoint; external-provider resume requires fresh explicit authorization and does not reuse the previous job's authorization bit.

## Partially implemented

- Provider/runtime/plugin registration works through existing adapter registries. Local Ollama streaming/resource reports and manager-level cancellation are verified. ProviderManager blocks dispatch when a rate-reporting adapter says capacity is exhausted or cannot establish remaining request capacity. Providers that do not implement rate reporting remain unenforced by provider-specific limits. Trusted package discovery, external-agent contracts, and built-in usage/pricing reports remain.
- Model lifecycle transitions and evidence-based model-evaluation snapshots persist with deduplication and paged retrieval. Provider evaluation history, measured evaluation provenance and per-user selection/privacy policy history remain incomplete.
- Selection and financial policies are global operator-managed settings because current authentication identifies role, not individual users. Per-user and per-project preference scopes, privacy/data-sharing policies and revocation history remain incomplete.
- Artifact dispatch currently supports only declared text/plain model adapters and a bounded JSON-schema string subset. General JSON Schema, binary/multimodal formats, conversion and model-to-model handover are not implemented.
- Global and provider/model/project-workspace/user-credential ceilings are persistent and audited, with pre-execution reservations, cross-connection serialization, and operator reconciliation in API and dashboard. Per-user model-selection/privacy policies and project identity for generic workflows remain.
- Resource admission and local single-inference safety exist; adaptive multi-provider concurrency and residency management remain.
- Existing dashboards expose actual API-backed functions but do not yet provide the full live multi-project control centre.

## Pending milestones

1. Extend artifact dispatch beyond text/plain with trusted format adapters, schema validation, capability checks, and explicit handover controls; never convert binary content implicitly.
2. Extend durable lifecycle history to provider/model evaluation evidence; add per-user policy changes and approvals as an auditable timeline.
3. Extend global selection policy with user/project/provider scopes, privacy/data-sharing policy and revocation; global constraints and per-request external execution authorization are enforced.
4. Add user-aware budgets and propagate reliable project identity to non-workspace workflows; provider/model/workspace lifetime, daily, and monthly budgets are implemented.
5. Trusted explicit plugin mechanism, external-agent interfaces, provider-specific admission for adapters without reports, and more built-in adapter implementations for provider features.
6. General-purpose task graph, typed artifact handover, conflict handling and live dashboard controls.
7. Deterministic security/resource/budget/recovery acceptance, authorized local Ollama integration, final audit and delivery documentation.

## Current milestone

Provider-reported request admission, local Ollama streaming/resident-resource reporting, manager-level cancellation, dashboard resource polling, persistent job controls, credential-scoped financial attribution, and project budget attribution for multi-model collaborations are verified. Adapter-declared rate reporting must return an integer `remaining_requests`; exhausted or unknown capacity blocks dispatch before model execution. Providers without this optional report remain unsupported for provider-specific admission. The dashboard polls resource-capable local adapters every 15 seconds while visible and operator-connected. Collaboration project scope propagates through planning, each agent, synthesis, queued job payloads and persistent run history. Targeted orchestration/job/migration tests: **52 passed**, with three focused scope checks passing after the final assertion; latest full regression: **375 passed, 10 expected skips**. `node --check frontend/app.js` passed. Live Ollama resource reporting showed zero resident models; no inference was started. Pause/resume still restarts a collaboration from the beginning. Next work: extend project attribution to other generic workflows, trusted adapter/plugin onboarding, and broader team/artifact orchestration.

## Test and integration status

- Regression at original directive checkpoint: **317 passed, 10 expected skips**.
- Latest targeted selection-policy/allocator/orchestration/financial/execution regression: **52 passed**. Latest financial repository/API subset: **7 passed**.
- Latest targeted model-evaluation/lifecycle/allocator/API-security regression: **17 passed**, including concurrent deduplication.
- Provider dispatch/API/security tests: **47 passed** at the provider-dispatch checkpoint; targeted provider manager/API tests: **16 passed**; targeted persistent job/control tests: **31 passed**; targeted auth/finance/job batch: **55 passed**; targeted stream/provider batch: **42 passed**; targeted dashboard/provider tests: **19 passed**; targeted orchestration/job/migration tests: **52 passed**. Latest full regression: **375 passed, 10 expected skips**. Financial scoped-budget suite: **14 passed**. Live Docker runtime smoke: **9 passed** at the earlier checkpoint. Live Ollama resource report succeeded with zero resident models; no inference was started. `node --check frontend/app.js` and `git diff --check` passed.
- No paid provider requests, model/image/dependency downloads, or deployment were performed.

## Latest Git checkpoint

- Latest verified implementation checkpoint: `4cae5f6 Attribute collaboration calls to project budgets`; full regression is 375 passed, 10 expected skips. Previous checkpoint `03a708d Poll local provider resource reports in dashboard` remains preserved.
- Latest documentation checkpoint: `c2a8712 Document collaboration project budget scopes`; previous checkpoint `400b80a Set latest dashboard documentation checkpoint`.
- Parent checkpoint: `928f405 Record universal I/O handover checkpoint`.
- Branch: `main`; no remote push or deployment was performed.
- No remote push or deployment was performed.

## Known limitations and blockers

- Artifact format negotiation beyond text/plain, full schema validation, conversions and cross-agent handover are pending.
- Central per-request authorization is enforced and auditable. Per-model pricing and cost accounting plus global/provider/model/workspace/user-credential lifetime, daily, and monthly reservations and reconciliation are implemented. Generic workflow/project association outside workspaces is unavailable. No paid calls were made.
- Lifecycle transition history, model-evaluation snapshots and global model-selection/financial policy histories are persistent. Per-user policy identities, measured/custom evaluation evidence provenance and privacy/data-sharing policy timelines are not yet implemented.
- User accounting is keyed to the SHA-256 digest of the configured bearer credential, not to a human account. Sharing one credential shares a budget, and rotating a credential creates a new budget identity; there is no user provisioning or budget migration workflow.
- Generic content schemas do not yet support full JSON Schema validation or perform conversions.
- Existing cloud live-provider and failed software-development acceptance evidence remain as documented; exhausted Qwen runs will not be repeated.
- No external blocker prevents deterministic implementation. Live paid-provider validation, external downloads and deployment remain authorization-gated.

## Production readiness

**Not production-ready.** Significant work remains in per-user workspace artifact ACLs, human account management, generic project attribution, trusted plugin boundaries, durable model-selection/privacy policy, multimodal dispatch, general workflow recovery, rate-limit governance, live provider feature verification, and end-to-end security acceptance.
