import json
import re
import tomllib
from typing import Any
from urllib.parse import urlsplit

from app.workspaces.service import WorkspaceNotFoundError, WorkspaceService
from app.workspaces.runtime_registry import RuntimeRegistry


MAX_DEPENDENCIES = 100
DEPENDENCY_LINE = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]{0,99})=="
    r"(?P<version>[A-Za-z0-9][A-Za-z0-9.!+_-]{0,127})$"
)
NAME_NORMALIZER = re.compile(r"[-_.]+")
FRAMEWORKS = {
    "django": "Django",
    "fastapi": "FastAPI",
    "flask": "Flask",
    "react": "React",
    "next": "Next.js",
    "express": "Express",
    "axum": "Axum",
    "fiber": "Fiber",
}


def _safe_package_host(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").casefold()
        if parsed.scheme == "https" and host == "registry.npmjs.org" and parsed.port in {None, 443}:
            return host
    except ValueError:
        pass
    return "unapproved"


class DependencyManager:
    """Inspect declared dependencies without downloading or installing packages."""

    def inspect(self, service: WorkspaceService, workspace_id: str) -> dict[str, Any]:
        file_paths = {item["path"] for item in service.list_files(workspace_id)}
        languages = []
        if any(path.endswith(".py") for path in file_paths) or file_paths.intersection(
            {"requirements.txt", "pyproject.toml"}
        ):
            languages.append("python")
        if file_paths.intersection({"package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"}) or any(
            path.casefold().endswith((".js", ".mjs", ".cjs")) for path in file_paths
        ):
            languages.append("javascript")
        if any(path.casefold().endswith((".ts", ".mts", ".cts")) for path in file_paths):
            languages.append("typescript")
        if "Cargo.toml" in file_paths or any(path.casefold().endswith(".rs") for path in file_paths):
            languages.append("rust")
        if "go.mod" in file_paths:
            languages.append("go")

        dependencies = []
        manifests = []
        lockfiles = []
        ecosystem_dependencies = []
        detected_frameworks = set()
        if "requirements.txt" in file_paths:
            manifests.append("requirements.txt")
            dependencies.extend(self.parse_requirements(
                service.read_file(workspace_id, "requirements.txt")["content"].splitlines()
            ))
        if "pyproject.toml" in file_paths:
            manifests.append("pyproject.toml")
            project = tomllib.loads(service.read_file(workspace_id, "pyproject.toml")["content"])
            declared = project.get("project", {}).get("dependencies", [])
            if not isinstance(declared, list) or any(not isinstance(item, str) for item in declared):
                raise ValueError("pyproject.toml project.dependencies must be a list of pinned requirements.")
            dependencies.extend(self.parse_requirements(declared))
        if "package.json" in file_paths:
            manifests.append("package.json")
            package = json.loads(service.read_file(workspace_id, "package.json")["content"])
            if not isinstance(package, dict):
                raise ValueError("package.json must contain a JSON object.")
            for section in ("dependencies", "devDependencies"):
                values = package.get(section, {})
                if not isinstance(values, dict) or any(not isinstance(item, str) for item in values.values()):
                    raise ValueError(f"package.json {section} must be a package-to-version map.")
                normalized_names = {NAME_NORMALIZER.sub("-", name).casefold() for name in values}
                detected_frameworks.update(
                    FRAMEWORKS[name] for name in normalized_names if name in FRAMEWORKS
                )
                ecosystem_dependencies.extend({
                    "language": "javascript", "name": name, "version_spec": version,
                    "exact": bool(re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?", version)),
                    "section": section,
                } for name, version in values.items())
        js_lock = next((path for path in ("npm-shrinkwrap.json", "package-lock.json") if path in file_paths), None)
        if js_lock:
            lockfiles.append(js_lock)
            parsed_lock = json.loads(service.read_file(workspace_id, js_lock)["content"])
            if not isinstance(parsed_lock, dict) or not isinstance(parsed_lock.get("lockfileVersion"), int):
                raise ValueError(f"{js_lock} must be a valid npm lockfile.")
            packages = parsed_lock.get("packages", {})
            if not isinstance(packages, dict) or len(packages) > 5000:
                raise ValueError(f"{js_lock} contains an unsupported package inventory.")
            for key, item in packages.items():
                if not key or not isinstance(item, dict) or not isinstance(item.get("version"), str):
                    continue
                name = item.get("name") or key.rsplit("node_modules/", 1)[-1]
                if not isinstance(name, str) or len(name) > 214:
                    raise ValueError(f"{js_lock} contains an invalid package name.")
                ecosystem_dependencies.append({
                    "language": "javascript", "name": name, "version_spec": item["version"],
                    "exact": True, "lockfile": js_lock,
                    "integrity_present": isinstance(item.get("integrity"), str),
                    "resolved_host": _safe_package_host(item.get("resolved")),
                })
        if "yarn.lock" in file_paths:
            lockfiles.append("yarn.lock")
        if "pnpm-lock.yaml" in file_paths:
            lockfiles.append("pnpm-lock.yaml")
        if "Cargo.toml" in file_paths:
            manifests.append("Cargo.toml")
            manifest = tomllib.loads(service.read_file(workspace_id, "Cargo.toml")["content"])
            for section in ("dependencies", "dev-dependencies", "build-dependencies"):
                values = manifest.get(section, {})
                if not isinstance(values, dict):
                    raise ValueError(f"Cargo.toml {section} must be a dependency map.")
                for name, value in values.items():
                    spec = value if isinstance(value, str) else value.get("version") if isinstance(value, dict) else None
                    ecosystem_dependencies.append({
                        "language": "rust", "name": str(name), "version_spec": spec,
                        "exact": isinstance(spec, str) and spec.startswith("="),
                        "external_source": bool(isinstance(value, dict) and (value.get("git") or value.get("registry"))),
                    })
        if "Cargo.lock" in file_paths:
            lockfiles.append("Cargo.lock")
            lock = tomllib.loads(service.read_file(workspace_id, "Cargo.lock")["content"])
            packages = lock.get("package", [])
            if not isinstance(packages, list) or len(packages) > 5000:
                raise ValueError("Cargo.lock contains an unsupported package inventory.")
            for item in packages:
                if isinstance(item, dict):
                    ecosystem_dependencies.append({
                        "language": "rust", "name": item.get("name"), "version_spec": item.get("version"),
                        "exact": True, "lockfile": "Cargo.lock",
                        "integrity_present": isinstance(item.get("checksum"), str),
                        "source_present": isinstance(item.get("source"), str),
                        "external_source": bool(
                            item.get("source") and not str(item["source"]).startswith(
                                "registry+https://github.com/rust-lang/crates.io-index"
                            )
                        ),
                    })
        dependencies = self._deduplicate(dependencies)
        names = {item["normalized_name"] for item in dependencies}
        frameworks = sorted(
            detected_frameworks | {FRAMEWORKS[name] for name in names if name in FRAMEWORKS}
        )
        runtime_images = {}
        registry = RuntimeRegistry()
        for language in ("python", "javascript", "typescript", "rust"):
            try:
                registry.resolve(language)
                runtime_images[language] = True
            except (ValueError, RuntimeError):
                runtime_images[language] = False
        reproducibility_by_language = {}
        if "python" in languages:
            reproducibility_by_language["python"] = (
                bool(set(manifests) & {"requirements.txt", "pyproject.toml"})
                and all(item["pinned"] for item in dependencies)
            )
        if set(languages) & {"javascript", "typescript"}:
            npm_packages = [item for item in ecosystem_dependencies if item.get("language") == "javascript"
                            and item.get("lockfile")]
            reproducibility_by_language["javascript"] = (
                js_lock is not None and all(
                    item.get("integrity_present") and item.get("resolved_host") == "registry.npmjs.org"
                    for item in npm_packages
                )
            )
        if "rust" in languages:
            rust_packages = [item for item in ecosystem_dependencies if item.get("language") == "rust"
                             and item.get("lockfile") == "Cargo.lock"]
            reproducibility_by_language["rust"] = (
                "Cargo.lock" in lockfiles and all(
                    not item.get("external_source")
                    and (not item.get("source_present") or item.get("integrity_present"))
                    for item in rust_packages
                )
            )
        return {
            "workspace_id": workspace_id,
            "languages": languages,
            "frameworks": frameworks,
            "manifests": manifests,
            "lockfiles": lockfiles,
            "dependencies": dependencies,
            "ecosystem_dependencies": ecosystem_dependencies[:5000],
            "runtime_images_configured": runtime_images,
            "reproducibility_by_language": reproducibility_by_language,
            "reproducible": bool(reproducibility_by_language) and all(reproducibility_by_language.values()),
            "dependency_workflows": {
                "python": "approval_gated_wheels" if "python" in languages else "not_detected",
                "javascript": "inspection_only" if set(languages) & {"javascript", "typescript"} else "not_detected",
                "rust": "inspection_only" if "rust" in languages else "not_detected",
            },
            "supported_dependency_workflow": "python_approval_gated_wheels" if "python" in languages else "inspection_only",
            "external_downloads_enabled": False,
        }

    def parse_requirements(self, lines: list[str]) -> list[dict[str, Any]]:
        dependencies = []
        for line_number, raw in enumerate(lines, start=1):
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            match = DEPENDENCY_LINE.fullmatch(line)
            if not match:
                raise ValueError(
                    f"Dependency line {line_number} must use a plain exact pin such as package==1.2.3. "
                    "URLs, ranges, extras, and environment markers are not supported."
                )
            name = match.group("name")
            dependencies.append({
                "name": name,
                "normalized_name": NAME_NORMALIZER.sub("-", name).casefold(),
                "version": match.group("version"),
                "pinned": True,
            })
            if len(dependencies) > MAX_DEPENDENCIES:
                raise ValueError("A workspace may declare at most 100 dependencies.")
        return self._deduplicate(dependencies)

    def generate_requirements(self, dependencies: list[dict[str, str]]) -> str:
        normalized = self.parse_requirements([
            f"{item.get('name', '')}=={item.get('version', '')}"
            for item in dependencies
        ])
        return "".join(f"{item['name']}=={item['version']}\n" for item in normalized)

    @staticmethod
    def _deduplicate(dependencies: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_name = {}
        for dependency in dependencies:
            previous = by_name.get(dependency["normalized_name"])
            if previous and previous["version"] != dependency["version"]:
                raise ValueError(
                    f"Conflicting exact pins for dependency {dependency['normalized_name']}."
                )
            by_name[dependency["normalized_name"]] = dependency
        return sorted(by_name.values(), key=lambda item: item["normalized_name"])


dependency_manager = DependencyManager()
