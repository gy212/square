"""Core immutable domain data definitions for the constraint harness framework."""

from dataclasses import dataclass
from enum import Enum
from typing import Any

VERSION: str = "1.0.0"


class BadMotivationType(str, Enum):
    """AI programming agent bad psychological motivations."""

    DEFENSIVE_ANXIETY = "defensive_anxiety"
    SYCOPHANCY = "sycophancy"
    SHORTCUTTING = "shortcutting"
    LEGACY_DUAL_TRACK = "legacy_dual_track"
    SUNK_COST = "sunk_cost"
    COMPLICITY_METRIC_INFLATION = "complicity_metric_inflation"
    CHEATING_COMPRESSION = "cheating_compression"
    WALL_PLASTERING = "wall_plastering"
    BUCK_PASSING = "buck_passing"


class Verdict(str, Enum):
    """Unanchored independent adjudication verdict."""

    REJECT_REFACTOR = "reject_refactor"
    HOLD = "hold"
    COMMENT = "comment"
    MERGE = "merge"


class BladeType(str, Enum):
    """The five surgical blades of unanchored adjudication."""

    ROOT_CAUSE = "root_cause"
    ABSTRACTION_GRANULARITY = "abstraction_granularity"
    EVOLUTION_THOROUGHNESS = "evolution_thoroughness"
    COMPLEXITY_ROI = "complexity_roi"
    INDEPENDENT_VERIFICATION = "independent_verification"


class GateStatusValue(str):
    """Case-insensitive string representation for GateStatus enum values."""

    def __eq__(self, other: object) -> bool:
        if isinstance(other, str):
            return self.lower() == other.lower()
        return super().__eq__(other)

    def __hash__(self) -> int:
        return hash(self.lower())


class GateStatus(str, Enum):
    """Dynamic perception and AST gate status."""

    ALLOW = "allow"
    FAST_PATH = "fast_path"
    INTERCEPT_WITH_QUESTION = "intercept_with_question"
    BLOCK = "block"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, GateStatus):
            return self._value_ == other._value_
        if isinstance(other, str):
            return self._value_.lower() == other.lower()
        return False

    def __hash__(self) -> int:
        return hash(self._value_.lower())

    @property
    def value(self) -> str:
        """Return case-insensitive string value."""
        return GateStatusValue(self._value_)


class Severity(str, Enum):
    """Severity level of violations and messages."""

    FATAL = "fatal"
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class Violation:
    """Concrete violation detected by architecture or gate checks."""

    rule_name: str
    path: str
    lineno: int
    message: str
    severity: Severity = Severity.ERROR
    phase: str = "P1"
    symbol: str = ""


@dataclass(frozen=True)
class RatchetState:
    """Architecture ratchet baseline state container."""

    entry_ceiling: int
    current_violations: int
    entries: tuple[str, ...] = ()


@dataclass(frozen=True)
class TokenInfo:
    """Token representation wrapper for lexical analysis."""

    type: int
    string: str
    start: tuple[int, int]
    end: tuple[int, int]
    line: str

    def __getitem__(self, idx: int) -> Any:
        """Allow tuple-like indexing compatible with tokenize.TokenInfo."""
        return (self.type, self.string, self.start, self.end, self.line)[idx]


@dataclass(frozen=True)
class AstParseResult:
    """AST syntax parse result container."""

    rel_path: str
    module_name: str
    is_pkg: bool
    lines: int
    raw_code: str
    syntax_valid: bool = True
    error_message: str | None = None
    tree: Any = None


@dataclass(frozen=True)
class ExecutionContext:
    """Execution context for dynamic command perception."""

    command: str
    working_dir: str
    modified_files: tuple[str, ...] = ()
    history_commands: tuple[str, ...] = ()


@dataclass(frozen=True)
class InterceptResult:
    """Dynamic command interception result."""

    status: GateStatus
    matched_rule: str
    reason: str
    question: str | None = None
    motivation: BadMotivationType | None = None


@dataclass(frozen=True)
class BladeResult:
    """Evaluation score and findings for a single surgical blade."""

    blade: BladeType
    passed: bool
    score: float
    observations: tuple[str, ...] = ()
    fatal_cause: str | None = None
    remediation: str | None = None
    severity: str | None = None
    is_macro_route: bool = False


@dataclass(frozen=True)
class AntiPatternCase:
    """Registered anti-pattern case for the trophy case database."""

    case_id: str
    motivation: BadMotivationType
    title: str
    bad_code_or_behavior: str
    guided_code_or_rule: str
    fatal_cause_analysis: str
    tags: tuple[str, ...] = ()
    created_at: str = ""


@dataclass(frozen=True)
class ReviewContext:
    """Context required for unanchored independent adjudication."""

    pr_id: str = ""
    task_spec: str = ""
    pr_diff: str = ""
    modified_files: tuple[str, ...] = ()
    repo_root: str | None = None
    injected_cases: tuple[AntiPatternCase, ...] = ()
    few_shot_prompt: str = ""
    is_draft: bool = False


@dataclass(frozen=True)
class AdjudicationReport:
    """Comprehensive adjudication report for a pull request."""

    verdict: Verdict
    fatal_cause: str
    blade_evaluations: tuple[BladeResult, ...] = ()
    markdown_output: str = ""
    created_at: str = ""
    prompt_bundle_markdown: str = ""
    structured_payload_json: str = ""
    semantic_review_used: bool = False
    llm_provider: str | None = None
    llm_model: str | None = None
    p2_suggestions: tuple[str, ...] = ()


def resolve_blade_severity(result: BladeResult) -> str:
    """Resolve canonical severity ('NONE', 'P0', or 'P1') for a BladeResult."""
    if result.severity in ("NONE", "P0", "P1"):
        return result.severity
    if result.severity is not None:
        raise ValueError(f"Invalid BladeResult severity: {result.severity!r}")
    if result.passed:
        return "NONE"
    cause = (result.fatal_cause or "").lstrip()
    if cause.startswith("[P1]"):
        return "P1"
    if cause.startswith("[P0]"):
        return "P0"
    if result.score == 0.0:
        return "P0"
    return "P1"
