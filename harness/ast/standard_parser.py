"""Standard library implementation of AST and token parsing without external dependencies."""

import ast
from dataclasses import replace
import io
import logging
from pathlib import Path
import re
import tokenize
from typing import Any

from harness.ast.parser_base import BaseAstParser, DefinitionInfo, ImportInfo
from harness.foundation.types import AstParseResult, Severity, TokenInfo, Violation

logger = logging.getLogger(__name__)


class StandardAstParser(BaseAstParser):
    """Zero-dependency parser using Python standard library ast and tokenize."""

    def parse_source(
        self,
        code: str,
        filename: str = "<string>",
        rel_path: str = "",
    ) -> AstParseResult:
        """Parse code string into AstParseResult with error tolerance."""
        lines = self.count_physical_lines(code)
        parts = rel_path.split("/") if rel_path else [filename]
        is_pkg = parts[-1] == "__init__.py" or parts[-1] == "__init__"
        module_name = ".".join(parts[:-1] if is_pkg and len(parts) > 1 else parts)
        if module_name.endswith(".py"):
            module_name = module_name[:-3]

        try:
            tree = ast.parse(code, filename=filename)
            return AstParseResult(
                rel_path=rel_path or filename,
                module_name=module_name,
                is_pkg=is_pkg,
                lines=lines,
                raw_code=code,
                syntax_valid=True,
                error_message=None,
                tree=tree,
            )
        except SyntaxError as exc:
            return AstParseResult(
                rel_path=rel_path or filename,
                module_name=module_name,
                is_pkg=is_pkg,
                lines=lines,
                raw_code=code,
                syntax_valid=False,
                error_message=f"{exc.msg} at line {exc.lineno}",
                tree=None,
            )

    def parse_file(self, path: Path | str) -> AstParseResult:
        """Read and parse a file from disk."""
        p = Path(path)
        rel, mod, is_pkg = self.resolve_module_info(p)
        try:
            code = p.read_text(encoding="utf-8-sig")
        except Exception as exc:
            return AstParseResult(
                rel_path=rel,
                module_name=mod,
                is_pkg=is_pkg,
                lines=0,
                raw_code="",
                syntax_valid=False,
                error_message=f"File read failure: {exc}",
                tree=None,
            )
        return self.parse_source(code, filename=str(p), rel_path=rel)

    def get_tokens_from_source(self, code: str) -> list[TokenInfo]:
        """Generate TokenInfo stream from source string."""
        tokens: list[TokenInfo] = []
        try:
            reader = io.StringIO(code).readline
            for tok in tokenize.generate_tokens(reader):
                tokens.append(
                    TokenInfo(
                        type=tok.type,
                        string=tok.string,
                        start=tok.start,
                        end=tok.end,
                        line=tok.line,
                    )
                )
        except tokenize.TokenError as exc:
            logger.warning("Tokenize error encountered: %s", exc)
        return tokens

    def get_tokens(self, path: Path | str) -> list[TokenInfo]:
        """Generate TokenInfo stream from file on disk."""
        p = Path(path)
        try:
            code = p.read_text(encoding="utf-8-sig")
            return self.get_tokens_from_source(code)
        except Exception as exc:
            logger.warning("Failed to tokenize %s: %s", p, exc)
            return []

    def is_available(self) -> bool:
        """Return True because standard ast is always available in standard Python runtime."""
        return True

    def detect_anti_cheating(self, path: Path | str) -> list[Violation]:
        """Detect compression cheating constructs in a file on disk."""
        p = Path(path)
        try:
            code = p.read_text(encoding="utf-8-sig")
            return self.detect_anti_cheating_source(code, rel_path=p.as_posix())
        except Exception as exc:
            return [
                Violation(
                    rule_name="anti_cheat_compression",
                    path=p.as_posix(),
                    lineno=1,
                    message=f"Failed to read file for anti-cheat verification: {exc}",
                    severity=Severity.ERROR,
                )
            ]

    @staticmethod
    def _check_semicolon_tokens(
        tokens: list[TokenInfo], rel_path: str
    ) -> list[Violation]:
        """Detect semicolon chaining in lexical tokens."""
        violations: list[Violation] = []
        semi_lines: set[int] = set()
        for tok in tokens:
            if tok.type == tokenize.OP and tok.string == ";":
                semi_lines.add(tok.start[0])

        for lineno in sorted(semi_lines):
            violations.append(
                Violation(
                    rule_name="anti_cheat_compression.semicolon_chaining",
                    path=rel_path,
                    lineno=lineno,
                    message=(
                        f"Compression cheating: semicolon chaining detected on line {lineno}. "
                        "Separate statements onto individual lines."
                    ),
                    severity=Severity.ERROR,
                    symbol="semicolon_chaining",
                )
            )
        return violations

    @staticmethod
    def _check_nested_ternaries_ast(tree: ast.AST, rel_path: str) -> list[Violation]:
        """Detect nested ternary expressions in AST."""
        violations: list[Violation] = []
        seen_child_ternaries: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.IfExp):
                for child in ast.walk(node):
                    if isinstance(child, ast.IfExp) and child is not node:
                        seen_child_ternaries.add(id(child))

        for node in ast.walk(tree):
            if isinstance(node, ast.IfExp) and id(node) not in seen_child_ternaries:
                sub_ifs = [
                    n
                    for n in ast.walk(node)
                    if isinstance(n, ast.IfExp) and n is not node
                ]
                if sub_ifs:
                    depth = len(sub_ifs) + 1
                    violations.append(
                        Violation(
                            rule_name="anti_cheat_compression.nested_ternary",
                            path=rel_path,
                            lineno=node.lineno,
                            message=(
                                f"Compression cheating: nested ternary expression (depth {depth}) "
                                f"on line {node.lineno}. Refactor into explicit if-else statements."
                            ),
                            severity=Severity.ERROR,
                            symbol="nested_ternary",
                        )
                    )
        return violations

    @staticmethod
    def _is_empty_single_line_stub(node: ast.AST) -> bool:
        """Return True for single-line class/def stubs whose body is only pass or Ellipsis."""
        if not isinstance(
            node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            return False
        if len(node.body) != 1:
            return False
        stmt = node.body[0]
        if isinstance(stmt, ast.Pass):
            return True
        return (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and stmt.value.value is Ellipsis
        )

    @classmethod
    def _check_compound_node(
        cls,
        node: ast.AST,
        compound_types: tuple[type, ...],
        match_type: Any,
        match_case_type: Any,
        rel_path: str,
    ) -> list[Violation]:
        """Detect single-line body in compound statement, case, or except handler."""
        violations: list[Violation] = []
        if isinstance(node, compound_types) and hasattr(node, "body") and node.body:
            if node.body[0].lineno == node.lineno and not cls._is_empty_single_line_stub(
                node
            ):
                violations.append(
                    Violation(
                        rule_name="anti_cheat_compression.single_line_compound",
                        path=rel_path,
                        lineno=node.lineno,
                        message=(
                            f"Compression cheating: single-line compound '{type(node).__name__}' "
                            f"statement on line {node.lineno}."
                        ),
                        severity=Severity.ERROR,
                        symbol="single_line_compound",
                    )
                )
        elif (
            match_case_type
            and isinstance(node, match_case_type)
            and node.body
            and hasattr(node, "pattern")
            and hasattr(node.pattern, "lineno")
            and node.body[0].lineno == node.pattern.lineno
        ):
            violations.append(
                Violation(
                    rule_name="anti_cheat_compression.single_line_compound",
                    path=rel_path,
                    lineno=node.pattern.lineno,
                    message=(
                        f"Compression cheating: single-line 'case' block on line {node.pattern.lineno}."
                    ),
                    severity=Severity.ERROR,
                    symbol="single_line_compound",
                )
            )
        elif (
            match_type
            and isinstance(node, match_type)
            and getattr(node, "cases", None)
            and hasattr(node.cases[0], "pattern")
            and hasattr(node.cases[0].pattern, "lineno")
            and node.cases[0].pattern.lineno == node.lineno
        ):
            violations.append(
                Violation(
                    rule_name="anti_cheat_compression.single_line_compound",
                    path=rel_path,
                    lineno=node.lineno,
                    message=(
                        f"Compression cheating: single-line 'Match' statement on line {node.lineno}."
                    ),
                    severity=Severity.ERROR,
                    symbol="single_line_compound",
                )
            )
        elif (
            isinstance(node, ast.ExceptHandler)
            and node.body
            and node.body[0].lineno == node.lineno
        ):
            violations.append(
                Violation(
                    rule_name="anti_cheat_compression.single_line_compound",
                    path=rel_path,
                    lineno=node.lineno,
                    message=(
                        f"Compression cheating: single-line 'except' block on line {node.lineno}."
                    ),
                    severity=Severity.ERROR,
                    symbol="single_line_compound",
                )
            )
        return violations

    @staticmethod
    def _check_compound_branches(
        node: ast.AST,
        compound_types: tuple[type, ...],
        try_types: tuple[type, ...],
        lines: list[str],
        rel_path: str,
    ) -> list[Violation]:
        """Detect single-line orelse and finalbody branches."""
        violations: list[Violation] = []
        if (
            isinstance(node, compound_types)
            and hasattr(node, "orelse")
            and isinstance(node.orelse, list)
            and node.orelse
            and lines
        ):
            first_else = node.orelse[0]
            if not (isinstance(node, ast.If) and isinstance(first_else, ast.If)):
                lineno = first_else.lineno
                if 0 < lineno <= len(lines):
                    line_text = lines[lineno - 1].strip()
                    if re.match(r"^else\s*:", line_text):
                        violations.append(
                            Violation(
                                rule_name="anti_cheat_compression.single_line_compound",
                                path=rel_path,
                                lineno=lineno,
                                message=(
                                    f"Compression cheating: single-line 'else' block on line {lineno}."
                                ),
                                severity=Severity.ERROR,
                                symbol="single_line_compound",
                            )
                        )

        if isinstance(node, try_types) and node.finalbody and lines:
            first_final = node.finalbody[0]
            lineno = first_final.lineno
            if 0 < lineno <= len(lines):
                line_text = lines[lineno - 1].strip()
                if re.match(r"^finally\s*:", line_text):
                    violations.append(
                        Violation(
                            rule_name="anti_cheat_compression.single_line_compound",
                            path=rel_path,
                            lineno=lineno,
                            message=(
                                f"Compression cheating: single-line 'finally' block on line {lineno}."
                            ),
                            severity=Severity.ERROR,
                            symbol="single_line_compound",
                        )
                    )
        return violations

    @classmethod
    def _check_single_line_compounds_ast(
        cls, tree: ast.AST, rel_path: str, raw_code: str = ""
    ) -> list[Violation]:
        """Detect single-line compound statements in AST."""
        violations: list[Violation] = []
        lines = raw_code.splitlines() if raw_code else []

        try_types = (ast.Try, getattr(ast, "TryStar", ast.Try))
        match_type = getattr(ast, "Match", ())
        match_case_type = getattr(ast, "match_case", ())
        compound_types = (
            ast.If,
            ast.FunctionDef,
            ast.AsyncFunctionDef,
            ast.For,
            ast.AsyncFor,
            ast.While,
            ast.With,
            ast.AsyncWith,
            ast.ClassDef,
        ) + try_types + ((match_type,) if match_type else ())

        for node in ast.walk(tree):
            violations.extend(
                cls._check_compound_node(
                    node, compound_types, match_type, match_case_type, rel_path
                )
            )
            violations.extend(
                cls._check_compound_branches(
                    node, compound_types, try_types, lines, rel_path
                )
            )

        return violations

    @staticmethod
    def _resolve_enclosing_qualname(
        lineno: int, definitions: list[DefinitionInfo]
    ) -> str:
        """Return innermost enclosing definition qualname for lineno, or '<module>'."""
        best_qual = "<module>"
        best_key: tuple[int, int] | None = None
        for idx, defn in enumerate(definitions):
            if defn.lineno <= lineno <= defn.end_lineno:
                key = (defn.end_lineno - defn.lineno, -idx)
                if best_key is None or key < best_key:
                    best_key = key
                    best_qual = defn.qualname
        return best_qual

    def detect_anti_cheating_source(
        self,
        code: str,
        rel_path: str = "<string>",
    ) -> list[Violation]:
        """Detect compression cheating: semicolons, nested ternaries, single-line compounds."""
        tokens = self.get_tokens_from_source(code)
        violations = list(self._check_semicolon_tokens(tokens, rel_path))

        parse_res = self.parse_source(code, rel_path=rel_path)
        definitions: list[DefinitionInfo] = []
        if parse_res.syntax_valid and parse_res.tree is not None:
            definitions = self.extract_definitions(parse_res.tree)
            violations.extend(self._check_nested_ternaries_ast(parse_res.tree, rel_path))
            violations.extend(
                self._check_single_line_compounds_ast(
                    parse_res.tree, rel_path, raw_code=code
                )
            )

        scoped: list[Violation] = []
        for violation in violations:
            qualname = self._resolve_enclosing_qualname(violation.lineno, definitions)
            kind = violation.symbol.split("@", 1)[0] or violation.rule_name.rsplit(".", 1)[-1]
            scoped.append(replace(violation, symbol=f"{kind}@{qualname}"))
        return sorted(scoped, key=lambda v: (v.lineno, v.rule_name))

    @staticmethod
    def extract_docstring(tree: ast.AST | None) -> str | None:
        """Extract docstring from module, class, or function AST node."""
        if tree is None:
            return None
        return ast.get_docstring(tree)

    @staticmethod
    def extract_imports(tree: ast.AST | None) -> list[ImportInfo]:
        """Extract all imports and mark TYPE_CHECKING guarded imports."""
        if tree is None:
            return []

        type_only_nodes: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.If):
                test = node.test
                name = (
                    test.id
                    if isinstance(test, ast.Name)
                    else getattr(test, "attr", None)
                )
                if name == "TYPE_CHECKING":
                    for child in node.body:
                        type_only_nodes.update(id(n) for n in ast.walk(child))

        imports: list[ImportInfo] = []
        for node in ast.walk(tree):
            flag = id(node) in type_only_nodes
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(
                        ImportInfo(
                            module=alias.name,
                            names=(alias.asname or alias.name,),
                            lineno=node.lineno,
                            is_from=False,
                            type_only=flag,
                            level=0,
                        )
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                names = tuple(a.name for a in node.names)
                imports.append(
                    ImportInfo(
                        module=mod,
                        names=names,
                        lineno=node.lineno,
                        is_from=True,
                        type_only=flag,
                        level=node.level,
                    )
                )
        return imports

    @staticmethod
    def extract_definitions(tree: ast.AST | None) -> list[DefinitionInfo]:
        """Extract all class and function definitions with hierarchical qualification."""
        if tree is None:
            return []

        defs: list[DefinitionInfo] = []

        def walk(node: ast.AST, prefix: str = "") -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qual = f"{prefix}{child.name}"
                    kind = (
                        "async_function"
                        if isinstance(child, ast.AsyncFunctionDef)
                        else "function"
                    )
                    end_line = getattr(child, "end_lineno", child.lineno)
                    defs.append(
                        DefinitionInfo(
                            name=child.name,
                            qualname=qual,
                            kind=kind,
                            lineno=child.lineno,
                            end_lineno=end_line,
                            lines=end_line - child.lineno + 1,
                            docstring=ast.get_docstring(child),
                            is_private=child.name.startswith("_")
                            and not child.name.endswith("__"),
                        )
                    )
                    walk(child, f"{qual}.<locals>.")
                elif isinstance(child, ast.ClassDef):
                    qual = f"{prefix}{child.name}"
                    end_line = getattr(child, "end_lineno", child.lineno)
                    defs.append(
                        DefinitionInfo(
                            name=child.name,
                            qualname=qual,
                            kind="class",
                            lineno=child.lineno,
                            end_lineno=end_line,
                            lines=end_line - child.lineno + 1,
                            docstring=ast.get_docstring(child),
                            is_private=child.name.startswith("_")
                            and not child.name.endswith("__"),
                        )
                    )
                    walk(child, f"{qual}.")
                else:
                    walk(child, prefix)

        walk(tree)
        return defs
