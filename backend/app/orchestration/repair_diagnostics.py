"""Bounded, language-aware analysis of isolated compiler and test output."""

import hashlib
import re


_LOCATION = re.compile(
    r"(?P<path>(?:[A-Za-z]:)?[^\s():]+\.(?:py|js|ts|tsx|rs)):(?P<line>\d+)(?::(?P<column>\d+))?"
)
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_DURATION = re.compile(r"\b\d+(?:\.\d+)?\s*ms\b", re.IGNORECASE)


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
