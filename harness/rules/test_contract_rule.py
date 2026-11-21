"""Static test contract rules enforcing test hygiene and equivalence boundaries."""

import ast
from collections import deque
from collections.abc import Iterator, Sequence
import operator
from pathlib import Path
import re
import sys
import tokenize
from typing import Any

from harness.ast.standard_parser import StandardAstParser
from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ModuleContext, ProjectContext

_QUOTA_RE = re.compile(r"Total:\s*Exactly\s+\d+\s+tests", re.IGNORECASE)
_EPHEMERAL_STEM_RE = re.compile(r"(?:^|_)(?:m\d+|it\d+|chal\d*|challenger|phase\d+|round\d+|blindspots?|probes?|tmp|temp)(?:_|$)", re.IGNORECASE)
_DOC_NAMES_RE = re.compile(r"(?:^|[/\\])(?:specs[/\\](?:[^/\\\s]+[/\\])*[^/\\\s]+\.md|AGENTS\.md|CLAUDE\.md|README\.md|PROJECT\.md)$", re.IGNORECASE)
_PATH_SEPS = "/\\"
_ALLOW_PRIV_IMPORT_TOP = frozenset({"tests", "test", "pytest", "_pytest", "unittest", "__future__"})
_ALLOW_PRIV_CALL_RECV = frozenset({"self", "cls", "sys", "os", "pytest", "monkeypatch"})
_STD_TEST_PARAMS = frozenset({"self", "cls", "tmp_path", "tmp_path_factory", "tmpdir", "capsys", "capsysbinary", "capfd", "capfdbinary", "monkeypatch", "caplog", "recwarn", "request", "pytestconfig", "cache", "doctest_namespace"})
_TEMP_DOC_FIXTURES = frozenset({"tmp_path", "tmp_path_factory", "tmpdir", "sandbox_env"})
_TEMP_PATH_CALLS = frozenset({"Path", "PurePath", "PurePosixPath", "PosixPath", "str", "fspath", "join"})
_TEMP_PATH_METHODS = frozenset({"mktemp", "getbasetemp", "joinpath", "resolve", "absolute", "expanduser", "with_name", "with_stem", "with_suffix", "as_posix"})
_NON_GROUNDED_TOP = sys.stdlib_module_names | frozenset({"pytest", "_pytest", "unittest", "__future__", "tests", "test"})
_EXEMPT_CALL_NAMES = frozenset({"skip", "skipif", "skiptest", "xfail", "fail"})
_SETUP_NAMES = frozenset({"setup_method", "setup", "setUp", "setup_class", "setUpClass", "setup_module"})
_NESTED_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_FN_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)
_SENTINEL = object()
_CMP_OPS: dict[type[ast.cmpop], Any] = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Is: operator.is_, ast.IsNot: operator.is_not, ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}

def _v(sev: Severity, rule: str, path: str, lineno: int, msg: str, symbol: str = "") -> Violation:
    """Construct a Violation instance."""
    return Violation(rule_name=rule, path=path, lineno=lineno, message=msg, severity=sev, symbol=symbol)

def _is_single_private(name: str) -> bool:
    """Return True when name starts with single underscore and is not a dunder symbol."""
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))

def _callee_name(call: ast.Call) -> str:
    """Extract bare function or attribute name from a Call node."""
    if isinstance(call.func, ast.Name):
        return call.func.id
    return call.func.attr if isinstance(call.func, ast.Attribute) else ""

def _assign_rhs_targets(stmt: ast.AST) -> tuple[ast.expr | None, Sequence[ast.expr]]:
    """Return assigned RHS expression and target nodes for Assign or AnnAssign."""
    if isinstance(stmt, ast.Assign):
        return stmt.value, stmt.targets
    if isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
        return stmt.value, (stmt.target,)
    return None, ()

def _iter_exec_nodes(root: ast.AST) -> Iterator[ast.AST]:
    """Yield execution nodes in root without descending into nested definitions."""
    seed = [n for n in root.body if not isinstance(n, _NESTED_DEFS)] if isinstance(root, _FN_TYPES) else [root]
    queue: deque[ast.AST] = deque(seed)
    while queue:
        node = queue.popleft()
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, _NESTED_DEFS):
                queue.append(child)

def _check_blocking_hygiene(mod_ctx: ModuleContext) -> list[Violation]:
    """Detect quota padding, cross-module private imports, and defensive getattr probing."""
    violations: list[Violation] = []
    doc = ast.get_docstring(mod_ctx.tree)
    if doc and _QUOTA_RE.search(doc):
        violations.append(_v(Severity.ERROR, "test_quota_padding", mod_ctx.rel_path, mod_ctx.tree.body[0].lineno if mod_ctx.tree.body else 1, "Hardcoded test quota declaration in module docstring is forbidden.", "quota_docstring"))
    for tok in mod_ctx.tokens or (tuple(StandardAstParser().get_tokens_from_source(mod_ctx.raw_code)) if mod_ctx.raw_code else ()):
        if tok.type == tokenize.COMMENT and tok.string.lstrip().startswith("#") and _QUOTA_RE.search(tok.string):
            violations.append(_v(Severity.ERROR, "test_quota_padding", mod_ctx.rel_path, tok.start[0], "Hardcoded test quota declaration in comment line is forbidden.", "quota_comment"))
    for stmt in mod_ctx.tree.body:
        if any(isinstance(t, ast.Name) and t.id == "TIER_QUOTAS" for t in _assign_rhs_targets(stmt)[1]):
            violations.append(_v(Severity.ERROR, "test_quota_padding", mod_ctx.rel_path, stmt.lineno, "Top-level TIER_QUOTAS assignment is forbidden.", "quota_const"))
    for node in ast.walk(mod_ctx.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in _ALLOW_PRIV_IMPORT_TOP and any(_is_single_private(p) for p in alias.name.split(".")):
                    violations.append(_v(Severity.ERROR, "test_private_import", mod_ctx.rel_path, node.lineno, f"Cross-module private import '{alias.name}' is forbidden in tests.", f"priv_import:{alias.name}"))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and node.module.split(".")[0] not in _ALLOW_PRIV_IMPORT_TOP:
            if any(_is_single_private(p) for p in node.module.split(".")):
                violations.append(_v(Severity.ERROR, "test_private_import", mod_ctx.rel_path, node.lineno, f"Cross-module private import from '{node.module}' is forbidden in tests.", f"priv_import:{node.module}"))
            for alias in node.names:
                if _is_single_private(alias.name):
                    violations.append(_v(Severity.ERROR, "test_private_import", mod_ctx.rel_path, node.lineno, f"Cross-module private import '{alias.name}' from '{node.module}' is forbidden in tests.", f"priv_import:{node.module}.{alias.name}"))
        elif isinstance(node, ast.Call):
            is_getattr = (isinstance(node.func, ast.Name) and node.func.id == "getattr") or (isinstance(node.func, ast.Attribute) and node.func.attr == "getattr" and isinstance(node.func.value, ast.Name) and node.func.value.id == "builtins")
            if is_getattr and len(node.args) >= 3 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str) and _is_single_private(node.args[1].value):
                violations.append(_v(Severity.ERROR, "test_private_import", mod_ctx.rel_path, node.lineno, f"Defensive getattr fallback for private attribute '{node.args[1].value}' is forbidden in tests.", f"priv_getattr:{node.args[1].value}"))
    return violations

def _const_truth(node: ast.expr) -> bool | None:
    """Return static boolean truth value when expression is deterministically constant."""
    def eval_const(expr: ast.expr) -> Any:
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            truth = _const_truth(expr.operand)
            return _SENTINEL if truth is None else (not truth)
        try:
            return ast.literal_eval(expr)
        except (ValueError, TypeError):
            return _SENTINEL
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        if not node.elts:
            return False
        if any(
            not isinstance(elt, ast.Starred) or _const_truth(elt.value) is True
            for elt in node.elts
        ):
            return True
        return None
    if isinstance(node, ast.Dict):
        if not node.keys:
            return False
        if any(
            k is not None or _const_truth(v) is True
            for k, v in zip(node.keys, node.values)
        ):
            return True
        return None
    if isinstance(node, ast.Compare):
        cur = eval_const(node.left)
        if cur is not _SENTINEL:
            for op, comp in zip(node.ops, node.comparators):
                nxt, fn = eval_const(comp), _CMP_OPS.get(type(op))
                if nxt is _SENTINEL or fn is None:
                    return None
                try:
                    if not fn(cur, nxt):
                        return False
                except TypeError:
                    return None
                cur = nxt
            return True
        return None
    if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.Or, ast.And)):
        vals = [_const_truth(v) for v in node.values]
        target = isinstance(node.op, ast.Or)
        if any(v is target for v in vals):
            return target
        return (not target) if all(v is (not target) for v in vals) else None
    val = eval_const(node)
    return None if val is _SENTINEL else bool(val)

def _is_skip_marker_expr(expr: ast.expr) -> bool:
    """Return True when decorator or pytestmark expression denotes skip or xfail."""
    if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        return any(_is_skip_marker_expr(elt) for elt in expr.elts)
    target = expr.func if isinstance(expr, ast.Call) else expr
    ident = ""
    if isinstance(target, ast.Name):
        ident = target.id.lower()
    elif isinstance(target, ast.Attribute):
        ident = target.attr.lower()
    return any(tok in ident for tok in ("skip", "skipif", "xfail", "skiptest"))

def _collect_nested_fns(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
) -> dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Collect nested functions defined directly in fn's executable scope."""
    nested: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    queue: deque[ast.AST] = deque(fn.body)
    while queue:
        node = queue.popleft()
        if isinstance(node, _FN_TYPES):
            nested.setdefault(node.name, []).append(node)
            continue
        if isinstance(node, (ast.ClassDef, ast.Lambda)):
            continue
        queue.extend(ast.iter_child_nodes(node))
    return nested


def _is_verified_method_call(
    func: ast.Attribute,
    cls_name: str | None,
    v_methods: dict[str, set[str]],
    local_classes: dict[str, ast.ClassDef],
    var_classes: dict[str, str],
) -> bool:
    """Return True when an attribute call targets a verified method or super delegation."""
    attr, recv = func.attr, func.value
    if (
        isinstance(recv, ast.Call)
        and isinstance(recv.func, ast.Name)
        and recv.func.id == "super"
    ):
        return bool(
            cls_name
            and cls_name in local_classes
            and any(
                isinstance(base, ast.Name) and attr in v_methods.get(base.id, ())
                for base in local_classes[cls_name].bases
            )
        )
    owner = ""
    if isinstance(recv, ast.Name):
        owner = (
            cls_name
            if (cls_name and recv.id in ("self", "cls"))
            else var_classes.get(recv.id, recv.id)
        )
    elif isinstance(recv, ast.Call) and isinstance(recv.func, ast.Name):
        owner = recv.func.id
    return attr in v_methods.get(owner, ())


def _has_effective_check(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    cls_name: str | None,
    v_funcs: set[str],
    v_methods: dict[str, set[str]],
    local_classes: dict[str, ast.ClassDef],
    mod_vars: dict[str, str],
) -> bool:
    """Return True when fn executes an assert, raises/warns call, or verified helper."""
    exec_nodes = list(_iter_exec_nodes(fn))
    var_classes = dict(mod_vars)
    for sub in exec_nodes:
        val, targets = _assign_rhs_targets(sub)
        if (
            isinstance(val, ast.Call)
            and isinstance(val.func, ast.Name)
            and val.func.id in local_classes
        ):
            var_classes.update(
                {t.id: val.func.id for t in targets if isinstance(t, ast.Name)}
            )

    nested_fns = _collect_nested_fns(fn)
    eff_v_funcs = {name for name in v_funcs if name not in nested_fns}
    while nested_fns:
        changed = False
        for fname, defs in nested_fns.items():
            if fname not in eff_v_funcs and all(
                _has_effective_check(
                    dfn, cls_name, eff_v_funcs, v_methods, local_classes, var_classes
                )
                for dfn in defs
            ):
                eff_v_funcs.add(fname)
                changed = True
        if not changed:
            break

    for sub in exec_nodes:
        if isinstance(sub, ast.Assert):
            return True
        if isinstance(sub, ast.Call):
            callee = _callee_name(sub).lower()
            if (
                callee in ("raises", "warns")
                or callee.startswith("assert")
                or (isinstance(sub.func, ast.Name) and sub.func.id in eff_v_funcs)
            ):
                return True
            if isinstance(sub.func, ast.Attribute) and _is_verified_method_call(
                sub.func, cls_name, v_methods, local_classes, var_classes
            ):
                return True
    return False


def _check_vacuous_assertions(mod_ctx: ModuleContext) -> list[Violation]:
    """Detect tautological assert statements and assertion-free test functions."""
    violations = [_v(Severity.ERROR, "test_vacuous_assertion", mod_ctx.rel_path, n.lineno, "Tautological assertion always evaluates to True.", "tautology") for n in ast.walk(mod_ctx.tree) if isinstance(n, ast.Assert) and _const_truth(n.test) is True]
    local_classes = {s.name: s for s in mod_ctx.tree.body if isinstance(s, ast.ClassDef)}
    own_methods = {
        cname: {m.name for m in cnode.body if isinstance(m, _FN_TYPES)}
        for cname, cnode in local_classes.items()
    }
    mod_vars: dict[str, str] = {}
    for stmt in mod_ctx.tree.body:
        val, tgts = _assign_rhs_targets(stmt)
        if isinstance(val, ast.Call) and isinstance(val.func, ast.Name) and val.func.id in local_classes:
            mod_vars.update({t.id: val.func.id for t in tgts if isinstance(t, ast.Name)})
    v_funcs, v_methods = set(), {name: set() for name in local_classes}
    while True:
        changed = False
        for fn in [s for s in mod_ctx.tree.body if isinstance(s, _FN_TYPES)]:
            if fn.name not in v_funcs and _has_effective_check(fn, None, v_funcs, v_methods, local_classes, mod_vars):
                v_funcs.add(fn.name)
                changed = True
        for cname, cnode in local_classes.items():
            for base in cnode.bases:
                if isinstance(base, ast.Name) and base.id in v_methods:
                    inherited = v_methods[base.id] - own_methods[cname]
                    if not inherited.issubset(v_methods[cname]):
                        v_methods[cname].update(inherited)
                        changed = True
            for m in cnode.body:
                if isinstance(m, _FN_TYPES) and m.name not in v_methods[cname] and _has_effective_check(m, cname, v_funcs, v_methods, local_classes, mod_vars):
                    v_methods[cname].add(m.name)
                    changed = True
        if not changed:
            break
    mod_skip = any(val is not None and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in tgts) and _is_skip_marker_expr(val) for s in mod_ctx.tree.body for val, tgts in [_assign_rhs_targets(s)])
    checks: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, str | None, bool, str]] = []
    for stmt in mod_ctx.tree.body:
        if isinstance(stmt, _FN_TYPES) and stmt.name.startswith("test_"):
            checks.append((stmt, None, mod_skip, f"Test function '{stmt.name}'"))
        elif isinstance(stmt, ast.ClassDef):
            cls_skip = mod_skip or any(_is_skip_marker_expr(d) for d in stmt.decorator_list) or any(val is not None and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in tgts) and _is_skip_marker_expr(val) for s in stmt.body for val, tgts in [_assign_rhs_targets(s)])
            checks.extend((m, stmt.name, cls_skip, f"Test method '{stmt.name}.{m.name}'") for m in stmt.body if isinstance(m, _FN_TYPES) and m.name.startswith("test_"))
    for fn, cname, inh_skip, label in checks:
        skipped = inh_skip or any(_is_skip_marker_expr(d) for d in fn.decorator_list) or any(isinstance(s, ast.Call) and _callee_name(s).lower() in _EXEMPT_CALL_NAMES for s in _iter_exec_nodes(fn))
        if not skipped and not _has_effective_check(fn, cname, v_funcs, v_methods, local_classes, mod_vars):
            violations.append(_v(Severity.ERROR, "test_vacuous_assertion", mod_ctx.rel_path, fn.lineno, f"{label} lacks assertions or raises/warns verification.", f"fn:{cname}.{fn.name}" if cname else f"fn:{fn.name}"))
    return violations


def _is_temp_rooted(expr: ast.expr, temp_vars: set[str]) -> bool:
    """Return True when expr derives from a temporary sandbox fixture or path."""
    if isinstance(expr, ast.Name):
        return expr.id in temp_vars
    if isinstance(expr, ast.Attribute):
        return _is_temp_rooted(expr.value, temp_vars)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Div, ast.Add)):
        return _is_temp_rooted(expr.left, temp_vars)
    if isinstance(expr, ast.JoinedStr):
        return (
            bool(expr.values)
            and isinstance(expr.values[0], ast.FormattedValue)
            and _is_temp_rooted(expr.values[0].value, temp_vars)
        )
    if isinstance(expr, ast.Call):
        if (
            isinstance(expr.func, ast.Attribute)
            and expr.func.attr in _TEMP_PATH_METHODS
            and _is_temp_rooted(expr.func.value, temp_vars)
        ):
            return True
        if (
            _callee_name(expr) in _TEMP_PATH_CALLS
            and expr.args
            and _is_temp_rooted(expr.args[0], temp_vars)
        ):
            return True
    return False


def _collect_temp_vars(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, exec_nodes: list[ast.AST]
) -> set[str]:
    """Propagate variable names bound to temporary directory fixtures within fn."""
    temp_vars = {
        a.arg
        for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)
        if a.arg in _TEMP_DOC_FIXTURES
    }
    while True:
        before = len(temp_vars)
        for sub in exec_nodes:
            val, targets = _assign_rhs_targets(sub)
            if val is not None and _is_temp_rooted(val, temp_vars):
                temp_vars.update(t.id for t in targets if isinstance(t, ast.Name))
            elif isinstance(sub, ast.NamedExpr) and _is_temp_rooted(
                sub.value, temp_vars
            ):
                temp_vars.add(sub.target.id)
            elif isinstance(sub, (ast.With, ast.AsyncWith)):
                for item in sub.items:
                    if isinstance(item.optional_vars, ast.Name) and _is_temp_rooted(
                        item.context_expr, temp_vars
                    ):
                        temp_vars.add(item.optional_vars.id)
        if len(temp_vars) == before:
            break
    return temp_vars


def _is_temp_io_call(call: ast.Call, temp_vars: set[str]) -> bool:
    """Return True when a read or open call targets a temporary-fixture-rooted path."""
    if isinstance(call.func, ast.Attribute) and _is_temp_rooted(
        call.func.value, temp_vars
    ):
        return True
    if _callee_name(call) == "open":
        if call.args and _is_temp_rooted(call.args[0], temp_vars):
            return True
        for kw in call.keywords:
            if kw.arg == "file" and _is_temp_rooted(kw.value, temp_vars):
                return True
    return False


def _path_str(expr: ast.expr, temp_vars: set[str]) -> str | None:
    """Extract normalized path string from literal, f-string, Path division, or join call."""
    if _is_temp_rooted(expr, temp_vars):
        return None
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.JoinedStr):
        return (
            "".join(
                v.value
                if isinstance(v, ast.Constant) and isinstance(v.value, str)
                else "_"
                for v in expr.values
            )
            or None
        )
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
        right = _path_str(expr.right, temp_vars)
        if right is None:
            return None
        left = _path_str(expr.left, temp_vars)
        return f"{left.rstrip(_PATH_SEPS)}/{right.lstrip(_PATH_SEPS)}" if left else right
    if isinstance(expr, ast.Call) and _callee_name(expr) in (
        "Path",
        "PurePath",
        "PurePosixPath",
        "PosixPath",
        "join",
    ):
        parts = [p for arg in expr.args if (p := _path_str(arg, temp_vars))]
        if parts:
            return "/".join(
                p.strip(_PATH_SEPS)
                if i > 0 or len(parts) < len(expr.args)
                else p.rstrip(_PATH_SEPS)
                for i, p in enumerate(parts)
            )
    return None


def _iter_non_temp_exec_nodes(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, temp_vars: set[str]
) -> Iterator[ast.AST]:
    """Yield execution nodes in fn skipping nested defs and temp-rooted subtrees."""
    queue: deque[ast.AST] = deque(
        n for n in fn.body if not isinstance(n, _NESTED_DEFS)
    )
    while queue:
        node = queue.popleft()
        if isinstance(node, ast.expr) and _is_temp_rooted(node, temp_vars):
            continue
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, _NESTED_DEFS):
                queue.append(child)


def _check_warning_patterns(mod_ctx: ModuleContext, warn_test_lines: int) -> list[Violation]:
    """Check ephemeral naming, private method calls, raw doc assertions, and test module budget."""
    violations: list[Violation] = []
    if _EPHEMERAL_STEM_RE.search(stem := Path(mod_ctx.rel_path).stem):
        violations.append(_v(Severity.WARNING, "test_ephemeral_naming", mod_ctx.rel_path, 1, f"Ephemeral test module name '{stem}' should be merged into its domain test file.", f"stem:{stem}"))
    if mod_ctx.lines > warn_test_lines:
        violations.append(_v(Severity.WARNING, "test_module_budget", mod_ctx.rel_path, 1, f"Test module {mod_ctx.rel_path} has {mod_ctx.lines} lines, exceeding warning threshold {warn_test_lines}.", "test_module_lines"))
    for node in ast.walk(mod_ctx.tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and _is_single_private(node.func.attr) and not (isinstance(node.func.value, ast.Name) and node.func.value.id in _ALLOW_PRIV_CALL_RECV):
            violations.append(_v(Severity.WARNING, "test_private_access", mod_ctx.rel_path, node.lineno, f"Direct private method call '.{node.func.attr}()' couples tests to internal implementation.", f"priv_call:{node.func.attr}"))
        elif isinstance(node, _FN_TYPES) and node.name.startswith("test_"):
            exec_nodes = list(_iter_exec_nodes(node))
            temp_vars = _collect_temp_vars(node, exec_nodes)
            path_strs = [
                p
                for sub in _iter_non_temp_exec_nodes(node, temp_vars)
                if isinstance(sub, ast.expr) and (p := _path_str(sub, temp_vars)) is not None
            ]
            read_lines = [
                s.lineno
                for s in exec_nodes
                if isinstance(s, ast.Call)
                and (
                    (
                        isinstance(s.func, ast.Attribute)
                        and s.func.attr in ("read_text", "read_bytes")
                    )
                    or _callee_name(s) == "open"
                )
                and not _is_temp_io_call(s, temp_vars)
            ]
            if read_lines and any(_DOC_NAMES_RE.search(p) for p in path_strs):
                violations.append(_v(Severity.WARNING, "test_raw_doc_assertion", mod_ctx.rel_path, min(read_lines), f"Test '{node.name}' reads documentation directly via file IO.", f"raw_doc:{node.name}"))
    return violations

def _extract_import_sets(node: ast.AST) -> tuple[set[str], set[str], set[str], bool]:
    """Extract non-stdlib/non-pytest symbols, subprocess/importlib aliases, and star flag."""
    grounded, subp, implib, has_star = set(), set(), set(), False
    exec_map = {"subprocess": subp, "importlib": implib}
    for sub in ast.walk(node):
        if not isinstance(sub, (ast.Import, ast.ImportFrom)):
            continue
        is_from = isinstance(sub, ast.ImportFrom)
        if is_from and sub.level == 0 and not sub.module:
            continue
        is_rel = is_from and sub.level > 0
        mod_top = (sub.module or "").split(".")[0] if (is_from and not is_rel) else ""
        for a in sub.names:
            top = mod_top if is_from else a.name.split(".")[0]
            bound = a.asname or (a.name if is_from else top)
            if top in exec_map:
                exec_map[top].add(bound)
            if is_rel or top not in _NON_GROUNDED_TOP:
                has_star = has_star or a.name == "*"
                if a.name != "*":
                    grounded.add(bound)
    return grounded, subp, implib, has_star

def _node_uses_grounding(node: ast.AST, grounded: set[str], subp: set[str], implib: set[str]) -> bool:
    """Return True when node uses grounded imports or calls subprocess/importlib."""
    local_g, local_s, local_i, has_star = _extract_import_sets(node)
    if local_g or has_star:
        return True
    all_exec = subp | implib | local_s | local_i
    return any((isinstance(s, ast.Name) and s.id in grounded) or (isinstance(s, ast.Call) and ((isinstance(s.func, ast.Name) and s.func.id in all_exec) or (isinstance(s.func, ast.Attribute) and isinstance(s.func.value, ast.Name) and s.func.value.id in all_exec))) for s in ast.walk(node))

def _extract_parametrize_names(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> set[str]:
    """Extract parameter names declared by @pytest.mark.parametrize decorators."""
    names: set[str] = set()
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and _callee_name(dec) == "parametrize":
            arg_expr = dec.args[0] if dec.args else next((kw.value for kw in dec.keywords if kw.arg == "argnames"), None)
            if isinstance(arg_expr, ast.Constant) and isinstance(arg_expr.value, str):
                names.update(p for p in re.split(r"[\s,]+", arg_expr.value.strip()) if p)
            elif isinstance(arg_expr, (ast.List, ast.Tuple)):
                names.update(e.value.strip() for e in arg_expr.elts if isinstance(e, ast.Constant) and isinstance(e.value, str) and e.value.strip())
    return names

def _check_ungrounded_cases(mod_ctx: ModuleContext) -> list[Violation]:
    """Detect top-level test functions and class test methods lacking production grounding."""
    def uses_attr(node: ast.AST, attrs: set[str], cname: str) -> bool:
        return bool(attrs) and any(isinstance(s, ast.Attribute) and s.attr in attrs and isinstance(s.value, ast.Name) and s.value.id in ("self", "cls", cname) for s in ast.walk(node))
    violations: list[Violation] = []
    grounded, subp, implib, _ = _extract_import_sets(ast.Module(body=[s for s in mod_ctx.tree.body if isinstance(s, (ast.Import, ast.ImportFrom))], type_ignores=[]))
    while True:
        before = len(grounded)
        for stmt in mod_ctx.tree.body:
            if ((isinstance(stmt, _FN_TYPES) and not stmt.name.startswith("test_")) or (isinstance(stmt, ast.ClassDef) and not stmt.name.startswith("Test"))) and _node_uses_grounding(stmt, grounded, subp, implib):
                grounded.add(stmt.name)
            elif (rhs := _assign_rhs_targets(stmt))[0] is not None and _node_uses_grounding(rhs[0], grounded, subp, implib):
                grounded.update(t.id for t in rhs[1] if isinstance(t, ast.Name))
        if len(grounded) == before:
            break
    checks: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, str, set[str], set[str], bool, str]] = []
    for stmt in mod_ctx.tree.body:
        if isinstance(stmt, _FN_TYPES) and stmt.name.startswith("test_"):
            checks.append((stmt, "", set(), set(), False, f"Test target '{stmt.name}'"))
        elif isinstance(stmt, ast.ClassDef) and stmt.name.startswith("Test"):
            cls_params = _extract_parametrize_names(stmt)
            base_ok = any(_node_uses_grounding(b, grounded, subp, implib) for b in stmt.bases)
            cls_attrs: set[str] = set()
            for member in stmt.body:
                val, targets = _assign_rhs_targets(member)
                if val is not None and _node_uses_grounding(val, grounded, subp, implib):
                    cls_attrs.update(t.id for t in targets if isinstance(t, ast.Name))
                elif isinstance(member, _FN_TYPES) and (member.name in _SETUP_NAMES or any((isinstance(d, ast.Name) and d.id == "fixture") or (isinstance(d, ast.Attribute) and d.attr == "fixture") or (isinstance(d, ast.Call) and _callee_name(d) == "fixture") for d in member.decorator_list)):
                    local_g = set(grounded) | {a.arg for a in (*member.args.posonlyargs, *member.args.args, *member.args.kwonlyargs) if a.arg not in (_STD_TEST_PARAMS | cls_params)}
                    while True:
                        before = len(local_g) + len(cls_attrs)
                        for sub in _iter_exec_nodes(member):
                            sval, stgts = _assign_rhs_targets(sub)
                            if sval is not None and _node_uses_grounding(sval, local_g, subp, implib):
                                local_g.update(t.id for t in stgts if isinstance(t, ast.Name))
                                cls_attrs.update(t.attr for t in stgts if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id in ("self", "cls"))
                        if len(local_g) + len(cls_attrs) == before:
                            break
            cls_methods: set[str] = set()
            while True:
                before = len(cls_methods)
                for m in stmt.body:
                    if isinstance(m, _FN_TYPES) and not m.name.startswith("test_") and (_node_uses_grounding(m, grounded, subp, implib) or uses_attr(m, cls_attrs | cls_methods, stmt.name)):
                        cls_methods.add(m.name)
                if len(cls_methods) == before:
                    break
            checks.extend((m, stmt.name, cls_params, cls_attrs | cls_methods, base_ok, f"Test method '{stmt.name}.{m.name}'") for m in stmt.body if isinstance(m, _FN_TYPES) and m.name.startswith("test_"))
    for fn, cname, cls_params, g_attrs, base_ok, label in checks:
        ignored = _STD_TEST_PARAMS | cls_params | _extract_parametrize_names(fn)
        if not (base_ok or _node_uses_grounding(fn, grounded, subp, implib) or any(a.arg not in ignored for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)) or uses_attr(fn, g_attrs, cname)):
            violations.append(_v(Severity.WARNING, "test_ungrounded_case", mod_ctx.rel_path, fn.lineno, f"{label} does not reference production symbols, custom fixtures, or subprocess/importlib execution.", f"ungrounded:{fn.name}"))
    return violations

class TestContractRule(ArchitectureRule):
    """Enforces test contract boundaries on scanned test modules."""

    @property
    def rule_name(self) -> str:
        return "test_contract"

    def check(self, context: ProjectContext) -> list[Violation]:
        """Execute static test contract rules across all test modules."""
        violations: list[Violation] = []
        if context.config.enforce_test_contract:
            for mod_ctx in context.test_modules.values():
                if not mod_ctx.is_pkg:
                    for fn in (_check_blocking_hygiene, _check_vacuous_assertions, _check_ungrounded_cases):
                        violations.extend(fn(mod_ctx))
                    violations.extend(_check_warning_patterns(mod_ctx, context.config.warn_test_module_lines))
        return sorted(violations, key=lambda v: (v.path, v.lineno, v.rule_name))
