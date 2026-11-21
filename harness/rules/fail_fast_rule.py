"""Static architecture rules enforcing internal Fail-Fast contracts and anti-walling."""

import ast

from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ProjectContext

_TRY_TYPES = (ast.Try, getattr(ast, "TryStar", ast.Try))
_BLANKET_EXC_NAMES = ("Exception", "BaseException")


def _is_single_private_name(name: str) -> bool:
    """Return True for single-underscore private names, excluding dunder attributes."""
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _is_private_attr_node(node: ast.AST) -> tuple[bool, str]:
    """Check if AST node resolves to a private attribute name starting with single underscore."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return _is_single_private_name(node.value), node.value
    if isinstance(node, ast.JoinedStr) and node.values:
        first = node.values[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            last = node.values[-1]
            is_dunder = (
                len(node.values) >= 2
                and first.value.startswith("__")
                and isinstance(last, ast.Constant)
                and isinstance(last.value, str)
                and last.value.endswith("__")
            )
            if first.value.startswith("_") and not is_dunder:
                return True, "<f-string>"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
            if isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
                combined = node.left.value + node.right.value
                return _is_single_private_name(combined), combined
            is_dunder = (
                node.left.value.startswith("__")
                and isinstance(node.right, ast.Constant)
                and isinstance(node.right.value, str)
                and node.right.value.endswith("__")
            )
            if node.left.value.startswith("_") and not is_dunder:
                return True, "<binop>"
    return False, ""


def _is_swallow_stmt(stmt: ast.AST) -> bool:
    """Check if statement represents silent exception swallowing (pass, continue, ..., return None)."""
    if isinstance(stmt, (ast.Pass, ast.Continue)):
        return True
    if (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and stmt.value.value is Ellipsis
    ):
        return True
    if isinstance(stmt, ast.Return):
        if stmt.value is None or (
            isinstance(stmt.value, ast.Constant) and stmt.value.value is None
        ):
            return True
    return False


def _detect_defensive_getattr(node: ast.Call, rel_path: str) -> Violation | None:
    """Return Violation when node is getattr(x, '_priv') or __dict__.get('_priv')."""
    attr_arg = None
    target = None

    if isinstance(node.func, ast.Name) and node.func.id == "getattr":
        if len(node.args) >= 2:
            target, attr_arg = node.args[0], node.args[1]
    elif (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "getattr"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "builtins"
    ):
        if len(node.args) >= 2:
            target, attr_arg = node.args[0], node.args[1]
    elif (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "__dict__"
    ):
        if len(node.args) >= 1:
            target, attr_arg = node.func.value.value, node.args[0]

    if attr_arg is None:
        return None
    is_priv, attr_name = _is_private_attr_node(attr_arg)
    if not is_priv:
        return None
    target_repr = target.id if isinstance(target, ast.Name) else "target"
    return Violation(
        rule_name="fail_fast_defensive_getattr",
        path=rel_path,
        lineno=node.lineno,
        message=(
            f"Defensive getattr walling on private attribute '{attr_name}' "
            f"detected on {target_repr}. Use explicit state management."
        ),
        severity=Severity.ERROR,
        symbol=f"getattr:{attr_name}",
    )


def _collect_builtin_exc_aliases(tree: ast.AST) -> tuple[set[str], set[str]]:
    """Collect module and symbol aliases referencing builtins Exception/BaseException."""
    builtin_mods: set[str] = {"builtins"}
    blanket_names: set[str] = set(_BLANKET_EXC_NAMES)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "builtins":
                    builtin_mods.add(alias.asname or "builtins")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "builtins":
            for alias in node.names:
                if alias.name in _BLANKET_EXC_NAMES:
                    blanket_names.add(alias.asname or alias.name)
    return builtin_mods, blanket_names


def _is_blanket_exc_type(
    expr: ast.AST | None,
    builtin_mods: set[str],
    blanket_names: set[str],
) -> bool:
    """Return True when except clause type catches Exception, BaseException, or bare except."""
    if expr is None:
        return True
    if isinstance(expr, ast.Name):
        return expr.id in blanket_names
    if isinstance(expr, ast.Attribute):
        return (
            isinstance(expr.value, ast.Name)
            and expr.value.id in builtin_mods
            and expr.attr in _BLANKET_EXC_NAMES
        )
    if isinstance(expr, ast.Tuple):
        return any(
            _is_blanket_exc_type(elt, builtin_mods, blanket_names) for elt in expr.elts
        )
    return False


def _detect_silent_swallowing(
    node: ast.AST,
    rel_path: str,
    builtin_mods: set[str] | None = None,
    blanket_names: set[str] | None = None,
) -> list[Violation]:
    """Return Violations for blanket except handlers that silently swallow errors."""
    mods = builtin_mods if builtin_mods is not None else {"builtins"}
    names = blanket_names if blanket_names is not None else set(_BLANKET_EXC_NAMES)
    violations: list[Violation] = []
    for handler in getattr(node, "handlers", []):
        is_blanket = _is_blanket_exc_type(handler.type, mods, names)
        if is_blanket and handler.body and all(
            _is_swallow_stmt(stmt) for stmt in handler.body
        ):
            violations.append(
                Violation(
                    rule_name="fail_fast_silent_swallowing",
                    path=rel_path,
                    lineno=handler.lineno,
                    message=(
                        "Silent exception swallowing detected in blanket exception handler. "
                        "Preserve crash context, log error, or re-raise."
                    ),
                    severity=Severity.ERROR,
                    symbol="silent_except",
                )
            )
    return violations


class FailFastRule(ArchitectureRule):
    """Enforces Fail-Fast principles: bans defensive getattr walling and silent exception swallowing."""

    @property
    def rule_name(self) -> str:
        return "fail_fast"

    def check(self, context: ProjectContext) -> list[Violation]:
        ban_getattr = context.config.ban_defensive_getattr
        ban_swallow = context.config.ban_silent_swallowing
        if not ban_getattr and not ban_swallow:
            return []

        violations: list[Violation] = []
        for mod_ctx in context.modules.values():
            if mod_ctx.is_test:
                continue

            builtin_mods, blanket_names = (
                _collect_builtin_exc_aliases(mod_ctx.tree)
                if ban_swallow
                else (set(), set())
            )
            for node in ast.walk(mod_ctx.tree):
                if ban_getattr and isinstance(node, ast.Call):
                    found = _detect_defensive_getattr(node, mod_ctx.rel_path)
                    if found is not None:
                        violations.append(found)
                if ban_swallow and isinstance(node, _TRY_TYPES):
                    violations.extend(
                        _detect_silent_swallowing(
                            node, mod_ctx.rel_path, builtin_mods, blanket_names
                        )
                    )

        return violations
