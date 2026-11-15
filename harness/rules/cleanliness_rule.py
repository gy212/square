"""Static architecture rules for cleanliness, junk drawer ban, pure exports, and docstrings."""

import ast
from pathlib import Path
import re

from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ProjectContext

_JUNK_NAME = re.compile(r"(^|_)(utils?|helpers?|common|misc)(_|$)", re.IGNORECASE)


class CleanlinessRule(ArchitectureRule):
    """Enforces zero junk-drawer modules or directories across the project."""

    @property
    def rule_name(self) -> str:
        return "junk_drawer"

    def check(self, context: ProjectContext) -> list[Violation]:
        violations: list[Violation] = []

        for mod_name, mod_ctx in context.modules.items():
            if "tests/" in mod_ctx.rel_path:
                continue

            # Check module name segments and path parts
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
        violations: list[Violation] = []

        for mod_name, mod_ctx in context.modules.items():
            if not mod_ctx.is_pkg:
                continue

            for stmt in mod_ctx.tree.body:
                # 1. Module docstring is allowed
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
                    if isinstance(stmt.value.value, str):
                        continue

                # 2. Imports are allowed
                if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                    continue

                # 3. __all__ and __version__ assignments are allowed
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

                # 4. if TYPE_CHECKING: is allowed
                if isinstance(stmt, ast.If):
                    test = stmt.test
                    test_id = (
                        test.id
                        if isinstance(test, ast.Name)
                        else getattr(test, "attr", None)
                    )
                    if test_id == "TYPE_CHECKING":
                        continue

                # Any other statement is forbidden in __init__.py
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
                    )
                )

        return violations


class DocstringRule(ArchitectureRule):
    """Enforces that every Python module declares its single core responsibility in docstring."""

    @property
    def rule_name(self) -> str:
        return "mandatory_docstring"

    def check(self, context: ProjectContext) -> list[Violation]:
        violations: list[Violation] = []

        for mod_name, mod_ctx in context.modules.items():
            if "tests/" in mod_ctx.rel_path:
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
                    )
                )
                continue

            first_sentence = first_line.split(".")[0].split("。")[0]
            cleaned_sentence = first_sentence
            for safe_term in (
                "求和",
                "总和",
                "饱和",
                "中和",
                "温和",
                "调和",
                "和解",
                "平和",
                "协和",
            ):
                cleaned_sentence = cleaned_sentence.replace(safe_term, "")

            for conj in ("和", "以及", "兼顾"):
                if conj in cleaned_sentence:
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
        violations: list[Violation] = []

        for mod_name, mod_ctx in context.modules.items():
            if "tests/" in mod_ctx.rel_path:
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
                        )
                    )
                    break

        return violations
