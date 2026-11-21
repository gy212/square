"""Static architecture rules for cleanliness, junk drawer ban, pure exports, and docstrings."""

import ast
from pathlib import Path
import re

from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ProjectContext

_JUNK_NAME = re.compile(r"(^|_)(utils?|helpers?|common|misc)(_|$)", re.IGNORECASE)
_BLURRED_CONJUNCTIONS: tuple[str, ...] = ("以及", "兼顾", "同时负责", "并负责")


class CleanlinessRule(ArchitectureRule):
    """Enforces zero junk-drawer modules or directories across the project."""

    @property
    def rule_name(self) -> str:
        return "junk_drawer"

    def check(self, context: ProjectContext) -> list[Violation]:
        if not context.config.ban_utils:
            return []
        violations: list[Violation] = []

        for mod_ctx in context.modules.values():
            if mod_ctx.is_test:
                continue

            path_segments = mod_ctx.rel_path.replace(".py", "").split("/")
            for seg in path_segments:
                if _JUNK_NAME.search(seg):
                    violations.append(
                        Violation(
                            rule_name=self.rule_name,
                            path=mod_ctx.rel_path,
                            lineno=1,
                            message=(
                                f"Junk-drawer module or directory '{seg}' forbidden in {mod_ctx.rel_path}. "
                                "Sink domain logic into specialized domain modules instead."
                            ),
                            severity=Severity.ERROR,
                            symbol=f"seg:{seg}",
                        )
                    )
                    break

        return violations


class PureInitRule(ArchitectureRule):
    """Enforces that __init__.py files strictly serve as pure public API exports."""

    @property
    def rule_name(self) -> str:
        return "pure_init"

    def check(self, context: ProjectContext) -> list[Violation]:
        if not context.config.pure_init_only:
            return []
        violations: list[Violation] = []

        for mod_ctx in context.modules.values():
            if not mod_ctx.is_pkg or mod_ctx.is_test:
                continue

            for stmt in mod_ctx.tree.body:
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
                    if isinstance(stmt.value.value, str):
                        continue

                if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                    continue

                if isinstance(stmt, ast.Assign):
                    target_names = [
                        t.id for t in stmt.targets if isinstance(t, ast.Name)
                    ]
                    if all(name in ("__all__", "__version__") for name in target_names):
                        continue

                if isinstance(stmt, ast.AnnAssign) and isinstance(
                    stmt.target, ast.Name
                ):
                    if stmt.target.id in ("__all__", "__version__"):
                        continue

                if isinstance(stmt, ast.If):
                    test = stmt.test
                    test_id = (
                        test.id
                        if isinstance(test, ast.Name)
                        else getattr(test, "attr", None)
                    )
                    if test_id == "TYPE_CHECKING":
                        continue

                violations.append(
                    Violation(
                        rule_name=self.rule_name,
                        path=mod_ctx.rel_path,
                        lineno=stmt.lineno,
                        message=(
                            f"__init__.py must only export public API. Forbidden statement: "
                            f"{type(stmt).__name__} on line {stmt.lineno}."
                        ),
                        severity=Severity.ERROR,
                        symbol=f"stmt:{type(stmt).__name__}",
                    )
                )

        return violations


class DocstringRule(ArchitectureRule):
    """Enforces that every Python module declares its single core responsibility in docstring."""

    @property
    def rule_name(self) -> str:
        return "mandatory_docstring"

    def check(self, context: ProjectContext) -> list[Violation]:
        if not context.config.require_docstring_responsibility:
            return []
        violations: list[Violation] = []

        for mod_ctx in context.modules.values():
            if mod_ctx.is_test:
                continue
            if mod_ctx.is_pkg and not mod_ctx.tree.body:
                continue

            docstring = ast.get_docstring(mod_ctx.tree)
            if not docstring or not docstring.strip():
                violations.append(
                    Violation(
                        rule_name=self.rule_name,
                        path=mod_ctx.rel_path,
                        lineno=1,
                        message=(
                            f"Module docstring missing or empty in {mod_ctx.rel_path}: "
                            "first sentence must clearly declare its single core responsibility."
                        ),
                        severity=Severity.ERROR,
                        symbol="missing",
                    )
                )
                continue

            first_line = docstring.strip().split("\n")[0].strip()
            if not first_line:
                violations.append(
                    Violation(
                        rule_name=self.rule_name,
                        path=mod_ctx.rel_path,
                        lineno=1,
                        message=(
                            f"Module docstring in {mod_ctx.rel_path} lacks a clear opening summary: "
                            "first sentence must declare single core responsibility."
                        ),
                        severity=Severity.ERROR,
                        symbol="empty",
                    )
                )
                continue

            first_sentence = first_line.split(".")[0].split("。")[0]
            for conj in _BLURRED_CONJUNCTIONS:
                if conj in first_sentence:
                    violations.append(
                        Violation(
                            rule_name=self.rule_name,
                            path=mod_ctx.rel_path,
                            lineno=1,
                            message=(
                                f"Module docstring in {mod_ctx.rel_path} contains blurred responsibility "
                                f"conjunction '{conj}': single responsibility rule violated."
                            ),
                            severity=Severity.ERROR,
                            symbol=f"conj:{conj}",
                        )
                    )
                    break

        return violations


_MECHANICAL_SLICE_NAME = re.compile(
    r"(^|_)(part_?\d+|step_?\d+|impl)(_|$)", re.IGNORECASE
)


class MechanicalSlicingRule(ArchitectureRule):
    """Enforces ban on mechanical file slicing (e.g. part2, step1, _impl) to evade line limits."""

    @property
    def rule_name(self) -> str:
        return "mechanical_slicing"

    def check(self, context: ProjectContext) -> list[Violation]:
        if not context.config.ban_mechanical_slicing:
            return []
        violations: list[Violation] = []

        for mod_ctx in context.modules.values():
            if mod_ctx.is_test:
                continue

            stem = Path(mod_ctx.rel_path).stem
            path_segments = mod_ctx.rel_path.replace(".py", "").split("/")
            for seg in (*path_segments, stem):
                if _MECHANICAL_SLICE_NAME.search(seg):
                    violations.append(
                        Violation(
                            rule_name=self.rule_name,
                            path=mod_ctx.rel_path,
                            lineno=1,
                            message=(
                                f"Mechanical slicing pattern forbidden in '{seg}' ({mod_ctx.rel_path}). "
                                "Split modules by domain responsibility instead of arbitrary parts or steps."
                            ),
                            severity=Severity.ERROR,
                            symbol=f"seg:{seg}",
                        )
                    )
                    break

        return violations
