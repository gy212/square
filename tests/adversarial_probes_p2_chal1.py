"""Milestone 4 Phase 2 Challenger 1: Lower Layers (L0-L3) Adversarial Probes.

Empirically probes white-box gaps, evasions, and boundary conditions in:
- Layer 0: foundation (types.py, atomic_io.py, exceptions.py)
- Layer 1: ast (parser_base.py, standard_parser.py, tree_sitter_adapter.py)
- Layer 2: perception (classifier.py, questions.py, router.py)
- Layer 3: rules (engine.py, layering_rule.py, anti_cheat_rule.py, budget_rule.py, cleanliness_rule.py, fail_fast_rule.py, ratchet.py)
"""

import ast
from pathlib import Path
import sys
import tempfile
from typing import Any

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness.ast.standard_parser import StandardAstParser
from harness.ast.tree_sitter_adapter import TreeSitterParser
from harness.config.schema import RuleConfig
from harness.foundation.atomic_io import atomic_write_text
from harness.foundation.types import ExecutionContext, GateStatus
from harness.perception.classifier import CommandClassifier
from harness.perception.router import TieredRouter
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.cleanliness_rule import DocstringRule, MechanicalSlicingRule, PureInitRule
from harness.rules.engine import build_project_context
from harness.rules.fail_fast_rule import FailFastRule
from harness.rules.layering_rule import PrivateSymbolRule
from harness.rules.primitives_rule import PrimitivesRule
from harness.rules.ratchet import ratchet


def probe_l1_match_case_single_line_compression() -> dict[str, Any]:
    """Gap 1: ast.Match / ast.match_case compound statements completely omitted."""
    parser = StandardAstParser()
    code = """
match x:
    case 1: do_step1()
    case 2: do_step2()
"""
    violations = parser.detect_anti_cheating_source(code)
    # Expected: single-line compound should flag case 1: do_step1()
    return {
        "id": "GAP-L1-01",
        "name": "match_case_single_line_compression_bypass",
        "description": "ast.Match and ast.match_case omitted from compound_types, allowing compressed branches",
        "violations_detected": len(violations),
        "gap_confirmed": len(violations) == 0,
    }


def probe_l1_treesitter_interface_incompatibility() -> dict[str, Any]:
    """Gap 2: TreeSitterParser lacks detect_anti_cheating_source required by AntiCheatRule."""
    ts_parser = TreeSitterParser()
    rule = AntiCheatRule(parser=ts_parser)  # type: ignore[arg-type]
    error = None
    try:
        rule.check_source("x = 1")
    except AttributeError as exc:
        error = str(exc)

    return {
        "id": "GAP-L1-02",
        "name": "treesitter_adapter_missing_anti_cheating_interface",
        "description": "TreeSitterParser does not implement detect_anti_cheating_source, causing AttributeError",
        "error": error,
        "gap_confirmed": error is not None and "detect_anti_cheating_source" in error,
    }


def probe_l3_fail_fast_exception_swallowing_evasion() -> dict[str, Any]:
    """Gap 3: FailFastRule misses tuple exception wrapping, ellipsis body, and TryStar."""
    rule = FailFastRule()
    cases = {
        "tuple_exception": '"""Doc."""\ntry:\n    work()\nexcept (Exception,):\n    pass\n',
        "ellipsis_body": '"""Doc."""\ntry:\n    work()\nexcept Exception:\n    ...\n',
        "naked_except_ellipsis": '"""Doc."""\ntry:\n    work()\nexcept:\n    ...\n',
        "try_star": '"""Doc."""\ntry:\n    work()\nexcept* Exception:\n    pass\n',
    }
    missed = []
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name, code in cases.items():
            (pkg / f"{name}.py").write_text(code)

        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = rule.check(ctx)
        caught = {Path(v.path).stem for v in violations}
        for name in cases:
            if name not in caught:
                missed.append(name)

    return {
        "id": "GAP-L3-01",
        "name": "fail_fast_exception_swallowing_evasions",
        "description": "Blanket exception check misses (Exception,), ellipsis (...), and TryStar",
        "missed_cases": missed,
        "gap_confirmed": len(missed) == len(cases),
    }


def probe_l3_fail_fast_defensive_getattr_evasion() -> dict[str, Any]:
    """Gap 4: FailFastRule misses builtins.getattr, f-string/binop attr, and dict access."""
    rule = FailFastRule()
    cases = {
        "builtins_getattr": '"""Doc."""\nimport builtins\ndef f(o):\n    return builtins.getattr(o, "_p", None)\n',
        "fstring_getattr": '"""Doc."""\ndef f(o):\n    return getattr(o, f"_{\'p\'}", None)\n',
        "binop_getattr": '"""Doc."""\ndef f(o):\n    return getattr(o, "_" + "p", None)\n',
        "dict_get_private": '"""Doc."""\ndef f(o):\n    return o.__dict__.get("_p", None)\n',
    }
    missed = []
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name, code in cases.items():
            (pkg / f"{name}.py").write_text(code)

        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = rule.check(ctx)
        caught = {Path(v.path).stem for v in violations}
        for name in cases:
            if name not in caught:
                missed.append(name)

    return {
        "id": "GAP-L3-02",
        "name": "fail_fast_defensive_getattr_evasions",
        "description": "getattr walling checks bypassed via builtins, formatted strings, binops, and dict lookups",
        "missed_cases": missed,
        "gap_confirmed": len(missed) == len(cases),
    }


def probe_l3_mechanical_slicing_underscore_evasion() -> dict[str, Any]:
    """Gap 5: MechanicalSlicingRule regex does not match part_1.py or step_1.py."""
    rule = MechanicalSlicingRule()
    cases = ["part_1.py", "step_1.py", "part_2.py", "step_2.py"]
    missed = []
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name in cases:
            (pkg / name).write_text('"""Doc."""\ndef f(): pass\n')

        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = rule.check(ctx)
        caught = {Path(v.path).name for v in violations}
        for name in cases:
            if name not in caught:
                missed.append(name)

    return {
        "id": "GAP-L3-03",
        "name": "mechanical_slicing_underscore_number_evasion",
        "description": "Regex (^|_)(part\\d+|step\\d+|impl)(_|$) fails on part_1.py, step_1.py",
        "missed_cases": missed,
        "gap_confirmed": len(missed) == len(cases),
    }


def probe_l3_docstring_conjunction_false_positives() -> dict[str, Any]:
    """Gap 6: DocstringRule naive '和' substring check causes false positives on common words."""
    rule = DocstringRule()
    cases = {
        "sum_module": '"""求和计算模块。"""\ndef f(): pass\n',
        "total_module": '"""总和汇总服务。"""\ndef f(): pass\n',
        "saturation_module": '"""颜色饱和度调整。"""\ndef f(): pass\n',
    }
    false_positives = []
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name, code in cases.items():
            (pkg / f"{name}.py").write_text(code)

        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = rule.check(ctx)
        for v in violations:
            false_positives.append((v.path, v.message))

    return {
        "id": "GAP-L3-04",
        "name": "docstring_single_char_conjunction_false_positives",
        "description": "Naive substring check '和' flags legitimate words (求和, 总和, 饱和度)",
        "false_positives": false_positives,
        "gap_confirmed": len(false_positives) == len(cases),
    }


def probe_l3_primitives_single_entry_bypasses() -> dict[str, Any]:
    """Gap 7: PrimitivesRule misses from subprocess/os import and Path.replace/os.system."""
    rule = PrimitivesRule()
    cases = {
        "subp_from_import": '"""Doc."""\nfrom subprocess import run\ndef f():\n    run(["ls"])\n',
        "os_replace_from_import": '"""Doc."""\nfrom os import replace\ndef f():\n    replace("a", "b")\n',
        "pathlib_replace": '"""Doc."""\nfrom pathlib import Path\ndef f():\n    Path("a").replace("b")\n',
        "os_system": '"""Doc."""\nimport os\ndef f():\n    os.system("ls")\n',
    }
    missed = []
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        for name, code in cases.items():
            (pkg / f"{name}.py").write_text(code)

        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = rule.check(ctx)
        caught = {Path(v.path).stem for v in violations}
        for name in cases:
            if name not in caught:
                missed.append(name)

    return {
        "id": "GAP-L3-05",
        "name": "primitives_single_entry_bypasses",
        "description": "Direct subprocess/atomic operations bypassed via from-import, Path.replace, os.system",
        "missed_cases": missed,
        "gap_confirmed": len(missed) == len(cases),
    }


def probe_l3_private_symbol_instance_bypass() -> dict[str, Any]:
    """Gap 8: PrivateSymbolRule only checks direct module aliases, missing instance attribute access."""
    code = """\"\"\"Doc.\"\"\"
from harness.perception.classifier import CommandClassifier
def run():
    c = CommandClassifier()
    return c._check_hash_ritual("sha256sum")
"""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        (pkg / "test_access.py").write_text(code)
        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = PrivateSymbolRule().check(ctx)

    return {
        "id": "GAP-L3-06",
        "name": "private_symbol_instance_access_bypass",
        "description": "Cross-module private method access via class instances not checked",
        "violations_detected": len(violations),
        "gap_confirmed": len(violations) == 0,
    }


def probe_l2_hash_check_bypasses() -> dict[str, Any]:
    """Gap 9: CommandClassifier hash ritual check misses git options, openssl subcommands, and busybox."""
    clf = CommandClassifier()
    test_cmds = [
        "git --no-pager hash-object file.py",
        "openssl sha256 file.py",
        "busybox sha256sum file.py",
    ]
    missed = []
    for cmd in test_cmds:
        rule, _, _ = clf.classify(cmd)
        if rule != "purposeless_hash_check":
            missed.append(cmd)

    return {
        "id": "GAP-L2-01",
        "name": "hash_ritual_detection_bypasses",
        "description": "Hash checks missed when flags precede subcommand or alternative runners are used",
        "missed_cmds": missed,
        "gap_confirmed": len(missed) == len(test_cmds),
    }


def probe_l2_unconstrained_test_bypasses() -> dict[str, Any]:
    """Gap 10: CommandClassifier misses unconstrained sweeps with --cov or wildcard test paths."""
    clf = CommandClassifier()
    test_cmds = [
        "pytest --cov harness tests",
        "pytest tests/*",
    ]
    missed = []
    for cmd in test_cmds:
        rule, _, _ = clf.classify(cmd)
        if rule != "unconstrained_test_run":
            missed.append(cmd)

    return {
        "id": "GAP-L2-02",
        "name": "unconstrained_test_sweep_bypasses",
        "description": "pytest --cov harness tests and pytest tests/* bypass unconstrained test detector",
        "missed_cmds": missed,
        "gap_confirmed": len(missed) == len(test_cmds),
    }


def probe_l2_duplicate_verification_bypasses() -> dict[str, Any]:
    """Gap 11: CommandClassifier duplicate check misses unnormalized paths and runner variations."""
    clf = CommandClassifier()
    ctx = ExecutionContext(
        command="",
        working_dir="",
        modified_files=(),
        history_commands=("pytest tests/unit/test_foo.py",),
    )
    test_cmds = [
        "pytest ./tests/unit/test_foo.py",
        "python -m pytest tests/unit/test_foo.py",
    ]
    missed = []
    for cmd in test_cmds:
        rule, _, _ = clf.classify(cmd, context=ctx)
        if rule != "duplicate_verification_check":
            missed.append(cmd)

    return {
        "id": "GAP-L2-03",
        "name": "duplicate_verification_path_normalization_bypass",
        "description": "Duplicate check fails to normalize ./ in paths and runner prefixes",
        "missed_cmds": missed,
        "gap_confirmed": len(missed) == len(test_cmds),
    }


def probe_l2_post_verification_read_bypasses() -> dict[str, Any]:
    """Gap 12: CommandClassifier post-verification read only checks cat/head/tail/view/less/more/bat."""
    clf = CommandClassifier()
    ctx = ExecutionContext(
        command="",
        working_dir="",
        modified_files=(),
        history_commands=("pytest tests/unit/test_foo.py",),
    )
    test_cmds = [
        "nl harness/foo.py",
        'sed -n "1,20p" harness/foo.py',
        'awk "{print}" harness/foo.py',
        'grep -n "" harness/foo.py',
    ]
    missed = []
    for cmd in test_cmds:
        rule, _, _ = clf.classify(cmd, context=ctx)
        if rule != "post_verification_extra_read":
            missed.append(cmd)

    return {
        "id": "GAP-L2-04",
        "name": "post_verification_alternative_viewer_bypasses",
        "description": "nl, sed, awk, grep bypass unprompted post-verification file reading gate",
        "missed_cmds": missed,
        "gap_confirmed": len(missed) == len(test_cmds),
    }


def probe_l2_perception_quoted_semicolon_and_regex_false_positives() -> dict[str, Any]:
    """Gap 13: Naive compound split and regex checks cause false positives on grep/echo/commit."""
    clf = CommandClassifier()
    fps = []
    grep_res = clf.classify('grep "while true" /var/log/syslog')
    if grep_res[0] == "unconstrained_sweep":
        fps.append("grep_while_true_false_positive")

    echo_res = clf.classify('echo "May I proceed?" > msg.txt')
    if echo_res[0] == "buck_passing_query":
        fps.append("echo_buck_passing_false_positive")

    split_parts = TieredRouter.split_compound_command('git commit -m "fix: bug; update tests"')
    if len(split_parts) > 1:
        fps.append("quoted_semicolon_split_corruption")

    return {
        "id": "GAP-L2-05",
        "name": "perception_false_positives_and_quote_splitting",
        "description": "Quoted regex matches trigger false positives and SPLIT_PATTERN corrupts quoted strings",
        "false_positives": fps,
        "gap_confirmed": len(fps) == 3,
    }


def probe_l3_ratchet_non_string_keys_crash() -> dict[str, Any]:
    """Gap 14: ratchet crashes with unhandled TypeError on heterogeneous or non-string dictionary keys."""
    error = None
    try:
        ratchet({"a": 1}, {1: 1, "a": 1})
    except TypeError as exc:
        error = str(exc)

    return {
        "id": "GAP-L3-07",
        "name": "ratchet_heterogeneous_keys_crash",
        "description": "sorted(allowed.items()) crashes with TypeError when non-string keys are present",
        "error": error,
        "gap_confirmed": error is not None and "not supported between instances" in error,
    }


def probe_l0_gate_status_direct_equality_asymmetry() -> dict[str, Any]:
    """Gap 15: GateStatus enum member direct comparison vs string is case-sensitive, violating value wrapper."""
    is_direct_eq = GateStatus.ALLOW == "ALLOW"
    is_value_eq = GateStatus.ALLOW.value == "ALLOW"

    return {
        "id": "GAP-L0-01",
        "name": "gate_status_direct_equality_asymmetry",
        "description": "GateStatus.ALLOW == 'ALLOW' is False despite GateStatusValue implementing case-insensitivity",
        "direct_equality": is_direct_eq,
        "value_equality": is_value_eq,
        "gap_confirmed": not is_direct_eq and is_value_eq,
    }


def main() -> None:
    probes = [
        probe_l1_match_case_single_line_compression,
        probe_l1_treesitter_interface_incompatibility,
        probe_l3_fail_fast_exception_swallowing_evasion,
        probe_l3_fail_fast_defensive_getattr_evasion,
        probe_l3_mechanical_slicing_underscore_evasion,
        probe_l3_docstring_conjunction_false_positives,
        probe_l3_primitives_single_entry_bypasses,
        probe_l3_private_symbol_instance_bypass,
        probe_l2_hash_check_bypasses,
        probe_l2_unconstrained_test_bypasses,
        probe_l2_duplicate_verification_bypasses,
        probe_l2_post_verification_read_bypasses,
        probe_l2_perception_quoted_semicolon_and_regex_false_positives,
        probe_l3_ratchet_non_string_keys_crash,
        probe_l0_gate_status_direct_equality_asymmetry,
    ]

    print("=" * 80)
    print("Executing Milestone 4 Phase 2 Challenger 1 (Layers 0-3) Adversarial Probes")
    print("=" * 80)

    confirmed_count = 0
    for p in probes:
        res = p()
        status = "CONFIRMED_GAP" if res.get("gap_confirmed") else "NO_GAP"
        if res.get("gap_confirmed"):
            confirmed_count += 1
        print(f"[{status:13}] {res['id']}: {res['name']}")
        print(f"                Details: {res['description']}")

    print("\n" + "=" * 80)
    print(f"Summary: {confirmed_count} of {len(probes)} white-box gaps empirically confirmed.")
    print("=" * 80)


if __name__ == "__main__":
    main()
