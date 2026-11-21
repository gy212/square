"""Static architecture rules engine execution and rule plugin orchestration."""

from abc import ABC, abstractmethod
import importlib
from pathlib import Path
from typing import Any, Sequence

from harness.config.schema import RuleConfig
from harness.foundation.exceptions import ArchitectureViolationError
from harness.foundation.types import Severity, Violation
from harness.rules.context_builder import (
    ModuleContext,
    ProjectContext,
    build_project_context,
)


class ArchitectureRule(ABC):
    """Abstract base class for all static AST architecture guard rules."""

    @property
    @abstractmethod
    def rule_name(self) -> str:
        """Unique identifier of the rule."""

    @abstractmethod
    def check(self, context: ProjectContext) -> list[Violation]:
        """Execute architecture inspection on the project context."""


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

    def default_rules(self) -> list[ArchitectureRule]:
        """Build the active default rule list filtered by RuleConfig toggles."""
        cfg = self._config
        rules: list[ArchitectureRule] = []
        if cfg.require_docstring_responsibility:
            rules.append(self._create_rule("cleanliness_rule", "DocstringRule"))
        if cfg.ban_utils:
            rules.append(self._create_rule("cleanliness_rule", "CleanlinessRule"))
        if cfg.pure_init_only:
            rules.append(self._create_rule("cleanliness_rule", "PureInitRule"))
        if cfg.ban_mechanical_slicing:
            rules.append(self._create_rule("cleanliness_rule", "MechanicalSlicingRule"))
        if cfg.ban_defensive_getattr or cfg.ban_silent_swallowing:
            rules.append(self._create_rule("fail_fast_rule", "FailFastRule"))
        if cfg.allowed_layers:
            rules.append(self._create_rule("layering_rule", "LayeringRule"))
        rules.append(self._create_rule("layering_rule", "CycleDetectionRule"))
        if cfg.enforce_private_symbols:
            rules.append(self._create_rule("layering_rule", "PrivateSymbolRule"))
        if cfg.atomic_io_allowed_paths or cfg.subprocess_allowed_paths:
            rules.append(self._create_rule("primitives_rule", "PrimitivesRule"))
        rules.append(self._create_rule("budget_rule", "ModuleBudgetRule"))
        rules.append(self._create_rule("budget_rule", "FunctionBudgetRule"))
        if cfg.ban_compression_cheating:
            rules.append(self._create_rule("anti_cheat_rule", "AntiCheatRule"))
        if cfg.enforce_test_contract:
            rules.append(self._create_rule("test_contract_rule", "TestContractRule"))
        return rules

    def run(self, context: ProjectContext) -> list[Violation]:
        """Execute all registered rules across the project context."""
        violations: list[Violation] = list(context.scan_errors)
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
            root_dir, scan_dirs=(".",), rule_config=self._config
        )
        if self._rules:
            return self.run(ctx)

        violations: list[Violation] = list(ctx.scan_errors)
        for rule in self.default_rules():
            violations.extend(rule.check(ctx))
        return sorted(violations, key=lambda v: (v.path, v.lineno, v.rule_name))

    def check_layering(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running LayeringRule on a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=(".",), rule_config=self._config
        )
        rule = self._create_rule("layering_rule", "LayeringRule")
        return rule.check(ctx)

    def check_cycles(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running CycleDetectionRule on a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=(".",), rule_config=self._config
        )
        rule = self._create_rule("layering_rule", "CycleDetectionRule")
        return rule.check(ctx)

    def check_private_symbols(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running PrivateSymbolRule on a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=(".",), rule_config=self._config
        )
        rule = self._create_rule("layering_rule", "PrivateSymbolRule")
        return rule.check(ctx)

    def check_primitives(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running PrimitivesRule on a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=(".",), rule_config=self._config
        )
        rule = self._create_rule("primitives_rule", "PrimitivesRule")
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


__all__ = [
    "ArchitectureRule",
    "ModuleContext",
    "ProjectContext",
    "RuleEngine",
    "build_project_context",
]
