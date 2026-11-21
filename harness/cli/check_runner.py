"""CLI execution orchestrator for static architecture checks and ratchet baselines."""

from __future__ import annotations

from pathlib import Path
import sys

from harness.config.loader import load_config
from harness.config.schema import HarnessConfig
from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import Severity, Violation
from harness.rules.engine import ProjectContext, RuleEngine, build_project_context
from harness.rules.ratchet import (
    RatchetBaseline,
    RatchetEngine,
    build_baseline,
    load_baseline,
    save_baseline,
)


def _validate_target_and_config(
    target_path: Path | str,
    config_path: str | Path | None,
) -> tuple[Path, HarnessConfig] | int:
    """Validate target and config paths, returning resolved target and loaded config or exit code."""
    if config_path is not None and not Path(config_path).is_file():
        sys.stderr.write(f"Error: Configuration file not found: {config_path}\n")
        return 2

    raw_target = Path(target_path)
    if not raw_target.exists():
        sys.stderr.write(f"Error: Target path does not exist: {target_path}\n")
        return 2

    resolved_target = raw_target.resolve()
    try:
        config = load_config(config_path, search_dirs=[resolved_target, Path.cwd()])
    except ConfigurationError as err:
        sys.stderr.write(f"Error: {err}\n")
        return 2
    return resolved_target, config


def _resolve_baseline_file(
    ctx: ProjectContext,
    config: HarnessConfig,
    baseline_path: str | Path | None,
    *,
    no_baseline: bool,
    update_baseline: bool,
) -> Path | None | int:
    """Resolve effective baseline file path according to CLI flags and auto-discovery."""
    if baseline_path is not None and no_baseline:
        sys.stderr.write("Error: --baseline and --no-baseline cannot be used together.\n")
        return 2
    if no_baseline and update_baseline:
        sys.stderr.write("Error: --no-baseline and --update-baseline cannot be used together.\n")
        return 2

    if baseline_path is not None:
        resolved = Path(baseline_path).resolve()
        if not update_baseline and not resolved.is_file():
            sys.stderr.write(f"Error: Baseline file not found: {resolved}\n")
            return 2
        return resolved

    if no_baseline:
        return None

    candidate = (ctx.root_path / config.rules.baseline_path).resolve()
    if candidate.is_file() or update_baseline:
        return candidate
    return None


def _scope_baseline_to_target(
    baseline: RatchetBaseline,
    resolved_target: Path,
    root_path: Path,
) -> RatchetBaseline:
    """Scope baseline entries to a single file or subdirectory under root_path."""
    if not resolved_target.is_relative_to(root_path):
        return baseline
    rel_posix = resolved_target.relative_to(root_path).as_posix()
    is_file = resolved_target.is_file()
    prefix = f"{rel_posix}/"
    scoped_entries: dict[str, dict[str, int]] = {}
    for rule_name, table in baseline.entries.items():
        matched: dict[str, int] = {}
        for fp, count in table.items():
            fp_path = fp.split("::", 1)[0]
            if is_file:
                if fp_path == rel_posix:
                    matched[fp] = count
            elif fp_path == rel_posix or fp_path.startswith(prefix):
                matched[fp] = count
        if matched:
            scoped_entries[rule_name] = matched
    entry_ceiling = sum(len(table) for table in scoped_entries.values())
    return RatchetBaseline(
        schema_version=baseline.schema_version,
        entry_ceiling=entry_ceiling,
        entries=scoped_entries,
    )


def _guard_partial_baseline_write(
    resolved_target: Path,
    ctx: ProjectContext,
    config: HarnessConfig,
    target_baseline: Path,
) -> int | None:
    """Reject overwriting the repo-root baseline from a partial file or subdir scan."""
    if resolved_target == ctx.root_path:
        return None
    repo_baseline = (ctx.root_path / config.rules.baseline_path).resolve()
    if target_baseline == repo_baseline:
        sys.stderr.write(
            f"Error: Cannot overwrite repository baseline '{repo_baseline}' from partial "
            f"target '{resolved_target}'. Run against repository root '{ctx.root_path}' "
            "or specify an independent baseline path.\n"
        )
        return 2
    return None


def _print_warnings(warnings: list[Violation]) -> None:
    """Write formatted non-blocking architecture warnings to stdout."""
    sys.stdout.write(f"Architecture check warnings ({len(warnings)}):\n")
    for warning in warnings:
        sys.stdout.write(
            f"  - [{warning.severity.value.upper()}][{warning.rule_name}] "
            f"{warning.path}:{warning.lineno} {warning.message}\n"
        )


def _run_without_baseline(resolved_target: Path, violations: list[Violation]) -> int:
    """Evaluate violations in strict zero-violation mode without a baseline."""
    blocking = [
        v for v in violations if v.severity in (Severity.ERROR, Severity.FATAL)
    ]
    warnings = [
        v for v in violations if v.severity not in (Severity.ERROR, Severity.FATAL)
    ]

    if blocking:
        sys.stdout.write(
            f"Architecture check failed: {len(blocking)} blocking violation(s) detected.\n"
        )
        for violation in violations:
            sys.stdout.write(
                f"  - [{violation.severity.value.upper()}][{violation.rule_name}] "
                f"{violation.path}:{violation.lineno} {violation.message}\n"
            )
        return 1

    if warnings:
        _print_warnings(warnings)
        sys.stdout.write(
            f"[PASS] 0 blocking architecture violations found in {resolved_target}.\n"
        )
        return 0

    sys.stdout.write(f"[PASS] 0 architecture violations found in {resolved_target}.\n")
    return 0


def _run_with_baseline(
    resolved_target: Path,
    ctx: ProjectContext,
    config: HarnessConfig,
    violations: list[Violation],
    baseline_file: Path,
) -> int:
    """Evaluate violations against a ratchet baseline snapshot."""
    try:
        raw_baseline = load_baseline(baseline_file)
    except ConfigurationError as err:
        sys.stderr.write(f"Error: {err}\n")
        return 2

    max_ceiling = config.rules.ratchet_ceiling
    actual_registered_entries = sum(
        len(table) for table in raw_baseline.entries.values()
    )
    effective_raw_ceiling = max(raw_baseline.entry_ceiling, actual_registered_entries)
    if max_ceiling is not None and effective_raw_ceiling > max_ceiling:
        sys.stdout.write(
            f"Architecture check failed: baseline entries ({effective_raw_ceiling}) "
            f"exceed rules.ratchet_ceiling ({max_ceiling}).\n"
        )
        return 1

    if resolved_target != ctx.root_path:
        effective_baseline = _scope_baseline_to_target(
            raw_baseline, resolved_target, ctx.root_path
        )
    else:
        effective_baseline = raw_baseline

    ratchet_engine = RatchetEngine(
        entry_ceiling=effective_baseline.entry_ceiling,
        max_ceiling=max_ceiling,
        baseline_source=str(baseline_file),
    )
    state = ratchet_engine.evaluate_violations(violations, effective_baseline)
    warnings = [
        v for v in violations if v.severity not in (Severity.ERROR, Severity.FATAL)
    ]
    if warnings:
        _print_warnings(warnings)

    if state.entries:
        sys.stdout.write(
            f"Architecture check failed against baseline {baseline_file}: "
            f"{len(state.entries)} ratchet error(s).\n"
        )
        for entry in state.entries:
            sys.stdout.write(f"  - {entry}\n")
        if any(
            ("减少" in entry or "消除" in entry or "below ceiling" in entry)
            for entry in state.entries
        ):
            sys.stdout.write(
                "Hint: Violations decreased; run 'square baseline' or "
                "'square check --update-baseline' to tighten the baseline.\n"
            )
        return 1

    sys.stdout.write(
        f"[PASS] Architecture check passed against baseline {baseline_file} "
        f"({state.current_violations} registered violation(s)).\n"
    )
    return 0


def _write_baseline_snapshot(
    baseline_file: Path,
    violations: list[Violation],
    ratchet_ceiling: int | None,
) -> int:
    """Build, ceiling-check, and atomically persist a ratchet baseline snapshot."""
    baseline = build_baseline(violations)
    if ratchet_ceiling is not None and baseline.entry_ceiling > ratchet_ceiling:
        sys.stdout.write(
            f"Baseline update rejected: {baseline.entry_ceiling} entries exceed "
            f"rules.ratchet_ceiling ({ratchet_ceiling}).\n"
        )
        return 1

    save_baseline(baseline_file, baseline)
    sys.stdout.write(
        f"Saved baseline to {baseline_file} (entry_ceiling={baseline.entry_ceiling}).\n"
    )
    for rule_name, table in sorted(baseline.entries.items()):
        total_count = sum(table.values())
        sys.stdout.write(
            f"  - {rule_name}: {len(table)} entry/entries ({total_count} violation(s))\n"
        )
    return 0


def run_check(
    target_path: Path | str,
    *,
    config_path: str | Path | None = None,
    baseline_path: str | Path | None = None,
    no_baseline: bool = False,
    update_baseline: bool = False,
) -> int:
    """Run static architecture checks on a file or directory with optional ratchet baseline."""
    validated = _validate_target_and_config(target_path, config_path)
    if isinstance(validated, int):
        return validated
    resolved_target, config = validated

    ctx = build_project_context(
        root_path=resolved_target, scan_dirs=(".",), rule_config=config.rules
    )
    effective_baseline = _resolve_baseline_file(
        ctx,
        config,
        baseline_path,
        no_baseline=no_baseline,
        update_baseline=update_baseline,
    )
    if isinstance(effective_baseline, int):
        return effective_baseline

    if ctx.scanned_files == 0 and not update_baseline:
        sys.stdout.write(
            f"[WARN] No Python (.py) files found in {resolved_target}.\n"
        )
        return 0

    engine = RuleEngine(config=config.rules)
    engine.register_rules(engine.default_rules())
    violations = engine.run(ctx)

    if update_baseline:
        assert effective_baseline is not None
        guard_rc = _guard_partial_baseline_write(
            resolved_target, ctx, config, effective_baseline
        )
        if guard_rc is not None:
            return guard_rc
        return _write_baseline_snapshot(
            effective_baseline, violations, config.rules.ratchet_ceiling
        )

    if effective_baseline is not None:
        return _run_with_baseline(
            resolved_target, ctx, config, violations, effective_baseline
        )
    return _run_without_baseline(resolved_target, violations)


def run_baseline(
    target_path: Path | str,
    *,
    config_path: str | Path | None = None,
    output_path: str | Path | None = None,
    check_only: bool = False,
) -> int:
    """Generate, persist, or verify a ratchet baseline snapshot for target_path."""
    validated = _validate_target_and_config(target_path, config_path)
    if isinstance(validated, int):
        return validated
    resolved_target, config = validated

    ctx = build_project_context(
        root_path=resolved_target, scan_dirs=(".",), rule_config=config.rules
    )
    target_baseline = (
        Path(output_path).resolve()
        if output_path is not None
        else (ctx.root_path / config.rules.baseline_path).resolve()
    )

    if check_only:
        if not target_baseline.is_file():
            sys.stderr.write(f"Error: Baseline file not found: {target_baseline}\n")
            return 2
        return run_check(
            resolved_target,
            config_path=config_path,
            baseline_path=target_baseline,
        )

    guard_rc = _guard_partial_baseline_write(
        resolved_target, ctx, config, target_baseline
    )
    if guard_rc is not None:
        return guard_rc

    engine = RuleEngine(config=config.rules)
    engine.register_rules(engine.default_rules())
    violations = engine.run(ctx)
    return _write_baseline_snapshot(
        target_baseline, violations, config.rules.ratchet_ceiling
    )
