"""Static architecture rule enforcing single entry points for atomic IO and subprocess primitives."""

import ast
from dataclasses import dataclass, replace
import fnmatch

from harness.foundation.types import Severity, Violation
from harness.rules.engine import ArchitectureRule, ProjectContext

_ATOMIC_OS_FUNCS: frozenset[str] = frozenset({"replace", "rename"})
_SUBPROCESS_FUNCS: frozenset[str] = frozenset({"run", "Popen", "call", "check_output", "check_call"})
_PATH_CLASS_NAMES: frozenset[str] = frozenset(
    {"Path", "PurePath", "PurePosixPath", "PosixPath", "WindowsPath", "PureWindowsPath"}
)
_PATH_RETURNING_METHODS: frozenset[str] = frozenset(
    {"resolve", "absolute", "expanduser", "with_name", "with_stem", "with_suffix", "joinpath", "cwd", "home", "rename", "replace"}
)
_PATH_ITER_METHODS: frozenset[str] = frozenset({"iterdir", "glob", "rglob"})
_DEF_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_TRY_NODES = (ast.Try, getattr(ast, "TryStar", ast.Try))
_MATCH_NODE = getattr(ast, "Match", None)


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


def _is_path_class_ref(expr: ast.AST, aliases: _ModuleAliases) -> bool:
    """Return True when expr directly refers to a pathlib Path class."""
    if isinstance(expr, ast.Name):
        return expr.id in aliases.path_classes
    return (
        isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name)
        and expr.value.id in aliases.pathlib_mods and expr.attr in _PATH_CLASS_NAMES
    )


def _apply_alias_stmt(stmt: ast.stmt, aliases: _ModuleAliases) -> _ModuleAliases:
    """Update lexical module/class aliases for imports, definitions, or shadowing rebinds."""
    os_mods, subp_mods = set(aliases.os_mods), set(aliases.subp_mods)
    pathlib_mods, path_classes, path_funcs = set(aliases.pathlib_mods), set(aliases.path_classes), set(aliases.path_funcs)

    def discard_name(name: str) -> None:
        for bucket in (os_mods, subp_mods, pathlib_mods, path_classes, path_funcs):
            bucket.discard(name)

    if isinstance(stmt, ast.Import):
        for alias in stmt.names:
            bound = alias.asname or alias.name.split(".")[0]
            discard_name(bound)
            if alias.name == "os":
                os_mods.add(bound)
            elif alias.name == "subprocess":
                subp_mods.add(bound)
            elif alias.name == "pathlib":
                pathlib_mods.add(bound)
    elif isinstance(stmt, ast.ImportFrom):
        mod = stmt.module or ""
        for alias in stmt.names:
            bound = alias.asname or alias.name
            discard_name(bound)
            if stmt.level == 0 and mod == "pathlib" and alias.name in _PATH_CLASS_NAMES:
                path_classes.add(bound)
    elif isinstance(stmt, _DEF_NODES):
        for bucket in (os_mods, subp_mods, pathlib_mods, path_classes):
            bucket.discard(stmt.name)
        if isinstance(stmt, ast.ClassDef) or not _is_path_annotation(stmt.returns, aliases):
            path_funcs.discard(stmt.name)
    elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
        targets = [stmt.target] if isinstance(stmt, ast.AnnAssign) else stmt.targets
        is_cls = stmt.value is not None and _is_path_class_ref(stmt.value, aliases)
        for target in targets:
            for name in _extract_target_names(target):
                discard_name(name)
                if is_cls:
                    path_classes.add(name)

    return _ModuleAliases(
        frozenset(os_mods), frozenset(subp_mods), frozenset(pathlib_mods),
        frozenset(path_classes), frozenset(path_funcs),
    )


def _collect_module_aliases(tree: ast.Module) -> _ModuleAliases:
    """Collect top-level import aliases and -> Path functions without leaking inner shadows."""
    aliases = _ModuleAliases(frozenset({"os"}), frozenset({"subprocess"}), frozenset({"pathlib"}), _PATH_CLASS_NAMES)

    def walk_top(stmts: list[ast.stmt]) -> None:
        nonlocal aliases
        for stmt in stmts:
            if isinstance(stmt, (ast.Import, ast.ImportFrom, ast.ClassDef)):
                aliases = _apply_alias_stmt(stmt, aliases)
            elif not isinstance(stmt, _DEF_NODES):
                for sub in _iter_sub_blocks(stmt):
                    walk_top(sub)

    walk_top(tree.body)
    path_funcs: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_path_annotation(stmt.returns, aliases):
            path_funcs.add(stmt.name)
        elif isinstance(stmt, ast.ClassDef):
            for member in stmt.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_path_annotation(member.returns, aliases):
                    path_funcs.add(member.name)
    return replace(aliases, path_funcs=frozenset(path_funcs))


def _annotation_wrapper_name(value: ast.AST) -> str:
    """Extract typing wrapper name when Subscript.value is a supported wrapper."""
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name) and value.value.id in ("typing", "typing_extensions"):
        return value.attr
    return ""


def _is_path_annotation(ann: ast.AST | None, aliases: _ModuleAliases) -> bool:
    """Return True when a type annotation refers to pathlib Path."""
    if ann is None:
        return False
    if isinstance(ann, ast.Name):
        return ann.id in aliases.path_classes
    if isinstance(ann, ast.Attribute):
        return isinstance(ann.value, ast.Name) and ann.value.id in aliases.pathlib_mods and ann.attr in _PATH_CLASS_NAMES
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        return _is_path_annotation(ann.left, aliases) or _is_path_annotation(ann.right, aliases)
    if isinstance(ann, ast.Subscript):
        wrapper = _annotation_wrapper_name(ann.value)
        if wrapper in ("Optional", "Final", "ClassVar"):
            return _is_path_annotation(ann.slice, aliases)
        if wrapper == "Union":
            elts = ann.slice.elts if isinstance(ann.slice, ast.Tuple) else (ann.slice,)
            return any(_is_path_annotation(elt, aliases) for elt in elts)
        if wrapper == "Annotated":
            first = ann.slice.elts[0] if isinstance(ann.slice, ast.Tuple) and ann.slice.elts else ann.slice
            return _is_path_annotation(first, aliases)
        return False
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        try:
            parsed = ast.parse(ann.value, mode="eval").body
        except SyntaxError:
            return ann.value in aliases.path_classes
        if isinstance(parsed, ast.Constant):
            return isinstance(parsed.value, str) and parsed.value in aliases.path_classes
        return _is_path_annotation(parsed, aliases)
    return False


def _is_path_expr(expr: ast.AST, path_vars: set[str], self_attrs: set[str], aliases: _ModuleAliases) -> bool:
    """Return True when expr can be statically confirmed as a pathlib Path object."""
    if isinstance(expr, ast.Name):
        return expr.id in path_vars
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
        return _is_path_expr(expr.left, path_vars, self_attrs, aliases) or _is_path_expr(expr.right, path_vars, self_attrs, aliases)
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
            if isinstance(func.value, ast.Name) and func.value.id in aliases.pathlib_mods and func.attr in _PATH_CLASS_NAMES:
                return True
            if isinstance(func.value, ast.Name) and func.value.id in ("self", "cls") and func.attr in aliases.path_funcs:
                return True
            if func.attr in _PATH_RETURNING_METHODS:
                if _is_path_class_ref(func.value, aliases):
                    return True
                return _is_path_expr(func.value, path_vars, self_attrs, aliases)
    return False


def _extract_target_names(target: ast.AST) -> list[str]:
    """Extract bound variable names from an assignment target."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [n for elt in target.elts for n in _extract_target_names(elt)]
    return []


def _record_stmt_path_vars(
    stmt: ast.AST, path_vars: set[str], self_attrs: set[str], aliases: _ModuleAliases
) -> None:
    """Update path_vars and self_attrs from assignments and annotations."""
    if isinstance(stmt, ast.AnnAssign):
        is_path = _is_path_annotation(stmt.annotation, aliases) or (
            stmt.value is not None and _is_path_expr(stmt.value, path_vars, self_attrs, aliases)
        )
        if isinstance(stmt.target, ast.Name):
            (path_vars.add if is_path else path_vars.discard)(stmt.target.id)
        elif isinstance(stmt.target, ast.Attribute) and isinstance(stmt.target.value, ast.Name) and stmt.target.value.id == "self" and is_path:
            self_attrs.add(stmt.target.attr)
    elif isinstance(stmt, ast.Assign):
        is_path = _is_path_expr(stmt.value, path_vars, self_attrs, aliases)
        for target in stmt.targets:
            for name in _extract_target_names(target):
                (path_vars.add if is_path else path_vars.discard)(name)
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self" and is_path:
                self_attrs.add(target.attr)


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
                (fn_vars.add if _is_path_annotation(arg.annotation, aliases) else fn_vars.discard)(arg.arg)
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
    """Check absolute ImportFrom nodes for disallowed atomic IO or subprocess imports."""
    violations: list[Violation] = []
    if node.level != 0 or not node.module:
        return violations
    mod_root = node.module.split(".")[0]
    if opts.check_atomic and node.module == "os":
        for alias in node.names:
            if alias.name in _ATOMIC_OS_FUNCS:
                violations.append(_pv(opts.rel_path, node.lineno, f"Direct atomic file operation import 'from os import {alias.name}' forbidden in {opts.rel_path}; must use {opts.atomic_allowed}", f"atomic:os.{alias.name}"))
    if opts.check_subp and mod_root == "subprocess":
        for alias in node.names:
            if alias.name in _SUBPROCESS_FUNCS:
                violations.append(_pv(opts.rel_path, node.lineno, f"Direct subprocess import 'from subprocess import {alias.name}' forbidden in {opts.rel_path}; restricted to {opts.subp_allowed}", f"subprocess:subprocess.{alias.name}"))
    if opts.check_subp and node.module == "os":
        for alias in node.names:
            if alias.name == "system":
                violations.append(_pv(opts.rel_path, node.lineno, f"Direct process execution import 'from os import system' forbidden in {opts.rel_path}; restricted to {opts.subp_allowed}", "subprocess:os.system"))
    return violations


def _is_single_target_path_rename(node: ast.Call) -> bool:
    """Return True when Call matches Path(src).replace(target) / rename(target)."""
    return (len(node.args) == 1 and not node.keywords) or (
        len(node.args) == 0 and len(node.keywords) == 1 and node.keywords[0].arg == "target"
    )


def _is_two_arg_class_path_rename(node: ast.Call) -> bool:
    """Return True when Call matches Path.replace(src, target) / Path.rename(src, target)."""
    if len(node.args) == 2 and not node.keywords:
        return True
    if len(node.args) == 1 and len(node.keywords) == 1 and node.keywords[0].arg == "target":
        return True
    return len(node.args) == 0 and len(node.keywords) == 2 and {kw.arg for kw in node.keywords} == {"self", "target"}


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
            violations.append(_pv(opts.rel_path, node.lineno, f"Direct atomic file operation 'os.{func.attr}' forbidden in {opts.rel_path}; must use {opts.atomic_allowed}", f"atomic:os.{func.attr}"))
        elif (_is_single_target_path_rename(node) and _is_path_expr(func.value, path_vars, self_attrs, opts.aliases)) or (
            _is_two_arg_class_path_rename(node) and _is_path_class_ref(func.value, opts.aliases)
        ):
            violations.append(_pv(opts.rel_path, node.lineno, f"Direct atomic file operation 'Path.{func.attr}' forbidden in {opts.rel_path}; must use {opts.atomic_allowed}", f"atomic:Path.{func.attr}"))
    if opts.check_subp and isinstance(func.value, ast.Name):
        if func.attr in _SUBPROCESS_FUNCS and func.value.id in opts.aliases.subp_mods:
            violations.append(_pv(opts.rel_path, node.lineno, f"Direct subprocess call 'subprocess.{func.attr}' forbidden in {opts.rel_path}; restricted to {opts.subp_allowed}", f"subprocess:subprocess.{func.attr}"))
        elif func.attr == "system" and func.value.id in opts.aliases.os_mods:
            violations.append(_pv(opts.rel_path, node.lineno, f"Direct process execution call 'os.system' forbidden in {opts.rel_path}; restricted to {opts.subp_allowed}", "subprocess:os.system"))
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
    blocks = [getattr(stmt, attr) for attr in ("body", "orelse", "finalbody") if isinstance(getattr(stmt, attr, None), list) and getattr(stmt, attr)]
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
    for handler in getattr(stmt, "handlers", ()):
        if isinstance(getattr(handler, "type", None), ast.AST):
            children.append(handler.type)
    for case in getattr(stmt, "cases", ()):
        if isinstance(getattr(case, "guard", None), ast.AST):
            children.append(case.guard)
    return children


def _shadow_params(stmt: ast.FunctionDef | ast.AsyncFunctionDef, aliases: _ModuleAliases) -> _ModuleAliases:
    """Remove shadowed parameter names from lexical module/class aliases."""
    params = [a.arg for a in (*stmt.args.posonlyargs, *stmt.args.args, *stmt.args.kwonlyargs)]
    if stmt.args.vararg:
        params.append(stmt.args.vararg.arg)
    if stmt.args.kwarg:
        params.append(stmt.args.kwarg.arg)
    if not params:
        return aliases
    pset = set(params)
    return _ModuleAliases(
        aliases.os_mods - pset, aliases.subp_mods - pset, aliases.pathlib_mods - pset,
        aliases.path_classes - pset, aliases.path_funcs - pset,
    )


def _scan_def_node(
    stmt: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
    local_vars: set[str], self_attrs: set[str], opts: _ScanOptions,
) -> list[Violation]:
    """Scan a function or class definition header and body with isolated lexical scopes."""
    if isinstance(stmt, ast.ClassDef):
        header_nodes: list[ast.AST] = [*stmt.decorator_list, *stmt.bases, *stmt.keywords]
        body_vars = set(local_vars)
        body_self = self_attrs | _collect_class_self_attrs(stmt, local_vars, opts.aliases)
        body_opts = opts
    else:
        header_nodes = [*stmt.decorator_list, *(d for d in stmt.args.defaults if d is not None), *(d for d in stmt.args.kw_defaults if d is not None)]
        body_vars = set(local_vars)
        for arg in (*stmt.args.posonlyargs, *stmt.args.args, *stmt.args.kwonlyargs):
            (body_vars.add if _is_path_annotation(arg.annotation, opts.aliases) else body_vars.discard)(arg.arg)
        if stmt.args.vararg:
            body_vars.discard(stmt.args.vararg.arg)
        if stmt.args.kwarg:
            body_vars.discard(stmt.args.kwarg.arg)
        body_self, body_opts = set(self_attrs), replace(opts, aliases=_shadow_params(stmt, opts.aliases))
    violations = _scan_expr_nodes(header_nodes, local_vars, self_attrs, opts)
    violations.extend(_scan_scope(stmt.body, body_vars, body_self, body_opts)[0])
    return violations


def _scan_loop_stmt(
    stmt: ast.For | ast.AsyncFor | ast.While, local_vars: set[str], local_self: set[str], opts: _ScanOptions
) -> tuple[list[Violation], set[str], set[str]]:
    """Scan for/while loop statements with May-Union Path binding propagation."""
    body_vars = set(local_vars)
    if isinstance(stmt, (ast.For, ast.AsyncFor)):
        is_path_iter = (
            isinstance(stmt.iter, ast.Call) and isinstance(stmt.iter.func, ast.Attribute)
            and stmt.iter.func.attr in _PATH_ITER_METHODS
            and _is_path_expr(stmt.iter.func.value, local_vars, local_self, opts.aliases)
        )
        for name in _extract_target_names(stmt.target):
            (body_vars.add if is_path_iter else body_vars.discard)(name)
    violations, body_out, body_self = _scan_scope(stmt.body, body_vars, set(local_self), opts)
    merged_vars, merged_self = local_vars | body_out, local_self | body_self
    if stmt.orelse:
        v_else, else_vars, else_self = _scan_scope(stmt.orelse, set(merged_vars), set(merged_self), opts)
        violations.extend(v_else)
        merged_vars |= else_vars
        merged_self |= else_self
    return violations, merged_vars, merged_self


def _scan_try_stmt(
    stmt: ast.Try, local_vars: set[str], local_self: set[str], opts: _ScanOptions
) -> tuple[list[Violation], set[str], set[str]]:
    """Scan try/except/else/finally statements with May-Union and sequential finally."""
    violations, try_vars, try_self = _scan_scope(stmt.body, set(local_vars), set(local_self), opts)
    reachable_vars, reachable_self = local_vars | try_vars, local_self | try_self
    for handler in stmt.handlers:
        if handler.type is not None:
            violations.extend(_scan_expr_nodes([handler.type], reachable_vars, reachable_self, opts))
    if stmt.orelse:
        v_else, normal_vars, normal_self = _scan_scope(stmt.orelse, set(try_vars), set(try_self), opts)
        violations.extend(v_else)
    else:
        normal_vars, normal_self = try_vars, try_self

    if stmt.handlers:
        out_vars, out_self = set(normal_vars), set(normal_self)
        for handler in stmt.handlers:
            h_vars = set(reachable_vars)
            if handler.name:
                h_vars.discard(handler.name)
            vh, hv, hs = _scan_scope(handler.body, h_vars, set(reachable_self), opts)
            violations.extend(vh)
            out_vars |= hv
            out_self |= hs
    else:
        out_vars, out_self = reachable_vars, reachable_self

    if stmt.finalbody:
        vf, final_vars, final_self = _scan_scope(stmt.finalbody, out_vars, out_self, opts)
        violations.extend(vf)
        return violations, final_vars, final_self
    return violations, out_vars, out_self


def _scan_match_stmt(
    stmt: ast.AST, local_vars: set[str], local_self: set[str], opts: _ScanOptions
) -> tuple[list[Violation], set[str], set[str]]:
    """Scan match/case statements with May-Union across branches."""
    violations: list[Violation] = []
    union_vars: set[str] = set()
    union_self: set[str] = set()
    has_catchall = False
    for case in getattr(stmt, "cases", ()):
        if isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None and case.guard is None:
            has_catchall = True
        vc, cv, cs = _scan_scope(case.body, set(local_vars), set(local_self), opts)
        violations.extend(vc)
        union_vars |= cv
        union_self |= cs
    if has_catchall:
        return violations, union_vars, union_self
    return violations, local_vars | union_vars, local_self | union_self


def _scan_compound_stmt(
    stmt: ast.stmt, local_vars: set[str], local_self: set[str], opts: _ScanOptions
) -> tuple[list[Violation], set[str], set[str]]:
    """Dispatch compound control-flow statements to flow-aware Path binding scanners."""
    if isinstance(stmt, _TRY_NODES):
        return _scan_try_stmt(stmt, local_vars, local_self, opts)
    violations = _scan_expr_nodes(_non_block_children(stmt), local_vars, local_self, opts)
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        body_vars = set(local_vars)
        for item in stmt.items:
            if item.optional_vars is not None:
                for name in _extract_target_names(item.optional_vars):
                    body_vars.discard(name)
        v_body, after_vars, after_self = _scan_scope(stmt.body, body_vars, set(local_self), opts)
        return violations + v_body, after_vars, after_self
    if isinstance(stmt, ast.If):
        v_then, then_vars, then_self = _scan_scope(stmt.body, set(local_vars), set(local_self), opts)
        violations.extend(v_then)
        if stmt.orelse:
            v_else, else_vars, else_self = _scan_scope(stmt.orelse, set(local_vars), set(local_self), opts)
            violations.extend(v_else)
            return violations, then_vars | else_vars, then_self | else_self
        return violations, local_vars | then_vars, local_self | then_self
    if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
        v_loop, out_vars, out_self = _scan_loop_stmt(stmt, local_vars, local_self, opts)
        return violations + v_loop, out_vars, out_self
    if _MATCH_NODE is not None and isinstance(stmt, _MATCH_NODE):
        v_match, out_vars, out_self = _scan_match_stmt(stmt, local_vars, local_self, opts)
        return violations + v_match, out_vars, out_self
    for sub_block in _iter_sub_blocks(stmt):
        violations.extend(_scan_scope(sub_block, set(local_vars), set(local_self), opts)[0])
    return violations, local_vars, local_self


def _scan_scope(
    stmts: list[ast.stmt], inherited_path_vars: set[str], self_attrs: set[str], opts: _ScanOptions
) -> tuple[list[Violation], set[str], set[str]]:
    """Scan a lexical scope while tracking confirmed pathlib Path variable bindings."""
    violations: list[Violation] = []
    local_vars, local_self, cur_opts = set(inherited_path_vars), set(self_attrs), opts

    for stmt in stmts:
        if isinstance(stmt, _DEF_NODES):
            violations.extend(_scan_def_node(stmt, local_vars, local_self, cur_opts))
            cur_opts = replace(cur_opts, aliases=_apply_alias_stmt(stmt, cur_opts.aliases))
            local_vars.discard(stmt.name)
            continue
        if _iter_sub_blocks(stmt):
            sub_v, local_vars, local_self = _scan_compound_stmt(stmt, local_vars, local_self, cur_opts)
            violations.extend(sub_v)
            continue
        nodes_to_scan = [stmt] if isinstance(stmt, ast.ImportFrom) else _non_block_children(stmt)
        violations.extend(_scan_expr_nodes(nodes_to_scan, local_vars, local_self, cur_opts))
        cur_opts = replace(cur_opts, aliases=_apply_alias_stmt(stmt, cur_opts.aliases))
        _record_stmt_path_vars(stmt, local_vars, local_self, cur_opts.aliases)

    return violations, local_vars, local_self


class PrimitivesRule(ArchitectureRule):
    """Restricts atomic IO and OS subprocess operations to configured entry points."""

    @property
    def rule_name(self) -> str:
        return "primitives_single_entry"

    def check(self, context: ProjectContext) -> list[Violation]:
        """Inspect production modules when primitive allowlists are configured."""
        atomic_allowed, subp_allowed = context.config.atomic_io_allowed_paths, context.config.subprocess_allowed_paths
        if not atomic_allowed and not subp_allowed:
            return []
        violations: list[Violation] = []
        for mod_ctx in context.modules.values():
            if mod_ctx.is_test:
                continue
            rel_path = mod_ctx.rel_path
            check_atomic = bool(atomic_allowed) and not _matches_allowed_path(rel_path, atomic_allowed)
            check_subp = bool(subp_allowed) and not _matches_allowed_path(rel_path, subp_allowed)
            if not check_atomic and not check_subp:
                continue
            opts = _ScanOptions(
                rel_path=rel_path, aliases=_collect_module_aliases(mod_ctx.tree),
                check_atomic=check_atomic, check_subp=check_subp,
                atomic_allowed=atomic_allowed, subp_allowed=subp_allowed,
            )
            violations.extend(_scan_scope(mod_ctx.tree.body, set(), set(), opts)[0])
        return sorted(violations, key=lambda v: (v.path, v.lineno, v.rule_name))
