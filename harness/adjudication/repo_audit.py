"""Repository-grounded AST audit collecting cross-file references and incremental rule violations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from harness.adjudication.diff_inspector import (
    extract_deleted_files,
    extract_deleted_python_symbols,
    extract_renamed_source_files,
    parse_diff_header_paths,
)
from harness.ast.repo_index import (
    RepoSymbolIndex,
    SymbolRef,
    build_repo_symbol_index,
)
from harness.config.schema import RuleConfig
from harness.foundation.exceptions import AdjudicationError
from harness.foundation.types import Severity, Violation
from harness.rules.context_builder import ProjectContext
from harness.rules.engine import RuleEngine, build_project_context
from harness.rules.layering_rule import extract_cycle_modules

_REMOVAL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_./\-]*$")


@dataclass(frozen=True)
class RepoAuditFacts:
    """Repository-grounded AST references, siblings, callers, and incremental violations."""

    repo_root: str
    diff_paths: tuple[str, ...]
    deleted_files: tuple[str, ...]
    deleted_symbols: tuple[tuple[str, str], ...]
    residual_references: tuple[SymbolRef, ...]
    sibling_modules: tuple[str, ...]
    module_callers: tuple[SymbolRef, ...]
    incremental_violations: tuple[Violation, ...]
    blocking_violations: tuple[Violation, ...]
    index_truncated: bool = False
    truncation_reason: str = ""
    scan_errors: tuple[str, ...] = ()


def _normalize_rel_path(raw: str) -> str:
    """Normalize separators and leading dot-slash into a canonical relative POSIX path."""
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/")


def _collect_diff_paths(diff_blocks: list[tuple[str, str]]) -> tuple[tuple[str, ...], frozenset[str]]:
    """Collect normalized modified, added, deleted, and renamed paths from diff blocks."""
    ordered: list[str] = []
    seen: set[str] = set()
    for b_path, blk in diff_blocks:
        if b_path:
            norm_b = _normalize_rel_path(b_path)
            if norm_b and norm_b not in seen:
                seen.add(norm_b)
                ordered.append(norm_b)
        for ln in blk.splitlines():
            if ln.startswith("diff --git "):
                parsed = parse_diff_header_paths(ln)
                if parsed:
                    for raw_p in parsed:
                        norm_p = _normalize_rel_path(raw_p)
                        if norm_p and norm_p not in seen:
                            seen.add(norm_p)
                            ordered.append(norm_p)
                break
    return tuple(ordered), frozenset(seen)


def _file_to_module_name(rel_path: str, has_src_pkg: bool) -> str:
    """Convert relative Python file path into dotted module name."""
    norm = _normalize_rel_path(rel_path)
    if norm.endswith("/__init__.py"):
        mod = norm[:-12].replace("/", ".")
    elif norm == "__init__.py":
        mod = ""
    elif norm.endswith(".py"):
        mod = norm[:-3].replace("/", ".")
    else:
        mod = norm.replace("/", ".")
    if mod.startswith("src.") and not has_src_pkg:
        mod = mod[4:]
    return mod


def _collect_residual_references(
    index: RepoSymbolIndex,
    root: Path,
    deleted_files: tuple[str, ...],
    renamed_files: tuple[str, ...],
    deleted_symbols: tuple[tuple[str, str], ...],
    expected_removals: tuple[str, ...],
) -> tuple[SymbolRef, ...]:
    """Find cross-file residual references across both modified and untouched files."""
    has_src_pkg = (root / "src" / "__init__.py").is_file()
    deleted_only = frozenset(_normalize_rel_path(p) for p in deleted_files if p)
    hits: list[SymbolRef] = []

    for df in (*deleted_files, *renamed_files):
        if df.endswith(".py"):
            hits.extend(index.find_references(df, exclude_paths=deleted_only, include_tests=True))

    for file_path, sym in deleted_symbols:
        norm_fp = _normalize_rel_path(file_path)
        entry = index.modules.get(norm_fp)
        if entry is not None and sym in entry.top_level_bindings:
            continue
        mod_name = _file_to_module_name(file_path, has_src_pkg)
        target = f"{mod_name}.{sym}" if mod_name else sym
        hits.extend(index.find_references(target, exclude_paths=deleted_only, include_tests=True))

    for raw_target in expected_removals:
        cleaned = raw_target.strip()
        if len(cleaned) >= 2 and _REMOVAL_IDENT_RE.match(cleaned):
            hits.extend(index.find_references(cleaned, exclude_paths=deleted_only, include_tests=True))

    deduped = {(r.rel_path, r.lineno, r.kind, r.symbol): r for r in hits}
    return tuple(
        sorted(deduped.values(), key=lambda r: (r.rel_path, r.lineno, r.kind, r.symbol))
    )


def _collect_siblings_and_callers(
    index: RepoSymbolIndex,
    diff_paths: tuple[str, ...],
    exclude_set: frozenset[str],
) -> tuple[tuple[str, ...], tuple[SymbolRef, ...]]:
    """Collect untouched sibling modules and callers for modified Python files."""
    siblings: set[str] = set()
    callers: list[SymbolRef] = []
    for path in diff_paths:
        if not path.endswith(".py"):
            continue
        for sib in index.find_sibling_modules(path, include_tests=False):
            if sib not in exclude_set:
                siblings.add(sib)
        callers.extend(
            index.find_module_callers(path, exclude_paths=exclude_set, include_tests=True)
        )
    deduped_callers = {(r.rel_path, r.lineno, r.kind, r.symbol): r for r in callers}
    return (
        tuple(sorted(siblings)),
        tuple(
            sorted(
                deduped_callers.values(),
                key=lambda r: (r.rel_path, r.lineno, r.symbol),
            )
        ),
    )


def _is_violation_in_diff(
    violation: Violation,
    diff_path_set: frozenset[str],
    project_ctx: ProjectContext,
) -> bool:
    """Return True when violation path or any member of an import_cycles SCC is in diff."""
    if _normalize_rel_path(violation.path) in diff_path_set:
        return True
    if violation.rule_name == "import_cycles":
        for mod_name in extract_cycle_modules(violation.symbol):
            mod_ctx = project_ctx.modules.get(mod_name)
            if mod_ctx is not None and _normalize_rel_path(mod_ctx.rel_path) in diff_path_set:
                return True
    return False


def _collect_incremental_violations(
    root: Path,
    diff_path_set: frozenset[str],
    rule_config: RuleConfig,
) -> tuple[tuple[Violation, ...], tuple[Violation, ...]]:
    """Run RuleEngine across the repo and return violations belonging strictly to diff files."""
    if not diff_path_set:
        return (), ()
    project_ctx = build_project_context(root, scan_dirs=(".",), rule_config=rule_config)
    engine = RuleEngine(config=rule_config)
    all_violations: list[Violation] = []
    for rule in engine.default_rules():
        all_violations.extend(rule.check(project_ctx))

    incremental = sorted(
        (v for v in all_violations if _is_violation_in_diff(v, diff_path_set, project_ctx)),
        key=lambda v: (v.path, v.lineno, v.rule_name),
    )
    blocking = [
        v for v in incremental if v.severity in (Severity.ERROR, Severity.FATAL)
    ]
    return tuple(incremental), tuple(blocking)


def collect_repo_audit_facts(
    repo_root: str | Path,
    diff_blocks: list[tuple[str, str]],
    expected_removals: tuple[str, ...] = (),
    rule_config: RuleConfig | None = None,
) -> RepoAuditFacts:
    """Collect repository-grounded symbol references and incremental static violations."""
    root = Path(repo_root).resolve()
    if not root.is_dir():
        raise AdjudicationError(f"Repository root does not exist: {repo_root}")

    eff_rule_cfg = rule_config or RuleConfig()
    diff_paths, exclude_set = _collect_diff_paths(diff_blocks)
    deleted_files = extract_deleted_files(diff_blocks)
    renamed_files = extract_renamed_source_files(diff_blocks)
    deleted_symbols = extract_deleted_python_symbols(diff_blocks)

    index = build_repo_symbol_index(root, exclude_paths=eff_rule_cfg.exclude_paths)
    residual_refs = _collect_residual_references(
        index=index,
        root=root,
        deleted_files=deleted_files,
        renamed_files=renamed_files,
        deleted_symbols=deleted_symbols,
        expected_removals=expected_removals,
    )
    sibling_modules, module_callers = _collect_siblings_and_callers(
        index=index,
        diff_paths=diff_paths,
        exclude_set=exclude_set,
    )
    incremental_violations, blocking_violations = _collect_incremental_violations(
        root=root,
        diff_path_set=exclude_set,
        rule_config=eff_rule_cfg,
    )

    return RepoAuditFacts(
        repo_root=str(root),
        diff_paths=diff_paths,
        deleted_files=deleted_files,
        deleted_symbols=deleted_symbols,
        residual_references=residual_refs,
        sibling_modules=sibling_modules,
        module_callers=module_callers,
        incremental_violations=incremental_violations,
        blocking_violations=blocking_violations,
        index_truncated=index.truncated,
        truncation_reason=index.truncation_reason,
        scan_errors=index.scan_errors,
    )
