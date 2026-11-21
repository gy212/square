"""Static AST and token rules to detect compression cheating and line-budget evasion."""

import ast
from pathlib import Path

from harness.ast.standard_parser import StandardAstParser
from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ProjectContext

RULE_NAME = "anti_cheat_compression"


class AntiCheatRule(ArchitectureRule):
    """Detects compression cheating: semicolons, nested ternaries, single-line compounds, and monstrous comprehensions."""

    def __init__(self, parser: StandardAstParser | None = None) -> None:
        self._parser = parser or StandardAstParser()

    @property
    def rule_name(self) -> str:
        return RULE_NAME

    def check(self, context: ProjectContext) -> list[Violation]:
        """Execute anti-cheating checks on all project modules."""
        if not context.config.ban_compression_cheating:
            return []
        violations: list[Violation] = []
        for mod_ctx in context.modules.values():
            if mod_ctx.is_test:
                continue

            violations.extend(
                self._parser.detect_anti_cheating_source(
                    mod_ctx.raw_code, rel_path=mod_ctx.rel_path
                )
            )
            violations.extend(
                self._check_monstrous_comprehensions(mod_ctx.tree, mod_ctx.rel_path)
            )

        return sorted(violations, key=lambda v: (v.path, v.lineno, v.message))

    def check_source(self, code: str, rel_path: str = "<string>") -> list[Violation]:
        """Run all anti-cheating checks on source code string."""
        violations = list(
            self._parser.detect_anti_cheating_source(code, rel_path=rel_path)
        )
        parse_res = self._parser.parse_source(code, rel_path=rel_path)
        if parse_res.syntax_valid and parse_res.tree is not None:
            violations.extend(
                self._check_monstrous_comprehensions(parse_res.tree, rel_path)
            )
        return sorted(violations, key=lambda v: (v.lineno, v.message))

    def check_file(self, path: Path | str) -> list[Violation]:
        """Run all anti-cheating checks on file path."""
        p = Path(path)
        try:
            code = p.read_text(encoding="utf-8-sig")
            return self.check_source(code, rel_path=p.as_posix())
        except Exception as exc:
            return [
                Violation(
                    rule_name=RULE_NAME,
                    path=p.as_posix(),
                    lineno=1,
                    message=f"Failed to read file for anti-cheat verification: {exc}",
                    severity=Severity.ERROR,
                )
            ]

    def _check_monstrous_comprehensions(
        self, tree: ast.AST, rel_path: str
    ) -> list[Violation]:
        """Detect comprehensions with >2 generators, >2 filters, or >3 total clauses."""
        violations = []
        comp_types = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)

        for node in ast.walk(tree):
            if isinstance(node, comp_types):
                g_count = len(node.generators)
                f_count = sum(len(g.ifs) for g in node.generators)
                total = g_count + f_count
                span = getattr(node, "end_lineno", node.lineno) - node.lineno + 1

                reasons = []
                if g_count > 2:
                    reasons.append(f"{g_count} generators (> 2)")
                if f_count > 2:
                    reasons.append(f"{f_count} filters (> 2)")
                if total > 3:
                    reasons.append(f"{total} total clauses (> 3)")
                if total >= 3 and span == 1:
                    reasons.append(f"{total} clauses collapsed onto single line")

                if reasons:
                    detail = ", ".join(reasons)
                    violations.append(
                        Violation(
                            rule_name=f"{RULE_NAME}.monstrous_comprehension",
                            path=rel_path,
                            lineno=node.lineno,
                            message=(
                                f"Compression cheating: monstrous {type(node).__name__} on "
                                f"line {node.lineno} ({detail}). "
                                "Refactor into an explicit loop or dedicated function."
                            ),
                            severity=Severity.ERROR,
                            symbol="monstrous_comprehension",
                        )
                    )
        return violations
