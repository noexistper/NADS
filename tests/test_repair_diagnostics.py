from app.orchestration.repair_diagnostics import (
    analyze_failure,
    choose_repair_strategy,
    deterministic_missing_parent_directory_repair,
    deterministic_node_builtin_import_repair,
    deterministic_typescript_import_repair,
    select_repair_paths,
)


def test_rust_diagnostics_extract_compiler_location_and_stable_fingerprint():
    output = "error[E0422]: cannot find struct `Task` in this scope\n  --> tests/test_tasks.rs:78:24\n"
    first = analyze_failure("rust", output, ["src/main.rs", "tests/test_tasks.rs"])
    second = analyze_failure("rust", output.replace("/scratch/project/", ""),
                             ["src/main.rs", "tests/test_tasks.rs"])
    assert first["category"] == "compile_or_type"
    assert first["locations"] == [{"path": "tests/test_tasks.rs", "line": 78, "column": 24}]
    assert first["fingerprint"] == second["fingerprint"]


def test_typescript_module_failure_is_scoped_to_test_scaffold():
    diagnostic = analyze_failure(
        "typescript",
        "Error [ERR_MODULE_NOT_FOUND]: Cannot find module '../src/tasks.js' imported from /scratch/project/tests/tasks.test.ts",
        ["src/tasks.ts", "tests/tasks.test.ts"],
    )
    assert diagnostic["category"] == "import_or_export"
    assert diagnostic["locations"][0]["path"] == "tests/tasks.test.ts"
    assert select_repair_paths(["src/tasks.ts"], ["tests/tasks.test.ts"], diagnostic) == ["tests/tasks.test.ts"]


def test_typescript_native_strip_import_repair_only_changes_evidenced_source_extension():
    diagnostic = (
        "Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/scratch/project/src/tasks.js' "
        "imported from /scratch/project/tests/tasks.test.ts"
    )
    test_path = "tests/tasks.test.ts"
    source = (
        "import { test } from 'node:test';\n"
        "import { createTask } from '../src/tasks.js';\n"
        "test('rejects blank title', () => { /* assertion */ });\n"
    )
    repaired = deterministic_typescript_import_repair(
        "typescript", diagnostic, {test_path: source}, ["src/tasks.ts"],
    )
    assert repaired == {test_path: source.replace("../src/tasks.js", "../src/tasks.ts")}
    assert "rejects blank title" in repaired[test_path]


def test_typescript_native_strip_import_repair_fails_closed_without_exact_evidence():
    test_path = "tests/tasks.test.ts"
    source = "import { createTask } from '../src/tasks.js';\n"
    assert deterministic_typescript_import_repair(
        "javascript", "ERR_MODULE_NOT_FOUND: missing module", {test_path: source}, ["src/tasks.ts"],
    ) == {}
    assert deterministic_typescript_import_repair(
        "typescript",
        "Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/scratch/project/src/tasks.js' "
        "imported from /scratch/project/tests/tasks.test.ts",
        {test_path: source}, ["src/other.ts"],
    ) == {}
    assert deterministic_typescript_import_repair(
        "typescript",
        "Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/scratch/project/src/tasks.js' "
        "imported from /scratch/project/tests/tasks.test.ts",
        {"tests/other.test.ts": source}, ["src/tasks.ts"],
    ) == {}


def test_typescript_native_strip_import_repair_accepts_node_error_summary_with_stack_url():
    diagnostic = (
        "Error [ERR_MODULE_NOT_FOUND]\n"
        "  url: 'file://<workspace>/src/tasks.js'\n"
        "test at tests/tasks.test.ts:1:1\n"
    )
    source = "import { createTask } from '../src/tasks.js';\n"
    assert deterministic_typescript_import_repair(
        "typescript", diagnostic, {"tests/tasks.test.ts": source}, ["src/tasks.ts"],
    ) == {"tests/tasks.test.ts": "import { createTask } from '../src/tasks.ts';\n"}


def test_typescript_node_named_builtin_import_repair_requires_matching_runtime_error():
    path = "src/tasks.ts"
    source = "import fileURLToPath from 'url';\nconst filename = fileURLToPath(import.meta.url);\n"
    assert deterministic_node_builtin_import_repair(
        "typescript", "TypeError: fileURLToPath is not a function", {path: source},
    ) == {path: "import { fileURLToPath } from 'node:url';\nconst filename = fileURLToPath(import.meta.url);\n"}
    assert deterministic_node_builtin_import_repair(
        "typescript", "TypeError: other is not a function", {path: source},
    ) == {}
    assert deterministic_node_builtin_import_repair(
        "javascript", "TypeError: fileURLToPath is not a function", {path: source},
    ) == {}
    assert deterministic_node_builtin_import_repair(
        "typescript", "ReferenceError: fileURLToPath is not defined",
        {path: "const filename = fileURLToPath(import.meta.url);\n"},
    ) == {path: "import { fileURLToPath } from 'node:url';\nconst filename = fileURLToPath(import.meta.url);\n"}


def test_typescript_enoent_repair_adds_parent_creation_at_reported_write_location():
    path = "src/tasks.ts"
    source = (
        "import fs from 'fs';\nimport path from 'path';\n"
        "export function save(file: string) {\n"
        "  fs.writeFileSync(file, '{}');\n}\n"
    )
    diagnostic = (
        "Error: ENOENT: no such file or directory, open '/scratch/project/data/tasks.json'\n"
        "    at TinyTasks.save (file:///scratch/project/src/tasks.ts:4:6)\n"
    )
    assert deterministic_missing_parent_directory_repair(
        "typescript", diagnostic, {path: source},
    ) == {path: (
        "import fs from 'fs';\nimport path from 'path';\n"
        "export function save(file: string) {\n"
        "  fs.mkdirSync(path.dirname(file), { recursive: true });\n"
        "  fs.writeFileSync(file, '{}');\n}\n"
    )}
    assert deterministic_missing_parent_directory_repair(
        "typescript", "ENOENT: no such file or directory", {path: source},
    ) == {}


def test_compiler_error_reported_in_generated_test_targets_test_file():
    diagnostic = analyze_failure(
        "rust", "error[E0422]: cannot find struct `Task` in this scope\n  --> tests/test_tasks.rs:78:24",
        ["src/main.rs", "tests/test_tasks.rs"],
    )
    assert diagnostic["category"] == "compile_or_type"
    assert select_repair_paths(["src/main.rs"], ["tests/test_tasks.rs"], diagnostic) == ["tests/test_tasks.rs"]


def test_javascript_assertion_failure_stays_on_implementation():
    diagnostic = analyze_failure(
        "javascript", "AssertionError: title validation expected a trimmed non-empty title",
        ["src/tasks.js", "tests/tasks.test.js"],
    )
    assert diagnostic["category"] == "assertion"
    assert select_repair_paths(["src/tasks.js"], ["tests/tasks.test.js"], diagnostic) == ["src/tasks.js"]


def test_repair_strategy_changes_after_repeat_or_ineffective_attempt():
    failure = analyze_failure("rust", "error[E0422]: missing Task", ["src/main.rs"])
    assert choose_repair_strategy([], failure) == "repair_first_compiler_location"
    history = [{"failure_fingerprint": failure["fingerprint"], "repair_outcome": "unchanged"}]
    assert choose_repair_strategy(history, failure) == "trace_contract_and_all_callers"


def test_failed_multilanguage_acceptance_diagnostics_remain_distinguishable():
    # Sanitized compiler/runtime signatures observed in temporary acceptance sessions.
    javascript = analyze_failure(
        "javascript",
        "TypeError: this.isValidTitle is not a function\n    at TinyTasks.create (/scratch/project/src/tiny-tasks.js:60:15)",
        ["src/tiny-tasks.js", "tests/test-validation.test.js"],
    )
    typescript = analyze_failure(
        "typescript",
        "Error [ERR_MODULE_NOT_FOUND]: Cannot find module 'file:///scratch/project/src/tiny-tasks.js'\n"
        "test at tests/tiny-tasks.test.ts:1:1",
        ["src/tiny-tasks.ts", "tests/tiny-tasks.test.ts"],
    )
    rust = analyze_failure(
        "rust",
        "error[E0422]: cannot find struct, variant or union type `Task` in this scope\n"
        "  --> tests/test_tasks.rs:78:24",
        ["src/main.rs", "tests/test_tasks.rs"],
    )
    assert javascript["category"] == "runtime"
    assert javascript["locations"][0]["path"] == "src/tiny-tasks.js"
    assert typescript["category"] == "import_or_export"
    assert any(item["path"] == "tests/tiny-tasks.test.ts" for item in typescript["locations"])
    assert rust["category"] == "compile_or_type"
    assert rust["locations"][0]["path"] == "tests/test_tasks.rs"
    assert len({javascript["fingerprint"], typescript["fingerprint"], rust["fingerprint"]}) == 3


def test_node_assertion_error_is_classified_and_keeps_assertion_evidence():
    result = analyze_failure(
        "javascript",
        "AssertionError [ERR_ASSERTION]: The input did not match the regular expression /Title cannot be empty/.\n"
        "at tests/test-validation.test.js:8:9",
        ["src/tasks.js", "tests/test-validation.test.js"],
    )
    assert result["category"] == "assertion"
    assert "ERR_ASSERTION" in result["summary"]
    assert result["locations"][0]["path"] == "tests/test-validation.test.js"


def test_node_test_output_preserves_failed_case_names_locations_and_values():
    result = analyze_failure(
        "javascript",
        "test at <workspace>/tests/tasks.test.js:139:1\n"
        "✖ Accepts titles with special characters (45.2ms)\n"
        "  AssertionError [ERR_ASSERTION]: Should accept title\n"
        "    actual: false,\n    expected: true,\n"
        "test at <workspace>/tests/tasks.test.js:152:1\n"
        "✖ Accepts titles with unicode characters (40ms)\n"
        "  AssertionError [ERR_ASSERTION]: Should accept title\n"
        "    actual: false,\n    expected: true,\n",
        ["src/tasks.js", "tests/tasks.test.js"],
    )
    assert result["category"] == "assertion"
    assert result["failed_tests"] == [
        {"path": "tests/tasks.test.js", "line": 139, "column": 1,
         "test_name": "Accepts titles with special characters", "actual": "false", "expected": "true"},
        {"path": "tests/tasks.test.js", "line": 152, "column": 1,
         "test_name": "Accepts titles with unicode characters", "actual": "false", "expected": "true"},
    ]

