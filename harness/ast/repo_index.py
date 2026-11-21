"""Repository-wide AST symbol index for cross-file reference and caller discovery."""

from __future__ import annotations

import ast
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import fnmatch
import os
from pathlib import Path

from harness.ast.parser_base import DefinitionInfo, ImportInfo
from harness.ast.standard_parser import StandardAstParser

_TEST_DIR_NAMES: frozenset[str] = frozenset(
    {"tests", "test", "testing", "unit_tests", "integration_tests"}
)
_IGNORED_SCAN_DIRS: frozenset[str] = frozenset(
    {
        "__pycache__",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        ".env",
        "virtualenv",
        ".virtualenv",
        ".tox",
        ".nox",
        ".eggs",
        "site-packages",
        ".agents",
        ".claude",
        "node_modules",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
        "target",
        ".next",
        ".nuxt",
        "htmlcov",
        "vendor",
        "third_party",
        "migrations",
    }
)


@dataclass(frozen=True)
class SymbolRef:
    """Single cross-file reference, import, call, or definition occurrence."""

    rel_path: str
    module_name: str
    lineno: int
    kind: str
    symbol: str
    snippet: str = ""


@dataclass(frozen=True)
class ModuleIndexEntry:
    """Indexed AST summary and symbol references for one Python module."""

    rel_path: str
    module_name: str
    package_name: str
    is_pkg: bool
    is_test: bool
    definitions: tuple[DefinitionInfo, ...]
    imports: tuple[ImportInfo, ...]
    referenced_names: frozenset[str]
    source_lines: tuple[str, ...]
    references: tuple[SymbolRef, ...] = ()
    alias_map: tuple[tuple[str, str], ...] = ()


def _normalize_rel_path(raw: str) -> str:
    """Normalize relative POSIX path separators and leading dot-slash."""
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/")


def _is_test_rel_path(rel_posix: str) -> bool:
    """Return True when relative POSIX path belongs to test directories or files."""
    parts = [p for p in rel_posix.split("/") if p]
    if not parts:
        return False
    if any(seg in _TEST_DIR_NAMES for seg in parts[:-1]):
        return True
    name = parts[-1]
    return name == "conftest.py" or name.startswith("test_") or name.endswith("_test.py")


def _matches_exclude(rel_posix: str, exclude_paths: Sequence[str]) -> bool:
    """Return True when rel_posix matches any excluded file, directory prefix, or glob."""
    if not exclude_paths or not rel_posix:
        return False
    parts = rel_posix.split("/")
    for raw_pat in exclude_paths:
        pat = raw_pat.strip().replace("\\", "/")
        while pat.startswith("./"):
            pat = pat[2:]
        if not pat:
            continue
        trimmed = pat.rstrip("/")
        if rel_posix == trimmed or rel_posix.startswith(f"{trimmed}/"):
            return True
        if "/" not in trimmed and "*" not in trimmed and "?" not in trimmed:
            if trimmed in parts:
                return True
        if fnmatch.fnmatch(rel_posix, pat) or fnmatch.fnmatch(rel_posix, trimmed):
            return True
    return False


def _is_ignored_dir_name(name: str) -> bool:
    """Return True when directory name belongs to built-in environment/build ignores."""
    return (
        name in _IGNORED_SCAN_DIRS
        or name.startswith(".venv")
        or name.endswith(".egg-info")
    )


def _line_snippet(source_lines: tuple[str, ...], lineno: int) -> str:
    """Return trimmed single-line source snippet for a 1-based line number."""
    if 1 <= lineno <= len(source_lines):
        return source_lines[lineno - 1].strip()
    return ""


def _attr_chain(node: ast.AST) -> str | None:
    """Extract dotted chain from nested Attribute/Name AST nodes when pure."""
    parts: list[str] = []
    cur: ast.AST | None = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def _resolve_relative_module(package_name: str, level: int, module: str | None) -> str:
    """Resolve a relative ImportFrom target against the enclosing package."""
    if level <= 0:
        return module or ""
    pkg_parts = package_name.split(".") if package_name else []
    trim = max(0, level - 1)
    base_parts = pkg_parts[: len(pkg_parts) - trim] if trim <= len(pkg_parts) else []
    if module:
        return ".".join([*base_parts, module])
    return ".".join(base_parts)


def _extract_module_refs(
    tree: ast.Module,
    rel_path: str,
    module_name: str,
    package_name: str,
    source_lines: tuple[str, ...],
) -> tuple[tuple[SymbolRef, ...], frozenset[str], tuple[tuple[str, str], ...]]:
    """Walk module AST to extract imports, calls, attributes, names, definitions, and aliases."""
    refs: list[SymbolRef] = []
    names: set[str] = set()
    aliases: dict[str, str] = {}
    call_func_ids: set[int] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            call_func_ids.add(id(node.func))

    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", 1)
        snippet = _line_snippet(source_lines, lineno)
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".", 1)[0]
                mapped = alias.name if alias.asname else local
                aliases[local] = mapped
                names.add(alias.name.split(".", 1)[0])
                refs.append(SymbolRef(rel_path, module_name, lineno, "import", alias.name, snippet))
        elif isinstance(node, ast.ImportFrom):
            resolved_mod = _resolve_relative_module(package_name, node.level, node.module)
            if resolved_mod == "__future__":
                continue
            for alias in node.names:
                full_sym = f"{resolved_mod}.{alias.name}" if resolved_mod else alias.name
                if alias.name != "*":
                    local = alias.asname or alias.name
                    aliases[local] = full_sym
                    names.add(alias.name)
                refs.append(SymbolRef(rel_path, module_name, lineno, "import_from", full_sym, snippet))
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                names.add(node.func.id)
                refs.append(SymbolRef(rel_path, module_name, lineno, "call", node.func.id, snippet))
            elif isinstance(node.func, ast.Attribute):
                chain = _attr_chain(node.func) or node.func.attr
                names.add(node.func.attr)
                refs.append(SymbolRef(rel_path, module_name, lineno, "call", chain, snippet))
        elif isinstance(node, ast.Attribute) and id(node) not in call_func_ids:
            chain = _attr_chain(node) or node.attr
            names.add(node.attr)
            refs.append(SymbolRef(rel_path, module_name, lineno, "attribute", chain, snippet))
        elif isinstance(node, ast.Name) and id(node) not in call_func_ids:
            names.add(node.id)
            if isinstance(node.ctx, ast.Load):
                refs.append(SymbolRef(rel_path, module_name, lineno, "name", node.id, snippet))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
            refs.append(SymbolRef(rel_path, module_name, lineno, "definition", node.name, snippet))

    return tuple(refs), frozenset(names), tuple(sorted(aliases.items()))


def _resolve_dotted_symbol(sym: str, alias_dict: dict[str, str]) -> str:
    """Expand leading local alias in a dotted expression when imported."""
    head, sep, tail = sym.partition(".")
    mapped = alias_dict.get(head)
    if not mapped:
        return sym
    return f"{mapped}{sep}{tail}" if sep else mapped


def _path_to_module_candidates(rel_or_path: str, has_src_pkg: bool) -> tuple[str, ...]:
    """Convert a file path into normalized dotted module candidate names."""
    norm = _normalize_rel_path(rel_or_path)
    if norm.endswith("/__init__.py"):
        mod = norm[:-12].replace("/", ".")
    elif norm == "__init__.py":
        mod = ""
    elif norm.endswith(".py"):
        mod = norm[:-3].replace("/", ".")
    else:
        mod = norm.replace("/", ".")
    candidates = [mod] if mod else []
    if mod.startswith("src.") and not has_src_pkg:
        candidates.append(mod[4:])
    return tuple(dict.fromkeys(c for c in candidates if c))


class RepoSymbolIndex:
    """Read-only repository AST symbol index for references, siblings, and callers."""

    def __init__(self, root_path: Path, modules: Mapping[str, ModuleIndexEntry]) -> None:
        self.root_path = root_path
        self.modules: dict[str, ModuleIndexEntry] = dict(modules)
        self._has_src_pkg = (root_path / "src" / "__init__.py").is_file()
        self._known_module_names = frozenset(e.module_name for e in self.modules.values() if e.module_name)

    def _iter_entries(
        self,
        exclude_paths: frozenset[str] | set[str] | Sequence[str],
        include_tests: bool,
    ) -> list[ModuleIndexEntry]:
        """Return candidate entries excluding specified relative paths and optional tests."""
        excluded = {_normalize_rel_path(p) for p in exclude_paths if p}
        entries: list[ModuleIndexEntry] = []
        for entry in self.modules.values():
            if entry.rel_path in excluded:
                continue
            if not include_tests and entry.is_test:
                continue
            entries.append(entry)
        return entries

    def _match_module_refs(
        self, entry: ModuleIndexEntry, target_mods: tuple[str, ...]
    ) -> list[SymbolRef]:
        """Collect import references in entry pointing to any target module."""
        matched: list[SymbolRef] = []
        for ref in entry.references:
            if ref.kind not in ("import", "import_from"):
                continue
            if any(
                ref.symbol == mod or ref.symbol.startswith(f"{mod}.")
                for mod in target_mods
            ):
                matched.append(ref)
        return matched

    def _match_qualified_symbol(
        self, entry: ModuleIndexEntry, mod_part: str, sym_part: str
    ) -> list[SymbolRef]:
        """Collect references to a module-qualified symbol (mod_part.sym_part)."""
        matched: list[SymbolRef] = []
        alias_dict = dict(entry.alias_map)
        target_fqn = f"{mod_part}.{sym_part}"

        for ref in entry.references:
            if ref.kind == "import_from":
                if ref.symbol == target_fqn:
                    matched.append(ref)
                elif ref.symbol == f"{mod_part}.*" and sym_part in entry.referenced_names:
                    matched.append(ref)
            elif ref.kind == "import" and ref.symbol == target_fqn:
                matched.append(ref)
            elif ref.kind in ("call", "attribute", "name"):
                resolved = _resolve_dotted_symbol(ref.symbol, alias_dict)
                if resolved == target_fqn:
                    matched.append(ref)
            elif ref.kind == "definition" and entry.module_name == mod_part and ref.symbol == sym_part:
                matched.append(ref)
        return matched

    def _match_bare_symbol(self, entry: ModuleIndexEntry, ident: str) -> list[SymbolRef]:
        """Collect references matching an unqualified identifier across imports, calls, and defs."""
        matched: list[SymbolRef] = []
        alias_dict = dict(entry.alias_map)
        for ref in entry.references:
            if ref.kind == "import_from" and ref.symbol.rsplit(".", 1)[-1] == ident:
                matched.append(ref)
            elif ref.kind in ("call", "attribute", "name", "definition"):
                resolved = _resolve_dotted_symbol(ref.symbol, alias_dict)
                if ref.symbol == ident or resolved.rsplit(".", 1)[-1] == ident:
                    matched.append(ref)
        return matched

    def find_references(
        self,
        target: str,
        *,
        exclude_paths: frozenset[str] | set[str] | Sequence[str] = frozenset(),
        include_tests: bool = True,
    ) -> list[SymbolRef]:
        """Find cross-file references to a file path, dotted module/symbol, or identifier."""
        cleaned = target.strip()
        if not cleaned:
            return []

        entries = self._iter_entries(exclude_paths, include_tests)
        raw_hits: list[SymbolRef] = []

        if cleaned.endswith(".py") or "/" in cleaned:
            mod_cands = _path_to_module_candidates(cleaned, self._has_src_pkg)
            if mod_cands:
                for entry in entries:
                    raw_hits.extend(self._match_module_refs(entry, mod_cands))
        elif "." in cleaned:
            is_known_mod = cleaned in self._known_module_names
            mod_part, _, sym_part = cleaned.rpartition(".")
            for entry in entries:
                if is_known_mod:
                    raw_hits.extend(self._match_module_refs(entry, (cleaned,)))
                else:
                    raw_hits.extend(self._match_module_refs(entry, (cleaned,)))
                    raw_hits.extend(self._match_qualified_symbol(entry, mod_part, sym_part))
        else:
            for entry in entries:
                raw_hits.extend(self._match_bare_symbol(entry, cleaned))

        deduped = {
            (r.rel_path, r.lineno, r.kind, r.symbol): r for r in raw_hits
        }
        return sorted(deduped.values(), key=lambda r: (r.rel_path, r.lineno, r.kind, r.symbol))

    def find_sibling_modules(
        self, rel_path: str, *, include_tests: bool = False
    ) -> list[str]:
        """Return relative paths of non-package sibling modules in the same package."""
        norm = _normalize_rel_path(rel_path)
        entry = self.modules.get(norm)
        if entry is not None:
            pkg_name = entry.package_name
        else:
            mod_cands = _path_to_module_candidates(norm, self._has_src_pkg)
            if not mod_cands:
                return []
            pkg_name = mod_cands[0] if norm.endswith("/__init__.py") else mod_cands[0].rpartition(".")[0]

        siblings = [
            e.rel_path
            for e in self.modules.values()
            if e.rel_path != norm
            and not e.is_pkg
            and e.package_name == pkg_name
            and (include_tests or not e.is_test)
        ]
        return sorted(siblings)

    def find_module_callers(
        self,
        rel_path: str,
        *,
        exclude_paths: frozenset[str] | set[str] | Sequence[str] = frozenset(),
        include_tests: bool = True,
    ) -> list[SymbolRef]:
        """Return import references from other modules that depend on rel_path."""
        norm = _normalize_rel_path(rel_path)
        excluded = {_normalize_rel_path(p) for p in exclude_paths if p}
        excluded.add(norm)

        entry = self.modules.get(norm)
        mod_cands = (
            (entry.module_name,)
            if entry is not None and entry.module_name
            else _path_to_module_candidates(norm, self._has_src_pkg)
        )
        if not mod_cands:
            return []

        hits: list[SymbolRef] = []
        for candidate in self._iter_entries(excluded, include_tests):
            hits.extend(self._match_module_refs(candidate, mod_cands))

        deduped = {(r.rel_path, r.lineno, r.kind, r.symbol): r for r in hits}
        return sorted(deduped.values(), key=lambda r: (r.rel_path, r.lineno, r.symbol))


def build_repo_symbol_index(
    repo_root: Path | str,
    *,
    exclude_paths: Sequence[str] = (),
    max_dirs: int = 16384,
    max_files: int = 8192,
) -> RepoSymbolIndex:
    """Scan repository Python files safely without symlinks and build a RepoSymbolIndex."""
    root = Path(repo_root).resolve()
    if not root.is_dir():
        return RepoSymbolIndex(root_path=root, modules={})

    has_src_pkg = (root / "src" / "__init__.py").is_file()
    parser = StandardAstParser()
    modules: dict[str, ModuleIndexEntry] = {}
    queue: deque[Path] = deque([root])
    visited_dirs = 0
    scanned_files = 0

    while queue and visited_dirs < max_dirs and scanned_files < max_files:
        cur_dir = queue.popleft()
        visited_dirs += 1
        try:
            with os.scandir(cur_dir) as entries:
                sorted_entries = sorted(entries, key=lambda e: e.name)
                for entry in sorted_entries:
                    if entry.is_symlink():
                        continue
                    entry_path = Path(entry.path)
                    rel_posix = entry_path.relative_to(root).as_posix()
                    if entry.is_dir(follow_symlinks=False):
                        if _is_ignored_dir_name(entry.name) or _matches_exclude(
                            rel_posix, exclude_paths
                        ):
                            continue
                        queue.append(entry_path)
                    elif entry.is_file(follow_symlinks=False) and entry.name.endswith(".py"):
                        if _matches_exclude(rel_posix, exclude_paths):
                            continue
                        if scanned_files >= max_files:
                            break
                        scanned_files += 1
                        try:
                            raw_code = entry_path.read_text(encoding="utf-8-sig")
                        except (OSError, UnicodeDecodeError):
                            continue
                        parse_res = parser.parse_source(
                            raw_code, filename=str(entry_path), rel_path=rel_posix
                        )
                        if not parse_res.syntax_valid or parse_res.tree is None:
                            continue

                        mod_name = parse_res.module_name
                        if mod_name.startswith("src.") and not has_src_pkg:
                            mod_name = mod_name[4:]
                        pkg_name = (
                            mod_name
                            if parse_res.is_pkg
                            else mod_name.rpartition(".")[0]
                        )
                        source_lines = tuple(raw_code.splitlines())
                        defs = tuple(parser.extract_definitions(parse_res.tree))
                        imps = tuple(parser.extract_imports(parse_res.tree))
                        refs, ref_names, alias_map = _extract_module_refs(
                            parse_res.tree,
                            rel_posix,
                            mod_name,
                            pkg_name,
                            source_lines,
                        )
                        modules[rel_posix] = ModuleIndexEntry(
                            rel_path=rel_posix,
                            module_name=mod_name,
                            package_name=pkg_name,
                            is_pkg=parse_res.is_pkg,
                            is_test=_is_test_rel_path(rel_posix),
                            definitions=defs,
                            imports=imps,
                            referenced_names=ref_names,
                            source_lines=source_lines,
                            references=refs,
                            alias_map=alias_map,
                        )
        except OSError:
            continue

    return RepoSymbolIndex(root_path=root, modules=modules)
