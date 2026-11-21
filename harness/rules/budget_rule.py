"""Static architecture rules for module and function physical line budgets."""

from harness.ast.standard_parser import StandardAstParser
from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ProjectContext


class ModuleBudgetRule(ArchitectureRule):
    """Enforces physical line budgets on non-test Python modules."""

    @property
    def rule_name(self) -> str:
        return "module_budget"

    def check(self, context: ProjectContext) -> list[Violation]:
        violations: list[Violation] = []
        max_lines = context.config.max_module_lines
        warn_lines = context.config.warn_module_lines

        for mod_ctx in context.modules.values():
            if mod_ctx.is_test:
                continue

            lines = mod_ctx.lines
            if lines > max_lines:
                violations.append(
                    Violation(
                        rule_name=self.rule_name,
                        path=mod_ctx.rel_path,
                        lineno=1,
                        message=(
                            f"Module {mod_ctx.rel_path} has {lines} physical lines, "
                            f"exceeding the maximum budget of {max_lines} lines."
                        ),
                        severity=Severity.ERROR,
                        symbol="module_lines",
                    )
                )
            elif lines > warn_lines:
                violations.append(
                    Violation(
                        rule_name=self.rule_name,
                        path=mod_ctx.rel_path,
                        lineno=1,
                        message=(
                            f"Module {mod_ctx.rel_path} has {lines} physical lines, "
                            f"exceeding the warning threshold of {warn_lines} lines."
                        ),
                        severity=Severity.WARNING,
                        symbol="module_lines",
                    )
                )

        return violations


class FunctionBudgetRule(ArchitectureRule):
    """Enforces physical line budgets on non-test Python functions and methods."""

    @property
    def rule_name(self) -> str:
        return "function_budget"

    def check(self, context: ProjectContext) -> list[Violation]:
        violations: list[Violation] = []
        max_lines = context.config.max_function_lines

        for mod_ctx in context.modules.values():
            if mod_ctx.is_test:
                continue

            for defn in StandardAstParser.extract_definitions(mod_ctx.tree):
                if defn.kind not in ("function", "async_function"):
                    continue
                if defn.lines > max_lines:
                    violations.append(
                        Violation(
                            rule_name=self.rule_name,
                            path=mod_ctx.rel_path,
                            lineno=defn.lineno,
                            message=(
                                f"Function '{defn.qualname}' has {defn.lines} physical lines, "
                                f"exceeding the maximum budget of {max_lines} lines."
                            ),
                            severity=Severity.ERROR,
                            symbol=f"fn:{defn.qualname}",
                        )
                    )

        return violations
