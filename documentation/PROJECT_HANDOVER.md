# NADS Project Handover

Updated: 2026-12-24

## Verified checkpoint

- Branch: `main`
- Latest source checkpoint before this handover update: `24b67e1` (open-vocabulary registry milestone); newer lifecycle work is being prepared for a tested local commit.
- Regression after lifecycle implementation: 311 passed, 10 expected skips.
- Targeted lifecycle, provider manager, provider adapter, custom endpoint, and dashboard tests: 36 passed.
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

1. Commit the verified lifecycle snapshot milestone after reviewing the final diff and keeping tests green.
2. Add safe adapter capability contracts for authentication, connectivity scope, supported operations, streaming/cancellation and usage/pricing metadata; preserve compatibility with existing adapters.
3. Persist model lifecycle observations and evaluation snapshots using additive schema changes only. Preserve existing database rows and provide read-only migration tests.
4. Implement persisted user selection policies and a recommendation/confirmation flow. Enforce local/cloud, privacy and spend authorization before dispatch.
5. Define generic versioned input/output and artifact references, then negotiate adapter compatibility before scheduling heterogeneous tasks.
6. Extend persistent general-purpose task dependency orchestration and real dashboard controls.
7. Complete resource/rate-limit and provider-independent financial accounting.
8. Run deterministic platform acceptance; then run only authorized local integration checks. Do not retry exhausted Qwen coding sessions.

## Safety and external blockers

- Never inspect `.env` contents or return credential material. Authentication APIs return state only.
- Do not make paid provider calls or download models/images/packages without explicit authorization.
- Do not auto-load untrusted plugins. Any future plugin discovery must use an explicit trust/allowlist boundary.
- Do not execute generated content on the host; retain isolated runtime and approval rules.
- Keep services loopback-bound and local inference concurrency at one.
- Live cloud usage, extra package/image acquisition, deployment and destructive data operations require authorization.
- No blocker prevents deterministic implementation and tests at this checkpoint.
