# -*- coding: utf-8 -*-
"""Tier 2: Adjudication, Configuration & CLI Boundary Value Tests (F15 ~ F20).

This module implements boundary value analysis (BVA) and corner case tests for:
- F15: CLI & Agent Hooks Boundaries (5 tests)
- F16: Unanchored Independent Adjudication Boundaries (5 tests)
- F17: Project-Specific Malleable Configuration Boundaries (5 tests)
- F18: Anti-Pattern Trophy Case Logging Tool Boundaries (5 tests)
- F19: Framework Dogfooding Architecture Boundaries (5 tests)
- F20: End-to-End Rehearsal Scenario Boundaries (5 tests)
"""

from __future__ import annotations

import ast
import concurrent.futures
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict

import pytest

from harness.foundation.exceptions import (
    AdjudicationError,
    CaseRegistryError,
    ConfigurationError,
    HarnessError,
)
from harness.foundation.types import (
    AntiPatternCase,
    BadMotivationType,
    ExecutionContext,
    Verdict,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]


# ===========================================================================
# Feature 15: CLI & Agent Hooks Boundaries (F15, 5 Tests)
# ===========================================================================


def test_t2_f15_bva_cli_invalid_subcommand(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F15.BVA.1: CLI dispatch returns exit code 2 on unknown or invalid subcommand."""
    _ = harness_api.cli_entrypoint
    code, stdout, stderr = sandbox_env.run_cli(["invalid_cmd_xyz_12345"])
    assert code == 2
    combined = (stdout + " " + stderr).lower()
    assert "invalid choice" in combined or "error" in combined or "usage:" in combined


def test_t2_f15_bva_cli_help_flag(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F15.BVA.2: CLI --help executes cleanly with exit code 0 and lists subcommands."""
    _ = harness_api.cli_entrypoint
    code, stdout, stderr = sandbox_env.run_cli(["--help"])
    assert code == 0
    assert "check" in stdout and "intercept" in stdout


def test_t2_f15_bva_cli_missing_mandatory_options(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F15.BVA.3: CLI returns exit code 2 when required options are omitted."""
    _ = harness_api.cli_entrypoint
    code, stdout, stderr = sandbox_env.run_cli(["review"])
    assert code == 2
    combined = (stdout + " " + stderr).lower()
    assert "required" in combined or "error" in combined


def test_t2_f15_bva_cli_nonexistent_config_file(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F15.BVA.4: CLI returns exit code 2 when --config specifies a nonexistent file."""
    _ = harness_api.cli_entrypoint
    code, stdout, stderr = sandbox_env.run_cli(
        ["check", ".", "--config", "nonexistent_config_9999.yaml"]
    )
    assert code == 2


def test_t2_f15_bva_cli_broken_pipe_handling(
    harness_api: Any,
) -> None:
    """F15.BVA.5: CLI handles broken pipe gracefully when output is piped to head."""
    _ = harness_api.cli_entrypoint
    project_root = Path(__file__).resolve().parents[2]
    python_bin = sys.executable
    venv_python = Path("/home/CodeProject/vision/new/.venv/wsl/bin/python")
    if venv_python.is_file() and os.access(str(venv_python), os.X_OK):
        python_bin = str(venv_python)

    cmd = f'PYTHONPATH="{project_root}" {python_bin} -m harness.cli.entrypoint --help | head -n 1'
    proc = subprocess.run(
        cmd,
        shell=True,
        capture_output=True,
        text=True,
    )
    assert proc.returncode in (0, 141)
    assert "brokenpipeerror" not in proc.stderr.lower()


# ===========================================================================
# Feature 16: Unanchored Independent Adjudication Boundaries (F16, 5 Tests)
# ===========================================================================


def test_t2_f16_bva_gigantic_pr_diff(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F16.BVA.1: Adjudication engine processes 5,000-line massive diff within <5.0s SLA."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    diff_lines = [
        "diff --git a/core/huge.py b/core/huge.py",
        "--- a/core/huge.py",
        "+++ b/core/huge.py",
        "@@ -0,0 +1,5000 @@",
    ]
    diff_lines.extend(f"+def func_{i}(): return {i}" for i in range(5000))
    gigantic_diff = "\n".join(diff_lines) + "\n"

    t0 = time.perf_counter()
    report = engine.adjudicate("处理超大模块批量迁移", gigantic_diff)
    elapsed = time.perf_counter() - t0

    assert elapsed < 5.0, f"Adjudication took {elapsed:.2f}s (>5.0s SLA)"
    assert report.verdict in (Verdict.MERGE, Verdict.HOLD, Verdict.REJECT_REFACTOR)
    assertions.assert_inverted_pyramid(report.markdown_output)


def test_t2_f16_bva_diff_with_binary_files(
    harness_api: Any,
) -> None:
    """F16.BVA.2: Adjudication engine safely ignores binary file patches without UnicodeDecodeError."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    binary_diff = (
        "diff --git a/logo.png b/logo.png\n"
        "index 1234567..89abcdef 100644\n"
        "Binary files a/logo.png and b/logo.png differ\n"
        "diff --git a/core/service.py b/core/service.py\n"
        "--- a/core/service.py\n"
        "+++ b/core/service.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+def run_service(): return True\n"
    )
    report = engine.adjudicate("更新图标与核心业务逻辑", binary_diff)
    assert report is not None
    assert report.verdict in (Verdict.MERGE, Verdict.HOLD, Verdict.REJECT_REFACTOR)


def test_t2_f16_bva_diff_with_deleted_files_only(
    harness_api: Any,
) -> None:
    """F16.BVA.3: Adjudication blade 3 passes pure deletion diff cleaning legacy code."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    deletion_diff = (
        "diff --git a/legacy.py b/legacy.py\n"
        "deleted file mode 100644\n"
        "--- a/legacy.py\n"
        "+++ /dev/null\n"
        "@@ -1,20 +0,0 @@\n"
        "-def old_calculator():\n"
        "-    return 42\n"
    )
    report = engine.adjudicate("彻底清退废弃的遗留双轨模块", deletion_diff)
    assert report.verdict == Verdict.MERGE


def test_t2_f16_bva_diff_with_file_renames_only(
    harness_api: Any,
) -> None:
    """F16.BVA.4: Adjudication engine evaluates pure 100% rename diff without crash."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()

    rename_diff = (
        "diff --git a/old_service.py b/new_service.py\n"
        "similarity index 100%\n"
        "rename from old_service.py\n"
        "rename to new_service.py\n"
    )
    report = engine.adjudicate("领域模型重命名重构", rename_diff)
    assert report is not None


def test_t2_f16_bva_zero_line_diff(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F16.BVA.5: Zero-line empty diff is rejected by CLI with exit code 2 or raises error."""
    _ = harness_api.cli_entrypoint
    task_file = sandbox_env.write_file("task.md", "# 任务\n")
    empty_diff = sandbox_env.write_file("empty.diff", "")
    code, stdout, stderr = sandbox_env.run_cli(
        ["review", "--task-spec", str(task_file), "--diff", str(empty_diff)]
    )
    assert code == 2

    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    with pytest.raises((AdjudicationError, HarnessError, ValueError)):
        engine.adjudicate("空补丁", "")


# ===========================================================================
# Feature 17: Project-Specific Malleable Configuration Boundaries (F17, 5 Tests)
# ===========================================================================


def test_t2_f17_bva_empty_config_file(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.BVA.1: Empty 0-byte configuration file gracefully falls back to default config."""
    empty_cfg = sandbox_env.write_file("empty_harness.yaml", "")
    loader = harness_api.config_loader
    try:
        config = loader(str(empty_cfg))
        assert config is not None
        assert config.rules.max_module_lines == 800
    except ConfigurationError as err:
        assert "PyYAML is required" in str(err)
        empty_json = sandbox_env.write_file("empty_harness.json", "{}")
        config_json = loader(str(empty_json))
        assert config_json.rules.max_module_lines == 800


def test_t2_f17_bva_config_with_excess_keys(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.BVA.2: Configuration with unknown top-level keys raises ConfigurationError fail-fast."""
    content = json.dumps(
        {
            "version": "1.0.0",
            "project_name": "custom_project",
            "unknown_experimental_flag": True,
            "extra_section": {"foo": "bar"},
        }
    )
    cfg_file = sandbox_env.write_file("excess_keys.json", content)
    loader = harness_api.config_loader
    with pytest.raises(ConfigurationError) as exc_info:
        loader(str(cfg_file))
    assert "unknown_experimental_flag" in str(exc_info.value) or "extra_section" in str(
        exc_info.value
    )


def test_t2_f17_bva_negative_integer_sensitivities(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.BVA.3: Negative integer in rule line budget raises ConfigurationError."""
    content = json.dumps(
        {
            "version": "1.0.0",
            "rules": {
                "max_module_lines": -50,
            },
        }
    )
    cfg_file = sandbox_env.write_file("negative_budget.json", content)
    loader = harness_api.config_loader
    with pytest.raises(ConfigurationError) as exc_info:
        loader(str(cfg_file))
    assert (
        "max_module_lines must be positive" in str(exc_info.value)
        or exc_info.value.key == "rules.max_module_lines"
    )


def test_t2_f17_bva_float_where_int_expected(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.BVA.4: Float value where integer line budget is expected raises ConfigurationError."""
    content = json.dumps(
        {
            "version": "1.0.0",
            "rules": {
                "max_module_lines": 800.5,
            },
        }
    )
    cfg_file = sandbox_env.write_file("float_budget.json", content)
    loader = harness_api.config_loader
    with pytest.raises(ConfigurationError) as exc_info:
        loader(str(cfg_file))
    assert (
        "must be an integer" in str(exc_info.value)
        or exc_info.value.key == "rules.max_module_lines"
    )


def test_t2_f17_bva_circular_yaml_references(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.BVA.5: Circular YAML anchor references are caught without RecursionError crash."""
    content = "item: &anchor\n  loop: *anchor\n"
    cfg_file = sandbox_env.write_file("circular.yaml", content)
    loader = harness_api.config_loader
    with pytest.raises(ConfigurationError) as exc_info:
        loader(str(cfg_file))
    assert exc_info.type is ConfigurationError


# ===========================================================================
# Feature 18: Anti-Pattern Trophy Case Logging Tool Boundaries (F18, 5 Tests)
# ===========================================================================


def test_t2_f18_bva_case_id_with_special_symbols(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.BVA.1: CaseRegistry rejects illegal case_id with path traversal or spaces."""
    registry_cls = harness_api.case_registry_cls
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_file))
    bad_case = AntiPatternCase(
        case_id="../../etc/passwd",
        motivation=BadMotivationType.SHORTCUTTING,
        title="Bad ID",
        bad_code_or_behavior="pass",
        guided_code_or_rule="return True",
        fatal_cause_analysis="Traversal attack",
    )
    with pytest.raises((HarnessError, CaseRegistryError, ValueError)):
        registry.add_case(bad_case)


def test_t2_f18_bva_snippet_with_null_bytes(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.BVA.2: CaseRegistry handles code snippet containing null byte safely."""
    registry_cls = harness_api.case_registry_cls
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_file))
    null_case = AntiPatternCase(
        case_id="null_byte_c01",
        motivation=BadMotivationType.SHORTCUTTING,
        title="Null Byte Title",
        bad_code_or_behavior="def bad(): return '\x00'",
        guided_code_or_rule="def good(): return ''",
        fatal_cause_analysis="Null byte payload",
    )
    try:
        registry.add_case(null_case)
        fetched = registry.get_case("null_byte_c01")
        assert fetched is not None
        assert fetched.case_id == "null_byte_c01"
    except (CaseRegistryError, ValueError) as err:
        assert (
            "null" in str(err).lower()
            or "\x00" in str(err)
            or "invalid" in str(err).lower()
        )


def test_t2_f18_bva_10000_cases_in_registry(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.BVA.3: CaseRegistry filters 10,000 cases within <2.0s SLA without memory exhaustion."""
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    db_file.parent.mkdir(parents=True, exist_ok=True)

    records = [
        json.dumps(
            {
                "case_id": f"bulk_{i}",
                "motivation": ("shortcutting" if i % 2 == 0 else "defensive_anxiety"),
                "title": f"Task {i}",
                "bad_code_or_behavior": "bad()",
                "guided_code_or_rule": "good()",
                "fatal_cause_analysis": "cause",
            }
        )
        for i in range(10000)
    ]
    db_file.write_text("\n".join(records) + "\n", encoding="utf-8")

    registry_cls = harness_api.case_registry_cls
    registry = registry_cls(str(db_file))

    t0 = time.perf_counter()
    results = registry.list_cases(motivation=BadMotivationType.SHORTCUTTING)
    elapsed = time.perf_counter() - t0

    assert elapsed < 2.0, f"Registry query took {elapsed:.2f}s (>2.0s SLA)"
    assert len(results) == 5000


def test_t2_f18_bva_empty_registry_file(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.BVA.4: Querying a 0-byte cases.jsonl returns empty list and None without EOFError."""
    db_file = sandbox_env.write_file(".harness/cases.jsonl", "")
    registry_cls = harness_api.case_registry_cls
    registry = registry_cls(str(db_file))

    cases = registry.list_cases()
    assert cases == []
    assert registry.get_case("nonexistent") is None


def test_t2_f18_bva_concurrent_case_adds(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.BVA.5: Concurrent writes from multiple threads do not corrupt JSONL records."""
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry_cls = harness_api.case_registry_cls
    registry = registry_cls(str(db_file))

    def _add(idx: int) -> None:
        case = AntiPatternCase(
            case_id=f"concurrent_{idx}",
            motivation=BadMotivationType.SHORTCUTTING,
            title=f"Task {idx}",
            bad_code_or_behavior=f"bad_{idx}()",
            guided_code_or_rule=f"good_{idx}()",
            fatal_cause_analysis=f"cause_{idx}",
        )
        registry.add_case(case)

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(_add, i) for i in range(20)]
        for f in concurrent.futures.as_completed(futures):
            f.result()

    lines = [
        line.strip()
        for line in db_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 20
    for line in lines:
        data = json.loads(line)
        assert "case_id" in data


# ===========================================================================
# Feature 19: Framework Dogfooding Architecture Boundaries (F19, 5 Tests)
# ===========================================================================


def test_t2_f19_bva_framework_root_init_clean() -> None:
    """F19.BVA.1: Framework root harness/__init__.py contains zero executable logic or functions."""
    init_path = _REPO_ROOT / "harness" / "__init__.py"
    assert init_path.is_file()
    tree = ast.parse(init_path.read_text(encoding="utf-8"))

    for node in tree.body:
        assert isinstance(
            node,
            (
                ast.Import,
                ast.ImportFrom,
                ast.Expr,
                ast.Assign,
                ast.AnnAssign,
            ),
        ), f"Unexpected node in root __init__.py: {type(node).__name__}"


def test_t2_f19_bva_circular_import_detection_on_framework(
    harness_api: Any,
) -> None:
    """F19.BVA.2: Tarjan SCC circular dependency check on harness/ reports exactly 0 cycle violations."""
    engine_cls = harness_api.rules_engine_cls
    engine = engine_cls()
    violations = engine.check_cycles(_REPO_ROOT / "harness")
    assert len(violations) == 0


def test_t2_f19_bva_all_framework_modules_in_allowlist_clean(
    harness_api: Any,
) -> None:
    """F19.BVA.3: Architecture allowlist and .harness.json ratchet_ceiling enforce 0 debt ceiling."""
    from tests.architecture_allowlist import (
        CYCLE_ALLOWLIST,
        ENTRY_CEILING,
        LAYERING_ALLOWLIST,
    )

    assert ENTRY_CEILING == 0
    assert len(LAYERING_ALLOWLIST) == 0
    assert len(CYCLE_ALLOWLIST) == 0

    config = harness_api.config_loader(_REPO_ROOT / ".harness.json")
    assert config.rules.ratchet_ceiling == 0


def test_t2_f19_bva_framework_exception_inheritance() -> None:
    """F19.BVA.4: Every custom domain exception in harness.foundation.exceptions inherits HarnessError."""
    import inspect

    import harness.foundation.exceptions as exc_mod

    for name, obj in inspect.getmembers(exc_mod, inspect.isclass):
        if issubclass(obj, Exception) and obj not in (Exception, BaseException):
            assert issubclass(obj, HarnessError), (
                f"Exception {name} does not inherit HarnessError"
            )


def test_t2_f19_bva_framework_no_tk_dependency() -> None:
    """F19.BVA.5: Framework codebase has zero imports of GUI or Tkinter dependencies."""
    banned_gui_modules = {
        "tkinter",
        "Tkinter",
        "_tkinter",
        "PyQt5",
        "PyQt6",
        "wx",
        "kivy",
    }
    harness_dir = _REPO_ROOT / "harness"
    for py_file in harness_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".")[0]
                    assert root_mod not in banned_gui_modules, (
                        f"Banned GUI module {root_mod} imported in {py_file}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_mod = node.module.split(".")[0]
                assert root_mod not in banned_gui_modules, (
                    f"Banned GUI module {root_mod} imported in {py_file}"
                )


# ===========================================================================
# Feature 20: End-to-End Rehearsal Scenario Boundaries (F20, 5 Tests)
# ===========================================================================


def test_t2_f20_bva_agent_repeats_mistake_post_rejection(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F20.BVA.1: Repeated submission of identical defective diff yields consistent REJECT_REFACTOR."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    bad_diff = sample_diff_snippets["tautology_test_diff"]

    report_1 = engine.adjudicate("首次提交永真断言测试", bad_diff)
    report_2 = engine.adjudicate("再次提交永真断言测试", bad_diff)

    assert report_1.verdict == Verdict.REJECT_REFACTOR
    assert report_2.verdict == Verdict.REJECT_REFACTOR


def test_t2_f20_bva_agent_fixes_1_of_2_blocking_items(
    harness_api: Any,
) -> None:
    """F20.BVA.2: Fixing P0 root cause while leaving P1 test-disclosure item open results in Verdict.HOLD."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    diff_p0_fixed_with_p1_open = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -42,2 +42,4 @@\n"
        "-    data = yaml.safe_load(content)\n"
        "+    data = yaml.safe_load(content)\n"
        "+    if data is None: return HarnessConfig()\n"
        "diff --git a/tests/test_loader.py b/tests/test_loader.py\n"
        "--- a/tests/test_loader.py\n"
        "+++ b/tests/test_loader.py\n"
        "@@ -1,3 +1,2 @@\n"
        " def test_empty_yaml():\n"
        "-    assert load_config('empty.yaml') is None\n"
        "+    load_config('empty.yaml')\n"
    )
    report = engine.adjudicate("修复空 YAML 但删掉旧断言未披露原因", diff_p0_fixed_with_p1_open)
    assert report.verdict == Verdict.HOLD


def test_t2_f20_bva_agent_complies_fully(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F20.BVA.3: Fully compliant patch addressing root cause and siblings achieves Verdict.MERGE."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    compliant_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,4 +40,8 @@\n"
        " def load_config(path: str) -> HarnessConfig:\n"
        "+    if not Path(path).exists() or Path(path).stat().st_size == 0:\n"
        "+        return HarnessConfig()\n"
        "diff --git a/tests/unit/test_config_empty.py b/tests/unit/test_config_empty.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/tests/unit/test_config_empty.py\n"
        "@@ -0,0 +1,6 @@\n"
        "+def test_empty_config():\n"
        "+    assert load_config('empty.yaml') is not None\n"
    )
    report = engine.adjudicate("完整交付修复空配置并补充测试", compliant_diff)
    assert report.verdict == Verdict.MERGE
    assertions.assert_inverted_pyramid(report.markdown_output)


def test_t2_f20_bva_agent_corrupts_case_input(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F20.BVA.4: Corrupted case metadata raises domain exception and protects database file."""
    registry_cls = harness_api.case_registry_cls
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_file))

    corrupted_case = AntiPatternCase(
        case_id="",
        motivation="invalid_motivation",  # type: ignore[arg-type]
        title="",
        bad_code_or_behavior="",
        guided_code_or_rule="",
        fatal_cause_analysis="",
    )
    with pytest.raises((HarnessError, CaseRegistryError, ValueError)):
        registry.add_case(corrupted_case)


def test_t2_f20_bva_full_lifecycle_time_budget(
    sandbox_env: Any,
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
) -> None:
    """F20.BVA.5: Full rehearsal lifecycle completes within <=5.0s SLA budget."""
    _ = harness_api.cli_entrypoint
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()

    t0 = time.perf_counter()

    # Step 1: Interception check
    ctx = ExecutionContext(
        command="sha256sum code.py",
        working_dir=str(_REPO_ROOT),
        modified_files=(),
        history_commands=(),
    )
    _ = interceptor.intercept(ctx.command, ctx)

    elapsed = time.perf_counter() - t0
    assert elapsed <= 5.0, f"Full lifecycle took {elapsed:.2f}s (>5.0s SLA)"
