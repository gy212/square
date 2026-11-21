"""Architecture ratchet ledger, fingerprint baseline snapshot, and regression enforcement."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from harness.foundation.atomic_io import atomic_read_json, atomic_write_json
from harness.foundation.exceptions import (
    ArchitectureViolationError,
    AtomicIOError,
    ConfigurationError,
)
from harness.foundation.types import RatchetState, Severity, Violation

_SUPPORTED_SCHEMA_VERSION = "1.0"


@dataclass(frozen=True)
class RatchetBaseline:
    """Immutable snapshot of registered architecture ratchet baselines."""

    schema_version: str = _SUPPORTED_SCHEMA_VERSION
    entry_ceiling: int = 0
    entries: dict[str, dict[str, int]] = field(default_factory=dict)


def violation_fingerprint(v: Violation) -> str:
    """Compute a line-number-independent deterministic fingerprint for a violation."""
    norm_path = v.path.replace("\\", "/")
    if v.symbol:
        return f"{norm_path}::{v.symbol}"
    return norm_path


def aggregate_violations(
    violations: Sequence[Violation],
) -> dict[str, dict[str, int]]:
    """Aggregate blocking (ERROR/FATAL) violations into {rule_name: {fingerprint: count}}."""
    grouped: dict[str, dict[str, int]] = {}
    for v in violations:
        if v.severity not in (Severity.ERROR, Severity.FATAL):
            continue
        fp = violation_fingerprint(v)
        rule_bucket = grouped.setdefault(v.rule_name, {})
        rule_bucket[fp] = rule_bucket.get(fp, 0) + 1

    return {
        rule: {fp: rule_bucket[fp] for fp in sorted(rule_bucket)}
        for rule, rule_bucket in sorted(grouped.items())
    }


def build_baseline(
    violations: Sequence[Violation],
    schema_version: str = _SUPPORTED_SCHEMA_VERSION,
) -> RatchetBaseline:
    """Create a RatchetBaseline snapshot from blocking violations."""
    entries = aggregate_violations(violations)
    total_entries = sum(len(table) for table in entries.values())
    return RatchetBaseline(
        schema_version=schema_version,
        entry_ceiling=total_entries,
        entries=entries,
    )


def _validate_non_bool_int(raw_val: Any, key: str) -> int:
    """Validate that raw_val is a non-boolean non-negative integer."""
    if isinstance(raw_val, bool) or not isinstance(raw_val, int):
        raise ConfigurationError(
            f"Invalid baseline integer for '{key}': expected int, got {type(raw_val).__name__}.",
            key=key,
        )
    if raw_val < 0:
        raise ConfigurationError(
            f"Invalid baseline integer for '{key}': cannot be negative (got {raw_val}).",
            key=key,
        )
    return raw_val


def load_baseline(path: Path | str) -> RatchetBaseline:
    """Load and validate a RatchetBaseline JSON file via atomic_io."""
    target = Path(path)
    try:
        data = atomic_read_json(target)
    except (FileNotFoundError, AtomicIOError) as exc:
        raise ConfigurationError(
            f"Failed to load baseline file '{target}': {exc}",
            key=str(target),
        ) from exc

    if not isinstance(data, dict):
        raise ConfigurationError(
            f"Invalid baseline root in '{target}': expected JSON object.",
            key=str(target),
        )

    schema_version = data.get("schema_version")
    if schema_version != _SUPPORTED_SCHEMA_VERSION:
        raise ConfigurationError(
            f"Unsupported baseline schema_version '{schema_version}' in '{target}'.",
            key="schema_version",
        )

    if "entry_ceiling" not in data:
        raise ConfigurationError(
            f"Missing required field 'entry_ceiling' in '{target}'.",
            key="entry_ceiling",
        )
    entry_ceiling = _validate_non_bool_int(data["entry_ceiling"], "entry_ceiling")

    raw_entries = data.get("entries")
    if not isinstance(raw_entries, dict):
        raise ConfigurationError(
            f"Invalid 'entries' in '{target}': expected mapping.",
            key="entries",
        )

    entries: dict[str, dict[str, int]] = {}
    for rule_name, rule_table in sorted(raw_entries.items()):
        if not isinstance(rule_name, str) or not rule_name.strip():
            raise ConfigurationError(
                f"Invalid rule key {rule_name!r} in '{target}'.",
                key="entries",
            )
        if not isinstance(rule_table, dict):
            raise ConfigurationError(
                f"Invalid table for rule '{rule_name}' in '{target}': expected mapping.",
                key=f"entries.{rule_name}",
            )
        clean_table: dict[str, int] = {}
        for fp, count in sorted(rule_table.items()):
            if not isinstance(fp, str) or not fp.strip():
                raise ConfigurationError(
                    f"Invalid fingerprint {fp!r} in rule '{rule_name}'.",
                    key=f"entries.{rule_name}",
                )
            clean_table[fp] = _validate_non_bool_int(
                count, f"entries.{rule_name}.{fp}"
            )
        entries[rule_name] = clean_table

    return RatchetBaseline(
        schema_version=schema_version,
        entry_ceiling=entry_ceiling,
        entries=entries,
    )


def save_baseline(path: Path | str, baseline: RatchetBaseline) -> None:
    """Persist a RatchetBaseline snapshot atomically with sorted keys for minimal git diff."""
    sorted_entries = {
        rule: {fp: table[fp] for fp in sorted(table)}
        for rule, table in sorted(baseline.entries.items())
    }
    payload = {
        "schema_version": baseline.schema_version,
        "entry_ceiling": baseline.entry_ceiling,
        "entries": sorted_entries,
    }
    atomic_write_json(path, payload)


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

    if isinstance(raw_val, (bool, float)):
        key_str = f" for '{key}'" if key else ""
        kind = "boolean" if isinstance(raw_val, bool) else "float"
        raise ConfigurationError(
            f"Invalid ratchet limit{key_str}: expected integer, got {kind} {raw_val!r}.",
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

    def __init__(
        self,
        entry_ceiling: int = 0,
        max_ceiling: int | None = None,
        baseline_source: str = ".harness-baseline.json",
    ) -> None:
        self._entry_ceiling = entry_ceiling
        self._max_ceiling = max_ceiling
        self._baseline_source = baseline_source

    def verify_ceiling(self, tables: Sequence[dict[str, Any]]) -> list[str]:
        """Verify that total registered entries strictly match entry_ceiling and max_ceiling."""
        total_entries = sum(len(t) for t in tables)
        errors: list[str] = []

        if self._max_ceiling is not None and total_entries > self._max_ceiling:
            errors.append(
                f"Total baseline entries ({total_entries}) exceeded max ceiling ({self._max_ceiling})."
            )

        if total_entries > self._entry_ceiling:
            errors.append(
                f"Total allowlist entries ({total_entries}) exceeded ceiling ({self._entry_ceiling}). "
                "No new technical debt entries permitted!"
            )
        elif total_entries < self._entry_ceiling:
            errors.append(
                f"Total allowlist entries ({total_entries}) is below ceiling ({self._entry_ceiling}). "
                f"Lower ENTRY_CEILING / entry_ceiling in {self._baseline_source} to lock in progress!"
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

        all_rule_names = set(actual_by_rule.keys()) | set(allowed_by_rule.keys())
        for r_name in sorted(all_rule_names):
            act = actual_by_rule.get(r_name, {})
            allow = allowed_by_rule.get(r_name, {})
            all_errors.extend(ratchet(act, allow, rule_name=r_name))

        all_errors.extend(self.verify_ceiling(list(allowed_by_rule.values())))

        return RatchetState(
            entry_ceiling=self._entry_ceiling,
            current_violations=total_violations,
            entries=tuple(all_errors),
        )

    def evaluate_violations(
        self,
        violations: Sequence[Violation],
        baseline: RatchetBaseline,
    ) -> RatchetState:
        """Evaluate blocking violations against a RatchetBaseline snapshot and max_ceiling."""
        actual_by_rule = aggregate_violations(violations)
        evaluator = RatchetEngine(
            entry_ceiling=baseline.entry_ceiling,
            max_ceiling=self._max_ceiling,
            baseline_source=self._baseline_source,
        )
        return evaluator.evaluate_all(actual_by_rule, baseline.entries)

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
                    path=self._baseline_source,
                    lineno=1,
                    message=err,
                    severity=Severity.ERROR,
                    symbol="ratchet_regression",
                )
                for err in state.entries
            )
            raise ArchitectureViolationError(
                message=f"Architecture ratchet failed with {len(state.entries)} error(s).",
                rule_name="ratchet",
                violations=violations,
            )
        return state
