"""CLI execution orchestrator for static architecture checks and ratchet baselines."""

from __future__ import annotations

from pathlib import Path
import sys

from harness.config.loader import load_config
from harness.config.schema import HarnessConfig
from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import Severity, Violation
from harness.rules.engine import ProjectContext, RuleEngine, build_project_context
from harness.rules.layering_rule import extract_cycle_modules
from harness.rules.ratchet import (
    RatchetBaseline,
    RatchetEngine,
    build_baseline,
    load_baseline,
    save_baseline,
)

_CONFIG_FILENAMES: tuple[str, ...] = (
    ".harness.json",
    ".harness.yaml",
    ".harness.yml",
    "harness.json",
    "harness.yaml",
    "harness.yml",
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
        config = load_config(config_path, search_dirs=[resolved_target])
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
    scanned_modules: set[str],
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
            fp_path, _, fp_symbol = fp.partition("::")
            path_matched = (
                fp_path == rel_posix
                if is_file
                else (fp_path == rel_posix or fp_path.startswith(prefix))
            )
            if not path_matched:
                continue
            if rule_name == "import_cycles" and fp_symbol:
                cycle_mods = extract_cycle_modules(fp_symbol)
                if cycle_mods and not all(m in scanned_modules for m in cycle_mods):
                    continue
            matched[fp] = count
        if matched:
            scoped_entries[rule_name] = matched
    entry_ceiling = sum(len(table) for table in scoped_entries.values())
    return RatchetBaseline(
        schema_version=baseline.schema_version,
        entry_ceiling=entry_ceiling,
        entries=scoped_entries,
    )


def _resolve_ancestor_baseline_rel(ancestor: Path) -> str | None:
    """Return configured baseline_path for an ancestor directory if it defines a config."""
    for filename in _CONFIG_FILENAMES:
        cfg_file = ancestor / filename
        if cfg_file.is_file():
            try:
                return load_config(cfg_file).rules.baseline_path
            except ConfigurationError:
                return ".harness-baseline.json"
    if (ancestor / ".git").exists():
        return ".harness-baseline.json"
    return None


def _guard_partial_baseline_write(
    resolved_target: Path,
    ctx: ProjectContext,
    config: HarnessConfig,
    target_baseline: Path,
) -> int | None:
    """Reject overwriting repo-root or existing ancestor default baselines from partial targets."""
    if resolved_target != ctx.root_path:
        repo_baseline = (ctx.root_path / config.rules.baseline_path).resolve()
        if target_baseline == repo_baseline:
            sys.stderr.write(
                f"Error: Cannot overwrite repository baseline '{repo_baseline}' from partial "
                f"target '{resolved_target}'. Run against repository root '{ctx.root_path}' "
                "or specify an independent baseline path.\n"
            )
            return 2

    if target_baseline.is_file():
        for anc in ctx.root_path.parents:
            anc_baseline_rel = _resolve_ancestor_baseline_rel(anc)
            if anc_baseline_rel is None and target_baseline.parent != anc:
                continue
            expected = (anc / (anc_baseline_rel or ".harness-baseline.json")).resolve()
            if target_baseline == expected:
                sys.stderr.write(
                    f"Error: Cannot overwrite existing ancestor baseline '{target_baseline}' "
                    f"from target '{resolved_target}'. Specify an independent baseline path.\n"
                )
                return 2
    return None


def _reject_scan_errors(ctx: ProjectContext) -> int | None:
    """Fail fast with exit code 2 before overwriting any baseline when scan errors exist."""
    if not ctx.scan_errors:
        return None
    sys.stderr.write(
        f"Error: Refusing to write baseline while {len(ctx.scan_errors)} "
        "scan/parse error(s) exist:\n"
    )
    for err in ctx.scan_errors:
        sys.stderr.write(f"  - {err.path}: {err.message}\n")
    return 2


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


def _is_tightening_only_entry(entry: str) -> bool:
    """Return True when a ratchet error represents reduced or eliminated debt."""
    return "减少" in entry or "消除" in entry or "below ceiling" in entry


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

    raw_ceiling_errors = RatchetEngine(
        entry_ceiling=raw_baseline.entry_ceiling,
        max_ceiling=max_ceiling,
        baseline_source=str(baseline_file),
    ).verify_ceiling(list(raw_baseline.entries.values()))

    if resolved_target != ctx.root_path:
        if raw_ceiling_errors:
            sys.stdout.write(
                f"Architecture check failed against baseline {baseline_file}: "
                f"{len(raw_ceiling_errors)} ratchet error(s).\n"
            )
            for entry in raw_ceiling_errors:
                sys.stdout.write(f"  - {entry}\n")
            if all(_is_tightening_only_entry(entry) for entry in raw_ceiling_errors):
                sys.stdout.write(
                    "Hint: Violations decreased; run 'square baseline' or "
                    "'square check --update-baseline' to tighten the baseline.\n"
                )
            return 1
        effective_baseline = _scope_baseline_to_target(
            raw_baseline, resolved_target, ctx.root_path, set(ctx.modules)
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
        if all(_is_tightening_only_entry(entry) for entry in state.entries):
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


def _collect_baseline_growth(
    old_baseline: RatchetBaseline, new_baseline: RatchetBaseline
) -> list[str]:
    """Return formatted descriptions for newly added or increased baseline entries."""
    growth: list[str] = []
    for rule_name, new_table in sorted(new_baseline.entries.items()):
        old_table = old_baseline.entries.get(rule_name, {})
        for fp, new_count in sorted(new_table.items()):
            if fp not in old_table:
                growth.append(f"[{rule_name}] new: {fp} (count={new_count})")
            elif new_count > old_table[fp]:
                growth.append(
                    f"[{rule_name}] increased: {fp} ({old_table[fp]} -> {new_count})"
                )
    return growth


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

    growth_notes: list[str] = []
    invalid_old_msg: str | None = None
    if baseline_file.is_file():
        try:
            old_baseline = load_baseline(baseline_file)
            growth_notes = _collect_baseline_growth(old_baseline, baseline)
        except ConfigurationError as err:
            invalid_old_msg = str(err)

    save_baseline(baseline_file, baseline)
    if invalid_old_msg is not None:
        sys.stdout.write(
            f"WARNING: Overwriting invalid existing baseline {baseline_file}: {invalid_old_msg}\n"
        )
    elif growth_notes:
        sys.stdout.write(
            f"WARNING: Baseline update registered {len(growth_notes)} new or increased "
            "violation entry/entries:\n"
        )
        for note in growth_notes:
            sys.stdout.write(f"  - {note}\n")

    sys.stdout.write(
        f"Saved baseline to {baseline_file} (entry_ceiling={baseline.entry_ceiling}).\n"
    )
    for rule_name, table in sorted(baseline.entries.items()):
        total_count = sum(table.values())
        sys.stdout.write(
            f"  - {rule_name}: {len(table)} entry/entries ({total_count} violation(s))\n"
        )
    return 0


def _evaluate_with_context(
    resolved_target: Path,
    ctx: ProjectContext,
    config: HarnessConfig,
    effective_baseline: Path | None,
    *,
    update_baseline: bool = False,
) -> int:
    """Evaluate architecture rules or update baseline using a prebuilt ProjectContext."""
    if (
        ctx.scanned_files == 0
        and effective_baseline is None
        and not update_baseline
        and not ctx.scan_errors
    ):
        sys.stdout.write(
            f"[WARN] No Python (.py) files found in {resolved_target}.\n"
        )
        return 0

    if update_baseline:
        assert effective_baseline is not None
        guard_rc = _guard_partial_baseline_write(
            resolved_target, ctx, config, effective_baseline
        )
        if guard_rc is not None:
            return guard_rc
        scan_rc = _reject_scan_errors(ctx)
        if scan_rc is not None:
            return scan_rc

    engine = RuleEngine(config=config.rules)
    engine.register_rules(engine.default_rules())
    violations = engine.run(ctx)

    if update_baseline:
        assert effective_baseline is not None
        return _write_baseline_snapshot(
            effective_baseline, violations, config.rules.ratchet_ceiling
        )

    if effective_baseline is not None:
        return _run_with_baseline(
            resolved_target, ctx, config, violations, effective_baseline
        )
    return _run_without_baseline(resolved_target, violations)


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

    return _evaluate_with_context(
        resolved_target,
        ctx,
        config,
        effective_baseline,
        update_baseline=update_baseline,
    )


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
        return _evaluate_with_context(
            resolved_target, ctx, config, target_baseline, update_baseline=False
        )

    guard_rc = _guard_partial_baseline_write(
        resolved_target, ctx, config, target_baseline
    )
    if guard_rc is not None:
        return guard_rc
    scan_rc = _reject_scan_errors(ctx)
    if scan_rc is not None:
        return scan_rc

    engine = RuleEngine(config=config.rules)
    engine.register_rules(engine.default_rules())
    violations = engine.run(ctx)
    return _write_baseline_snapshot(
        target_baseline, violations, config.rules.ratchet_ceiling
    )
