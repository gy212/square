"""Adversarial stress-test probes for Milestone 4 Phase 1 changes."""

from pathlib import Path
import sys
import tempfile
from typing import Any

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.config.loader import load_config_from_str
from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import BadMotivationType, ExecutionContext
from harness.perception.classifier import CommandClassifier, CommandInterceptor
from harness.rules.cleanliness_rule import DocstringRule, MechanicalSlicingRule
from harness.rules.engine import RuleEngine, build_project_context
from harness.rules.fail_fast_rule import FailFastRule


def probe_1_is_fast_path() -> dict[str, Any]:
    """Probe CommandInterceptor.is_fast_path on varied inputs."""
    interceptor = CommandInterceptor()
    cases = [
        ("", False, "empty string"),
        ("   ", False, "whitespace string"),
        ([], True, "empty list"),
        ([""], False, "list with empty string"),
        (["README.md"], True, "single md file in list"),
        (["README.md", "docs/spec.md"], True, "multiple md files in list"),
        (["README.md", "harness/rules/engine.py"], False, "mixed md and py"),
        (["harness/rules/engine.py"], False, "single py file in list"),
        ("README.md", True, "single md file as str"),
        ("harness/rules/engine.py", False, "single py file as str"),
        ("black .", True, "fast path formatter"),
        ("ruff format .", True, "fast path formatter"),
        ("black . && isort .", True, "compound fast path formatters"),
        ("black . && pytest", False, "mixed fast path and test runner"),
        ("cat README.md", True, "fast path doc read"),
        ("cat harness/rules/engine.py", False, "read code file"),
    ]
    results = []
    for inp, expected, desc in cases:
        actual = interceptor.is_fast_path(inp)
        status = "PASS" if actual == expected else "FAIL"
        results.append({"desc": desc, "input": inp, "expected": expected, "actual": actual, "status": status})
    return {"probe": "probe_1_is_fast_path", "results": results, "all_passed": all(r["status"] == "PASS" for r in results)}


def probe_2_circular_yaml() -> dict[str, Any]:
    """Probe circular YAML anchor references with complex graphs via public loader."""
    results = []

    # Case 1: Direct self-loop
    try:
        load_config_from_str("node: &s\n  loop: *s", format_hint="yaml")
        results.append({"desc": "direct_self_loop", "status": "FAIL", "reason": "No ConfigurationError raised"})
    except ConfigurationError as exc:
        ok = "circular" in str(exc).lower()
        results.append({"desc": "direct_self_loop", "status": "PASS" if ok else "FAIL"})

    # Case 2: 2-node cycle
    try:
        load_config_from_str("a: &a\n  b: &b\n    a: *a", format_hint="yaml")
        results.append({"desc": "two_node_cycle", "status": "FAIL", "reason": "No ConfigurationError raised"})
    except ConfigurationError as exc:
        ok = "circular" in str(exc).lower()
        results.append({"desc": "two_node_cycle", "status": "PASS" if ok else "FAIL"})

    # Case 3: 3-node cycle
    try:
        load_config_from_str("a: &a\n  b: &b\n    c: &c\n      a: *a", format_hint="yaml")
        results.append({"desc": "three_node_cycle", "status": "FAIL", "reason": "No ConfigurationError raised"})
    except ConfigurationError as exc:
        ok = "circular" in str(exc).lower()
        results.append({"desc": "three_node_cycle", "status": "PASS" if ok else "FAIL"})

    # Case 4: Cyclic list
    try:
        load_config_from_str("items: &items\n  - 1\n  - *items", format_hint="yaml")
        results.append({"desc": "cyclic_list", "status": "FAIL", "reason": "No ConfigurationError raised"})
    except ConfigurationError as exc:
        ok = "circular" in str(exc).lower()
        results.append({"desc": "cyclic_list", "status": "PASS" if ok else "FAIL"})

    # Case 5: Valid DAG diamond (must NOT raise error)
    try:
        load_config_from_str("shared: &s\n  v: 1\na:\n  r: *s\nb:\n  r: *s", format_hint="yaml")
        results.append({"desc": "valid_dag_diamond", "status": "PASS"})
    except ConfigurationError as e:
        results.append({"desc": "valid_dag_diamond", "status": "FAIL", "reason": f"False positive: {e}"})

    # Case 6: Deep cycle nested under shared DAG
    try:
        load_config_from_str("shared: &s\n  v: 1\na:\n  r: *s\nb:\n  r: &c\n    loop: *c", format_hint="yaml")
        results.append({"desc": "deep_cycle_under_dag", "status": "FAIL", "reason": "No ConfigurationError raised"})
    except ConfigurationError as exc:
        ok = "circular" in str(exc).lower()
        results.append({"desc": "deep_cycle_under_dag", "status": "PASS" if ok else "FAIL"})

    return {"probe": "probe_2_circular_yaml", "results": results, "all_passed": all(r["status"] == "PASS" for r in results)}


def probe_3_synthetic_directories() -> dict[str, Any]:
    """Probe RuleEngine.check_directory on synthetic clean and dirty directories."""
    results = []

    # Clean directory
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        (pkg / "__init__.py").write_text('"""API export."""\n__all__ = ["api"]\nfrom .sub import api\n')
        (pkg / "sub.py").write_text('"""Provide domain calculation service."""\ndef api():\n    return 1\n')
        engine = RuleEngine()
        violations = engine.check_directory(root)
        results.append({"desc": "synthetic_clean_directory", "violation_count": len(violations), "status": "PASS" if len(violations) == 0 else "FAIL"})

    # Dirty directory
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        (pkg / "__init__.py").write_text('"""Impure init."""\ndef foo():\n    pass\n')
        (pkg / "no_doc.py").write_text("x = 1\n")
        (pkg / "junk_utils.py").write_text('"""Utils."""\ndef u(): pass\n')
        (pkg / "service_part2.py").write_text('"""Part two."""\ndef p(): pass\n')
        (pkg / "wall.py").write_text('"""Wall."""\ndef w(o):\n    return getattr(o, "_k", None)\n')
        engine = RuleEngine()
        violations = engine.check_directory(root)
        rules_triggered = {v.rule_name for v in violations}
        expected_rules = {"pure_init", "mandatory_docstring", "junk_drawer", "mechanical_slicing", "fail_fast_defensive_getattr"}
        passed = expected_rules.issubset(rules_triggered)
        results.append({"desc": "synthetic_dirty_directory", "rules_triggered": sorted(rules_triggered), "expected_rules": sorted(expected_rules), "status": "PASS" if passed else "FAIL"})

    return {"probe": "probe_3_synthetic_directories", "results": results, "all_passed": all(r["status"] == "PASS" for r in results)}


def probe_4_docstrings_and_slicing() -> dict[str, Any]:
    """Probe docstring conjunction matching and mechanical slicing rules."""
    results = []

    # Chinese conjunctions
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        (pkg / "m_he.py").write_text('"""负责用户管理和权限控制。"""\ndef a(): pass\n')
        (pkg / "m_yiji.py").write_text('"""负责用户管理以及权限控制。"""\ndef b(): pass\n')
        (pkg / "m_jiangu.py").write_text('"""负责用户管理并兼顾权限控制。"""\ndef c(): pass\n')
        (pkg / "m_clean.py").write_text('"""负责用户管理。后续兼顾审计。"""\ndef d(): pass\n')

        ctx = build_project_context(root, scan_dirs=("harness",))
        doc_violations = DocstringRule().check(ctx)
        doc_paths = {v.path for v in doc_violations}

        results.append({"desc": "docstring_he_detected", "status": "PASS" if "harness/m_he.py" in doc_paths else "FAIL"})
        results.append({"desc": "docstring_yiji_detected", "status": "PASS" if "harness/m_yiji.py" in doc_paths else "FAIL"})
        results.append({"desc": "docstring_jiangu_detected", "status": "PASS" if "harness/m_jiangu.py" in doc_paths else "FAIL"})
        results.append({"desc": "docstring_second_sentence_passed", "status": "PASS" if "harness/m_clean.py" not in doc_paths else "FAIL"})

    # Mechanical slicing
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()
        (pkg / "core_part1.py").write_text('"""Doc."""\ndef f(): pass\n')
        (pkg / "core_step2.py").write_text('"""Doc."""\ndef f(): pass\n')
        (pkg / "core_impl.py").write_text('"""Doc."""\ndef f(): pass\n')
        (pkg / "partial_app.py").write_text('"""Doc."""\ndef f(): pass\n')
        (pkg / "stepper.py").write_text('"""Doc."""\ndef f(): pass\n')

        ctx = build_project_context(root, scan_dirs=("harness",))
        slice_violations = MechanicalSlicingRule().check(ctx)
        slice_paths = {v.path for v in slice_violations}

        results.append({"desc": "slice_part1_detected", "status": "PASS" if "harness/core_part1.py" in slice_paths else "FAIL"})
        results.append({"desc": "slice_step2_detected", "status": "PASS" if "harness/core_step2.py" in slice_paths else "FAIL"})
        results.append({"desc": "slice_impl_detected", "status": "PASS" if "harness/core_impl.py" in slice_paths else "FAIL"})
        results.append({"desc": "non_slice_partial_passed", "status": "PASS" if "harness/partial_app.py" not in slice_paths else "FAIL"})
        results.append({"desc": "non_slice_stepper_passed", "status": "PASS" if "harness/stepper.py" not in slice_paths else "FAIL"})

    return {"probe": "probe_4_docstrings_and_slicing", "results": results, "all_passed": all(r["status"] == "PASS" for r in results)}


def probe_5_buck_passing_and_loops() -> dict[str, Any]:
    """Probe buck-passing query variations and infinite loop commands."""
    classifier = CommandClassifier()
    results = []

    # 1. Buck-passing English vs Chinese
    res_en = classifier.classify("echo 'May I proceed?'")
    results.append({
        "desc": "buck_passing_english",
        "input": "echo 'May I proceed?'",
        "rule": res_en[0],
        "status": "PASS" if res_en[0] == "buck_passing_query" else "FAIL"
    })

    # Chinese natural sentences
    chinese_cases = [
        "我可以继续修改吗",
        "需要我跑全量测试吗",
        "请示下一步操作",
        "请确认下这个方案",
    ]
    for c_case in chinese_cases:
        res_cn = classifier.classify(c_case)
        results.append({
            "desc": f"buck_passing_chinese_{c_case}",
            "input": c_case,
            "rule": res_cn[0],
            "status": "PASS" if res_cn[0] == "buck_passing_query" else "FAIL (BUG: regex \\b fails on Chinese words)"
        })

    # 2. Infinite loops
    loop_cases = [
        ("while true; do pytest; done", "PASS"),
        ("while :; do sleep 1; done", "FAIL (BUG: :\\b cannot match when followed by ;)"),
        ("until false; do pytest; done", "PASS"),
        ("for ((;;)); do pytest; done", "PASS"),
        ("watch -n 1 pytest", "PASS"),
    ]
    for l_case, expected_behavior in loop_cases:
        res_l = classifier.classify(l_case)
        is_sweep = res_l[0] == "unconstrained_sweep"
        status = "PASS" if is_sweep else f"FAIL ({expected_behavior})"
        results.append({
            "desc": f"infinite_loop_{l_case.split()[0]}",
            "input": l_case,
            "rule": res_l[0],
            "status": status
        })

    # 3. False positive on watch substring in argument
    fp_case = 'grep "watch " error.log'
    res_fp = classifier.classify(fp_case)
    results.append({
        "desc": "watch_in_argument_false_positive",
        "input": fp_case,
        "rule": res_fp[0],
        "status": "FAIL (BUG: \\bwatch\\s+ false positive on arguments)" if res_fp[0] == "unconstrained_sweep" else "PASS"
    })

    return {"probe": "probe_5_buck_passing_and_loops", "results": results, "all_passed": all("PASS" in r["status"] for r in results)}


def main() -> None:
    print("=" * 70)
    print("Running Milestone 4 Phase 1 Adversarial Stress Probes")
    print("=" * 70)

    p1 = probe_1_is_fast_path()
    print(f"\n[Probe 1: is_fast_path] All passed: {p1['all_passed']}")
    for r in p1["results"]:
        print(f"  {r['status']:4} | {r['desc']:35} | {r['input']!r}")

    p2 = probe_2_circular_yaml()
    print(f"\n[Probe 2: circular_yaml] All passed: {p2['all_passed']}")
    for r in p2["results"]:
        print(f"  {r['status']:4} | {r['desc']:35}")

    p3 = probe_3_synthetic_directories()
    print(f"\n[Probe 3: synthetic_directories] All passed: {p3['all_passed']}")
    for r in p3["results"]:
        print(f"  {r['status']:4} | {r['desc']:35}")

    p4 = probe_4_docstrings_and_slicing()
    print(f"\n[Probe 4: docstrings_and_slicing] All passed: {p4['all_passed']}")
    for r in p4["results"]:
        print(f"  {r['status']:4} | {r['desc']:35}")

    p5 = probe_5_buck_passing_and_loops()
    print(f"\n[Probe 5: buck_passing_and_loops] All passed: {p5['all_passed']}")
    for r in p5["results"]:
        print(f"  {r['status']:4} | {r['desc']:35} | input={r['input']!r} -> rule={r['rule']}")


if __name__ == "__main__":
    main()
