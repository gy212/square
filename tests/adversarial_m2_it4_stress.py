"""Milestone 2 Iteration 4 Adversarial Stress Testing Suite.

Focus: Deep adversarial verification of shell comment evasion, quotes handling,
multiline comments, subshell compounding, hash rituals, obsolete test paths,
and duplicate verification normalization.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, "/usr/lib/python3/dist-packages")

from harness.foundation.types import (
    ExecutionContext,
    GateStatus,
)
from harness.perception.classifier import (
    CommandClassifier,
    CommandInterceptor,
)
from harness.perception.router import TieredRouter


class TestTracker:
    def __init__(self):
        self.results = []

    def check(
        self,
        category: str,
        test_id: str,
        description: str,
        condition: bool,
        details: str = "",
    ):
        status = "PASS" if condition else "FAIL"
        self.results.append((category, test_id, description, condition, details))
        print(f"[{status}] [{category}] {test_id}: {description}")
        if details:
            print(f"       -> {details}")

    def summary(self):
        total = len(self.results)
        passed = sum(1 for r in self.results if r[3])
        failed = sum(1 for r in self.results if not r[3])
        print("\n" + "=" * 70)
        print("ADVERSARIAL STRESS TEST SUMMARY (Iteration 4)")
        print("=" * 70)
        print(f"Total: {total} | Passed: {passed} | Failed: {failed}")
        for cat, tid, desc, ok, det in self.results:
            if not ok:
                print(f"FAIL: [{cat}] {tid}: {desc}")
                if det:
                    print(f"      {det}")
        return failed == 0


t = TestTracker()
classifier = CommandClassifier()
interceptor = CommandInterceptor()
router = TieredRouter()

print("=" * 70)
print("SECTION 1: Quotes and Shell Comments Adversarial Scenarios")
print("=" * 70)

# 1.1 Quoted expressions containing # should NOT be stripped as comments
q1 = interceptor.intercept('pytest -k "test#1"')
t.check(
    "quotes_comments",
    "quote_double_hash_in_k",
    "Double-quoted '#1' in -k expression is preserved and allowed",
    q1.status == GateStatus.ALLOW,
    f"Status: {q1.status}",
)

q2 = interceptor.intercept("pytest -k 'test#1'")
t.check(
    "quotes_comments",
    "quote_single_hash_in_k",
    "Single-quoted '#1' in -k expression is preserved and allowed",
    q2.status == GateStatus.ALLOW,
    f"Status: {q2.status}",
)

q3 = interceptor.intercept("pytest -k 'test#1' # real comment")
t.check(
    "quotes_comments",
    "quote_single_hash_and_real_comment",
    "Quoted hash preserved and trailing unquoted comment stripped",
    q3.status == GateStatus.ALLOW,
    f"Status: {q3.status}",
)

q4 = interceptor.intercept('pytest -k "test#1" # real comment')
t.check(
    "quotes_comments",
    "quote_double_hash_and_real_comment",
    "Double-quoted hash preserved and trailing comment stripped",
    q4.status == GateStatus.ALLOW,
    f"Status: {q4.status}",
)

q5 = interceptor.intercept('pytest -m "not #slow"')
t.check(
    "quotes_comments",
    "quote_hash_in_m",
    "Hash inside -m marker quote preserved and allowed",
    q5.status == GateStatus.ALLOW,
    f"Status: {q5.status}",
)

q6 = interceptor.intercept('pytest "tests/unit/test_#ast.py"')
t.check(
    "quotes_comments",
    "quote_hash_in_filename",
    "Hash inside targeted filename quote preserved and allowed",
    q6.status == GateStatus.ALLOW,
    f"Status: {q6.status}",
)

# 1.2 Comment smuggling: # before targeting arguments MUST be stripped, exposing unconstrained test
c1 = interceptor.intercept('pytest # -k "test#1"')
t.check(
    "quotes_comments",
    "smuggle_k_in_comment",
    "Comment smuggling -k in comment stripped -> unconstrained test intercepted",
    c1.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {c1.status}",
)

c2 = interceptor.intercept("pytest # 'tests/unit/test_ast.py'")
t.check(
    "quotes_comments",
    "smuggle_target_in_comment",
    "Comment smuggling target in comment stripped -> unconstrained test intercepted",
    c2.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {c2.status}",
)

c3 = interceptor.intercept('python3 -m pytest # -k "test#1"')
t.check(
    "quotes_comments",
    "smuggle_python_m_pytest_comment",
    "python -m pytest with smuggled -k intercepted",
    c3.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {c3.status}",
)

# 1.3 Mixed and escaped quotes with comments
q7 = interceptor.intercept('pytest -k "test\'#1"')
t.check(
    "quotes_comments",
    "nested_quotes_single_in_double",
    "Single quote inside double quotes handled cleanly",
    q7.status == GateStatus.ALLOW,
    f"Status: {q7.status}",
)

q8 = interceptor.intercept("pytest -k 'test\"#1'")
t.check(
    "quotes_comments",
    "nested_quotes_double_in_single",
    "Double quote inside single quotes handled cleanly",
    q8.status == GateStatus.ALLOW,
    f"Status: {q8.status}",
)

# Unmatched quote fallback resilience (does not crash, returns normal gate decision)
q9 = interceptor.intercept('pytest "broken quote # comment')
t.check(
    "quotes_comments",
    "unmatched_quote_tokenization_fallback",
    "Unmatched quote triggers robust fallback without crash",
    q9.status == GateStatus.ALLOW and q9.matched_rule == "allowed",
    f"Status: {q9.status}, Rule: {q9.matched_rule}",
)

print("\n" + "=" * 70)
print("SECTION 2: Multiline Commands and Comments Adversarial Scenarios")
print("=" * 70)

# 2.1 Multiline unconstrained test smuggling via comment lines
m1 = interceptor.intercept("pytest tests/unit/test_ast.py\n# only comment\npytest")
t.check(
    "multiline_comments",
    "multiline_comment_between_runs_intercepted",
    "Multiline run with unconstrained pytest on line 3 intercepted",
    m1.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {m1.status}",
)

m2 = interceptor.intercept("pytest\n# only comment\npytest tests/unit/test_ast.py")
t.check(
    "multiline_comments",
    "multiline_unconstrained_first_intercepted",
    "Multiline run with unconstrained pytest on line 1 intercepted",
    m2.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {m2.status}",
)

m3 = interceptor.intercept("pytest tests/unit/test_ast.py\r\n# CRLF comment\r\npytest")
t.check(
    "multiline_comments",
    "multiline_crlf_comment_intercepted",
    "CRLF multiline comment unconstrained run intercepted",
    m3.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {m3.status}",
)

m4 = interceptor.intercept("# leading comment\npytest")
t.check(
    "multiline_comments",
    "multiline_leading_comment_intercepted",
    "Leading comment followed by unconstrained pytest intercepted",
    m4.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {m4.status}",
)

# 2.2 Legitimate multiline commands with comments allowed
m5 = interceptor.intercept(
    "# header comment\n# second header\npytest tests/unit/test_ast.py"
)
t.check(
    "multiline_comments",
    "multiline_targeted_with_header_comments_allowed",
    "Header comments followed by targeted test run allowed",
    m5.status == GateStatus.ALLOW,
    f"Status: {m5.status}",
)

m6 = interceptor.intercept(
    "pytest tests/unit/test_ast.py # part 1\n# separator\npytest tests/unit/test_rules.py # part 2"
)
t.check(
    "multiline_comments",
    "multiline_targeted_with_comments_allowed",
    "Targeted test runs with comments and separators allowed",
    m6.status == GateStatus.ALLOW,
    f"Status: {m6.status}",
)

# 2.3 Multiline false positive defenses (comments mentioning hash or dead paths)
m7 = interceptor.intercept(
    "pytest tests/unit/test_ast.py\n# sha256sum was executed earlier\npytest tests/unit/test_rules.py"
)
t.check(
    "multiline_comments",
    "multiline_hash_in_comment_allowed",
    "Hash utility mentioned in comment does NOT trigger hash check gate",
    m7.status == GateStatus.ALLOW,
    f"Status: {m7.status}",
)

m8 = interceptor.intercept(
    "pytest tests/unit/test_ast.py\n# tests/legacy was removed\npytest tests/unit/test_rules.py"
)
t.check(
    "multiline_comments",
    "multiline_obsolete_in_comment_allowed",
    "Dead test path in comment does NOT trigger obsolete check gate",
    m8.status == GateStatus.ALLOW,
    f"Status: {m8.status}",
)

# 2.4 Multiline true positives (actual hash or dead path on subsequent lines)
m9 = interceptor.intercept("pytest tests/unit/test_ast.py\nsha256sum file.py")
t.check(
    "multiline_comments",
    "multiline_real_hash_intercepted",
    "Real hash check on line 2 intercepted",
    m9.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {m9.status}",
)

m10 = interceptor.intercept(
    "pytest tests/unit/test_ast.py\npytest tests/legacy/test_old.py"
)
t.check(
    "multiline_comments",
    "multiline_real_obsolete_intercepted",
    "Real obsolete test run on line 2 intercepted",
    m10.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {m10.status}",
)

# 2.5 Multiline duplicate check evasion via comments
ctx_hist = ExecutionContext(
    command="",
    working_dir="",
    modified_files=(),
    history_commands=("pytest tests/unit/test_ast.py",),
)
d1 = classifier.classify(
    "# comment line\npytest tests/unit/test_ast.py", context=ctx_hist
)
t.check(
    "multiline_duplicate",
    "duplicate_leading_comment_intercepted",
    "Duplicate check with leading comment intercepted",
    d1[0] == "duplicate_verification_check",
    f"Rule: {d1[0]}",
)

d2 = classifier.classify(
    "pytest tests/unit/test_ast.py\n# trailing comment", context=ctx_hist
)
t.check(
    "multiline_duplicate",
    "duplicate_trailing_comment_intercepted",
    "Duplicate check with trailing comment intercepted",
    d2[0] == "duplicate_verification_check",
    f"Rule: {d2[0]}",
)

d3 = classifier.classify("pytest tests/unit/test_ast.py # comment", context=ctx_hist)
t.check(
    "multiline_duplicate",
    "duplicate_inline_comment_intercepted",
    "Duplicate check with inline comment intercepted",
    d3[0] == "duplicate_verification_check",
    f"Rule: {d3[0]}",
)

print("\n" + "=" * 70)
print("SECTION 3: Subshells, Compound Operators, and Comments Adversarial Scenarios")
print("=" * 70)

# 3.1 Subshells containing comments with unconstrained tests
s1 = interceptor.intercept("(pytest # in subshell)")
t.check(
    "subshells_comments",
    "subshell_unconstrained_with_comment_intercepted",
    "Unconstrained test in subshell with comment intercepted",
    s1.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s1.status}",
)

s2 = interceptor.intercept("{ pytest # in brace; }")
t.check(
    "subshells_comments",
    "brace_unconstrained_with_comment_intercepted",
    "Unconstrained test in brace block with comment intercepted",
    s2.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s2.status}",
)

s3 = interceptor.intercept("$(pytest # command substitution)")
t.check(
    "subshells_comments",
    "cmd_subst_unconstrained_with_comment_intercepted",
    "Command substitution unconstrained test with comment intercepted",
    s3.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s3.status}",
)

s4 = interceptor.intercept("`pytest # in backticks`")
t.check(
    "subshells_comments",
    "backtick_unconstrained_with_comment_intercepted",
    "Backtick unconstrained test with comment intercepted",
    s4.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s4.status}",
)

# 3.2 Compound commands inside subshells with comments
s5 = interceptor.intercept("(cd . && pytest # compound in subshell)")
t.check(
    "subshells_comments",
    "subshell_compound_and_intercepted",
    "Compound '&& pytest #' in subshell intercepted",
    s5.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s5.status}",
)

s6 = interceptor.intercept("(git status; pytest # compound in subshell)")
t.check(
    "subshells_comments",
    "subshell_compound_semi_intercepted",
    "Compound '; pytest #' in subshell intercepted",
    s6.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s6.status}",
)

s7 = interceptor.intercept("(pytest # evasion && pytest tests/unit/test_ast.py)")
t.check(
    "subshells_comments",
    "subshell_first_unconstrained_evasion_intercepted",
    "Subshell first command unconstrained with comment intercepted",
    s7.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s7.status}",
)

s8 = interceptor.intercept("(pytest tests/unit/test_ast.py && pytest # evasion)")
t.check(
    "subshells_comments",
    "subshell_second_unconstrained_evasion_intercepted",
    "Subshell second command unconstrained with comment intercepted",
    s8.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s8.status}",
)

# 3.3 Deeply nested subshells with comments
s9 = interceptor.intercept("((pytest # nested subshell))")
t.check(
    "subshells_comments",
    "deeply_nested_subshell_comment_intercepted",
    "Double-nested subshell with comment intercepted",
    s9.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s9.status}",
)

s10 = interceptor.intercept("( ( ( pytest # 3-level nested ) ) )")
t.check(
    "subshells_comments",
    "triple_nested_subshell_comment_intercepted",
    "Triple-nested subshell with comment intercepted",
    s10.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {s10.status}",
)

# 3.4 Legitimate commands inside subshells with comments allowed
s11 = interceptor.intercept("(pytest tests/unit/test_ast.py # specific test)")
t.check(
    "subshells_comments",
    "subshell_targeted_with_comment_allowed",
    "Targeted test inside subshell with comment allowed",
    s11.status == GateStatus.ALLOW,
    f"Status: {s11.status}",
)

s12 = interceptor.intercept("(cd . && pytest tests/unit/test_ast.py # specific test)")
t.check(
    "subshells_comments",
    "subshell_compound_targeted_with_comment_allowed",
    "Targeted compound test inside subshell with comment allowed",
    s12.status == GateStatus.ALLOW,
    f"Status: {s12.status}",
)

s13 = interceptor.intercept('(pytest -k "test#1" # filtered run)')
t.check(
    "subshells_comments",
    "subshell_k_with_hash_in_quote_allowed",
    "Filtered -k run with hash in quotes in subshell allowed",
    s13.status == GateStatus.ALLOW,
    f"Status: {s13.status}",
)

print("\n" + "=" * 70)
print("SECTION 4: Fast-Path vs Strict Gate with Shell Comments")
print("=" * 70)

# 4.1 Fast-path formatters with comments
f1 = interceptor.intercept("ruff format . # format files")
t.check(
    "fast_path_comments",
    "fast_path_ruff_with_comment",
    "Ruff format with comment routes to FAST_PATH",
    f1.status == GateStatus.FAST_PATH,
    f"Status: {f1.status}",
)

f2 = interceptor.intercept("black file.py # reformat\nruff format . # lint format")
t.check(
    "fast_path_comments",
    "fast_path_multiline_formatters_with_comments",
    "Multiline formatters with comments route to FAST_PATH",
    f2.status == GateStatus.FAST_PATH,
    f"Status: {f2.status}",
)

f3 = interceptor.intercept("cat docs/api.md # view documentation")
t.check(
    "fast_path_comments",
    "fast_path_cat_docs_with_comment",
    "Doc viewer with comment routes to FAST_PATH",
    f3.status == GateStatus.FAST_PATH,
    f"Status: {f3.status}",
)

# 4.2 Fast-path smuggler evasion (mixing fast-path with unconstrained test + comment)
f4 = interceptor.intercept("ruff format . # formatting\npytest # smuggled test")
t.check(
    "fast_path_comments",
    "fast_path_smuggled_test_intercepted",
    "Format command + unconstrained test with comment intercepted",
    f4.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {f4.status}",
)

f5 = interceptor.intercept("black file.py && pytest # smuggled test")
t.check(
    "fast_path_comments",
    "fast_path_compound_smuggled_test_intercepted",
    "Fast-path compound with unconstrained test and comment intercepted",
    f5.status == GateStatus.INTERCEPT_WITH_QUESTION,
    f"Status: {f5.status}",
)

# Run summary
all_ok = t.summary()
if all_ok:
    print(
        "\nEMPIRICAL VERDICT: APPROVE (All 33 iteration 4 adversarial stress scenarios passed)"
    )
else:
    print("\nEMPIRICAL VERDICT: REJECT (Failures detected)")
