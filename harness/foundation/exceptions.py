"""Fail-fast domain exceptions for the constraint harness framework."""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from harness.foundation.types import BadMotivationType, Violation


class HarnessError(Exception):
    """Root domain exception for all constraint harness errors."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        if self.details:
            return f"{self.message} (details: {self.details})"
        return self.message


class ConfigurationError(HarnessError):
    """Raised when configuration validation, parsing, or loading fails."""

    def __init__(
        self,
        message: str,
        path: str | None = None,
        key: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        full_details = dict(details or {})
        if path is not None:
            full_details["path"] = path
        if key is not None:
            full_details["key"] = key
        super().__init__(message, details=full_details)
        self.path = path
        self.key = key


class GateViolationError(HarnessError):
    """Base exception for architecture or dynamic gate violations."""


class ArchitectureViolationError(GateViolationError):
    """Raised when static AST architecture rules are violated."""

    def __init__(
        self,
        message: str,
        rule_name: str,
        violations: "tuple[Violation, ...]" = (),
        details: dict[str, Any] | None = None,
    ) -> None:
        full_details = dict(details or {})
        full_details["rule_name"] = rule_name
        full_details["violations_count"] = len(violations)
        super().__init__(message, details=full_details)
        self.rule_name = rule_name
        self.violations = violations


class BehavioralInterceptionError(GateViolationError):
    """Raised when an agent command is intercepted due to bad motivation."""

    def __init__(
        self,
        message: str,
        motivation: "BadMotivationType",
        question: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        full_details = dict(details or {})
        full_details["motivation"] = str(motivation)
        full_details["question"] = question
        super().__init__(message, details=full_details)
        self.motivation = motivation
        self.question = question


class AdjudicationError(HarnessError):
    """Raised when unanchored adjudication or baseline modeling fails."""


class CaseRegistryError(HarnessError):
    """Raised when anti-pattern case storage or retrieval fails."""


class AtomicIOError(HarnessError):
    """Raised when crash-safe atomic file operations fail."""

    def __init__(
        self,
        message: str,
        target_path: str,
        action: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        full_details = dict(details or {})
        full_details["target_path"] = target_path
        full_details["action"] = action
        super().__init__(message, details=full_details)
        self.target_path = target_path
        self.action = action
