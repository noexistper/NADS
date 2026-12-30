# NADS Project Handover

## Latest verified release state

NADS Version 1.0 is complete at **100.000% against the user-authorized revised release scope**. The last full regression passed **601 tests, with 11 documented environment skips**. The original live AI delivery acceptance for Python, JavaScript, TypeScript and Rust is **deferred to a future release and remains unverified**; none of those outcomes is claimed as passed. The official release checkpoint is the annotated Git tag `v1.0.0` on the final documentation and handover commit.

Recovery checkpoints `4553053`, `01ba503`, and `136c555` preserve the provider-neutral acceptance preparation, regression-verified changes, and Experiential Labs investigation. The Experiential Labs read-only `/api/whoami`, credits, and model calls returned invalid-key 401 responses. The key format matched the documented pattern; ordinary inference keys are intended for inference and credit/model reads, so the evidence points to a missing, unknown, expired or revoked key rather than a provisioning-role denial. The public model catalog is global and cannot prove account eligibility. The separate OpenAI prepaid balance could not be verified. No paid inference was made. See `PROJECT_PROGRESS.md` for the full evidence and historical local-model outcomes.

Provider/external-agent adapters now load, instantiate and execute only inside one-shot Docker workers. Exact trusted manifest state, source digest, provider/protocol identity, operation list, metadata and adapter contract are checked at activation and before every callback. The manager rejects direct registration for reviewed provider identities, including forged isolation-marker objects. Workers have no mounts, no inherited host environment, read-only roots, unprivileged identity, dropped capabilities, no-new-privileges, bounded CPU/memory/PIDs/scratch, 45-second execution timeout and forced removal on cancellation. Network is disabled unless the exact active operator-managed provider connection is authorized; then only its HTTPS host/port or explicitly configured loopback HTTP endpoint is reachable through an endpoint-pinned bounded proxy. Required missing credentials and stale/revoked approvals fail closed. No package/image was downloaded and no paid call or deployment occurred.

The deferred criterion is integrated live AI delivery across all four runtimes. Authorized `qwen3.5:9b` and `qwen2.5-coder:7b-instruct-q4_K_M` trials met resource admission and demonstrated heterogeneous task allocation, but generated projects did not pass all required validation. Experiential Labs returned 401 for balance and model reads; the separate OpenAI model list worked, but its prepaid balance could not be verified. No billable inference was made. The local and hosted evidence is recorded in `PROJECT_PROGRESS.md`.

Memory-safe local inference retains the 512 MiB VRAM reserve, adaptive context allocation, sequential worker policy and unloading between jobs. Heterogeneous acceptance sampling never went below 1,661 MiB free. Both authorized local models remain installed; no extra model, paid call, package, image or deployment was added. The user-confirmed provider dashboard save/refresh/retire/reactivate acceptance remains valid. The revised release scope, startup instructions and deferred delivery criterion are in `PROJECT_PROGRESS.md`, `DEVELOPMENT_SETUP.md` and `README.md`.

## Previous checkpoint: cross-workflow owner isolation

Non-admin list and detail access now excludes ownerless and foreign-owned collaboration runs, agent jobs and benchmark runs. Benchmark compare/trend queries and job listing are exact-owner scoped. Focused orchestration/job/benchmark set passed **86**; full regression passed **556**, with **10 expected skips**. Weighted completion remains **96.125%** because inventory, artifact and all-workflow isolation acceptance is still open. Checkpoint `3647e58`.

## Earlier Docker isolation checkpoint (34 tests)

At this earlier checkpoint Docker tests passed **34** and the deterministic regression passed **557**, with **10 expected skips**. Ollama was unavailable at that time. The later current service and regression state is recorded at the top of this handover and in `PROJECT_PROGRESS.md`.

## Previous release state and remaining execution limits

Latest full regression before this checkpoint: **555 passed, 10 expected skips**; weighted completion: **96.125%**. The later cross-workflow ownership checkpoint is `3647e58`; lifecycle and workspace ownership checkpoint `d3ee76c` follows. At that earlier checkpoint, Docker Engine and local Ollama were unavailable. The fresh provider-connection dashboard browser acceptance could not run: automatic command review rejected the headless Edge remote-debugging launch and returned only “blocked by policy.” No bypass was attempted. Remaining weighted scope is trusted extension isolation/provider-report coverage, one lifecycle snapshot criterion, the cross-workflow ownership matrix, and broad cross-runtime acceptance. The browser command rejection prevents the requested dashboard acceptance evidence; lack of local Ollama prevents current inference verification.

## Previous continuation: durable typed collaboration and role recovery

Implementation checkpoint `ef6e7a2`. Durable collaboration runs now persist the role dependency graph. Typed role operations execute through the central provider manager; dependent roles receive bounded persisted JSON outputs from completed prerequisites, and resume after a SQLite close/reopen reuses completed work without replay. Caller input cannot set internal task or dependency fields. The focused orchestration and additive-migration tests passed **31**; full regression passed **553**, with **10 expected environment skips**. Weighted completion at that checkpoint was **95.625%**, leaving **4.375%**. Docker Engine and local Ollama remain unavailable; live acceptance is not claimed.

## Previous continuation: collaboration history owner isolation

Non-admin collaboration history now filters to the exact credential owner. Legacy ownerless runs are hidden from non-admin list and detail routes while remaining available to admin recovery. Tests cover owned, foreign, and ownerless run access. Focused orchestration/migration tests: **32 passed**; full regression: **555 passed, 10 expected skips**. The weighted completion remains **96.125%** because the all-workflow ownership matrix remains incomplete.

## Previous continuation: explicit lifecycle health observation

Operators can trigger a model-scoped provider health probe while passive lifecycle GETs remain non-invasive. The fresh result is timestamped and a lifecycle snapshot is stored under the caller credential identity. `tests/test_model_lifecycle.py` passed **16**. Weighted completion is **96.125%**, leaving **3.875%**. The full regression passed **554**, with **10 expected skips**.

## Previous continuation: connections, typed operations and capability expiry

Implementation checkpoints `dfcabef` (provider-neutral JSON operation dispatch), `fadc795` (persistent operator-managed provider connections) and `81aaba8` (capability provenance and expiry). Weighted completion at that checkpoint was **94.375%**, leaving **5.625%**. The full regression passed **549 tests**, with **10 expected environment skips**. The focused model/capability/provider/artifact set passed **118 tests**; the heterogeneous persistent queue handover test passed. Node syntax and `git diff --check` passed.

Saved connections accept unknown provider identities and protocols without making them executable. Exact adapter protocol matching, managed-connection opt-in, authentication reporting and explicit connectivity refresh are separate checks. Credential values stay in environment variables; retired connections can be edited and reactivated. Provider-neutral operation schemas use the same bounded validator as artifact pipelines. Model evidence includes source, observation time and optional expiry; expired evidence fails all readiness/allocation/dispatch checks. The durable artifact test now covers unlike providers and capabilities, parallel stages, failed-stage reassignment, verified joins, and finished-stage reuse.

At that checkpoint, trusted external-agent isolation and provider report coverage, lifecycle snapshot/health evidence, owner/isolation acceptance and local/live delivery remained open. Current verified status and service availability are recorded at the top of this handover.

## Current implementation checkpoint: typed I/O and explicit conversion

Implementation checkpoint `31c351c`; documentation checkpoint pending. Weighted completion: **90.750%** (previous **89.500%**, remaining **9.250%**). Full regression: **533 passed, 10 expected skips**. Artifact dispatch/workspace API/durable-job suites: **86 passed**. Live Docker isolation, local Python/Node/Rust runtime and restricted egress suites: **34 passed**, using the already installed digest-pinned images; Ollama tags list `qwen3.5:9b`, but no model inference was run. Pipelines now allow a stage to explicitly select a registered converter per dependency. Workspace scope, source digest, source/destination limits, target contracts and data-sharing consent are checked. Bounded JSON schema checks cover the documented subset; unknown schema keywords are denied in preflight. No implicit conversion, paid calls, downloads or deployment occurred. The typed I/O component is accepted at 100%. Continue with provider/runtime/plugin connectivity, generic connection lifecycle, heterogeneous orchestration, ownership/security and broad platform acceptance in the progress checklist.

## Current implementation checkpoint: inventory reconciliation provenance

Implementation checkpoint `329154f`; documentation checkpoint pending. Overall weighted completion: **89.500%** (previous **88.750%**, remaining **10.500%**). Regression: **525 passed, 10 expected skips**; discovery/database/custom-provider/registry target: **38 passed**; live Docker isolation/runtime/restricted-egress: **5 passed**. Persisted discovery summaries now describe per-provider protocol, runtime kind, completeness declaration, reconciliation state, model count and deactivated IDs. Identity conflicts quarantine before persistence and cannot deactivate an existing model owner. Next work is the remaining operator-configurable provider connection lifecycle, then other incomplete rows in `PROJECT_PROGRESS.md`. No paid call, download, inference or deployment occurred.

## Current project-policy ownership checkpoint

Implementation checkpoint `a828018`. Weighted completion: **88.750%** (previous **87.750%**, remaining **11.250%**). Regression: **524 passed, 10 expected skips**; policy/allocator/provider/scheduler/collaboration/media/project/dashboard set: **148 passed**; lifecycle/API/dashboard readiness set: **26 passed**; live preloaded Docker runtime and egress checks: **5 passed**. Project-selection policies are persistent at global, credential and owned-project scope. Owner checks apply to read/update/history. The policy is propagated into allocation, collaboration recommendations, artifact-team recommendations, autonomous development scheduling and the central execution gate. A denied project pin is checked before provider probing. Dashboard policy controls follow the selected project. Lifecycle tests cover independent authentication, connectivity, trust, policy, operation and resource readiness without a provider health call. Docker 29.10.2 and Ollama inventory are reachable (`qwen3.5:9b` installed); no model inference or paid call was made. The remaining release criteria are listed in `PROJECT_PROGRESS.md`.

## Latest provider-agnostic manual selection checkpoint

Implementation checkpoint `78318aa`; previous weighted completion **87.250%**, current **87.750%**, remaining **12.250%**. Full regression: **513 passed, 10 expected skips**; scheduler/allocator/policy/orchestration tests: **49 passed**. ModelAllocator can filter by adapter execution scope without relying on provider type names. The development schedulerâ€™s coding probe now ranges across registered local adapters, persists the selected provider identity into the task payload, and maintains the one-local-inference ceiling. It refuses to probe or auto-select under `manual` or `recommend_then_confirm`; `authorized_auto` is required for autonomous scheduler selection. Provider identities are no longer fixed in the development scheduler. This closes the manual-selection subcriterion; durable policy/financial ownership and other platform criteria remain open. No model inference, paid call or download occurred.

## Latest artifact adapter trust checkpoint

Implementation checkpoint `25b60c4`; full regression **509 passed, 10 expected skips**; artifact dispatch/trust tests **34 passed**. Trusted artifact adapters now retain the resolved source path and approved digest and recheck both that source and persisted trust on each lookup before callbacks. A temporary dynamically loaded adapter was altered after activation; dispatch failed closed. Weighted score remains **87.250%** because broader artifact ownership, conversion and cross-model handover acceptance is still open. No data, model images or packages were downloaded or changed.

## Latest lifecycle ownership and readiness checkpoint

Implementation checkpoint `c196f5b`; previous completion **86.750%**, current **87.250%**, remaining **12.750%**. Full regression: **508 passed, 10 expected skips**; lifecycle/database/trust target: **22 passed**. Lifecycle observations now carry credential owner IDs, deduplicate within the owner scope, and support owner-filtered pagination. An additive migration preserves legacy rows as unowned, so ordinary principals cannot see them; admin retains legacy audit visibility. Provider lifecycle snapshots separately report trusted-extension status without probing adapter code, and revoked extensions override stale cached connectivity in execution readiness. The complete resource criterion remains verified. Next continue lifecycle readiness, provider/runtime/plugin onboarding and registry provenance; do not infer readiness from stale connectivity alone.

## Latest adapter trust dispatch checkpoint

Implementation checkpoint `2b5dbb6`; full regression **504 passed, 10 expected skips**; provider, adapter and trusted-extension tests **61 passed**. A revoked trusted adapter could pass the first authorization check, then have a quota or modality availability callback entered before the next fence. ProviderManager now validates the trusted manifest and source digest immediately before rate-limit reporting and routes embedding, audio transcription, speech generation and video availability checks through the same live trust-verified probe as text generation. A synthetic extension revoked during its quota callback is denied before availability or embedding dispatch. Weighted provider/plugin score remains 75% because broader protocol/operation and isolation acceptance is still outstanding; total remains **86.750%**. No inference, paid call, download or production-data change occurred.

## Latest verified continuation checkpoint: adaptive resource acceptance

Implementation checkpoint `05162ce`; weighted completion **86.750%** (previous **86.250%**, remaining **13.250%**). Full regression: **503 passed, 10 expected skips**; resource/provider/runtime target: **48 passed**; live Docker isolation, registered JavaScript/TypeScript/Rust runtimes and denied dependency egress: **5 passed**. Local Docker Engine 29.10.2 and Ollama are reachable; Ollama lists `qwen3.5:9b` and no inference was required for this milestone.

Adaptive resource scheduling is now accepted at 100% under the existing checklist. Evidence spans persistent rolling quota admission and pressure waits, one local inference lease, remote per-provider request serialization/recheck, eligible resident reuse, active-call unload denial, idle unload after durable restart-aware idle tracking, and a new persisted resource sample test reconciling job queue and provider call state. No production workspace or database was changed; no paid call or download occurred. Next resume provider/runtime/plugin connectivity, then lifecycle readiness, model registry provenance, heterogeneous orchestration, ownership/policy, multimodal conversion, and final platform/security acceptance. Keep the universal adapters and fail-closed approval model.

## Prior milestone: local TypeScript project delivery

The live local TypeScript acceptance passed end to end in a temporary workspace. The persisted NADS session completed requirements, architecture, task planning, file generation, isolated test/repair, requirement validation and delivery. The harness recorded four proposal approval interventions; no project files were manually implemented. Ollama `qwen3.5:9b` ran with 4096 context and single-job concurrency. The preloaded Node image digest was reused in network-disabled Docker. No paid calls or downloads.

Repair changes address stale failure aggregation and three evidence-backed TypeScript fixes. They generate ordinary workspace proposals, preserve the review gate, and fail closed without exact diagnostic plus matching source/test context. Trusted external-agent regressions confirm revocation and source tampering after activation block discovery before the adapter callback. Provider quota reports now serialize per-provider request admission and are refreshed after resource waits. Latest verification: repair diagnostics, executor, scheduler and trusted-extension tests **54 passed**; provider-manager/extension tests **33 passed**; full regression **501 passed, 10 expected skips**. Implementation checkpoint `38c6222`; trusted adapter checkpoint `5d00010`; repair/acceptance checkpoint `561a5a2`. One previously failed TypeScript attempt is preserved separately under `%TEMP%\pytest-of-noexi\pytest-808`; the successful acceptance is under `%TEMP%\pytest-of-noexi\pytest-820`.

At that checkpoint weighted completion was **86.250%**: TypeScript delivery was evidence for one runtime, not completion of the universal acceptance matrix. Resource management has since reached 100%; remaining criteria are listed in the latest `PROJECT_PROGRESS.md` table.

## Content-free usage accounting at 785fa95 / 3e6beca

All ProviderManager execution families now write normal execution history when `record_history=true`, and write only content-free metering when `record_history=false`. The new additive table captures provider/model, operation, credential owner, project, success, provider-normalized input/output/total token fields, elapsed time and cost evidence. It excludes prompts, outputs, vectors, and media payloads. The cost-summary API merges both sources under the same caller/provider/model filters and enforces its requested limit; incomplete usage is reported explicitly. A test confirms history-disabled execution leaves no `ExecutionHistory` row, and owner-scoped API tests prove a caller cannot aggregate another credential's metering.

The actual minimal writer was exercised against a temporary SQLite database: the metering row and normalized fields persisted, while `ExecutionHistory` remained empty. Credential-scoped API aggregation includes metered rows and excludes another principal. Focused financial/provider suite: **82 passed**. Full regression: **486 passed, 10 expected skips**; JavaScript syntax and diff checks pass. Financial token/rate metadata advances 75% â†’ 100%, overall weighted completion **83.875% â†’ 84.500%**, remaining **15.500%**. Accounting rows currently have no automatic retention/pruning policy; API summaries are bounded and report truncation. No paid or live provider calls occurred.

## Live runtime and egress recheck

Using the existing preloaded digest-pinned images and `--pull=never`, targeted live Docker tests passed **5**: isolated Python execution, JavaScript, TypeScript, Rust and restricted dependency egress. No NADS smoke containers remained afterward. Ollama's local tags endpoint returned `qwen3.5:9b`; inference was not run. No images or dependencies were downloaded. This verifies runtime availability, not natural-language project delivery for each language; weighted completion stays **83.875%**.

## Persistent artifact-job restart acceptance at 2b128f8

A temporary SQLite test now closes and disposes the initial engine after an artifact pipeline has persisted one completed stage and entered `interrupted`, then reopens the same file through new engine/session/repository instances. It verifies ownership and queued priority, reuses the completed stage, resumes with a fresh fenced lease and `paid_execution_authorized=false`, and rejects stale-lease checkpoint/finish writes. Focused agent-job tests **44 passed**; full regression **484 passed, 10 expected skips**. Broad restart coverage for every workflow/job kind remains outstanding. Persistence/security/recovery acceptance advances 50% â†’ 75%; overall weighted completion **83.500% â†’ 83.875%**, remaining **16.125%**. No live inference or paid execution occurred.

## Live dashboard project controls

Headless Edge connected to a temporary API-backed instance and verified the project task view end to end: project filter hid an unrelated project's queued job, clearing it showed both jobs, priority changed to 9, and job actions transitioned queued â†’ paused â†’ resumed â†’ cancelled. The resume confirmation explicitly declined paid execution authorization. The other project's job remained queued. This uses a temporary database and synthetic job records; no inference or package acquisition occurred. Together with prior dependency display/session controls and API state/role tests, this completes the dashboard project/task-control criterion. Weighted completion advances **83.125% â†’ 83.500%**, with **16.500%** remaining. The current full regression is **483 passed, 10 expected skips**.

## Scoped token accounting at df31925

The execution cost summary includes credential-scoped input, output and total token aggregates, plus a separate unreported count for each field. Dashboard labels preserve the distinction between a measured zero and missing provider usage. Authorization-denial history is excluded from usage totals, and prompts/responses are not returned by the summary. This is a bounded history summary and still omits calls configured with `record_history=False`; it does not close all-path token attribution.

Verification: financial accounting, execution API, and dashboard acceptance tests **35 passed**; full regression **483 passed, 10 expected skips**; JavaScript syntax and Git whitespace checks passed. The financial token/rate criterion advanced 50% to 75%; overall weighted completion **82.500% â†’ 83.125%**, remaining **16.875%**. No inference, paid call, download or deployment occurred.

## Verified registry manager acceptance at 12ced4c

The operator dashboard extension form now accepts a JSON metadata object and forwards it to the existing typed manifest API. Headless Edge verified invalid JSON rejection, submitting an open-vocabulary runtime manifest, exact-digest operator trust and persisted metadata. In conjunction with the preceding browser smoke for model inventory/filtering, pricing, custom-model retirement/reactivation, provider resource reporting and project controls, this completes the weighted dynamic model/provider manager dashboard criterion. The page does not download, import, or execute extension packages. Focused dashboard/trusted-extension tests passed **10**; full regression passed **482 with 10 expected skips**; JavaScript syntax and Git whitespace checks passed. Docker Desktop 29.10.2 and the local Ollama inventory (`qwen3.5:9b`) were reachable. No inference, paid call, or download occurred. Overall weighted completion is **82.125%**; lifecycle/recommendation controls, complete project control coverage, financial reconciliation, provider-wide reporting and broad recovery criteria remain unfinished.

## Editable recommendation and fresh local inventory at 018aa22

The recommended team dashboard now renders editable role and model fields with per-agent evidence reasons. It rejects duplicate/blank assignments in the UI and sends the edited values through the existing confirmation route; confirmation remains distinct from recommendation and does not set paid authorization by default. Ollama declares its model inventory kind as local, allowing its provider-reported installed status to remain available in discovery, while remote inventory records continue to require separate readiness evidence. Headless Edge verified editing and forwarding a deterministic synthetic team without inference; targeted discovery/model normalization/dashboard/orchestration tests passed **78**; full regression passed **482, 10 expected skips**. No paid calls or downloads.

Dashboard lifecycle/recommendation acceptance is complete, advancing total weighted completion **82.125% â†’ 82.500%**, with **17.500%** remaining. The local service contains one runnable model, so a genuine two-model live recommendation could not be produced; deterministic heterogeneous-provider tests cover the team selector. The test database, browser and workspace were temporary, and no production data was touched.

A further temporary Edge smoke created a two-task workspace session, verified dependency text in the dashboard and exercised pause, resume and cancel transitions. These session controls work without model execution. The weighted live project-task/control criterion remains at 75% until acceptance covers task priority, project filtering and remaining job-control types.

`144e7ba` adds an authenticated API regression for queued-job priority: operators can set priorities 0â€“9, readers are denied, out-of-range values are rejected, and a running job cannot be reprioritized. The focused jobs/dashboard suite passed **45**, followed by a full regression of **483 passed, 10 expected skips**. Overall completion remains **82.500%** because the full project-filter and queued-job browser matrix remains open.

## Verified model allocation at 9481af4 / 874d923

The shared allocator accepts an open benchmark category and includes scoped score/run/duration evidence, cached provider health, capability evidence, configured price, context, resource/residency evidence and saved model preferences in ranking. Recent cached provider failures are rejected. Unknown prices remain explicit and are not treated as free. The authenticated allocation API validates and forwards the category. This does not trigger provider calls; team recommendations retain their existing task-category and execution-history ranking.

Synthetic acceptance with an unknown provider and capability verifies benchmark score, latency tie-breaking, price transparency and recent provider failure. API acceptance verifies open-category forwarding and blank rejection. Targeted allocation/API/orchestration suite passed **85 tests** (latest allocator/API check **17 passed**); full regression passed **481, 10 expected skips**. Weighted completion moved from **80.750% to 81.750%**. Other release criteria remain open as listed in `PROJECT_PROGRESS.md`.

## Verified dashboard recovery at f5fd98b

Corrected invalid nested dashboard forms that caused browsers to discard the development-session form and stop the rest of `app.js` during event setup. The shared workspace selector is outside both forms; proposal fields use their own form. Frontend state declarations initialize before use, and regression coverage rejects nested or unclosed forms.

Verification: full regression **476 passed, 10 expected skips**; dashboard tests **2 passed**; live Docker/runtime/restricted-egress **34 passed**; local Ollama queue/project-generation/repair integration **1 passed**; headless Edge verified a clean full initial dashboard refresh, authentication, model inventory/filtering, rate update, project create/pause and disconnect. Weighted completion remains **80.750%**: the browser defect is fixed, but broad dashboard acceptance is still incomplete. No paid calls, downloads or deployment.

## Verified release work at ea10efb / 2db4eea

Persistent development sessions can now link to an owned workflow project. The link survives session persistence/restart, travels with queued task payloads, and is supplied to planner, implementation, debugger, and repair model calls. ProviderManager rechecks the active credentialâ€™s project access and policy at dispatch. Financial reservations keep the workspace scope and add the linked project scope, so both configured ceilings are enforced and settled together. The additive session migration leaves existing sessions unlinked and unchanged. Project IDs are validated against the managed identifier format.

Verification: full isolated-checkout regression **476 passed, 10 expected skips**; focused ownership, budget, provider, scheduler and repair suite **117 passed, 4 expected Docker opt-ins skipped**; current live Docker/runtime/restricted-egress suite **53 passed**; local Ollama queue/project-generation/isolated-repair check **1 passed**. A synthetic external provider test confirms per-request authorization and linked workspace/project reservation settlement. Docker and Ollama were reachable. No model-generated JS/TS/Rust delivery retry, actual paid call, dependency/image download or deployment was performed.

Previous **80.750%**, verified **80.750%**, remaining **19.250%**. Implementation checkpoint `2db4eea`; acceptance checkpoint `ea10efb`. Browser-driven dashboard acceptance and the other criteria in `PROJECT_PROGRESS.md` remain open.

## Verified release work at 4e662fe

Local resource admission no longer charges context already resident in Ollama a second time; it still enforces the configured free-VRAM reserve and charges only a requested context increase. The isolated runtime accepts `NADS_WORKSPACE_DOCKER_HOST` only for a local Windows named pipe or Linux Unix socket. The acceptance harness respects the configured Ollama context limit.

Verification: full regression **473 passed, 10 expected skips**; isolated Docker/runtime checks **5 passed**; restricted egress **1 passed**; local Ollama lifecycle integration **1 passed**. A JavaScript natural-language delivery run completed planning, implementation, isolated testing, two repair cycles and documentation, but failed mandatory requirement validation because generated tests and implementation remained inconsistent. No generated files were manually repaired. The temporary evidence remains under `%TEMP%\pytest-of-noexi\pytest-736\test_natural_language_to_proje0`.

Previous **80.500%**, verified **80.750%**, remaining **19.250%**. Implementation `4e662fe`. No paid calls, downloads or deployments occurred.

## Verified release work at a6d5936

Model lifecycle now reports provider operations separately from model capability evidence, including unsupported and unknown states. It evaluates user selection and optional project policy, includes local resource admission when the runtime controller is active, and returns the latest authenticated caller-visible execution outcome and bounded usage metadata without prompt or response content.

Focused lifecycle tests: **4 passed**. Full regression: **470 passed, 10 expected skips**. Live Ollama and Docker checks were unavailable because the local service endpoint and Docker Desktop Linux engine were down. No paid calls, downloads or deployments occurred.

Previous **80.000%**, verified **80.500%**, remaining **19.500%**. Implementation `a6d5936`.

## Verified release work at 96bb1eb

Dynamic discovery uses registered adapters and an explicit complete-inventory declaration. Unknown types stay unknown, provider/model deployment collisions are rejected, and configured model prices survive inventory refreshes. Project-scoped policy checks reach recommendation and queue dispatch. Typed team recommendation accounts for compatible formats, roles, saved preferences, current availability, optional benchmark evidence, resident resources, rates and latency. Deterministic heterogeneous acceptance covered vector creation, independent branches, source artifacts, agreement, incorrect reference digest denial and durable pipeline behavior. The dashboard exposes rate configuration, extension digest review, operator trust/revocation, project selection, supported provider reports and existing job controls.

Full regression: **469 passed, 10 expected skips**. `node --check frontend/app.js` passed. Live Ollama and Docker tests were not runnable because `127.0.0.1:11434` and the Docker Desktop Linux engine were unavailable. No paid call, dependency download or deployment occurred.

Previous **76.875%**, verified **80.000%**, remaining **20.000%**. Implementation `96bb1eb`. Remaining criteria are listed in `PROJECT_PROGRESS.md` and the weighted table above.

## Verified release work at 59509a4

Typed team recommendations respect pinned stages, observed connectivity, user policy, resource eligibility, benchmark category, price and latency. Deterministic acceptance exercised text to vectors to two independent source artifacts to Markdown. Reference mismatch and conflicting branches blocked forwarding. No live media provider was used.

Previous **74.500%**, verified **76.875%**, remaining **23.125%**. Implementation `59509a4`. 463 passed, 10 opt-in skips. Browser and live integration evidence still pending for this revision.


## Verified release work at 1701af2

Named operators retain project ownership on credential rotation. Project restrictions and scoped reservations are enforced before dispatch. Paused projects block further calls. The trusted legacy deployment operator retains history audit access. Queued priorities, per-stage telemetry and project filtering are available. Browser acceptance is pending.

Previous **73.500%**, verified **74.500%**, remaining **25.500%**. Implementation `1701af2`. 462 passed, 10 opt-in skips. One regression in legacy operator visibility was fixed before this rerun.


## Verified release work at 97005ec

Provider calls now use adaptive admission, rolling per-provider quotas and runtime policy controls. The host lease and one local inference limit still apply. Dedicated local models can opt into idle unloading. The restart test covers stalled queues, cancellation, reuse, busy reports, host-lock contention and a single unload. External capacity varies with host pressure within the configured process limit. Multi-worker external concurrency and live dashboard validation remain open. The idle timer measures NADS activity and cannot detect all use by other programs.

Previous **71.500%**, verified **73.500%**, remaining **26.500%**. Implementation `97005ec`. Isolated regression passed 458 with 10 opt-in skips. Runtime, trusted-extension and provider checks passed 40. No paid calls or live unload.


## Verified release work at 90d8751

Workspace benchmarks and model pipelines now share checked media dispatch. An operator can define, select and run image, transcription, speech and video cases, bind a private fixture and inspect persistent measurements. Benchmarks record host memory before and after, time, reported tokens and cost where available. Binary scores verify signatures, byte limits and optional reference digests. They do not measure perceptual quality. Tests exercised all four paths with synthetic adapters, denied cross-owner and unapproved external execution, and resumed a speech handover through a new repository instance with a fresh lease. Dashboard acceptance remains open.

Previous **70.000%**, verified **71.500%**, remaining **28.500%**. Implementation `90d8751`. Isolated regression passed 454 with 10 opt-in skips. Six new media acceptance cases passed. Five Docker smokes were verified separately at the prior checkpoint.


Updated: 2026-12-24

## Current capability benchmark metrics

- Operator-managed benchmark cases can score model response quality or evaluate measured latency SLOs, input/output token ceilings, and known-cost ceilings. Latency, usage, and cost are read from the ProviderManager execution result; an absent token measurement or unknown/unreported cost fails closed.
- Benchmark inference still uses ordinary provider authorization, financial reservation, project scope, and no duplicate execution-history recording. Metric definitions are data-only and bounded; no generated code is executed.
- Benchmark, comparison, and trend selectors read the current built-in and custom category registry from the API rather than maintaining a fixed frontend list.
- Targeted benchmark/dashboard tests: **18 passed**; full regression: **448 passed, 10 expected skips**. Live restricted Docker verification: **5 passed**. Multimodal operation benchmarking remains incomplete.
- Implementation checkpoints: `3f22c33 Score measured model latency token and cost budgets`, `31a13d4 Load benchmark categories from registry`; weighted estimate: **70.00%** (previous **69.50%**).

## Latest live integration verification

- Existing local Docker images were addressed by immutable digests and used with `--pull=never`; digest values were passed only to the test process. Restricted egress, hardened isolated Python execution, and offline JavaScript, TypeScript, and Rust runtime tests: **5 passed**.
- Full regression after integration checks: **445 passed, 10 expected skips**. The opt-in skips remain in the regular suite because no persistent `NADS_WORKSPACE_DOCKER` setting is configured; the smoke run set it transiently. No dependency download, model call, paid provider request, or deployment occurred.
- Weighted completion remains **69.50%** (previous **69.50%**); evidence does not close the remaining weighted release criteria. Implementation checkpoint: `b3bd1b4 Verify heterogeneous media artifact pipelines`.

## Current credential-scoped model-selection policy

- Selection policies support a credential-specific override with fallback to the existing global policy. API updates by non-admin operators are scoped to their credential; administrators continue to manage the global default.
- Provider execution authorization, model allocation, intelligence execution, and collaboration planning resolve the active credential's policy. Policy history is scoped to the caller plus the global default; unrelated users' policy snapshots are not returned.
- Targeted selection-policy/allocator/provider/job tests: **77 passed**; full regression: **443 passed, 10 expected skips**. Financial provider authorization remains platform-wide with existing credential-scoped budget ceilings. Human account and team membership are not implemented.
- Implementation checkpoint: `20ad3e1 Add credential-scoped model selection policies`; documentation checkpoint: `8a3bb14 Record per-credential model policy validation`.

## Current benchmark-history ownership

- Benchmark result records persist the private authenticated credential identity. Non-admin list, compare, trend, and detail APIs are scoped to that identity; administrators retain cross-owner review. Legacy rows with no owner remain visible for recovery.
- Owner metadata is not included in result payloads. The migration adds a nullable column and index without rewriting existing data.
- Benchmark API/repository/migration tests: **18 passed**; full regression: **443 passed, 10 expected skips**. Benchmark definitions remain a shared operator-managed catalog; human account ownership and financial owner aggregation are not implemented.
- Implementation checkpoint: `7f05632 Scope benchmark histories by credential owner`; documentation checkpoint: `cc2cac9 Record benchmark ownership validation`.

## Current host-wide local inference admission

- Every local ProviderManager execution family still has an in-process observable queue. A second host-local OS lock now serializes local inference across distinct NADS processes; the lock is released by the operating system after process exit.
- A subprocess regression holds the lease, verifies another process is denied, kills the holder, and confirms bounded recovery. Lease/provider tests: **25 passed**; full regression: **440 passed, 10 expected skips**.
- The concurrency policy remains one. This does not implement adaptive concurrency, automatic shared-model unloading, or remote multi-host coordination.
- Code checkpoint: `9db841a Serialize local inference across NADS processes`; documentation pointer: `b36467d Record host-wide inference admission checkpoint`.

## Current typed artifact dispatch checkpoint

- Typed binary inputs use persistent workspace artifact references only. Dispatch checks explicit sharing consent, workspace scope, declared format/media contract, byte limit, reference metadata, and the SHA-256 digest and length of stored bytes before conversion.
- Image artifacts are converted to bounded base64 data URLs only for an adapter that declares image-input support and a model with declared/verified vision capability. Audio artifacts are passed as bytes to the provider transcription operation only for a model with declared/verified audio capability. ProviderManager retains paid authorization and workspace budget scope.
- Targeted artifact/provider regression: **72 passed**. Full regression: **437 passed, 10 expected skips**. No live inference, paid request, download, or deployment occurred.
- Weighted progress remains **69.50%** (previous **69.50%**); this is meaningful partial multimodal support but does not close multi-stage heterogeneous handover, binary output generation, or the broader weighted workflow acceptance criterion.
- Deterministic artifact-DAG acceptance now covers image â†’ vision â†’ persisted text â†’ text model and audio â†’ transcription â†’ persisted text â†’ text model. Binary outputs, speech/video artifact inputs, and broader conversions remain incomplete.
- Latest artifact dispatch targeted suite: **25 passed**; full regression after this acceptance coverage: **445 passed, 10 expected skips**.
- Latest implementation checkpoint: `b3bd1b4 Verify heterogeneous media artifact pipelines`; documentation checkpoint: `79fba26 Record heterogeneous artifact pipeline acceptance`.

## Current workspace ownership work

- New workspaces, persistent agent jobs, and collaboration history persist private one-way owner identities derived from the authenticated API credential. Non-admin workspace/job/collaboration APIs filter or reject cross-credential access; admins retain recovery visibility. Job/collaboration identity is not included in normal summaries.
- Generated projects receive the authenticated creator identity. Legacy workspaces, jobs, and collaboration rows without owner metadata remain available to all credentials for recovery and backward compatibility.
- Workspace/API/security targeted tests: **36 passed**; focused job/collaboration/migration/workspace suite: **73 passed**; full regression: **439 passed, 10 expected skips**. This is credential-scoped ownership, not human account management, and does not provide transfer, shared membership, legacy migration, or owner-aggregated financial views.
- Latest implementation checkpoint: `64c88f9 Scope persistent orchestration history by owner`; latest full regression: **439 passed, 10 expected skips**.
- Latest documentation checkpoint: `0e3467a Record orchestration ownership checkpoint`.

## Current resource admission checkpoint

- ProviderManager now applies a one-at-a-time local inference gate across generation, streaming, embeddings, audio transcription, speech and video. Waiting calls are observed as queued and active calls as working. A cancelled queued stream removes its waiter and releases no leaked permit; model unload remains fenced against active calls.
- Resource-aware model selection now prefers an eligible already-resident model after explicit preferences and capability fit. Provider-reported residency remains distinct from NADS activity; no unsupported idle claim is made.
- Full regression: **433 passed, 10 expected skips**. Focused resource/provider suite: **38 passed**. Docker/Ollama acceptance remained opt-in and was not run in this resource batch.
- Weighted progress: previous **68.50%**, current **69.50%**, remaining **30.50%**. Resource admission/single-inference is now 100%, and provider residency/reuse is 75%. Automatic idle unloading remains disabled because NADS cannot establish that another local application is not using a shared Ollama model; adaptive multi-provider parallel scheduling is also incomplete.
- Current recovery checkpoint: `98cc5b0 Enforce local inference admission and model reuse`; latest progress pointer is updated in this documentation commit.

## Current trusted onboarding checkpoint

- Added persistent extension manifests for providers, external agents, runtimes, and artifact adapters. Operators submit a SHA-256 package-source digest and must explicitly trust or revoke the manifest; each action is durably attributed and listed in extension history.
- Trusted provider/external-agent adapters activate only when the loaded source file hash, provider identity, protocol, and exact operation contract match the trusted manifest. Revocation is checked at each provider execution. Existing central authorization, model-selection, financial, and budget controls still apply.
- Trusted runtime manifests add unknown language identifiers from a preloaded image digest and bounded source/test suffixes, command arguments, manifest names, memory, scratch, and timeout. The workspace planner/runtime selector accepts these unknown languages, and test execution remains `--pull=never`, network-disabled, read-only, non-root, capability-dropped, and resource-bounded.
- Trusted artifact adapters match their declared content kind, format, and media type; revocation is checked when dispatch resolves the adapter. No plugin package is downloaded or auto-imported. An operator-controlled deployment loader must install/load reviewed provider code and supply its source path; no automated package discovery or cross-process plugin sandbox exists.
- Verification: full regression **430 passed, 10 expected skips**; focused extension/runtime/workspace/provider/artifact suite **93 passed, 4 expected Docker skips**. Custom runtime execution was verified with a deterministic Docker-command mock, not a live custom image. No paid requests, downloads, or deployments.
- Weighted progress: previous **66.63%**, current **68.50%**, remaining **31.50%**. Trusted plugin/external-agent onboarding advanced from 0% to 75%; remaining activation automation/interoperability is still open. Recovery checkpoint: `0903923 Add trusted extension and runtime onboarding`.

## Current completion checkpoint

- Current uncommitted implementation: operator-managed custom benchmark definitions with an open category/capability vocabulary, deterministic bounded scoring, persistent SQLite storage, benchmark execution through the existing authorized ProviderManager path, and durable per-case plus aggregate token/cost evidence.
- Custom model and provider identities are accepted without model-name assumptions. Definitions are data only; generated code is inspected by the existing static AST contract scorer and is never executed. Rubric and numeric data are bounded and normalized before persistence.
- Verification: **421 passed, 10 expected skips** full regression; **29 passed** targeted benchmark/API/database persistence suite; evaluation-specific subset **16 passed** before the last persistence serialization assertion was added. `git diff --check` passed. No live inference, paid provider call, download, deployment, or production database migration was performed.
- Weighted progress: previous **65.13%**, current **66.63%**, remaining **33.38%**. Only the custom measured-evaluation-history criterion moved (25% to 100%); multimodal/resource/cost evaluation remains 0% and capability evaluation is not complete.
- Previous recovery checkpoint: `68f589e Complete extensible measured benchmark history`; the trusted extension checkpoint is recorded below.

## Latest weighted release status

Capability evaluation now has a persistent operator-managed data-only benchmark-definition registry. The benchmark API accepts unknown category IDs for compare/trend and records unknown provider/model identifiers. Custom tasks support exact numeric references, bounded text rubrics, and a non-executing AST code contract. Each execution remains subject to existing operator, external-spend and budget authorization. Sanitized cost basis/source and token usage are retained within case records and aggregate summaries are reconstructed from persisted records. Remaining high-weight gaps remain trusted plugin/runtime onboarding, adaptive residency scheduling, binary/multimodal handover, cross-workflow user/project ownership, general heterogeneous workflows, complete dashboard controls, and integrated acceptance/security review.

## Latest recovery checkpoint

- Code checkpoint: `58e60e4 Configure isolated NADS data roots`.
- The defaults remain `backend/nads.db` and `backend/workspaces`. `NADS_DATABASE_PATH` and `NADS_WORKSPACE_ROOT` permit isolated local instances and acceptance runs without copying or modifying existing data.
- A subprocess startup acceptance uses a temporary database and workspace root, starts the FastAPI lifespan with discovery disabled for the test, verifies `/health` and `/dashboard`, and confirms workspace creation stays in the temporary root.
- Full regression: **412 passed, 10 expected skips**. Focused database/startup/workspace tests: **27 passed**. Frontend JavaScript syntax and `git diff --check` passed. The full suite skips 10 opt-in Ollama/Docker checks; no paid provider calls or downloads were made in this batch.
- Weighted completion remains **65.13%** (previous **65.13%**). The storage-path improvement adds no weighted credit because the persistence/security recovery acceptance criterion remains partial.
- The README and setup guide describe path overrides. Existing default database and workspaces were not opened or altered by the isolated startup acceptance.

## Latest verified implementation batch

- Code checkpoint: `4bda8ed Generalize multimodal provider selection`.
- Image, audio transcription, speech and video APIs can select across arbitrary registered provider identities. An optional exact provider restriction is supported. Legacy explicit model requests without a provider keep the Hugging Face fallback; known registered model IDs resolve to their recorded provider.
- Automatic selection requires confirmed capability evidence, a registered adapter, and support for the relevant adapter operation. Dashboard provider and model suggestions are generated from current registry/provider records; custom names remain accepted.
- Deterministic synthetic unknown-provider API and allocator tests cover all four modalities. Targeted suite: **22 passed**; full regression: **415 passed, 10 expected skips**; `node --check frontend/app.js` and `git diff --check` passed. Live Docker checks passed **5** (egress restriction and four offline language runtime checks); Ollama availability/discovery succeeded with **1 model**. No live inference or paid call was made.
- Weighted completion remains **65.13%** (previous **65.13%**). Multimodal artifact transfer/conversion, broad live workflow acceptance, and complete provider optional-operation parity remain outstanding.

## Latest security checkpoint

- Code checkpoint: `ff97c99 Scope execution history to credential owners`.
- New execution history rows persist the credential owner as a one-way hash identity. Read-only credentials are scoped in list, detail, statistics, cost summary, performance, and comparison routes. Admin/operator roles retain current broad access. Existing rows are preserved as unowned and hidden from read-only credentials.
- The additive, idempotent migration and route privacy tests cover a fresh owner, a second owner, and a preexisting unowned row. Targeted security/database/provider tests: **63 passed**; full regression: **418 passed, 10 expected skips**. No production database was migrated in this session.
- Weighted completion remains **65.13%** (previous **65.13%**); human user accounts, project ownership and wider security/recovery acceptance remain open.

## Verified checkpoint

Typed workspace artifact dispatch supports declared `text/plain` and `application/json` inputs/outputs. Pipeline stages can form a validated bounded DAG with branches and joins; join stages receive parent outputs as separate typed persisted artifact references. Durable jobs checkpoint completed stages by index, accept independent branches in completion order, and resume without repeating verified parent stages. Unique per-claim lease IDs fence stale workers from writing checkpoints or completing a requeued job; additive schema changes preserve existing job rows. JSON input is serialized over the existing text provider contract; output must parse as JSON before it is persisted as an `application/json` artifact. Artifact-backed input requires explicit data-sharing approval and workspace/hash validation. Ready stages remain serialized through central resource admission. Full JSON Schema, binary/multimodal adapters and conversions remain unimplemented.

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
- Latest implementation checkpoint: `98cc5b0 Enforce local inference admission and model reuse`; latest progress pointer is updated in this documentation commit. Earlier failed artifact recovery checkpoint `861ed34` and the typed DAG, Anthropic stream and role-DAG checkpoints remain preserved. The project environment is `backend/venv`.
- Latest deterministic integrated workflow acceptance: `bab0880 Verify artifact DAG failure recovery end to end`; latest isolated application-startup acceptance: `58e60e4 Configure isolated NADS data roots`.
- Latest full regression: **430 passed, 10 expected skips** (2026-12-24); focused extension/runtime/workspace/provider/artifact suite: **93 passed, 4 expected Docker skips**; focused benchmark/API/database suite: **29 passed**; focused credential-history/security/database/provider suite: **63 passed**; focused multimodal API/allocator/dashboard suite: **22 passed**; focused startup/storage suite: **27 passed**. Resource/provider-manager/dashboard suite: **29 passed**; artifact pipeline/job/API/dashboard suite: **68 passed**; provider adapter/manager/dispatch suite: **48 passed**; orchestration/job DAG suite: **58 passed**; provider adapter/manager/dispatch suite: **47 passed** after active-call fencing; custom provider/database/dashboard suite: **27 passed**; provider adapter/API/manager/dashboard suite: **49 passed**; job/dashboard suite: **41 passed** after workspace filtering and assignment visibility; heterogeneous workflow acceptance: **1 passed**; provider adapter/stream suite: **44 passed**; provider/finance/execution tests: **47 passed**; collaboration recovery/job/database/reassignment suite: **54 passed**; project attribution API/finance/orchestration tests: **43 passed**. Latest previously completed live Docker smoke: **5 passed** for egress restrictions and all four isolated runtime languages; this extension test used mocks. Ollama provider connectivity and model discovery succeeded with one model visible; no inference or unload request was started.
- Persistent workflow listing can now filter to a workspace or unscoped general workflows before pagination. The dashboard selector discovers workspace choices and can show all, one project, or general workflows. Targeted job/dashboard suite: **41 passed**; full regression: **394 passed, 10 expected skips**. Weighted progress remains **63.63%** (previous **63.63%**); dependency-graph visualization and complete cross-workflow controls are still unverified.
- Overall weighted completion remains **65.13%** (previous checkpoint: **65.13%**); **34.88%** remains. Persistent text/JSON artifact pipelines support validated branch/join DAGs, typed compatibility preflight, multiple parent references and per-stage recovery. Failed artifact jobs can be reassigned and resumed with fresh unfinished-stage authorization, within a two-resume limit; completed outputs are immutable. Resource snapshots now include NADS-observed working/unloading calls separately from provider-reported residency and do not infer shared-model idleness. Ready artifact stages remain sequential under current resource admission. Dashboard job cards show dependencies and bounded recovery controls. The existing score for general orchestration remains 68.75% because multimodal transfer, broader workflow recovery, conflict/verification controls and comprehensive dashboard acceptance remain. Automatic idle unloading and reuse remain incomplete. Per-user account policy, multimodal adapters, live cloud acceptance, final security acceptance, and broader project ownership remain.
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
| Selection and recommendations | Partial | Auto allocation, explicit pinned selection, persisted manual/recommend-confirm/authorized-auto modes, global/credential/owned-project constraints, local-only enforcement and explainable team recommendations. Remaining recommendation evidence and capability provenance are tracked in `PROJECT_PROGRESS.md`. |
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
4. Complete trusted provider/runtime/plugin execution and independent lifecycle readiness without automatic package import.
5. Extend heterogeneous typed artifact handover, conversion and conflict verification across general-purpose workflows.
6. Complete registry provenance, multimodal capability evidence and project-scoped secure recovery acceptance.
7. Complete integrated dashboard/workflow acceptance and final Version 1.0 security audit.
8. Run authorized local integration checks only when relevant; do not retry exhausted Qwen coding sessions.

## Safety and external blockers

- Never inspect `.env` contents or return credential material. Authentication APIs return state only.
- Do not make paid provider calls or download models/images/packages without explicit authorization.
- Do not auto-load untrusted plugins. Any future plugin discovery must use an explicit trust/allowlist boundary.
- Do not execute generated content on the host; retain isolated runtime and approval rules.
- Keep services loopback-bound and local inference concurrency at one.
- Live cloud usage, extra package/image acquisition, deployment and destructive data operations require authorization.
- No blocker prevents deterministic implementation and tests at this checkpoint.


## Verified dashboard financial reconciliation and lease recovery

A disposable API-backed browser acceptance using headless Edge reconciled a synthetic unknown-cost reservation: it was visible before reconciliation, the UI showed the settled transition and removed the form, and the owner-scoped aggregate reported $0.25 provider-reported actual cost, $0 reserved, and $0.25 spent. The acceptance made zero provider calls. The financial dashboard criterion is complete; weighted completion is **84.875%**.

The agent-job restart test now persists a running job with an expired lease, disposes the SQLite engine without marking it interrupted, opens a new engine/repository, invokes recovery, and proves completion checkpoints survive while the stale lease cannot write. Agent-job tests passed **44**. Implementation checkpoint `efa8b0e`.


## Multi-workflow restart recovery at 6050893

Recovery acceptance now covers three persisted workflow paths across file-backed database reopen: artifact jobs preserve completed stage output and reject stale leases on resume; linked development-session jobs become interrupted with the active job pointer cleared and are not reclaimed automatically; and collaboration runs are marked interrupted by startup recovery. Focused agent-job/orchestration tests passed **65** and full regression passed **487, 10 expected skips**. This completes the weighted restart/recovery acceptance criterion without asserting that an in-flight provider request itself resumes. Weighted completion is **85.250%**, remaining **14.750%**.


## Live service recheck at 2026-12-25

Docker Desktop Linux Engine **29.10.2** is available. Existing Python 3.12, Node 24 and Rust 1 images were selected by local SHA-256 digest and used without pulling; opt-in Docker isolation, Python/JavaScript/TypeScript/Rust runtime, and restricted dependency-egress tests passed **5/5**. Ollama `/api/tags` is reachable and reports `qwen3.5:9b`; no inference request was issued. No paid call, download, deployment or persistent model change occurred.


## Ordered remaining release plan

Remaining weighted work and concrete acceptance conditions are recorded in `PROJECT_PROGRESS.md`. The next dependency-ordered targets are: complete lifecycle readiness evidence; close adapter/protocol operation gaps under the digest-review boundary; validate adaptive resource decisions with deterministic providers while keeping one local inference; reconcile inventory provenance; then extend heterogeneous typed handover, user/project policy ownership, multimodal conversions and broad acceptance/security matrices. No local model-generation retry is scheduled until a materially different, bounded strategy addresses its prior failure.


## Operation-specific lifecycle readiness

`BaseProvider.adapter_contract()` now reports an optional open-vocabulary mapping from adapter operations to model capability labels. `GET /api/v1/models/{model_id}/lifecycle?operation=...` reports whether a requested operation is unsupported, capability-unknown, capability-unavailable, unverified, or ready; it keeps provider operation support separate from model capability evidence and does not probe the provider. The Hugging Face adapter declares its operation requirements, while unknown custom operations remain unknown until their adapter declares a mapping. Synthetic model acceptance covers a new `terrain_forecasting` capability, unsupported operation and missing model capability. Targeted lifecycle/provider tests: **55 passed**; full regression **488 passed, 10 expected skips**. Weighted completion is **85.750%**, with lifecycle readiness at 75%; broad provider operation coverage remains open.


## Dynamic provider summary and operation readiness at c369b46

Lifecycle readiness now reads open operation-to-capability requirements from each adapter contract, supports a requested operation query, and fails closed for unsupported or unverified operations without probing connectivity. The Hugging Face adapter declares its operation requirements; custom capability labels such as `terrain_forecasting` remain open. Discovery summary counts are derived from registered providers and runtime kinds; redundant fixed commercial-provider counters were removed. Synthetic unknown-provider discovery and lifecycle tests passed in the **60-test** targeted batch. Full regression: **488 passed, 10 expected skips**. Weighted completion remains **85.250%** (previous **85.250%**, remaining **14.750%**) because live operation execution and provider-wide acceptance remain incomplete.


## Lifecycle readiness acceptance advancement

Adapter-declared operation requirements and request-specific capability evaluation are now covered for arbitrary provider operations and capability labels; denied capability and unknown operation states are explicit. Existing local Ollama workflow integration evidence supplies live execution proof, and the new synthetic tests cover operation routing, resource/policy state retention and non-invasive snapshots. Lifecycle readiness advances from **68.75% to 75%**, adding **0.500 weighted points**. Overall completion moves **85.250% ? 85.750%**, remaining **14.250%**. Full regression remains **488 passed, 10 expected skips**. Provider-wide execution/readiness evidence remains unfinished.


## Provider accounting in persistent resource monitoring at d685eb9

The operator resource snapshot now includes the existing bounded, owner-attributed execution/metering aggregate. It reports input/output/total token counts, known cost bases, unknown-cost counts, record-window size and truncation, with no prompts, responses or provider/model identities. The resource snapshot remains stored by the existing history repository and the route remains operator-gated. A real repository-backed API test writes only content-free metering to a temporary SQLite database and verifies the resource API sees the values while execution history remains empty. Resource/financial targeted tests: **24 passed**; full regression: **490 passed, 10 expected skips**. The host/container monitoring-history criterion advances **75% ? 100%**, resource component **87.5% ? 93.75%**, and overall **85.750% ? 86.250%** (remaining **13.750%**). Adaptive remote concurrency remains 75%; laptop local inference remains capped at one.
