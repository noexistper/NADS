# NADS Architecture

## Purpose

NADS is a local-first, model-independent and provider-independent management and orchestration platform. It discovers models through registered adapters, records provider-reported metadata separately from measured capability evidence, recommends compatible models, and dispatches authorized work through a central execution manager. Software development is one workflow among general model and artifact operations.

## Main components

- **API and dashboard:** FastAPI routes expose operator, read-only and protected operations. The dashboard presents registered inventory, lifecycle evidence, recommendations, jobs, provider connections and financial controls.
- **Provider adapters and registry:** `BaseProvider` defines normalized discovery, connectivity and execution contracts. Built-in and trusted custom adapters register through `ProviderManager`. Provider identity and model identity are open vocabulary; orchestration does not depend on a specific provider or model.
- **Selection and orchestration:** Capability evidence, task requirements, measured evaluation results, user/project policy, runtime availability and resource admission inform recommendations and role assignment. Dependency and artifact workflows persist their state for bounded resume and reassignment.
- **Execution and accounting:** `ProviderManager` is the common gate for authorization, rate/resource admission, financial reservations, usage/cost accounting, cancellation and execution history. External execution requires explicit approval; credentials remain in process environment variables and are not persisted in provider records.
- **Workspaces and runtimes:** Generated projects execute only through configured isolated Docker runtimes. Runtime images must be present locally when offline/preloaded execution is required. Trusted provider and external-agent callbacks use one-shot restricted workers with digest verification, bounded resources and default-deny network access.
- **Persistence:** SQLite stores model metadata, lifecycle/evaluation evidence, owner-scoped jobs, artifact references, audit events and financial reservations. Migrations are additive. Local database and workspace paths are configurable and are not committed.

## Security and operational boundaries

Protected API keys have admin, operator or read-only scope. Operator trust decisions bind to exact extension source digests and are checked again before callbacks. Worker isolation removes host mounts and inherited host environment, applies resource/time limits, and only permits endpoint-pinned egress when an exact active managed connection authorizes it. Resource and financial admission fail closed where required evidence is missing or limits are exhausted. Model acquisition, external paid calls and deployment require their applicable authorization and are never implied by configuring a credential.

Local inference uses adaptive context allocation and unload/reuse controls. The tested workstation profile preserved a 512 MiB VRAM reserve and bounded acceptance workers to 300 seconds. These controls do not establish that every model can complete a task within that deadline.

## Version 1.0 verification and limitations

The final deterministic regression record is **601 passed, 11 documented environment skips**. Docker isolation/runtime/egress and local runtime integration evidence are recorded in [PROJECT_PROGRESS.md](PROJECT_PROGRESS.md). The 11 skips are opt-in integration checks whose external prerequisites are not enabled in the regular suite; their individual test names and reasons are listed there.

By explicit release-scope revision, live AI-generated delivery across Python, JavaScript, TypeScript and Rust is deferred to a future release and remains **unverified**. The two tested local models did not complete all generated-project validation. Experiential Labs account/model reads returned 401, and the separate OpenAI prepaid balance could not be verified, so no hosted inference was made. Version 1.0 does not claim successful live four-language delivery. See the [project handover](PROJECT_HANDOVER.md) for the checkpoint state and the [development setup](DEVELOPMENT_SETUP.md) for installation and operator instructions.

## Documentation map

- [README](../README.md): project overview and quick start.
- [Development setup](DEVELOPMENT_SETUP.md): installation, environment configuration, operation and skip conditions.
- [Project progress](PROJECT_PROGRESS.md): acceptance evidence, weights, skips and deferred criterion.
- [Project handover](PROJECT_HANDOVER.md): release checkpoint and recovery information.
- [Development roadmap](DEVELOPMENT_ROADMAP.md): historical implementation milestones.
