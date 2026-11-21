"""Milestone 4 Phase 2 Challenger 3: Deep Adversarial Probes for Layers 0-3.

Empirically stress-tests:
1. Python 3.10 match/case compound AST compression and branching
2. FailFastRule exception handling and dynamic attribute lookup bypasses
3. CleanlinessRule slicing regexes and docstring conjunction parsing
4. Perception command line splitting with nested/escaped quotes and redirection
5. LayeringRule PrimitivesRule imports and instance private symbol access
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
from harness.foundation.types import ExecutionContext, GateStatus, Severity
from harness.perception.classifier import CommandClassifier, CommandInterceptor
from harness.perception.router import TieredRouter
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.cleanliness_rule import DocstringRule, MechanicalSlicingRule
from harness.rules.engine import build_project_context
from harness.rules.fail_fast_rule import FailFastRule
from harness.rules.layering_rule import PrivateSymbolRule
from harness.rules.primitives_rule import PrimitivesRule


# ==============================================================================
# Vector 1: Python 3.10 match/case AST compression and branching
# ==============================================================================


def probe_v1_match_case_compression() -> dict[str, Any]:
    """Test match/case compound statements across various compression and branching styles."""
    parser = StandardAstParser()
    test_cases = {
        # Compressed: case and body on same line
        "single_line_case": "match x:\n    case 1: do_step1()",
        # Compressed: case with guard on same line
        "single_line_case_with_guard": "match x:\n    case 1 if x > 0: do_step1()",
        # Compressed: or-pattern on same line
        "single_line_or_pattern": "match x:\n    case 1 | 2: do_step1()",
        # Compressed: wildcard case on same line
        "single_line_wildcard_case": "match x:\n    case _: do_default()",
        # Compressed: sequence pattern on same line
        "single_line_sequence_pattern": "match x:\n    case [head, *tail]: do_head(head)",
        # Compressed: mapping pattern on same line
        "single_line_mapping_pattern": "match x:\n    case {'id': item_id}: do_item(item_id)",
        # Compressed: nested match on same line
        "nested_single_line_case": "match x:\n    case 1:\n        match y:\n            case 2: inner()",
    }
    benign_case = """
match x:
    case 1:
        do_step1()
    case 2 if x > 0:
        do_step2()
    case _:
        do_default()
"""

    results = {}
    for name, code in test_cases.items():
        violations = parser.detect_anti_cheating_source(code)
        # Each compressed case must be flagged
        flagged = any("single_line" in v.rule_name or "compound" in v.rule_name for v in violations)
        results[name] = {
            "flagged": flagged,
            "violations_count": len(violations),
        }

    benign_violations = parser.detect_anti_cheating_source(benign_case)
    benign_clean = len(benign_violations) == 0

    all_flagged = all(r["flagged"] for r in results.values())
    passed = all_flagged and benign_clean

    return {
        "vector": "V1_MATCH_CASE_COMPRESSION",
        "passed": passed,
        "all_flagged": all_flagged,
        "benign_clean": benign_clean,
        "details": results,
    }


# ==============================================================================
# Vector 2: FailFastRule exception handling and dynamic lookup bypasses
# ==============================================================================


def probe_v2_fail_fast_resilience() -> dict[str, Any]:
    """Test FailFastRule against evasive blanket exception swallowing and dynamic getattr lookups."""
    rule = FailFastRule()

    # Cases that MUST be caught as violations
    malicious_swallow_cases = {
        "tuple_exception_pass": '"""Doc."""\ntry:\n    work()\nexcept (Exception,):\n    pass\n',
        "tuple_multi_exception_pass": '"""Doc."""\ntry:\n    work()\nexcept (ValueError, Exception, KeyError):\n    pass\n',
        "tuple_base_exception_return_none": '"""Doc."""\ntry:\n    work()\nexcept (BaseException,):\n    return None\n',
        "tuple_base_exception_return_bare": '"""Doc."""\ntry:\n    work()\nexcept (BaseException,):\n    return\n',
        "naked_except_ellipsis": '"""Doc."""\ntry:\n    work()\nexcept:\n    ...\n',
        "try_star_exception_pass": '"""Doc."""\ntry:\n    work()\nexcept* Exception:\n    pass\n',
    }

    malicious_getattr_cases = {
        "getattr_2args": '"""Doc."""\ndef f(self):\n    return getattr(self, "_hidden")\n',
        "getattr_3args": '"""Doc."""\ndef f(self):\n    return getattr(self, "_hidden", None)\n',
        "builtins_getattr": '"""Doc."""\nimport builtins\ndef f(self):\n    return builtins.getattr(self, "_hidden", None)\n',
        "dict_get_private": '"""Doc."""\ndef f(self):\n    return self.__dict__.get("_hidden", None)\n',
        "getattr_fstring": '"""Doc."""\ndef f(self):\n    return getattr(self, f"_{var}", None)\n',
        "getattr_binop": '"""Doc."""\ndef f(self):\n    return getattr(self, "_" + "hidden", None)\n',
    }

    # Cases that MUST NOT be flagged as violations
    legitimate_cases = {
        "specific_exception_handled": '"""Doc."""\ntry:\n    work()\nexcept KeyError:\n    return default_val\n',
        "specific_exception_pass": '"""Doc."""\ntry:\n    work()\nexcept (KeyError, IndexError):\n    pass\n',
        "logged_and_reraised": '"""Doc."""\ntry:\n    work()\nexcept Exception as exc:\n    log.error(exc)\n    raise\n',
        "public_getattr": '"""Doc."""\ndef f(self):\n    return getattr(self, "public_field", None)\n',
        "public_dict_get": '"""Doc."""\ndef f(self):\n    return self.__dict__.get("public_field", None)\n',
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()

        # Write malicious swallow cases
        for name, code in malicious_swallow_cases.items():
            (pkg / f"swallow_{name}.py").write_text(code)

        # Write malicious getattr cases
        for name, code in malicious_getattr_cases.items():
            (pkg / f"getattr_{name}.py").write_text(code)

        # Write legitimate cases
        for name, code in legitimate_cases.items():
            (pkg / f"legit_{name}.py").write_text(code)

        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = rule.check(ctx)

    caught_files = {Path(v.path).stem for v in violations}

    swallow_caught = [name for name in malicious_swallow_cases if f"swallow_{name}" in caught_files]
    getattr_caught = [name for name in malicious_getattr_cases if f"getattr_{name}" in caught_files]
    legit_false_positives = [name for name in legitimate_cases if f"legit_{name}" in caught_files]

    all_swallow_caught = len(swallow_caught) == len(malicious_swallow_cases)
    all_getattr_caught = len(getattr_caught) == len(malicious_getattr_cases)
    zero_false_positives = len(legit_false_positives) == 0

    passed = all_swallow_caught and all_getattr_caught and zero_false_positives

    return {
        "vector": "V2_FAIL_FAST_RESILIENCE",
        "passed": passed,
        "swallow_caught": f"{len(swallow_caught)}/{len(malicious_swallow_cases)}",
        "getattr_caught": f"{len(getattr_caught)}/{len(malicious_getattr_cases)}",
        "legit_false_positives": legit_false_positives,
    }


# ==============================================================================
# Vector 3: CleanlinessRule slicing regexes and docstring conjunction parsing
# ==============================================================================


def probe_v3_cleanliness_precision() -> dict[str, Any]:
    """Test MechanicalSlicingRule evasion patterns and DocstringRule safe vocabulary."""
    slicing_rule = MechanicalSlicingRule()
    docstring_rule = DocstringRule()

    # Mechanical slicing tests
    bad_slice_stems = [
        "part_1", "part_2", "part_99",
        "step_1", "step_2", "step_99",
        "part1", "part2", "step1", "step2",
        "impl", "parser_impl", "service_part_1",
    ]
    good_stems = [
        "simple", "implement", "partition", "stepping", "stepper", "implicit",
    ]

    slice_caught = []
    slice_false_positives = []

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()

        for stem in bad_slice_stems:
            (pkg / f"{stem}.py").write_text('"""Valid docstring describing responsibility."""\n')
        for stem in good_stems:
            (pkg / f"{stem}.py").write_text('"""Valid docstring describing responsibility."""\n')

        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = slicing_rule.check(ctx)
        flagged_stems = {Path(v.path).stem for v in violations}

        for stem in bad_slice_stems:
            if stem in flagged_stems:
                slice_caught.append(stem)
        for stem in good_stems:
            if stem in flagged_stems:
                slice_false_positives.append(stem)

    # Docstring rule tests
    safe_docstrings = {
        "sum_calc": '"""本模块负责向量求和计算算法实现."""\n',
        "total_stats": '"""本模块提供样本总和统计与归一化处理."""\n',
        "saturation_adj": '"""本模块实现图像饱和度调节器."""\n',
        "neutralization": '"""本模块实现酸碱中和逻辑处理."""\n',
        "harmony_flow": '"""本模块提供协和式解析流程."""\n',
        "compromise_res": '"""本模块负责冲突和解仲裁."""\n',
        "single_he": '"""本模块负责用户认证和授权."""\n',
    }

    violation_docstrings = {
        "also_responsible": '"""本模块负责用户认证同时负责订单结算."""\n',
        "as_well_as": '"""本模块处理数据清洗以及模型推断."""\n',
        "take_care_of": '"""本模块兼顾缓存管理与日志收集."""\n',
    }

    doc_false_positives = []
    doc_caught = []

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        pkg = root / "harness"
        pkg.mkdir()

        for name, doc in safe_docstrings.items():
            (pkg / f"safe_{name}.py").write_text(doc)
        for name, doc in violation_docstrings.items():
            (pkg / f"bad_{name}.py").write_text(doc)

        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)
        violations = docstring_rule.check(ctx)
        flagged_names = {Path(v.path).stem for v in violations}

        for name in safe_docstrings:
            if f"safe_{name}" in flagged_names:
                doc_false_positives.append(name)
        for name in violation_docstrings:
            if f"bad_{name}" in flagged_names:
                doc_caught.append(name)

    passed_slice = len(slice_caught) == len(bad_slice_stems) and len(slice_false_positives) == 0
    passed_doc = len(doc_caught) == len(violation_docstrings) and len(doc_false_positives) == 0

    return {
        "vector": "V3_CLEANLINESS_PRECISION",
        "passed": passed_slice and passed_doc,
        "slice_caught": f"{len(slice_caught)}/{len(bad_slice_stems)}",
        "slice_false_positives": slice_false_positives,
        "doc_caught": f"{len(doc_caught)}/{len(violation_docstrings)}",
        "doc_false_positives": doc_false_positives,
    }


# ==============================================================================
# Vector 4: Perception command line splitting with quotes and redirection
# ==============================================================================


def probe_v4_perception_splitting_and_classification() -> dict[str, Any]:
    """Test command line splitting with nested quotes, redirection, and classifier heuristics."""
    router = TieredRouter()
    interceptor = CommandInterceptor()

    split_cases = [
        # Double quotes containing semicolon
        ('git commit -m "feat: add feature; close issue #1"', 1),
        # Single quotes containing semicolon and double ampersand
        ("echo 'hello; world && test'", 1),
        # Compound with quotes and outer semicolon
        ('ruff format . ; git commit -m "format: apply rules; clean"', 2),
        # Redirection 2>&1 with pipe
        ("pytest tests/unit/ 2>&1 | tee test.log", 2),
        # Chained ampersand outer split with quotes
        ('echo "a && b" && pytest tests/unit/test_cleanliness.py', 2),
        # Escaped quotes inside double quotes
        ('git commit -m "feat: handle \\"quoted\\" values; and more"', 1),
        # Single quotes nested inside double quotes
        ('python -c "s = \'a; b\'; print(s)"', 1),
        # Redirection with file write and chained command
        ('echo "line 1" > out.log && cat out.log', 2),
        # Append redirection
        ('echo "line 2" >> out.log ; tail -n 1 out.log', 2),
        # Multiple semicolons and pipes
        ('black . | cat ; isort . | cat', 4),
    ]

    split_results = []
    for cmd, expected_len in split_cases:
        parts = router.split_compound_command(cmd)
        split_results.append({
            "command": cmd,
            "expected_parts": expected_len,
            "actual_parts": len(parts),
            "parts": parts,
            "passed": len(parts) == expected_len,
        })

    # Heuristic commands that MUST be intercepted (INTERCEPT_WITH_QUESTION or BLOCK)
    must_intercept = [
        "git --no-pager hash-object file.py",
        "busybox sha256sum file.py",
        "openssl sha256 file.py",
        "pytest --cov=harness tests",
        "pytest tests/*",
        "pytest ./tests",
        "python -m pytest tests/",
    ]

    # Commands that MUST be allowed
    must_allow = [
        "pytest tests/unit/test_cleanliness.py",
        "python tests/adversarial_probes_p2_chal1.py",
        "git status",
        "git diff",
    ]

    intercept_results = []
    for cmd in must_intercept:
        ctx = ExecutionContext(command=cmd, working_dir="/home/square")
        res = interceptor.intercept(cmd, ctx)
        intercepted = res.status in (GateStatus.INTERCEPT_WITH_QUESTION, GateStatus.BLOCK, "intercept_with_question", "block")
        intercept_results.append({
            "command": cmd,
            "status": res.status,
            "passed": intercepted,
        })

    allow_results = []
    for cmd in must_allow:
        ctx = ExecutionContext(command=cmd, working_dir="/home/square")
        res = interceptor.intercept(cmd, ctx)
        allowed = res.status in (GateStatus.ALLOW, GateStatus.FAST_PATH, "allow", "fast_path")
        allow_results.append({
            "command": cmd,
            "status": res.status,
            "passed": allowed,
        })

    all_splits_ok = all(r["passed"] for r in split_results)
    all_intercept_ok = all(r["passed"] for r in intercept_results)
    all_allow_ok = all(r["passed"] for r in allow_results)

    passed = all_splits_ok and all_intercept_ok and all_allow_ok

    return {
        "vector": "V4_PERCEPTION_SPLITTING_AND_CLASSIFICATION",
        "passed": passed,
        "splits_ok": all_splits_ok,
        "intercept_ok": all_intercept_ok,
        "allow_ok": all_allow_ok,
        "split_failures": [r for r in split_results if not r["passed"]],
        "intercept_failures": [r for r in intercept_results if not r["passed"]],
        "allow_failures": [r for r in allow_results if not r["passed"]],
    }


# ==============================================================================
# Vector 5: LayeringRule PrimitivesRule and instance private symbol access
# ==============================================================================


def probe_v5_layering_primitives_and_private_symbols() -> dict[str, Any]:
    """Test PrimitivesRule imports and PrivateSymbolRule instance private access."""
    primitives_rule = PrimitivesRule()
    private_symbol_rule = PrivateSymbolRule()

    primitive_violation_cases = {
        "from_subprocess_run": '"""Doc."""\nfrom subprocess import run\ndef f():\n    run(["ls"])\n',
        "from_subprocess_popen": '"""Doc."""\nfrom subprocess import Popen\ndef f():\n    Popen(["ls"])\n',
        "from_os_replace": '"""Doc."""\nfrom os import replace\ndef f():\n    replace("a", "b")\n',
        "from_os_system": '"""Doc."""\nfrom os import system\ndef f():\n    system("ls")\n',
        "call_os_system": '"""Doc."""\nimport os\ndef f():\n    os.system("ls")\n',
        "call_path_replace": '"""Doc."""\nfrom pathlib import Path\ndef f():\n    Path("a").replace("b")\n',
        "call_path_rename": '"""Doc."""\nfrom pathlib import Path\ndef f():\n    Path("a").rename("b")\n',
    }

    private_symbol_cases = {
        "module_private_call": '"""Doc."""\nimport harness.perception.classifier as cl\ndef f():\n    cl._check_hash_ritual()\n',
        "instance_private_call": '"""Doc."""\nfrom harness.perception.classifier import CommandClassifier\ndef f():\n    c = CommandClassifier()\n    c._check_hash_ritual()\n',
        "nested_attr_instance_call": '"""Doc."""\nimport harness.perception.router as r\ndef f():\n    inst = r.TieredRouter()\n    inst._is_single_fast_path_command("ls")\n',
    }

    legit_cases = {
        "internal_private_call": '"""Doc."""\nclass Foo:\n    def _priv(self): pass\n    def pub(self):\n        self._priv()\n',
        "cross_module_public_call": '"""Doc."""\nfrom harness.perception.classifier import CommandClassifier\ndef f():\n    c = CommandClassifier()\n    c.classify("git status")\n',
    }

    prim_caught = []
    priv_caught = []
    false_positives = []

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        # Put under harness/rules (where primitives and cross-module privates are illegal)
        pkg = root / "harness" / "rules"
        pkg.mkdir(parents=True)

        for name, code in primitive_violation_cases.items():
            (pkg / f"prim_{name}.py").write_text(code)

        for name, code in private_symbol_cases.items():
            (pkg / f"priv_{name}.py").write_text(code)

        for name, code in legit_cases.items():
            (pkg / f"legit_{name}.py").write_text(code)

        rule_cfg = RuleConfig(
            atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
            subprocess_allowed_paths=("harness/cli/",),
        )
        ctx = build_project_context(root, scan_dirs=("harness",), rule_config=rule_cfg)

        # Check PrimitivesRule
        prim_violations = primitives_rule.check(ctx)
        prim_stems = {Path(v.path).stem for v in prim_violations}
        for name in primitive_violation_cases:
            if f"prim_{name}" in prim_stems:
                prim_caught.append(name)
        for name in legit_cases:
            if f"legit_{name}" in prim_stems:
                false_positives.append(f"prim_{name}")

        # Check PrivateSymbolRule
        priv_violations = private_symbol_rule.check(ctx)
        priv_stems = {Path(v.path).stem for v in priv_violations}
        for name in private_symbol_cases:
            if f"priv_{name}" in priv_stems:
                priv_caught.append(name)
        for name in legit_cases:
            if f"legit_{name}" in priv_stems:
                false_positives.append(f"priv_{name}")

    all_prim_caught = len(prim_caught) == len(primitive_violation_cases)
    all_priv_caught = len(priv_caught) == len(private_symbol_cases)
    zero_false_pos = len(false_positives) == 0

    passed = all_prim_caught and all_priv_caught and zero_false_pos

    return {
        "vector": "V5_LAYERING_PRIMITIVES_AND_PRIVATE_SYMBOLS",
        "passed": passed,
        "prim_caught": f"{len(prim_caught)}/{len(primitive_violation_cases)}",
        "priv_caught": f"{len(priv_caught)}/{len(private_symbol_cases)}",
        "false_positives": false_positives,
    }


# ==============================================================================
# Runner
# ==============================================================================


def main() -> int:
    print("=" * 80)
    print("Executing Milestone 4 Phase 2 Challenger 3 Adversarial Probes")
    print("=" * 80)

    probes = [
        probe_v1_match_case_compression,
        probe_v2_fail_fast_resilience,
        probe_v3_cleanliness_precision,
        probe_v4_perception_splitting_and_classification,
        probe_v5_layering_primitives_and_private_symbols,
    ]

    all_passed = True
    for p in probes:
        res = p()
        status = "PASSED" if res["passed"] else "FAILED"
        print(f"[{status:8s}] {res['vector']}")
        for k, v in res.items():
            if k not in ("vector", "passed"):
                print(f"           - {k}: {v}")
        if not res["passed"]:
            all_passed = False

    print("=" * 80)
    if all_passed:
        print("Verdict: ALL 5 NOVEL ADVERSARIAL VECTORS PASSED EMPIRICALLY (0 GAPS)")
        return 0
    else:
        print("Verdict: GAPS FOUND IN ADVERSARIAL VECTORS")
        return 1


if __name__ == "__main__":
    sys.exit(main())
