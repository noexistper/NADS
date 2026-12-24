# NADS Project Handover

Updated: 2026-12-24

## Verified checkpoint

- Branch: `main`
- Latest committed source checkpoint before this milestone: `92c02b8` (cost dashboard checkpoint); persistent financial policy code and the one-request dashboard authorization control are verified locally and pending checkpointing. Cost summaries are `2eb566f`; artifact dispatch is `22b7766`; pricing accounting is `a33db1b`; lifecycle history is `febf5b9`; artifact and authorization milestone is `7dfc00d`; original handover checkpoint is `928f405`.
- Latest full regression: **337 passed, 10 expected skips** (prior verified baseline: 317 passed, 10 expected skips). Latest targeted financial/provider/API/workspace/orchestration regression: **91 passed**; `node --check frontend/app.js` passed.
- Persistent artifact storage and central external-execution authorization are committed as `7dfc00d`. Lifecycle transition history has deduplicated persistent events and paged retrieval. Per-model pricing and reported/estimated/unknown execution costs persist in execution history. A declared text/plain artifact dispatch path validates contracts and consent and stores opaque output refs. Cost summaries separate reported, estimated, local API-fee and unknown records. A persistent global external-execution toggle and USD ceiling now gate provider dispatch with reservations, settlement, unknown-cost holds, operator reconciliation, and policy history; targeted financial/API/provider tests passed 92. No live paid-provider calls or downloads were made.
- Local concurrency policy remains one inference job. No paid calls or unauthorized downloads were used.
- Prior generated acceptance workspaces and failed Qwen evidence remain untouched.

## Completion checklist

| Area | State | Verified implementation / outstanding work |
| --- | --- | --- |
| Existing provider execution | Implemented | Built-in local/cloud/Hugging Face/custom adapters, normalized execution, history and provider manager registration. Cloud live calls remain unverified in this phase. |
| Universal model registry | Partial | Dynamic IDs, open provider/runtime labels, custom capability keys, arbitrary input/output format labels, persistence, custom endpoint registration. Need duplicate deployment identity policy, preferences, provenance and richer sync/reactivation history. |
| Discovery and execution compatibility | Partial | Discovery result, adapter registration, authentication configuration, cached connectivity and readiness are distinguishable. Discovery is not execution proof. Connectivity cache and transition history are not durable; model-level execution test evidence is limited. |
| Provider/runtime/plugin adapters | Partial | `BaseProvider` and `ProviderManager.register` are extension seams; workspace runtimes use a registry. Need explicit trusted plugin packaging/loading, streaming/cancel/resource/rate-limit contracts and external-agent adapter. No untrusted plugin auto-loading. |
| Capabilities and evaluation | Partial | Open vocabulary declarations, evidence-aware evaluation and custom task mapping extension exist. Need measured custom evaluations, unsupported state, persistent evidence/version/date/resource/cost history, authorization gates for paid benchmarking. |
| Selection and recommendations | Partial | Auto allocation and explicit pinned selection; custom capability requirements. Need persisted manual/recommend-confirm/authorized-auto policies and explainable multi-factor team recommendations with alternatives and actual preference enforcement. |
| General orchestration | Partial | Persistent collaboration/development jobs, configurable roles, bounded retries and recovery. Need generic dependency workflows, heterogeneous modality handover, conflict resolution, model replacement and full pause/resume/reassign controls. |
| Lifecycle and resources | Partial | Host/model/container/resource monitoring, history and admission limits; one local inference. Model residency decisions, provider concurrency/rate limits and durable lifecycle transitions remain. |
| Financial controls | Partial | Token history, rate metadata and development budgets exist. Need explicit paid-provider authorization, durable provider/model cost ledger, reservations, actual/estimated/unknown distinctions and per-period controls across all execution paths. |
| Multimodal execution and artifacts | Partial | Dedicated text, image, audio, video and embedding interfaces exist. Need versioned generic typed envelopes, secure artifact store/references/hashes, format negotiation, conversions and handover. Custom format labels are metadata only. |
| Dashboard | Partial | Dynamic inventory, model lifecycle view, provider state, tasks, collaborations, workspaces and histories. Need live multi-project relationship graph and supported pause/resume/cancel/reassign/replace/resource/financial controls. |
| Security and approvals | Partial | API scopes, endpoint validation, isolated workspace runtimes, dependency approvals and audit histories. Need plugin trust model, credential vault, prompt-injection controls, artifact ACLs and further egress/budget acceptance. |
| Acceptance | Partial | Deterministic regression and synthetic heterogeneous team tests; prior local language demos remain separate evidence. Need deterministic general-purpose dependency/artifact/recovery/security/control acceptance and explicitly authorized live Ollama check when needed. |
| Documentation and recovery | Partial | Roadmap/setup plus this handover. Need complete API/adapter/security/backup docs and durable persisted completion/recovery history. |

## Current task and order

1. Persist broader user model-selection/privacy policies and confirmed teams with additive migrations only; financial policy history is already persisted.
2. Extend the verified text/plain artifact dispatch to other explicitly supported formats, schema validation, and multi-model handover without implicit binary conversion.
3. Add per-project/provider budgets, cross-process reservation coordination and dashboard reconciliation controls. Global policy, reservations, pricing, cost provenance and bounded dashboard summaries now exist. The central explicit paid-provider authorization gate is enforced on execution entry points and records decisions in execution history. The dashboard now exposes one-request consent separately from the persistent policy.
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
