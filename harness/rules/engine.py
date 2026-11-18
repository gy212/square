"""Static architecture rules engine execution and project context builder."""

from abc import ABC, abstractmethod
import ast
from collections import deque
from dataclasses import dataclass, field
import importlib
import os
from pathlib import Path
import tempfile
from typing import Any, Sequence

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
_TEST_DIR_NAMES: frozenset[str] = frozenset({"tests", "test"})
_DEFAULT_MAX_SCAN_DIRS = 4096
_MAX_PROJECT_SCAN_DIRS = 65536
_IGNORED_SCAN_DIRS: frozenset[str] = frozenset(
    {
        "__pycache__",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        ".agents",
        ".claude",
        "node_modules",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)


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


@dataclass(frozen=True)
class ProjectContext:
    """Project-wide context containing all scanned modules and active configuration."""

    root_path: Path
    modules: dict[str, ModuleContext]
    config: RuleConfig = field(default_factory=RuleConfig)
    test_modules: dict[str, ModuleContext] = field(default_factory=dict)


class ArchitectureRule(ABC):
    """Abstract base class for all static AST architecture guard rules."""

    @property
    @abstractmethod
    def rule_name(self) -> str:
        """Unique identifier of the rule."""

    @abstractmethod
    def check(self, context: ProjectContext) -> list[Violation]:
        """Execute architecture inspection on the project context."""


@dataclass(frozen=True)
class _TreeSummary:
    """Generic subtree file and directory classification flags."""

    has_test_subdir: bool
    has_prod_pkg_subdir: bool
    has_test_py: bool
    has_non_test_py: bool


def _is_test_filename(name: str) -> bool:
    """Return True when filename matches pytest test or conftest naming."""
    return (
        name == "conftest.py"
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def _is_prod_py_filename(name: str) -> bool:
    """Return True when filename is a non-test Python module other than __init__.py."""
    return (
        name.endswith(".py")
        and name != "__init__.py"
        and not _is_test_filename(name)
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
    """Return True when directory directly contains a non-symlink tests or test subdir."""
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_symlink():
                    continue
                if (
                    entry.is_dir(follow_symlinks=False)
                    and entry.name in _TEST_DIR_NAMES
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
                        if entry.name in _IGNORED_SCAN_DIRS:
                            continue
                        is_test_dir = entry.name in _TEST_DIR_NAMES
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
                        if _is_test_filename(entry.name):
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
                        if (
                            entry.name in _IGNORED_SCAN_DIRS
                            or entry.name in _TEST_DIR_NAMES
                        ):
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


def _is_valid_outer_root(parent: Path, child: Path, temp_root: Path) -> bool:
    """Return True when parent is a safe outer directory containing production code."""
    if parent == child or parent == temp_root or parent.parent == parent:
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
            if anc == anc.parent or anc.name not in _TEST_DIR_NAMES:
                continue
            if _has_direct_test_subdir(anc):
                continue
            if not scan_is_prod and (
                not _has_non_test_direct_py(anc) or test_only_scan
            ):
                return anc.parent
            if summary.has_test_py and _is_valid_outer_root(anc.parent, anc, temp_root):
                return anc.parent

    if resolved.name in _TEST_DIR_NAMES:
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


def _iter_python_files(
    target_dir: Path, max_dirs: int = _MAX_PROJECT_SCAN_DIRS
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
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name not in _IGNORED_SCAN_DIRS:
                            queue.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False) and entry.name.endswith(
                        ".py"
                    ):
                        py_files.append(Path(entry.path))
        except OSError:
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


def build_project_context(
    root_path: Path | str,
    scan_dirs: tuple[str, ...] = ("harness",),
    rule_config: RuleConfig | None = None,
    max_scan_dirs: int = _MAX_PROJECT_SCAN_DIRS,
) -> ProjectContext:
    """Scan directory trees and build an immutable project context."""
    root = Path(root_path).resolve()
    project_root = _resolve_project_root(root)
    config = rule_config or RuleConfig()
    parser = StandardAstParser()
    modules: dict[str, ModuleContext] = {}
    test_modules: dict[str, ModuleContext] = {}
    seen_paths: set[Path] = set()

    for dir_name in scan_dirs:
        target_dir = root if dir_name in (".", "") else (root / dir_name)
        if not target_dir.exists():
            continue

        for py_path in _iter_python_files(target_dir, max_dirs=max_scan_dirs):
            if py_path in seen_paths:
                continue
            rel_parts = py_path.relative_to(root).parts
            if any(part in _IGNORED_SCAN_DIRS for part in rel_parts[:-1]):
                continue
            proj_rel_parts = py_path.relative_to(project_root).parts
            if any(part in _IGNORED_SCAN_DIRS for part in proj_rel_parts[:-1]):
                continue
            is_test_module = any(
                part in _TEST_DIR_NAMES for part in proj_rel_parts[:-1]
            )
            seen_paths.add(py_path)

            parse_res = parser.parse_file(py_path)
            if not parse_res.syntax_valid or parse_res.tree is None:
                continue

            rel, mod_name, is_pkg = parser.resolve_module_info(
                py_path, base_dir=project_root
            )
            if (
                mod_name.startswith("src.")
                and not (project_root / "src" / "__init__.py").is_file()
            ):
                mod_name = mod_name[4:]
            tokens = tuple(parser.get_tokens_from_source(parse_res.raw_code))

            mod_ctx = ModuleContext(
                rel_path=rel,
                module_name=mod_name,
                is_pkg=is_pkg,
                tree=parse_res.tree,
                lines=parse_res.lines,
                raw_code=parse_res.raw_code,
                tokens=tokens,
            )
            if is_test_module:
                test_modules[rel] = mod_ctx
            else:
                modules[mod_name] = mod_ctx

    return ProjectContext(
        root_path=project_root,
        modules=modules,
        config=config,
        test_modules=test_modules,
    )


class RuleEngine:
    """Architecture rules executor and violation aggregator."""

    def __init__(
        self,
        rules: Sequence[ArchitectureRule] | None = None,
        config: RuleConfig | None = None,
    ) -> None:
        self._rules: list[ArchitectureRule] = list(rules) if rules else []
        self._config: RuleConfig = config or RuleConfig()

    def register_rule(self, rule: ArchitectureRule) -> None:
        """Register a single architecture rule."""
        self._rules.append(rule)

    def register_rules(self, rules: Sequence[ArchitectureRule]) -> None:
        """Register multiple architecture rules."""
        self._rules.extend(rules)

    def default_rules(self) -> list[ArchitectureRule]:
        """Build the canonical default architecture and test contract rule list."""
        rules: list[ArchitectureRule] = [
            self._create_rule("cleanliness_rule", "DocstringRule"),
            self._create_rule("cleanliness_rule", "CleanlinessRule"),
            self._create_rule("cleanliness_rule", "PureInitRule"),
            self._create_rule("cleanliness_rule", "MechanicalSlicingRule"),
            self._create_rule("fail_fast_rule", "FailFastRule"),
            self._create_rule("layering_rule", "LayeringRule"),
            self._create_rule("layering_rule", "CycleDetectionRule"),
            self._create_rule("layering_rule", "PrivateSymbolRule"),
            self._create_rule("layering_rule", "PrimitivesRule"),
            self._create_rule("budget_rule", "ModuleBudgetRule"),
            self._create_rule("budget_rule", "FunctionBudgetRule"),
            self._create_rule("anti_cheat_rule", "AntiCheatRule"),
        ]
        if self._config.enforce_test_contract:
            rules.append(self._create_rule("test_contract_rule", "TestContractRule"))
        return rules

    def run(self, context: ProjectContext) -> list[Violation]:
        """Execute all registered rules across the project context."""
        violations: list[Violation] = []
        for rule in self._rules:
            violations.extend(rule.check(context))
        return sorted(violations, key=lambda v: (v.path, v.lineno, v.rule_name))

    def check_and_raise(self, context: ProjectContext) -> list[Violation]:
        """Run rules and raise ArchitectureViolationError on any blocking violation."""
        violations = self.run(context)
        blocking = [
            v for v in violations if v.severity in (Severity.ERROR, Severity.FATAL)
        ]
        if blocking:
            raise ArchitectureViolationError(
                message=f"Architecture verification failed with {len(blocking)} blocking violation(s).",
                rule_name="architecture_gate",
                violations=tuple(blocking),
            )
        return violations

    @staticmethod
    def _create_rule(module_name: str, class_name: str) -> ArchitectureRule:
        """Dynamically instantiate a rule plugin without creating compile-time circular imports."""
        mod = importlib.import_module(f"harness.rules.{module_name}")
        cls = getattr(mod, class_name)
        return cls()  # type: ignore[no-any-return]

    def check_directory(self, root_dir: Path | str) -> list[Violation]:
        """Execute default architecture rules across all Python modules in a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=("harness", "."), rule_config=self._config
        )
        if self._rules:
            return self.run(ctx)

        violations: list[Violation] = []
        for rule in self.default_rules():
            violations.extend(rule.check(ctx))
        return sorted(violations, key=lambda v: (v.path, v.lineno, v.rule_name))

    def check_layering(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running LayeringRule on a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=("harness", "."), rule_config=self._config
        )
        rule = self._create_rule("layering_rule", "LayeringRule")
        return rule.check(ctx)

    def check_cycles(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running CycleDetectionRule on a root directory."""
        ctx = build_project_context(
            root_dir, scan_dirs=("harness", "."), rule_config=self._config
        )
        rule = self._create_rule("layering_rule", "CycleDetectionRule")
        return rule.check(ctx)

    def check_private_symbols(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running PrivateSymbolRule on a root directory."""
        ctx = build_project_context(root_dir, scan_dirs=("harness", "."))
        rule = self._create_rule("layering_rule", "PrivateSymbolRule")
        return rule.check(ctx)

    def check_primitives(self, root_dir: Path | str) -> list[Violation]:
        """Convenience method running PrimitivesRule on a root directory."""
        ctx = build_project_context(root_dir, scan_dirs=("harness", "."))
        rule = self._create_rule("layering_rule", "PrimitivesRule")
        return rule.check(ctx)

    def check_ratchet(
        self,
        rule_name: str,
        actual: dict[str, int],
        baseline: dict[str, Any],
    ) -> list[str]:
        """Convenience method checking ratchet growth."""
        from harness.rules.ratchet import ratchet

        return ratchet(rule_name, actual, baseline)
