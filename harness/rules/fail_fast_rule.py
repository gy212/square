"""Static architecture rules enforcing internal Fail-Fast contracts and anti-walling."""

import ast

from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ProjectContext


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


class FailFastRule(ArchitectureRule):
    """Enforces Fail-Fast principles: bans defensive getattr walling and silent exception swallowing."""

    @property
    def rule_name(self) -> str:
        return "fail_fast"

    def check(self, context: ProjectContext) -> list[Violation]:
        violations: list[Violation] = []
        try_types = (ast.Try, getattr(ast, "TryStar", ast.Try))

        for mod_name, mod_ctx in context.modules.items():
            if "tests/" in mod_ctx.rel_path:
                continue

            for node in ast.walk(mod_ctx.tree):
                # 1. Defensive getattr(self, "_...") and __dict__.get("_...") detection
                if isinstance(node, ast.Call):
                    is_getattr = False
                    attr_arg = None
                    target = None

                    if isinstance(node.func, ast.Name) and node.func.id == "getattr":
                        is_getattr = True
                        if len(node.args) >= 2:
                            target = node.args[0]
                            attr_arg = node.args[1]
                    elif (
                        isinstance(node.func, ast.Attribute)
                        and node.func.attr == "getattr"
                        and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == "builtins"
                    ):
                        is_getattr = True
                        if len(node.args) >= 2:
                            target = node.args[0]
                            attr_arg = node.args[1]
                    elif (
                        isinstance(node.func, ast.Attribute)
                        and node.func.attr == "get"
                        and isinstance(node.func.value, ast.Attribute)
                        and node.func.value.attr == "__dict__"
                    ):
                        is_getattr = True
                        if len(node.args) >= 1:
                            target = node.func.value.value
                            attr_arg = node.args[0]

                    if is_getattr and attr_arg is not None:
                        is_priv, attr_name = _is_private_attr_node(attr_arg)
                        if is_priv:
                            target_repr = (
                                target.id
                                if isinstance(target, ast.Name)
                                else "target"
                            )
                            violations.append(
                                Violation(
                                    rule_name="fail_fast_defensive_getattr",
                                    path=mod_ctx.rel_path,
                                    lineno=node.lineno,
                                    message=(
                                        f"Defensive getattr walling on private attribute '{attr_name}' "
                                        f"detected on {target_repr}. Use explicit state management."
                                    ),
                                    severity=Severity.ERROR,
                                )
                            )

                # 2. Blanket exception swallowing detection
                if isinstance(node, try_types):
                    for handler in getattr(node, "handlers", []):
                        is_blanket = False
                        if handler.type is None:
                            is_blanket = True
                        elif isinstance(handler.type, ast.Name) and handler.type.id in (
                            "Exception",
                            "BaseException",
                        ):
                            is_blanket = True
                        elif isinstance(handler.type, ast.Tuple):
                            if any(
                                isinstance(elt, ast.Name)
                                and elt.id in ("Exception", "BaseException")
                                for elt in handler.type.elts
                            ):
                                is_blanket = True

                        if is_blanket and handler.body:
                            if all(_is_swallow_stmt(stmt) for stmt in handler.body):
                                violations.append(
                                    Violation(
                                        rule_name="fail_fast_silent_swallowing",
                                        path=mod_ctx.rel_path,
                                        lineno=handler.lineno,
                                        message=(
                                            "Silent exception swallowing detected in blanket exception handler. "
                                            "Preserve crash context, log error, or re-raise."
                                        ),
                                        severity=Severity.ERROR,
                                    )
                                )

        return violations
