"""Static architecture rules for unidirectional layering, cycle detection, private symbols, and primitives."""

import ast
from collections import defaultdict
from collections.abc import Mapping, Sequence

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
            base_parts = base_parts[: len(base_parts) - (imp.level - 1)]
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
                    base_parts = base_parts[: len(base_parts) - (imp.level - 1)]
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

                # Reverse layer dependency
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
                        )
                    )

                # Peer package isolation within Layer 1: ast must not import config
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

        # Build adjacency graph between project modules
        graph: dict[str, set[str]] = defaultdict(set)
        for mod_name, mod_ctx in mod_by_name.items():
            targets = _extract_imported_targets(mod_name, mod_ctx, known_modules)
            for dst_target, _ in targets:
                graph[mod_name].add(dst_target)

        # Tarjan's SCC algorithm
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

            for w in graph.get(v, set()):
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

        for node in list(known_modules):
            if node not in indices:
                strongconnect(node)

        violations: list[Violation] = []
        for scc in sccs:
            cycle_desc = " -> ".join(sorted(scc))
            entry_mod = scc[0]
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
                )
            )

        return violations


class PrivateSymbolRule(ArchitectureRule):
    """Enforces encapsulation by forbidding cross-module private symbol access and imports."""

    @property
    def rule_name(self) -> str:
        return "private_symbols"

    @staticmethod
    def _is_private(name: str) -> bool:
        return name.startswith("_") and not (
            name.startswith("__") and name.endswith("__")
        )

    def check(self, context: ProjectContext) -> list[Violation]:
        violations: list[Violation] = []

        for mod_name, mod_ctx in context.modules.items():
            if "tests/" in mod_ctx.rel_path:
                continue

            # 1. Check ImportFrom private symbols
            for node in ast.walk(mod_ctx.tree):
                if isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        if self._is_private(alias.name):
                            target_mod = node.module or ""
                            if target_mod != mod_name:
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
                                    )
                                )

            # 2. Check Attribute access on imported external modules
            imported_modules: dict[str, str] = {}
            for node in ast.walk(mod_ctx.tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imported_modules[alias.asname or alias.name] = alias.name
                elif isinstance(node, ast.ImportFrom):
                    mod_target = node.module or ""
                    for alias in node.names:
                        imported_modules[alias.asname or alias.name] = (
                            f"{mod_target}.{alias.name}"
                        )

            # Track instance assignments: e.g. c = CommandClassifier()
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
                                )
                            )
                        elif base_name in instance_sources:
                            violations.append(
                                Violation(
                                    rule_name=self.rule_name,
                                    path=mod_ctx.rel_path,
                                    lineno=node.lineno,
                                    message=(
                                        f"Cross-module private attribute access forbidden on instance '{base_name}' of "
                                        f"'{instance_sources[base_name]}': .{node.attr}"
                                    ),
                                    severity=Severity.ERROR,
                                )
                            )

        return violations


class PrimitivesRule(ArchitectureRule):
    """Restricts atomic IO and OS subprocess operations to designated foundation entry points."""

    @property
    def rule_name(self) -> str:
        return "primitives_single_entry"

    def _check_import_from(
        self,
        node: ast.ImportFrom,
        rel_path: str,
        is_atomic_ok: bool,
        is_subp_ok: bool,
        atomic_path: str,
        subp_dirs: tuple[str, ...],
    ) -> list[Violation]:
        violations: list[Violation] = []
        if not node.module:
            return violations
        mod_root = node.module.split(".")[0]
        if not is_atomic_ok and node.module == "os":
            for alias in node.names:
                if alias.name in ("replace", "rename"):
                    violations.append(
                        Violation(
                            rule_name=self.rule_name,
                            path=rel_path,
                            lineno=node.lineno,
                            message=(
                                f"Direct atomic file operation import 'from os import {alias.name}' "
                                f"forbidden in {rel_path}; must use {atomic_path}"
                            ),
                            severity=Severity.ERROR,
                        )
                    )
        if not is_subp_ok and mod_root == "subprocess":
            for alias in node.names:
                if alias.name in (
                    "run",
                    "Popen",
                    "call",
                    "check_output",
                    "check_call",
                ):
                    violations.append(
                        Violation(
                            rule_name=self.rule_name,
                            path=rel_path,
                            lineno=node.lineno,
                            message=(
                                f"Direct subprocess import 'from subprocess import {alias.name}' "
                                f"forbidden in {rel_path}; restricted to {subp_dirs}"
                            ),
                            severity=Severity.ERROR,
                        )
                    )
        if not is_subp_ok and node.module == "os":
            for alias in node.names:
                if alias.name == "system":
                    violations.append(
                        Violation(
                            rule_name=self.rule_name,
                            path=rel_path,
                            lineno=node.lineno,
                            message=(
                                f"Direct process execution import 'from os import system' "
                                f"forbidden in {rel_path}; restricted to {subp_dirs}"
                            ),
                            severity=Severity.ERROR,
                        )
                    )
        return violations

    def _check_call(
        self,
        node: ast.Call,
        rel_path: str,
        is_atomic_ok: bool,
        is_subp_ok: bool,
        atomic_path: str,
        subp_dirs: tuple[str, ...],
    ) -> list[Violation]:
        violations: list[Violation] = []
        func = node.func
        if not is_atomic_ok:
            if (
                isinstance(func, ast.Attribute)
                and func.attr in ("replace", "rename")
                and isinstance(func.value, ast.Name)
                and func.value.id == "os"
            ):
                violations.append(
                    Violation(
                        rule_name=self.rule_name,
                        path=rel_path,
                        lineno=node.lineno,
                        message=(
                            f"Direct atomic file operation 'os.{func.attr}' forbidden in {rel_path}; "
                            f"must use {atomic_path}"
                        ),
                        severity=Severity.ERROR,
                    )
                )
            elif (
                isinstance(func, ast.Attribute)
                and func.attr in ("replace", "rename")
                and len(node.args) == 1
            ):
                violations.append(
                    Violation(
                        rule_name=self.rule_name,
                        path=rel_path,
                        lineno=node.lineno,
                        message=(
                            f"Direct atomic file operation 'Path.{func.attr}' forbidden in {rel_path}; "
                            f"must use {atomic_path}"
                        ),
                        severity=Severity.ERROR,
                    )
                )

        if not is_subp_ok:
            if (
                isinstance(func, ast.Attribute)
                and func.attr
                in ("Popen", "run", "call", "check_output", "check_call")
                and isinstance(func.value, ast.Name)
                and func.value.id == "subprocess"
            ):
                violations.append(
                    Violation(
                        rule_name=self.rule_name,
                        path=rel_path,
                        lineno=node.lineno,
                        message=(
                            f"Direct subprocess call 'subprocess.{func.attr}' forbidden in {rel_path}; "
                            f"restricted to {subp_dirs}"
                        ),
                        severity=Severity.ERROR,
                    )
                )
            elif (
                isinstance(func, ast.Attribute)
                and func.attr == "system"
                and isinstance(func.value, ast.Name)
                and func.value.id == "os"
            ):
                violations.append(
                    Violation(
                        rule_name=self.rule_name,
                        path=rel_path,
                        lineno=node.lineno,
                        message=(
                            f"Direct process execution call 'os.system' forbidden in {rel_path}; "
                            f"restricted to {subp_dirs}"
                        ),
                        severity=Severity.ERROR,
                    )
                )
        return violations

    def check(self, context: ProjectContext) -> list[Violation]:
        violations: list[Violation] = []
        atomic_allowed_path = "harness/foundation/atomic_io.py"
        subprocess_allowed_dirs = ("harness/cli/", "tests/")

        for mod_name, mod_ctx in context.modules.items():
            rel_path = mod_ctx.rel_path
            is_atomic_ok = rel_path == atomic_allowed_path
            is_subp_ok = any(rel_path.startswith(d) for d in subprocess_allowed_dirs)

            for node in ast.walk(mod_ctx.tree):
                if isinstance(node, ast.ImportFrom):
                    violations.extend(
                        self._check_import_from(
                            node,
                            rel_path,
                            is_atomic_ok,
                            is_subp_ok,
                            atomic_allowed_path,
                            subprocess_allowed_dirs,
                        )
                    )
                elif isinstance(node, ast.Call):
                    violations.extend(
                        self._check_call(
                            node,
                            rel_path,
                            is_atomic_ok,
                            is_subp_ok,
                            atomic_allowed_path,
                            subprocess_allowed_dirs,
                        )
                    )

        return violations
