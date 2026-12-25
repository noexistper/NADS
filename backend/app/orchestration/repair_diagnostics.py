"""Bounded, language-aware analysis of isolated compiler and test output."""

import hashlib
import posixpath
import re


_LOCATION = re.compile(
    r"(?P<path>(?:[A-Za-z]:)?[^\s():]+\.(?:py|js|ts|tsx|rs)):(?P<line>\d+)(?::(?P<column>\d+))?"
)
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_DURATION = re.compile(r"\b\d+(?:\.\d+)?\s*ms\b", re.IGNORECASE)
_MISSING_TS_MODULE = re.compile(
    r"Cannot find module ['\"](?P<module>[^'\"]+\.js)['\"] imported from ['\"]?(?P<importer>[^'\"\s]+\.test\.ts)['\"]?",
    re.IGNORECASE,
)
_MISSING_TS_MODULE_URL = re.compile(
    r"url:\s*['\"]file://(?:<workspace>/|/scratch/project/)?(?P<module>[^'\"\s]+\.js)['\"]",
    re.IGNORECASE,
)
_TS_TEST_MARKER = re.compile(
    r"(?m)^test at (?P<importer>(?:<workspace>/)?[^\s:]+\.test\.ts):\d+:\d+\s*$",
    re.IGNORECASE,
)
_RELATIVE_JS_IMPORT = re.compile(r"(?P<quote>['\"])(?P<specifier>\.\.?/[^'\"]+\.js)(?P=quote)")
_FILE_URL_TO_PATH_FAILURE = re.compile(
    r"\b(?:TypeError:\s*fileURLToPath is not a function|ReferenceError:\s*fileURLToPath is not defined)\b",
)
_FILE_URL_TO_PATH_IMPORT = re.compile(
    r"(?m)^\s*import\s+fileURLToPath\s+from\s+['\"](?:node:)?url['\"]\s*;?\s*$",
)
_ENOENT_SOURCE_LOCATION = re.compile(
    r"\((?:file://)?(?:<workspace>/|/scratch/project/)?(?P<path>[^\s():]+\.ts):(?P<line>\d+):\d+\)",
)


def deterministic_typescript_import_repair(
    language: str,
    diagnostic: str,
    test_contents: dict[str, str],
    source_paths: list[str],
) -> dict[str, str]:
    """Return reviewable TS test edits for an observed missing-JS/source-TS import.

    Node's native TypeScript stripping executes the source tree and requires
    source imports to resolve to ``.ts`` files. This narrow repair only applies
    when the runtime reported that exact missing ``.js`` module, the importer is
    an allowed test file, and its matching ``.ts`` source is in the execution
    snapshot. Callers must still submit the result as a normal approval-gated
    workspace proposal.
    """
    if str(language or "").casefold() != "typescript" or "ERR_MODULE_NOT_FOUND" not in str(diagnostic):
        return {}
    evidence = str(diagnostic)
    match = _MISSING_TS_MODULE.search(evidence)
    module_value = match.group("module") if match else None
    importer_value = match.group("importer") if match else None
    if not match and "ERR_MODULE_NOT_FOUND" in evidence:
        module_match = _MISSING_TS_MODULE_URL.search(evidence)
        importer_match = _TS_TEST_MARKER.search(evidence)
        if module_match and importer_match:
            module_value = module_match.group("module")
            importer_value = importer_match.group("importer")
    if not module_value or not importer_value:
        return {}

    def normalize(value: str) -> str:
        cleaned = value.replace("\\", "/")
        marker = "/scratch/project/"
        index = cleaned.casefold().find(marker)
        if index >= 0:
            cleaned = cleaned[index + len(marker):]
        return posixpath.normpath(cleaned).lstrip("./")

    missing_module = normalize(module_value)
    importer_path = normalize(importer_value)
    allowed_tests = {normalize(path): path for path in test_contents}
    allowed_sources = {normalize(path) for path in source_paths}
    selected_test = next(
        ((normalized, path) for normalized, path in allowed_tests.items()
         if importer_path == normalized or importer_path.endswith("/" + normalized)),
        None,
    )
    if selected_test is None:
        return {}
    selected_normalized, selected_path = selected_test
    patched = test_contents[selected_path]
    changed = False
    for import_match in list(_RELATIVE_JS_IMPORT.finditer(patched)):
        resolved_js = posixpath.normpath(posixpath.join(
            posixpath.dirname(selected_normalized), import_match.group("specifier"),
        )).lstrip("./")
        resolved_ts = re.sub(r"\.js$", ".ts", resolved_js, flags=re.IGNORECASE)
        reported_match = missing_module == resolved_js or missing_module.endswith("/" + resolved_js)
        source_match = resolved_ts in allowed_sources or any(
            source.endswith("/" + resolved_ts) for source in allowed_sources
        )
        if reported_match and source_match:
            start, end = import_match.span("specifier")
            patched = patched[:start] + import_match.group("specifier")[:-3] + ".ts" + patched[end:]
            changed = True
    return {selected_path: patched} if changed and patched != test_contents[selected_path] else {}


def deterministic_node_builtin_import_repair(
    language: str,
    diagnostic: str,
    file_contents: dict[str, str],
) -> dict[str, str]:
    """Repair an evidenced Node URL named import while retaining proposal review."""
    if (str(language or "").casefold() != "typescript"
            or not _FILE_URL_TO_PATH_FAILURE.search(str(diagnostic))):
        return {}
    for path, content in file_contents.items():
        corrected, count = _FILE_URL_TO_PATH_IMPORT.subn(
            "import { fileURLToPath } from 'node:url';", content, count=1,
        )
        if not count and not re.search(r"\bimport\s*\{[^}]*\bfileURLToPath\b[^}]*\}\s*from\s*['\"](?:node:)?url['\"]", content):
            corrected = "import { fileURLToPath } from 'node:url';\n" + content
            count = 1
        if count and corrected != content:
            return {path: corrected}
    return {}


def deterministic_missing_parent_directory_repair(
    language: str,
    diagnostic: str,
    source_contents: dict[str, str],
) -> dict[str, str]:
    """Propose parent creation for a source-located synchronous ENOENT write."""
    text = str(diagnostic)
    if (str(language or "").casefold() != "typescript"
            or "ENOENT" not in text or "no such file or directory" not in text.casefold()):
        return {}
    location = _ENOENT_SOURCE_LOCATION.search(text)
    if location is None:
        return {}

    def normalize(value: str) -> str:
        cleaned = value.replace("\\", "/")
        marker = "/scratch/project/"
        index = cleaned.casefold().find(marker)
        if index >= 0:
            cleaned = cleaned[index + len(marker):]
        return posixpath.normpath(cleaned).lstrip("./")

    reported_path = normalize(location.group("path"))
    selected = next(((path, content) for path, content in source_contents.items()
                     if normalize(path) == reported_path or reported_path.endswith("/" + normalize(path))), None)
    if selected is None:
        return {}
    path, content = selected
    lines = content.splitlines(keepends=True)
    line_index = int(location.group("line")) - 1
    if line_index < 0 or line_index >= len(lines):
        return {}
    write = re.search(
        r"^(?P<indent>\s*)(?P<receiver>[A-Za-z_$][\w$]*)\.writeFileSync\(\s*(?P<target>[^,()]+)\s*,",
        lines[line_index],
    )
    if write is None or re.search(r"\bmkdirSync\s*\(", content):
        return {}
    receiver = write.group("receiver")
    target = write.group("target").strip()
    fs_import = re.search(
        rf"import\s+(?:(?:\*\s+as\s+)?{re.escape(receiver)}\b|{re.escape(receiver)}\s*,[^;]*?)\s+from\s*['\"](?:node:)?fs['\"]"
        rf"|(?:const|let|var)\s+{re.escape(receiver)}\s*=\s*require\(['\"](?:node:)?fs['\"]\)",
        content,
    )
    if fs_import is None:
        return {}
    path_namespace = re.search(r"\b([A-Za-z_$][\w$]*)\.dirname\s*\(", content)
    if path_namespace is None:
        path_namespace = re.search(
            r"import\s+([A-Za-z_$][\w$]*)\s+from\s*['\"](?:node:)?path['\"]", content,
        )
    if path_namespace is None:
        return {}
    indent = write.group("indent")
    insertion = f"{indent}{receiver}.mkdirSync({path_namespace.group(1)}.dirname({target}), {{ recursive: true }});\n"
    updated = "".join(lines[:line_index] + [insertion] + lines[line_index:])
    return {path: updated} if updated != content else {}


def analyze_failure(language: str, output: str, allowed_paths: list[str] | None = None) -> dict:
    """Return a stable fingerprint and small actionable summary without executing output."""
    runtime = str(language or "python").casefold()
    text = _ANSI.sub("", str(output or ""))
    text = text.replace("\\", "/")
    text = _DURATION.sub("<duration>", text)
    text = re.sub(r"(?i)(?:[a-z]:)?/?scratch/project", "<workspace>", text)
    text = re.sub(r"(?i)(?:[a-z]:)?/?tmp/[^\s:)]+", "<temporary>", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    error_lines = []
    for line in lines:
        if re.search(r"\b(?:error(?:\[E\d+\])?:|SyntaxError:|TypeError:|ReferenceError:|AssertionError(?:\s+\[[^\]]+\])?:|ERR_[A-Z_]+|panic(?:\[\w+\])?:)", line, re.IGNORECASE):
            error_lines.append(line)
        elif re.search(r"\b(?:FAILED|failures?:|cannot find|not found in|does not provide|unexpected token)\b", line, re.IGNORECASE):
            error_lines.append(line)
    salient = error_lines[:12] or lines[-12:]

    folded = "\n".join(salient).casefold()
    if "syntaxerror" in folded or "unexpected token" in folded or "cannot parse" in folded:
        category = "syntax"
    elif "err_module_not_found" in folded or "unresolved import" in folded or "does not provide an export" in folded:
        category = "import_or_export"
    elif "error[e" in folded or "cannot find" in folded or "not found in" in folded or "type mismatch" in folded:
        category = "compile_or_type"
    elif "referenceerror" in folded or "typeerror" in folded or "panic" in folded or "traceback" in folded:
        category = "runtime"
    elif ("assertionerror" in folded or "err_assertion" in folded or "assertion failed" in folded
          or "input did not match the regular expression" in folded or "test failed" in folded):
        category = "assertion"
    else:
        category = "unknown"

    allow = {str(path).casefold(): str(path) for path in (allowed_paths or [])}
    locations = []
    folded_text = text.casefold()
    for key, path in allow.items():
        if key in folded_text:
            locations.append({"path": path, "line": None, "column": None})
    for match in _LOCATION.finditer(text):
        candidate = match.group("path").lstrip("./")
        candidate = candidate.replace("<workspace>/", "")
        folded_candidate = candidate.casefold()
        selected = next((path for key, path in allow.items() if folded_candidate.endswith(key)), None)
        if selected and not any(item["path"] == selected and item["line"] == int(match.group("line")) for item in locations):
            locations.append({"path": selected, "line": int(match.group("line")),
                              "column": int(match.group("column")) if match.group("column") else None})
        if len(locations) >= 12:
            break
    located_paths = {item["path"] for item in locations if item["line"] is not None}
    locations = [item for item in locations if item["line"] is not None or item["path"] not in located_paths]

    failed_tests = []
    if runtime in {"javascript", "typescript"}:
        markers = list(re.finditer(
            r"(?m)^test at (?P<path>.+?):(?P<line>\d+):(?P<column>\d+)\s*$", text,
        ))
        for index, marker in enumerate(markers[:8]):
            candidate = marker.group("path").replace("<workspace>/", "").lstrip("./")
            selected_path = next(
                (path for key, path in allow.items() if candidate.casefold().endswith(key)), None,
            )
            if selected_path is None:
                continue
            end = markers[index + 1].start() if index + 1 < len(markers) else len(text)
            detail = text[marker.end():end]
            name = re.search(
                r"(?m)^\s*✖\s*(.+?)(?:\s+\((?:[\d.]+\s*ms|<duration>)\))?\s*$", detail,
            )
            actual = re.search(r"(?m)^\s*actual:\s*(.+?),?\s*$", detail)
            expected = re.search(r"(?m)^\s*expected:\s*(.+?),?\s*$", detail)
            failed_tests.append({
                "path": selected_path,
                "line": int(marker.group("line")),
                "column": int(marker.group("column")),
                "test_name": name.group(1).strip()[:180] if name else None,
                "actual": actual.group(1).strip()[:160] if actual else None,
                "expected": expected.group(1).strip()[:160] if expected else None,
            })

    stable = f"{runtime}\n{category}\n" + "\n".join(salient)
    fingerprint = hashlib.sha256(stable.encode("utf-8", errors="replace")).hexdigest()
    return {
        "language": runtime,
        "category": category,
        "fingerprint": fingerprint,
        "summary": "\n".join(salient)[:1400],
        "locations": locations,
        "failed_tests": failed_tests,
        "output_excerpt": text[-1800:],
        "output_truncated": len(text) > 1800,
    }


def choose_repair_strategy(history: list[dict], failure: dict) -> str:
    """Alternate bounded strategies when a fingerprint repeats or a prior proposal was ineffective."""
    previous = [item for item in history if isinstance(item, dict)]
    repeated = any(item.get("failure_fingerprint") == failure.get("fingerprint") for item in previous)
    ineffective = any(item.get("repair_outcome") in {"unchanged", "failed"} for item in previous)
    if repeated or ineffective:
        return "trace_contract_and_all_callers"
    if failure.get("category") in {"syntax", "import_or_export", "compile_or_type"}:
        return "repair_first_compiler_location"
    return "minimal_behavior_preserving_patch"


def select_repair_paths(source_paths: list[str], test_paths: list[str], failure: dict) -> list[str]:
    """Prefer the compiler-reported test file for syntax/type defects in generated tests."""
    if failure.get("category") in {"syntax", "import_or_export", "compile_or_type"}:
        mentioned = [item["path"] for item in failure.get("locations", []) if item.get("path") in test_paths]
        if mentioned:
            return list(dict.fromkeys(mentioned))[:2]
    # Keep implementation as the proposal target for behavior and compiler errors.
    # Test paths remain available as read-only diagnosis context.
    return list(dict.fromkeys(source_paths))[:6]
