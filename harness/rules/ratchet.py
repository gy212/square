"""Architecture ratchet ledger comparing actual violations against allowlist baselines."""

from typing import Any, Sequence

from harness.foundation.exceptions import ArchitectureViolationError, ConfigurationError
from harness.foundation.types import RatchetState, Severity, Violation


def _extract_limit(val: Any, key: str | None = None) -> int:
    """Extract numeric limit from either an int or a non-empty sequence (count, phase).

    Raises:
        ConfigurationError: If val is empty, non-numeric, boolean, or negative.
    """
    raw_val = val
    if isinstance(val, (tuple, list)):
        if len(val) == 0:
            key_str = f" for '{key}'" if key else ""
            raise ConfigurationError(
                f"Invalid ratchet limit{key_str}: sequence cannot be empty, expected (count, phase) or int.",
                key=key,
            )
        raw_val = val[0]

    if isinstance(raw_val, bool):
        key_str = f" for '{key}'" if key else ""
        raise ConfigurationError(
            f"Invalid ratchet limit{key_str}: expected integer, got boolean {raw_val!r}.",
            key=key,
        )

    try:
        limit = int(raw_val)
    except (TypeError, ValueError) as exc:
        key_str = f" for '{key}'" if key else ""
        raise ConfigurationError(
            f"Invalid ratchet limit{key_str}: expected integer, got {raw_val!r} ({type(raw_val).__name__}).",
            key=key,
        ) from exc

    if limit < 0:
        key_str = f" for '{key}'" if key else ""
        raise ConfigurationError(
            f"Invalid ratchet limit{key_str}: limit cannot be negative (got {limit}).",
            key=key,
        )

    return limit


def ratchet(
    arg1: Any,
    arg2: Any,
    arg3: Any = None,
    rule_name: str = "ratchet",
) -> list[str]:
    """Compare actual violation counts against registered allowed baselines.

    Supports both signatures:
    - ratchet(actual, allowed, rule_name="ratchet")
    - ratchet(rule_name, actual, baseline)

    Returns a list of error strings:
    - If actual > allowed: regression error!
    - If actual < allowed: violation decreased, must update allowlist!
    - If key in actual not in allowed: new unregistered violation!
    - If key in allowed not in actual: eliminated violation, must remove from allowlist!
    """
    if isinstance(arg1, str):
        r_name = arg1
        actual: dict[str, int] = arg2 or {}
        allowed: dict[str, Any] = arg3 or {}
    else:
        actual = arg1 or {}
        allowed = arg2 or {}
        r_name = arg3 if isinstance(arg3, str) else rule_name

    errors: list[str] = []

    # Check for new or increased violations
    for key, count in sorted(actual.items(), key=lambda item: str(item[0])):
        if key not in allowed:
            errors.append(
                f"[{r_name}] 新增违规 (New unregistered violation growth): {key} (count: {count})"
            )
        else:
            limit = _extract_limit(allowed[key], key=key)
            if count > limit:
                errors.append(
                    f"[{r_name}] 违规数量超过登记值 (Violation count exceeded baseline growth): {key} "
                    f"(actual: {count} > allowed: {limit})"
                )

    # Check for decreased or eliminated violations
    for key, val in sorted(allowed.items(), key=lambda item: str(item[0])):
        limit = _extract_limit(val, key=key)
        if key not in actual:
            errors.append(
                f"[{r_name}] 违规完全消除 (Violation completely eliminated!): "
                f"Update allowlist in this commit to delete entry: {key}"
            )
        elif actual[key] < limit:
            errors.append(
                f"[{r_name}] 违规数量减少 (Violation count decreased!): "
                f"Update allowlist in this commit: {key} (actual: {actual[key]} < allowed: {limit})"
            )

    return errors


class RatchetEngine:
    """Enforces monotonic architecture improvement and zero regressions."""

    def __init__(self, entry_ceiling: int = 0) -> None:
        self._entry_ceiling = entry_ceiling

    def verify_ceiling(self, tables: Sequence[dict[str, Any]]) -> list[str]:
        """Verify that total registered entries strictly match entry_ceiling."""
        total_entries = sum(len(t) for t in tables)
        errors: list[str] = []

        if total_entries > self._entry_ceiling:
            errors.append(
                f"Total allowlist entries ({total_entries}) exceeded ceiling ({self._entry_ceiling}). "
                "No new technical debt entries permitted!"
            )
        elif total_entries < self._entry_ceiling:
            errors.append(
                f"Total allowlist entries ({total_entries}) is below ceiling ({self._entry_ceiling}). "
                "Lower ENTRY_CEILING in architecture_allowlist.py to lock in progress!"
            )

        return errors

    def check_ratchet(
        self,
        rule_name: str,
        actual: dict[str, int],
        baseline: dict[str, Any],
    ) -> list[str]:
        """Convenience method checking actual vs baseline for a single rule."""
        return ratchet(rule_name, actual, baseline)

    def evaluate_all(
        self,
        actual_by_rule: dict[str, dict[str, int]],
        allowed_by_rule: dict[str, dict[str, Any]],
    ) -> RatchetState:
        """Run ratchet comparison across all rules and tables."""
        all_errors: list[str] = []
        total_violations = sum(sum(v.values()) for v in actual_by_rule.values())

        # 1. Compare each rule's actual vs allowed
        all_rule_names = set(actual_by_rule.keys()) | set(allowed_by_rule.keys())
        for r_name in sorted(all_rule_names):
            act = actual_by_rule.get(r_name, {})
            allow = allowed_by_rule.get(r_name, {})
            all_errors.extend(ratchet(act, allow, rule_name=r_name))

        # 2. Check total entries ceiling
        ceiling_errors = self.verify_ceiling(list(allowed_by_rule.values()))
        all_errors.extend(ceiling_errors)

        return RatchetState(
            entry_ceiling=self._entry_ceiling,
            current_violations=total_violations,
            entries=tuple(all_errors),
        )

    def check_and_raise(
        self,
        actual_by_rule: dict[str, dict[str, int]],
        allowed_by_rule: dict[str, dict[str, Any]],
    ) -> RatchetState:
        """Evaluate ratchet and raise ArchitectureViolationError on any regression."""
        state = self.evaluate_all(actual_by_rule, allowed_by_rule)
        if state.entries:
            violations = tuple(
                Violation(
                    rule_name="ratchet_regression",
                    path="tests/architecture_allowlist.py",
                    lineno=1,
                    message=err,
                    severity=Severity.ERROR,
                )
                for err in state.entries
            )
            raise ArchitectureViolationError(
                message=f"Architecture ratchet failed with {len(state.entries)} error(s).",
                rule_name="ratchet",
                violations=violations,
            )
        return state
