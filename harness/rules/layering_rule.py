"""Static architecture rules for unidirectional layering, cycle detection, and private symbols."""

import ast
from collections import defaultdict
from collections.abc import Mapping, Sequence
import sys

from harness.ast.standard_parser import StandardAstParser
from harness.config.schema import RuleConfig
from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ModuleContext, ProjectContext

DEFAULT_LAYER_MAP: dict[str, int] = {
    "harness.foundation": 0,
    "harness.config": 1,
    "harness.ast": 1,
    "harness.rules": 2,
    "harness.perception": 3,
    "harness.adjudication": 4,
    "harness.cases": 5,
    "harness.cli": 6,
}
_DEFAULT_ALLOWED_LAYERS: tuple[str, ...] = RuleConfig().allowed_layers


def _get_layer(module_name: str, layer_map: dict[str, int]) -> int | None:
    """Find the layer index for a dotted module name."""
    for prefix, layer in sorted(
        layer_map.items(), key=lambda kv: len(kv[0]), reverse=True
    ):
        if module_name == prefix or module_name.startswith(f"{prefix}."):
            return layer
    return None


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
    mod_name: str,
    mod_ctx: ModuleContext,
    known_modules: set[str],
) -> set[tuple[str, int]]:
    """Extract all resolved project import targets and their line numbers."""
    targets: set[tuple[str, int]] = set()
    package = mod_name if mod_ctx.is_pkg else mod_name.rpartition(".")[0]
    imports = StandardAstParser.extract_imports(mod_ctx.tree)

    for imp in imports:
        if imp.type_only:
            continue

        if imp.level > 0:
            base_parts = package.split(".") if package else []
            base_parts = base_parts[: max(0, len(base_parts) - (imp.level - 1))]
            base = ".".join(base_parts + ([imp.module] if imp.module else []))
        else:
            base = imp.module or ""

        if base == "__future__":
            continue

        for alias in imp.names:
            sub = f"{base}.{alias}" if base else alias
            target = _project_prefix(sub, known_modules)
            if not target and base:
                target = _project_prefix(base, known_modules)
            if target and target != mod_name:
                targets.add((target, imp.lineno))

    return targets


def _resolve_target_layer(
    base: str,
    names: Sequence[str],
    layer_map: dict[str, int],
) -> tuple[str, int | None]:
    """Resolve imported target module and highest matching architectural layer."""
    best_target = base
    best_layer: int | None = None
    for alias in names:
        sub = f"{base}.{alias}" if base else alias
        layer = _get_layer(sub, layer_map)
        if layer is not None and (best_layer is None or layer > best_layer):
            best_target = sub
            best_layer = layer
    if best_layer is not None:
        return best_target, best_layer
    if base:
        return base, _get_layer(base, layer_map)
    return base, None


class LayeringRule(ArchitectureRule):
    """Enforces strict monodirectional imports between architectural layers."""

    def __init__(self, layer_map: Mapping[str, int] | None = None) -> None:
        self._custom_layer_map: dict[str, int] | None = (
            dict(layer_map) if layer_map is not None else None
        )
        self._layer_map: dict[str, int] = (
            dict(layer_map) if layer_map is not None else dict(DEFAULT_LAYER_MAP)
        )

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

        top_roots = {name.split(".", 1)[0] for name in context.modules if name}
        layer_map: dict[str, int] = {}
        for idx, raw_name in enumerate(allowed):
            clean = raw_name.strip().strip("/")
            if not clean:
                continue
            layer_map[clean] = idx
            if "." not in clean and clean not in top_roots:
                for pkg in top_roots:
                    layer_map.setdefault(f"{pkg}.{clean}", idx)
        return layer_map

    def check(self, context: ProjectContext) -> list[Violation]:
        active_map = self._resolve_layer_map(context)
        if not active_map:
            return []

        enforce_peer_isolation = active_map == DEFAULT_LAYER_MAP
        violations: list[Violation] = []

        for mod_name, mod_ctx in context.modules.items():
            if mod_ctx.is_test:
                continue
            src_layer = _get_layer(mod_name, active_map)
            if src_layer is None:
                continue

            package = mod_name if mod_ctx.is_pkg else mod_name.rpartition(".")[0]
            imports = StandardAstParser.extract_imports(mod_ctx.tree)

            for imp in imports:
                if imp.type_only:
                    continue

                if imp.level > 0:
                    base_parts = package.split(".") if package else []
                    base_parts = base_parts[: max(0, len(base_parts) - (imp.level - 1))]
                    base = ".".join(base_parts + ([imp.module] if imp.module else []))
                else:
                    base = imp.module or ""

                if base == "__future__" or (not base and not imp.names):
                    continue

                target_mod, dst_layer = _resolve_target_layer(
                    base, imp.names, active_map
                )
                if dst_layer is None:
                    continue

                if dst_layer > src_layer:
                    violations.append(
                        Violation(
                            rule_name=self.rule_name,
                            path=mod_ctx.rel_path,
                            lineno=imp.lineno,
                            message=(
                                f"Reverse layer import: {mod_name} (L{src_layer}) cannot import "
                                f"{target_mod} (L{dst_layer}). Architecture must be unidirectional."
                            ),
                            severity=Severity.ERROR,
                            symbol=f"import:{target_mod}",
                        )
                    )

                if (
                    enforce_peer_isolation
                    and src_layer == 1
                    and dst_layer == 1
                    and mod_name.startswith("harness.ast")
                    and target_mod.startswith("harness.config")
                ):
                    violations.append(
                        Violation(
                            rule_name=self.rule_name,
                            path=mod_ctx.rel_path,
                            lineno=imp.lineno,
                            message=(
                                f"Layer 1 peer isolation violation: {mod_name} cannot import {target_mod}. "
                                "AST parser must remain pure with zero configuration dependency."
                            ),
                            severity=Severity.ERROR,
                            symbol=f"peer:{target_mod}",
                        )
                    )

        return violations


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
            if mod_ctx.is_test:
                continue
            targets = _extract_imported_targets(mod_name, mod_ctx, known_modules)
            for dst_target, _ in targets:
                graph[mod_name].add(dst_target)

        index = 0
        indices: dict[str, int] = {}
        lowlink: dict[str, int] = {}
        on_stack: dict[str, bool] = defaultdict(bool)
        stack: list[str] = []
        sccs: list[list[str]] = []

        def strongconnect(v: str) -> None:
            nonlocal index
            indices[v] = index
            lowlink[v] = index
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
                if len(scc) > 1:
                    sccs.append(scc)

        for node in sorted(known_modules):
            if node not in indices:
                strongconnect(node)

        violations: list[Violation] = []
        for scc in sccs:
            sorted_scc = sorted(scc)
            cycle_desc = " -> ".join(sorted_scc)
            entry_mod = sorted_scc[0]
            rel_path = (
                mod_by_name[entry_mod].rel_path
                if entry_mod in mod_by_name
                else entry_mod
            )
            violations.append(
                Violation(
                    rule_name=self.rule_name,
                    path=rel_path,
                    lineno=1,
                    message=f"Circular dependency cycle detected: {cycle_desc}",
                    severity=Severity.ERROR,
                    symbol=f"cycle:{cycle_desc}",
                )
            )

        return violations


def _is_project_module(
    target_mod: str,
    level: int,
    known_modules: set[str],
    project_roots: set[str],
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


class PrivateSymbolRule(ArchitectureRule):
    """Enforces encapsulation by forbidding cross-module private symbol access within project modules."""

    @property
    def rule_name(self) -> str:
        return "private_symbols"

    @staticmethod
    def _is_private(name: str) -> bool:
        return name.startswith("_") and not (
            name.startswith("__") and name.endswith("__")
        )

    def _collect_project_imports(
        self,
        mod_ctx: ModuleContext,
        known_modules: set[str],
        project_roots: set[str],
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Collect imported project module aliases and instantiated class source labels."""
        imported_modules: dict[str, str] = {}
        for node in ast.walk(mod_ctx.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _is_project_module(alias.name, 0, known_modules, project_roots):
                        imported_modules[alias.asname or alias.name] = alias.name
            elif isinstance(node, ast.ImportFrom):
                mod_target = node.module or ""
                if _is_project_module(
                    mod_target, node.level, known_modules, project_roots
                ):
                    for alias in node.names:
                        imported_modules[alias.asname or alias.name] = (
                            f"{mod_target}.{alias.name}" if mod_target else alias.name
                        )

        instance_sources: dict[str, str] = {}
        for node in ast.walk(mod_ctx.tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                call_func = node.value.func
                target_class = None
                if isinstance(call_func, ast.Name) and call_func.id in imported_modules:
                    target_class = call_func.id
                elif (
                    isinstance(call_func, ast.Attribute)
                    and isinstance(call_func.value, ast.Name)
                    and call_func.value.id in imported_modules
                ):
                    target_class = f"{call_func.value.id}.{call_func.attr}"
                if target_class:
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            instance_sources[target.id] = target_class
        return imported_modules, instance_sources

    def check(self, context: ProjectContext) -> list[Violation]:
        if not context.config.enforce_private_symbols:
            return []

        violations: list[Violation] = []
        known_modules = set(context.modules.keys())
        project_roots = {name.split(".", 1)[0] for name in known_modules if name}

        for mod_name, mod_ctx in context.modules.items():
            if mod_ctx.is_test:
                continue

            package = mod_name if mod_ctx.is_pkg else mod_name.rpartition(".")[0]

            for node in ast.walk(mod_ctx.tree):
                if isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        base_parts = package.split(".") if package else []
                        base_parts = base_parts[: max(0, len(base_parts) - (node.level - 1))]
                        target_mod = ".".join(
                            base_parts + ([node.module] if node.module else [])
                        )
                    else:
                        target_mod = node.module or ""

                    if not _is_project_module(
                        target_mod, node.level, known_modules, project_roots
                    ):
                        continue

                    for alias in node.names:
                        if self._is_private(alias.name) and target_mod != mod_name:
                            violations.append(
                                Violation(
                                    rule_name=self.rule_name,
                                    path=mod_ctx.rel_path,
                                    lineno=node.lineno,
                                    message=(
                                        f"Cross-module private symbol import forbidden: "
                                        f"'{alias.name}' from '{target_mod}'"
                                    ),
                                    severity=Severity.ERROR,
                                    symbol=f"priv_import:{target_mod}.{alias.name}",
                                )
                            )

            imported_modules, instance_sources = self._collect_project_imports(
                mod_ctx, known_modules, project_roots
            )

            for node in ast.walk(mod_ctx.tree):
                if isinstance(node, ast.Attribute) and self._is_private(node.attr):
                    if isinstance(node.value, ast.Name):
                        base_name = node.value.id
                        if base_name in ("self", "cls"):
                            continue
                        if base_name in imported_modules:
                            violations.append(
                                Violation(
                                    rule_name=self.rule_name,
                                    path=mod_ctx.rel_path,
                                    lineno=node.lineno,
                                    message=(
                                        f"Cross-module private attribute access forbidden: "
                                        f"{base_name}.{node.attr}"
                                    ),
                                    severity=Severity.ERROR,
                                    symbol=f"priv_attr:{base_name}.{node.attr}",
                                )
                            )
                        elif base_name in instance_sources:
                            src_cls = instance_sources[base_name]
                            violations.append(
                                Violation(
                                    rule_name=self.rule_name,
                                    path=mod_ctx.rel_path,
                                    lineno=node.lineno,
                                    message=(
                                        f"Cross-module private attribute access forbidden on instance '{base_name}' of "
                                        f"'{src_cls}': .{node.attr}"
                                    ),
                                    severity=Severity.ERROR,
                                    symbol=f"priv_attr:{src_cls}.{node.attr}",
                                )
                            )

        return violations
