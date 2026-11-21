"""Static architecture rule enforcing single entry points for atomic IO and subprocess primitives."""

import ast
from dataclasses import dataclass
import fnmatch

from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ProjectContext

_ATOMIC_OS_FUNCS: frozenset[str] = frozenset({"replace", "rename"})
_SUBPROCESS_FUNCS: frozenset[str] = frozenset(
    {"run", "Popen", "call", "check_output", "check_call"}
)
_PATH_CLASS_NAMES: frozenset[str] = frozenset(
    {
        "Path",
        "PurePath",
        "PurePosixPath",
        "PosixPath",
        "WindowsPath",
        "PureWindowsPath",
    }
)
_PATH_RETURNING_METHODS: frozenset[str] = frozenset(
    {
        "resolve",
        "absolute",
        "expanduser",
        "with_name",
        "with_stem",
        "with_suffix",
        "joinpath",
        "cwd",
        "home",
    }
)
_PATH_ITER_METHODS: frozenset[str] = frozenset({"iterdir", "glob", "rglob"})


@dataclass(frozen=True)
class _ModuleAliases:
    """Resolved module, class, and return-annotated function aliases for primitive checks."""

    os_mods: frozenset[str]
    subp_mods: frozenset[str]
    pathlib_mods: frozenset[str]
    path_classes: frozenset[str]
    path_funcs: frozenset[str] = frozenset()


def _strip_dot_slash(path: str) -> str:
    """Strip leading './' prefixes without corrupting dot-directory names like '.scripts/'."""
    while path.startswith("./"):
        path = path[2:]
    return path


def _matches_allowed_path(rel_path: str, patterns: tuple[str, ...]) -> bool:
    """Return True when rel_path matches any exact path, dir/ prefix, or glob."""
    norm = _strip_dot_slash(rel_path.replace("\\", "/"))
    for raw in patterns:
        pat = _strip_dot_slash(raw.replace("\\", "/").strip())
        if not pat:
            continue
        if pat.endswith("/"):
            if norm.startswith(pat) or norm == pat.rstrip("/"):
                return True
        elif norm == pat or fnmatch.fnmatch(norm, pat):
            return True
    return False


def _collect_module_aliases(tree: ast.AST) -> _ModuleAliases:
    """Collect import aliases, local Path shadowing, and -> Path functions."""
    os_mods, subp_mods, pathlib_mods = {"os"}, {"subprocess"}, {"pathlib"}
    path_classes: set[str] = set(_PATH_CLASS_NAMES)
    shadowed: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                if alias.name == "os":
                    os_mods.add(bound)
                elif alias.name == "subprocess":
                    subp_mods.add(bound)
                elif alias.name == "pathlib":
                    pathlib_mods.add(bound)
                elif bound in _PATH_CLASS_NAMES:
                    shadowed.add(bound)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for alias in node.names:
                bound = alias.asname or alias.name
                if mod == "pathlib" and alias.name in _PATH_CLASS_NAMES:
                    path_classes.add(bound)
                    shadowed.discard(bound)
                elif mod != "pathlib" and bound in _PATH_CLASS_NAMES:
                    shadowed.add(bound)
        elif isinstance(
            node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ) and node.name in _PATH_CLASS_NAMES:
            shadowed.add(node.name)

    base = _ModuleAliases(
        os_mods=frozenset(os_mods),
        subp_mods=frozenset(subp_mods),
        pathlib_mods=frozenset(pathlib_mods),
        path_classes=frozenset(path_classes - shadowed),
    )
    path_funcs = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and _is_path_annotation(node.returns, base)
    }
    return _ModuleAliases(
        os_mods=base.os_mods,
        subp_mods=base.subp_mods,
        pathlib_mods=base.pathlib_mods,
        path_classes=base.path_classes,
        path_funcs=frozenset(path_funcs),
    )


def _is_path_annotation(ann: ast.AST | None, aliases: _ModuleAliases) -> bool:
    """Return True when a type annotation refers to pathlib Path."""
    if ann is None:
        return False
    if isinstance(ann, ast.Name):
        return ann.id in aliases.path_classes
    if isinstance(ann, ast.Attribute):
        return (
            isinstance(ann.value, ast.Name)
            and ann.value.id in aliases.pathlib_mods
            and ann.attr in _PATH_CLASS_NAMES
        )
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        return _is_path_annotation(ann.left, aliases) or _is_path_annotation(
            ann.right, aliases
        )
    if isinstance(ann, ast.Subscript):
        return _is_path_annotation(ann.slice, aliases)
    if isinstance(ann, ast.Tuple):
        return any(_is_path_annotation(elt, aliases) for elt in ann.elts)
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        try:
            parsed = ast.parse(ann.value, mode="eval").body
        except SyntaxError:
            return ann.value in aliases.path_classes
        if isinstance(parsed, ast.Constant):
            return isinstance(parsed.value, str) and parsed.value in aliases.path_classes
        return _is_path_annotation(parsed, aliases)
    return False


def _is_path_expr(
    expr: ast.AST,
    path_vars: set[str],
    self_attrs: set[str],
    aliases: _ModuleAliases,
) -> bool:
    """Return True when expr can be statically confirmed as a pathlib Path object."""
    if isinstance(expr, ast.Name):
        return expr.id in path_vars
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
        return _is_path_expr(expr.left, path_vars, self_attrs, aliases) or _is_path_expr(
            expr.right, path_vars, self_attrs, aliases
        )
    if isinstance(expr, ast.Attribute):
        if expr.attr == "parent":
            return _is_path_expr(expr.value, path_vars, self_attrs, aliases)
        if isinstance(expr.value, ast.Name) and expr.value.id == "self":
            return expr.attr in self_attrs
    if isinstance(expr, ast.Call):
        func = expr.func
        if isinstance(func, ast.Name):
            return func.id in aliases.path_classes or func.id in aliases.path_funcs
        if isinstance(func, ast.Attribute):
            if (
                isinstance(func.value, ast.Name)
                and func.value.id in aliases.pathlib_mods
                and func.attr in _PATH_CLASS_NAMES
            ):
                return True
            if (
                isinstance(func.value, ast.Name)
                and func.value.id in ("self", "cls")
                and func.attr in aliases.path_funcs
            ):
                return True
            if func.attr in _PATH_RETURNING_METHODS:
                if (
                    isinstance(func.value, ast.Name)
                    and func.value.id in aliases.path_classes
                ):
                    return True
                return _is_path_expr(func.value, path_vars, self_attrs, aliases)
    return False


def _extract_target_names(target: ast.AST) -> list[str]:
    """Extract bound variable names from an assignment target."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        names: list[str] = []
        for elt in target.elts:
            names.extend(_extract_target_names(elt))
        return names
    return []


def _record_stmt_path_vars(
    stmt: ast.AST,
    path_vars: set[str],
    self_attrs: set[str],
    aliases: _ModuleAliases,
) -> None:
    """Update path_vars and self_attrs from assignments, annotations, and Path loops."""
    if isinstance(stmt, ast.AnnAssign):
        is_path = _is_path_annotation(stmt.annotation, aliases) or (
            stmt.value is not None
            and _is_path_expr(stmt.value, path_vars, self_attrs, aliases)
        )
        if isinstance(stmt.target, ast.Name):
            (path_vars.add if is_path else path_vars.discard)(stmt.target.id)
        elif (
            isinstance(stmt.target, ast.Attribute)
            and isinstance(stmt.target.value, ast.Name)
            and stmt.target.value.id == "self"
            and is_path
        ):
            self_attrs.add(stmt.target.attr)
    elif isinstance(stmt, ast.Assign):
        is_path = _is_path_expr(stmt.value, path_vars, self_attrs, aliases)
        for target in stmt.targets:
            for name in _extract_target_names(target):
                (path_vars.add if is_path else path_vars.discard)(name)
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
                and is_path
            ):
                self_attrs.add(target.attr)
    elif isinstance(stmt, (ast.For, ast.AsyncFor)):
        if (
            isinstance(stmt.iter, ast.Call)
            and isinstance(stmt.iter.func, ast.Attribute)
            and stmt.iter.func.attr in _PATH_ITER_METHODS
            and _is_path_expr(stmt.iter.func.value, path_vars, self_attrs, aliases)
        ):
            path_vars.update(_extract_target_names(stmt.target))


def _collect_class_self_attrs(
    cls_node: ast.ClassDef, inherited_vars: set[str], aliases: _ModuleAliases
) -> set[str]:
    """Pre-collect self.<attr> attributes bound to Path instances across a class."""
    self_attrs: set[str] = set()
    cls_vars = set(inherited_vars)
    for stmt in cls_node.body:
        _record_stmt_path_vars(stmt, cls_vars, self_attrs, aliases)
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn_vars = set(cls_vars)
            for arg in (*stmt.args.posonlyargs, *stmt.args.args, *stmt.args.kwonlyargs):
                if _is_path_annotation(arg.annotation, aliases):
                    fn_vars.add(arg.arg)
                else:
                    fn_vars.discard(arg.arg)
            for sub in ast.walk(stmt):
                if isinstance(sub, (ast.Assign, ast.AnnAssign)):
                    _record_stmt_path_vars(sub, fn_vars, self_attrs, aliases)
    return self_attrs


@dataclass(frozen=True)
class _ScanOptions:
    """Invariant scan parameters threaded through lexical scopes."""

    rel_path: str
    aliases: _ModuleAliases
    check_atomic: bool
    check_subp: bool
    atomic_allowed: tuple[str, ...]
    subp_allowed: tuple[str, ...]


def _pv(rel_path: str, lineno: int, message: str, symbol: str) -> Violation:
    """Construct a primitives_single_entry blocking violation."""
    return Violation(
        rule_name="primitives_single_entry",
        path=rel_path,
        lineno=lineno,
        message=message,
        severity=Severity.ERROR,
        symbol=symbol,
    )


def _check_import_from(node: ast.ImportFrom, opts: _ScanOptions) -> list[Violation]:
    """Check ImportFrom nodes for disallowed atomic IO or subprocess imports."""
    violations: list[Violation] = []
    if not node.module:
        return violations
    mod_root = node.module.split(".")[0]
    if opts.check_atomic and node.module == "os":
        for alias in node.names:
            if alias.name in _ATOMIC_OS_FUNCS:
                violations.append(
                    _pv(
                        opts.rel_path,
                        node.lineno,
                        f"Direct atomic file operation import 'from os import {alias.name}' forbidden in {opts.rel_path}; must use {opts.atomic_allowed}",
                        f"atomic:os.{alias.name}",
                    )
                )
    if opts.check_subp and mod_root == "subprocess":
        for alias in node.names:
            if alias.name in _SUBPROCESS_FUNCS:
                violations.append(
                    _pv(
                        opts.rel_path,
                        node.lineno,
                        f"Direct subprocess import 'from subprocess import {alias.name}' forbidden in {opts.rel_path}; restricted to {opts.subp_allowed}",
                        f"subprocess:subprocess.{alias.name}",
                    )
                )
    if opts.check_subp and node.module == "os":
        for alias in node.names:
            if alias.name == "system":
                violations.append(
                    _pv(
                        opts.rel_path,
                        node.lineno,
                        f"Direct process execution import 'from os import system' forbidden in {opts.rel_path}; restricted to {opts.subp_allowed}",
                        "subprocess:os.system",
                    )
                )
    return violations


def _is_single_target_path_rename(node: ast.Call) -> bool:
    """Return True when Call matches Path.replace(target) / Path.rename(target)."""
    return (len(node.args) == 1 and not node.keywords) or (
        len(node.args) == 0
        and len(node.keywords) == 1
        and node.keywords[0].arg == "target"
    )


def _check_call(
    node: ast.Call, path_vars: set[str], self_attrs: set[str], opts: _ScanOptions
) -> list[Violation]:
    """Check Call nodes for disallowed atomic IO, Path.replace/rename, or subprocess calls."""
    violations: list[Violation] = []
    func = node.func
    if not isinstance(func, ast.Attribute):
        return violations

    if opts.check_atomic and func.attr in _ATOMIC_OS_FUNCS:
        if isinstance(func.value, ast.Name) and func.value.id in opts.aliases.os_mods:
            violations.append(
                _pv(
                    opts.rel_path,
                    node.lineno,
                    f"Direct atomic file operation 'os.{func.attr}' forbidden in {opts.rel_path}; must use {opts.atomic_allowed}",
                    f"atomic:os.{func.attr}",
                )
            )
        elif _is_single_target_path_rename(node) and _is_path_expr(
            func.value, path_vars, self_attrs, opts.aliases
        ):
            violations.append(
                _pv(
                    opts.rel_path,
                    node.lineno,
                    f"Direct atomic file operation 'Path.{func.attr}' forbidden in {opts.rel_path}; must use {opts.atomic_allowed}",
                    f"atomic:Path.{func.attr}",
                )
            )

    if opts.check_subp and isinstance(func.value, ast.Name):
        if func.attr in _SUBPROCESS_FUNCS and func.value.id in opts.aliases.subp_mods:
            violations.append(
                _pv(
                    opts.rel_path,
                    node.lineno,
                    f"Direct subprocess call 'subprocess.{func.attr}' forbidden in {opts.rel_path}; restricted to {opts.subp_allowed}",
                    f"subprocess:subprocess.{func.attr}",
                )
            )
        elif func.attr == "system" and func.value.id in opts.aliases.os_mods:
            violations.append(
                _pv(
                    opts.rel_path,
                    node.lineno,
                    f"Direct process execution call 'os.system' forbidden in {opts.rel_path}; restricted to {opts.subp_allowed}",
                    "subprocess:os.system",
                )
            )

    return violations


def _scan_expr_nodes(
    nodes: list[ast.AST], local_vars: set[str], self_attrs: set[str], opts: _ScanOptions
) -> list[Violation]:
    """Scan expression/import AST nodes without crossing into nested statement blocks."""
    violations: list[Violation] = []
    for root in nodes:
        for node in ast.walk(root):
            if isinstance(node, ast.ImportFrom):
                violations.extend(_check_import_from(node, opts))
            elif isinstance(node, ast.Call):
                violations.extend(_check_call(node, local_vars, self_attrs, opts))
    return violations


def _iter_sub_blocks(stmt: ast.stmt) -> list[list[ast.stmt]]:
    """Return nested statement block lists owned by compound control-flow statements."""
    blocks: list[list[ast.stmt]] = []
    for attr in ("body", "orelse", "finalbody"):
        sub = getattr(stmt, attr, None)
        if isinstance(sub, list) and sub:
            blocks.append(sub)
    for handler in getattr(stmt, "handlers", ()):
        if getattr(handler, "body", None):
            blocks.append(handler.body)
    for case in getattr(stmt, "cases", ()):
        if getattr(case, "body", None):
            blocks.append(case.body)
    return blocks


def _non_block_children(stmt: ast.stmt) -> list[ast.AST]:
    """Return direct child AST nodes of stmt excluding nested statement blocks."""
    children: list[ast.AST] = []
    for field_name, value in ast.iter_fields(stmt):
        if field_name in ("body", "orelse", "finalbody", "handlers", "cases"):
            continue
        if isinstance(value, ast.AST):
            children.append(value)
        elif isinstance(value, list):
            children.extend(item for item in value if isinstance(item, ast.AST))
    return children


def _scan_def_node(
    stmt: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
    local_vars: set[str],
    self_attrs: set[str],
    opts: _ScanOptions,
) -> list[Violation]:
    """Scan a function or class definition header and body with scoped Path bindings."""
    if isinstance(stmt, ast.ClassDef):
        header_nodes: list[ast.AST] = [*stmt.decorator_list, *stmt.bases, *stmt.keywords]
        body_vars = set(local_vars)
        body_self_attrs = self_attrs | _collect_class_self_attrs(
            stmt, local_vars, opts.aliases
        )
    else:
        header_nodes = [
            *stmt.decorator_list,
            *(d for d in stmt.args.defaults if d is not None),
            *(d for d in stmt.args.kw_defaults if d is not None),
        ]
        body_vars = set(local_vars)
        for arg in (*stmt.args.posonlyargs, *stmt.args.args, *stmt.args.kwonlyargs):
            if _is_path_annotation(arg.annotation, opts.aliases):
                body_vars.add(arg.arg)
            else:
                body_vars.discard(arg.arg)
        body_self_attrs = set(self_attrs)

    violations = _scan_expr_nodes(header_nodes, local_vars, self_attrs, opts)
    violations.extend(_scan_scope(stmt.body, body_vars, body_self_attrs, opts))
    return violations


def _scan_scope(
    stmts: list[ast.stmt],
    inherited_path_vars: set[str],
    self_attrs: set[str],
    opts: _ScanOptions,
) -> list[Violation]:
    """Scan a lexical scope while tracking confirmed pathlib Path variable bindings."""
    violations: list[Violation] = []
    local_vars = set(inherited_path_vars)
    local_self = set(self_attrs)

    for stmt in stmts:
        _record_stmt_path_vars(stmt, local_vars, local_self, opts.aliases)
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            violations.extend(_scan_def_node(stmt, local_vars, local_self, opts))
            continue

        nodes_to_scan = (
            [stmt] if isinstance(stmt, ast.ImportFrom) else _non_block_children(stmt)
        )
        violations.extend(_scan_expr_nodes(nodes_to_scan, local_vars, local_self, opts))
        for sub_block in _iter_sub_blocks(stmt):
            violations.extend(_scan_scope(sub_block, local_vars, local_self, opts))
    return violations


class PrimitivesRule(ArchitectureRule):
    """Restricts atomic IO and OS subprocess operations to configured entry points."""

    @property
    def rule_name(self) -> str:
        return "primitives_single_entry"

    def check(self, context: ProjectContext) -> list[Violation]:
        """Inspect production modules when primitive allowlists are configured."""
        atomic_allowed = context.config.atomic_io_allowed_paths
        subp_allowed = context.config.subprocess_allowed_paths
        if not atomic_allowed and not subp_allowed:
            return []

        violations: list[Violation] = []
        for mod_ctx in context.modules.values():
            if mod_ctx.is_test:
                continue
            rel_path = mod_ctx.rel_path
            check_atomic = bool(atomic_allowed) and not _matches_allowed_path(
                rel_path, atomic_allowed
            )
            check_subp = bool(subp_allowed) and not _matches_allowed_path(
                rel_path, subp_allowed
            )
            if not check_atomic and not check_subp:
                continue

            opts = _ScanOptions(
                rel_path=rel_path,
                aliases=_collect_module_aliases(mod_ctx.tree),
                check_atomic=check_atomic,
                check_subp=check_subp,
                atomic_allowed=atomic_allowed,
                subp_allowed=subp_allowed,
            )
            violations.extend(_scan_scope(mod_ctx.tree.body, set(), set(), opts))

        return sorted(violations, key=lambda v: (v.path, v.lineno, v.rule_name))
