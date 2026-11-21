"""Project context builder, file discovery, and test/production module classification."""

import ast
from collections import deque
from dataclasses import dataclass, field
import os
from pathlib import Path
import tempfile

from harness.ast.module_classifier import (
    TEST_DIR_NAMES,
    is_excluded_path,
    is_ignored_dir_name,
    is_test_filename,
    is_test_module,
)
from harness.ast.standard_parser import StandardAstParser
from harness.config.schema import RuleConfig
from harness.foundation.exceptions import ArchitectureViolationError
from harness.foundation.types import Severity, TokenInfo, Violation

_PROJECT_ROOT_MARKERS: tuple[str, ...] = (
    ".harness.json",
    ".harness.yaml",
    ".harness.yml",
    "harness.json",
    "harness.yaml",
    "harness.yml",
    "pyproject.toml",
    "setup.cfg",
    "setup.py",
    ".git",
)
_DEFAULT_MAX_SCAN_DIRS = 4096
_MAX_PROJECT_SCAN_DIRS = 65536


@dataclass(frozen=True)
class ModuleContext:
    """Parsed module context containing AST, tokens, and physical metrics."""

    rel_path: str
    module_name: str
    is_pkg: bool
    tree: ast.Module
    lines: int
    raw_code: str
    tokens: tuple[TokenInfo, ...] = ()
    is_test: bool = False


@dataclass(frozen=True)
class ProjectContext:
    """Project-wide context containing all scanned modules and active configuration."""

    root_path: Path
    modules: dict[str, ModuleContext]
    config: RuleConfig = field(default_factory=RuleConfig)
    test_modules: dict[str, ModuleContext] = field(default_factory=dict)
    scanned_files: int = 0
    project_roots: frozenset[str] = frozenset()
    scan_errors: tuple[Violation, ...] = ()


@dataclass(frozen=True)
class _TreeSummary:
    """Generic subtree file and directory classification flags."""

    has_test_subdir: bool
    has_prod_pkg_subdir: bool
    has_test_py: bool
    has_non_test_py: bool


def _is_prod_py_filename(name: str) -> bool:
    """Return True when filename is a non-test Python module other than __init__.py."""
    return (
        name.endswith(".py")
        and name != "__init__.py"
        and not is_test_filename(name)
    )


def _has_non_test_direct_py(directory: Path) -> bool:
    """Return True when directory directly contains any non-test Python source file."""
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_symlink():
                    continue
                if entry.is_file(follow_symlinks=False) and _is_prod_py_filename(
                    entry.name
                ):
                    return True
    except OSError:
        return False
    return False


def _has_direct_test_subdir(directory: Path) -> bool:
    """Return True when directory directly contains a non-symlink test subdir."""
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_symlink():
                    continue
                if (
                    entry.is_dir(follow_symlinks=False)
                    and entry.name in TEST_DIR_NAMES
                ):
                    return True
    except OSError:
        return False
    return False


def _inspect_tree(
    directory: Path, max_dirs: int = _DEFAULT_MAX_SCAN_DIRS
) -> _TreeSummary:
    """Inspect subtree using bounded, symlink-safe os.scandir traversal."""
    has_test_subdir = False
    has_test_py = False
    has_non_test_py = False
    subdir_stats: dict[str, list[bool]] = {}
    queue: deque[tuple[Path, str | None, bool]] = deque([(directory, None, False)])
    visited_dirs = 0

    while queue and visited_dirs < max_dirs:
        cur, top_subdir, in_test_dir = queue.popleft()
        visited_dirs += 1
        is_root = visited_dirs == 1
        try:
            with os.scandir(cur) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if is_ignored_dir_name(entry.name):
                            continue
                        is_test_dir = entry.name in TEST_DIR_NAMES
                        if is_test_dir:
                            has_test_subdir = True
                        child_top = top_subdir
                        if is_root and not is_test_dir:
                            child_top = entry.name
                            subdir_stats.setdefault(child_top, [False, False])
                        queue.append(
                            (Path(entry.path), child_top, in_test_dir or is_test_dir)
                        )
                    elif entry.is_file(follow_symlinks=False) and entry.name.endswith(
                        ".py"
                    ):
                        if is_test_filename(entry.name):
                            has_test_py = True
                            if top_subdir is not None:
                                subdir_stats[top_subdir][1] = True
                        elif _is_prod_py_filename(entry.name):
                            if not in_test_dir:
                                has_non_test_py = True
                            if top_subdir is not None:
                                subdir_stats[top_subdir][0] = True
        except OSError:
            continue

    has_prod_pkg_subdir = any(
        has_prod and not has_test for has_prod, has_test in subdir_stats.values()
    )
    return _TreeSummary(
        has_test_subdir=has_test_subdir,
        has_prod_pkg_subdir=has_prod_pkg_subdir,
        has_test_py=has_test_py,
        has_non_test_py=has_non_test_py,
    )


def _has_outer_prod_code(
    parent: Path,
    exclude_dir: Path,
    max_dirs: int = _DEFAULT_MAX_SCAN_DIRS,
) -> bool:
    """Return True when parent contains non-test Python source outside exclude_dir."""
    queue: deque[Path] = deque([parent])
    visited_dirs = 0

    while queue and visited_dirs < max_dirs:
        cur = queue.popleft()
        visited_dirs += 1
        is_parent_root = visited_dirs == 1
        try:
            with os.scandir(cur) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if is_ignored_dir_name(entry.name) or entry.name in TEST_DIR_NAMES:
                            continue
                        child = Path(entry.path)
                        if child == exclude_dir:
                            continue
                        queue.append(child)
                    elif entry.is_file(follow_symlinks=False) and entry.name.endswith(
                        ".py"
                    ):
                        if _is_prod_py_filename(entry.name) or (
                            not is_parent_root and entry.name == "__init__.py"
                        ):
                            return True
        except OSError:
            continue

    return False


def _can_ascend_to(parent: Path, temp_root: Path) -> bool:
    """Return True when ascending to parent does not escape into temp_root or '/'."""
    return parent.parent != parent and parent != temp_root


def _is_valid_outer_root(parent: Path, child: Path, temp_root: Path) -> bool:
    """Return True when parent is a safe outer directory containing production code."""
    if parent == child or not _can_ascend_to(parent, temp_root):
        return False
    return _has_outer_prod_code(parent, child)


def _resolve_project_root(scan_root: Path) -> Path:
    """Resolve the effective project root above scan_root via markers or tree semantics."""
    resolved = scan_root.resolve()
    if resolved.is_file():
        resolved = resolved.parent

    temp_root = Path(tempfile.gettempdir()).resolve()
    if resolved == temp_root:
        return resolved

    in_temp = temp_root in resolved.parents
    candidates: list[Path] = []
    for candidate in (resolved, *resolved.parents):
        if in_temp and candidate == temp_root:
            break
        candidates.append(candidate)

    for candidate in candidates:
        if any((candidate / marker).exists() for marker in _PROJECT_ROOT_MARKERS):
            return candidate

    summary = _inspect_tree(resolved)
    scan_is_prod = (
        summary.has_test_subdir
        or summary.has_prod_pkg_subdir
        or _has_non_test_direct_py(resolved)
        or (summary.has_non_test_py and not summary.has_test_py)
    )
    test_only_scan = not scan_is_prod and not summary.has_non_test_py

    if not summary.has_test_subdir:
        for anc in candidates[1:]:
            if anc == anc.parent or anc.name not in TEST_DIR_NAMES:
                continue
            if _has_direct_test_subdir(anc) or not _can_ascend_to(anc.parent, temp_root):
                continue
            if not scan_is_prod and (
                not _has_non_test_direct_py(anc) or test_only_scan
            ):
                return anc.parent
            if summary.has_test_py and _is_valid_outer_root(anc.parent, anc, temp_root):
                return anc.parent

    if resolved.name in TEST_DIR_NAMES:
        if not _can_ascend_to(resolved.parent, temp_root):
            return resolved
        if (
            not summary.has_test_subdir
            and summary.has_test_py
            and _is_valid_outer_root(resolved.parent, resolved, temp_root)
        ):
            return resolved.parent
        if scan_is_prod:
            return resolved
        return resolved.parent

    return resolved


def _safe_rel_posix(path: Path, base: Path) -> str:
    """Compute POSIX path relative to base with fallback to path name."""
    try:
        rel = path.relative_to(base).as_posix()
        return rel or "."
    except ValueError:
        return path.name


def _collect_top_entries(directory: Path) -> set[str]:
    """Collect non-ignored top-level package and module names directly inside directory."""
    roots: set[str] = set()
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_symlink() or entry.name.startswith("."):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if (
                        entry.name.isidentifier()
                        and not is_ignored_dir_name(entry.name)
                        and entry.name not in TEST_DIR_NAMES
                    ):
                        roots.add(entry.name)
                elif entry.is_file(follow_symlinks=False) and entry.name.endswith(".py"):
                    if entry.name != "__init__.py" and not is_test_filename(entry.name):
                        stem = entry.name[:-3]
                        if stem.isidentifier():
                            roots.add(stem)
    except OSError:
        return roots
    return roots


def _discover_project_roots(project_root: Path) -> frozenset[str]:
    """Discover top-level project package/module roots under project_root and layout src/."""
    roots = _collect_top_entries(project_root)
    src_dir = project_root / "src"
    if src_dir.is_dir() and not src_dir.is_symlink() and not (src_dir / "__init__.py").is_file():
        roots.update(_collect_top_entries(src_dir))
    return frozenset(roots)


def _iter_python_files(
    target_dir: Path,
    project_root: Path,
    scan_errors: list[Violation],
    exclude_paths: tuple[str, ...] = (),
    max_dirs: int = _MAX_PROJECT_SCAN_DIRS,
) -> list[Path]:
    """Collect regular non-symlink Python files under target_dir with ignored dirs pruned."""
    if target_dir.is_symlink() or not target_dir.is_dir():
        return []
    py_files: list[Path] = []
    queue: deque[Path] = deque([target_dir])
    visited_dirs = 0

    while queue and visited_dirs < max_dirs:
        cur = queue.popleft()
        visited_dirs += 1
        try:
            with os.scandir(cur) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        continue
                    entry_path = Path(entry.path)
                    if entry.is_dir(follow_symlinks=False):
                        if is_ignored_dir_name(entry.name):
                            continue
                        if exclude_paths and is_excluded_path(
                            _safe_rel_posix(entry_path, project_root),
                            exclude_paths,
                            is_dir=True,
                        ):
                            continue
                        queue.append(entry_path)
                    elif entry.is_file(follow_symlinks=False) and entry.name.endswith(
                        ".py"
                    ):
                        if exclude_paths and is_excluded_path(
                            _safe_rel_posix(entry_path, project_root),
                            exclude_paths,
                            is_dir=False,
                        ):
                            continue
                        py_files.append(entry_path)
        except OSError as exc:
            rel_dir = _safe_rel_posix(cur, project_root)
            scan_errors.append(
                Violation(
                    rule_name="scan_error",
                    path=rel_dir,
                    lineno=1,
                    message=f"Failed to scan directory '{rel_dir}': {exc}",
                    severity=Severity.ERROR,
                    symbol=f"scan_dir:{rel_dir}",
                )
            )
            continue

    if queue:
        msg = f"Directory traversal budget ({max_dirs}) exhausted under {target_dir}; scan is incomplete."
        raise ArchitectureViolationError(
            message=msg,
            rule_name="scan_budget",
            violations=(
                Violation(
                    rule_name="scan_budget",
                    severity=Severity.FATAL,
                    path=str(target_dir),
                    lineno=1,
                    message=msg,
                ),
            ),
        )

    return sorted(py_files)


def _collect_candidate_files(
    root: Path,
    project_root: Path,
    scan_dirs: tuple[str, ...],
    exclude_paths: tuple[str, ...],
    max_scan_dirs: int,
    scan_errors: list[Violation],
) -> list[Path]:
    """Collect candidate Python files for a single file or directory scan."""
    if root.is_file():
        if root.is_symlink() or root.suffix != ".py":
            return []
        return [root]

    candidates: list[Path] = []
    for dir_name in scan_dirs:
        target_dir = root if dir_name in (".", "") else (root / dir_name)
        if not target_dir.exists():
            continue
        if target_dir.is_file():
            if not target_dir.is_symlink() and target_dir.suffix == ".py":
                candidates.append(target_dir)
            continue
        candidates.extend(
            _iter_python_files(
                target_dir,
                project_root=project_root,
                scan_errors=scan_errors,
                exclude_paths=exclude_paths,
                max_dirs=max_scan_dirs,
            )
        )
    return candidates


def _resolve_module_key(
    mod_name: str,
    project_root: Path,
    modules: dict[str, ModuleContext],
) -> str:
    """Resolve module dict key, stripping src. only when collision-free."""
    if (
        mod_name.startswith("src.")
        and not (project_root / "src" / "__init__.py").is_file()
    ):
        stripped = mod_name[4:]
        if stripped and stripped not in modules:
            return stripped
    elif mod_name in modules and modules[mod_name].rel_path.startswith("src/"):
        existing = modules.pop(mod_name)
        src_key = f"src.{mod_name}"
        modules[src_key] = ModuleContext(
            rel_path=existing.rel_path,
            module_name=src_key,
            is_pkg=existing.is_pkg,
            tree=existing.tree,
            lines=existing.lines,
            raw_code=existing.raw_code,
            tokens=existing.tokens,
            is_test=existing.is_test,
        )
    return mod_name


def build_project_context(
    root_path: Path | str,
    scan_dirs: tuple[str, ...] = (".",),
    rule_config: RuleConfig | None = None,
    max_scan_dirs: int = _MAX_PROJECT_SCAN_DIRS,
) -> ProjectContext:
    """Scan directory trees or a single Python file and build an immutable project context."""
    root = Path(root_path).resolve()
    project_root = _resolve_project_root(root)
    config = rule_config or RuleConfig()
    parser = StandardAstParser()
    modules: dict[str, ModuleContext] = {}
    test_modules: dict[str, ModuleContext] = {}
    seen_paths: set[Path] = set()
    scan_errors: list[Violation] = []

    candidates = _collect_candidate_files(
        root, project_root, scan_dirs, config.exclude_paths, max_scan_dirs, scan_errors
    )
    for py_path in candidates:
        if py_path in seen_paths:
            continue
        proj_rel_parts = py_path.relative_to(project_root).parts
        rel_posix = Path(*proj_rel_parts).as_posix()
        if is_excluded_path(rel_posix, config.exclude_paths, is_dir=False):
            continue

        seen_paths.add(py_path)
        parse_res = parser.parse_file(py_path)
        if not parse_res.syntax_valid or parse_res.tree is None:
            scan_errors.append(
                Violation(
                    rule_name="parse_error",
                    path=rel_posix,
                    lineno=1,
                    message=(
                        f"Failed to parse '{rel_posix}': "
                        f"{parse_res.error_message or 'invalid Python syntax'}"
                    ),
                    severity=Severity.ERROR,
                    symbol=f"parse:{rel_posix}",
                )
            )
            continue

        mod_is_test = is_test_module(proj_rel_parts, parse_res.tree)
        rel, raw_mod_name, is_pkg = parser.resolve_module_info(
            py_path, base_dir=project_root
        )
        mod_name = (
            raw_mod_name
            if mod_is_test
            else _resolve_module_key(raw_mod_name, project_root, modules)
        )
        tokens = tuple(parser.get_tokens_from_source(parse_res.raw_code))

        mod_ctx = ModuleContext(
            rel_path=rel,
            module_name=mod_name,
            is_pkg=is_pkg,
            tree=parse_res.tree,
            lines=parse_res.lines,
            raw_code=parse_res.raw_code,
            tokens=tokens,
            is_test=mod_is_test,
        )
        if mod_is_test:
            test_modules[rel] = mod_ctx
        else:
            modules[mod_name] = mod_ctx

    module_tops = frozenset(name.split(".", 1)[0] for name in modules if name)
    project_roots = _discover_project_roots(project_root) | module_tops

    return ProjectContext(
        root_path=project_root,
        modules=modules,
        config=config,
        test_modules=test_modules,
        scanned_files=len(seen_paths),
        project_roots=project_roots,
        scan_errors=tuple(scan_errors),
    )
