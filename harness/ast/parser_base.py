"""Abstract base class and contract definitions for AST parsing engines."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from harness.foundation.types import AstParseResult, TokenInfo, Violation


@dataclass(frozen=True)
class ImportInfo:
    """Import statement metadata extracted from AST."""

    module: str
    names: tuple[str, ...]
    lineno: int
    is_from: bool
    type_only: bool = False
    level: int = 0


@dataclass(frozen=True)
class DefinitionInfo:
    """Class or function definition metadata extracted from AST."""

    name: str
    qualname: str
    kind: str  # "class", "function", "async_function"
    lineno: int
    end_lineno: int
    lines: int
    docstring: str | None = None
    is_private: bool = False


class BaseAstParser(ABC):
    """Abstract interface for Python code parsing engines."""

    @abstractmethod
    def parse_source(
        self,
        code: str,
        filename: str = "<string>",
        rel_path: str = "",
    ) -> AstParseResult:
        """Parse source code string into an AstParseResult."""

    @abstractmethod
    def parse_file(self, path: Path | str) -> AstParseResult:
        """Parse source file from disk into an AstParseResult."""

    @abstractmethod
    def get_tokens(self, path: Path | str) -> list[TokenInfo]:
        """Tokenize a file and return domain TokenInfo objects."""

    @abstractmethod
    def get_tokens_from_source(self, code: str) -> list[TokenInfo]:
        """Tokenize source code string and return domain TokenInfo objects."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this parsing engine is available and functional."""

    @abstractmethod
    def detect_anti_cheating(self, path: Path | str) -> list[Violation]:
        """Detect compression anti-cheating violations in a file."""

    @abstractmethod
    def detect_anti_cheating_source(
        self, code: str, rel_path: str = ""
    ) -> list[Violation]:
        """Detect compression anti-cheating violations in source code string."""

    @staticmethod
    def resolve_module_info(
        path: Path | str,
        base_dir: Path | str | None = None,
    ) -> tuple[str, str, bool]:
        """Compute (rel_path, dotted_module_name, is_pkg) from a file path."""
        p = Path(path).resolve()
        base = Path(base_dir).resolve() if base_dir else Path.cwd().resolve()
        try:
            rel = p.relative_to(base).as_posix()
        except ValueError:
            rel = p.as_posix()

        is_pkg = p.name == "__init__.py"
        parts = rel[:-3].split("/") if rel.endswith(".py") else rel.split("/")
        if is_pkg and len(parts) > 1:
            module_name = ".".join(parts[:-1])
        else:
            module_name = ".".join(parts)

        return rel, module_name, is_pkg

    @staticmethod
    def count_physical_lines(text: str) -> int:
        """Count physical source lines preserving line break semantics."""
        if not text:
            return 0
        return text.count("\n") + (0 if text.endswith("\n") else 1)
