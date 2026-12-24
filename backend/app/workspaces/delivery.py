import json
from typing import Any


def build_delivery_report(
    session: dict[str, Any],
    workspace: dict[str, Any],
    files: list[dict[str, Any]],
    architecture_plan: str | None,
) -> str:
    requirements = session.get("requirement_validation", [])
    tasks = session.get("tasks", [])
    paths = [item["path"] for item in files if item.get("readable_as_text")]
    sections = [
        f"# Delivery report: {workspace['name']}",
        "",
        f"- Workspace: `{workspace['workspace_id']}`",
        f"- Development session: `{session['session_id']}`",
        f"- Session state: **{session['status']}**",
        f"- Updated: {session['updated_at']}",
        "",
        "## Objective",
        "",
        session["objective"],
        "",
        "## Requirement validation",
        "",
    ]
    if requirements:
        for requirement in requirements:
            sections.extend([
                f"### {requirement['requirement_id']} — {requirement['status']}",
                "",
                requirement["text"],
                "",
                "Evidence:",
            ])
            for evidence in requirement.get("evidence", []):
                tested = ", ".join(f"`{path}`" for path in evidence.get("tested_paths", [])) or "No test paths recorded"
                repaired = ", ".join(f"`{path}`" for path in evidence.get("repaired_paths", [])) or "No source paths recorded"
                sections.append(
                    f"- Task `{evidence['task_id']}` / job `{evidence.get('job_id')}`: "
                    f"isolated tests **{evidence.get('test_status') or 'unverified'}**; "
                    f"tested {tested}; repaired {repaired}."
                )
                for proposal_id in evidence.get("proposal_ids", []):
                    sections.append(f"  - Applied proposal: `{proposal_id}`")
            if not requirement.get("evidence"):
                sections.append("- No validation evidence recorded.")
            sections.append("")
    else:
        sections.extend(["This session declared no mandatory requirements.", ""])

    sections.extend(["## Tasks", ""])
    for task in tasks:
        result = task.get("result") or {}
        test_status = result.get("status", "no execution evidence")
        sections.append(f"- **{task['task_id']} — {task['title']}**: {task['status']} ({test_status}).")
        if task.get("depends_on"):
            sections.append(f"  - Depends on: {', '.join(task['depends_on'])}")
    sections.extend(["", "## Architecture and implementation", ""])
    sections.append(architecture_plan.strip() if architecture_plan else "No saved architecture plan is available.")
    sections.extend(["", "## Test results", ""])
    for task in tasks:
        result = task.get("result") or {}
        initial = (result.get("initial_test") or {}).get("status")
        attempts = result.get("attempts") or []
        final = attempts[-1].get("status") if attempts else initial
        sections.append(
            f"- `{task['task_id']}`: **{final or 'not run'}**; "
            f"tested files: {', '.join(result.get('tested_paths', [])) or 'not recorded'}."
        )
    sections.extend(["", "## Installation and execution", ""])
    if "requirements.txt" in paths:
        sections.append("- Install Python dependencies: `python -m pip install -r requirements.txt`.")
    elif "pyproject.toml" in paths:
        sections.append("- Install the Python project: `python -m pip install .`.")
    else:
        sections.append("- No Python dependency manifest was found; follow the project README.")

    scripts = None
    package_file = next((item for item in files if item.get("path") == "package.json"), None)
    if package_file:
        try:
            scripts = json.loads(package_file["content"]).get("scripts", {})
        except (KeyError, TypeError, json.JSONDecodeError):
            scripts = None
    if isinstance(scripts, dict) and "start" in scripts:
        sections.append("- Start the JavaScript project: `npm run start`.")
    elif "main.py" in paths:
        sections.append("- Run the Python entry point: `python main.py`.")
    elif "app.py" in paths:
        sections.append("- Run the Python entry point: `python app.py`.")
    elif "src/main.py" in paths:
        sections.append("- Run the Python entry point: `python src/main.py`.")
    else:
        sections.append("- No standard entry point was detected; follow the project README.")
    sections.extend([
        "",
        "## Project files",
        "",
        *[f"- `{path}`" for path in paths],
        "",
        "## Known limitations and safety boundaries",
        "",
        "- Session tasks currently use isolated Python test-and-repair workflows and run one at a time.",
        "- Generated changes remain reviewable proposals until an operator applies them.",
        "- External package downloads require explicit operator approval and currently support pure-Python universal wheels.",
        "- Project export includes readable applied workspace files; NADS metadata and unapplied proposals are excluded.",
        "",
    ])
    return "\n".join(sections)

