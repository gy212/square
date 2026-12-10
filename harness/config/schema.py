"""Configuration models with fail-fast structural validation."""

from dataclasses import dataclass, field
import re
from urllib.parse import urlsplit

from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import BladeType

_VALID_LLM_PROVIDERS: tuple[str, ...] = ("openai", "anthropic", "gemini")
_VALID_STRICTNESS: tuple[str, ...] = ("strict", "normal", "lenient")
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
_ENV_VAR_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")


@dataclass(frozen=True)
class RuleConfig:
    """Static architecture rules and threshold configuration."""

    max_module_lines: int = 800
    warn_module_lines: int = 600
    max_function_lines: int = 100
    warn_test_module_lines: int = 800
    ban_utils: bool = True
    ban_defensive_getattr: bool = True
    ban_silent_swallowing: bool = True
    ban_compression_cheating: bool = True
    ban_mechanical_slicing: bool = True
    pure_init_only: bool = True
    require_docstring_responsibility: bool = True
    enforce_private_symbols: bool = True
    enforce_test_contract: bool = True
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
    atomic_io_allowed_paths: tuple[str, ...] = ()
    subprocess_allowed_paths: tuple[str, ...] = ()
    exclude_paths: tuple[str, ...] = ()
    baseline_path: str = ".harness-baseline.json"
    ratchet_ceiling: int | None = None

    def __post_init__(self) -> None:
        if isinstance(self.allowed_layers, list):
            object.__setattr__(self, "allowed_layers", tuple(self.allowed_layers))
        if isinstance(self.atomic_io_allowed_paths, list):
            object.__setattr__(
                self, "atomic_io_allowed_paths", tuple(self.atomic_io_allowed_paths)
            )
        if isinstance(self.subprocess_allowed_paths, list):
            object.__setattr__(
                self, "subprocess_allowed_paths", tuple(self.subprocess_allowed_paths)
            )
        if isinstance(self.exclude_paths, list):
            object.__setattr__(self, "exclude_paths", tuple(self.exclude_paths))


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
    enable_repo_analysis: bool = True
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key_env: str | None = None
    llm_timeout_seconds: int = 60
    llm_max_tokens: int = 4096
    max_diff_chars: int = 32000

    def __post_init__(self) -> None:
        if isinstance(self.active_blades, list):
            object.__setattr__(self, "active_blades", tuple(self.active_blades))


@dataclass(frozen=True)
class CaseConfig:
    """Anti-pattern trophy case registry configuration."""

    registry_path: str = ".harness/cases.jsonl"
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


def _validate_int_bound(val: object, key: str, *, min_value: int) -> None:
    """Validate that val is a non-bool integer satisfying val >= min_value."""
    if not isinstance(val, int) or isinstance(val, bool):
        raise ConfigurationError(
            f"{key} must be an integer, got {type(val).__name__}",
            key=key,
        )
    if val < min_value:
        bound_desc = "positive" if min_value == 1 else f">= {min_value}"
        raise ConfigurationError(f"{key} must be {bound_desc}", key=key)


def _validate_bool_flags(
    flags: tuple[tuple[str, object], ...], prefix: str
) -> None:
    """Validate that every configuration flag in a group is a boolean."""
    for flag_name, flag_val in flags:
        if not isinstance(flag_val, bool):
            raise ConfigurationError(
                f"{flag_name} must be a boolean, got {type(flag_val).__name__}",
                key=f"{prefix}.{flag_name}",
            )


def _validate_str_sequence(seq: object, key: str) -> None:
    """Validate that seq is a tuple or list of non-empty strings."""
    if not isinstance(seq, (tuple, list)):
        raise ConfigurationError(
            f"{key} must be a tuple or list, got {type(seq).__name__}",
            key=key,
        )
    for item in seq:
        if not isinstance(item, str) or not item.strip():
            raise ConfigurationError(
                f"{key} elements must be non-empty strings, got {item!r}",
                key=key,
            )


def _validate_rule_integers(rules: RuleConfig) -> None:
    """Validate numerical boundary constraints for RuleConfig fields."""
    for name, val in (
        ("max_module_lines", rules.max_module_lines),
        ("warn_module_lines", rules.warn_module_lines),
        ("max_function_lines", rules.max_function_lines),
        ("warn_test_module_lines", rules.warn_test_module_lines),
    ):
        _validate_int_bound(val, f"rules.{name}", min_value=1)

    if rules.ratchet_ceiling is not None:
        _validate_int_bound(rules.ratchet_ceiling, "rules.ratchet_ceiling", min_value=0)

    if rules.warn_module_lines > rules.max_module_lines:
        raise ConfigurationError(
            f"warn_module_lines ({rules.warn_module_lines}) cannot exceed "
            f"max_module_lines ({rules.max_module_lines})",
            key="rules.warn_module_lines",
        )


def _validate_rules_config(rules: RuleConfig) -> None:
    """Validate static architecture rules configuration invariants."""
    _validate_rule_integers(rules)

    _validate_bool_flags(
        (
            ("ban_utils", rules.ban_utils),
            ("ban_defensive_getattr", rules.ban_defensive_getattr),
            ("ban_silent_swallowing", rules.ban_silent_swallowing),
            ("ban_compression_cheating", rules.ban_compression_cheating),
            ("ban_mechanical_slicing", rules.ban_mechanical_slicing),
            ("pure_init_only", rules.pure_init_only),
            ("require_docstring_responsibility", rules.require_docstring_responsibility),
            ("enforce_private_symbols", rules.enforce_private_symbols),
            ("enforce_test_contract", rules.enforce_test_contract),
        ),
        "rules",
    )

    for seq_name, seq_val in (
        ("allowed_layers", rules.allowed_layers),
        ("atomic_io_allowed_paths", rules.atomic_io_allowed_paths),
        ("subprocess_allowed_paths", rules.subprocess_allowed_paths),
        ("exclude_paths", rules.exclude_paths),
    ):
        _validate_str_sequence(seq_val, f"rules.{seq_name}")

    if not isinstance(rules.baseline_path, str) or not rules.baseline_path.strip():
        raise ConfigurationError(
            "baseline_path must be a non-empty string",
            key="rules.baseline_path",
        )


def _validate_gates_config(gates: GateConfig) -> None:
    """Validate dynamic perception and gate router configuration invariants."""
    _validate_bool_flags(
        (
            ("intercept_hash_checks", gates.intercept_hash_checks),
            ("intercept_unscoped_tests", gates.intercept_unscoped_tests),
            ("intercept_repeated_checks", gates.intercept_repeated_checks),
        ),
        "gates",
    )

    for seq_name, seq_val in (
        ("fast_path_extensions", gates.fast_path_extensions),
        ("fast_path_patterns", gates.fast_path_patterns),
        ("strict_gate_extensions", gates.strict_gate_extensions),
    ):
        _validate_str_sequence(seq_val, f"gates.{seq_name}")


def validate_llm_base_url(url: str, *, key: str = "review.llm_base_url") -> str:
    """Validate LLM base URL: require https:// remotely and allow http:// only on loopback."""
    if not isinstance(url, str) or not url.strip():
        raise ConfigurationError(
            "llm_base_url must be a non-empty URL string",
            key=key,
        )
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise ConfigurationError(
            "llm_base_url must not contain whitespace or control characters",
            key=key,
        )
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError as err:
        raise ConfigurationError(
            f"llm_base_url is not a valid URL: {err}",
            key=key,
        ) from err

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ConfigurationError(
            "llm_base_url must use https:// (or http:// for loopback hosts only)",
            key=key,
        )
    if not parts.netloc or parts.hostname is None:
        raise ConfigurationError(
            "llm_base_url must include a valid host",
            key=key,
        )
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ConfigurationError(
            "llm_base_url must not embed userinfo credentials",
            key=key,
        )
    if scheme == "http" and parts.hostname.lower() not in _LOOPBACK_HOSTS:
        raise ConfigurationError(
            "llm_base_url must use https:// for non-loopback hosts",
            key=key,
        )
    return url


def _validate_review_llm_config(review: ReviewConfig) -> None:
    """Validate optional LLM client settings inside ReviewConfig."""
    if review.llm_provider is not None and (
        not isinstance(review.llm_provider, str)
        or review.llm_provider not in _VALID_LLM_PROVIDERS
    ):
        raise ConfigurationError(
            f"Invalid llm_provider '{review.llm_provider}', must be one of {_VALID_LLM_PROVIDERS}",
            key="review.llm_provider",
        )

    if review.llm_model is not None and (
        not isinstance(review.llm_model, str) or not review.llm_model.strip()
    ):
        raise ConfigurationError(
            "llm_model must be a non-empty string when provided",
            key="review.llm_model",
        )
    if review.llm_provider is not None and not review.llm_model:
        raise ConfigurationError(
            "llm_model is required when llm_provider is set",
            key="review.llm_model",
        )

    if review.llm_base_url is not None:
        validate_llm_base_url(review.llm_base_url, key="review.llm_base_url")

    if review.llm_api_key_env is not None and (
        not isinstance(review.llm_api_key_env, str)
        or not _ENV_VAR_NAME_RE.match(review.llm_api_key_env)
    ):
        raise ConfigurationError(
            "llm_api_key_env must be a valid environment variable name",
            key="review.llm_api_key_env",
        )

    if review.llm_provider is None and any(
        val is not None
        for val in (review.llm_model, review.llm_base_url, review.llm_api_key_env)
    ):
        raise ConfigurationError(
            "llm_provider is required when llm_model, llm_base_url, or llm_api_key_env is set",
            key="review.llm_provider",
        )

    _validate_int_bound(
        review.llm_timeout_seconds, "review.llm_timeout_seconds", min_value=1
    )
    _validate_int_bound(review.llm_max_tokens, "review.llm_max_tokens", min_value=1)


def _validate_review_config(review: ReviewConfig) -> None:
    """Validate unanchored independent adjudication configuration invariants."""
    if (
        not isinstance(review.strictness, str)
        or review.strictness not in _VALID_STRICTNESS
    ):
        raise ConfigurationError(
            f"Invalid strictness '{review.strictness}', must be one of {_VALID_STRICTNESS}",
            key="review.strictness",
        )

    _validate_bool_flags(
        (
            ("enforce_unanchored_baseline", review.enforce_unanchored_baseline),
            ("enforce_inverted_pyramid", review.enforce_inverted_pyramid),
            ("enable_repo_analysis", review.enable_repo_analysis),
        ),
        "review",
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

    _validate_int_bound(review.max_diff_chars, "review.max_diff_chars", min_value=0)
    _validate_review_llm_config(review)


def _validate_cases_config(cases: CaseConfig) -> None:
    """Validate anti-pattern trophy case registry configuration invariants."""
    if not isinstance(cases.registry_path, str) or not cases.registry_path.strip():
        raise ConfigurationError(
            "registry_path must be a non-empty string",
            key="cases.registry_path",
        )
    _validate_int_bound(
        cases.max_few_shot_examples, "cases.max_few_shot_examples", min_value=0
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
