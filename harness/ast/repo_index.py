"""Repository-wide AST symbol index for cross-file reference and caller discovery."""

from __future__ import annotations

import ast
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import os
from pathlib import Path

from harness.ast.module_classifier import is_excluded_path, is_ignored_dir_name, is_test_module
from harness.ast.parser_base import DefinitionInfo, ImportInfo
from harness.ast.standard_parser import StandardAstParser

_SCOPE_CONTROL_STMTS: tuple[type[ast.AST], ...] = tuple(
    t for t in (ast.If, ast.Try, ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While, ast.Match, getattr(ast, "TryStar", None))
    if t is not None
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
    resolved_symbol: str = ""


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
    top_level_bindings: frozenset[str] = frozenset()


def _normalize_rel_path(raw: str) -> str:
    """Normalize relative POSIX path separators and leading dot-slash."""
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/")


def _line_snippet(source_lines: tuple[str, ...], lineno: int) -> str:
    """Return trimmed single-line source snippet for a 1-based line number."""
    return source_lines[lineno - 1].strip() if 1 <= lineno <= len(source_lines) else ""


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
    return ".".join([*base_parts, module]) if module else ".".join(base_parts)


def _resolve_dotted_symbol(sym: str, alias_dict: dict[str, str]) -> str:
    """Expand leading local alias in a dotted expression when imported."""
    head, sep, tail = sym.partition(".")
    mapped = alias_dict.get(head)
    if not mapped:
        return sym
    return f"{mapped}{sep}{tail}" if sep else mapped


def _extract_target_names(target: ast.AST) -> list[str]:
    """Extract bound identifier names from assignment or loop target AST nodes."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        out: list[str] = []
        for elt in target.elts:
            out.extend(_extract_target_names(elt))
        return out
    if isinstance(target, ast.Starred):
        return _extract_target_names(target.value)
    return []


def _iter_control_bodies(stmt: ast.AST) -> list[Sequence[ast.stmt]]:
    """Return all child statement sequences contained inside a control-flow statement."""
    bodies: list[Sequence[ast.stmt]] = []
    for attr in ("body", "orelse", "finalbody"):
        if isinstance(sub := getattr(stmt, attr, None), list):
            bodies.append(sub)
    for h in getattr(stmt, "handlers", ()):
        bodies.append(h.body)
    for case in getattr(stmt, "cases", ()):
        bodies.append(case.body)
    return bodies


def _extract_top_level_bindings(tree: ast.Module) -> frozenset[str]:
    """Collect module-level bound names including defs, classes, imports, and assignments."""
    bindings: set[str] = set()

    def _walk_stmts(stmts: Sequence[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bindings.add(stmt.name)
            elif isinstance(stmt, ast.Import):
                bindings.update(a.asname or a.name.split(".", 1)[0] for a in stmt.names)
            elif isinstance(stmt, ast.ImportFrom) and stmt.module != "__future__":
                bindings.update(a.asname or a.name for a in stmt.names if a.name != "*")
            elif isinstance(stmt, ast.Assign):
                for tgt in stmt.targets:
                    bindings.update(_extract_target_names(tgt))
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                bindings.update(_extract_target_names(stmt.target))
            elif isinstance(stmt, ast.AugAssign):
                bindings.update(_extract_target_names(stmt.target))
            elif isinstance(stmt, _SCOPE_CONTROL_STMTS):
                for sub in _iter_control_bodies(stmt):
                    _walk_stmts(sub)

    _walk_stmts(tree.body)
    return frozenset(bindings)


def _arg_names(args: ast.arguments) -> list[str]:
    """Collect all parameter names declared in a function or lambda signature."""
    extra = [a.arg for a in (args.vararg, args.kwarg) if a is not None]
    return [a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)] + extra


def _collect_module_seed(tree: ast.Module, package_name: str) -> dict[str, str]:
    """Pre-scan top-level and conditional module imports to seed closure aliases."""
    unconditional: dict[str, str] = {}
    conditional: dict[str, set[str]] = {}

    def _put(local: str, mapped: str, is_top: bool) -> None:
        if is_top:
            unconditional[local] = mapped
        else:
            conditional.setdefault(local, set()).add(mapped)

    def _walk(stmts: Sequence[ast.stmt], is_top: bool) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.Import):
                for a in stmt.names:
                    local = a.asname or a.name.split(".", 1)[0]
                    _put(local, a.name if a.asname else local, is_top)
            elif isinstance(stmt, ast.ImportFrom):
                resolved = _resolve_relative_module(package_name, stmt.level, stmt.module)
                if resolved != "__future__":
                    for a in stmt.names:
                        if a.name != "*":
                            _put(a.asname or a.name, f"{resolved}.{a.name}" if resolved else a.name, is_top)
            elif isinstance(stmt, _SCOPE_CONTROL_STMTS):
                for sub in _iter_control_bodies(stmt):
                    _walk(sub, False)

    _walk(tree.body, True)
    seed = {k: next(iter(vals)) for k, vals in conditional.items() if len(vals) == 1}
    seed.update(unconditional)
    return seed


def _merge_branch_aliases(scope_aliases: dict[str, str], before: dict[str, str], branches: Sequence[dict[str, str]]) -> None:
    """Merge non-conflicting alias updates from mutually exclusive control-flow branches."""
    if not branches:
        return
    all_keys = set(before).union(*branches)
    scope_aliases.clear()
    for key in all_keys:
        if key in before:
            vals = [br.get(key) for br in branches]
            non_none = [v for v in vals if v is not None]
            if len(non_none) == len(branches) and len(set(non_none)) == 1:
                scope_aliases[key] = non_none[0]
            elif any(v == before[key] for v in vals):
                scope_aliases[key] = before[key]
        else:
            vals = [br[key] for br in branches if key in br]
            if vals and len(set(vals)) == 1:
                scope_aliases[key] = vals[0]


class _LexicalRefCollector:
    """Traverse module AST in lexical scope order to collect symbol references."""

    def __init__(self, rel_path: str, module_name: str, package_name: str, source_lines: tuple[str, ...]) -> None:
        self._rel_path, self._module_name, self._package_name, self._source_lines = rel_path, module_name, package_name, source_lines
        self.refs: list[SymbolRef] = []
        self.names: set[str] = set()
        self._module_aliases: dict[str, str] = {}

    def _add_ref(self, lineno: int, kind: str, symbol: str, resolved: str = "") -> None:
        self.refs.append(SymbolRef(self._rel_path, self._module_name, lineno, kind, symbol, _line_snippet(self._source_lines, lineno), resolved or symbol))

    def _set_alias(self, local: str, mapped: str, scope_aliases: dict[str, str], closure_aliases: dict[str, str]) -> None:
        scope_aliases[local] = mapped
        if scope_aliases is self._module_aliases:
            closure_aliases[local] = mapped

    def collect(self, tree: ast.Module) -> tuple[tuple[SymbolRef, ...], frozenset[str], tuple[tuple[str, str], ...]]:
        """Collect references, referenced names, and module-level alias_map."""
        self._module_aliases = {}
        self._visit_block(tree.body, self._module_aliases, _collect_module_seed(tree, self._package_name))
        return tuple(self.refs), frozenset(self.names), tuple(sorted(self._module_aliases.items()))

    def _visit_block(self, stmts: Sequence[ast.stmt], scope_aliases: dict[str, str], closure_aliases: dict[str, str]) -> None:
        for stmt in stmts:
            self._visit_stmt(stmt, scope_aliases, closure_aliases)

    def _visit_stmt(self, node: ast.stmt, scope_aliases: dict[str, str], closure_aliases: dict[str, str]) -> None:
        lineno = getattr(node, "lineno", 1)
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".", 1)[0]
                self._set_alias(local, alias.name if alias.asname else local, scope_aliases, closure_aliases)
                self.names.add(alias.name.split(".", 1)[0])
                self._add_ref(lineno, "import", alias.name, alias.name)
        elif isinstance(node, ast.ImportFrom):
            resolved_mod = _resolve_relative_module(self._package_name, node.level, node.module)
            if resolved_mod == "__future__":
                return
            for alias in node.names:
                full_sym = f"{resolved_mod}.{alias.name}" if resolved_mod else alias.name
                if alias.name != "*":
                    self._set_alias(alias.asname or alias.name, full_sym, scope_aliases, closure_aliases)
                    self.names.add(alias.name)
                self._add_ref(lineno, "import_from", full_sym, full_sym)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self._visit_function(node, scope_aliases, closure_aliases)
        elif isinstance(node, ast.ClassDef):
            self._visit_class(node, scope_aliases, closure_aliases)
        elif isinstance(node, ast.Assign):
            self._visit_expr(node.value, scope_aliases)
            for tgt in node.targets:
                self._visit_target(tgt, scope_aliases, closure_aliases)
        elif isinstance(node, ast.AnnAssign):
            self._visit_expr(node.annotation, scope_aliases)
            if node.value is not None:
                self._visit_expr(node.value, scope_aliases)
                self._visit_target(node.target, scope_aliases, closure_aliases)
            elif not isinstance(node.target, ast.Name):
                self._visit_expr(node.target, scope_aliases)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            self._visit_expr(node.iter, scope_aliases)
            self._visit_target(node.target, scope_aliases, closure_aliases)
            self._visit_block(node.body, scope_aliases, closure_aliases)
            self._visit_block(node.orelse, scope_aliases, closure_aliases)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                self._visit_expr(item.context_expr, scope_aliases)
                if item.optional_vars is not None:
                    self._visit_target(item.optional_vars, scope_aliases, closure_aliases)
            self._visit_block(node.body, scope_aliases, closure_aliases)
        elif isinstance(node, _SCOPE_CONTROL_STMTS):
            self._visit_control_stmt(node, scope_aliases, closure_aliases)
        elif isinstance(node, ast.Delete):
            for tgt in node.targets:
                self._visit_target(tgt, scope_aliases, closure_aliases)
        else:
            for child in ast.iter_child_nodes(node):
                self._visit_expr(child, scope_aliases)

    def _visit_target(self, target: ast.AST, scope_aliases: dict[str, str], closure_aliases: dict[str, str] | None = None) -> None:
        if isinstance(target, (ast.Attribute, ast.Subscript)):
            self._visit_expr(target, scope_aliases)
            return
        for name in _extract_target_names(target):
            self.names.add(name)
            scope_aliases.pop(name, None)
            if closure_aliases is not None and scope_aliases is self._module_aliases:
                closure_aliases.pop(name, None)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope_aliases: dict[str, str], closure_aliases: dict[str, str]) -> None:
        self.names.add(node.name)
        self._add_ref(node.lineno, "definition", node.name, node.name)
        anns = [a.annotation for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg) if a is not None and a.annotation is not None]
        for expr in (*node.decorator_list, *node.args.defaults, *node.args.kw_defaults, *anns, node.returns):
            if expr is not None:
                self._visit_expr(expr, scope_aliases)
        scope_aliases.pop(node.name, None)
        if scope_aliases is self._module_aliases:
            closure_aliases.pop(node.name, None)
        fn_aliases = dict(closure_aliases)
        for param in _arg_names(node.args):
            fn_aliases.pop(param, None)
        self._visit_block(node.body, fn_aliases, fn_aliases)

    def _visit_class(self, node: ast.ClassDef, scope_aliases: dict[str, str], closure_aliases: dict[str, str]) -> None:
        self.names.add(node.name)
        self._add_ref(node.lineno, "definition", node.name, node.name)
        for expr in (*node.decorator_list, *node.bases, *(kw.value for kw in node.keywords)):
            self._visit_expr(expr, scope_aliases)
        scope_aliases.pop(node.name, None)
        if scope_aliases is self._module_aliases:
            closure_aliases.pop(node.name, None)
        self._visit_block(node.body, dict(closure_aliases), closure_aliases)

    def _run_branch(self, stmts: Sequence[ast.stmt], before: dict[str, str], closure_aliases: dict[str, str]) -> dict[str, str]:
        br = dict(before)
        self._visit_block(stmts, br, {**closure_aliases, **br})
        return br

    def _visit_control_stmt(self, node: ast.AST, scope_aliases: dict[str, str], closure_aliases: dict[str, str]) -> None:
        for expr_attr in ("test", "subject"):
            if (expr := getattr(node, expr_attr, None)) is not None:
                self._visit_expr(expr, scope_aliases)
        before = dict(scope_aliases)
        branches: list[dict[str, str]] = []
        if isinstance(node, (ast.If, ast.While)):
            branches.append(self._run_branch(node.body, before, closure_aliases))
            branches.append(self._run_branch(node.orelse, before, closure_aliases) if node.orelse else before)
            _merge_branch_aliases(scope_aliases, before, branches)
            return
        if isinstance(node, ast.Match):
            for case in node.cases:
                c_aliases = dict(before)
                if case.guard is not None:
                    self._visit_expr(case.guard, c_aliases)
                self._visit_block(case.body, c_aliases, {**closure_aliases, **c_aliases})
                branches.append(c_aliases)
            _merge_branch_aliases(scope_aliases, before, branches)
            return
        if hasattr(node, "handlers"):
            try_aliases = self._run_branch(getattr(node, "body", ()), before, closure_aliases)
            if orelse := getattr(node, "orelse", ()):
                self._visit_block(orelse, try_aliases, {**closure_aliases, **try_aliases})
            branches.append(try_aliases)
            for handler in getattr(node, "handlers", ()):
                if handler.type is not None:
                    self._visit_expr(handler.type, before)
                h_aliases = dict(before)
                if handler.name:
                    h_aliases.pop(handler.name, None)
                self._visit_block(handler.body, h_aliases, {**closure_aliases, **h_aliases})
                branches.append(h_aliases)
            _merge_branch_aliases(scope_aliases, before, branches)
            if finalbody := getattr(node, "finalbody", ()):
                self._visit_block(finalbody, scope_aliases, closure_aliases)

    def _visit_expr(self, node: ast.AST, scope_aliases: dict[str, str]) -> None:
        lineno = getattr(node, "lineno", 1)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                self.names.add(node.func.id)
                self._add_ref(lineno, "call", node.func.id, _resolve_dotted_symbol(node.func.id, scope_aliases))
            elif isinstance(node.func, ast.Attribute):
                chain = _attr_chain(node.func) or node.func.attr
                self.names.add(node.func.attr)
                self._add_ref(lineno, "call", chain, _resolve_dotted_symbol(chain, scope_aliases))
                self._visit_expr(node.func.value, scope_aliases)
            else:
                self._visit_expr(node.func, scope_aliases)
            for expr in (*node.args, *(kw.value for kw in node.keywords)):
                self._visit_expr(expr, scope_aliases)
        elif isinstance(node, ast.Attribute):
            chain = _attr_chain(node) or node.attr
            self.names.add(node.attr)
            self._add_ref(lineno, "attribute", chain, _resolve_dotted_symbol(chain, scope_aliases))
            self._visit_expr(node.value, scope_aliases)
        elif isinstance(node, ast.Name):
            self.names.add(node.id)
            if isinstance(node.ctx, ast.Load):
                self._add_ref(lineno, "name", node.id, _resolve_dotted_symbol(node.id, scope_aliases))
        elif isinstance(node, ast.Lambda):
            for default in (*node.args.defaults, *node.args.kw_defaults):
                if default is not None:
                    self._visit_expr(default, scope_aliases)
            lam_aliases = dict(scope_aliases)
            for param in _arg_names(node.args):
                lam_aliases.pop(param, None)
            self._visit_expr(node.body, lam_aliases)
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            comp_aliases = dict(scope_aliases)
            for idx, gen in enumerate(node.generators):
                self._visit_expr(gen.iter, scope_aliases if idx == 0 else comp_aliases)
                for name in _extract_target_names(gen.target):
                    comp_aliases.pop(name, None)
                for cond in gen.ifs:
                    self._visit_expr(cond, comp_aliases)
            for attr in ("elt", "key", "value"):
                if (expr := getattr(node, attr, None)) is not None:
                    self._visit_expr(expr, comp_aliases)
        else:
            for child in ast.iter_child_nodes(node):
                self._visit_expr(child, scope_aliases)


def _extract_module_refs(
    tree: ast.Module, rel_path: str, module_name: str, package_name: str, source_lines: tuple[str, ...],
) -> tuple[tuple[SymbolRef, ...], frozenset[str], tuple[tuple[str, str], ...]]:
    """Walk module AST in lexical scopes to extract refs, names, and module alias_map."""
    return _LexicalRefCollector(rel_path, module_name, package_name, source_lines).collect(tree)


def _path_to_module_candidates(rel_or_path: str, has_src_pkg: bool) -> tuple[str, ...]:
    """Convert a file path into normalized dotted module candidate names."""
    norm = _normalize_rel_path(rel_or_path)
    if norm.endswith("/__init__.py"):
        mod = norm[:-12].replace("/", ".")
    elif norm == "__init__.py":
        mod = ""
    else:
        mod = (norm[:-3] if norm.endswith(".py") else norm).replace("/", ".")
    if not mod:
        return ()
    return tuple(dict.fromkeys((mod[4:], mod))) if (mod.startswith("src.") and not has_src_pkg) else (mod,)


class RepoSymbolIndex:
    """Read-only repository AST symbol index for references, siblings, and callers."""

    def __init__(
        self, root_path: Path, modules: Mapping[str, ModuleIndexEntry], *,
        truncated: bool = False, truncation_reason: str = "", scan_errors: Sequence[str] = (),
    ) -> None:
        self.root_path = root_path
        self.modules: dict[str, ModuleIndexEntry] = dict(modules)
        self.truncated, self.truncation_reason, self.scan_errors = truncated, truncation_reason, tuple(scan_errors)
        self._has_src_pkg = (root_path / "src" / "__init__.py").is_file()
        self._known_module_names = frozenset(e.module_name for e in self.modules.values() if e.module_name)

    def _iter_entries(self, exclude_paths: frozenset[str] | set[str] | Sequence[str], include_tests: bool) -> list[ModuleIndexEntry]:
        """Return candidate entries excluding specified relative paths and optional tests."""
        excluded = {_normalize_rel_path(p) for p in exclude_paths if p}
        return [e for e in self.modules.values() if e.rel_path not in excluded and (include_tests or not e.is_test)]

    def _match_module_refs(self, entry: ModuleIndexEntry, target_mods: tuple[str, ...]) -> list[SymbolRef]:
        """Collect import references in entry pointing to any target module."""
        return [r for r in entry.references if r.kind in ("import", "import_from") and any(r.symbol == m or r.symbol.startswith(f"{m}.") for m in target_mods)]

    def _match_qualified_symbol(self, entry: ModuleIndexEntry, mod_part: str, sym_part: str) -> list[SymbolRef]:
        """Collect references to a module-qualified symbol (mod_part.sym_part)."""
        matched: list[SymbolRef] = []
        alias_dict, target_fqn = dict(entry.alias_map), f"{mod_part}.{sym_part}"
        for ref in entry.references:
            if ref.kind == "import_from" and (ref.symbol == target_fqn or (ref.symbol == f"{mod_part}.*" and sym_part in entry.referenced_names)):
                matched.append(ref)
            elif ref.kind == "import" and ref.symbol == target_fqn:
                matched.append(ref)
            elif ref.kind in ("call", "attribute", "name") and (ref.resolved_symbol or _resolve_dotted_symbol(ref.symbol, alias_dict)) == target_fqn:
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
                resolved = ref.resolved_symbol or _resolve_dotted_symbol(ref.symbol, alias_dict)
                if ref.symbol == ident or resolved.rsplit(".", 1)[-1] == ident:
                    matched.append(ref)
        return matched

    def find_references(self, target: str, *, exclude_paths: frozenset[str] | set[str] | Sequence[str] = frozenset(), include_tests: bool = True) -> list[SymbolRef]:
        """Find cross-file references to a file path, dotted module/symbol, or identifier."""
        cleaned = target.strip()
        if not cleaned:
            return []
        entries, raw_hits = self._iter_entries(exclude_paths, include_tests), []
        if cleaned.endswith(".py") or "/" in cleaned:
            if mod_cands := _path_to_module_candidates(cleaned, self._has_src_pkg):
                for entry in entries:
                    raw_hits.extend(self._match_module_refs(entry, mod_cands))
        elif "." in cleaned:
            is_known_mod, (mod_part, _, sym_part) = cleaned in self._known_module_names, cleaned.rpartition(".")
            for entry in entries:
                raw_hits.extend(self._match_module_refs(entry, (cleaned,)))
                if not is_known_mod:
                    raw_hits.extend(self._match_qualified_symbol(entry, mod_part, sym_part))
        else:
            for entry in entries:
                raw_hits.extend(self._match_bare_symbol(entry, cleaned))
        deduped = {(r.rel_path, r.lineno, r.kind, r.symbol): r for r in raw_hits}
        return sorted(deduped.values(), key=lambda r: (r.rel_path, r.lineno, r.kind, r.symbol))

    def find_sibling_modules(self, rel_path: str, *, include_tests: bool = False) -> list[str]:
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
        return sorted(e.rel_path for e in self.modules.values() if e.rel_path != norm and not e.is_pkg and e.package_name == pkg_name and (include_tests or not e.is_test))

    def find_module_callers(self, rel_path: str, *, exclude_paths: frozenset[str] | set[str] | Sequence[str] = frozenset(), include_tests: bool = True) -> list[SymbolRef]:
        """Return import references from other modules that depend on rel_path."""
        norm = _normalize_rel_path(rel_path)
        excluded = {_normalize_rel_path(p) for p in exclude_paths if p}
        excluded.add(norm)
        entry = self.modules.get(norm)
        mod_cands = (entry.module_name,) if entry is not None and entry.module_name else _path_to_module_candidates(norm, self._has_src_pkg)
        if not mod_cands:
            return []
        hits: list[SymbolRef] = []
        for candidate in self._iter_entries(excluded, include_tests):
            hits.extend(self._match_module_refs(candidate, mod_cands))
        deduped = {(r.rel_path, r.lineno, r.kind, r.symbol): r for r in hits}
        return sorted(deduped.values(), key=lambda r: (r.rel_path, r.lineno, r.symbol))


def _index_python_file(entry_path: Path, rel_posix: str, has_src_pkg: bool, parser: StandardAstParser, scan_errors: list[str]) -> ModuleIndexEntry | None:
    """Read, parse, and index a single Python file, recording I/O or syntax failures."""
    try:
        raw_code = entry_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as err:
        scan_errors.append(f"{rel_posix}: {type(err).__name__}: {err}")
        return None
    parse_res = parser.parse_source(raw_code, filename=str(entry_path), rel_path=rel_posix)
    if not parse_res.syntax_valid or parse_res.tree is None:
        scan_errors.append(f"{rel_posix}: SyntaxError: {parse_res.error_message or 'invalid syntax'}")
        return None
    mod_name = parse_res.module_name[4:] if (parse_res.module_name.startswith("src.") and not has_src_pkg) else parse_res.module_name
    pkg_name = mod_name if parse_res.is_pkg else mod_name.rpartition(".")[0]
    source_lines = tuple(raw_code.splitlines())
    refs, ref_names, alias_map = _extract_module_refs(parse_res.tree, rel_posix, mod_name, pkg_name, source_lines)
    return ModuleIndexEntry(
        rel_path=rel_posix, module_name=mod_name, package_name=pkg_name, is_pkg=parse_res.is_pkg,
        is_test=is_test_module(rel_posix.split("/"), parse_res.tree),
        definitions=tuple(parser.extract_definitions(parse_res.tree)),
        imports=tuple(parser.extract_imports(parse_res.tree)),
        referenced_names=ref_names, source_lines=source_lines, references=refs,
        alias_map=alias_map, top_level_bindings=_extract_top_level_bindings(parse_res.tree),
    )


def build_repo_symbol_index(repo_root: Path | str, *, exclude_paths: Sequence[str] = (), max_dirs: int = 16384, max_files: int = 8192) -> RepoSymbolIndex:
    """Scan repository Python files safely without symlinks and build a RepoSymbolIndex."""
    root = Path(repo_root).resolve()
    if not root.is_dir():
        return RepoSymbolIndex(root_path=root, modules={}, scan_errors=(f"{root}: Repository root is not a directory",))
    has_src_pkg, parser, modules, scan_errors = (root / "src" / "__init__.py").is_file(), StandardAstParser(), {}, []
    queue, visited_dirs, scanned_files, truncated, truncation_reason = deque([root]), 0, 0, False, ""
    while queue and visited_dirs < max_dirs and scanned_files < max_files:
        cur_dir = queue.popleft()
        visited_dirs += 1
        try:
            with os.scandir(cur_dir) as entries:
                for entry in sorted(entries, key=lambda e: e.name):
                    if entry.is_symlink():
                        continue
                    entry_path = Path(entry.path)
                    rel_posix = entry_path.relative_to(root).as_posix()
                    if entry.is_dir(follow_symlinks=False):
                        if not (is_ignored_dir_name(entry.name) or is_excluded_path(rel_posix, exclude_paths, is_dir=True)):
                            queue.append(entry_path)
                    elif entry.is_file(follow_symlinks=False) and entry.name.endswith(".py") and not is_excluded_path(rel_posix, exclude_paths, is_dir=False):
                        if scanned_files >= max_files:
                            truncated, truncation_reason = True, f"Reached max_files limit ({max_files})"
                            break
                        scanned_files += 1
                        if (indexed := _index_python_file(entry_path, rel_posix, has_src_pkg, parser, scan_errors)) is not None:
                            modules[rel_posix] = indexed
        except OSError as err:
            scan_errors.append(f"{cur_dir.relative_to(root).as_posix() or '.'}: OSError: {err}")
    if not truncated and queue:
        truncated = True
        truncation_reason = f"Reached max_dirs limit ({max_dirs})" if visited_dirs >= max_dirs else f"Reached max_files limit ({max_files})"
    return RepoSymbolIndex(root_path=root, modules=modules, truncated=truncated, truncation_reason=truncation_reason, scan_errors=scan_errors)
