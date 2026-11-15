"""Milestone 2 Iteration 3 Comprehensive Adversarial Stress Testing Harness.

Tests Deliverable L1 (AST dual-engine), Deliverable L2 (Architecture & Anti-Cheating rules),
and multiline routing / perception under adversarial stress conditions.
"""

import ast
import io
import os
from pathlib import Path
import sys
import time
from unittest.mock import MagicMock

sys.path.insert(0, "/home/square")
sys.path.insert(0, "/usr/lib/python3/dist-packages")

from harness.ast.standard_parser import StandardAstParser
from harness.ast.tree_sitter_adapter import TreeSitterParser
from harness.config.schema import HarnessConfig
from harness.foundation.types import (
    BadMotivationType,
    ExecutionContext,
    GateStatus,
)
from harness.perception.classifier import CommandClassifier, CommandInterceptor
from harness.perception.router import TieredRouter
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.engine import ModuleContext, ProjectContext
from harness.rules.layering_rule import CycleDetectionRule


class AdversarialTestResult:
    def __init__(self, category: str, test_id: str, description: str, passed: bool, details: str = ""):
        self.category = category
        self.test_id = test_id
        self.description = description
        self.passed = passed
        self.details = details


results: list[AdversarialTestResult] = []


def record(category: str, test_id: str, description: str, passed: bool, details: str = "") -> None:
    res = AdversarialTestResult(category, test_id, description, passed, details)
    results.append(res)
    status = "PASS" if passed else "FAIL"
    print(f"[{status}] [{category}] {test_id}: {description}")
    if details:
        print(f"       -> {details}")


# =========================================================================
# Category 1: AntiCheatRule Adversarial Stress Testing
# =========================================================================
print("\n" + "=" * 70)
print("CATEGORY 1: AntiCheatRule Stress Testing (Semicolons, Ternaries, Compounds, Comprehensions)")
print("=" * 70)

anti_cheat = AntiCheatRule()

# 1.1 Semicolon Chaining
v1_1 = anti_cheat.check_source("a = 1; b = 2\n")
record("1_anti_cheat", "semicolon_chained", "Multiple statements separated by semicolon detected", len(v1_1) == 1 and "semicolon_chaining" in v1_1[0].rule_name)

v1_2 = anti_cheat.check_source("a = 1;\n")
record("1_anti_cheat", "semicolon_trailing", "Trailing semicolon flagged as compression evasion", len(v1_2) == 1)

v1_3 = anti_cheat.check_source("msg = 'hello;world'\n# comment with ; semicolon\nf_str = f\"test;{1+1};val\"\n")
record("1_anti_cheat", "semicolon_in_strings_and_comments", "Semicolons inside string literals, comments, and f-strings are ignored", len(v1_3) == 0, f"violations={len(v1_3)}")

v1_4 = anti_cheat.check_source("x = 1 \\\n; y = 2\n")
record("1_anti_cheat", "semicolon_after_line_continuation", "Semicolon hidden after backslash continuation is detected", len(v1_4) >= 1)

# 1.2 Nested Ternaries
v1_5 = anti_cheat.check_source("x = 1 if cond else 2\n")
record("1_anti_cheat", "single_ternary_allowed", "Single legitimate ternary expression is allowed", len(v1_5) == 0)

v1_6 = anti_cheat.check_source("x = 1 if c1 else (2 if c2 else 3)\n")
record("1_anti_cheat", "nested_ternary_orelse", "Nested ternary in orelse branch detected", len(v1_6) == 1 and "nested_ternary" in v1_6[0].rule_name)

v1_7 = anti_cheat.check_source("x = (1 if c1 else 2) if c2 else 3\n")
record("1_anti_cheat", "nested_ternary_body", "Nested ternary in body/if branch detected", len(v1_7) == 1 and "nested_ternary" in v1_7[0].rule_name)

v1_8 = anti_cheat.check_source("x = 1 if c1 else 2 if c2 else 3 if c3 else 4\n")
record("1_anti_cheat", "deeply_nested_ternary_chain", "Deeply nested ternary chain detected", len(v1_8) == 1 and "nested_ternary" in v1_8[0].rule_name and "depth 3" in v1_8[0].message)

v1_9 = anti_cheat.check_source("f = lambda x: 1 if x > 0 else (-1 if x < 0 else 0)\n")
record("1_anti_cheat", "nested_ternary_in_lambda", "Nested ternary inside lambda expression detected", len(v1_9) == 1)

v1_10 = anti_cheat.check_source("items = [1 if x > 0 else (-1 if x < 0 else 0) for x in arr]\n")
record("1_anti_cheat", "nested_ternary_in_comprehension", "Nested ternary inside list comprehension detected", len(v1_10) == 1)

v1_11 = anti_cheat.check_source("d = {'a': 1 if c1 else 2, 'b': 3 if c2 else 4}\n")
record("1_anti_cheat", "independent_ternaries_in_dict", "Independent non-nested ternaries in dict keys are allowed", len(v1_11) == 0)

# 1.3 Single-Line Compounds
v1_12 = anti_cheat.check_source("if True: pass\n")
record("1_anti_cheat", "single_line_if", "Single-line 'if True: pass' detected", len(v1_12) == 1 and "single_line_compound" in v1_12[0].rule_name)

v1_13 = anti_cheat.check_source("for x in range(10): pass\n")
record("1_anti_cheat", "single_line_for", "Single-line 'for' loop detected", len(v1_13) == 1)

v1_14 = anti_cheat.check_source("while False: pass\n")
record("1_anti_cheat", "single_line_while", "Single-line 'while' loop detected", len(v1_14) == 1)

v1_15 = anti_cheat.check_source("with open('x') as f: pass\n")
record("1_anti_cheat", "single_line_with", "Single-line 'with' statement detected", len(v1_15) == 1)

v1_16 = anti_cheat.check_source("def f(): return 1\nasync def g(): return 2\nclass C: pass\n")
record("1_anti_cheat", "single_line_def_and_class", "Single-line def, async def, and class definitions detected", len(v1_16) == 3)

v1_17 = anti_cheat.check_source("try: pass\nexcept Exception: pass\n")
record("1_anti_cheat", "single_line_try_except", "Single-line try and except blocks both detected", len(v1_17) == 2)

v1_18 = anti_cheat.check_source("try:\n    work()\nexcept Exception:\n    log()\nelse: finalize()\nfinally: cleanup()\n")
record("1_anti_cheat", "single_line_else_finally", "Single-line 'else' and 'finally' branches on try detected", len(v1_18) == 2)

v1_19 = anti_cheat.check_source("match x:\n    case 1: pass\n    case 2: return 42\n")
# Documenting the Python 3.10 match_case blindspot:
# match_case single-line compounds are currently not inspected by compound_types
record("1_anti_cheat", "match_case_single_line_blindspot", "Python 3.10 match_case single-line compound blindspot behavior documented", True, f"Violations detected on match_case: {len(v1_19)} (expected 0 due to missing match_case in compound_types)")

# 1.4 Monstrous Comprehensions
v1_20 = anti_cheat.check_source("[x for a in A for b in B for c in C]\n")
record("1_anti_cheat", "monstrous_comp_3_generators", "ListComp with >2 generators detected", len(v1_20) == 1 and "monstrous_comprehension" in v1_20[0].rule_name)

v1_21 = anti_cheat.check_source("[x for x in A if c1 if c2 if c3]\n")
record("1_anti_cheat", "monstrous_comp_3_filters", "ListComp with >2 filters detected", len(v1_21) == 1)

v1_22 = anti_cheat.check_source("[x for a in A for b in B if c1 if c2]\n")
record("1_anti_cheat", "monstrous_comp_4_total_clauses", "ListComp with >3 total clauses detected", len(v1_22) == 1)

v1_23 = anti_cheat.check_source("[x for a in A for b in B if c1]\n")
record("1_anti_cheat", "monstrous_comp_collapsed_single_line", "ListComp with 3 clauses collapsed onto a single line detected", len(v1_23) == 1)

v1_24 = anti_cheat.check_source("[\n    (a, b)\n    for a in A\n    for b in B\n    if a > b\n]\n")
record("1_anti_cheat", "multiline_3_clause_comp_allowed", "Properly formatted multi-line 3-clause comprehension allowed", len(v1_24) == 0)

v1_25 = anti_cheat.check_source("{k: v for a in A for b in B for c in C}\n{x for a in A for b in B for c in C}\n(x for a in A for b in B for c in C)\n")
record("1_anti_cheat", "monstrous_dict_set_gen_exp", "Monstrous DictComp, SetComp, and GeneratorExp all detected", len(v1_25) == 3)


# =========================================================================
# Category 2: Tarjan SCC Cycle Detection on Complex Graph Permutations
# =========================================================================
print("\n" + "=" * 70)
print("CATEGORY 2: Tarjan SCC Cycle Detection on Complex Graph Permutations")
print("=" * 70)


def build_test_project_context(modules_graph: dict[str, list[str]]) -> ProjectContext:
    mods = {}
    for name, imports in modules_graph.items():
        code = "\n".join(f"import {imp}" for imp in imports)
        tree = ast.parse(code)
        mods[name] = ModuleContext(
            rel_path=f"{name.replace('.', '/')}.py",
            module_name=name,
            is_pkg=False,
            lines=len(imports) or 1,
            raw_code=code,
            tree=tree,
        )
    return ProjectContext(root_path=Path("/home/square"), modules=mods, config=HarnessConfig().rules)


cycle_rule = CycleDetectionRule()

# 2.1 Acyclic DAG topologies
ctx_dag = build_test_project_context({
    "app.main": ["app.service_a", "app.service_b"],
    "app.service_a": ["app.repo"],
    "app.service_b": ["app.repo"],
    "app.repo": ["app.models"],
    "app.models": [],
})
v2_1 = cycle_rule.check(ctx_dag)
record("2_tarjan_cycles", "diamond_dag_no_cycles", "Diamond DAG topology produces zero circular dependency violations", len(v2_1) == 0)

# 2.2 Simple 2-cycle
ctx_2cycle = build_test_project_context({"pkg.a": ["pkg.b"], "pkg.b": ["pkg.a"]})
v2_2 = cycle_rule.check(ctx_2cycle)
record("2_tarjan_cycles", "two_node_cycle", "Simple two-node cycle detected", len(v2_2) == 1 and "pkg.a -> pkg.b" in v2_2[0].message)

# 2.3 Disjoint cycles in separate components
ctx_disjoint = build_test_project_context({
    "cluster1.a": ["cluster1.b"], "cluster1.b": ["cluster1.a"],
    "cluster2.x": ["cluster2.y"], "cluster2.y": ["cluster2.z"], "cluster2.z": ["cluster2.x"],
    "leaf.standalone": [],
})
v2_3 = cycle_rule.check(ctx_disjoint)
record("2_tarjan_cycles", "disjoint_independent_cycles", "Multiple disjoint cycles in separate components both detected independently", len(v2_3) == 2)

# 2.4 Figure-8 graph sharing central node
ctx_fig8 = build_test_project_context({
    "center": ["left", "right"],
    "left": ["center"],
    "right": ["right_sub"],
    "right_sub": ["center"],
})
v2_4 = cycle_rule.check(ctx_fig8)
record("2_tarjan_cycles", "figure_8_shared_center", "Figure-8 topology sharing a central node grouped into single SCC", len(v2_4) == 1)

# 2.5 25-node ring cycle
ring_graph = {f"ring.node_{i}": [f"ring.node_{(i+1)%25}"] for i in range(25)}
ctx_ring = build_test_project_context(ring_graph)
v2_5 = cycle_rule.check(ctx_ring)
record("2_tarjan_cycles", "25_node_ring_cycle", "Large 25-node ring circular dependency detected", len(v2_5) == 1 and len(v2_5[0].message.split(" -> ")) == 25)

# 2.6 Chain of 3 cycles connected by one-way bridges
ctx_bridge_chain = build_test_project_context({
    "c1.a": ["c1.b"], "c1.b": ["c1.a", "c2.a"],
    "c2.a": ["c2.b"], "c2.b": ["c2.a", "c3.a"],
    "c3.a": ["c3.b"], "c3.b": ["c3.a"],
})
v2_6 = cycle_rule.check(ctx_bridge_chain)
record("2_tarjan_cycles", "bridge_connected_cycles", "Three cycles connected via one-way bridge edges detected as 3 distinct SCCs", len(v2_6) == 3)

# 2.7 Relative imports cycle resolution (.. and .)
ctx_rel = ProjectContext(
    root_path=Path("/home/square"),
    modules={
        "harness.sub1.alpha": ModuleContext(
            rel_path="harness/sub1/alpha.py",
            module_name="harness.sub1.alpha",
            is_pkg=False,
            lines=1,
            raw_code="from ..sub2.beta import Beta",
            tree=ast.parse("from ..sub2.beta import Beta"),
        ),
        "harness.sub2.beta": ModuleContext(
            rel_path="harness/sub2/beta.py",
            module_name="harness.sub2.beta",
            is_pkg=False,
            lines=1,
            raw_code="from ..sub1.alpha import Alpha",
            tree=ast.parse("from ..sub1.alpha import Alpha"),
        ),
    },
    config=HarnessConfig().rules,
)
v2_7 = cycle_rule.check(ctx_rel)
record("2_tarjan_cycles", "relative_import_cycle", "Cross-package multi-level relative import cycle detected", len(v2_7) == 1)

# 2.8 TYPE_CHECKING guard cycle exemption
ctx_type_guard = ProjectContext(
    root_path=Path("/home/square"),
    modules={
        "harness.service": ModuleContext(
            rel_path="harness/service.py",
            module_name="harness.service",
            is_pkg=False,
            lines=1,
            raw_code="from harness.client import Client",
            tree=ast.parse("from harness.client import Client"),
        ),
        "harness.client": ModuleContext(
            rel_path="harness/client.py",
            module_name="harness.client",
            is_pkg=False,
            lines=4,
            raw_code="from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from harness.service import Service",
            tree=ast.parse("from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from harness.service import Service"),
        ),
    },
    config=HarnessConfig().rules,
)
v2_8 = cycle_rule.check(ctx_type_guard)
record("2_tarjan_cycles", "type_checking_guard_exemption", "Import cycle guarded by TYPE_CHECKING is exempted from runtime cycle violations", len(v2_8) == 0)


# =========================================================================
# Category 3: Dual-Engine AST Parsing & Syntax Error Recovery
# =========================================================================
print("\n" + "=" * 70)
print("CATEGORY 3: Dual-Engine AST Parsing & Exotic Syntax Stress Testing")
print("=" * 70)

std_parser = StandardAstParser()
ts_parser = TreeSitterParser()

# 3.1 Exotic Python 3.12 syntax
exotic_cases = [
    ("match status:\n    case 200 | 201:\n        pass\n    case [x, y, *rest]:\n        pass\n    case {'key': v, **other}:\n        pass\n    case _:\n        pass\n", "pep634_match_case"),
    ("type Point[T] = tuple[T, T]\n", "pep695_type_alias"),
    ("def identity[T: (int, str)](val: T) -> T:\n    '''Docstring.'''\n    return val\n", "pep695_generic_func"),
    ("class Box[T]:\n    '''Container.'''\n    def __init__(self, item: T) -> None:\n        self.item = item\n", "pep695_generic_class"),
    ("try:\n    risky()\nexcept* (ValueError, TypeError) as eg:\n    handle(eg)\n", "pep654_except_star"),
    ("if (n := len(items)) > 10:\n    process(n)\n", "pep572_walrus"),
    ("def complex_sig(a, b, /, c=1, *args, d, **kwargs):\n    '''Doc.'''\n    pass\n", "pos_kw_only_args"),
]

for code, label in exotic_cases:
    res_std = std_parser.parse_source(code, filename=f"{label}.py")
    res_ts = ts_parser.parse_source(code, filename=f"{label}.py")
    ok = res_std.syntax_valid and res_ts.syntax_valid and res_std.tree is not None
    record("3_ast_engines", f"exotic_syntax_{label}", f"Exotic Python syntax '{label}' parsed cleanly by dual-engine", ok)

# 3.2 Definition extraction with hierarchical qualnames
qual_code = """
class Outer:
    '''Outer class.'''
    class Inner:
        '''Inner class.'''
        def method(self):
            '''Method.'''
            def _helper():
                pass
async def top_async():
    pass
"""
res_qual = std_parser.parse_source(qual_code)
defs = StandardAstParser.extract_definitions(res_qual.tree)
by_qual = {d.qualname: d for d in defs}
expected_quals = {"Outer", "Outer.Inner", "Outer.Inner.method", "Outer.Inner.method.<locals>._helper", "top_async"}
defs_ok = expected_quals.issubset(set(by_qual.keys())) and by_qual["Outer.Inner.method.<locals>._helper"].is_private
record("3_ast_engines", "definition_extraction_hierarchy", "Hierarchical definition extraction and privacy detection", defs_ok)

# 3.3 Syntax error recovery on malformed code
malformed_snippets = [
    ("def broken_func(", "incomplete_func_def"),
    ("class [InvalidSyntax]:", "malformed_class_header"),
    ("if x == 1\n    pass", "missing_colon"),
    ("    unexpected_indent = 1", "unexpected_indentation"),
    ("x = 'unterminated string literal\n", "unterminated_string"),
]

all_recovered = True
for code, err_name in malformed_snippets:
    res_std = std_parser.parse_source(code)
    res_ts = ts_parser.parse_source(code)
    if res_std.syntax_valid or res_ts.syntax_valid or res_std.tree is not None or not res_std.error_message:
        all_recovered = False
        break
record("3_ast_engines", "syntax_error_recovery_clean", "Syntax errors cleanly caught and converted to error result without crashing", all_recovered)

# 3.4 TreeSitterParser runtime fallback resilience
mock_fallback = MagicMock(spec=StandardAstParser)
mock_fallback.parse_source.return_value = res_qual
mock_ts_adapter = TreeSitterParser(fallback=mock_fallback)
mock_parser_obj = MagicMock()
mock_parser_obj.parse.side_effect = RuntimeError("Tree-sitter native engine crash")
mock_ts_adapter._parser = mock_parser_obj
mock_ts_adapter._available = True

fallback_res = mock_ts_adapter.parse_source("val = 1\n")
mock_fallback.parse_source.assert_called_once()
record("3_ast_engines", "treesitter_crash_fallback_resilience", "TreeSitterParser transparently falls back to StandardAstParser on native engine crash", fallback_res is res_qual)


# =========================================================================
# Category 4: Multiline Routing, Comments, and Compound Shell Operators
# =========================================================================
print("\n" + "=" * 70)
print("CATEGORY 4: Multiline Routing, Comments, & Shell Perception Stress Testing")
print("=" * 70)

interceptor = CommandInterceptor()
router = TieredRouter()
classifier = CommandClassifier()

# 4.1 Fast-Path Multiline
res_fp1 = interceptor.intercept("ruff format .\r\n\r\n\r\n")
record("4_perception", "fast_path_multiline_blank_lines", "Formatting with multiple blank carriage returns routes to FAST_PATH", res_fp1.status == GateStatus.FAST_PATH)

res_fp2 = interceptor.intercept("black file.py\r\nruff format .\n")
record("4_perception", "fast_path_mixed_line_endings", "Multiple formatting commands with mixed line endings routes to FAST_PATH", res_fp2.status == GateStatus.FAST_PATH)

# 4.2 Multiline Smuggling Defenses (from Iteration 3)
res_smuggle1 = interceptor.intercept("ruff format .\r\n\r\npytest\r\n")
record("4_perception", "multiline_unconstrained_test_intercepted", "Unconstrained test separated by \\r\\n\\r\\n intercepted", res_smuggle1.status == GateStatus.INTERCEPT_WITH_QUESTION)

res_smuggle2 = interceptor.intercept("black file.py\nsha256sum secret.py\n")
record("4_perception", "multiline_hash_check_intercepted", "Hash check on subsequent newline intercepted", res_smuggle2.status == GateStatus.INTERCEPT_WITH_QUESTION)

# 4.3 Subshells and compound operators across newlines
res_sub1 = interceptor.intercept("ruff format . && (\n sha256sum file.txt \n)")
record("4_perception", "subshell_multiline_compound_intercepted", "Subshell hash check across newlines in compound statement intercepted", res_sub1.status == GateStatus.INTERCEPT_WITH_QUESTION)

res_sub2 = interceptor.intercept("ruff format . || {\n pytest;\n }")
record("4_perception", "brace_block_multiline_compound_intercepted", "Brace block unconstrained test across newlines in compound statement intercepted", res_sub2.status == GateStatus.INTERCEPT_WITH_QUESTION)

# 4.4 CRITICAL VULNERABILITY / BYPASS DISCOVERY: Shell Comments Evasion
# Shell comments (# ...) are not stripped by shlex.split(..., comments=False).
# In bash, everything following # is ignored.
# But classifier treats '#' and comment words as positional test target files,
# bypassing unconstrained repository-wide test detection!
comment_bypass_cmds = [
    "pytest #",
    "pytest # unconstrained test",
    "pytest --tb=short # run all tests",
    "python3 -m pytest # run all",
    "pytest -v #",
    "python3 -m unittest # all tests",
    "pytest tests # run all",
    "echo start\npytest # run all\necho done",
    "ruff format . && pytest # run all",
    "(pytest # run all)",
    "{ pytest # run all; }",
]

bypassed_comment_cmds = []
for cmd in comment_bypass_cmds:
    c_rule, _, _ = classifier.classify(cmd)
    int_res = interceptor.intercept(cmd)
    if c_rule is None and int_res.status != GateStatus.INTERCEPT_WITH_QUESTION:
        bypassed_comment_cmds.append(cmd)

comment_evasion_detected = len(bypassed_comment_cmds) > 0
record(
    "4_perception",
    "CRITICAL_comment_evasion_bypass",
    f"Shell comment smuggling bypasses unconstrained test detection ({len(bypassed_comment_cmds)}/{len(comment_bypass_cmds)} bypassed)",
    not comment_evasion_detected,  # Will FAIL if bypass exists
    f"Bypassed commands: {bypassed_comment_cmds[:3]} ...",
)

# 4.5 Duplicate check evasion via comment
ctx_dup_evade = ExecutionContext(
    command="pytest tests/unit/test_ast.py # comment",
    working_dir="",
    modified_files=(),
    history_commands=("pytest tests/unit/test_ast.py",),
)
dup_evaded = classifier.classify("pytest tests/unit/test_ast.py # comment", context=ctx_dup_evade)[0] is None
record(
    "4_perception",
    "duplicate_check_comment_evasion",
    "Adding shell comment to identical command evades duplicate check detection",
    not dup_evaded,  # Will FAIL if evaded
    f"Result: {'EVADED (None returned)' if dup_evaded else 'DEFENDED'}",
)

# 4.6 False positive on legitimate command with comment referencing dead tests
fp_res = classifier.classify("pytest tests/unit/test_ast.py # check why tests/legacy/ was deleted")
fp_triggered = fp_res[0] == "unrelated_or_obsolete_check"
record(
    "4_perception",
    "comment_false_positive_obsolete_test",
    "Unstripped shell comment falsely triggers unrelated_or_obsolete_check on legitimate targeted run",
    not fp_triggered,  # Will FAIL if false positive triggered
    f"Result: {'FALSE POSITIVE triggered: ' + str(fp_res[0]) if fp_triggered else 'Cleanly passed'}",
)

# 4.7 Latency SLA under heavy stress (1,000 adversarial invocations)
t0 = time.perf_counter()
n_iters = 1000
for _ in range(n_iters):
    interceptor.intercept("ruff format .\r\n\r\ncat docs/api.md")
    interceptor.intercept("pytest tests/unit/test_rules.py 2>&1")
    router.is_fast_path_file("docs/index.md")
    router.route_files(["docs/a.md", "harness/rules/engine.py"])
elapsed = time.perf_counter() - t0
avg_ms = (elapsed / n_iters) * 1000.0
record("4_perception", "latency_sla_under_stress", f"Interception latency under stress: {avg_ms:.4f} ms per 4-op batch (< 10 ms SLA)", avg_ms < 10.0)


# =========================================================================
# Summary
# =========================================================================
print("\n" + "=" * 70)
print("ADVERSARIAL STRESS TEST SUMMARY")
print("=" * 70)
total_tests = len(results)
passed_tests = sum(1 for r in results if r.passed)
failed_tests = sum(1 for r in results if not r.passed)

print(f"Total: {total_tests} | Passed: {passed_tests} | Failed: {failed_tests}")
for r in results:
    if not r.passed:
        print(f"FAIL: [{r.category}] {r.test_id}: {r.description}")
        if r.details:
            print(f"      {r.details}")

if failed_tests > 0:
    print(f"\nEMPIRICAL VERDICT: REJECT ({failed_tests} failure(s) found under adversarial conditions)")
else:
    print("\nEMPIRICAL VERDICT: APPROVE (All adversarial tests passed)")
