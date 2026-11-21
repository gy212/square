"""Static architecture rules enforcing internal Fail-Fast contracts and anti-walling."""

import ast

from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ProjectContext

_TRY_TYPES = (ast.Try, getattr(ast, "TryStar", ast.Try))


def _is_private_attr_node(node: ast.AST) -> tuple[bool, str]:
    """Check if AST node resolves to a private attribute name starting with underscore."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.startswith("_"), node.value
    if isinstance(node, ast.JoinedStr) and node.values:
        first = node.values[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value.startswith("_"), "<f-string>"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
            return node.left.value.startswith("_"), "<binop>"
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


def _detect_silent_swallowing(node: ast.AST, rel_path: str) -> list[Violation]:
    """Return Violations for blanket except handlers that silently swallow errors."""
    violations: list[Violation] = []
    for handler in getattr(node, "handlers", []):
        is_blanket = False
        if handler.type is None:
            is_blanket = True
        elif isinstance(handler.type, ast.Name) and handler.type.id in (
            "Exception",
            "BaseException",
        ):
            is_blanket = True
        elif isinstance(handler.type, ast.Tuple) and any(
            isinstance(elt, ast.Name) and elt.id in ("Exception", "BaseException")
            for elt in handler.type.elts
        ):
            is_blanket = True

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

            for node in ast.walk(mod_ctx.tree):
                if ban_getattr and isinstance(node, ast.Call):
                    found = _detect_defensive_getattr(node, mod_ctx.rel_path)
                    if found is not None:
                        violations.append(found)
                if ban_swallow and isinstance(node, _TRY_TYPES):
                    violations.extend(
                        _detect_silent_swallowing(node, mod_ctx.rel_path)
                    )

        return violations
