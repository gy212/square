"""Static architecture rules engine execution and project context builder."""

from abc import ABC, abstractmethod
import ast
from dataclasses import dataclass, field
import importlib
from pathlib import Path
from typing import Any, Sequence

from harness.ast.standard_parser import StandardAstParser
from harness.config.schema import RuleConfig
from harness.foundation.exceptions import ArchitectureViolationError
from harness.foundation.types import Severity, TokenInfo, Violation


@dataclass(frozen=True)
class ModuleContext:
    """Parsed module context containing AST, tokens, and physical metrics."""

    rel_path: str
    module_name: str
    is_pkg: bool
    tree: ast.Module
    lines: int
    raw_code: str
    tokens: tuple[TokenInfo, ...] = ()


@dataclass(frozen=True)
class ProjectContext:
    """Project-wide context containing all scanned modules and active configuration."""

    root_path: Path
    modules: dict[str, ModuleContext]
    config: RuleConfig = field(default_factory=RuleConfig)
    test_modules: dict[str, ModuleContext] = field(default_factory=dict)


class ArchitectureRule(ABC):
    """Abstract base class for all static AST architecture guard rules."""

    @property
    @abstractmethod
    def rule_name(self) -> str:
        """Unique identifier of the rule."""

    @abstractmethod
    def check(self, context: ProjectContext) -> list[Violation]:
        """Execute architecture inspection on the project context."""


def build_project_context(
    root_path: Path | str,
    scan_dirs: tuple[str, ...] = ("harness",),
    rule_config: RuleConfig | None = None,
) -> ProjectContext:
    """Scan directory trees and build an immutable project context."""
    root = Path(root_path).resolve()
    config = rule_config or RuleConfig()
    parser = StandardAstParser()
    modules: dict[str, ModuleContext] = {}
    test_modules: dict[str, ModuleContext] = {}
    seen_paths: set[Path] = set()
    test_dir_names = {"tests", "test"}

    ignored_dirs = {
        "__pycache__",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        ".agents",
        ".claude",
        "node_modules",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }

    for dir_name in scan_dirs:
        target_dir = root if dir_name in (".", "") else (root / dir_name)
        if not target_dir.exists():
            continue

        for py_path in sorted(target_dir.rglob("*.py")):
            if py_path in seen_paths:
                continue
            rel_parts = py_path.relative_to(root).parts
            if any(part in ignored_dirs for part in rel_parts[:-1]):
                continue
            is_test_module = root.name in test_dir_names or any(
                part in test_dir_names for part in rel_parts[:-1]
            )
            seen_paths.add(py_path)

            parse_res = parser.parse_file(py_path)
            if not parse_res.syntax_valid or parse_res.tree is None:
                continue

            rel, mod_name, is_pkg = parser.resolve_module_info(py_path, base_dir=root)
            if mod_name.startswith("src.") and not (root / "src" / "__init__.py").is_file():
                mod_name = mod_name[4:]
            tokens = tuple(parser.get_tokens_from_source(parse_res.raw_code))

            mod_ctx = ModuleContext(
                rel_path=rel,
                module_name=mod_name,
                is_pkg=is_pkg,
                tree=parse_res.tree,
                lines=parse_res.lines,
                raw_code=parse_res.raw_code,
                tokens=tokens,
            )
            if is_test_module:
                test_modules[rel] = mod_ctx
            else:
                modules[mod_name] = mod_ctx

    return ProjectContext(
        root_path=root,
        modules=modules,
        config=config,
        test_modules=test_modules,
    )


class RuleEngine:
    """Architecture rules executor and violation aggregator."""

    def __init__(
        self,
        rules: Sequence[ArchitectureRule] | None = None,
        config: RuleConfig | None = None,
    ) -> None:
        self._rules: list[ArchitectureRule] = list(rules) if rules else []
        self._config: RuleConfig = config or RuleConfig()

    def register_rule(self, rule: ArchitectureRule) -> None:
        """Register a single architecture rule."""
        self._rules.append(rule)

    def register_rules(self, rules: Sequence[ArchitectureRule]) -> None:
        """Register multiple architecture rules."""
        self._rules.extend(rules)

    def run(self, context: ProjectContext) -> list[Violation]:
        """Execute all registered rules across the project context."""
        violations: list[Violation] = []
        for rule in self._rules:
            violations.extend(rule.check(context))
        return sorted(violations, key=lambda v: (v.path, v.lineno, v.rule_name))

    def check_and_raise(self, context: ProjectContext) -> list[Violation]:
        """Run rules and raise ArchitectureViolationError on any blocking violation."""
        violations = self.run(context)
        blocking = [
            v for v in violations if v.severity in (Severity.ERROR, Severity.FATAL)
        ]
        if blocking:
            raise ArchitectureViolationError(
                message=f"Architecture verification failed with {len(blocking)} blocking violation(s).",
                rule_name="architecture_gate",
                violations=tuple(blocking),
            )
        return violations

    @staticmethod
    def _create_rule(module_name: str, class_name: str) -> ArchitectureRule:
        """Dynamically instantiate a rule plugin without creating compile-time circular imports."""
        mod = importlib.import_module(f"harness.rules.{module_name}")
        cls = getattr(mod, class_name)
        return cls()  # type: ignore[no-any-return]

    def check_directory(self, root_dir: Path | str) -> list[Violation]:
        """Execute default architecture rules across all Python modules in a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=("harness", "."), rule_config=self._config
        )
        if self._rules:
            return self.run(ctx)

        rules: list[ArchitectureRule] = [
            self._create_rule("cleanliness_rule", "DocstringRule"),
            self._create_rule("cleanliness_rule", "CleanlinessRule"),
            self._create_rule("cleanliness_rule", "PureInitRule"),
            self._create_rule("cleanliness_rule", "MechanicalSlicingRule"),
            self._create_rule("fail_fast_rule", "FailFastRule"),
            self._create_rule("layering_rule", "LayeringRule"),
            self._create_rule("layering_rule", "CycleDetectionRule"),
            self._create_rule("layering_rule", "PrivateSymbolRule"),
            self._create_rule("layering_rule", "PrimitivesRule"),
            self._create_rule("budget_rule", "ModuleBudgetRule"),
            self._create_rule("budget_rule", "FunctionBudgetRule"),
            self._create_rule("anti_cheat_rule", "AntiCheatRule"),
        ]
        if self._config.enforce_test_contract:
            rules.append(self._create_rule("test_contract_rule", "TestContractRule"))
        violations: list[Violation] = []
        for r in rules:
            violations.extend(r.check(ctx))
        return sorted(violations, key=lambda v: (v.path, v.lineno, v.rule_name))

    def check_layering(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running LayeringRule on a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=("harness", "."), rule_config=self._config
        )
        rule = self._create_rule("layering_rule", "LayeringRule")
        return rule.check(ctx)

    def check_cycles(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running CycleDetectionRule on a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=("harness", "."), rule_config=self._config
        )
        rule = self._create_rule("layering_rule", "CycleDetectionRule")
        return rule.check(ctx)

    def check_private_symbols(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running PrivateSymbolRule on a root directory."""
        ctx = build_project_context(root_dir, scan_dirs=("harness", "."))
        rule = self._create_rule("layering_rule", "PrivateSymbolRule")
        return rule.check(ctx)

    def check_primitives(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running PrimitivesRule on a root directory."""
        ctx = build_project_context(root_dir, scan_dirs=("harness", "."))
        rule = self._create_rule("layering_rule", "PrimitivesRule")
        return rule.check(ctx)

    def check_ratchet(
        self,
        rule_name: str,
        actual: dict[str, int],
        baseline: dict[str, Any],
    ) -> list[str]:
        """Convenience method checking ratchet growth."""
        from harness.rules.ratchet import ratchet

        return ratchet(rule_name, actual, baseline)
