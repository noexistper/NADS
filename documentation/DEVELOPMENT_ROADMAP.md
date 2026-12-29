# NADS Development Roadmap and Progress

## Previous continuation: independent lifecycle and exact workspace ownership

At `d3ee76c`, lifecycle snapshot runtime state was separated from inventory state. Current cached resource/runtime evidence is bounded to 60 seconds; stale or missing local resource evidence is unknown and cannot report readiness. Ownerless workspaces and their sessions/artifacts are admin-only for recovery; non-admin routes require exact owner identity. Focused lifecycle/workspace tests: **47 passed**; full regression: **557 passed, 10 expected skips**. Completion is **97.375%**.

## Latest continuation: durable typed collaboration and role recovery

The current implementation persists collaboration role dependencies and typed outputs so dependent roles can resume across a database restart without repeating successful provider operations. The operation call remains subject to ProviderManager authorization and schema validation; internal dependency fields are reserved from user input. Focused orchestration/migration tests: **31 passed**; full regression: **554 passed, 10 expected skips**. Weighted completion at the collaboration checkpoint was **95.625%**.

## Latest continuation: final Docker and owner-isolation checks

Exact-owner enforcement now covers collaboration, agent-job and benchmark histories. The 34-test preloaded Docker isolation/runtime/egress selection passed on Docker 29.10.2; Ollama remains unreachable. Full regression: **556 passed, 10 expected skips**. Weighted completion remains **96.125%** pending extension isolation/reporting, independent snapshot dimensions, the full security matrix and local inference acceptance. Manual dashboard steps and fail-closed local Ollama PowerShell commands are in `PROJECT_PROGRESS.md`.

## Previous continuation: cross-workflow owner isolation

Collaboration, agent-job and benchmark history APIs now deny ownerless legacy rows to non-admins; list and detail checks are exact-owner scoped. Benchmark compare/trend and agent-job list are also filtered by credential owner. Focused set: **86 passed**; full regression: **556 passed, 10 expected skips**. Weighted completion remains **96.125%** pending the full inventory/artifact ownership matrix.

## Previous continuation: collaboration history owner isolation

Collaboration history list and detail reads now hide foreign-owned and ownerless runs from non-admin credentials. Admins retain legacy recovery visibility. Focused orchestration/migration tests passed **32**; full regression passed **555**, with **10 expected skips**. Weighted completion remains **96.125%** because ownership acceptance spans other workflows.

## Previous continuation: explicit lifecycle health observation

Passive lifecycle reads remain non-invasive. An operator can explicitly probe one model provider, receive the timestamped health result and persist a caller-scoped lifecycle snapshot. The lifecycle suite passed **16**; full regression passed **554**, with **10 expected skips**. Weighted completion is **96.125%**.

## Previous continuation: provider configuration and expiring evidence

At checkpoints `dfcabef`, `fadc795` and `81aaba8`, NADS added provider-neutral operation dispatch with bounded input/output schema checks, a persistent provider-connection registry for arbitrary protocol labels, and source/timestamp/expiry metadata for open-vocabulary capability evidence. Provider credentials remain process-only; saved connections cannot execute without a registered adapter that opts into managed settings and matches the protocol. Expired capability evidence is no longer eligible for allocation, lifecycle readiness, artifact dispatch or provider execution. The queued artifact acceptance now spans distinct providers and unlike capability labels with a parallel fan-out, audited reassignment and validated join. Full regression: **549 passed, 10 expected skips**; focused capability/model/provider/artifact suite: **118 passed**. Weighted completion is **94.375%**.

Docker Engine and the local Ollama endpoint are unavailable at this checkpoint, so do not treat earlier live runtime evidence as a current live verification. The outstanding weighted criteria are trusted extension isolation/provider report coverage, one lifecycle snapshot criterion, cross-workflow owner/security acceptance, and final local/live delivery verification. The provider-connection dashboard browser run was blocked by automatic command review (“blocked by policy”); Docker and Ollama are also currently unavailable. Resume from `PROJECT_PROGRESS.md`; do not reopen completed typed I/O, resource scheduling, financial controls, or already-accepted dashboard areas.

## Current typed I/O and conversion checkpoint

Implementation checkpoint `31c351c` completes typed artifact conversion and bounded JSON contract validation. Pipelines can explicitly select an already-registered converter per dependency edge for immediate or queued execution. Source artifacts are reopened through workspace scope and hash/length/media/format checks; converter and target size limits, destination input contract and format adapter are checked; stored conversion provenance links source and target hashes. No implicit conversion occurs. JSON schema definitions are capped at 16 KB and depth eight and support only the documented subset (`type`, `const`, `enum`, numeric bounds, string/array bounds, `items`, `properties`, `required`, boolean `additionalProperties`); unsupported keywords fail closed during preflight. Regression passed **533**, with **10 expected skips**. The three targeted artifact dispatch, workspace API and job suites passed **86**. The live Docker isolation/runtime/egress batch passed **34**, including all five enabled smoke checks against existing local image digests. Ollama tags were reachable (`qwen3.5:9b`); no inference, image pull or dependency acquisition occurred. Generic I/O/artifact handling advances from 87.5% to 100%, weighted total from **89.500%** to **90.750%** (remaining **9.250%**). The prior provider/plugin, connection lifecycle, orchestration, ownership/security and broad acceptance rows remain open.

## Current registry provenance checkpoint

Implementation checkpoint `329154f` adds provider-level inventory reconciliation to the existing persisted discovery summary: protocol, runtime kind, complete-inventory declaration, result state, normalized count and deactivated model IDs. Conflicting deployment identities are quarantined before `save_many`, preserve the existing provider owner, mark the source conflicted and prevent that report from causing inventory removals. The existing custom endpoint lifecycle, pricing preservation and partial-versus-complete inventory behavior remain intact. Discovery/database/custom-provider/registry targeted tests passed **38**; full regression passed **525**, with **10 expected skips**. Docker runtime/egress remains **5/5** on preloaded local images; Ollama tags are visible and no inference ran. The provenance criterion advances 75% to 100%, bringing weighted completion to **89.500%** (previous **88.750%**, remaining **10.500%**). The separate operator-configurable provider connection lifecycle remains partial.

## Verified project-scoped model policy milestone (current)

At the current checkpoint, model-selection constraints are project scoped in addition to global and credential-owner scopes. The project owner can persist a mode, provider allowlist, preferences, pins, exclusions and local-only rule; project IDs are authorized against the owned project record, and policy updates/history are durably attributed to the scoped policy. Allocation, model recommendation, collaboration-team selection, artifact-team recommendation, autonomous development scheduling and ProviderManager's pre-probe execution gate all receive the project policy. A project-selected pinned-model denial is accepted to occur before any provider callback. The dashboard can inspect and edit policy for the selected project. Lifecycle readiness now has an independent no-probe state matrix for adapter, authentication, connectivity, provider operation, trust, policy and resource outcomes. Targeted policy/scheduler/allocator/provider/collaboration/media/project/dashboard suite: **148 passed**; lifecycle/API/dashboard suite: **26 passed**; full regression: **524 passed, 10 expected skips**; live preloaded Docker runtime/egress checks: **5 passed**. Docker Engine 29.10.2 and Ollama inventory are reachable; no inference was run. Project policy moves 75% to 100%, lifecycle readiness 81.25% to 87.50%, and weighted project completion is **88.750%** (previous **87.750%**, remaining **11.250%**). This does not satisfy the remaining platform release scope.

## Current universal allocation and manual-selection milestone

At `78318aa`, automatic coding-model selection uses registered providers whose execution scope is local; the scheduler no longer has a provider-name allowlist or a named-provider fallback. Its model capability probe is routed through ProviderManager, and the selected dynamic provider is persisted with the task. Saved `manual` and `recommend_then_confirm` policies block the autonomous probe; a manually selected model still uses the explicit allocator selection path. Resource scheduling remains capped at one local inference. Targeted scheduler/allocator/policy/orchestration tests: **49 passed**; full regression: **513 passed, 10 expected skips**. Manual selection moved 75% to 100%; policy component is **93.75%** and total weighted completion **87.750%** (previous **87.250%**, remaining **12.250%**). Persistent ownership, provider integration and general acceptance remain unfinished.

## Project policy and lifecycle readiness acceptance (current)

Global, credential and owned-project model-selection policies now flow through the allocator, collaboration selector, artifact-team recommender, autonomous development scheduler, intelligence execution API and central ProviderManager authorization before any provider probe. Project IDs are resolved against owned workflow records; read, write and audit history are owner-scoped. Manual mode, project pins, exclusions, allowed providers and local-only rules retain their existing semantics. Project policy controls are in the dashboard. Lifecycle readiness independently exercises missing adapter, authentication-required/unknown/configured, unknown/unavailable connectivity, configuration-only scope, unsupported operation, policy/trust/resource blocks and runnable state without calling provider health methods. File-backed SQLite verifies policy and history persistence. Lifecycle/API/dashboard focused set: **26 passed**; full regression: **524 passed, 10 expected skips**. Live Docker runtime and restricted egress: **5 passed**; Docker Engine 29.10.2 and Ollama inventory are reachable, with no inference. Weighted completion is **88.750%**, previous **87.750%**, remaining **11.250%**. Next priority is the incomplete provider/runtime/plugin connectivity criterion; no untrusted source import or package acquisition is authorized.

## Latest artifact adapter integrity verification

At implementation checkpoint `25b60c4`, trusted artifact adapter dispatch checks the same exact digest and persisted trust state as activation, and also rehashes the resolved source file before returning an adapter for use. This prevents a post-activation source change from retaining trusted dispatch status. The dynamically loaded synthetic adapter tamper test passed in the **34-test** artifact dispatch/trust batch; full regression is **509 passed, 10 expected skips**. This fixes an integrity gap but does not advance weighted completion because ownership and multimodal handover acceptance remains broader.

## Current lifecycle ownership checkpoint

At `c196f5b`, lifecycle event history became credential-scoped. Observations are deduplicated per principal and model, the history API filters ordinary principals before applying paging, and an additive migration adds a nullable owner field without changing old rows. Admin retains access to legacy unowned events. The lifecycle route now exposes an independent extension-trust dimension, performs no provider probe, and reports revoked/source-invalid adapters blocked even when connectivity cache is stale. The scoped-history acceptance and additive-migration tests passed within a **22-test** lifecycle/database/trust batch; full regression passed **508**, with **10 expected skips**. The lifecycle history criterion advanced 75% to 100%; weighted completion is **87.250%** (previous 86.750%, remaining 12.750%). Other lifecycle readiness and provider-wide extension criteria remain open.

## Current trust-boundary repair

At `2b5dbb6`, ProviderManager now revalidates a trusted extension's persisted approval and source digest before calling its rate-limit reporter and before availability callbacks for embeddings, audio transcription, speech generation and video generation. This closes a revocation window left by direct availability calls; execution still rechecks trust before the operation itself. A synthetic adapter revoked inside its quota callback is blocked before later availability or embedding callbacks. Provider/adapter/trust tests: **61 passed**; full regression: **504 passed, 10 expected skips**. This defect fix does not close the weighted provider/plugin acceptance (still 75%). No live or paid provider call occurred.

## Current verified milestone: adaptive resource scheduling

The latest implementation checkpoint `05162ce` closes the weighted resource-management criterion based on the existing acceptance checklist. Full regression is **503 passed, 10 expected skips**; focused resource/provider/runtime tests are **48 passed**; live tests against preloaded Docker images are **5 passed** (Python isolation, JavaScript, TypeScript, Rust and restricted dependency egress). Docker Engine 29.10.2 and local Ollama are reachable; installed model inventory includes `qwen3.5:9b`. No model inference, paid calls, downloads or deployment occurred in this milestone.

Resource acceptance covers persisted request-quota waits, pressure-aware admission, per-provider request serialization and fresh quota checks, local single-inference admission, eligible resident reuse, denial of active-model unload, idle unload only after persisted idle policy and restart checks, and persisted snapshots reconciling provider calls with queued/running jobs. Overall weighted completion is **86.750%**, previously **86.250%**, with **13.250%** remaining. Next work starts at trusted provider/runtime/plugin connectivity and lifecycle readiness, then registry provenance, heterogeneous workflow verification, user policy ownership, multimodal compatibility and final security/recovery acceptance. This evidence does not close language-specific natural-language delivery beyond the already accepted TypeScript run.

## Prior milestone: TypeScript lifecycle acceptance and repair reliability

The fresh local TypeScript natural-language delivery test completed its persisted lifecycle through isolated Docker testing, reviewed repair proposals, requirement validation and delivery. Four proposal approvals were recorded; no manual code was supplied. This earlier checkpoint used local Ollama at a 4096-token context, single-job inference and the preloaded digest-pinned Node image with network disabled. No paid call or download occurred. Reported provider quotas serialize dispatch per provider and are rechecked after resource waits. At that point full regression was **501 passed, 10 expected skips**. Revocation and changed source after activation stop an external-agent discovery callback before adapter code runs. Implementation checkpoints: `561a5a2`, `5d00010`, `38c6222`.

The acceptance exposed stale diagnostics from prior failed runs. Repair routing now uses the most recent failed isolated run. Bounded TypeScript evidence repair proposals cover native source-extension mismatch, URL named-import errors and an absent parent directory at a reported synchronous write. Each proposal still requires the established review gate. This closes the specific TypeScript integration defects but does not close the broader provider/plugin, heterogeneous handover, multimodal, ownership or universal acceptance criteria.

## Next weighted criteria

Continue from the incomplete criteria table in `PROJECT_PROGRESS.md`: trusted adapter/runtime/plugin execution and revocation; operation readiness; provider quota and residency scheduling; registry provenance; heterogeneous handover and recovery; user policy ownership; typed conversion validation; and final acceptance/security. The next implementation should close one full provider/plugin vertical path with deterministic acceptance, then proceed without reopening already complete dashboard or financial criteria.

## Content-free metering for history-disabled execution at 785fa95 / 3e6beca

`record_history=false` still suppresses prompt/response history, but normalized ProviderManager text, streaming, embedding, transcription, speech and video calls now persist content-free token, time and cost accounting in an additive table. Execution cost summaries merge this table with ordinary history while retaining credential/provider/model scope and bounded pagination. Focused financial/provider tests passed **82**; full regression passed **486, 10 expected skips**. Financial token/rate criterion is now complete, bringing the fixed weighted estimate to **84.500%**. Automatic retention policy and unbounded user-visible summary/export remain open operational work.

## Live runtime and network isolation verification

At the current release checkpoint, five opt-in Docker integration checks passed using preloaded digest-pinned Python, Node and Rust images: Python isolation, JavaScript, TypeScript, Rust and restricted dependency egress. Docker had no leftover NADS smoke containers. Ollama was reachable and listed `qwen3.5:9b`; no inference or downloads were performed. These checks do not satisfy full language-specific project-delivery acceptance; no score change.

## Persistent job restart acceptance at 2b128f8

The persistent artifact-job path now has a file-backed restart acceptance: close/dispose the original SQLite engine after a completed-stage checkpoint and interruption, create new engine/session/repository instances, then resume. Ownership, priority and finished output persist; resume clears historical paid authorization and issues a new lease; stale workers cannot append or complete. Agent-job suite: **44 passed**; full regression: **484 passed, 10 expected skips**. Broad workflow restart coverage remains open. Weighted Version 1.0 completion is **83.875%**.

## Current release work: scoped token accounting

At implementation checkpoint `df31925`, the existing execution cost summary and dashboard expose credential-scoped input, output and total token aggregates with a per-field unreported count. This was verified with financial repository, authenticated API ownership, and dashboard acceptance tests (35 passed), followed by the full regression (483 passed, 10 expected skips). Weighted completion is 83.125%. All-path accounting for executions configured without history recording and lifetime aggregates beyond the bounded history window remain open; continue with the incomplete weighted criteria in `PROJECT_PROGRESS.md`.

## Dashboard task-control acceptance

Headless Edge against a temporary API-backed NADS instance verified project filter isolation, unfiltered visibility, queued-job priority editing, and pause/resume/cancel state controls. The resume dialog was declined for paid execution; the job resumed without authorization. No provider invocation occurred, and a second project's queued job was unchanged. Together with prior browser task dependency/session evidence and API authorization tests, the weighted project task/control criterion is now complete. Overall weighted score is 83.500%. Full regression remains 483 passed, 10 expected skips; no source changed after the run.

## Editable recommendation and local discovery readiness at 018aa22

The dashboard now presents model/role assignment editors for each recommended heterogeneous team member, keeps evidence reasons visible, rejects blank/duplicate role or model assignments, and forwards the exact edits through the separate confirmation action. Paid authorization remains false unless independently checked. Headless Edge tested this with a synthetic response and intercepted confirmation payload; no provider call occurred. Fresh local discovery also exposed a readiness bug: Ollama provider records reported installed models as available, but the adapter lacked a local inventory kind, so normalization downgraded them to discovered. Ollama now declares its inventory kind `local`; unknown remote inventory remains non-runnable until separate evidence.

Targeted discovery/normalizer/dashboard/orchestration checks: **78 passed**; full regression: **482 passed, 10 expected skips**; `node --check frontend/app.js` and `git diff --check` passed. The dashboard recommendation criterion is complete; overall weighted completion is **82.500%** (**82.125% â†’ 82.500%**, 17.500% remains). One local model is available, so live two-model recommendation is correctly unavailable without another authorized executable model. The test used deterministic synthetic team data and made no inference or paid call.

Temporary headless Edge acceptance also verified a visible dependent task and active â†’ paused â†’ active â†’ cancelled session controls without inference. This does not close the project task/control criterion: queued-job priority, project-scoped filtering and remaining workflow job types still need integrated browser evidence.

At `144e7ba`, priority control is covered at the API boundary: operator role and 0â€“9 constraints are enforced, read-only users are denied, and only queued jobs can be reprioritized. The jobs/dashboard suite passed **45**; full regression passed **483, 10 expected skips**. The score remains **82.500%** because project filtering and queued job controls across all dashboard job kinds still need complete browser acceptance.

## Verified extension manifest dashboard integration at 12ced4c

The operator extension form now parses an optional JSON object and sends it as manifest metadata. Invalid JSON and non-object values are rejected before a request. The existing API remains authoritative for runtime/artifact metadata constraints; operator trust still names the submitted source digest, and no package is acquired or dynamically imported. Headless Edge acceptance verified submission, exact-digest trust and persisted runtime metadata. Combined with the earlier dashboard browser run over model inventory/filter, price editing, custom-model retire/reactivate and provider resource reports, this completes the dashboard model/provider manager criterion.

Focused dashboard/trusted-extension suite: **10 passed**; full regression: **482 passed, 10 expected skips**; `node --check frontend/app.js` and `git diff --check` passed. Docker Desktop 29.10.2 and Ollama inventory were reachable. No inference, paid calls, downloads or deployment. Overall completion at that earlier checkpoint was **82.125%** (**81.750% â†’ 82.125%**); the dynamic model/provider manager criterion is complete. Broader provider reports, remaining dashboard job/financial controls, recovery/security evidence and cross-runtime delivery remain open.

## Verified model allocation at 9481af4 / 874d923

Completed the automatic recommendation evidence criterion by extending the common allocator, rather than adding a second recommendation path. It ranks capability-eligible candidates using optional user-visible benchmark score and duration, cached availability, known cost, residency/resource fit, context and saved preferences, and returns the evidence and explanation. Unknown price is not treated as free; a recent provider failure is removed. The API accepts arbitrary benchmark category identifiers. No provider inference is performed during ranking.

Synthetic unknown-provider acceptance, API forwarding/validation, agent-team regression and full suite passed: **481 passed, 10 expected skips**. Targeted allocator/API/orchestration suite: **85 passed**, latest allocator/API: **17 passed**. Weighted completion: **80.750% â†’ 81.750%**. The remaining weighted criteria are not changed by this milestone.

## Verified dashboard recovery at f5fd98b

Dashboard HTML had nested proposal and development-session forms. Browsers discarded the inner form, and frontend setup then threw while binding its listener. Corrected form boundaries, moved state declarations before use, and added a structural regression guard. A real headless Edge session verified authentication, model inventory/filtering, rate update, project create/pause and disconnect against temporary state.

Regression **476 passed, 10 expected skips**; dashboard tests **2 passed**; live Docker/runtime/restricted-egress **34 passed**; local Ollama integration **1 passed**. Headless Edge confirmed that all initial dashboard sections refresh without errors. Previous and current weighted completion remain **80.750%**. Remaining dashboard controls, provider-wide reporting, broader multimodal conversion, recovery/security acceptance and successful general-purpose model-generated delivery remain open.

## Verified release work at ea10efb / 2db4eea

Persistent lifecycle sessions now carry an optional owner-linked project identity from planning/creation through queued work and each model-backed executor stage. ProviderManager rechecks ownership and project policy, while financial reservations include both workspace and project scopes and settle/reconcile them together. The migration is additive and old sessions remain valid without a project link.

Verification: **476 passed, 10 expected skips** in an isolated checkout; focused ownership/budget/provider/scheduler/repair tests **117 passed, 4 expected Docker opt-ins skipped**; Docker/runtime/restricted-egress integration suite **53 passed**; local Ollama lifecycle integration **1 passed**. A synthetic external provider verifies linked workspace/project accounting while preserving the paid-call gate. No actual paid calls, downloads or deployment.

Weighted completion remains **80.750%** (previous **80.750%**); this closes part of cross-workflow project attribution but does not complete all generic ownership, dashboard, provider reporting, multimodal or recovery criteria. Implementation `2db4eea`.

## Verified release work at 4e662fe

Resource admission reuses Ollama-reported resident context without double-counting and continues to enforce the configured GPU reserve. `NADS_WORKSPACE_DOCKER_HOST` now supports only local Windows named pipes and Linux Unix sockets, allowing Docker Desktop's active Linux engine pipe to be selected while failing closed for TCP/remote endpoints. The live acceptance harness respects the configured context limit.

Full regression: **473 passed, 10 expected skips**. Live Docker/runtime checks: **5 passed**; restricted egress: **1 passed**; local Ollama lifecycle integration: **1 passed**. The JavaScript natural-language delivery attempt completed planning, implementation, isolated tests, bounded repair and documentation but remained unvalidated after generated test assertions continued to fail. Requirement validation blocked delivery; the persisted temporary acceptance evidence is documented in `PROJECT_PROGRESS.md`.

Previous **80.500%**, verified **80.750%**, remaining **19.250%**. Implementation `4e662fe`.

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


## Measured operational model evaluation (2026-12-24)

- The existing bounded, operator-managed benchmark definitions now support deterministic latency SLO, input/output token ceiling, and known-cost ceiling criteria alongside response-quality scoring.
- Evaluation consumes only normalized execution time, token usage, and cost metadata from ProviderManager. Missing token counts and unknown/unreported cost fail closed; non-finite values are rejected or sanitized. No generated code or judging model is executed.
- Standard ProviderManager authorization and financial reservation behavior remain in effect, including paid-call authorization and optional project scope.
- Benchmark, comparison, and trend dashboard selectors now load built-in and operator-managed categories dynamically. Targeted benchmark/dashboard tests: **18 passed**; full regression: **448 passed, 10 expected skips**. Existing digest-pinned local Docker smoke tests: **5 passed**.
- Weighted completion: previous **69.50%**, current **70.00%**, remaining **30.00%**. The capability evaluation fourth criterion advanced from 0% to 25%; this is partial because multimodal operation benchmark execution remains.
- Implementation checkpoints: `3f22c33 Score measured model latency token and cost budgets`, `31a13d4 Load benchmark categories from registry`.

## Latest release integration evidence (2026-12-24)

- Five live restricted Docker checks passed using already-installed digest-pinned images and `--pull=never`: dependency-egress destination enforcement, hardened isolated Python execution, and offline JavaScript, TypeScript, and Rust runtime tests. No packages were acquired.
- Full regression: **445 passed, 10 expected skips**. Skip conditions remain opt-in; Docker executable/image settings were passed only to the smoke-test process and were not persisted.
- Weighted completion remains **69.50%** (previous **69.50%**). This adds live evidence but does not satisfy a complete weighted criterion by itself. The unfinished criteria in the weighted progress table remain the work plan; next closure work is complete capability evaluation and trusted extension acceptance, followed by safe resource lifecycle, heterogeneous general-purpose workflows, user/project financial policies, dashboard controls, and integrated release acceptance.
- No paid provider calls, model inference, downloads, or deployment were performed.

## Central local inference admission and residency reuse (2026-12-24)

- ProviderManager now serializes every local model execution family behind one process-level single-flight gate. This closes direct API overlap that previously bypassed the workspace scheduler's one-job guard. Waiting calls are visible in resource snapshots; stream cancellation can stop a queued waiter.
- ModelAllocator now prioritizes an eligible Ollama/runtime-resident model when user preferences and confirmed capability fit are otherwise equal, reducing avoidable model reloads. Existing RAM/VRAM/context admission and explicit operator unload remain in force.
- Verification: focused resource/provider suite **38 passed**; full regression **433 passed, 10 expected skips**.
- Progress moved from **68.50%** to **69.50%**: single-inference admission advanced from 75% to 100%, and provider residency/reuse from 50% to 75%. Cross-process admission, automatic safe idle unloading, and adaptive multi-provider concurrency remain incomplete. No live model unload or paid provider call occurred.
- Implementation checkpoint: `98cc5b0 Enforce local inference admission and model reuse`.

## Trusted extension and runtime onboarding (2026-12-24)

- Includes provider, external-agent, runtime, and artifact-adapter manifest kinds. Manifests persist in SQLite and require an operator trust action against the submitted SHA-256 package-source digest. Submission, trust and revocation are audited by credential identity. Revoked manifests fail closed during provider execution and artifact adapter dispatch.
- Provider activation verifies the actual loaded source-file digest and exact provider name/protocol/operation contract. No untrusted package is dynamically imported or downloaded; installation/loading remains an explicit trusted deployment operation.
- Unknown data-only runtime definitions are available after trust. The runtime image must be preloaded and SHA-256 identified. File suffixes, manifests, test argv, memory, scratch and timeout limits are validated. Lifecycle inference, task path selection and isolated execution accept unknown language names through the runtime registry.
- Custom runtimes continue using `--pull=never`, `--network=none`, read-only root, non-root uid, dropped capabilities, no-new-privileges, bounded memory/CPU/pids/tmpfs, and bounded timeout. Their test command is passed as individually shell-quoted arguments inside the container.
- Verification: full regression **430 passed, 10 expected skips**; focused onboarding/runtime/workspace/provider/artifact suite **93 passed, 4 expected live-Docker skips**. Custom container invocation and isolation flags were tested with mocks; no live custom runtime was run.
- Overall progress: previous **66.63%**, current **68.50%**, remaining **31.50%**. The provider/runtime trusted-plugin criterion is 75%, not complete: automated package discovery/loading and broader external-agent interoperability remain.

## Open-vocabulary measured capability evaluation (2026-12-24)

- Implementation checkpoint: `0903923 Add trusted extension and runtime onboarding`; the full regression rerun is green.
- Added an operator-managed SQLite registry for custom benchmark definitions. Categories and capability identifiers are extensible and are not tied to model/provider identities. Definitions accept only bounded deterministic methods (exact numeric, text rubric, and static-AST code contract); unsupported methods and malformed scoring input fail closed.
- The existing benchmark engine loads custom definitions, executes through central ProviderManager authorization/budget paths, and stores per-case results. Comparison and trend accept open category IDs. Unknown synthetic provider/model/capability tests verify identity agnosticism.
- Benchmark records retain sanitized pricing basis/source per test and expose aggregate input/output token counts and reported/estimated/unknown cost summaries after database reload.
- Verification: full regression **421 passed, 10 expected skips** after the final repository-summary serialization assertion; targeted benchmark/API/database tests: **29 passed**.
- Progress moved from **65.13%** to **66.63%** because custom measured evaluation history advanced from 25% to 100%. Authorized multimodal/resource/cost evaluation is still 0%; no complete capability-evaluation claim is made.

### Next criterion-closure order

1. Trusted provider/runtime/plugin onboarding, including trust boundary, versioned adapter contract validation, explicit activation and restart-persistent inventory without dynamic untrusted code loading.
2. Adaptive resource scheduling and residency reuse/unload with deterministic fake providers, one-inference laptop cap, observed resource evidence and bounded recovery acceptance.
3. Typed multimodal artifact transfer/conversion with explicit consent, compatibility validation and durable heterogeneous workflow evidence.
4. User/project ownership, policies and financial attribution across workflows, preserving credential-scoped safeguards and paid execution authorization.
5. Unified dashboard controls and integrated restart/security/resource/budget acceptance; publish a release only when every weighted criterion is verified.

## Credential-scoped execution history (2026-12-24)

- Code checkpoint: `ff97c99 Scope execution history to credential owners`.
- Persisted execution records now include a nullable credential-owner identity derived from the existing one-way API key hash. Read-only history queries, details, aggregate statistics, cost summaries, performance and comparisons are scoped to the authenticated credential. Admin/operator visibility remains unchanged.
- Added an additive/idempotent SQLite migration that preserves preexisting rows. Read-only users cannot retrieve another credential's prompt/response or unowned legacy rows. Human account management and project-level ownership are not implied.
- Targeted security/database/provider tests: **63 passed**; full regression: **418 passed, 10 expected skips**; `node --check` and `git diff --check` passed. No production database was migrated.
- Weighted completion remains **65.13%** (previous **65.13%**); user accounts and broad history/policy/security acceptance remain incomplete.

## Provider-agnostic multimodal execution selection (2026-12-24)

- Code checkpoint: `4bda8ed Generalize multimodal provider selection`.
- Image analysis, audio transcription, speech generation and video generation no longer constrain provider identity to a fixed provider literal. Explicit provider restrictions use the allocator's open provider-name filter; blank provider/model fields allow policy-constrained capability allocation across registered adapters.
- Allocation checks both evidence-backed model capabilities and adapter implementation of the requested operation. The dashboard lists registered models and providers dynamically and supports custom values.
- Synthetic unseen provider/model tests cover each modality and operation routing. Targeted tests: **22 passed**; full regression: **415 passed, 10 expected skips**; JS syntax/whitespace checks passed. Live restricted Docker integration was rechecked: **5 passed** for egress restriction and offline Python/JavaScript/TypeScript/Rust runtimes. Ollama availability/discovery returned available with one model. No model inference or paid provider calls were used.
- Weighted completion remains **65.13%** (previous **65.13%**) because general-purpose multimodal workflow, artifact transfer, and provider feature completeness remain open.

## Isolated application startup and data roots (2026-12-24)

- Code checkpoint: `58e60e4 Configure isolated NADS data roots`.
- Added `NADS_DATABASE_PATH` and `NADS_WORKSPACE_ROOT` while retaining the existing backend-local defaults. Database parent directories are created before normal additive initialization; workspace root selection remains overridable by explicit service injection.
- Subprocess acceptance started the application lifespan against temporary storage and checked health, dashboard, and workspace creation. Focused tests: **27 passed**; full regression: **412 passed, 10 expected skips**. No existing database/workspace was used by this acceptance.
- Weighted completion remains **65.13%** (previous **65.13%**). This isolates test/development instances but does not close persistence recovery or deployment acceptance criteria.

The next release batch remains integration-led: close high-impact auth/policy gaps, verify dashboard controls against real app routes, and advance security/recovery acceptance. Current platform remains not production-ready, with multimodal artifact handling, cross-workflow ownership/policies, comprehensive resource scheduling, dynamic plugin onboarding, and live dashboard acceptance outstanding.

## Integrated artifact failure and recovery acceptance (2026-12-24)

- Test/documentation checkpoint: `bab0880 Verify artifact DAG failure recovery end to end`.
- Extended the synthetic persistent-DAG acceptance through queue, worker execution, injected branch failure, operator reassignment, bounded resume with fresh authorization, reuse of completed stages, parent artifact join and persistent delivery inspection.
- The same test verifies the failed stage and dependent wait states before intervention; no generated project file or artifact was manually repaired. It uses a deterministic synthetic local provider and is not live inference or browser automation.
- The latest local Docker acceptance separately passed **5** restricted checks (dependency egress, isolated Python, and Python/JavaScript/TypeScript/Rust runtime checks). Ollama availability and discovery returned available with one model; inference was not started.
- Full regression: **411 passed, 10 expected skips**. Overall weighted completion remains **65.13%** (previous **65.13%**); live resource policy, multimodal acceptance and final dashboard/security acceptance remain.

## NADS-observed model call state (2026-12-24)

- Implementation checkpoint: `ceaaf55 Report observed provider model call states`.
- ProviderManager now exposes bounded active/unloading state by normalized provider/model identity. The operator resource snapshot reports those calls separately from runtime-reported Ollama residency, and the existing dashboard resource view receives the live snapshot.
- Resident models are not called idle based solely on absence of an NADS call because another local application may be using them. This adds observation, not automatic unload or adaptive scheduling.
- Resource/provider-manager/dashboard suite: **29 passed**; full regression: **411 passed, 10 expected skips**. Current read-only Docker Engine 29.10.2 and Ollama `/api/ps` checks succeeded; no inference or unload request was started.
- Weighted completion remains **65.13%** (previous **65.13%**). Safe automatic idle detection, reuse and resource-aware scheduling remain incomplete.

## Durable typed artifact dependency DAGs (2026-12-24)

- Implementation checkpoint: `9b9395c Add durable typed artifact dependency graphs`; failure recovery checkpoint: `861ed34 Add bounded recovery for failed artifact jobs`.
- Extended the existing artifact pipeline with optional per-stage dependencies, preserving the old ordered-chain behavior when omitted. Dependency indexes, duplicate/self references and cycles are rejected before queueing or provider calls.
- Compatible join stages receive each parent as a separate persisted artifact reference. The scheduler dispatches dependency-ready work through existing central admission one stage at a time. Persistent jobs checkpoint stages by index, prevent joins from checkpointing before all parents, accept independent branch completion order, and reuse verified artifacts after interruption. The dashboard reports stage edges.
- Added explicit failed-job recovery with the existing two-resume maximum. Operators can replace only unfinished stages on failed jobs; completed branch checkpoints remain immutable, external authorization is checked fresh for unfinished providers, and the dashboard hides resume after the bound is reached.
- Artifact pipeline/job/API/dashboard suite: **68 passed**; full regression at that milestone: **409 passed, 10 expected skips**; frontend syntax and `git diff --check` passed.
- Weighted completion remains **65.13%** (previous **65.13%**). Typed multimodal adapters, broader failure/retry recovery, cross-workflow controls and graphical dependency visualization remain.

## Normalized Anthropic streaming (2026-12-24)

- Added Anthropic Messages SSE translation to the existing provider stream contract: bounded event parsing, text deltas, cache-aware input/output tokens, stop reason and provider metadata. Malformed and unterminated streams fail closed.
- Regression uses mocked HTTP streams only. Provider adapter/manager/dispatch suite: **48 passed**; full regression: **401 passed, 10 expected skips**. No live cloud call was made.
- Weighted completion remains **65.13%** (previous **65.13%**). Provider streaming/report parity and broader acceptance remain incomplete.

## Dependency-aware persistent collaboration (2026-12-24)

- Added optional role dependency edges to direct and queued collaborations. The engine validates role references, duplicate/self edges and cycles before dispatch, runs ready roles concurrently and hands at most 3,000 characters of predecessor output to each dependent role as untrusted evidence.
- The dependency graph is persisted with collaboration history and must match on resume. Failed prerequisite stages block dependent stages without making a model call. The dashboard accepts dependency JSON and shows edges on workflow cards.
- Orchestration/job DAG suite: **58 passed**; full regression: **400 passed, 10 expected skips**; frontend syntax check passed.
- Weighted completion remains **65.13%** (previous **65.13%**). Typed artifact pipelines are still sequential; branch/merge artifact DAGs, broader recovery acceptance and multimodal handover remain.

## Active-call fencing for model unloading (2026-12-24)

- ProviderManager now tracks active generation, streaming, embedding, transcription, speech and video calls per provider/model. An unload conflicts with an active call; new NADS calls are held off while unload is in progress.
- The Ollama unload adapter remains operator-only and resident-only. Targeted provider adapter/manager/dispatch suite: **47 passed**; full regression: **398 passed, 10 expected skips**.
- Weighted completion remains **65.13%** (previous **65.13%**); this strengthens safe residency controls without completing automatic idle detection or reuse.

## Reversible custom model retirement (2026-12-24)

- Added a soft-retirement operation for custom endpoint models. It removes the model from active NADS inventory and the in-memory registry while preserving the database record and history. Re-registering the same ID reactivates and updates it.
- Added operator-only `DELETE /api/v1/models/custom/{model_id}`, a confirmed dashboard Retire action, execution rejection for inactive custom records, and a persisted `removed_model` change event.
- Custom provider/database/dashboard tests: **27 passed**; full regression: **397 passed, 10 expected skips**; frontend syntax passed.
- Weighted completion moved from **64.38%** to **65.13%** because registry lifecycle/configuration evidence advanced from 50% to 75%. Dynamic provider connection configuration, trusted plugin onboarding, and broad lifecycle controls remain.

## Heterogeneous persistent workflow acceptance (2026-12-24)

- Extended the end-to-end synthetic acceptance path with previously unseen provider and model identities. The flow verifies recommendation without provider calls, operator queue confirmation, pause, audited participant reassignment, resume, heterogeneous execution, persistence and output/history inspection.
- Focused acceptance: **1 passed**; full regression: **395 passed, 10 expected skips**. No paid or live provider calls were made.
- Weighted completion moved from **64.13%** to **64.38%** because the general-purpose deterministic acceptance criterion advanced from 25% to 50%. Live UI acceptance, generic dependency DAGs, broader failure/restart scenarios, and multimodal handover remain.

## Explicit resident-model unloading (2026-12-24)

- Added an optional model-unloading method to the provider contract and implemented it in the Ollama adapter. It checks current residency first, uses the empty generation request with `keep_alive: 0`, and never removes the installed model.
- Added an operator-only endpoint, dashboard confirmation, and durable model-change event. Providers without the declared interface remain unsupported; no automatic unload policy was introduced.
- Provider adapter/API/manager/dashboard suite: **49 passed**; full regression: **395 passed, 10 expected skips**. No live unload or inference call occurred.
- Weighted completion moved from **63.63%** to **64.13%** because the resource-management residency criterion advanced from 25% to 50%. Automatic idle detection, safe global scheduling, model reuse, and adaptive concurrency remain open.

## Explicit resident-model unloading (2026-12-24)

- Added an optional model-unloading method to the provider contract and implemented it in the Ollama adapter. It checks current residency first, uses the empty generation request with `keep_alive: 0`, and never removes the installed model.
- Added an operator-only endpoint, dashboard confirmation, and durable model-change event. Providers without the declared interface remain unsupported; no automatic unload policy was introduced.
- Provider adapter/API/manager/dashboard suite: **49 passed**; full regression: **395 passed, 10 expected skips**. No live unload or inference call occurred.
- Weighted completion moved from **63.63%** to **64.13%** because the resource-management residency criterion advanced from 25% to 50%. Automatic idle detection, safe global scheduling, model reuse, and adaptive concurrency remain open.

## Dashboard workflow assignment visibility (2026-12-24)

- Job cards now show workspace scope and each assigned collaboration role/provider/model pair, in addition to current workflow status and errors.
- Targeted job/dashboard suite: **41 passed**; frontend syntax check passed. No provider execution occurred.
- Weighted completion remains **63.63%** (previous **63.63%**); assignment visibility is part of the already-scored workflow-monitoring criterion. Per-task live progress, dependency graphs, and complete controls for all job types remain.

## Workspace-scoped workflow visibility (2026-12-24)

- Added database-level filters to persistent job listing for a specific workspace or for general workflows without a workspace. The two filters are mutually exclusive and run before pagination.
- Added a dynamic dashboard selector for all workflows, each discovered workspace, or unscoped general workflows.
- Targeted job/dashboard tests: **41 passed**; full regression: **394 passed, 10 expected skips**; JavaScript syntax check passed.
- Weighted completion remains **63.63%** (previous **63.63%**). The selector improves project monitoring, but dependency graph visualization and full controls across workflow types remain incomplete.

## Audited pipeline model reassignment (2026-12-24)

- Added operator-only reassignment for unfinished stages of paused/interrupted persistent artifact pipelines. Completed stage assignments cannot be changed; duplicate indices and unregistered provider/model pairs are rejected.
- Persisted a bounded audit history for reassignment and exposed the controls in the pipeline dashboard. Resume continues to recheck compatibility and all execution authorization gates.
- Verification: pipeline/job/API/dashboard targeted suite **59 passed**; full regression **393 passed, 10 expected skips**; frontend syntax and whitespace checks passed.
- Weighted completion remains **63.63%** (previous **63.63%**); this evidence is within the already-scored dashboard workflow criterion. Remaining scope includes general dependency DAGs, multi-project controls, broader multimodal/provider coverage, resource residency, and final acceptance/security audit.

## Dashboard pipeline and artifact controls (2026-12-24)

- Added a workspace workflow form that stores the initial text as an artifact, requires explicit inter-model sharing consent, asks before authorizing external execution, and queues two ordered registered model stages using the persistent pipeline API.
- Job cards now show pipeline stage count and each stage's provider, model and state. Existing pause/resume/cancel controls include interrupted pipelines, pipeline results are inspectable, and workspace artifact listing offers protected downloads.
- Static dashboard integration tests, artifact pipeline/API/job tests: **57 passed**. Full regression: **391 passed, 10 expected skips**. `node --check frontend/app.js` and `git diff --check` passed. No browser automation or live provider calls were run for this milestone.
- Weighted completion: **63.63%** (previous **63.25%**). The dashboard workflow/control criterion advanced from 25% to 50%; dependency graphs, cross-project filtering and controls for all workflow types remain.

## Durable typed model-pipeline recovery (2026-12-24)

- Added operator-only persistent artifact-pipeline jobs to the existing agent-job queue. Initial content must already be stored as a workspace artifact; queue records contain references and bounded stage configuration, not inline file content.
- Each completed stage is checkpointed with its provider/model identity and typed output reference. Resume validates checkpoint order, planned model identity, workspace artifact existence and content hash before skipping completed stages. A crash or operator pause can resume from the next stage; an in-flight provider call is retried because it has no completed checkpoint.
- Every claim gets a unique lease ID. Stage checkpoint writes and worker completion updates require the current lease, so an expired worker cannot mutate a job after it has been reclaimed. The schema migration adds a nullable lease column without rewriting existing rows.
- Resume clears paid-provider authorization, requires a fresh operator authorization when applicable, and is limited to two resumes. Pipeline jobs remain sequential and use existing provider admission, budget, cancellation, workspace and consent controls.
- Targeted artifact pipeline/job/API suite: **54 passed**. Full regression: **391 passed, 10 expected skips**. Frontend syntax check and `git diff --check` passed. No live inference, paid API call, download or deployment occurred.
- Weighted completion: **63.25%** (previous **62.63%**). General dependency/artifact workflow evidence advanced from 50% to 75%. General dependency graphs, failed-job correction flows, multimodal formats and dashboard graph composition remain.
- Lease-fencing hardening does not change the weighted percentage; it strengthens duplicate-execution and stale-worker recovery evidence within the current orchestration criterion.

## Typed sequential model handover (2026-12-24)

- Added operator-gated `POST /api/v1/workspaces/{workspace_id}/artifacts/dispatch-pipeline` for 2â€“8 ordered model stages. Each stage uses the existing artifact dispatch and central provider manager; outputs are persisted as opaque workspace artifact references.
- Downstream models must declare artifact-reference support for the exact prior output format and media type. Adapter ambiguity and known contract mismatches are rejected before the first provider call. Explicit data-sharing consent is mandatory; every stage retains paid-provider authorization, resource/rate admission, and budget enforcement. No implicit conversion occurs.
- Targeted artifact pipeline/API suite: **17 passed**. Full regression: **387 passed, 10 expected skips**. JavaScript syntax check and `git diff --check` passed. No live inference, paid API call, download, or deployment occurred.
- Weighted completion: **62.63%** (previous **62.00%**). The general dependency/artifact workflow criterion advanced from 25% to 50%. This pipeline is not durable or restart-resumable; partial stage recovery, multimodal adapters, broader graph execution and UI composition remain.

## Deterministic general-purpose platform acceptance (2026-12-24)

- A deterministic route-level workflow verifies recommendation without provider execution, explicit team confirmation, persistent job queueing, operator pause, assignment replacement, resume, synthetic multi-agent execution, durable collaboration results and inspection. Read-only controls are denied.
- This is platform orchestration evidence, not an inference-quality claim and not live cloud, multimodal or final security acceptance.
- Targeted acceptance/job/orchestration tests: **19 passed**. Full regression: **384 passed, 10 expected skips**. Test checkpoint: `03f4010`. Weighted completion: **62.00%** (previous **61.75%**).

## Explicit provider registry replacement (2026-12-24)

- Registration is idempotent for the same provider object and rejects a different adapter with the same case-normalized provider ID unless trusted code explicitly passes `replace=True`.
- This prevents silent adapter takeover while preserving intentional replacement. It is not dynamic plugin loading and does not claim plugin sandboxing.
- Targeted provider/adapter/custom-endpoint suite: **47 passed**. Full regression: **384 passed, 10 expected skips**. Implementation checkpoint: `06a5be1`. Weighted completion remains **61.75%** (previous **61.75%**).

## Audited collaboration reassignment and dashboard control (2026-12-24)

- Operators can replace provider/model assignments for paused/interrupted collaborations, with fixed role slots and count. Optional synthesizer reassignment is accepted only as a complete provider/model pair. A bounded persistent history records actor ID, timestamp and prior/new assignments.
- Resume reuses successful stage checkpoints and rejects any attempt to replace a completed stage; incomplete/failed stages can use the new assignment. Current provider/model policy and fresh paid authorization are checked on resume.
- Dashboard forms expose participant and synthesizer assignments. Targeted job/orchestration/dashboard suite: **54 passed**. Full regression: **383 passed, 10 expected skips**. Implementation checkpoint: `da1f543`. Weighted completion: **61.75%** (previous **61.13%**).

## Project-scope propagation for benchmarks and objective execution (2026-12-24)

- Added optional project budget scope propagation through deterministic benchmark task calls and generic objective execution, including text, embedding and video paths. Central reservations remain the enforcement point.
- The scope is an operator-configured accounting label; project membership and ownership binding for generic requests is not yet implemented. Existing credential/global/provider/model ceilings continue to apply.
- Targeted benchmark/objective tests: **14 passed**. Full regression: **382 passed, 10 expected skips**. Implementation checkpoint: `1f21e43`. Weighted completion remains **61.13%**.

## Persistent collaboration stage recovery (2026-12-24)

- Successful agent results are written as each parallel stage completes. Resume reuses validated successful results, retries unfinished or failed stages, then synthesizes the available team output. Decomposition output is retained when it completed.
- Resume rejects changed task/team/project-budget inputs, skips only results matching the persisted stage index and identity, and prevents an active persisted run from starting twice. Fresh external authorization is still required; in-flight provider state is not checkpointed.
- Targeted collaboration recovery/job/database suite: **53 passed**. Full regression: **382 passed, 10 expected skips**. Implementation checkpoint: `64aebe4`.

## OpenAI Responses streaming adapter (2026-12-24)

- OpenAI SSE deltas, completion, failure and incomplete events are translated to the common provider stream contract. Input/output tokens, finish reason and bounded response identity metadata are preserved. No provider-side cancellation is claimed.
- Mocked provider/manager/API suite: **44 passed**. Full regression: **380 passed, 10 expected skips**. No paid request or live network inference was made. Implementation checkpoint: `1070aa9`.

## Explicit JSON null input (2026-12-24)

- Content envelopes distinguish an explicitly supplied JSON `null` from an omitted payload. An artifact envelope that includes a null placeholder beside its reference remains valid.
- Targeted artifact/I/O/API tests: **17 passed**. Full regression: **381 passed, 10 expected skips**. Implementation checkpoint: `8ede5a2`.

## Trusted extensible artifact adapter registry (2026-12-24)

- Replaced hard-coded text/JSON dispatch selection with an injectable registry keyed by open content-kind and format labels. Built-in adapters preserve text and JSON validation; a synthetic unknown private format verifies input resolution and typed output persistence without changing the dispatcher.
- Registration accepts trusted in-process adapter implementations only. NADS does not dynamically import user-provided modules or execute plugin packages. Schema enforcement, artifact consent and integrity remain adapter responsibilities under the core contract.
- Targeted artifact/I/O/API suite: **16 passed**. Full regression: **379 passed, 10 expected skips**. Implementation checkpoint: `0dbd94b`. Weighted completion: **61.13%** (previous **60.50%**).

## Typed JSON artifact dispatch (2026-12-24)

- Workspace artifact dispatch accepts an explicit `output_format` and supports only declared `text/plain` and `application/json` formats. JSON input is validated and compactly serialized for text provider transport; JSON output must parse before storage as a typed artifact.
- Artifact-backed JSON input requires explicit data-sharing authorization, matching workspace scope and verified content metadata. Unsupported formats and JSON Schema declarations fail closed; binary conversion and full schema validation are not claimed.
- Artifact/I/O/API targeted tests: **15 passed**. Full regression: **377 passed, 10 expected skips**. Frontend syntax and `git diff --check` passed. No live inference or paid provider call was made.
- Implementation checkpoint: `e55bed0`. Weighted completion: **60.50%** (previous **59.88%**); the score change closes the existing text dispatch acceptance criterion, while JSON dispatch is additional evidence and capability.

## Collaboration authorization propagation (2026-12-24)

- Fixed staged collaboration dispatch so explicit paid-provider authorization reaches task decomposition, every agent call, and synthesis. Project budget scope is retained alongside that authorization at each stage.
- Targeted orchestration/job checks: **34 passed**. Full regression: **375 passed, 10 expected skips**. No live or paid provider request was made.
- This closes an authorization propagation defect in the collaboration path; it does not change authorization defaults or global/scoped financial gates.

## Generic collaboration project-budget attribution (2026-12-24)

- Added optional `budget_scope_id` to multi-model collaboration requests. Decomposition/planning, each agent, and synthesis pass this scope to the existing financial reservation path; queued jobs retain it in their durable payload and collaboration history stores it.
- Added an additive, idempotent migration for existing collaboration rows. Existing records retain a null project scope; no data is dropped.
- Targeted orchestration/job/migration suite: **52 passed**; three focused scope propagation/migration checks passed after the final test update. Full regression: **375 passed, 10 expected skips**. Frontend syntax check passed.
- This closes project attribution for multi-model collaborations. Other generic non-workspace workflows still need a project identity.

## Local provider resource dashboard polling (2026-12-24)

- Provider health payloads now expose adapter-declared execution scope. The dashboard uses those dynamic fields to refresh resource reports every 15 seconds only for local providers that declare resource reporting, while the operator dashboard is visible.
- Targeted provider/dashboard tests: **19 passed**; `node --check frontend/app.js` passed. Full regression: **374 passed, 10 expected skips**. No external provider report or inference was triggered by this polling path.
- This provides current resident-model reports where adapters support them; it does not replace host-wide resource history or add controls to load/unload models.

## Provider-reported request admission (2026-12-24)

- ProviderManager checks verified rate-limit reporters before text, streaming, embedding, transcription, speech, and video execution. A report must provide a non-negative integer `remaining_requests`; zero or unknown capacity denies dispatch before model execution. Optional report failures also fail closed for that adapter.
- Adapters without a verified rate-limit report retain existing behavior; this is not an operator-configured quota or a provider-independent throttle. No built-in adapter currently supplies request capacity, so enforcement is active only for adapters that implement the optional report.
- Targeted provider tests: **42 passed**. Full regression: **374 passed, 10 expected skips**. No provider calls, paid requests, downloads, or deployments were made.

## Local model residency reporting (2026-12-24)

- Added Ollama `/api/ps` resource reporting through the provider adapter contract. The bounded response contains resident model identity, total size, VRAM size, context length and expiry when the local runtime supplies those fields; unrelated provider details are omitted.
- Mocked provider suite: **40 passed**. Full regression: **372 passed, 10 expected skips**. Live local report succeeded and showed zero resident models; no inference was started. No paid call or download was made.
- This is reported runtime evidence, not host-wide GPU monitoring or automatic model unloading. Provider quota policies and residency scheduling remain open.

## Local provider streaming and manager cancellation (2026-12-24)

- Added Ollama streaming through its newline-delimited generate API. NADS maps chunks to common deltas and normalizes token counts, finish reason, and provider duration metadata while retaining the existing context ceiling and local-only request path.
- Stream cancellation now always requests local manager-side stream closure. Provider-specific cancellation is optional, best-effort, and bounded to two seconds; this avoids reporting cancellation as unsupported when the adapter stream itself can be closed.
- Targeted provider/stream tests: **39 passed**. Full regression: **371 passed, 10 expected skips**. `git diff --check` passed. No live inference, paid call, download, or deployment was performed.
- Active stream handles remain process-local and do not recover across restart. Other built-in provider streaming and resource/usage/pricing reporting remain unimplemented.

## Provider execution dispatch milestone (2026-12-24)

- Connected the normalized provider stream interface to `ProviderManager`, the operator SSE API, persistent execution accounting, external authorization and global/scoped financial reservations. Stream text, terminal usage/cost/finish metadata and cancellation are normalized; bounded event/output limits and sanitized failures are enforced.
- Added capability-gated resource, usage and pricing report dispatch with bounded, redacted payloads, protected API routes and dashboard report controls. Unsupported reports are reported as unsupported rather than inferred from discovery.
- Synthetic adapter/API/security tests: **47 passed**. Latest full regression: **362 passed, 10 expected skips**. `node --check frontend/app.js` passed. No paid request, inference, download, or deployment.
- Limitation: current built-in adapters do not implement optional streaming/report methods. Provider rate-limit interfaces, trusted explicit plugin onboarding and external-agent interop remain. Active stream cancellation is process-local; restart recovery for an in-flight stream is not provided.

## Rate-limit reporting extension (2026-12-24)

- Added an optional adapter rate-limit report method, capability detection, bounded/redacted ProviderManager dispatch, operator API route and dynamic dashboard control. Unsupported adapters return `unsupported`; this is provider-reported visibility only and does not claim local rate-limit enforcement or admission scheduling.
- Targeted provider manager/API tests: **16 passed**. Full regression: **362 passed, 10 expected skips**. The first full run had one transient Windows Git subprocess timeout; its focused test passed on retry and the full suite passed on rerun. No package was downloaded.

## Persistent agent job controls (2026-12-24)

- Added operator-gated pause, resume, and cancel controls for persistent collaboration jobs, including running-task cancellation through the registered worker and queue pause/resume records.
- Resume requeues from the beginning, not from an in-flight inference checkpoint. The previous external authorization is never reused: a resume API request must preflight every known provider and stores only the authorization explicitly supplied for that new dispatch. Local models can resume without paid authorization. Workspace/session tasks retain their existing task-specific recovery and approval paths.
- Dashboard controls call the API. Targeted job/control tests: **31 passed**; full regression: **365 passed, 10 expected skips**. No provider calls or downloads were made.

## Credential-scoped financial attribution (2026-12-24)

- Authenticated API keys map to opaque stable principal IDs (`credential_` plus SHA-256 digest). The bearer secret is never persisted or returned. Direct provider reservations carry the principal; agent jobs persist it and workers restore it; development sessions persist an additive nullable owner column so automatically scheduled tasks retain the principal after restarts.
- Added user-credential spending scopes and reservation attribution with additive SQLite columns/indexes. Operators can configure/list all credential budgets; read-only API users see only their own user scope and reservations. Existing provider/model/project/global gates and reservation, settlement, and reconciliation semantics are unchanged.
- Human account provisioning is not part of this change: sharing a key shares its owner and rotating a key creates a new owner ID. Generic project identity outside workspace sessions remains unavailable.
- Targeted authentication/financial/job tests: **55 passed**. Full regression: **369 passed, 10 expected skips**. No paid provider calls or downloads.

## Periodic scoped budget milestone (2026-12-24)

- Provider, model, and project/workspace budget scopes now support recurring lifetime, daily, and monthly windows using UTC boundaries. Each external request reserves against every matching configured scope within the same serialized transaction as the global ceiling; settlements and reconciliations update the linked windows. A later window is seeded from the latest configured cap automatically, while previous usage remains in history.
- Added idempotent additive SQLite migrations for period/window metadata and collision-safe structured periodic keys. Legacy rows receive lifetime defaults; earlier periodic keys and reservation links are rewritten without dropping usage.
- The operator API and dashboard can choose a budget period and display each current or historical window. Windows advance without deleting prior records.
- Financial tests: **14 passed**, including UTC rollover, automatic recurring-cap enforcement, arbitrary-ID collision handling, and migration preservation. Full regression: **357 passed, 10 expected skips**. Frontend syntax check passed.
- Per-user budgets and project identity for generic non-workspace workflows remain unavailable. No live/paid provider call or download was made.

## Adapter capability contract milestone (2026-12-24)

- Added generic optional base interfaces for provider streaming, cancellation, resource, aggregate usage, and pricing reports. Adapter capability status is true only when both declared and overridden; unimplemented declarations appear as contract warnings rather than false support claims.
- Unknown provider identities and protocol labels remain open; the contract does not add a fixed provider/model catalog. Existing request/response methods are unchanged.
- Provider-manager/adapter/custom-provider targeted suite: **36 passed**. Latest full regression: **353 passed, 10 expected skips**. No live provider inference or paid call was made.
- The contracts are discoverable but streaming/cancellation and report execution are not wired into ProviderManager/API/dashboard. Trusted explicit plugin packaging/loading and external-agent interoperability remain pending.

## Verified financial scope milestone (2026-12-24)

- Added additive SQLite records for persistent provider, model, and project spending ceilings plus reservation-to-scope links. Existing databases keep their rows; startup creates the new tables through the existing additive `create_all` path.
- Scoped budgets share the existing `BEGIN IMMEDIATE` financial transaction. Each external execution reserves against the global ceiling and every configured matching provider/model scope. Workspace-bound planning, artifact dispatch, file proposals, repair, and persistent lifecycle model calls also reserve against their workspace/project scope.
- Reported/estimated costs settle all matching scopes; unknown costs keep each scoped reservation held. Operator reconciliation settles all associated scopes and records an over-budget state if the actual amount exceeded any ceiling. Scoped budget configuration and history are operator-gated; dashboard shows and configures these ceilings.
- Targeted financial/workspace/artifact/task-executor tests: **59 passed**; a focused `ProviderManager` denial test verifies the configured model scope blocks adapter dispatch before a provider call. Latest full regression: **352 passed, 10 expected skips**. `node --check frontend/app.js` passed. No live, paid, or external provider call was made.
- Limits: per-user budget ownership is not available because API auth exposes roles only. Project attribution is available in workspace-bound execution; generic non-workspace workflows have no project identity and rely on global/provider/model limits.

## Project objective

NADS is a general-purpose Intelligent AI Model Management and Orchestration Platform. Its primary purpose is to discover, connect, evaluate, recommend, select, manage, coordinate, and monitor models and external agents across local runtimes, cloud APIs, gateways, remote inference servers, and custom endpoints. Software development workspaces are one supported demonstration workflow; platform correctness does not depend on a particular model or coding acceptance project.

## Clarified vision review (2026-12-24)

| Capability | Current state | Gap / next direction |
| --- | --- | --- |
| Universal model management | Partial: Ollama, OpenAI, Anthropic, Gemini, Hugging Face, and persisted OpenAI-compatible custom endpoints; discovery and execution are distinct API operations. | Add provider/runtime registration contracts and health/auth/readiness dimensions; support gateways, remote servers, and external agents without model-specific assumptions. |
| Recommendation | Partial: rule-based task analysis, evidence-aware capability checks, context/resource filters, benchmarks, recent outcomes and a no-inference team recommendation endpoint exist. | Add multi-factor explanations incorporating privacy, speed, hardware, user preferences, pricing, rate limits and evidence confidence. |
| User-controlled selection | Partial: provider filters, explicit model pinning, custom registration, and dashboard recommend-then-confirm exist. | Persist selection policies and add authorized constrained-auto preferences with spend/privacy checks. |
| Multi-model orchestration | Partial: persistent role-configurable collaboration, task decomposition, parallel participants, synthesis, and recovery. | Generalize task graphs/context handover/conflict and result verification for non-development workflows; add durable live controls. |
| Resource management | Partial: host/model/container/job snapshots, history, admission policy, persistent budgets, and a verified one-inference laptop limit. | Add provider rate-limit state, adaptive concurrency policies, resident-model lifecycle decisions, and resource-backed status transitions while retaining concurrency one on this laptop. |
| Unified dashboard | Partial: provider/model inventory, execution, collaborations, development sessions, histories, and some controls. | Build a multi-project live model/task relationship view with role, task, state, progress, logs, usage, dependencies, outputs, and pause/resume/cancel/replace/reassign controls. |
| Financial and security controls | Partial: stored rates, token records, budgets, API scopes, operator gates, endpoint validation, isolated runtimes, and approval-gated dependency acquisition. | Establish provider-specific spend authorization and auditable actual/estimated/unknown cost records; no paid calls absent explicit authorization. |
| Platform acceptance | Partial: deterministic provider/orchestration tests and local inference/runtime checks exist; recent coding demonstrations have unresolved requirement validation. | Prioritize deterministic multi-provider platform acceptance and local Ollama integration separately. Preserve failed sessions for later authorized-model evaluation; do not retry exhausted Qwen tasks as a platform gate. |
| Universal schema and extensibility | Partial: the persistent registry and `ProviderManager.register` are dynamic, and input/output format labels are preserved. Capability fields and provider type labels were previously closed vocabularies. | Keep capability definitions open, support plugin/entry-point discovery with an explicit trust boundary, add generic typed execution envelopes and runtime/external-agent adapter contracts. |
| Independent lifecycle | Partial: provider auth/configuration, health, explicit discovery results, inventory status, capability evidence, and adapter readiness are separately reported. | Persist model-level lifecycle transitions and add user policy, resource residency, task assignment and execution histories as independent dimensions. |
| Adapter contract | Partial: a common contract reports protocol identity, registered operations and declared optional support. | Implement execution dispatch for streaming/cancellation and standardized resource, usage, pricing, authentication and external-agent protocols; validate claims against operations. |
| Generic I/O and artifacts | Partial: open typed format declarations, compatibility preflight and bounded input/output envelope schemas exist. | Add adapter execution dispatch, JSON Schema validation, secure persistent artifact store/ACL/hash verification and safe handover/conversion. |

## Verified implementation checkpoint (2026-12-24)

Since the 317-pass checkpoint, persistent artifact storage and centralized external-execution authorization have been implemented. Artifact records are workspace-scoped SQLite rows with bounded storage, opaque IDs, SHA-256 and length verification, operator-gated upload/list/retrieval, and no delete API. `ProviderManager` denies external provider operations by default; API callers must set `paid_execution_authorized`, while approval remains explicit per request. Authorization decisions are included in execution history. The gate covers text, embeddings, image/audio/video, benchmark, collaboration, and workspace proposal/planning/repair paths. Background autonomous development remains local-only under its persisted policy.

Verification: 124 targeted tests passed; full regression is **324 passed, 10 expected skips**. No live paid calls, model/image downloads, or deployments were performed. Adapter-level artifact dispatch, data-sharing policy, durable lifecycle/policy timelines, provider pricing, spend reservations, and budget-backed cost enforcement remain incomplete. The weighted estimate and criterion scores are maintained in `PROJECT_PROGRESS.md`; current estimate is **45%** (45.38/100).



## Lifecycle history milestone (2026-12-24)

Model lifecycle snapshots now append durable state-transition events to an additive SQLite table. Repeated identical observations are deduplicated using a stable snapshot fingerprint, and a paged history endpoint returns prior states. The snapshot API continues to use cached provider connectivity and does not make network probes or inference calls. The repository tests verify persistence, transition detection and ordering. Full regression: **325 passed, 10 expected skips**. Evaluation evidence history and configurable user selection/privacy policy history remain outstanding.



## Financial accounting milestone (2026-12-24)

Operator-configured USD input/output token rates are available on model records. Provider execution now attaches a common cost record: provider-reported USD when supplied, a rate-based estimate when token usage and configured rates are available, known zero provider API fee for local inference, or unknown when evidence is insufficient. Cost and authorization metadata are persisted in existing execution history when recording is enabled. Targeted accounting/registry tests passed 17; full regression is **328 passed, 10 expected skips**. No paid provider request was made. Persistent spend budgets/reservations and dashboard aggregation remain incomplete.



## Typed artifact dispatch milestone (2026-12-24)

A first adapter-backed dispatch path now accepts only declared `text/plain` contracts. It validates model input/output declarations, verifies workspace-scoped artifact IDs, hashes, lengths and formats, requires separate data-sharing consent for artifact-backed inputs, calls the provider through the central paid-execution gate, and persists output as a new artifact reference. Unsupported types, unknown contracts, cross-workspace references and mismatched hashes fail closed. Targeted dispatch tests passed 15; full regression is **333 passed, 10 expected skips**. Other content types, conversion and multi-model handover remain incomplete.



## Cost summary and dashboard milestone (2026-12-24)

The execution-history API now aggregates bounded history windows while keeping provider-reported amounts, configured-rate estimates, known local provider API fees and unknowns separate. The dashboard shows this breakdown and refreshes it after multimodal execution. Targeted accounting/API/provider tests passed 24; the full suite is **334 passed, 10 expected skips** and `node --check frontend/app.js` passed. Persistent spend budgets, reservations and per-project/provider limits remain outstanding.



## Persistent financial policy milestone (2026-12-24)

External calls now require both per-request authorization and an operator-enabled persistent global policy with a positive USD ceiling. The manager estimates/reserves cost before every external provider execution path; unavailable prices conservatively reserve the remaining global budget. Reported/estimated costs settle reservations. Unknown costs retain the reservation until an operator reconciles it through the protected API. Policy changes are durably attributed to the operator role and exposed with history; the dashboard displays enabled state, spent, reserved and remaining amounts. Targeted financial/provider/API tests passed 92; full regression is **337 passed, 10 expected skips** and frontend JavaScript syntax check passed. No paid API call was made. Per-project/provider ceilings, cross-process atomic coordination, and dashboard reconciliation controls remain outstanding.

### Financial approval and reservation hardening (2026-12-24)

The dashboard now has a separate one-request operator authorization checkbox. Its value is added only to a request that executes, is consumed when that request is composed, and is cleared when operator access is removed. Recommendation-only requests never carry it. SQLite financial mutations now use `BEGIN IMMEDIATE` so separate connections serialize budget checks and reservations. A concurrent test with two repository instances confirms that only one 0.70 USD reservation succeeds against a 1.00 USD ceiling. Targeted finance tests: **7 passed**; full regression: **338 passed, 10 expected skips**; `node --check frontend/app.js` passed. Per-project/provider ceilings and dashboard reconciliation controls remain.

Verified Git checkpoint: `db560ff Serialize concurrent financial reservations`.

The Financial Centre now lists persistent reservations and provides an operator-only reconciliation form for `reserved` and `unknown_held` records. Operators enter the actual amount and select the evidence basis; read-only requests are rejected by the API. Financial API regression includes both denied and authorized reconciliation. Full regression remains **338 passed, 10 expected skips**; `node --check frontend/app.js` passed.

Verified Git checkpoint: `0e70e56 Add financial reservation dashboard controls`.

### Persistent model-selection policy (2026-12-24)

Added an additive SQLite policy row and actor-attributed policy event history. Operators can save manual, recommend-then-confirm, or authorized-auto mode; arbitrary provider allowlists; preferred, pinned and excluded model IDs; and a local-only restriction. The allocator applies provider/model filters, pinning and preference order. ProviderManager independently checks persisted provider/model/local-only restrictions on every execution operation and records denials before provider work. Manual and recommend-confirm modes require explicit model or team selection on auto-allocation execution paths. The dashboard can inspect, change and review policy history. Regression includes persistence, role checks, selection filtering, confirmation boundaries and central denial against an unknown synthetic provider/model. Targeted tests: **52 passed**; full regression: **344 passed, 10 expected skips**; `node --check frontend/app.js` passed. The policy is global/operator-managed because authentication has no user identity; per-user/project preferences and privacy/data-sharing policies remain.

Verified Git checkpoint: `25a13c5 Persist and enforce model selection policies`.

### Bounded artifact contract validation (2026-12-24)

The text/plain dispatch path now validates model input/output contract media types, byte limits, artifact-reference declarations, and a bounded JSON-schema string subset (`type`, `const`, `enum`, `minLength`, `maxLength`). Unsupported keywords and incompatible schemas fail closed before provider execution; outputs are validated before persistent artifact creation. No schema dependency was downloaded. Tests cover failed input/output constraints, unsupported schema rejection and artifact support declarations. Targeted artifact dispatch/I/O/storage tests: **13 passed**; full regression: **346 passed, 10 expected skips**. Full JSON Schema, binary/multimodal adapters, format conversion and cross-model handover remain.

The same checkpoint corrected a Git ignore collision: Python source in `backend/app/workspaces/` had been ignored by the user-data `workspaces/` rule. The package source is now tracked explicitly while the root user workspace directory stays ignored. Verified Git checkpoint: `1c0b735 Track workspace runtime source and validate artifacts`.

### Persistent model-evaluation evidence history (2026-12-24)

Evidence-based evaluator snapshots now persist in an additive SQLite event table with model ID, method, fingerprint, evaluation result and timestamp. Identical consecutive snapshots are deduplicated, including concurrent writes across SQLite connections, and a paged history route exposes prior results. Evaluation endpoints persist the deterministic metadata/capability assessment; they do not trigger model inference or claim benchmark evidence. The dashboard lifecycle view now shows the current evaluation and history. Targeted evaluator/lifecycle/allocator/security tests: **17 passed**; full regression: **349 passed, 10 expected skips**; `node --check frontend/app.js` passed. Provider health transition history, model-version evaluation comparisons and custom/measured benchmark provenance remain.

Verified Git checkpoint: `88e7ef2 Persist model evaluation evidence history`.

## Architecture direction

Keep the existing FastAPI, provider adapter, persistent model inventory, evaluator/allocator, collaboration/job repositories, resource policy, isolated workspace runtime, and static dashboard. Extend those components through stable contracts rather than introducing a second orchestrator. Model lifecycle dimensions should distinguish discovery, runtime availability, authentication, capability evidence, and execution readiness. Provider adapters and agent connectors should be extensible and capability-described. Selection modes should be explicit: operator-pinned, recommendation requiring confirmation, and automatic within saved authorization and budget constraints.

## Priority roadmap

1. Universal provider/model lifecycle: extensible connector registration and separately observable discovery, runtime, authentication, capability evidence, and execution readiness.
2. Explainable recommendation and user policy: multi-factor recommendations, pinned models, confirmation mode, constrained automatic choice, preference persistence, and authorization checks.
3. General orchestration: durable workflow/task graph, configurable non-coding roles, safe context handover, conflict handling, verified outputs, and recovery.
4. Resource and spend governance: provider rate limits, safe concurrency, resident model lifecycle, token/cost ledgers, explicit paid authorization, persistent project budgets, and audit.
5. Unified live dashboard: multiple projects and all model/task states, relationships, output and log inspection, functional lifecycle and assignment controls.
6. Platform acceptance: deterministic comprehensive orchestration/failure/control tests, local Ollama inference checks, and recovery/security/resource/budget scenarios.
7. Demonstration workflows: resume and evaluate retained Python/JavaScript/TypeScript/Rust acceptance sessions with other authorized models when available; these remain examples, not the platform success criterion.

Dependencies: lifecycle/readiness and connector contracts underpin recommendation and scheduling; authorization/budget policy must gate execution before autonomous dispatch; task and resource state APIs underpin dashboard controls; deterministic tests should accompany each contract before live integration.

## Architecture baseline

- FastAPI exposes versioned model, discovery, evaluation, allocation, provider, scheduler, history, change, alert, and execution-history APIs.
- Provider adapters implement asynchronous availability, discovery, and generation methods. The provider manager registers Ollama, OpenAI, Anthropic, Gemini, Hugging Face chat inference, and persisted custom endpoints.
- Discovery combines Ollama and OpenAI provider discovery with separate Hugging Face and GitHub clients. Normalized model records are stored in SQLite and copied into an in-memory registry.
- Intelligence currently consists of rule-based task analysis, evidence-based capability evaluation, allocation, change classification, and alert generation.
- SQLAlchemy models store model inventory, discovery runs, model changes, alerts, execution history, benchmark runs, and collaboration runs.
- The initial audit found no frontend or deployment configuration. A local static operator dashboard, backend setup documentation, a dependency manifest, and root pytest configuration have since been added.

## Phases and dependencies

| Phase | Scope | Depends on | Status |
| --- | --- | --- | --- |
| 0. Baseline and engineering foundations | Audit architecture, establish reproducible dependencies and test entry points, track decisions and limitations | None | Audit complete; duplicate route removed; setup documentation added |
| 1. Provider execution contract | Normalize provider responses, usage, finish reasons, timing, metadata, and history behavior | Phase 0 audit | Implemented and covered by passing mocked tests |
| 2. Automated test reliability | Remove network work from test collection, repair stale tests, define dependable test commands | Phase 1 contract | Root suite passes; legacy backend scripts remain outside default collection |
| 3. Durable model registry | Stable database configuration, schema migrations, persisted field completeness, removal lifecycle, registry hydration | Phase 0 and Phase 2 | Path, additive field migration, persistence, hydration, deactivation, and active counts implemented and tested |
| 4. Provider integration framework | Complete supported local/cloud/custom adapters and consistent capability/model metadata | Phases 1â€“3 | Text/chat, Hugging Face embeddings, image input, audio transcription, speech generation, and text-to-video generation are implemented; video input analysis remains outstanding |
| 5. Secure task execution | Authentication/authorization, input limits, execution API, task-to-model-to-result flow, history controls | Phases 1, 3, and 4 | Protected generation, allocated text, image, audio, and video tasks, speech generation, and admin/operator/read-only key scopes are implemented; per-user permissions remain outstanding |
| 6. Evaluation and benchmarking | Scoring, repeatable benchmark runs, persistence, comparison and API surfaces | Phases 1, 3, and 4 | Core deterministic scorer, persistence, comparison, and protected API complete; benchmark coverage remains small |
| 7. Autonomous development workspaces | Isolated project creation, architecture plans, code edits, test execution, and review gates | Phases 2, 3, and 5 | Project drafts, persistent lifecycle task scheduling, local role allocation, proposals, hash guards, isolated tests, repair, requirement validation, delivery reports, and local end-to-end acceptance are implemented. Operator review gates remain active. |
| 8. Agent orchestration | Multi-model/agent task planning, delegation, result aggregation, audit trail, and controls | Phases 5â€“7 | Persistent collaboration and workspace-repair queues, parallel agents, validated decomposition, durable result summaries, recovery, configurable roles, and selection evidence are implemented. |
| 9. Dashboard and operator documentation | Frontend for providers, models, tasks, workspaces, agents, logs, and permissions | Stable APIs from Phases 3â€“8 | Local dashboard covers provider/model status, text and multimodal execution, role-configurable collaboration, workspace review, benchmark trends, paged histories, and generated audio/video playback |
| 10. Integration hardening | End-to-end tests, reliability/performance checks, operational docs, and known-limitations review | Phases 2â€“9 | Planned |

## Completed tasks

- Read-only architecture audit of the existing repository and identified implemented areas, gaps, inconsistencies, and risks.
- Confirmed the provider response mismatch: Ollama returns `response` and flat usage counters; OpenAI returns `output` and nested usage.
- Removed the duplicate `/api/v1/scheduler/status` route from the app entry point; the scheduler router remains the single route owner.
- Replaced the stale live-OpenAI normalizer test with offline normalization tests.
- Added root pytest configuration and a backend dependency manifest.
- Corrected allocation so inferred-only capabilities are rejected, with a mocked regression test.
- Implemented provider result normalization and mocked tests for both provider formats, usage, finish reason, timing metadata, and history behavior; all are passing in the root suite.
- Anchored SQLite to `backend/nads.db`, added an additive endpoint/pricing migration, and mapped these fields through normalization, persistence, serialization, and change tracking.
- Added regression tests for the database path and additive migration; tests do not change the existing database.
- Added startup registry hydration and safe removal handling for complete Ollama/OpenAI inventories; query-scoped or failed discovery does not deactivate models.
- Changed model counts to match the active inventory returned by list APIs.
- Hardened persisted model reads so malformed JSON or schema-invalid records are logged by identifier/type and skipped without stopping startup hydration or model listing. Read paths do not rewrite or delete malformed database rows.
- Added local development and test setup instructions.
- Added automated task analyzer, model evaluator, and model registry coverage to the default root suite.
- Added a key-gated generation route that forwards validated requests to `ProviderManager`; all execution-history routes require the same bearer key.
- Added mocked API authorization and generation-forwarding tests.
- Implemented the Anthropic Messages API adapter with model discovery pagination, response text/usage/finish normalization, and mocked manager integration coverage. Provider credentials are read only from `ANTHROPIC_API_KEY` in the process environment.
- Implemented Gemini REST model discovery and `generateContent`, mapping response usage, finish reason, response ID, safety data, and system instructions through mocked tests.
- Implemented Hugging Face Inference Providers chat discovery and OpenAI-compatible chat completion normalization, preserving provider routing metadata and token details.
- Added a Hugging Face embeddings adapter and protected `/api/v1/executions/embeddings` route. It validates vector count/dimensions, returns normalized vectors and usage, and records only a bounded execution summary rather than embedding inputs or vectors in history. `/api/v1/intelligence/execute` routes embedding tasks to models with confirmed embedding capability.
- Added protected Hugging Face image analysis using the documented chat completion image input format. Requests accept one signature-checked JPEG, PNG, or WebP image up to 5 MB; history records the prompt and result without storing image bytes.
- Added a Hugging Face audio transcription adapter and protected `/api/v1/executions/audio-transcription` route using the Inference Providers audio transcription API. WAV, MP3, FLAC, OGG, MP4/M4A, and WebM inputs are MIME/signature checked and capped at 5 MB; history records a size/type summary rather than audio bytes.
- Added Hugging Face text-to-speech through the protected `/api/v1/executions/speech-generation` route. Text and voice inputs are bounded, streamed audio output is capped at 10 MB, and history stores text plus an audio size/type summary instead of the encoded audio.
- Added Hugging Face text-to-video generation through the protected `/api/v1/executions/video-generation` route, using the supported inference client for provider routing. Prompt, frame count, step count, guidance, seed, and negative prompts are bounded; MP4 responses larger than 20 MB are rejected, and execution history stores a summary rather than video bytes.
- Added confirmed video-generation capability normalization for Hugging Face `text-to-video` model discoveries.
- Made image analysis and audio transcription select a Hugging Face model with confirmed `vision` or `audio` capability when `model` is omitted. Explicit model requests remain compatible, and automatic results include concise allocation evidence.
- Expanded persistent discovery to include Anthropic, Gemini, Hugging Face inference, and custom models. Hugging Face Hub search and inference results merge by model ID; its query-scoped search does not deactivate inventory.
- Implemented custom OpenAI-compatible model registration and execution from persisted `api_endpoint` values. Registration and execution are protected by `NADS_API_KEY`; custom API credentials come from `CUSTOM_PROVIDER_API_KEY`, never model records. Remote custom endpoints require HTTPS.
- Applied the existing bearer-key dependency to every `/api/v1` router and added tests for protected read and control routes. Root and health endpoints remain available for local checks.
- Corrected Ollama provider-prefixed model IDs at generation time and ensured OpenAI forwards request options; mocked adapter tests cover both request paths.
- Implemented deterministic benchmark scoring for numeric answers, text rubrics, and a constrained Python code contract that evaluates supported AST expressions without executing generated code.
- Added weighted overall/category scores, pass counts, token and latency capture, persistent benchmark history, model comparisons, and a protected benchmark API.
- Added a local workspace service that creates unique isolated directories with metadata and a project brief, plus key-gated create/list/lookup routes. Workspace creation writes only new scaffold files; code generation and execution are not enabled.
- Added authenticated architecture-plan generation through a selected provider, persisted as a new reviewable plan file inside its workspace. Plans are not automatically applied.
- Added authenticated workspace file inventory, UTF-8 file reads, and bounded writes. Existing files require their current SHA-256 and are backed up before replacement; path traversal, symlinks, reserved metadata, environment files, and Windows filename aliases are rejected.
- Added single-file workspace change proposals with bounded unified diffs, captured base hashes, an authenticated review endpoint, and a separate apply action. Applying a proposal rechecks the base hash, creates a backup for replacements, and records applied status; stale and repeated applies are rejected.
- Added provider-generated workspace file proposals using project briefs, optional plans, and the current file. Generated content is recorded with provider/model metadata and remains unapplied until the authenticated review/apply action.
- Added `/api/v1/intelligence/execute`, which combines rule-based task analysis, confirmed-capability model allocation, and provider execution with history controls. Embedding tasks use the embedding path, and text-to-video tasks allocate confirmed video-generation models. Image and audio payload tasks use their dedicated APIs.
- Added a protected multi-model collaboration API. It runs two to four explicitly selected specialist models concurrently, asks a selected model to synthesize successful contributions, preserves partial/failure results, and persists run state plus outputs in a new additive `collaboration_runs` table.
- Added startup recovery that marks prior-process `running` collaborations as `interrupted`, plus validated status filtering on collaboration history.
- Added automatic selection for two to four distinct runnable models using task analysis, confirmed capabilities, runtime status, provider registration, optional provider/context filters, and relevant reasoning/coding/summarisation benchmark averages when task analysis identifies a category. Selection evidence is stored with each chosen agent in the collaboration run.
- Added opt-in provider-generated task decomposition. A selected participant returns one bounded JSON subtask per specialist; validated assignments are persisted and passed to each agent. Invalid plans or planner errors fall back to the original task, and `record_history` is forwarded to the planning request.
- Added configurable specialist roles for automatic collaboration selection through the API and dashboard. Role count must match the selected agent count, and blank or duplicate roles are rejected; the existing defaults remain in use when no custom roles are supplied.
- Added bounded recent execution-history evidence for automatic selection. NADS matches recent stored prompts to the current reasoning, coding, or summarisation categories, includes aggregate success/latency evidence in the run record, and uses a smoothed success score after at least three matches. Database errors fall back to capability and benchmark evidence.
- Kept automatic selection available when benchmark history cannot be read; the selector logs the issue and uses capability/context evidence.
- Added a local operator dashboard at `/dashboard` for provider/model status, explicit model inventory sync, text task execution, model collaboration, benchmark runs/history, workspace creation, proposal review/apply, and collaboration history. The API key stays in tab memory and is cleared on disconnect or reload; the page uses same-origin requests and a restrictive content security policy.
- Added dashboard controls for image analysis, audio transcription, speech generation, and video generation. Image/audio uploads are size-checked in the browser and server; generated speech/video use local object URLs that are revoked on disconnect. Hugging Face model IDs are suggested from inventory and can be entered directly.
- Expanded the dashboard with explicit benchmark requests and category comparison, workspace plan views, and a proposal review/apply flow. Generated file content is shown as a diff before a separate apply action.
- Added paginated collaboration history with inspectable agent failures, assigned tasks, responses, and synthesis, plus category-specific benchmark score trends.
- Added stable `limit`/`offset` paging for change-event and alert history, using timestamp plus record ID ordering without pruning or rewriting stored rows.
- Added dashboard views for paged alert and model-change history. Operator/admin sessions can acknowledge alerts; read-only sessions can inspect records without seeing mutation controls.
- Added optional `NADS_OPERATOR_API_KEY` and `NADS_READONLY_API_KEY` scopes while preserving `NADS_API_KEY` as full access. Mutating, provider-executing, workspace-writing, benchmark, discovery-sync, and scheduler-control routes require operator or admin access; the dashboard disables those controls for read-only sessions.

## Current task

- Continue universal registry and execution-readiness work: typed I/O schemas and compatibility preflight exist; next add safe artifact storage/dispatch and persist lifecycle evidence and user policies.
- Preserve one local inference at a time and no paid provider calls unless explicitly authorized.

## Latest progress checkpoint (2026-12-24)

- Established local Git history without resetting or removing prior files: `9421927 Establish NADS source baseline`. Root ignore rules exclude environment files, databases, workspaces, local image mappings, virtual environments, and generated artifacts. The initial tracked source set contained no matching secret or local-data paths.
- Reframed the project objective, architecture direction, capability assessment, and roadmap around general-purpose model management/orchestration. Existing language acceptance outcomes remain preserved as demonstration evidence, not platform acceptance.
- Added explicit model pinning to the existing allocator and `/api/v1/intelligence/understand` and `/execute` request path. The pinned model remains subject to existing availability, confirmed-capability, context, and resource checks; automatic recommendation remains the default.
- Added an automatic-or-pinned model selector to the dashboard's text-task form, populated from the current model inventory.
- Targeted allocator/task execution regression: 10 passed.
- Full regression: 299 passed, 10 expected skips (296-test prior checkpoint preserved; three new assertions/tests cover manual selection behavior). No live inference or paid provider calls were made for this milestone.
- Outstanding platform gaps remain as listed above; no claim is made that the broader vision is complete.

## Universal registry checkpoint (2026-12-24)

- `ModelRecord.provider_type` now accepts custom runtime/provider labels while retaining built-in `ProviderType` constants for compatibility.
- `ModelCapabilities` accepts arbitrary bounded boolean capability keys. Provider normalization preserves unknown declared capabilities and provider task labels; normalizer/evaluator extension methods allow adapters to register aliases and task mappings.
- Model evaluation reports open-vocabulary capability evidence. Allocation can filter on custom capabilities and marks whether a matching provider adapter is registered. User-facing task execution requires a registered adapter; actual provider availability is checked by `ProviderManager` during execution.
- Custom endpoint registration accepts open-vocabulary capability declarations and extensible input/output format labels. Dashboard task, collaboration, and custom registration forms expose those values from the registry, without model identity cards.
- Task and collaboration APIs accept additional required capability names. Deterministic tests use privately named synthetic models, custom provider types, robotics/navigation capabilities, and heterogeneous adapter identities.
- Generic input/output format labels are metadata. Typed execution envelopes for arbitrary files, modalities, tools, remote agents, and non-text orchestration remain unfinished and are not represented as implemented.
- Targeted universal-registry suite: 64 passed. Full regression: 308 passed, 10 expected skips. Dashboard JavaScript syntax check passed.

## Lifecycle checkpoint (2026-12-24)

- Provider status now separates credential state, connectivity probe state/scope, discovery outcome, and provider-level readiness without returning credential contents.
- Added a model lifecycle API snapshot separating inventory discovery, configuration, authentication, cached connectivity, inventory runtime status, capability evidence, authorization boundary, and execution readiness. Reading this endpoint performs no external provider call; provider health checks remain explicit operations.
- Models without an adapter, required credentials, a recent connectivity result, or a model-specific probe are reported as blocked or unknown with a reason. Custom endpoints report `connectivity_unverified` because registration is not proof of remote reachability. `ready_to_attempt` explicitly does not mean inference was tested.
- Dashboard provider cards show auth, readiness, and discovery state. Inventory rows expose the lifecycle snapshot action.
- Targeted lifecycle/provider/dashboard suite: 36 passed. Full regression: 311 passed, 10 expected skips. No live provider calls were made.
- Lifecycle transition history is not yet durable; provider connectivity cache is process-local. See `PROJECT_HANDOVER.md` for the current completion checklist and next dependencies.

## Adapter contract checkpoint (2026-12-24)

- `BaseProvider.adapter_contract()` exposes a versioned, open protocol label, adapter operations, and explicit streaming/cancellation/resource/usage/pricing support flags. Provider-specific operations can be declared without changing allocator logic.
- Provider list/health and model lifecycle views expose adapter contract metadata without credentials. Built-in adapters identify their protocol family; these labels describe adapters, not a closed model/provider allowlist.
- Historical at this checkpoint: flags and operation declarations alone were not implementation proof. ProviderManager stream/cancel and resource/usage/pricing dispatch were connected in the later provider execution dispatch milestone above. External-agent dispatch, rate limits and built-in provider implementations remain incomplete.
- Targeted provider/lifecycle/dashboard suite: 37 passed. Full regression: 312 passed, 10 expected skips. No paid calls, downloads or live inference were made.

## Recommendation and confirmation checkpoint (2026-12-24)

- Added `POST /api/v1/agents/recommend`, which returns a candidate heterogeneous team with allocation/benchmark/cost/history evidence and requires confirmation. It does not call providers or start inference.
- Dashboard users can constrain provider type, inspect a recommendation, and explicitly confirm execution. Editing the objective or constraints clears the pending recommendation.
- This is per-request recommendation/confirmation, not a persisted automatic-selection policy or financial authorization system. Cloud execution still requires an explicit operator execution request; universal spend-policy enforcement remains open.
- Targeted orchestration/dashboard/security suite: 25 passed. Full regression: 313 passed, 10 expected skips. The recommendation POST preserves the existing operator-scope security rule.

## Generic I/O contract checkpoint (2026-12-24)

- Added open-vocabulary format contract metadata with optional version, media type, declared schema, byte limit and artifact-reference support. Existing input/output format fields remain compatible and persist through existing JSON metadata storage.
- Added bounded versioned content-envelope schemas for inline JSON data and opaque artifact references. Inline payloads are limited to 1 MB; references carry SHA-256, size, type, format and provenance metadata. A reference is not an access grant.
- Added a model I/O compatibility preflight route that distinguishes exact declared compatibility, incompatibility, unknown declarations and unrequested directions. It performs no inference and no schema validation.
- Persistent artifact storage, ACLs, hash verification on retrieval, format conversion, schema validation and universal adapter dispatch remain incomplete.
- Targeted I/O/lifecycle/custom persistence suite: 28 passed. Full regression: 317 passed, 10 expected skips.

## Typed image and audio artifact dispatch checkpoint (2026-12-24)

- Extended the artifact dispatch registry with built-in image and audio input adapters. Both require opaque workspace artifact references; arbitrary inline binary payloads are rejected. Reference metadata, actual bytes, SHA-256, byte length, workspace, explicit per-dispatch sharing authorization, model contract, and maximum size are checked before provider execution.
- Image input is converted to a bounded data URL only when the model declares or verifies vision and the provider adapter declares image-input support. Audio is passed as bytes and its declared MIME type to the provider's transcription operation only when the model declares or verifies audio. Both routes retain ProviderManager authorization and budget accounting.
- Added deterministic tests for image conversion, audio transcription, absent consent, inferred-only capabilities, and tampered bytes. Targeted artifact/provider tests: 72 passed; full regression: 437 passed, 10 expected skips.
- This does not complete multimodal transfer: image/audio outputs, speech/video artifact inputs, generalized format conversion, and multi-stage cross-modal orchestration remain open. Weighted project completion is unchanged at 69.50%.

## Credential-scoped workspace ownership checkpoint (2026-12-24)

- New workspaces and generated-project workspaces persist the authenticated creator's one-way API-credential identity in private workspace metadata. It is not included in ordinary workspace API responses.
- A router-level authorization dependency checks every workspace-scoped API path. A non-admin credential can access its own workspace; administrators retain cross-owner recovery access. Non-admin workspace listings exclude other credential owners. Ownerless legacy workspaces remain accessible for recovery rather than receiving an unverified owner assignment.
- A deterministic API test verifies private owner metadata, cross-credential denial/list filtering, and admin recovery. Targeted workspace/API/security tests: 36 passed. Full regression: 438 passed, 10 expected skips.
- This is credential-scoped ownership, not human account management. Ownership transfer, shared memberships, ownership migration for old workspaces, and owner-aggregated financial attribution remain incomplete; overall weighted completion is unchanged pending full regression and broader acceptance.

Integration hardening after ownership coverage: typed audio dispatch now checks the adapter's declared `audio_transcription` operation before calling it. Unsupported providers fail closed before execution. Combined artifact/workspace/API-security targeted selection: 83 passed; full regression: 439 passed, 10 expected skips. Latest code checkpoint: `9180052`.

## Persistent job and collaboration ownership integration (2026-12-24)

- Reused the already persisted one-way credential identity on agent-job payloads as the private owner field. Non-admin job lists are filtered, and reads, pause/resume/cancel, and reassignment return 404 for jobs owned by another credential. Existing ownerless job rows remain recoverable.
- Added nullable owner attribution to collaboration history with an additive, idempotent SQLite migration. Creation inherits the authenticated request or worker principal; list/detail API responses are owner-filtered while admin recovery remains available. The migration does not rewrite or claim ownership of existing rows.
- Focused jobs/collaboration/migration/workspace regression: 73 passed; full regression: 439 passed, 10 expected skips. Overall weighted completion remains 69.50%: credential-scoped policies and ownership are still not human account management, legacy records remain ownerless, and owner-level financial reporting/transfer workflows are absent.

## Host-wide local inference admission (2026-12-24)

- Added a second admission boundary beneath the existing observable process-local semaphore: an OS-level host lock serializes local inference across independent NADS processes while keeping the authorized limit at one.
- The host lease is nonblocking and polled asynchronously, so event loops remain responsive. Queued stream cancellation is propagated while waiting. OS-held state is released when a process exits, avoiding persistent stale-lease recovery after a crash.
- A subprocess acceptance verifies concurrent exclusion and post-crash recovery on Windows. Lease/provider targeted suite: 25 passed; full regression: 440 passed, 10 expected skips. This improves admission safety but does not complete adaptive resource scheduling or cross-host coordination. Weighted score remains unchanged at 69.50%.

## Benchmark-history ownership and privacy (2026-12-24)

- New benchmark runs store the authenticated credential owner in an additive nullable column. The owner is omitted from the returned benchmark representation.
- Non-admin benchmark list, compare, trend and detail APIs scope results to the caller. Administrators retain cross-owner visibility, and ownerless historical rows remain available for backward-compatible recovery.
- Added repository/API privacy tests and an idempotent migration-preservation test. Focused benchmark/API/migration suite: 18 passed; full regression: 443 passed, 10 expected skips. Shared operator-managed benchmark definitions and human account-level ownership remain outside this checkpoint. Weighted progress remains 69.50% because no complete weighted criterion was closed.

## Credential-scoped model-selection policy (2026-12-24)

- Persisted model-selection policies now have a global default and per-credential overrides. An unset per-credential policy falls back to the global policy; an explicit user policy replaces that credential's selection constraints.
- Admin updates target the global policy. Non-admin operator updates target only their credential. Policy history shows the caller's entries and global-default changes, not other credentials' user policy snapshots.
- Model allocation, ProviderManager policy enforcement, task execution, and collaboration planning resolve policy using the current authenticated or persisted worker principal. This preserves the same policy through queued agent execution and recovery.
- Focused selection-policy/allocator/provider/job suite: 77 passed; full regression: 443 passed, 10 expected skips. The selection-policy criterion remains partial because financial external-execution authorization is still platform-wide and the configured API credentials are not human accounts. Overall weighted completion remains 69.50%.

## Heterogeneous image/audio artifact-DAG acceptance (2026-12-24)

- Added deterministic end-to-end adapter acceptance for image artifact â†’ vision-capable model â†’ persisted text artifact â†’ text model, and audio artifact â†’ transcription-capable model â†’ persisted transcript artifact â†’ text model.
- Both flows use explicit artifact-sharing consent, pass through workspace artifact persistence between stages, and validate adapter/model operation compatibility. No live provider calls or external data were used.
- Artifact dispatch targeted suite: 25 passed; full regression: 445 passed, 10 expected skips. This closes the tested image/audio-to-text handover path but not general media output or all heterogeneous workflows. Weighted completion remains 69.50%; implementation checkpoint pending.

## Resume checkpoint

- Reproduced the 147-test snapshot baseline. See the test results below for the current count.
- Added a durable collaboration queue. The SQLite worker claims jobs atomically, links them to collaboration runs, and retains queue state across restarts. The dashboard shows recent jobs and supports queued cancellation.
- Completed the custom model dashboard registration checkpoint and allowed local media playback within the dashboard's content security policy.
- Ollama did not answer on loopback port 11434. No running process, Windows service, or executable was found in the usual locations. The adapter now bypasses proxy settings and forwards system instructions and output limits.
- Agent selection now matches short and provider-qualified historical IDs within the same provider. Recent failed provider health checks exclude candidates for sixty seconds. Known price and latency break ties after quality, reliability, availability, and confirmed capabilities.
- Project generation stages a plan and up to eight file proposals in a temporary workspace before publishing. The dashboard can reopen plans and saved proposals after a reload.
- The workspace runner sends selected Python files over stdin to a restricted local Docker container. The repair loop tests up to two drafts for up to ten source files and saves passing candidates as reviewable proposals. Both flows have offline regression coverage.
- App smoke check reports 70 OpenAPI paths, HTTP 200 for health and dashboard, and 107 model rows through a read-only SQLite connection.
- Verified Docker Desktop's Linux engine from the NADS host and passed the live isolation smoke against a pinned Python 3.12 image. The container ran non-root with a read-only root, no host mounts/socket, and loopback-only networking.
- Verified local Ollama discovery and generated `NADS_OLLAMA_OK` through `ProviderManager` with history disabled. Generation metadata normalized to seven output tokens, `stop`, and about 1.9 seconds.
- Added a bounded Ollama runtime context setting: `NADS_OLLAMA_NUM_CTX` defaults to 4096 and accepts 512â€“4096. The observed Qwen 3.5 9B model used about 6.36 GiB of the 8 GiB GPU at context 4096, so NADS will not request a larger context on this host. Project drafts use JSON mode and a default 1200-token output budget; callers may request up to 8000 within the context ceiling.
- Added an opt-in real-runtime integration test using temporary SQLite and workspace paths. Both local collaboration agents and synthesis completed; Qwen generated a project draft, Docker ran the generated tests, and a test-first Qwen repair passed while remaining an unapplied proposal.
- Real integration exposed that Qwen may return an object for the architecture plan; project validation now stores either a bounded string or a bounded JSON representation of that object.
- Extended test-first repair to update up to ten selected source files together. Docker tests the complete candidate snapshot, then NADS saves each changed file as a separate hash-guarded proposal only after the full suite passes. Existing one-file callers preserve their request and response format.
- Added queued workspace repair jobs to the SQLite agent queue. Jobs retain a bounded source/test snapshot, refuse to run if workspace files changed after enqueue, use the same isolated runner and review gate, and persist the repair report in an additive nullable result column. Existing job rows are preserved by an `ALTER TABLE` migration.
- Repair-job snapshots are removed on completion, cancellation, timeout or interruption; persisted result summaries contain test statuses and proposal identifiers without generated source or captured output.
- Local Ollama repair now requests structured JSON to keep explanation and Markdown out of proposed source files. The live Qwen repair integration passed after this change.
- Added dashboard controls for queued multi-file repair, job type/status and persisted repair-result review.
- Added bounded file-level workspace checkpoints (up to 100 explicit files and 5 MB) under NADS metadata. Restore creates hash-guarded proposals and never applies automatically or removes files. The dashboard can capture selected files and propose checkpoint restores.
- Added persistent project development sessions in an additive SQLite table. Sessions retain objectives, requirements, dependency-linked task plans, lifecycle state, current jobs, bounded event logs, and repair outcomes across process restarts.
- Added session create/list/detail, pause/resume/cancel, dependency-aware task queueing, and repair-job association APIs. Worker completion updates task/session state; expired leases mark work interrupted for explicit resume and requeue. The dashboard can create and monitor sessions and queue ready tasks for isolated repair.
- Added dependency inspection for Python and JavaScript projects plus Rust/Go language detection. Python exact pins from `requirements.txt` and `pyproject.toml` are validated and conflict checked; Python manifest proposals use the existing review/apply gate. Dependency checks run in the existing restricted Docker runner and report only packages already present in the trusted image.
- External package downloads occur only after a separate operator approval request. No package downloads were performed during implementation or tests.
- Added validated provider-assisted session task planning from workspace objectives. Plans have at most ten tasks, must pass Pydantic task and dependency validation before persistence, and Ollama receives a JSON schema constraint. A live Qwen planner check succeeded using a temporary workspace/database; the first truncated response was rejected without persisting a session, then the bounded schema was verified successfully.
- Added safe workspace ZIP export with limits of 100 readable files and 5 MB. It reuses existing secret, symlink, and metadata exclusion rules, skips binary/oversized files with a report, and is available from the dashboard.
- Corrected session completion semantics: repair jobs that create proposals now leave their tasks in `review_required`, which blocks dependent tasks. A protected completion route verifies all task proposals were applied before marking the task complete and unlocking its dependents. Dashboard controls expose this review step.
- Added requirement-to-task traceability without a database schema change. Requirement state is derived from task outcomes and isolated test evidence; reports distinguish unverified, incomplete, blocked, in-progress, failed, and validated requirements. Evidence includes task/job IDs, test status, tested/repaired paths, and proposal IDs. Session completion is blocked until all mandatory requirements have passing evidence.
- Added explicit approval-gated Python dependency environment requests. Only the operator approval endpoint starts acquisition; exact direct pins are fingerprinted and rechecked before download. A restricted container downloads pure-Python universal wheels from the fixed PyPI index into a named Docker volume and records resolved versions/hashes. Test containers mount that volume read-only, verify its lock digest, install with `--no-index --require-hashes`, and run with networking disabled.
- Added a deterministic delivery report proposal for completed sessions. It includes architecture plan, requirements/evidence, task/test outcomes, workspace files, detected install/run commands, and safety limitations. It is available only after completion gating passes and remains behind the existing review/apply gate.
- Added bounded automatic session task scheduling for explicitly configured isolated repair tasks. Eligible tasks respect dependency completion, local Ollama availability, confirmed coding capability, estimated model context, existing proposal review gates, and workspace/GPU concurrency caps. Task attempts, execution settings, blockers and escalation state persist in SQLite; exhausted tasks become blocked and can be resumed by an operator after increasing the retry budget.
- The scheduler records execution setup only after an operator calls the session auto-run endpoint and supplies test/source paths. It queues no cloud jobs. A task that produces proposals stops at `review_required`; applying the proposals and completing review unlocks dependents. The worker resumes scheduling on subsequent polls after review completion.
- Added configurable worker concurrency (`NADS_AGENT_WORKER_CONCURRENCY`, 1â€“4), Ollama job concurrency (`NADS_OLLAMA_MAX_CONCURRENT`, capped by workspace capacity), and workspace execution capacity (`NADS_WORKSPACE_MAX_CONCURRENT`, 1â€“4). Defaults remain one active workspace job.
- Added an operator-only, read-only `/api/v1/resources` snapshot for host CPU/RAM, NVIDIA GPU/VRAM when `nvidia-smi` is available, loaded Ollama models, running Docker container count, active agent jobs, active sessions, queued session tasks, and configured concurrency limits. The dashboard polls the snapshot with agent/session status. No API keys or environment values are returned.
- The resource snapshot reports GPU/Docker/Ollama unavailability without failing the endpoint. Lifecycle provider-token counts persist in task results and aggregate across recent sessions; time-series history, cost estimation, configurable budgets, and dynamic resource-aware allocation remain outstanding.
- Added persistent operator-authored handover summaries to development session logs, with a 4,000-character bound and dashboard edit control. Automatic and manually queued session repairs include the latest summary and task description in the local Ollama prompt; automatic scheduling includes the summary in its estimated context budget. Session/task history continues to provide architecture and implementation history across restarts.
- Added bounded workspace context retrieval at `POST /api/v1/workspaces/{workspace_id}/context`. It ranks safe readable files by task/query terms, excludes task snapshot paths, caps per-file and aggregate excerpts, and returns SHA-256 values for downstream change detection. Automatic local repair scheduling adds up to 1,600 characters of relevant excerpts to the prompt and counts them in the model context estimate. No persistent content index is created; metadata is rescanned so file changes are reflected immediately.
- Automated scheduler coverage checks dependency order, duplicate prevention, local capability allocation, retry escalation and persistence. Targeted suite: 40 passed, 1 opt-in Docker smoke skipped. Full regression: 193 passed, 2 opt-in runtime tests skipped.
- Added requirement-to-task traceability in persistent session records without a database schema change. Requirement state is derived from mapped task outcomes and isolated test evidence; reports distinguish unverified, incomplete, blocked, in-progress, failed, and validated requirements. Evidence includes task/job IDs, test status, tested/repaired paths, and proposal IDs.
- Session completion is now gated: all tasks must complete and every mandatory requirement must have passing isolated test evidence. Sessions with completed tasks but unverified requirements enter `validation_required`; operators can link a completed, test-passing task as evidence for an existing requirement.

## Outstanding tasks

- Convert or retire remaining script-style tests under `backend` before including them in automated collection.
- Review database change-event and alert retention.
- Establish a retention policy for change events and alerts before adding any cleanup operation; no records are currently deleted automatically.
- Evolve operator-configured lifecycle plans into reliably model-generated plans, and add pause/cancel controls for running tasks while preserving proposal approvals.
- Add persistent time-series resource history, per-call cost estimation, configurable budgets, and feed live CPU/RAM/GPU/VRAM availability into model allocation; current GPU protection is a concurrency cap.
- Expand dashboard task/agent visibility, dependency visualization, historical resource/cost tracking, and recovery controls.
- Expand collaboration controls and evaluate video input analysis and other local provider adapters.

## Known bugs and limitations

- Hugging Face image input, audio transcription, speech generation, and text-to-video generation are implemented as explicit APIs. Image and audio routes auto-allocate confirmed-capability Hugging Face models when no model is supplied. Video generation output is rejected above 20 MB after the Hugging Face SDK returns it, so an oversized response may temporarily occupy more worker memory. Video input analysis remains unsupported; embedding requests are limited to text inputs and discovered models must declare the embedding capability to be selected automatically. Custom adapters support OpenAI-compatible chat only. Benchmark rubrics use string matching and cover a small fixed task set; code contracts support a limited expression subset. Task understanding does not execute tasks.
- The test runner currently supports Python standard library unittest only and explicitly selected snapshots. Multi-file repair is capped at ten source files and saves separately reviewed proposals. Checkpoints capture explicit file lists and restore only by separate proposals; they do not track deletions or unselected files. Tests and repair require an opt-in local Linux Docker engine and a preloaded trusted image. The live isolation smoke has passed in the configured environment.
- Persistent scheduling supports requirements analysis, architecture, dependency inspection, file generation, implementation, isolated tests, repair, reviews, requirement validation, documentation, and delivery. It runs dependency-ready tasks sequentially per session, allocates local Ollama models, persists bounded retries and pauses at proposal review. The latest acceptance used an explicit task graph; model-generated planner-to-scheduler handoff remains unverified end to end. Running jobs cannot be paused or cancelled through session controls; expired work recovers as interrupted.
- Session plans can be provider generated and requirements can be linked to tasks. Lifecycle scheduling handles explicitly configured tasks, but the acceptance used a hand-authored task graph. Handover summaries are persisted per session and relevant files are retrieved on demand; cross-session project memory and a persistent file index are not implemented. Task-to-requirement linkage is evidence based; export includes only applied readable workspace files.
- Dependency support detects Python/JavaScript manifests and Rust/Go project markers. Approved acquisition currently supports pure-Python universal wheels; native extensions, JavaScript environments, and hostname-level egress enforcement remain outstanding. NADS records resolved package hashes and verifies the lock before offline execution. Proposal application remains an operator action.
- Task execution uses rule-based categorization and an available model with confirmed required capabilities. It supports text, embeddings, and text-to-video generation. Image/audio payload tasks use dedicated endpoints; video input analysis and richer planning are not implemented.
- Collaboration supports both synchronous requests and persistent background jobs with two to four models and one synthesizer. Optional decomposition validates assignments before dispatch. A job can be cancelled while queued. Interrupted jobs require explicit resubmission so provider calls are not repeated after a crash.
- Automatic agent selection uses confirmed capabilities, provider registration, recent provider health, benchmark averages, execution history, known prices, latency, and context. Prices are a ranking signal based on equal input and output token counts. Missing prices remain unknown. Benchmark averages are not recency weighted, and execution success ranking starts after three matching records. When no synthesizer is selected, NADS reuses the first participant.
- Collaboration records persist task text and model responses. Access uses the shared API key and there is no per-run access control or retention policy.
- Workspace routes use the shared API key; there are no per-workspace or multi-user permissions. Anyone with that key can request a provider-generated proposal or submit new file contents, while updates must provide the current file hash.
- The dashboard provides provider status and sync, custom model registration, filtered inventory, text and multimodal execution, collaboration and job monitoring, alert/change history, benchmarks, and workspace proposal review. Per-user permissions remain pending.
- API access supports one admin key, one operator key, and one read-only key. There are no user identities, per-workspace scopes, key rotation workflow, or admin-only operations yet.
- Execution history stores prompts and responses without a retention policy.
- Several legacy scripts under `backend` execute assertions at import time and remain outside the root pytest collection path.
- Change events and alerts have no retention policy or automated pruning; historical records are preserved until a deliberate policy is agreed.
- The Windows Python launcher does not list the interpreter used in this environment; tests run through the direct Python executable and existing virtualenv packages.

## Architectural decisions

- Keep the existing FastAPI, Pydantic, SQLAlchemy, and provider-manager structure while making its contracts reliable before adding broad orchestration features.
- Use the existing `ExecutionResult` as the canonical manager return value. Provider-specific dictionaries are translated at the manager boundary.
- Preserve `ProviderManager.generate()` call compatibility and its default execution-history recording behavior.
- Mock provider responses in automated tests; tests must not require credentials or live provider access.
- Keep generated workspace execution bound to explicit local workspaces and add permission controls before enabling autonomous writes or execution.

## Test results

- Provider adapter/discovery/custom-provider tests: 29 passed.
- API security/custom execution tests: 17 passed.
- Benchmark scorer/API/database/security tests: 30 passed.
- Workspace scaffold/plan/generated-proposal/file/security tests: 12 passed.
- Task execution tests: 5 passed; agent orchestration tests: 13 passed; model allocator tests: 2 passed; access-control tests: 6 passed.
- Dashboard page/asset/main-app registration tests: 3 passed.
- Previous checkpoint full regression with both live checks enabled: 170 passed.
- Focused session, dependency, and workspace tests: 34 passed before the task planner addition.
- Prior full regression with Docker isolation smoke and local-runtime integration enabled: 192 passed in 34.94 seconds. `PYTHON_DOTENV_DISABLED=true` and existing packages from `backend/venv/Lib/site-packages` were used. No package download was performed.
- Live session planning through NADS and local `qwen3.5:9b`: passed with a temporary SQLite database/workspace; requirements R1/R2 were mapped to eight bounded tasks and both were reported blocked pending execution evidence.
- Live Docker isolation smoke: 1 passed against the Linux Docker Engine.
- Live runtime integration: passed as part of the full suite. Both local collaboration agent responses and synthesis completed; project generation, isolated execution, and structured test-first repair also passed using disposable data.
- Latest local live checks after adding bounded scheduling: Docker isolation and local Ollama integration, 7 passed in 55.92 seconds.
- Latest targeted scheduling/resource/context suite: 22 passed. Latest full regression after file retrieval: 201 passed, 2 live-runtime tests skipped by default in 11.01 seconds. Live Docker isolation and Ollama integration were rerun after handover summaries and passed (7 passed).
- `GET /api/v1/resources` is operator-only and tested with an operator key and denied for read-only access. Dashboard JavaScript syntax check passes after adding resource polling.
- Frontend JavaScript syntax check: `node --check frontend/app.js` passed.
- Offline backend normalizer tests: 2 passed.
- SQLite schema inspection confirmed the existing 107 model rows remain present after the additive migration.

## Blocked tasks

- The current shell does not expose Git, so source-control status cannot be reported from this environment.

## Resume checkpoint

- Local Ollama and Docker are available from Windows. Keep `NADS_OLLAMA_NUM_CTX` at or below 4096 on this 8 GiB GPU.
- The Docker test image used for live verification is Python 3.12 slim, pinned locally at `sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`.
- Provider, project-generation, runtime, multi-file repair, checkpoint, persistent session, local-model planning, requirement traceability, approval-gated dependency workflow, safe export, automatic repair scheduling, resource snapshot, handover context, and bounded relevant-file retrieval regressions pass. Next: broaden orchestration beyond repair tasks and run the full session acceptance lifecycle.
- Existing workspace/project proposals still require explicit review and apply. The additive migration was exercised only against temporary test databases; no live database migration, paid provider request, or existing workspace change was made during verification.


## Latest autonomous lifecycle milestone (2026-12-23)

- Extended persistent scheduling and execution across requirements analysis, architecture, dependency inspection, multi-file generation/implementation, isolated tests, repair, code/security review, requirement validation, documentation, and delivery. Work remains sequential per session, dependency ordered, bounded by configured attempts, and local-model allocated. Generated files are exact-path hash-guarded proposals; application still requires operator review.
- Fixed two live integration defects: incomplete multi-file model output now gets a bounded per-missing-file completion call, and prompt sizing uses a less pessimistic code/JSON token estimate with reserved framing capacity. Regression tests cover both behaviors.
- End-to-end acceptance: **1 passed in 195.90 seconds** with qwen3.5:9b and restricted local Docker using a temporary SQLite database and workspace. It generated a SQLite task manager, ran failing then passing isolated tests, produced repair and documentation proposals, completed reviews and requirement evidence, created a delivery report, and exported applied files.
- Explicit harness interventions: approval/apply of generated proposals at review gates; one controlled defect injected in the temporary workspace to exercise repair. The acceptance supplied a deterministic task graph instead of asking NADS to generate that graph from the brief, so automatic planner-to-scheduler handoff remains outstanding. No production workspace/database or paid provider was used.
- Live integration suite: **7 passed in 40.13 seconds**. Final full regression after lifecycle and token-accounting changes: **209 passed, 3 skipped in 13.13 seconds**. The three opt-in runtime tests were separately exercised by the acceptance and live integration runs.
- Remaining priorities: verify model-generated plan handoff, improve task failure/retry recovery and running-job controls, add persistent resource/token/cost history, enhance context retrieval, Git integration, broader language execution, and hostname-level dependency egress enforcement.


## Resource accounting checkpoint (2026-12-23)

- Lifecycle model calls now persist available prompt/completion/total token usage with task results, including bounded per-file completion calls. The operator resource snapshot aggregates counts from up to 500 recent sessions; it does not store a separate time-series table.
- Targeted executor, scheduler, worker, and resource tests: **27 passed**. Token fields appear in the existing dashboard resource JSON panel. Unknown provider usage remains null/zero in aggregate counts; local Ollama cost is not priced, and cloud cost estimates are not implemented.
- Next: expose clearer dashboard summaries and add an auditable usage history/cost model before dynamic resource-aware allocation.


## Autonomous continuation checkpoint (2026-12-23)

- Connected `POST /workspaces/{id}/sessions/plan` directly to automatic scheduling when `auto_run` is requested. The planner may derive requirements from the brief, its task graph is validated and bounded, malformed/incomplete results receive at most one model correction followed by deterministic lifecycle normalization, and every generated file remains behind the existing hash-guarded proposal approval gate.
- Completed a genuine model-generated natural-language-to-delivery acceptance with qwen3.5:9b, one local inference at a time, a temporary workspace and SQLite database, and restricted Docker using the pinned `python:3.12-slim` image. The test asked NADS only for a task-management application brief; NADS generated five requirements and its task graph, scheduled implementation and isolated validation, produced documentation and delivery artifacts, and validated all five mandatory requirements. Planner validation took two bounded calls and applied deterministic lifecycle repair. The temporary acceptance record contains five explicit proposal approval/apply interventions (source, tests, repair, README and delivery report); manual development assistance was empty. No production data or paid provider was used.
- Added operator pause/cancel handling for active development jobs. Pause returns the task to pending without consuming a retry and persists the paused session state; cancellation records the cancelled task/session. The worker loop runs each job in a cancellable child task and retains the existing shutdown/lease-recovery behavior. Fixed resume state routing and generic job summary support for lifecycle payloads.
- Added additive `resource_snapshots` storage and operator-only `GET /api/v1/resources/history?limit=...`; samples are limited to one per minute and the dashboard displays the latest 12. Samples include CPU/RAM/GPU, Ollama/Docker state, queue state, configured concurrency, and recent lifecycle token counts. Local Ollama API cost is reported as $0; local electricity is excluded. Cloud cost estimates and configurable spending limits remain unimplemented.
- Targeted worker, scheduler, executor and resource suite: **35 passed**. Final full regression: **217 passed, 3 skipped**. Live acceptance plus local runtime and Docker isolation suite: **8 passed in 288.90 seconds**. Local checks used qwen3.5:9b and the pinned image digest above.
- Current blockers/remaining roadmap: broad resource-aware model selection, configurable resource/spending budgets, persistent project memory indexing, safe Git workflows, additional language execution, hostname-level egress restrictions, and broader end-to-end recovery/security acceptance. Dynamic model selection remains capability/context based with a concurrency cap; host resource samples are observable but do not yet alter allocations.


## Resource admission and lifecycle budget checkpoint (2026-12-23)

- Added resource-aware local model admission. The allocator samples available host RAM, CPU utilization, NVIDIA free/total VRAM when available, and Ollama's loaded model list. It estimates quantized model weight requirements from Ollama size metadata (or parameter/quantization metadata), adds context-cache overhead and an operator-configurable GPU reserve, rejects candidates without sufficient RAM/VRAM or under excessive CPU load, and prefers a smaller eligible model. CPU-only hosts reserve RAM for the model weights. Resource-blocked tasks remain pending and are reconsidered automatically.
- Worker-driven inference is capped at one concurrent job, and scheduler Ollama concurrency is hard-capped at one while resource scheduling is validated. The resource dashboard reports actual running/queued job states, active local inference/model IDs, free VRAM, and admission thresholds. This prevents the dashboard from reporting zero queued/running jobs due to a payload/status shape mismatch.
- Added persistent local-only budget configuration to each session task's execution record: project token limit, per-model-task token limit, execution deadline (30â€“900 seconds), retry limit (existing bounded setting), maximum spending value, and enforced `local_only` provider policy. Planner output is capped; reported planning and task tokens contribute to project usage. When provider usage is unavailable, estimates are marked as reservations rather than reported token usage. Repair calls stop before exceeding the remaining budget. Worker execution deadlines enforce the configured task timeout.
- Ollama API cost is recorded as known `$0.00`; electricity is excluded. Unpriced/non-local usage remains unknown. Automatic sessions reject non-Ollama planning and executor calls remain local-only; setting a budget cannot enable a paid provider. Configurable cloud price catalog and authorization workflow are still outstanding.
- Added dashboard controls for project/task token limits and execution timeout, with current project usage, per-task usage/caps and retry allowance shown on session cards. Spending remains zero and provider policy is fixed to local-only.
- Verified every `backend/requirements.txt` package against `backend/venv`: all nine declared packages satisfy version constraints, including `psutil 7.2.2` and `huggingface_hub 1.33.0`; `pip check` is clean. Installed the one missing declared package (`huggingface_hub`) and its dependencies into the existing project virtualenv; no project data was changed.
- Resource/budget focused suite after final accounting hardening: **44 passed**. Final full regression: **226 passed, 3 skipped**; frontend JavaScript syntax check passes. The genuine local acceptance with resource admission: **1 passed in 345.50 seconds**, five requirements validated, four proposal approval/apply interventions, no manual development assistance. qwen3.5:9b only; Docker image remains pinned to `sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`. Ollama and Docker read-only health checks passed after acceptance.
- Remaining priorities: persistent resource-aware budget history and configurable pricing for explicitly authorized cloud calls; resource admission for other agent entry points; safe Git repository operations/checkpoints/rollback; hostname-level dependency egress enforcement; more isolated language runtimes; larger acceptance suites; dashboard budget editing/usage history improvements and security hardening. No automatic remote pushes or destructive Git behavior is implemented.


## Safe local Git milestone (2026-12-23)

- Added operator-protected `GET /workspaces/{id}/git`, `/git/diff`, `/git/history`, `POST /git/init`, `/git/checkpoints`, and `/git/rollback` routes plus dashboard controls. Initialization is workspace-local; parent repositories are detected and never modified. Checkpoints create local commits over safe readable workspace files, including tracked deletions. `.nads/`, `.env`, and `.env.*` stay excluded. No remote operation or push exists.
- Git invocation uses argument arrays, bounded timeouts, isolated global/system config, disabled fsmonitor/hooks, no terminal prompt/editor, and no textconv/external diff. Configured clean/smudge filters are rejected. Rollback requires a clean workspace, a local single-parent commit, and safe changed paths, then adds a new `git revert` commit.
- Added tests for checkpoint/diff/history/revert, dirty rollback rejection, secret exclusion, operator authorization, nested parent-repository isolation, and filter rejection. Git targeted suite: **6 passed**. Combined resource/budget/Git targeted suite: **49 passed** before the final filter test. Full regression: **232 passed, 3 skipped**. Dashboard JavaScript syntax check passes.
- The genuine natural-language acceptance remains verified at **1 passed in 345.50 seconds** after resource admission. qwen3.5:9b generated its own task graph; all five requirements validated; four proposal approvals were recorded and manual development assistance was empty. Docker and Ollama read-only health checks also passed.
- Remaining: larger Git rollback/security coverage, cloud pricing and operator authorization for paid calls, dynamic resource-aware allocation for non-lifecycle endpoints, broader runtime languages and acceptance applications, hostname-level network egress restrictions, and reliability/security hardening. Inference remains limited to one worker job.

## Dependency egress boundary checkpoint (2026-12-23)

- Replaced direct bridge access for approved Python dependency acquisition with a dedicated Docker internal network and a short-lived, resource-limited CONNECT proxy. The acquisition container has no direct route and pip is hardwired to PyPI through the proxy.
- The proxy accepts only exact `pypi.org` and `files.pythonhosted.org` destinations on TCP 443, rejects literal IP destinations and non-public DNS results, caps simultaneous connections, and is removed after each acquisition. Docker network/proxy setup and cleanup failures fail closed. Generated-code test containers retain `--network=none`.
- Added policy tests covering exact hosts, alternate ports, suffix spoofing, IP literals and private-address rejection, plus a fail-closed Docker network creation test. Dependency/security targeted suite: **26 passed, 2 opt-in Docker smokes skipped by default**.
- Live Docker tests used the already-present pinned Python image (no image pull): generated code remained network-isolated, and live egress probes verified rejection of an unapproved host, suffix spoofing, alternate port, IP literal and direct public-IP route; the allowlisted PyPI CONNECT handshake succeeded. No package download was attempted. Documented the policy and its Docker topology assumptions in setup instructions.
- Targeted live Docker security suite: **2 passed**. Full regression: **240 passed, 4 skipped**. Three skips require local Ollama/runtime acceptance settings; the default Docker smoke tests are opt-in.
- Next: provide an extensible configured-image runtime registry for Node.js/TypeScript and Rust without pulling images, then implement language-specific isolated validation and delivery. Cloud pricing/authorization remains local-only and no paid request was made.

## Multi-language runtime foundation checkpoint (2026-12-23)

- Added a Python/JavaScript/TypeScript/Rust runtime registry. Python keeps its existing configured digest. Node and Rust require separate full image digests already loaded locally; no tags, implicit pulls or image downloads are accepted.
- Added isolated Node `--test`, Node TypeScript strip-types tests, and Cargo `test --offline --locked` container command paths. All use network-none containers, read-only roots, no capabilities, no host project mounts or Docker socket, and bounded CPU/memory/process/scratch/deadline settings. Rust scratch is executable only inside the bounded container to permit compiler output and test execution; build scripts/procedural macros remain contained by that boundary.
- Added language-aware workspace test requests and lifecycle runtime inference from generated target paths. Runtime is persisted with session execution, passed through the scheduler/executor, included in model allocation/prompt context, and hashed for snapshot consistency. Non-Python repair tasks use generated proposals and retain operator review/apply before retesting.
- Dependency inspection now reports npm/Cargo manifests and lockfile entries, lock integrity presence, non-approved package source hosts, and local runtime-image availability. It does not acquire JavaScript/Rust packages. Npm lifecycle scripts are not used by the test runner.
- Added registry, path/snapshot, command-boundary, runtime inference and lockfile inspection coverage. Targeted suite: **96 passed, 6 skipped**. Full regression: **257 passed, 7 skipped**. The Python Docker isolation and dependency egress smokes passed live again (**2 passed**) without package/image downloads.
- Acceptance remains blocked by the missing preloaded Node and Rust image digests. Live Docker inventory contained only the pinned Python image and `hello-world`; we did not pull images. Genuine qwen3.5:9b JS/TS/Rust delivery tests, approved npm/Cargo acquisition, registry hostname egress, lockfile integrity enforcement, and runtime-specific dependency environments remain unfinished. Next step requires an operator-provided/preloaded Node and Rust image pair before live validation; proceed with mocked acquisition security and cloud cost/accounting work independently.

## Preloaded multi-language runtime verification checkpoint (2026-12-23)

- Operator manually installed and verified the Node 24, Rust 1 and Python 3.12 images. The ignored local runtime mapping is `backend/runtime-images.local.json`; it uses immutable digests: Node `sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202`, Rust `sha256:ee8a3230f0354f37138a93947f3e75893448215e160623e125340aa2da114b1d`, Python `sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14`. No image pull was performed. Network-disabled `--pull=never` checks passed for Node v24.24.0/npm 11.21.3, rustc/Cargo 1.100.1 and Python 3.12.16.
- Live isolated runtime runner checks passed for JavaScript, TypeScript and Rust (3 passed). They used the local pinned images, network-disabled containers, and no package downloads.
- The scheduler coding probe now accepts code-fence and whitespace formatting while validating the exact expected function without executing model output. Model availability polling now follows resource admission, avoiding repeated Ollama availability requests while a task is resource-blocked. The live acceptance harness records bounded resource retries. Targeted scheduler, agent job and live-acceptance collection: **30 passed, 4 skipped**.
- A genuine JavaScript acceptance attempt resumed an already-generated temporary project rather than replanning it. The project had generated source/tests and passed through initial isolated test tasks, then required repair. The acceptance harness applied reviewable proposals through its approval path; that intervention was not persisted as a final acceptance record, so it is not counted as a successful acceptance. Recovery did not proceed to another model job: local resource admission reported insufficient free VRAM for qwen3.5:9b plus its configured reserve. Generated project code ran only inside restricted Docker. No npm/Cargo package was downloaded and no paid provider was called. No JavaScript, TypeScript or Rust delivery acceptance is claimed.
- Approval-gated npm/Cargo dependency acquisition remains unimplemented and disabled. Cloud pricing/financial budgets, paid-provider authorization and multi-model collaboration remain outstanding. Local inference concurrency remains capped at one.
- Final full regression after the scheduler admission/retry change: **262 passed, 10 skipped**. Live runtime and dependency-egress checks against the preloaded images also passed: **32 passed**.
- Next: finish regression verification and update the acceptance harness to record retries/resource blocks; rerun per-language delivery when GPU headroom satisfies the existing resource policy. Then implement approval-gated npm/Cargo acquisition with exact registry allowlists and offline test environments, followed by cloud pricing and explicit paid-provider authorization.

## Resource-clear multi-language acceptance checkpoint (2026-12-23)

- Rechecked GPU/model state before acceptance. The laptop game was closed and GPU use was 0 MiB of 8188 MiB; qwen3.5:9b loaded locally when inference began. JavaScript model admission passed. The remaining JavaScript failure was application/test generation and repair, not a free-VRAM admission failure. Resident Ollama accounting had already been corrected to charge GPU-resident weights to VRAM rather than host RAM; no further allocator change was needed.
- Fresh JavaScript acceptance with a model-generated plan and temporary workspace reached implementation, isolated tests, repair and final validation. Its first run surfaced two generated-test failures but repair diagnostics contained only one test task. Scheduler repair context now aggregates all completed failed isolated-test results within a 2,600-character bound. The next run reached all lifecycle tasks, but qwen left an invalid implementation/test pair (`TinyTasks.create` calls static `isValidTitle` through `this`) and validation blocked after the bounded repair returned unchanged source. This is recorded as a failed acceptance, not an operator repair.
- Fresh TypeScript acceptance reached test/repair/validation. Generated tests imported `../src/tiny-tasks.js` while the project only provided `.ts`; the focused repair targeted the test, but the model returned it unchanged. Requirement validation blocked. No manual project edits were made.
- Fresh Rust acceptance generated an overlapping implementation graph. Existing hash-checked reuse completed the duplicate task from already approved identical files. The Rust runner initially blocked because the model omitted Cargo.lock. Rust snapshot handling now permits a missing lockfile and generates it using `cargo generate-lockfile --offline` inside the network-disabled container before `cargo test --offline --locked`; live smoke tests pass this path. Resuming that same generated session reached Rust tests, which then failed to compile because the generated tests referenced an unavailable `Task` type and the implementation also had malformed persistence formatting. Qwen could not complete the bounded multi-file repair, so requirements and delivery remain unvalidated. No registry packages were downloaded.
- Targeted scheduler/executor/worker regression after combined diagnostics: **40 passed**. Live restricted Docker runtime suite after offline lock generation: **9 passed**. Full regression: **269 passed, 10 skipped in 24.19 seconds**. No paid provider calls, image pulls, npm/Cargo package downloads, or production workspace edits occurred.
- Current completion state: successful JS/TS/Rust project delivery is not verified. Approval-gated npm/Cargo acquisition, cloud pricing and spend authorization, multi-model collaboration, broader runtime/e2e coverage, and remaining security/dashboard work are outstanding. Local inference remains capped at one. Next priority is strengthening generated multi-file consistency and repair convergence, then retry Rust delivery with offline lock generation and rerun the JS/TS acceptance tests.

## Autonomous repair reliability checkpoint (2026-12-23)

- Repair execution keeps diagnosis, developer proposal, and isolated verification as distinct stages. Persisted task history records failure fingerprints, strategy, model, targeted files, no-op outcomes, proposal IDs, review interventions and retry escalation. Repeated fingerprints switch from minimal patching to contract/caller tracing; another eligible local model is preferred when available, otherwise NADS records that no alternative met local capability/resource policy and retries with Qwen.
- Language diagnostics cover Python/Node/Rust syntax, imports, compile/type errors, runtime failures and assertions. Node test scaffold selection is limited to affected test files for missing test APIs, Deno calls and module mismatch; ordinary assertion failures continue to target implementation code. Context is bounded to implicated source/test files. Repair proposals retain workspace hash checks and operator approval.
- Added a bounded pre-proposal JavaScript/TypeScript test scaffold check for unbound `node:test` hooks, Deno calls and mixed module syntax. It allows at most two file-focused correction calls, counts them against task token budgets, and creates no proposal when validation still fails. Tests and assertions are protected by the correction instructions.
- Replayed real acceptance failures with qwen3.5:9b sequentially. Several generated Node harness failures were correctly diagnosed and focused, but earlier attempts still failed after model-generated test import/module changes. A later JavaScript run reached restricted Docker tests and recorded a repeated assertion failure where an empty title followed an earlier validation branch than the repair changed. Bounded repair cycles exhausted and mandatory requirements remained blocked. No generated project file was manually edited. Proposal approvals recorded by the acceptance harness are approval interventions, not manual implementation assistance.
- One attempt stalled before model execution because the acceptance loop inspected a stale session snapshot after resource admission persisted a blocker. The test now refreshes state after unsuccessful scheduling and waits only for explicit resource blockers. A live sample showed qwen resident at about 5.6 GB VRAM, about 2.2 GB available RAM and eligible at the 4096 context; no allocator change was warranted.
- Targeted repair regressions: **58 passed**. Full regression: **287 passed, 10 expected opt-in live/container tests skipped**. The earlier verified baseline was 269; the additional tests cover this milestone. No paid provider calls, image pulls or package downloads were used.
- Current task: improve control-flow diagnosis and repair convergence against the recorded JavaScript assertion failure, then retry JS delivery. Next: run TypeScript and Rust acceptance one at a time. Remaining limitations include Qwen occasionally returning unchanged or inaccurate repair proposals, approved npm/Cargo acquisition, cloud pricing and authorization, and broader delivery reliability.

## Crash recovery and bounded file-response checkpoint (2026-12-24)

- Added a one-call raw-file fallback after a failed schema-checked JSON response in both missing-file completion and sequential repair generation. It remains limited to the exact requested path, 20 KB, the existing task token budget, and the normal review/apply and isolated-test gates. Sequential generation no longer charges successful response tokens twice when budgeting later files. Missing-file completion now sends at most 3,200 characters of related generated-file excerpts to reduce repeated context and inference failures.
- Added mocked regressions for invalid JSON followed by raw Rust file content and for bounding large related-file context. Targeted scheduler/executor/diagnostic suite: **36 passed**. Full regression: **293 passed, 10 expected skips**. No paid calls, downloads, or production workspace/database edits were made.
- The genuine Rust acceptance run in `%TEMP%\pytest-of-noexi\pytest-426\test_natural_language_to_proje0` was interrupted by an unexpected Windows reboot. Requirements and architecture completed. The first implementation attempt failed after seven local calls with `Local model could not complete Cargo.toml: response was unsuccessful or oversized`. The second attempt held the lease when Windows rebooted; there is no persisted completion result or proposal for it. NADS lease recovery marked the job interrupted and, because this was attempt 2 of 2, correctly blocked `IMPL-01` for operator review. The same session cannot automatically resume without changing the exhausted retry boundary; no retry limit was reset and no generated source was manually edited. The temporary workspace, plan, README and SQLite session evidence remain intact.
- Environment is available again: Docker Engine 29.10.2 and the preloaded, digest-pinned Python, Node and Rust images are present; Ollama 0.40.25 serves qwen3.5:9b. GPU use was 0/8188 MiB at inspection. Windows event records show Kernel-Power 41 and EventLog 6008 (unexpected shutdown); no matching System resource-exhaustion (2004) or display-driver-reset (4101) record was found. The cause of the reboot remains unknown. No image pull or package acquisition occurred.
- The project directory has no `.git` metadata, so Git could not report an uncommitted diff or history. The working snapshot was preserved in place. Current priority is a fresh, single-run JavaScript acceptance against the bounded response path; the interrupted Rust session remains an honest failed acceptance and must not be counted as delivery. TypeScript/Rust acceptance, approval-gated npm/Cargo acquisition, cloud pricing/spend authorization, multi-model collaboration and remaining roadmap work are still open.
- Fresh JavaScript acceptance in `%TEMP%\pytest-of-noexi\pytest-429\test_natural_language_to_proje0` also did not deliver. Requirements, architecture, implementation, documentation, isolated runs and one repair cycle progressed; requirement validation stayed pending. The second repair cycle exhausted its two attempts and blocked. The repeat fingerprint was `59a5a97aâ€¦4029de`; Qwen diagnosed Unicode whitespace although the supplied tests expected Japanese text and special-character titles. The tests also construct a CLI command with `execSync` and `args.join(' ')`; the `#` in the special-character argument is interpreted by the shell as a comment, a concrete test-harness defect. The Unicode assertion remained unresolved. The acceptance harness applied reviewable proposals at four task review gates; no manual code edits occurred and no final acceptance record was written. Debugger and developer prompts now explicitly require checking subprocess argument boundaries, shell quoting, working directory, child status/stderr and preserving assertions before attributing CLI failures to application logic. No hardcoded acceptance-project repair was added.
- Fresh TypeScript acceptance in `%TEMP%\pytest-of-noexi\pytest-432\test_natural_language_to_proje0` did not deliver. The generated `tests/tiny-tasks.test.ts` retained unsupported ESM `__dirname`/`__filename` globals after two model corrections and the allowed task retry; `T-06` was blocked. Later isolated repair cycles ran, but requirement validation remained pending. The harness applied reviewable proposals at three task review gates; no manual file edits occurred, and no final acceptance record was written.
- A follow-up TypeScript acceptance in `%TEMP%\pytest-of-noexi\pytest-437\test_natural_language_to_proje0` exercised the deterministic ESM path fix. The proposal for `tests/tiny-tasks.test.ts` added `fileURLToPath(import.meta.url)`/`dirname` bindings and preserved assertions; the harness applied it through the review gate. Implementation, testing and two repair cycles progressed, but the deterministic requirement-validation task exhausted its retry budget with no requirements validated. Four proposal-review groups were applied by the harness, with no manual development assistance. No final delivery record was written. The scaffold fix is verified live as proposal content, while overall TypeScript delivery remains unaccepted.
- Latest targeted scheduler/executor/diagnostic regression: **38 passed**. Latest full regression: **295 passed, 10 expected skips**. Current priorities remain a fresh JavaScript acceptance after the subprocess-diagnosis prompt change and a fresh Rust acceptance after bounded missing-file context; do not resume exhausted sessions by resetting retry limits.
- Follow-up JavaScript acceptance in `%TEMP%\pytest-of-noexi\pytest-439\test_natural_language_to_proje0` still did not deliver. It reached implementation, both isolated test tasks, documentation, and two repair cycles. Repair proposals were reviewed/applied through five harness approval groups, but tests still failed and deterministic requirement validation was blocked after its two attempts. The acceptance test did not write a final delivery record; there was no manual implementation. The new subprocess diagnosis guidance did not converge on this generated project, so JavaScript remains unaccepted.
- Fresh Rust acceptance in `%TEMP%\pytest-of-noexi\pytest-440\test_natural_language_to_proje0` reached requirements, architecture, implementation, isolated test, debugger repair and two bounded repair cycles. Four reviewable proposal groups were applied by the harness. The deterministic requirement validator left R1-R7 unvalidated, exhausted its two attempts and blocked. There was no final delivery record or manual implementation. This run exercised the newer bounded missing-file context path but still did not produce a successful Rust delivery.
- Post-reboot live environment check: Docker Engine 29.10.2, Ollama 0.40.25 with qwen3.5:9b installed, and GPU memory at 0/8188 MiB. The live registered JavaScript, TypeScript and Rust Docker runtime smoke suite passed (**3 passed, 6 deselected**) using only the locally pinned images. The complete regression remains **295 passed, 10 skipped**; targeted repair suite **38 passed**. There are no successful JavaScript, TypeScript or Rust natural-language delivery acceptances yet. Do not keep repeating the full acceptance runs until a focused repair improvement is verified.
- Added structured Node test-failure details to repair diagnosis: failing case name, allowlisted test path and line, and scalar actual/expected values when TAP output provides them. The debugger prompt receives these fields and is instructed to use them instead of guessing from assertion wording. A mocked regression covers two simultaneous assertion failures. Targeted repair suite: **39 passed**; full regression: **296 passed, 10 expected skips**. This diagnostic change is not yet live-accepted. The 3-language restricted Docker runtime smoke remains green. Next: verify the structured diagnosis path with one bounded mock/persisted repair regression, then plan fresh language acceptance only after targeted behavior is confirmed; approval-gated npm/Cargo acquisition, cloud pricing/spend authorization, multi-model collaboration and other roadmap items remain open.
 - Final temporary-database sweep found two older expired leases (`pytest-389`, `pytest-395`) in addition to the Rust crash lease already recovered in `pytest-426`. Both were passed through `AgentJobWorker.run_next()`; their job rows and session tasks are now explicitly interrupted with the original retry counts and completed-task history preserved. No queued job was launched and no remaining temp acceptance DB has a running job.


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


## Current Version 1.0 verification state (2026-12-29)

Weighted completion is **98.000%** based on the fixed checklist in `PROJECT_PROGRESS.md`. The latest full regression passed **559 tests, 10 expected skips**. Provider-neutral generic report dispatch is verified across resources, usage, pricing and rate limits, including redaction. Provider and external-agent extension callbacks still execute in process after trust/digest verification; a verifiable runtime isolation boundary remains incomplete. Ollama local queue/generation/isolated-test/repair integration passed once. The later four-language delivery run met the configured 512 MB VRAM reserve (1,574 MB remained while loaded) but all four generated-project cases failed during test/repair/requirement validation. The user confirmed manual provider-connection dashboard lifecycle acceptance. No release checkpoint is claimed.


## Trusted provider and external-agent isolation completion at e3299e7 (2026-12-29)

Trusted provider and external-agent callbacks now run only in one-shot, digest-pinned Docker workers. Activation accepts a source path rather than a Python instance; the worker loads the verified source, checks provider identity, protocol, declared operations and adapter contract, then performs one bounded callback. Every invocation rechecks current operator approval and rereads the source before hashing and sending those exact bytes. Direct registration of a reviewed provider identity is rejected unless the manager has bound the exact worker proxy; a forged marker does not authorize the path.

Workers have no host mounts or inherited host environment, a read-only root, unprivileged identity, dropped capabilities, no-new-privileges, bounded CPU/memory/PIDs and no-exec scratch, a 45-second timeout and cancellation cleanup. They have no network by default. An active matching managed provider connection enables only its pinned HTTPS host/port, or a configured loopback HTTP endpoint, through a concurrency-bounded proxy. A required credential is denied before dispatch when absent. Request/response sizes and nesting are bounded and the worker response is strictly validated. No packages are installed or fetched.

The opt-in Docker acceptance proved the extension did not execute in the host, could not read a host environment secret or file, and could not make direct network connections; it also verified timeout and cancellation. Deterministic tests cover endpoint-specific egress construction, manifest and contract validation, approval/revocation, source tampering, credential absence and direct-registration bypass. Focused provider/security acceptance passed **70 tests**; latest full regression passed **567 tests, 10 expected skips**. The weighted provider/plugin and security criteria each moved from 75% to 100%, raising completion from **98.000% to 99.000%**. Cross-runtime delivery acceptance was not run in this checkpoint and remains the only weighted criterion open.
