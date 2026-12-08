"""Static architecture rules for unidirectional layering, cycle detection, and private symbols."""

import ast
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import sys

from harness.ast.standard_parser import StandardAstParser
from harness.config.schema import RuleConfig
from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ModuleContext, ProjectContext

DEFAULT_LAYER_MAP: dict[str, int] = {
    "harness.foundation": 0, "harness.config": 1, "harness.ast": 1, "harness.rules": 2,
    "harness.perception": 3, "harness.adjudication": 4, "harness.cases": 5, "harness.cli": 6,
}
_DEFAULT_ALLOWED_LAYERS: tuple[str, ...] = RuleConfig().allowed_layers
_CONTROL_BLOCK_ATTRS: tuple[str, ...] = ("body", "orelse", "finalbody")


def extract_cycle_modules(symbol: str) -> tuple[str, ...]:
    """Extract sorted module names from a cycle violation symbol like 'cycle:a -> b -> c'."""
    if not symbol.startswith("cycle:"):
        return ()
    return tuple(part.strip() for part in symbol[6:].split(" -> ") if part.strip())


def _v(rule_name: str, path: str, lineno: int, message: str, symbol: str) -> Violation:
    """Construct an ERROR-level architecture Violation."""
    return Violation(rule_name=rule_name, path=path, lineno=lineno, message=message, severity=Severity.ERROR, symbol=symbol)


def _get_layer(module_name: str, layer_map: dict[str, int]) -> int | None:
    """Find the layer index for a dotted module name."""
    for prefix, layer in sorted(layer_map.items(), key=lambda kv: len(kv[0]), reverse=True):
        if module_name == prefix or module_name.startswith(f"{prefix}."):
            return layer
    return None


def _is_pkg_or_child(module_name: str, package: str) -> bool:
    """Return True when module_name equals package or is a submodule under it."""
    return module_name == package or module_name.startswith(f"{package}.")


def _resolve_relative_base(package: str, module: str | None, level: int) -> str:
    """Resolve the dotted base module path for an Import or ImportFrom node."""
    if level <= 0:
        return module or ""
    base_parts = package.split(".") if package else []
    base_parts = base_parts[: max(0, len(base_parts) - (level - 1))]
    return ".".join(base_parts + ([module] if module else []))


def _project_prefix(dotted: str, known_modules: set[str]) -> str | None:
    """Find the longest matching project module name for a dotted import."""
    parts = dotted.split(".")
    while parts:
        candidate = ".".join(parts)
        if candidate in known_modules:
            return candidate
        parts.pop()
    return None


def _extract_imported_targets(
    mod_name: str, mod_ctx: ModuleContext, known_modules: set[str]
) -> set[tuple[str, int]]:
    """Extract all resolved project import targets and their line numbers."""
    targets: set[tuple[str, int]] = set()
    package = mod_name if mod_ctx.is_pkg else mod_name.rpartition(".")[0]
    for imp in StandardAstParser.extract_imports(mod_ctx.tree):
        if imp.type_only:
            continue
        base = _resolve_relative_base(package, imp.module, imp.level)
        if base == "__future__":
            continue
        if not imp.is_from:
            target = _project_prefix(base, known_modules) if base else None
            if target and (target != mod_name or base == mod_name):
                targets.add((target, imp.lineno))
            continue
        for alias in imp.names:
            sub = f"{base}.{alias}" if base else alias
            target = _project_prefix(sub, known_modules)
            # Only emit a self-edge when the import targets mod_name itself, not an unscanned submodule.
            is_self = sub == mod_name or (base == mod_name and (not mod_ctx.is_pkg or alias == "*"))
            if target and (target != mod_name or is_self):
                targets.add((target, imp.lineno))
    return targets


def _resolve_import_targets(
    base: str, names: Sequence[str], is_from: bool, layer_map: dict[str, int]
) -> list[tuple[str, int]]:
    """Resolve all architectural target modules and layers for an import statement."""
    if not is_from:
        layer = _get_layer(base, layer_map) if base else None
        return [(base, layer)] if layer is not None else []
    targets: list[tuple[str, int]] = []
    seen: set[str] = set()
    for alias in names:
        if alias == "*":
            cand = base
        else:
            cand = f"{base}.{alias}" if base else alias
        layer = _get_layer(cand, layer_map)
        if layer is None and base:
            cand = base
            layer = _get_layer(base, layer_map)
        if layer is not None and cand not in seen:
            seen.add(cand)
            targets.append((cand, layer))
    return targets


class LayeringRule(ArchitectureRule):
    """Enforces strict monodirectional imports between architectural layers."""

    def __init__(self, layer_map: Mapping[str, int] | None = None) -> None:
        self._custom_layer_map: dict[str, int] | None = dict(layer_map) if layer_map is not None else None
        self._layer_map: dict[str, int] = dict(layer_map) if layer_map is not None else dict(DEFAULT_LAYER_MAP)

    @property
    def rule_name(self) -> str:
        return "layering"

    def _resolve_layer_map(self, context: ProjectContext) -> dict[str, int]:
        """Resolve effective layer mapping from explicit override or ProjectContext config."""
        if self._custom_layer_map is not None:
            return self._custom_layer_map
        allowed = tuple(context.config.allowed_layers)
        if not allowed:
            return {}
        if allowed == _DEFAULT_ALLOWED_LAYERS:
            return dict(DEFAULT_LAYER_MAP)

        cleaned = [
            (idx, raw.strip().replace("\\", "/").strip("/").replace("/", "."))
            for idx, raw in enumerate(allowed)
            if raw.strip().replace("\\", "/").strip("/")
        ]
        declared_tops = {clean.split(".", 1)[0] for _, clean in cleaned}
        top_roots = {n.split(".", 1)[0] for n in context.modules if n} | set(context.project_roots)
        layer_map: dict[str, int] = {}
        for idx, clean in cleaned:
            layer_map[clean] = idx
            if "." not in clean:
                for pkg in top_roots:
                    if pkg != clean and pkg not in declared_tops:
                        layer_map.setdefault(f"{pkg}.{clean}", idx)
        return layer_map

    def check(self, context: ProjectContext) -> list[Violation]:
        active_map = self._resolve_layer_map(context)
        if not active_map:
            return []
        enforce_peer = active_map == DEFAULT_LAYER_MAP
        violations: list[Violation] = []

        for mod_name, mod_ctx in context.modules.items():
            if mod_ctx.is_test:
                continue
            src_layer = _get_layer(mod_name, active_map)
            if src_layer is None:
                continue
            package = mod_name if mod_ctx.is_pkg else mod_name.rpartition(".")[0]
            for imp in StandardAstParser.extract_imports(mod_ctx.tree):
                if imp.type_only:
                    continue
                base = _resolve_relative_base(package, imp.module, imp.level)
                if base == "__future__" or (not base and not imp.names):
                    continue
                for target_mod, dst_layer in _resolve_import_targets(base, imp.names, imp.is_from, active_map):
                    if dst_layer > src_layer:
                        msg = (
                            f"Reverse layer import: {mod_name} (L{src_layer}) cannot import "
                            f"{target_mod} (L{dst_layer}). Architecture must be unidirectional."
                        )
                        violations.append(_v(self.rule_name, mod_ctx.rel_path, imp.lineno, msg, f"import:{target_mod}"))
                    elif enforce_peer and src_layer == 1 and dst_layer == 1:
                        peer_msg = self._peer_isolation_message(mod_name, target_mod)
                        if peer_msg:
                            violations.append(_v(self.rule_name, mod_ctx.rel_path, imp.lineno, peer_msg, f"peer:{target_mod}"))
        return violations

    @staticmethod
    def _peer_isolation_message(mod_name: str, target_mod: str) -> str | None:
        """Return peer isolation violation message for bidirectional L1 coupling."""
        if _is_pkg_or_child(mod_name, "harness.ast") and _is_pkg_or_child(target_mod, "harness.config"):
            return (
                f"Layer 1 peer isolation violation: {mod_name} cannot import {target_mod}. "
                "AST parser must remain pure with zero configuration dependency."
            )
        if _is_pkg_or_child(mod_name, "harness.config") and _is_pkg_or_child(target_mod, "harness.ast"):
            return (
                f"Layer 1 peer isolation violation: {mod_name} cannot import {target_mod}. "
                "Configuration layer must remain isolated from AST parser."
            )
        return None


def _find_directed_cycle(graph: Mapping[str, set[str]], scc: list[str]) -> list[str]:
    """Find a shortest actual directed cycle path within a strongly connected component."""
    sorted_scc = sorted(scc)
    scc_set = set(sorted_scc)
    start = sorted_scc[0]
    if len(scc_set) == 1 and start in graph.get(start, set()):
        return [start, start]
    queue: deque[list[str]] = deque()
    visited: set[str] = set()
    for nxt in sorted(graph.get(start, set()) & scc_set):
        if nxt != start:
            queue.append([start, nxt])
            visited.add(nxt)
    while queue:
        path = queue.popleft()
        curr = path[-1]
        for nxt in sorted(graph.get(curr, set()) & scc_set):
            if nxt == start:
                return [*path, start]
            if nxt not in visited:
                visited.add(nxt)
                queue.append([*path, nxt])
    return sorted_scc


class CycleDetectionRule(ArchitectureRule):
    """Detects cyclic module dependencies using Tarjan's Strongly Connected Components algorithm."""

    @property
    def rule_name(self) -> str:
        return "import_cycles"

    def check(self, context: ProjectContext) -> list[Violation]:
        mod_by_name = context.modules
        known_modules = set(mod_by_name.keys())
        graph: dict[str, set[str]] = defaultdict(set)
        for mod_name, mod_ctx in mod_by_name.items():
            if not mod_ctx.is_test:
                for dst_target, _ in _extract_imported_targets(mod_name, mod_ctx, known_modules):
                    graph[mod_name].add(dst_target)

        index, indices, lowlink = 0, {}, {}
        on_stack: dict[str, bool] = defaultdict(bool)
        stack: list[str] = []
        sccs: list[list[str]] = []

        def strongconnect(v: str) -> None:
            nonlocal index
            indices[v] = lowlink[v] = index
            index += 1
            stack.append(v)
            on_stack[v] = True
            for w in sorted(graph.get(v, set())):
                if w not in indices:
                    strongconnect(w)
                    lowlink[v] = min(lowlink[v], lowlink[w])
                elif on_stack[w]:
                    lowlink[v] = min(lowlink[v], indices[w])
            if lowlink[v] == indices[v]:
                scc: list[str] = []
                while True:
                    w = stack.pop()
                    on_stack[w] = False
                    scc.append(w)
                    if w == v:
                        break
                if len(scc) > 1 or scc[0] in graph.get(scc[0], set()):
                    sccs.append(scc)

        for node in sorted(known_modules):
            if node not in indices:
                strongconnect(node)

        violations: list[Violation] = []
        for scc in sccs:
            sorted_scc = sorted(scc)
            symbol = f"cycle:{' -> '.join(sorted_scc)}"
            cycle_path = " -> ".join(_find_directed_cycle(graph, scc))
            entry_mod = sorted_scc[0]
            rel_path = mod_by_name[entry_mod].rel_path if entry_mod in mod_by_name else entry_mod
            violations.append(_v(self.rule_name, rel_path, 1, f"Circular dependency cycle detected: {cycle_path}", symbol))
        return violations


def _is_private_name(name: str) -> bool:
    """Return True for single-underscore private names, excluding dunder attributes."""
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _is_project_module(
    target_mod: str, level: int, known_modules: set[str], project_roots: set[str]
) -> bool:
    """Return True when target_mod refers to a project-internal module rather than stdlib/3rd-party."""
    if level > 0:
        return True
    if not target_mod:
        return False
    if target_mod in known_modules:
        return True
    top = target_mod.split(".", 1)[0]
    return top in project_roots and top not in sys.stdlib_module_names


def _extract_attr_chain(node: ast.AST) -> tuple[str, ...]:
    """Return dotted name tuple if node is a pure Name(.attr)* chain, else empty."""
    parts: list[str] = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        parts.reverse()
        return tuple(parts)
    return ()


def _extract_target_names(target: ast.AST) -> list[str]:
    """Extract simple variable names bound by an assignment or loop target."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [n for elt in target.elts for n in _extract_target_names(elt)]
    return []


def _resolve_annotation_symbol(
    ann: ast.AST | None, imported_modules: Mapping[str, str]
) -> str | None:
    """Resolve an annotation referencing an imported project class/symbol."""
    if ann is None:
        return None
    if isinstance(ann, ast.Name):
        return ann.id if ann.id in imported_modules else None
    if isinstance(ann, ast.Attribute):
        chain = _extract_attr_chain(ann)
        return ".".join(chain) if chain and chain[0] in imported_modules else None
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        return _resolve_annotation_symbol(ann.left, imported_modules) or _resolve_annotation_symbol(
            ann.right, imported_modules
        )
    if isinstance(ann, ast.Subscript):
        wrapper = ann.value.id if isinstance(ann.value, ast.Name) else getattr(ann.value, "attr", "")
        if wrapper in ("Optional", "Final", "ClassVar"):
            return _resolve_annotation_symbol(ann.slice, imported_modules)
        if wrapper == "Annotated":
            first = ann.slice.elts[0] if isinstance(ann.slice, ast.Tuple) and ann.slice.elts else ann.slice
            return _resolve_annotation_symbol(first, imported_modules)
        if wrapper == "Union":
            elts = ann.slice.elts if isinstance(ann.slice, ast.Tuple) else (ann.slice,)
            for elt in elts:
                res = _resolve_annotation_symbol(elt, imported_modules)
                if res:
                    return res
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        try:
            return _resolve_annotation_symbol(ast.parse(ann.value, mode="eval").body, imported_modules)
        except SyntaxError:
            return None
    return None


def _has_private_module_access(target_mod: str, mod_name: str) -> bool:
    """Return True when target_mod contains a private segment outside mod_name's own subpackage."""
    if not target_mod or target_mod == mod_name:
        return False
    parts = target_mod.split(".")
    for idx, part in enumerate(parts):
        if _is_private_name(part) and not _is_pkg_or_child(mod_name, ".".join(parts[: idx + 1])):
            return True
    return False


@dataclass(frozen=True)
class _PrivScanCtx:
    """Invariant module context for scoped PrivateSymbolRule traversal."""

    mod_name: str
    rel_path: str
    package: str
    known_modules: set[str]
    project_roots: set[str]


class PrivateSymbolRule(ArchitectureRule):
    """Enforces encapsulation by forbidding cross-module private symbol access within project modules."""

    @property
    def rule_name(self) -> str:
        return "private_symbols"

    def check(self, context: ProjectContext) -> list[Violation]:
        if not context.config.enforce_private_symbols:
            return []
        violations: list[Violation] = []
        known_modules = set(context.modules.keys())
        project_roots = {n.split(".", 1)[0] for n in known_modules if n} | set(context.project_roots)
        for mod_name, mod_ctx in context.modules.items():
            if mod_ctx.is_test:
                continue
            package = mod_name if mod_ctx.is_pkg else mod_name.rpartition(".")[0]
            scan_ctx = _PrivScanCtx(mod_name, mod_ctx.rel_path, package, known_modules, project_roots)
            violations.extend(self._scan_block(mod_ctx.tree.body, {}, {}, scan_ctx)[0])
        return violations

    def _check_priv_attr_node(
        self, node: ast.Attribute, imps: Mapping[str, str], insts: Mapping[str, str], scan_ctx: _PrivScanCtx
    ) -> Violation | None:
        """Return Violation if node accesses a private attribute on an external symbol/instance."""
        val = node.value
        if isinstance(val, ast.Name) and val.id not in ("self", "cls"):
            if val.id in imps:
                return _v(
                    self.rule_name, scan_ctx.rel_path, node.lineno,
                    f"Cross-module private attribute access forbidden: {val.id}.{node.attr}",
                    f"priv_attr:{val.id}.{node.attr}",
                )
            if val.id in insts:
                src_cls = insts[val.id]
                return _v(
                    self.rule_name, scan_ctx.rel_path, node.lineno,
                    f"Cross-module private attribute access forbidden on instance '{val.id}' of '{src_cls}': .{node.attr}",
                    f"priv_attr:{src_cls}.{node.attr}",
                )
        elif isinstance(val, ast.Attribute) or isinstance(val, ast.Call):
            target = val if isinstance(val, ast.Attribute) else val.func
            chain = _extract_attr_chain(target)
            if chain and chain[0] not in ("self", "cls") and chain[0] in imps:
                prefix = ".".join(chain)
                suffix = "()" if isinstance(val, ast.Call) else ""
                msg = (
                    f"Cross-module private attribute access forbidden on '{prefix}()': .{node.attr}"
                    if suffix
                    else f"Cross-module private attribute access forbidden: {prefix}.{node.attr}"
                )
                return _v(self.rule_name, scan_ctx.rel_path, node.lineno, msg, f"priv_attr:{prefix}.{node.attr}")
        return None

    def _scan_expr_attrs(
        self, expr: ast.AST, imported_modules: Mapping[str, str], instance_sources: Mapping[str, str], scan_ctx: _PrivScanCtx
    ) -> list[Violation]:
        """Inspect AST expressions for cross-module private attribute access."""
        violations: list[Violation] = []

        def visit(node: ast.AST, imps: Mapping[str, str], insts: Mapping[str, str]) -> None:
            if isinstance(node, ast.Lambda):
                shadowed = {a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
                if node.args.vararg:
                    shadowed.add(node.args.vararg.arg)
                if node.args.kwarg:
                    shadowed.add(node.args.kwarg.arg)
                visit(node.body, {k: v for k, v in imps.items() if k not in shadowed}, {k: v for k, v in insts.items() if k not in shadowed})
                return
            if isinstance(node, ast.Attribute) and _is_private_name(node.attr):
                found = self._check_priv_attr_node(node, imps, insts, scan_ctx)
                if found is not None:
                    violations.append(found)
            for child in ast.iter_child_nodes(node):
                visit(child, imps, insts)

        visit(expr, imported_modules, instance_sources)
        return violations

    def _handle_import_stmt(
        self, stmt: ast.Import | ast.ImportFrom, imps: dict[str, str], insts: dict[str, str], scan_ctx: _PrivScanCtx
    ) -> list[Violation]:
        """Validate private imports and update lexical scope import bindings."""
        violations: list[Violation] = []
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                bound = alias.asname or alias.name.split(".", 1)[0]
                if _is_project_module(alias.name, 0, scan_ctx.known_modules, scan_ctx.project_roots):
                    if _has_private_module_access(alias.name, scan_ctx.mod_name):
                        violations.append(_v(self.rule_name, scan_ctx.rel_path, stmt.lineno, f"Cross-module private module import forbidden: '{alias.name}'", f"priv_import:{alias.name}"))
                    imps[bound] = alias.name if alias.asname else alias.name.split(".", 1)[0]
                else:
                    imps.pop(bound, None)
                insts.pop(bound, None)
            return violations

        target_mod = _resolve_relative_base(scan_ctx.package, stmt.module, stmt.level)
        if _is_project_module(target_mod, stmt.level, scan_ctx.known_modules, scan_ctx.project_roots):
            if _has_private_module_access(target_mod, scan_ctx.mod_name):
                violations.append(_v(self.rule_name, scan_ctx.rel_path, stmt.lineno, f"Cross-module private module import forbidden: '{target_mod}'", f"priv_import:{target_mod}"))
            for alias in stmt.names:
                if alias.name == "*":
                    continue
                if _is_private_name(alias.name) and target_mod != scan_ctx.mod_name:
                    violations.append(_v(self.rule_name, scan_ctx.rel_path, stmt.lineno, f"Cross-module private symbol import forbidden: '{alias.name}' from '{target_mod}'", f"priv_import:{target_mod}.{alias.name}"))
                bound = alias.asname or alias.name
                imps[bound] = f"{target_mod}.{alias.name}" if target_mod else alias.name
                insts.pop(bound, None)
        else:
            for alias in stmt.names:
                bound = alias.asname or alias.name
                imps.pop(bound, None)
                insts.pop(bound, None)
        return violations

    def _scan_block(
        self, stmts: Sequence[ast.stmt], inherited_imps: Mapping[str, str], inherited_insts: Mapping[str, str], scan_ctx: _PrivScanCtx
    ) -> tuple[list[Violation], dict[str, str], dict[str, str]]:
        """Scan a statement block with lexically scoped import and instance tracking."""
        violations: list[Violation] = []
        imps, insts = dict(inherited_imps), dict(inherited_insts)

        for stmt in stmts:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                violations.extend(self._handle_import_stmt(stmt, imps, insts, scan_ctx))
                continue
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                violations.extend(self._scan_def(stmt, imps, insts, scan_ctx))
                imps.pop(stmt.name, None)
                insts.pop(stmt.name, None)
                continue
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                if stmt.value is not None:
                    violations.extend(self._scan_expr_attrs(stmt.value, imps, insts, scan_ctx))
                targets = [stmt.target] if isinstance(stmt, ast.AnnAssign) else stmt.targets
                ann = stmt.annotation if isinstance(stmt, ast.AnnAssign) else None
                src_cls = self._infer_assign_source(stmt.value, ann, imps)
                for target in targets:
                    if not isinstance(target, ast.Name):
                        violations.extend(self._scan_expr_attrs(target, imps, insts, scan_ctx))
                    for name in _extract_target_names(target):
                        imps.pop(name, None)
                        if src_cls:
                            insts[name] = src_cls
                        else:
                            insts.pop(name, None)
                continue

            for field_name, value in ast.iter_fields(stmt):
                if field_name in (*_CONTROL_BLOCK_ATTRS, "handlers", "cases"):
                    continue
                for item in (value if isinstance(value, list) else [value]):
                    if isinstance(item, ast.AST):
                        violations.extend(self._scan_expr_attrs(item, imps, insts, scan_ctx))

            for sub_block in self._iter_control_blocks(stmt):
                sub_v, sub_imps, sub_insts = self._scan_block(sub_block, imps, insts, scan_ctx)
                violations.extend(sub_v)
                imps.update(sub_imps)
                insts.update(sub_insts)
        return violations, imps, insts

    @staticmethod
    def _infer_assign_source(
        value: ast.expr | None, annotation: ast.expr | None, imps: Mapping[str, str]
    ) -> str | None:
        """Infer external class/symbol source from a Call RHS or AnnAssign annotation."""
        if isinstance(value, ast.Call):
            chain = _extract_attr_chain(value.func)
            if chain and chain[0] in imps:
                return ".".join(chain)
        return _resolve_annotation_symbol(annotation, imps)

    @staticmethod
    def _iter_control_blocks(stmt: ast.stmt) -> list[list[ast.stmt]]:
        """Return nested statement blocks of compound control-flow statements."""
        blocks = [getattr(stmt, attr) for attr in _CONTROL_BLOCK_ATTRS if isinstance(getattr(stmt, attr, None), list) and getattr(stmt, attr)]
        for handler in getattr(stmt, "handlers", ()):
            if getattr(handler, "body", None):
                blocks.append(handler.body)
        for case in getattr(stmt, "cases", ()):
            if getattr(case, "body", None):
                blocks.append(case.body)
        return blocks

    def _scan_def(
        self, stmt: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
        imps: Mapping[str, str], insts: Mapping[str, str], scan_ctx: _PrivScanCtx,
    ) -> list[Violation]:
        """Scan function or class headers and body with isolated parameter shadowing."""
        violations: list[Violation] = []
        body_imps, body_insts = dict(imps), dict(insts)
        if isinstance(stmt, ast.ClassDef):
            headers = [*stmt.decorator_list, *stmt.bases, *stmt.keywords]
        else:
            headers = [*stmt.decorator_list, *(d for d in stmt.args.defaults if d is not None), *(d for d in stmt.args.kw_defaults if d is not None)]
            all_args = [*stmt.args.posonlyargs, *stmt.args.args, *stmt.args.kwonlyargs]
            if stmt.args.vararg:
                all_args.append(stmt.args.vararg)
            if stmt.args.kwarg:
                all_args.append(stmt.args.kwarg)
            for arg in all_args:
                body_imps.pop(arg.arg, None)
                ann_src = _resolve_annotation_symbol(arg.annotation, imps)
                if ann_src:
                    body_insts[arg.arg] = ann_src
                else:
                    body_insts.pop(arg.arg, None)
        for hdr in headers:
            violations.extend(self._scan_expr_attrs(hdr, imps, insts, scan_ctx))
        violations.extend(self._scan_block(stmt.body, body_imps, body_insts, scan_ctx)[0])
        return violations
