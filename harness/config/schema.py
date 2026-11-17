"""Configuration models with fail-fast structural validation."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import BladeType


def _deep_freeze(val: Any) -> Any:
    """Recursively freeze mappings into MappingProxyType and sequences into tuples."""
    if isinstance(val, Mapping):
        return MappingProxyType({k: _deep_freeze(v) for k, v in val.items()})
    if isinstance(val, (list, tuple)):
        return tuple(_deep_freeze(item) for item in val)
    return val


@dataclass(frozen=True)
class RuleConfig:
    """Static architecture rules and threshold configuration."""

    max_module_lines: int = 800
    warn_module_lines: int = 600
    max_function_lines: int = 100
    ban_utils: bool = True
    ban_defensive_getattr: bool = True
    ban_compression_cheating: bool = True
    pure_init_only: bool = True
    require_docstring_responsibility: bool = True
    enforce_test_contract: bool = True
    warn_test_module_lines: int = 800
    ratchet_ceiling: int = 0
    allowed_layers: tuple[str, ...] = (
        "foundation",
        "config",
        "ast",
        "rules",
        "perception",
        "adjudication",
        "cases",
        "cli",
    )

    def __post_init__(self) -> None:
        if isinstance(self.allowed_layers, list):
            object.__setattr__(self, "allowed_layers", tuple(self.allowed_layers))


@dataclass(frozen=True)
class GateConfig:
    """Dynamic perception and gate router configuration."""

    fast_path_extensions: tuple[str, ...] = (
        ".md",
        ".txt",
        ".rst",
        ".toml",
        ".json",
        ".yaml",
        ".yml",
    )
    fast_path_patterns: tuple[str, ...] = (
        "docs/*",
        "specs/*",
        "*.md",
        "ruff.toml",
    )
    strict_gate_extensions: tuple[str, ...] = (".py", ".sh")
    intercept_hash_checks: bool = True
    intercept_unscoped_tests: bool = True
    intercept_repeated_checks: bool = True
    sensitivity: str = "high"

    def __post_init__(self) -> None:
        if isinstance(self.fast_path_extensions, list):
            object.__setattr__(
                self, "fast_path_extensions", tuple(self.fast_path_extensions)
            )
        if isinstance(self.fast_path_patterns, list):
            object.__setattr__(
                self, "fast_path_patterns", tuple(self.fast_path_patterns)
            )
        if isinstance(self.strict_gate_extensions, list):
            object.__setattr__(
                self, "strict_gate_extensions", tuple(self.strict_gate_extensions)
            )


@dataclass(frozen=True)
class ReviewConfig:
    """Unanchored independent adjudication configuration."""

    enforce_unanchored_baseline: bool = True
    enforce_inverted_pyramid: bool = True
    active_blades: tuple[BladeType, ...] = (
        BladeType.ROOT_CAUSE,
        BladeType.ABSTRACTION_GRANULARITY,
        BladeType.EVOLUTION_THOROUGHNESS,
        BladeType.COMPLEXITY_ROI,
        BladeType.INDEPENDENT_VERIFICATION,
    )
    strictness: str = "strict"

    def __post_init__(self) -> None:
        if isinstance(self.active_blades, list):
            object.__setattr__(self, "active_blades", tuple(self.active_blades))


@dataclass(frozen=True)
class CaseConfig:
    """Anti-pattern trophy case registry configuration."""

    registry_path: str = "cases/case_registry.jsonl"
    auto_sync: bool = True
    max_few_shot_examples: int = 5


@dataclass(frozen=True)
class HarnessConfig:
    """Root configuration model for the constraint harness framework."""

    version: str = "1.0.0"
    project_name: str = "default"
    rules: RuleConfig = field(default_factory=RuleConfig)
    gates: GateConfig = field(default_factory=GateConfig)
    review: ReviewConfig = field(default_factory=ReviewConfig)
    cases: CaseConfig = field(default_factory=CaseConfig)
    custom_anti_patterns: tuple[Mapping[str, Any], ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.custom_anti_patterns, (tuple, list)):
            object.__setattr__(
                self, "custom_anti_patterns", _deep_freeze(self.custom_anti_patterns)
            )


def _validate_rule_integers(rules: RuleConfig) -> None:
    """Validate numerical boundary constraints for RuleConfig fields."""
    int_fields = (
        ("max_module_lines", rules.max_module_lines, True),
        ("warn_module_lines", rules.warn_module_lines, True),
        ("max_function_lines", rules.max_function_lines, True),
        ("warn_test_module_lines", rules.warn_test_module_lines, True),
        ("ratchet_ceiling", rules.ratchet_ceiling, False),
    )
    for name, val, must_be_positive in int_fields:
        if not isinstance(val, int) or isinstance(val, bool):
            raise ConfigurationError(
                f"{name} must be an integer, got {type(val).__name__}",
                key=f"rules.{name}",
            )
        if must_be_positive and val <= 0:
            raise ConfigurationError(f"{name} must be positive", key=f"rules.{name}")
        if not must_be_positive and val < 0:
            raise ConfigurationError(f"{name} cannot be negative", key=f"rules.{name}")

    if rules.warn_module_lines > rules.max_module_lines:
        raise ConfigurationError(
            f"warn_module_lines ({rules.warn_module_lines}) cannot exceed "
            f"max_module_lines ({rules.max_module_lines})",
            key="rules.warn_module_lines",
        )


def _validate_rules_config(rules: RuleConfig) -> None:
    """Validate static architecture rules configuration invariants."""
    _validate_rule_integers(rules)

    for flag_name, flag_val in (
        ("ban_utils", rules.ban_utils),
        ("ban_defensive_getattr", rules.ban_defensive_getattr),
        ("ban_compression_cheating", rules.ban_compression_cheating),
        ("pure_init_only", rules.pure_init_only),
        ("require_docstring_responsibility", rules.require_docstring_responsibility),
        ("enforce_test_contract", rules.enforce_test_contract),
    ):
        if not isinstance(flag_val, bool):
            raise ConfigurationError(
                f"{flag_name} must be a boolean, got {type(flag_val).__name__}",
                key=f"rules.{flag_name}",
            )

    if not isinstance(rules.allowed_layers, (tuple, list)):
        raise ConfigurationError(
            f"allowed_layers must be a tuple or list, got {type(rules.allowed_layers).__name__}",
            key="rules.allowed_layers",
        )
    for layer in rules.allowed_layers:
        if not isinstance(layer, str) or not layer.strip():
            raise ConfigurationError(
                f"allowed_layers items must be non-empty strings, got {layer!r}",
                key="rules.allowed_layers",
            )


def _validate_gates_config(gates: GateConfig) -> None:
    """Validate dynamic perception and gate router configuration invariants."""
    valid_sensitivities = ("high", "medium", "low")
    if (
        not isinstance(gates.sensitivity, str)
        or gates.sensitivity not in valid_sensitivities
    ):
        raise ConfigurationError(
            f"Invalid sensitivity '{gates.sensitivity}', must be one of {valid_sensitivities}",
            key="gates.sensitivity",
        )

    for flag_name, flag_val in (
        ("intercept_hash_checks", gates.intercept_hash_checks),
        ("intercept_unscoped_tests", gates.intercept_unscoped_tests),
        ("intercept_repeated_checks", gates.intercept_repeated_checks),
    ):
        if not isinstance(flag_val, bool):
            raise ConfigurationError(
                f"{flag_name} must be a boolean, got {type(flag_val).__name__}",
                key=f"gates.{flag_name}",
            )

    for seq_name, seq_val in (
        ("fast_path_extensions", gates.fast_path_extensions),
        ("fast_path_patterns", gates.fast_path_patterns),
        ("strict_gate_extensions", gates.strict_gate_extensions),
    ):
        if not isinstance(seq_val, (tuple, list)):
            raise ConfigurationError(
                f"{seq_name} must be a tuple or list, got {type(seq_val).__name__}",
                key=f"gates.{seq_name}",
            )
        for item in seq_val:
            if not isinstance(item, str) or not item.strip():
                raise ConfigurationError(
                    f"{seq_name} elements must be non-empty strings, got {item!r}",
                    key=f"gates.{seq_name}",
                )


def _validate_review_config(review: ReviewConfig) -> None:
    """Validate unanchored independent adjudication configuration invariants."""
    valid_strictness = ("strict", "normal", "lenient")
    if (
        not isinstance(review.strictness, str)
        or review.strictness not in valid_strictness
    ):
        raise ConfigurationError(
            f"Invalid strictness '{review.strictness}', must be one of {valid_strictness}",
            key="review.strictness",
        )

    for flag_name, flag_val in (
        ("enforce_unanchored_baseline", review.enforce_unanchored_baseline),
        ("enforce_inverted_pyramid", review.enforce_inverted_pyramid),
    ):
        if not isinstance(flag_val, bool):
            raise ConfigurationError(
                f"{flag_name} must be a boolean, got {type(flag_val).__name__}",
                key=f"review.{flag_name}",
            )

    if not isinstance(review.active_blades, (tuple, list)):
        raise ConfigurationError(
            f"active_blades must be a tuple or list, got {type(review.active_blades).__name__}",
            key="review.active_blades",
        )
    for blade in review.active_blades:
        if not isinstance(blade, BladeType):
            raise ConfigurationError(
                f"Active blade must be an instance of BladeType, got {blade!r}",
                key="review.active_blades",
            )


def _validate_cases_config(cases: CaseConfig) -> None:
    """Validate anti-pattern trophy case registry configuration invariants."""
    if not isinstance(cases.registry_path, str) or not cases.registry_path.strip():
        raise ConfigurationError(
            "registry_path must be a non-empty string",
            key="cases.registry_path",
        )

    if not isinstance(cases.auto_sync, bool):
        raise ConfigurationError(
            f"auto_sync must be a boolean, got {type(cases.auto_sync).__name__}",
            key="cases.auto_sync",
        )

    if not isinstance(cases.max_few_shot_examples, int) or isinstance(
        cases.max_few_shot_examples, bool
    ):
        raise ConfigurationError(
            f"max_few_shot_examples must be an integer, got {type(cases.max_few_shot_examples).__name__}",
            key="cases.max_few_shot_examples",
        )
    if cases.max_few_shot_examples < 0:
        raise ConfigurationError(
            "max_few_shot_examples cannot be negative",
            key="cases.max_few_shot_examples",
        )


def validate_config(config: HarnessConfig) -> None:
    """Validate configuration invariants and fail fast on violations."""
    if not isinstance(config, HarnessConfig):
        raise ConfigurationError(
            f"config must be an instance of HarnessConfig, got {type(config).__name__}"
        )

    if not isinstance(config.version, str) or not config.version.strip():
        raise ConfigurationError("version must be a non-empty string", key="version")

    if not isinstance(config.project_name, str) or not config.project_name.strip():
        raise ConfigurationError(
            "project_name must be a non-empty string", key="project_name"
        )

    if not isinstance(config.custom_anti_patterns, (tuple, list)):
        raise ConfigurationError(
            f"custom_anti_patterns must be a tuple or list, got {type(config.custom_anti_patterns).__name__}",
            key="custom_anti_patterns",
        )
    for item in config.custom_anti_patterns:
        if not isinstance(item, Mapping):
            raise ConfigurationError(
                f"custom_anti_patterns items must be mappings, got {type(item).__name__}",
                key="custom_anti_patterns",
            )

    if not isinstance(config.rules, RuleConfig):
        raise ConfigurationError(
            f"rules must be an instance of RuleConfig, got {type(config.rules).__name__}",
            key="rules",
        )
    _validate_rules_config(config.rules)

    if not isinstance(config.gates, GateConfig):
        raise ConfigurationError(
            f"gates must be an instance of GateConfig, got {type(config.gates).__name__}",
            key="gates",
        )
    _validate_gates_config(config.gates)

    if not isinstance(config.review, ReviewConfig):
        raise ConfigurationError(
            f"review must be an instance of ReviewConfig, got {type(config.review).__name__}",
            key="review",
        )
    _validate_review_config(config.review)

    if not isinstance(config.cases, CaseConfig):
        raise ConfigurationError(
            f"cases must be an instance of CaseConfig, got {type(config.cases).__name__}",
            key="cases",
        )
    _validate_cases_config(config.cases)
