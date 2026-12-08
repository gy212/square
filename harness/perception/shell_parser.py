"""Command wrapper unwrapper, interpreter extractor, and execution opt-in parser."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import re

from harness.perception.shell_lexer import (
    advance_shell_quote,
    extract_subshells,
    has_unclosed_quote,
    mask_quoted_literals,
    scan_stage_redirections,
    split_compound_command,
    split_sub_commands,
    tokenize_shell,
)

__all__ = [
    "CommandInvocation",
    "ENV_VAR_PATTERN",
    "FULL_TEST_ALLOW_ENV",
    "NODE_EXEC_RUNNERS",
    "PACKAGE_RUNNERS",
    "RE_ATTACHED_REDIR",
    "RE_SELF_CONTAINED_REDIR",
    "RE_STANDALONE_REDIR",
    "SHELL_EXECUTABLES",
    "UnwrappedCommand",
    "advance_shell_quote",
    "collect_command_layers",
    "extract_python_inline_code",
    "extract_python_module",
    "extract_shell_c_payload",
    "extract_subshells",
    "filter_redirections",
    "has_unclosed_quote",
    "is_full_test_allowed",
    "is_full_test_allowed_in_env",
    "is_python_executable",
    "iter_command_invocations",
    "mask_quoted_literals",
    "normalize_executable_name",
    "scan_stage_redirections",
    "split_compound_command",
    "split_sub_commands",
    "tokenize_shell",
    "unwrap_command_tokens",
]

ENV_VAR_PATTERN: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$", re.DOTALL)
RE_SELF_CONTAINED_REDIR: re.Pattern[str] = re.compile(r"^[0-9]*(?:>&|<&)[0-9\-]+$")
RE_STANDALONE_REDIR: re.Pattern[str] = re.compile(r"^(?:[0-9]*(?:>>|>&|>\||>|<<<|<<-|<<|<>|<)|&>>|&>)$")
RE_ATTACHED_REDIR: re.Pattern[str] = re.compile(r"^(?:[0-9]*(?:>>|>&|>\||>|<<<|<<-|<<|<>|<&|<)|&>>|&>)\S+")
FULL_TEST_ALLOW_ENV: str = "SQUARE_ALLOW_FULL_TEST"
_FULL_TEST_TRUTHY: frozenset[str] = frozenset({"1", "true"})

SHELL_EXECUTABLES: frozenset[str] = frozenset({"bash", "sh", "zsh", "dash", "ksh"})
PACKAGE_RUNNERS: frozenset[str] = frozenset({"uv", "poetry", "pdm", "pipenv"})
NODE_EXEC_RUNNERS: frozenset[str] = frozenset({"npx", "pnpx", "bunx"})
_PYTHON_BIN_RE: re.Pattern[str] = re.compile(r"^(?:py|python(?:\d+(?:\.\d+)*)?)$")

_ENV_VALUE_OPTS: frozenset[str] = frozenset(
    {"-C", "--chdir", "-P", "-a", "--argv0", "--block-signal", "--default-signal", "--ignore-signal"}
)
_PRE_RUN_VALUE_OPTS: frozenset[str] = frozenset(
    {"-C", "--directory", "--project", "--python", "-p", "--config-file", "--cache-dir"}
)
_RUN_VALUE_OPTS: frozenset[str] = frozenset({
    "-w", "--with", "-p", "--python", "--extra", "--group", "--directory",
    "--project", "--env-file", "--with-editable", "--with-requirements", "-C",
})
_NODE_RUNNER_VALUE_OPTS: frozenset[str] = frozenset(
    {"-p", "--package", "-c", "--call", "--shell", "-w", "--workspace", "--cwd", "--userconfig"}
)
_TIMEOUT_VALUE_OPTS: frozenset[str] = frozenset({"-k", "--kill-after", "-s", "--signal"})
_NICE_VALUE_OPTS: frozenset[str] = frozenset({"-n", "--adjustment"})
_PYTHON_VALUE_OPTS: frozenset[str] = frozenset({"-W", "-X", "--check-hash-based-pycs"})
_SHELL_VALUE_OPTS: frozenset[str] = frozenset({"-o", "+o", "-O", "+O", "--rcfile", "--init-file"})
_SIMPLE_WRAPPER_VALUE_OPTS: dict[str, frozenset[str]] = {
    "npx": _NODE_RUNNER_VALUE_OPTS,
    "pnpx": _NODE_RUNNER_VALUE_OPTS,
    "bunx": _NODE_RUNNER_VALUE_OPTS,
    "nice": _NICE_VALUE_OPTS,
    "nohup": frozenset(),
}


@dataclass(frozen=True)
class UnwrappedCommand:
    """Result of stripping leading env assignments, wrappers, and shell -c flags."""

    tokens: tuple[str, ...]
    inline_env: dict[str, str]
    unset_env: frozenset[str]
    cleared_env: bool
    shell_c_payload: str | None

    def effective_env(self, base_env: Mapping[str, str] | None = None) -> dict[str, str]:
        """Compute effective environment dictionary combining base_env with inline overrides."""
        source = os.environ if base_env is None else base_env
        resolved: dict[str, str] = {} if self.cleared_env else dict(source)
        for name in self.unset_env:
            resolved.pop(name, None)
        resolved.update(self.inline_env)
        return resolved


@dataclass(frozen=True)
class CommandInvocation:
    """Single atomic shell invocation with unwrapped executable tokens and effective env state."""

    raw: str
    tokens: tuple[str, ...]
    inline_env: dict[str, str]
    is_full_test_allowed: bool


def normalize_executable_name(token: str) -> str:
    """Return lowercase basename with optional .exe suffix stripped."""
    base = Path(token).name.lower()
    return base[:-4] if base.endswith(".exe") else base


def is_python_executable(token: str) -> bool:
    """Return True if token refers to a Python interpreter executable."""
    return bool(_PYTHON_BIN_RE.match(normalize_executable_name(token)))


def filter_redirections(args: Sequence[str]) -> list[str]:
    """Filter out shell redirection operators and their target file operands."""
    filtered: list[str] = []
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if RE_STANDALONE_REDIR.match(arg):
            idx += 2
        elif RE_SELF_CONTAINED_REDIR.match(arg) or RE_ATTACHED_REDIR.match(arg):
            idx += 1
        else:
            filtered.append(arg)
            idx += 1
    return filtered


def _skip_opts(tokens: Sequence[str], start: int, value_opts: frozenset[str]) -> list[str]:
    """Skip option flags starting at index start, honoring '--' and value options."""
    idx = start
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            return list(tokens[idx + 1 :])
        if tok in value_opts:
            idx += 2
        elif tok.startswith("-"):
            idx += 1
        else:
            break
    return list(tokens[idx:])


def _consume_opt_arg(tokens: Sequence[str], idx: int, short: str, long: str) -> tuple[str | None, int]:
    """Extract option argument for '-X val', '-Xval', '--opt val', or '--opt=val'."""
    tok = tokens[idx]
    if tok in (short, long):
        return (tokens[idx + 1], idx + 2) if idx + 1 < len(tokens) else (None, idx + 1)
    if tok.startswith(f"{long}="):
        return tok.split("=", 1)[1], idx + 1
    if tok.startswith(short) and len(tok) > len(short):
        return tok[len(short) :], idx + 1
    return None, idx


def _unwrap_env(
    tokens: list[str], assigned: dict[str, str], unset_from_base: set[str], cleared: bool
) -> tuple[list[str], bool]:
    """Unwrap 'env' options, recording -i, -u/--unset, and -S/--split-string."""
    idx, n = 1, len(tokens)
    while idx < n:
        tok = tokens[idx]
        if tok == "--":
            idx += 1
            break
        if tok in ("-i", "--ignore-environment"):
            cleared = True
            unset_from_base.clear()
            assigned.clear()
            idx += 1
            continue
        unset_val, next_idx = _consume_opt_arg(tokens, idx, "-u", "--unset")
        if next_idx != idx:
            if unset_val:
                assigned.pop(unset_val, None)
                if not cleared:
                    unset_from_base.add(unset_val)
            idx = next_idx
            continue
        split_val, next_idx = _consume_opt_arg(tokens, idx, "-S", "--split-string")
        if next_idx != idx:
            return (tokenize_shell(split_val) if split_val else []) + tokens[next_idx:], cleared
        if tok in _ENV_VALUE_OPTS and idx + 1 < n:
            idx += 2
        elif tok.startswith("-"):
            idx += 1
        else:
            break
    return tokens[idx:], cleared


def _unwrap_package_runner(tokens: list[str]) -> list[str] | None:
    """Unwrap '<runner> [global_opts] run [run_opts] <cmd...>'; return None if not 'run'."""
    rest = _skip_opts(tokens, 1, _PRE_RUN_VALUE_OPTS)
    return _skip_opts(rest, 1, _RUN_VALUE_OPTS) if rest and rest[0].lower() == "run" else None


def _unwrap_command_builtin(tokens: list[str]) -> list[str] | None:
    """Unwrap 'command [-p] [--] <cmd...>'; return None when query-only (-v/-V)."""
    for tok in tokens[1:]:
        if tok == "--" or not tok.startswith("-"):
            break
        if not tok.startswith("--") and ("v" in tok[1:] or "V" in tok[1:]):
            return None
    return _skip_opts(tokens, 1, frozenset())


def extract_shell_c_payload(tokens: Sequence[str]) -> str | None:
    """Extract inner command string when tokens invoke a POSIX shell with -c (e.g. bash -lc '...')."""
    if not tokens or normalize_executable_name(tokens[0]) not in SHELL_EXECUTABLES:
        return None
    idx, has_c = 1, False
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            idx += 1
            break
        if tok in _SHELL_VALUE_OPTS:
            idx += 2
        elif tok.startswith("--") or (tok.startswith("+") and len(tok) > 1):
            idx += 1
        elif tok.startswith("-") and len(tok) > 1:
            has_c = has_c or ("c" in tok[1:])
            idx += 1
        else:
            break
    return tokens[idx] if (has_c and idx < len(tokens)) else None


def _scan_python_invocation(tokens: Sequence[str]) -> tuple[str | None, list[str], str | None]:
    """Return (module_name, module_args, inline_code) for a Python interpreter invocation."""
    if not tokens or not is_python_executable(tokens[0]):
        return None, [], None
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--" or not tok.startswith("-"):
            return None, [], None
        if tok in _PYTHON_VALUE_OPTS:
            idx += 2
            continue
        mod_val, next_idx = _consume_opt_arg(tokens, idx, "-m", "--module")
        if next_idx != idx and not tok.startswith("--"):
            return (mod_val.lower(), list(tokens[next_idx:]), None) if mod_val else (None, [], None)
        if tok == "-c" or (not tok.startswith("--") and "c" in tok[1:]):
            pos = tok.index("c")
            if pos + 1 < len(tok):
                code: str | None = tok[pos + 1 :]
            elif idx + 1 < len(tokens):
                code = tokens[idx + 1]
            else:
                code = None
            return None, [], code
        idx += 1
    return None, [], None


def extract_python_module(tokens: Sequence[str]) -> tuple[str, list[str]] | None:
    """Extract (module_name, remaining_args) for 'python [-opts] -m <module> ...'."""
    mod, rest, _ = _scan_python_invocation(tokens)
    return (mod, rest) if mod is not None else None


def extract_python_inline_code(tokens: Sequence[str]) -> str | None:
    """Extract inline code argument for 'python [-opts] -c <code>' invocations."""
    return _scan_python_invocation(tokens)[2]


def unwrap_command_tokens(tokens: Sequence[str]) -> UnwrappedCommand:
    """Strip arbitrarily chained leading env assignments and wrappers from command tokens."""
    cur = list(tokens)
    assigned: dict[str, str] = {}
    unset_from_base: set[str] = set()
    cleared = False
    while cur:
        first = cur[0]
        if ENV_VAR_PATTERN.match(first):
            name, val = first.split("=", 1)
            assigned[name] = val
            cur = cur[1:]
            continue
        head = normalize_executable_name(first)
        if head == "env":
            cur, cleared = _unwrap_env(cur, assigned, unset_from_base, cleared)
        elif head in PACKAGE_RUNNERS:
            unwrapped = _unwrap_package_runner(cur)
            if unwrapped is None:
                break
            cur = unwrapped
        elif head in _SIMPLE_WRAPPER_VALUE_OPTS:
            cur = _skip_opts(cur, 1, _SIMPLE_WRAPPER_VALUE_OPTS[head])
        elif head == "timeout":
            rest = _skip_opts(cur, 1, _TIMEOUT_VALUE_OPTS)
            cur = rest[1:] if rest else []
        elif head == "command":
            unwrapped_cmd = _unwrap_command_builtin(cur)
            if unwrapped_cmd is None:
                break
            cur = unwrapped_cmd
        else:
            break
    return UnwrappedCommand(
        tokens=tuple(cur),
        inline_env=assigned,
        unset_env=frozenset(unset_from_base),
        cleared_env=cleared,
        shell_c_payload=extract_shell_c_payload(cur),
    )


def is_full_test_allowed_in_env(env: Mapping[str, str]) -> bool:
    """Return True when SQUARE_ALLOW_FULL_TEST in env equals 1 or true (case-insensitive)."""
    raw = env.get(FULL_TEST_ALLOW_ENV, "")
    return isinstance(raw, str) and raw.strip().lower() in _FULL_TEST_TRUTHY


def collect_command_layers(
    command: str,
    *,
    env: Mapping[str, str] | None = None,
    max_depth: int = 8,
) -> tuple[list[CommandInvocation], list[str]]:
    """Collect atomic unwrapped invocations and masked shell syntax layers across -c nesting."""
    invocations: list[CommandInvocation] = []
    masked_layers: list[str] = []
    if not command or not command.strip():
        return invocations, masked_layers
    base_env: Mapping[str, str] = os.environ if env is None else env
    masked_layers.append(mask_quoted_literals(command))
    for seg in split_sub_commands(command):
        _, cleaned = scan_stage_redirections(seg)
        unwrapped = unwrap_command_tokens(tokenize_shell(cleaned))
        eff_env = unwrapped.effective_env(base_env)
        invocations.append(
            CommandInvocation(
                raw=seg,
                tokens=unwrapped.tokens,
                inline_env=dict(unwrapped.inline_env),
                is_full_test_allowed=is_full_test_allowed_in_env(eff_env),
            )
        )
        if unwrapped.shell_c_payload and max_depth > 0:
            sub_invs, sub_layers = collect_command_layers(
                unwrapped.shell_c_payload, env=eff_env, max_depth=max_depth - 1
            )
            invocations.extend(sub_invs)
            masked_layers.extend(sub_layers)
    return invocations, masked_layers


def iter_command_invocations(
    command: str,
    *,
    env: Mapping[str, str] | None = None,
    max_depth: int = 8,
) -> list[CommandInvocation]:
    """Return all atomic unwrapped command invocations including nested shell -c payloads."""
    return collect_command_layers(command, env=env, max_depth=max_depth)[0]


def is_full_test_allowed(command: str = "", env: Mapping[str, str] | None = None) -> bool:
    """Return True when full test execution is opted in via env or leading inline assignment."""
    base_env: Mapping[str, str] = os.environ if env is None else env
    if not command or not command.strip():
        return is_full_test_allowed_in_env(base_env)
    invocations = iter_command_invocations(command, env=base_env)
    return bool(invocations) and all(inv.is_full_test_allowed for inv in invocations)
