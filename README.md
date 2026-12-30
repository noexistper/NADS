# NADS

NADS (NoExiOS Autonomous Development System) is a local-first, general-purpose AI model management and orchestration platform. It provides a dynamic model registry, provider adapters, capability-based recommendations, multi-model workflows, persistent jobs, workspace tools, resource monitoring, financial controls and a unified operator dashboard. Software development is one supported workflow.

## Current status

Version 1.0 completion remains **99.000%**; integrated Python, JavaScript, TypeScript and Rust delivery acceptance is the only weighted gate still open. The latest full regression passed **601 tests** with **11 documented environment skips**. Local inference has the authorized `qwen3.5:9b` and `qwen2.5-coder:7b-instruct-q4_K_M` installed. Their live heterogeneous run showed task-specific strengths, but neither model completed all generated-project requirements within the existing workflow. The platform records failed model/repair evidence, avoids reusing a model after all eligible local models failed the same task category, and splits oversized planner target lists before schema validation. See [PROJECT_PROGRESS.md](documentation/PROJECT_PROGRESS.md) for the fixed weighted checklist and current acceptance evidence.

## Run locally on Windows

Requirements are Python 3.10 or newer. Ollama is optional for local inference. Docker is optional for isolated workspace execution and must be configured with the preapproved runtime images before those features are used.

From the repository root in PowerShell, install the Python dependencies into a project virtual environment:

```powershell
py -3 -m venv backend/venv
./backend/venv/Scripts/python.exe -m pip install -r backend/requirements.txt
```

Configure at least one NADS bearer key in the process environment before using protected APIs. `NADS_API_KEY` grants admin access, `NADS_OPERATOR_API_KEY` grants operator access, and `NADS_READONLY_API_KEY` grants read-only access. Keep credentials in an operating-system or deployment secret store; do not commit them or put them in source files. Cloud provider keys are optional and are read from process environment variables documented in [DEVELOPMENT_SETUP.md](documentation/DEVELOPMENT_SETUP.md). No paid provider execution is authorized by merely configuring a credential.

Start the service bound to loopback:

```powershell
./backend/venv/Scripts/python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Open the dashboard at <http://127.0.0.1:8000/dashboard>. The API documentation is at <http://127.0.0.1:8000/docs>; health is available at <http://127.0.0.1:8000/health>. Protected APIs require a bearer key. Keep the service bound to `127.0.0.1` unless a separate deployment review authorizes another topology.

## Run tests

```powershell
./backend/venv/Scripts/python.exe -m pytest
```

The default suite uses mocked provider responses and does not require paid API calls. Docker/Ollama integration tests that need explicit runtime configuration are skipped unless their documented opt-in is enabled. Review the skip reasons and [DEVELOPMENT_SETUP.md](documentation/DEVELOPMENT_SETUP.md) before running live checks.

## Data and isolation

By default, the SQLite database is stored at `backend/nads.db` and generated workspaces at `backend/workspaces`. Set `NADS_DATABASE_PATH` and `NADS_WORKSPACE_ROOT` before startup to use separate locations for a development or acceptance run; changing either path does not migrate existing data. Back up the active database before upgrades or schema maintenance. Generated workspace code must only run through the isolated Docker execution path; do not run it directly on the host. Dependency downloads, external provider calls, model downloads and deployment remain subject to the documented approval and authorization controls.

## Documentation

- [Development and operator setup](documentation/DEVELOPMENT_SETUP.md)
- [Weighted project progress](documentation/PROJECT_PROGRESS.md)
- [Development roadmap](documentation/DEVELOPMENT_ROADMAP.md)
- [Project handover and recovery state](documentation/PROJECT_HANDOVER.md)
