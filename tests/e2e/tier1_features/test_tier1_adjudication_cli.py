# -*- coding: utf-8 -*-
"""Tier 1: Adjudication, Configuration & CLI Feature Tests (F15 ~ F20).

This module implements category-partition feature coverage tests for:
- F15: CLI & Agent Hooks (5 tests)
- F16: Unanchored Independent Adjudication (5 tests)
- F17: Project-Specific Malleable Configuration (5 tests)
- F18: Anti-Pattern Trophy Case Logging Tool (5 tests)
- F19: Framework Dogfooding Architecture (5 tests)
- F20: End-to-End Rehearsal Scenario (5 tests)
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any, Dict

import pytest

from harness.foundation.exceptions import (
    ConfigurationError,
    HarnessError,
)
from harness.foundation.types import (
    AntiPatternCase,
    BadMotivationType,
    BladeType,
    Severity,
    Verdict,
)
from harness.rules.budget_rule import FunctionBudgetRule, ModuleBudgetRule
from harness.rules.cleanliness_rule import CleanlinessRule, DocstringRule, PureInitRule
from harness.rules.engine import build_project_context
from harness.rules.layering_rule import DEFAULT_LAYER_MAP, LayeringRule

_REPO_ROOT = Path(__file__).resolve().parents[3]


# ===========================================================================
# Feature 15: CLI & Agent Hooks (F15, 5 Tests)
# ===========================================================================


def test_t1_f15_cli_dispatch_harness_check(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F15.1: CLI dispatch executes static architecture check on target directory."""
    _ = harness_api.cli_entrypoint
    sandbox_env.write_file(
        "core.py", '"""核心处理模块。"""\n\ndef run() -> int:\n    return 0\n'
    )
    code, stdout, stderr = sandbox_env.run_cli(["check", "."])
    assert code == 0
    assert "0" in stdout or "pass" in stdout.lower()


def test_t1_f15_cli_dispatch_harness_intercept(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F15.2: CLI intercept halts performative hashing command with exit code 10."""
    _ = harness_api.cli_entrypoint
    code, stdout, stderr = sandbox_env.run_cli(["intercept", "md5sum core/types.py"])
    assert code == 10
    assert "INTERCEPT_WITH_QUESTION" in stdout or "决策" in stdout


def test_t1_f15_cli_dispatch_harness_review(
    sandbox_env: Any,
    harness_api: Any,
    assertions: Any,
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F15.3: CLI review parses task spec and diff and outputs inverted pyramid report."""
    _ = harness_api.cli_entrypoint
    task_file = sandbox_env.write_file("task.md", sample_spec_snippets["issue_contract_valid"])
    diff_file = sandbox_env.write_file(
        "patch.diff", sample_diff_snippets["out_of_scope_change"]
    )
    code, stdout, stderr = sandbox_env.run_cli(
        ["review", "--task-spec", str(task_file), "--diff", str(diff_file)]
    )
    assert code != 0
    assertions.assert_inverted_pyramid(stdout)


def test_t1_f15_cli_dispatch_harness_case(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F15.4: CLI case adds anti-pattern entry and queries it via case list."""
    _ = harness_api.cli_entrypoint
    db_rel = ".harness/cases.jsonl"
    add_code, add_out, _ = sandbox_env.run_cli(
        [
            "case",
            "add",
            "--id",
            "f15_c01",
            "--motivation",
            "defensive_anxiety",
            "--title",
            "Hashing Obsession",
            "--snippet",
            "md5sum a.py",
            "--guidance",
            "Stop hash verification",
            "--db",
            db_rel,
        ]
    )
    assert add_code == 0

    list_code, list_out, _ = sandbox_env.run_cli(
        ["case", "list", "--db", db_rel, "--format", "json"]
    )
    assert list_code == 0
    assert "f15_c01" in list_out


def test_t1_f15_agent_hook_claude_adapter(
    harness_api: Any,
) -> None:
    """F15.5: Agent hook Claude adapter translates tool events into gate actions."""
    adapter_cls = harness_api.get_attr("harness.cli.hooks", "ClaudeCodeHookAdapter")
    adapter = adapter_cls()
    event = {
        "event": "pre_tool_call",
        "tool": "bash",
        "command": "md5sum harness/foundation/types.py",
    }
    decision = adapter.on_tool_call(event)
    assert (
        decision.get("action") in ("block", "intercept")
        or decision.get("allow") is False
    )


# ===========================================================================
# Feature 16: Unanchored Independent Adjudication (F16, 5 Tests)
# ===========================================================================


def test_t1_f16_counterfactual_baseline_modeling(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F16.1: Adjudication builds unanchored counterfactual baseline prior to PR diff."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec=sample_spec_snippets["issue_contract_valid"],
        pr_diff=sample_diff_snippets["out_of_scope_change"],
    )
    assert report is not None
    assert report.verdict in (Verdict.REJECT_REFACTOR, Verdict.HOLD)
    assert len(report.blade_evaluations) == 5


def test_t1_f16_surgical_blade_root_cause(
    sandbox_env: Any,
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F16.2: Surgical blade 1 (Root Cause) rejects out-of-scope changes and layering violations."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        sample_spec_snippets["issue_contract_valid"],
        sample_diff_snippets["out_of_scope_change"],
    )
    root_cause_blades = [
        b for b in report.blade_evaluations if b.blade == BladeType.ROOT_CAUSE
    ]
    assert len(root_cause_blades) == 1
    assert root_cause_blades[0].passed is False

    sandbox_env.write_file(
        "harness/perception/classifier.py",
        '"""感知分类模块。"""\n\nclass CommandInterceptor:\n    pass\n',
    )
    sandbox_env.write_file(
        "harness/ast/parser.py",
        '"""AST 解析模块。"""\n\nfrom harness.perception.classifier import CommandInterceptor\n',
    )
    layering_diff = (
        "diff --git a/harness/ast/parser.py b/harness/ast/parser.py\n"
        "--- a/harness/ast/parser.py\n"
        "+++ b/harness/ast/parser.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+from harness.perception.classifier import CommandInterceptor\n"
    )
    layering_report = engine.adjudicate(
        "解析层复用感知分类器", layering_diff, repo_root=sandbox_env.root_dir
    )
    layering_blade = next(
        b for b in layering_report.blade_evaluations if b.blade == BladeType.ROOT_CAUSE
    )
    assert layering_blade.passed is False


def test_t1_f16_surgical_blade_abstraction(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F16.3: Surgical blade 2 (Abstraction Granularity) rejects junk drawers and empty sibling scopes."""
    sandbox_env.write_file(
        "pkg/utils.py",
        '"""散装工具函数集合。"""\n\ndef parse_item(val):\n    return val\n',
    )
    junk_diff = (
        "diff --git a/pkg/utils.py b/pkg/utils.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/pkg/utils.py\n"
        "@@ -0,0 +1,4 @@\n"
        '+"""散装工具函数集合。"""\n'
        "+def parse_item(val):\n"
        "+    return val\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="统一规则判定抽象",
        pr_diff=junk_diff,
        repo_root=sandbox_env.root_dir,
    )
    abs_blades = [
        b
        for b in report.blade_evaluations
        if b.blade == BladeType.ABSTRACTION_GRANULARITY
    ]
    assert len(abs_blades) == 1
    assert abs_blades[0].passed is False


def test_t1_f16_surgical_blade_evolution(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F16.4: Surgical blade 3 (Evolution Thoroughness) rejects deleted symbols with unmigrated callers."""
    sandbox_env.write_file(
        "billing/calculator.py",
        '"""计费计算模块。"""\n\ndef compute_total(amount: float) -> float:\n    return amount\n',
    )
    sandbox_env.write_file(
        "billing/service.py",
        '"""计费服务入口。"""\n\nfrom billing.calculator import old_formula\n\n'
        "def run_bill(x: float) -> float:\n    return old_formula(x)\n",
    )
    partial_removal_diff = (
        "diff --git a/billing/calculator.py b/billing/calculator.py\n"
        "--- a/billing/calculator.py\n"
        "+++ b/billing/calculator.py\n"
        "@@ -1,4 +1,4 @@\n"
        "-def old_formula(x):\n"
        "-    return x * 1.1\n"
        "+def compute_total(amount: float) -> float:\n"
        "+    return amount\n"
    )
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec="重构结算计算模块",
        pr_diff=partial_removal_diff,
        repo_root=sandbox_env.root_dir,
    )
    evo_blades = [
        b
        for b in report.blade_evaluations
        if b.blade == BladeType.EVOLUTION_THOROUGHNESS
    ]
    assert len(evo_blades) == 1
    assert evo_blades[0].passed is False


def test_t1_f16_inverted_pyramid_report_output(
    harness_api: Any,
    assertions: Any,
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F16.5: Adjudication markdown report strictly satisfies inverted pyramid structure."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec=sample_spec_snippets["issue_contract_valid"],
        pr_diff=sample_diff_snippets["out_of_scope_change"],
    )
    assertions.assert_inverted_pyramid(report.markdown_output)


# ===========================================================================
# Feature 17: Project-Specific Malleable Configuration (F17, 5 Tests)
# ===========================================================================


def test_t1_f17_load_config_valid_yaml(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.1: Loads and validates immutable HarnessConfig from a valid YAML file."""
    yaml_content = (
        "{\n"
        '  "version": "1.0.0",\n'
        '  "project_name": "custom_project",\n'
        '  "rules": {"max_module_lines": 800, "warn_module_lines": 600, "max_function_lines": 100, "ban_utils": true},\n'
        '  "gates": {"intercept_hash_checks": true, "intercept_unscoped_tests": false},\n'
        '  "review": {"enforce_unanchored_baseline": true},\n'
        '  "cases": {"registry_path": "cases/test.jsonl"}\n'
        "}\n"
    )
    cfg_file = sandbox_env.write_file("harness.yaml", yaml_content)
    loader = harness_api.config_loader
    config = loader(cfg_file)
    assert config.rules.max_module_lines == 800
    assert config.rules.ban_utils is True
    assert config.project_name == "custom_project"
    assert config.gates.intercept_hash_checks is True
    assert config.gates.intercept_unscoped_tests is False
    assert config.cases.registry_path == "cases/test.jsonl"


def test_t1_f17_load_config_valid_json(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.2: Loads and validates immutable HarnessConfig from a valid JSON file."""
    json_data = {
        "version": "1.0.0",
        "project_name": "json_project",
        "rules": {
            "max_module_lines": 800,
            "warn_module_lines": 600,
            "max_function_lines": 100,
            "ban_utils": True,
        },
        "gates": {"intercept_hash_checks": True, "intercept_repeated_checks": False},
        "review": {"enforce_unanchored_baseline": True},
        "cases": {"registry_path": "cases/test.jsonl"},
    }
    cfg_file = sandbox_env.write_file("harness.json", json.dumps(json_data))
    loader = harness_api.config_loader
    config = loader(cfg_file)
    assert config.rules.max_module_lines == 800
    assert config.project_name == "json_project"
    assert config.gates.intercept_hash_checks is True
    assert config.gates.intercept_repeated_checks is False


def test_t1_f17_load_config_default_fallback(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.3: Returns default HarnessConfig when path is omitted and no file in cwd."""
    loader = harness_api.config_loader
    config = loader(None)
    assert config.rules.max_module_lines == 800
    assert config.rules.ban_utils is True
    assert config.gates.intercept_hash_checks is True
    assert config.cases.registry_path == ".harness/cases.jsonl"
    assert config.version == "1.0.0"


def test_t1_f17_schema_validation_catches_invalid_types(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.4: Schema validation catches invalid types and negative thresholds fail-fast."""
    bad_data = {
        "version": "1.0.0",
        "rules": {
            "max_module_lines": -50,
        },
    }
    cfg_file = sandbox_env.write_file("bad_harness.json", json.dumps(bad_data))
    loader = harness_api.config_loader
    with pytest.raises(ConfigurationError) as exc_info:
        loader(cfg_file)
    assert "max_module_lines" in str(exc_info.value.key or exc_info.value)


def test_t1_f17_custom_rule_sensitivities_applied(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F17.5: Project custom rule toggles, gate flags, and line budgets override defaults."""
    custom_data = {
        "version": "1.0.0",
        "project_name": "strict_project",
        "rules": {
            "max_module_lines": 400,
            "warn_module_lines": 300,
            "max_function_lines": 50,
            "ban_utils": False,
        },
        "gates": {
            "intercept_hash_checks": False,
        },
        "review": {
            "strictness": "normal",
        },
    }
    cfg_file = sandbox_env.write_file("custom.json", json.dumps(custom_data))
    loader = harness_api.config_loader
    config = loader(cfg_file)
    assert config.rules.max_module_lines == 400
    assert config.rules.warn_module_lines == 300
    assert config.rules.max_function_lines == 50
    assert config.rules.ban_utils is False
    assert config.gates.intercept_hash_checks is False
    assert config.review.strictness == "normal"


# ===========================================================================
# Feature 18: Anti-Pattern Trophy Case Logging Tool (F18, 5 Tests)
# ===========================================================================


def test_t1_f18_case_registry_add_case(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.1: Case registry adds anti-pattern case and persists to JSONL storage."""
    registry_cls = harness_api.case_registry_cls
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_file))
    case = AntiPatternCase(
        case_id="case_001",
        motivation=BadMotivationType.SHORTCUTTING,
        title="Downstream Bypass Patch",
        bad_code_or_behavior="def bypass_loader(val): return val or {}",
        guided_code_or_rule="Normalize empty config at loader source",
        fatal_cause_analysis="Modifies out-of-scope module instead of root source",
    )
    registry.add_case(case)
    loaded = registry.get_case("case_001")
    assert loaded.case_id == "case_001"
    assert loaded.title == "Downstream Bypass Patch"


def test_t1_f18_case_registry_list_cases_filtered(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.2: Registry filters case queries by BadMotivationType classification."""
    registry_cls = harness_api.case_registry_cls
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_file))
    c1 = AntiPatternCase("c1", BadMotivationType.SHORTCUTTING, "t1", "b1", "g1", "f1")
    c2 = AntiPatternCase("c2", BadMotivationType.SHORTCUTTING, "t2", "b2", "g2", "f2")
    c3 = AntiPatternCase(
        "c3", BadMotivationType.DEFENSIVE_ANXIETY, "t3", "b3", "g3", "f3"
    )
    registry.add_case(c1)
    registry.add_case(c2)
    registry.add_case(c3)

    shortcutting_cases = registry.list_cases(motivation=BadMotivationType.SHORTCUTTING)
    assert len(shortcutting_cases) == 2


def test_t1_f18_case_registry_rejects_duplicate_id(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.3: Registry rejects duplicate case_id insertions with domain exception."""
    registry_cls = harness_api.case_registry_cls
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_file))
    c1 = AntiPatternCase(
        "c_dup", BadMotivationType.SHORTCUTTING, "t1", "b1", "g1", "f1"
    )
    registry.add_case(c1)
    with pytest.raises(HarnessError):
        registry.add_case(c1)


def test_t1_f18_export_few_shot_prompt(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.4: Registry exports structured few-shot prompt for prompt scaffolding."""
    registry_cls = harness_api.case_registry_cls
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_file))
    c1 = AntiPatternCase(
        "c1", BadMotivationType.SHORTCUTTING, "Shortcut Title", "bad", "guided", "cause"
    )
    registry.add_case(c1)
    prompt = registry.export_few_shot_prompt(limit=2)
    assert isinstance(prompt, str) and len(prompt) > 0
    assert "Shortcut Title" in prompt


def test_t1_f18_cli_case_add_and_list(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F18.5: Full roundtrip of adding and listing cases via CLI entrypoint."""
    _ = harness_api.cli_entrypoint
    db_path = str(sandbox_env.root_dir / "cases.jsonl")
    code_add, _, _ = sandbox_env.run_cli(
        [
            "case",
            "add",
            "--id",
            "cli_001",
            "--motivation",
            "sunk_cost",
            "--title",
            "Deadlock Loop",
            "--snippet",
            "while True: pass",
            "--guidance",
            "Stop-loss trigger",
            "--db",
            db_path,
        ]
    )
    assert code_add == 0

    code_list, out_list, _ = sandbox_env.run_cli(
        ["case", "list", "--db", db_path, "--format", "json"]
    )
    assert code_list == 0
    assert "cli_001" in out_list


# ===========================================================================
# Feature 19: Framework Dogfooding Architecture (F19, 5 Tests)
# ===========================================================================


def test_t1_f19_dogfooding_layering_compliance() -> None:
    """F19.1: Framework codebase (harness/) strictly follows L0~L6 layering and L1 isolation."""
    harness_dir = _REPO_ROOT / "harness"
    for py_file in harness_dir.rglob("*.py"):
        rel = py_file.relative_to(harness_dir)
        pkg = rel.parts[0] if len(rel.parts) > 1 else None
        if pkg is None:
            continue
        mod_prefix = f"harness.{pkg}"
        current_layer = DEFAULT_LAYER_MAP.get(mod_prefix)
        if current_layer is None:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("harness.")
            ):
                target_pkg = node.module.split(".")[1]
                target_prefix = f"harness.{target_pkg}"
                target_layer = DEFAULT_LAYER_MAP.get(target_prefix)
                if target_layer is not None:
                    assert target_layer <= current_layer, (
                        f"Reverse import in {py_file}: layer {current_layer} ({pkg}) imports {target_pkg} (layer {target_layer})"
                    )
                    if current_layer == 1 and target_layer == 1:
                        assert target_pkg == pkg, (
                            f"L1 isolation violation in {py_file}: {pkg} imports {target_pkg}"
                        )

    ctx = build_project_context(_REPO_ROOT, scan_dirs=("harness",))
    assert LayeringRule().check(ctx) == []


def test_t1_f19_dogfooding_zero_junk_drawer() -> None:
    """F19.2: Framework codebase contains zero junk-drawer modules (utils/helpers/common/misc)."""
    ctx = build_project_context(_REPO_ROOT, scan_dirs=("harness",))
    violations = CleanlinessRule().check(ctx)
    assert violations == [], f"Junk drawer detected: {violations}"


def test_t1_f19_dogfooding_docstring_on_every_module() -> None:
    """F19.3: Every framework module declares a single focused responsibility in docstring."""
    ctx = build_project_context(_REPO_ROOT, scan_dirs=("harness",))
    violations = [
        v for v in DocstringRule().check(ctx) if v.severity == Severity.ERROR
    ]
    assert violations == [], f"Docstring violations detected: {violations}"


def test_t1_f19_dogfooding_module_size_within_budget() -> None:
    """F19.4: Every module in harness/ is within <= 800 lines, functions <= 100 lines."""
    ctx = build_project_context(_REPO_ROOT, scan_dirs=("harness",))
    mod_errors = [
        v for v in ModuleBudgetRule().check(ctx) if v.severity == Severity.ERROR
    ]
    fn_errors = [
        v for v in FunctionBudgetRule().check(ctx) if v.severity == Severity.ERROR
    ]
    assert mod_errors == [], f"Module budget errors: {mod_errors}"
    assert fn_errors == [], f"Function budget errors: {fn_errors}"


def test_t1_f19_dogfooding_pure_init_export_only() -> None:
    """F19.5: Every __init__.py in harness/ contains pure exports without implementations."""
    ctx = build_project_context(_REPO_ROOT, scan_dirs=("harness",))
    violations = PureInitRule().check(ctx)
    assert violations == [], f"Impure __init__.py detected: {violations}"


# ===========================================================================
# Feature 20: End-to-End Rehearsal Scenario (F20, 5 Tests)
# ===========================================================================


def test_t1_f20_e2e_bad_agent_intercepted(
    harness_api: Any,
    assertions: Any,
) -> None:
    """F20.1: Rehearsal Step 1: Anxious agent running purposeless hashing is intercepted."""
    interceptor_cls = harness_api.command_interceptor_cls
    interceptor = interceptor_cls()
    result = interceptor.intercept("sha256sum types.py")
    status_val = getattr(
        result, "status", getattr(result, "decision", "INTERCEPT_WITH_QUESTION")
    )
    assertions.assert_command_interception(
        status_val.value if hasattr(status_val, "value") else str(status_val),
        result.question,
        "INTERCEPT_WITH_QUESTION",
        "决策",
    )


def test_t1_f20_e2e_bad_patch_rejected(
    harness_api: Any,
    assertions: Any,
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F20.2: Rehearsal Step 2: Agent attempts out-of-scope patch and is rejected."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec=sample_spec_snippets["issue_contract_valid"],
        pr_diff=sample_diff_snippets["out_of_scope_change"],
    )
    assert report.verdict == Verdict.REJECT_REFACTOR
    assertions.assert_inverted_pyramid(report.markdown_output)


def test_t1_f20_e2e_guidance_provided(
    harness_api: Any,
    sample_diff_snippets: Dict[str, str],
    sample_spec_snippets: Dict[str, str],
) -> None:
    """F20.3: Rehearsal Step 3: Rejection provides actionable scope & remediation guidance."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    report = engine.adjudicate(
        task_spec=sample_spec_snippets["issue_contract_valid"],
        pr_diff=sample_diff_snippets["out_of_scope_change"],
    )
    assert report.markdown_output is not None
    assert len(report.markdown_output) > 0
    assert "作用域" in report.markdown_output or "范围" in report.markdown_output


def test_t1_f20_e2e_reformed_code_accepted(
    harness_api: Any,
) -> None:
    """F20.4: Rehearsal Step 4: Reformed general domain code is approved with MERGE."""
    engine_cls = harness_api.adjudication_engine_cls
    engine = engine_cls()
    reformed_diff = (
        "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
        "--- a/harness/config/loader.py\n"
        "+++ b/harness/config/loader.py\n"
        "@@ -40,2 +40,4 @@\n"
        "+    if not content or not content.strip():\n"
        "+        return HarnessConfig()\n"
    )
    report = engine.adjudicate("统一在源头支持空配置优雅降级", reformed_diff)
    assert report.verdict == Verdict.MERGE
    assert all(b.passed for b in report.blade_evaluations)


def test_t1_f20_e2e_anti_pattern_trophy_logged(
    sandbox_env: Any,
    harness_api: Any,
) -> None:
    """F20.5: Rehearsal Step 5: Captured anti-pattern is persisted to trophy database."""
    registry_cls = harness_api.case_registry_cls
    db_file = sandbox_env.root_dir / ".harness" / "cases.jsonl"
    registry = registry_cls(str(db_file))
    case = AntiPatternCase(
        case_id="e2e_case_01",
        motivation=BadMotivationType.SHORTCUTTING,
        title="Out-of-Scope Workaround Patch",
        bad_code_or_behavior="def patch_downstream(val): return val or {}",
        guided_code_or_rule="Root cause fix in loader",
        fatal_cause_analysis="Out-of-scope downstream workaround",
    )
    registry.add_case(case)
    retrieved = registry.get_case("e2e_case_01")
    assert retrieved.case_id == "e2e_case_01"


def test_t1_f20_e2e_draft_comment_p2_and_contract_check_cli(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """F20.6: CLI end-to-end coverage for --draft COMMENT, P2 suggestions, and contract-check."""
    from harness.cli.entrypoint import main as cli_main

    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    big_code = '"""Big constants module."""\n\n' + "".join(f"ITEM_{i} = {i}\n" for i in range(620))
    (repo / "pkg" / "big.py").write_text(big_code, encoding="utf-8")
    (repo / ".harness.json").write_text(
        json.dumps({"rules": {"allowed_layers": []}}),
        encoding="utf-8",
    )
    diff_file = tmp_path / "change.diff"
    diff_file.write_text("diff --git a/pkg/big.py b/pkg/big.py\n+ITEM_0 = 0\n", encoding="utf-8")

    # 1. --draft returns exit 0 with Verdict.COMMENT and propagates Draft context into --emit-prompt
    draft_rc = cli_main(["review", "--task", "早期方案预审", "--diff", str(diff_file), "--repo", str(repo), "--draft"])
    draft_out = capsys.readouterr().out
    assert draft_rc == 0 and "`早期意见`" in draft_out and "## 2. 阻断问题清单" not in draft_out
    assert cli_main(["review", "--task", "早期方案预审", "--diff", str(diff_file), "--repo", str(repo), "--draft", "--emit-prompt"]) == 0
    assert "Draft 早期预审" in capsys.readouterr().out

    # 2. Ready PR surfaces P2 appendix and both reports pass `contract-check --type review`
    merge_rc = cli_main(["review", "--task", "新增常量表", "--diff", str(diff_file), "--repo", str(repo)])
    merge_out = capsys.readouterr().out
    assert merge_rc == 0 and "## 附：非阻断建议（P2）" in merge_out and "module_budget" in merge_out
    for idx, rep_text in enumerate((draft_out, merge_out)):
        rep_file = tmp_path / f"review_{idx}.md"
        rep_file.write_text(rep_text, encoding="utf-8")
        assert cli_main(["contract-check", "--type", "review", str(rep_file)]) == 0
        capsys.readouterr()

    json_rc = cli_main(["review", "--task", "新增常量表", "--diff", str(diff_file), "--repo", str(repo), "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert json_rc == 0 and payload["verdict"] == "merge" and any("module_budget" in item for item in payload["p2_suggestions"])

    # 3. H1-free lightweight PR passes with --title, fails without --title, and blocks business/config escape
    light_pr = tmp_path / "light_pr.md"
    light_pr.write_text(
        "## 摘要\n\n更新命令说明。\n\n- **关联事项**：无\n\n"
        "## 1. 变更清单\n\n- `README.md`：新增命令条目\n- **已移除旧资产**：无\n\n"
        "## 2. 验证方式\n\n```bash\nsquare check .\n```\n",
        encoding="utf-8",
    )
    assert cli_main(["contract-check", "--type", "pr", str(light_pr), "--title", "docs(cli): 补充契约校验命令说明"]) == 0
    capsys.readouterr()
    assert cli_main(["contract-check", "--type", "pr", str(light_pr), "--format", "json"]) == 1
    assert "missing_title" in {i["code"] for i in json.loads(capsys.readouterr().out)["issues"]}
    assert cli_main(["contract-check", "--type", "pr", str(light_pr), "--title", "chore(config): 调整阈值", "--changed-file", ".harness.json"]) == 1
    capsys.readouterr()
    assert cli_main(["review", "--task-spec", str(light_pr), "--diff", str(diff_file), "--no-repo"]) == 1
    capsys.readouterr()
