"""Static test contract rules enforcing test hygiene and equivalence boundaries."""

import ast
from pathlib import Path
import re
import sys
import tokenize

from harness.ast.standard_parser import StandardAstParser
from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ModuleContext, ProjectContext

_QUOTA_RE = re.compile(r"Total:\s*Exactly\s+\d+\s+tests", re.IGNORECASE)
_EPHEMERAL_STEM_RE = re.compile(
    r"(?:^|_)(?:m\d+|it\d+|chal\d*|challenger|phase\d+|round\d+|blindspots?|probes?|tmp|temp)(?:_|$)",
    re.IGNORECASE,
)
_SPECS_DOC_RE = re.compile(r"(?:^|[/\\])specs[/\\][^/\\\s]+\.md", re.IGNORECASE)
_ALLOW_PRIV_IMPORT_TOP = frozenset({"tests", "test", "pytest", "_pytest", "unittest", "__future__"})
_ALLOW_PRIV_CALL_RECV = frozenset({"self", "cls", "sys", "os", "pytest", "monkeypatch"})
_STD_TEST_PARAMS = frozenset({"self", "cls", "tmp_path", "capsys", "monkeypatch", "caplog", "recwarn"})
_NON_GROUNDED_TOP = sys.stdlib_module_names | frozenset({"pytest", "_pytest", "unittest", "__future__"})
_EXEMPT_CALL_NAMES = frozenset({"skip", "skipif", "skiptest", "xfail", "fail"})
_ASSERT_CALL_TOKENS = ("assert", "check", "verify", "validate")


def _err(rule: str, path: str, lineno: int, msg: str) -> Violation:
    """Construct an ERROR-level architecture violation."""
    return Violation(rule_name=rule, path=path, lineno=lineno, message=msg, severity=Severity.ERROR)


def _warn(rule: str, path: str, lineno: int, msg: str) -> Violation:
    """Construct a WARNING-level architecture violation."""
    return Violation(rule_name=rule, path=path, lineno=lineno, message=msg, severity=Severity.WARNING)


def _is_single_private(name: str) -> bool:
    """Return True when name starts with single underscore and is not a dunder symbol."""
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _check_quota_padding(mod_ctx: ModuleContext) -> list[Violation]:
    """Detect hardcoded test quota declarations in module docstrings, comments, or TIER_QUOTAS."""
    violations: list[Violation] = []
    doc = ast.get_docstring(mod_ctx.tree)
    if doc and _QUOTA_RE.search(doc):
        lineno = mod_ctx.tree.body[0].lineno if mod_ctx.tree.body else 1
        violations.append(_err("test_quota_padding", mod_ctx.rel_path, lineno, "Hardcoded test quota declaration in module docstring is forbidden."))

    tokens = mod_ctx.tokens or (tuple(StandardAstParser().get_tokens_from_source(mod_ctx.raw_code)) if mod_ctx.raw_code else ())
    for tok in tokens:
        if tok.type == tokenize.COMMENT and tok.string.lstrip().startswith("#") and _QUOTA_RE.search(tok.string):
            violations.append(_err("test_quota_padding", mod_ctx.rel_path, tok.start[0], "Hardcoded test quota declaration in comment line is forbidden."))

    for stmt in mod_ctx.tree.body:
        if (isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "TIER_QUOTAS" for t in stmt.targets)) or (
            isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == "TIER_QUOTAS"
        ):
            violations.append(_err("test_quota_padding", mod_ctx.rel_path, stmt.lineno, "Top-level TIER_QUOTAS assignment is forbidden."))
    return violations


def _check_private_imports_and_getattr(mod_ctx: ModuleContext) -> list[Violation]:
    """Detect cross-module private imports and three-argument getattr fallback probing."""
    violations: list[Violation] = []
    for node in ast.walk(mod_ctx.tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.split(".")[0] not in _ALLOW_PRIV_IMPORT_TOP:
                for alias in node.names:
                    if _is_single_private(alias.name):
                        violations.append(_err("test_private_import", mod_ctx.rel_path, node.lineno, f"Cross-module private import '{alias.name}' from '{node.module}' is forbidden in tests."))
        elif isinstance(node, ast.Call):
            is_getattr = (isinstance(node.func, ast.Name) and node.func.id == "getattr") or (
                isinstance(node.func, ast.Attribute) and node.func.attr == "getattr" and isinstance(node.func.value, ast.Name) and node.func.value.id == "builtins"
            )
            if is_getattr and len(node.args) >= 3:
                attr_arg = node.args[1]
                if isinstance(attr_arg, ast.Constant) and isinstance(attr_arg.value, str) and attr_arg.value.startswith("_"):
                    violations.append(_err("test_private_import", mod_ctx.rel_path, node.lineno, f"Defensive getattr fallback for private attribute '{attr_arg.value}' is forbidden in tests."))
    return violations


def _is_vacuous_assert_expr(test: ast.expr) -> bool:
    """Return True when assert expression is tautologically true."""
    if isinstance(test, ast.Constant) and bool(test.value):
        return True
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
        left, right, op = test.left, test.comparators[0], test.ops[0]
        if isinstance(left, ast.Constant) and isinstance(right, ast.Constant) and isinstance(op, (ast.Eq, ast.Is, ast.LtE, ast.GtE)) and type(left.value) is type(right.value) and left.value == right.value:
            return True
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        return any(isinstance(v, ast.Constant) and bool(v.value) for v in test.values)
    return False


def _callee_name(call: ast.Call) -> str:
    """Extract the bare function or attribute name from a Call node."""
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return ""


def _has_skip_marker(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return True when test carries skip/xfail decorators or calls skip/xfail/fail."""
    for dec in fn.decorator_list:
        for sub in ast.walk(dec):
            if isinstance(sub, ast.Name):
                name = sub.id
            elif isinstance(sub, ast.Attribute):
                name = sub.attr
            else:
                continue
            if any(tok in name.lower() for tok in ("skip", "xfail")):
                return True
    return any(isinstance(sub, ast.Call) and _callee_name(sub).lower() in _EXEMPT_CALL_NAMES for sub in ast.walk(fn))


def _has_effective_check(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return True when test function contains assert, raises/warns, or verification calls."""
    for sub in ast.walk(fn):
        if isinstance(sub, ast.Assert):
            return True
        if isinstance(sub, ast.Name) and sub.id in ("raises", "warns"):
            return True
        if isinstance(sub, ast.Attribute) and sub.attr in ("raises", "warns"):
            return True
        if isinstance(sub, ast.Call) and any(tok in _callee_name(sub).lower() for tok in _ASSERT_CALL_TOKENS):
            return True
    return False


def _check_vacuous_assertions(mod_ctx: ModuleContext) -> list[Violation]:
    """Detect tautological assert statements and assertion-free test functions."""
    violations: list[Violation] = []
    for node in ast.walk(mod_ctx.tree):
        if isinstance(node, ast.Assert) and _is_vacuous_assert_expr(node.test):
            violations.append(_err("test_vacuous_assertion", mod_ctx.rel_path, node.lineno, "Tautological assertion always evaluates to True."))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_") and not _has_skip_marker(node) and not _has_effective_check(node):
            violations.append(_err("test_vacuous_assertion", mod_ctx.rel_path, node.lineno, f"Test function '{node.name}' lacks assertions or raises/warns verification."))
    return violations


def _check_warning_patterns(mod_ctx: ModuleContext, warn_test_lines: int) -> list[Violation]:
    """Check ephemeral naming, private method calls, raw doc assertions, and test module budget."""
    violations: list[Violation] = []
    stem = Path(mod_ctx.rel_path).stem
    if _EPHEMERAL_STEM_RE.search(stem):
        violations.append(_warn("test_ephemeral_naming", mod_ctx.rel_path, 1, f"Ephemeral test module name '{stem}' should be merged into its domain test file."))
    if mod_ctx.lines > warn_test_lines:
        violations.append(_warn("test_module_budget", mod_ctx.rel_path, 1, f"Test module {mod_ctx.rel_path} has {mod_ctx.lines} lines, exceeding warning threshold {warn_test_lines}."))

    for node in ast.walk(mod_ctx.tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and _is_single_private(node.func.attr):
            recv = node.func.value
            if not (isinstance(recv, ast.Name) and recv.id in _ALLOW_PRIV_CALL_RECV):
                violations.append(_warn("test_private_access", mod_ctx.rel_path, node.lineno, f"Direct private method call '.{node.func.attr}()' couples tests to internal implementation."))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            has_spec = any(isinstance(s, ast.Constant) and isinstance(s.value, str) and _SPECS_DOC_RE.search(s.value) for s in ast.walk(node))
            read_lines = [s.lineno for s in ast.walk(node) if isinstance(s, ast.Call) and isinstance(s.func, ast.Attribute) and s.func.attr == "read_text"]
            if has_spec and read_lines:
                violations.append(_warn("test_raw_doc_assertion", mod_ctx.rel_path, read_lines[0], f"Test '{node.name}' reads specs markdown directly via .read_text()."))
    return violations


def _extract_import_sets(node: ast.AST) -> tuple[set[str], set[str], set[str], bool]:
    """Extract non-stdlib/non-pytest symbols, subprocess/importlib aliases, and star flag."""
    grounded, subp_names, implib_names, has_star = set(), set(), set(), False
    for sub in ast.walk(node):
        if isinstance(sub, ast.Import):
            for alias in sub.names:
                top = alias.name.split(".")[0]
                bound = alias.asname or top
                if top == "subprocess":
                    subp_names.add(bound)
                elif top == "importlib":
                    implib_names.add(bound)
                if top not in _NON_GROUNDED_TOP:
                    grounded.add(bound)
        elif isinstance(sub, ast.ImportFrom):
            if sub.level > 0:
                for alias in sub.names:
                    has_star = has_star or alias.name == "*"
                    if alias.name != "*":
                        grounded.add(alias.asname or alias.name)
            elif sub.module:
                top = sub.module.split(".")[0]
                for alias in sub.names:
                    bound = alias.asname or alias.name
                    if top == "subprocess":
                        subp_names.add(bound)
                    elif top == "importlib":
                        implib_names.add(bound)
                    if top not in _NON_GROUNDED_TOP:
                        has_star = has_star or alias.name == "*"
                        if alias.name != "*":
                            grounded.add(bound)
    return grounded, subp_names, implib_names, has_star


def _node_uses_grounding(node: ast.AST, grounded: set[str], subp_names: set[str], implib_names: set[str]) -> bool:
    """Return True when node uses grounded imports or calls subprocess/importlib."""
    local_grounded, local_subp, local_implib, has_star = _extract_import_sets(node)
    if local_grounded or has_star:
        return True
    all_exec = subp_names | implib_names | local_subp | local_implib
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in grounded:
            return True
        if isinstance(sub, ast.Call):
            fn = sub.func
            if isinstance(fn, ast.Name) and fn.id in all_exec:
                return True
            if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id in all_exec:
                return True
    return False


def _collect_module_grounding(tree: ast.Module) -> tuple[set[str], set[str], set[str]]:
    """Collect module-level grounded symbols including helpers wrapping grounded calls."""
    import_mod = ast.Module(body=[s for s in tree.body if isinstance(s, (ast.Import, ast.ImportFrom))], type_ignores=[])
    grounded, subp_names, implib_names, _ = _extract_import_sets(import_mod)
    for _ in range(2):
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and not stmt.name.startswith("test_") and _node_uses_grounding(stmt, grounded, subp_names, implib_names):
                grounded.add(stmt.name)
            elif isinstance(stmt, ast.ClassDef) and not stmt.name.startswith("Test") and _node_uses_grounding(stmt, grounded, subp_names, implib_names):
                grounded.add(stmt.name)
            elif isinstance(stmt, ast.Assign) and _node_uses_grounding(stmt.value, grounded, subp_names, implib_names):
                grounded.update(t.id for t in stmt.targets if isinstance(t, ast.Name))
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None and isinstance(stmt.target, ast.Name) and _node_uses_grounding(stmt.value, grounded, subp_names, implib_names):
                grounded.add(stmt.target.id)
    return grounded, subp_names, implib_names


def _has_custom_fixture_param(stmt: ast.AST) -> bool:
    """Return True when any test_* function in stmt accepts non-standard fixture parameters."""
    nodes = [stmt] if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) else list(ast.walk(stmt))
    for sub in nodes:
        if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test_"):
            params = (*sub.args.posonlyargs, *sub.args.args, *sub.args.kwonlyargs)
            if any(arg.arg not in _STD_TEST_PARAMS for arg in params):
                return True
    return False


def _check_ungrounded_cases(mod_ctx: ModuleContext) -> list[Violation]:
    """Detect top-level test functions or Test* classes lacking production symbol grounding."""
    violations: list[Violation] = []
    grounded, subp_names, implib_names = _collect_module_grounding(mod_ctx.tree)
    for stmt in mod_ctx.tree.body:
        is_fn = isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name.startswith("test_")
        is_cls = isinstance(stmt, ast.ClassDef) and stmt.name.startswith("Test") and any(
            isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test_") for m in stmt.body
        )
        if not (is_fn or is_cls):
            continue
        if _node_uses_grounding(stmt, grounded, subp_names, implib_names) or _has_custom_fixture_param(stmt):
            continue
        violations.append(_warn("test_ungrounded_case", mod_ctx.rel_path, stmt.lineno, f"Test target '{stmt.name}' does not reference production symbols, custom fixtures, or subprocess/importlib execution."))
    return violations


class TestContractRule(ArchitectureRule):
    """Enforces test contract boundaries on scanned test modules."""

    @property
    def rule_name(self) -> str:
        return "test_contract"

    def check(self, context: ProjectContext) -> list[Violation]:
        """Execute static test contract rules across all test modules."""
        if not context.config.enforce_test_contract:
            return []

        violations: list[Violation] = []
        warn_test_lines = context.config.warn_test_module_lines
        for mod_ctx in context.test_modules.values():
            if mod_ctx.is_pkg:
                continue
            violations.extend(_check_quota_padding(mod_ctx))
            violations.extend(_check_private_imports_and_getattr(mod_ctx))
            violations.extend(_check_vacuous_assertions(mod_ctx))
            violations.extend(_check_warning_patterns(mod_ctx, warn_test_lines))
            violations.extend(_check_ungrounded_cases(mod_ctx))
        return sorted(violations, key=lambda v: (v.path, v.lineno, v.rule_name))
