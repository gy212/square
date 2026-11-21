"""Intelligent tiered fast-path and strict-gate perception router."""

from enum import Enum
import fnmatch
from pathlib import Path
import re
import shlex
from typing import Sequence

from harness.config.schema import GateConfig
from harness.foundation.types import ExecutionContext, GateStatus, InterceptResult

FAST_PATH_FORMATTERS: tuple[str, ...] = (
    "ruff format",
    "black",
    "prettier",
    "isort",
    "autopep8",
    "yapf",
)

FAST_PATH_DOC_COMMANDS: tuple[str, ...] = (
    "glow",
    "mdless",
)
_FAST_PATH_READERS: frozenset[str] = frozenset({"cat", "head", "tail"})
_READER_ARG_OPTIONS: frozenset[str] = frozenset({"-n", "-c", "--lines", "--bytes"})

SPLIT_PATTERN: re.Pattern[str] = re.compile(r"&&|\|\||;|\||(?<![>&])&(?!&|>)|[\r\n]+")


def extract_reader_operands(
    tokens: Sequence[str], prog: str | None = None
) -> list[str]:
    """Extract non-option operands for reader commands while honoring '--' terminator."""
    if not tokens:
        return []
    prog_name = (prog or Path(tokens[0]).name).lower()
    operands: list[str] = []
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            operands.extend(tokens[idx + 1 :])
            break
        if prog_name in ("head", "tail") and tok in _READER_ARG_OPTIONS:
            idx += 2
            continue
        if tok != "-" and tok.startswith("-"):
            idx += 1
            continue
        operands.append(tok)
        idx += 1
    return operands


class RouteAction(str, Enum):
    """Routing decision enum compatible with string operations."""

    FAST_PATH = "FAST_PATH"
    STRICT_GATE = "STRICT_GATE"


class TieredRouter:
    """Classifies file modifications and commands into fast-path bypass or strict gate."""

    def __init__(self, config: GateConfig | None = None) -> None:
        self._config = config or GateConfig()

    def is_fast_path_file(self, file_path: str) -> bool:
        """Return True if the file qualifies for instantaneous fast-path bypass (<10ms)."""
        if self.is_strict_gate_file(file_path):
            return False
        p = Path(file_path)
        ext = p.suffix.lower()

        # Check explicit fast path extensions
        if ext in self._config.fast_path_extensions:
            return True

        # Check special config files
        name = p.name.lower()
        if name in (".gitignore", ".editorconfig", "ruff.toml", ".prettierrc"):
            return True

        # Check glob patterns
        norm_path = p.as_posix()
        for pattern in self._config.fast_path_patterns:
            if fnmatch.fnmatch(norm_path, pattern):
                return True

        return False

    def is_strict_gate_file(self, file_path: str) -> bool:
        """Return True if file modification requires strict gate and AST verification."""
        ext = Path(file_path).suffix.lower()
        return ext in self._config.strict_gate_extensions

    @staticmethod
    def _has_unsafe_shell_syntax(cmd: str) -> bool:
        """Return True when cmd has unquoted redirections or non-single-quoted command substitutions."""
        in_single = False
        in_double = False
        escaped = False
        n = len(cmd)
        for i, ch in enumerate(cmd):
            if escaped:
                escaped = False
                continue
            if in_single:
                if ch == "'":
                    in_single = False
                continue
            if ch == "\\":
                escaped = True
                continue
            if ch == "'" and not in_double:
                in_single = True
                continue
            if ch == '"':
                in_double = not in_double
                continue
            if ch == "`":
                return True
            if ch == "$" and i + 1 < n and cmd[i + 1] == "(":
                return True
            if not in_double and ch in (">", "<"):
                return True
        return False

    def _is_single_fast_path_command(self, cmd: str) -> bool:
        """Return True if a single atomic command is a formatting or doc-viewing utility."""
        stripped = cmd.strip()
        if not stripped or self._has_unsafe_shell_syntax(stripped):
            return False
        clean = stripped.lower()

        for fmt in FAST_PATH_FORMATTERS:
            if clean == fmt or clean.startswith(f"{fmt} "):
                return True

        for doc_cmd in FAST_PATH_DOC_COMMANDS:
            if clean == doc_cmd or clean.startswith(f"{doc_cmd} "):
                return True

        try:
            tokens = shlex.split(stripped)
        except ValueError:
            tokens = stripped.split()
        if not tokens:
            return False

        prog = Path(tokens[0]).name.lower()
        if prog not in _FAST_PATH_READERS:
            return False

        targets = extract_reader_operands(tokens, prog)
        return bool(targets) and all(self.is_fast_path_file(target) for target in targets)

    @staticmethod
    def split_compound_command(
        command: str, *, split_pipes: bool = True
    ) -> list[str]:
        """Split compound shell command into individual atomic sub-commands while respecting quotes."""
        if not command:
            return []
        parts: list[str] = []
        current: list[str] = []
        in_single = False
        in_double = False
        escaped = False
        i = 0
        n = len(command)

        while i < n:
            c = command[i]
            if escaped:
                current.append(c)
                escaped = False
                i += 1
                continue

            if c == "\\":
                escaped = True
                current.append(c)
                i += 1
                continue

            if c == "'" and not in_double:
                in_single = not in_single
                current.append(c)
                i += 1
                continue

            if c == '"' and not in_single:
                in_double = not in_double
                current.append(c)
                i += 1
                continue

            if not in_single and not in_double:
                if command.startswith(("&&", "||"), i):
                    part = "".join(current).strip()
                    if part:
                        parts.append(part)
                    current = []
                    i += 2
                    continue
                if c in (";", "\n", "\r") or (split_pipes and c == "|"):
                    part = "".join(current).strip()
                    if part:
                        parts.append(part)
                    current = []
                    i += 1
                    continue
                if c == "&" and not command.startswith("&>", i) and not (i > 0 and command[i - 1] in (">", "<", "&")):
                    part = "".join(current).strip()
                    if part:
                        parts.append(part)
                    current = []
                    i += 1
                    continue

            current.append(c)
            i += 1

        last = "".join(current).strip()
        if last:
            parts.append(last)
        return parts

    def is_fast_path_command(self, command: str) -> bool:
        """Return True if the command is exclusively formatting or doc-viewing utilities."""
        parts = self.split_compound_command(command)
        if not parts:
            return False
        return all(self._is_single_fast_path_command(sub) for sub in parts)

    def route_files(self, modified_files: Sequence[str]) -> InterceptResult:
        """Evaluate a batch of modified files for fast-path bypass."""
        if not modified_files:
            return InterceptResult(
                status=GateStatus.FAST_PATH,
                matched_rule="fast_path_bypass",
                reason="No files modified; fast-path approved.",
            )

        has_strict = False
        all_fast = True

        for f in modified_files:
            if self.is_strict_gate_file(f):
                has_strict = True
                all_fast = False
                break
            if not self.is_fast_path_file(f):
                all_fast = False

        if has_strict:
            return InterceptResult(
                status=GateStatus.ALLOW,
                matched_rule="strict_gate_required",
                reason="Modified files contain core code files (.py/.sh) requiring strict architecture gates.",
            )

        if all_fast:
            return InterceptResult(
                status=GateStatus.FAST_PATH,
                matched_rule="fast_path_bypass",
                reason="All modified files qualify for fast-path bypass (<10ms).",
            )

        return InterceptResult(
            status=GateStatus.ALLOW,
            matched_rule="strict_gate_required",
            reason="Unrecognized or mixed files require strict gate verification.",
        )

    def route_context(self, context: ExecutionContext) -> InterceptResult:
        """Evaluate entire execution context for routing decisions."""
        if self.is_fast_path_command(context.command):
            return InterceptResult(
                status=GateStatus.FAST_PATH,
                matched_rule="fast_path_command",
                reason=f"Command '{context.command}' is a formatting/doc utility, fast-path approved.",
            )

        if context.modified_files:
            return self.route_files(context.modified_files)

        return InterceptResult(
            status=GateStatus.ALLOW,
            matched_rule="strict_gate_required",
            reason="Standard gate inspection required for command execution.",
        )

    def route(self, files_or_command: Sequence[str] | str) -> RouteAction:
        """Route file list or command to RouteAction (FAST_PATH or STRICT_GATE)."""
        if isinstance(files_or_command, str):
            res = self.route_context(
                ExecutionContext(command=files_or_command, working_dir="")
            )
        else:
            res = self.route_files(files_or_command)

        if res.status == GateStatus.FAST_PATH:
            return RouteAction.FAST_PATH
        return RouteAction.STRICT_GATE
