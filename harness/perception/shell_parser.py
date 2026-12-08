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
    "SHELL_EXECUTABLES",
    "UnwrappedCommand",
    "advance_shell_quote",
    "collect_command_layers",
    "extract_python_inline_code",
    "extract_python_module",
    "extract_shell_c_payload",
    "extract_subshells",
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
FULL_TEST_ALLOW_ENV: str = "SQUARE_ALLOW_FULL_TEST"
_FULL_TEST_TRUTHY: frozenset[str] = frozenset({"1", "true"})

SHELL_EXECUTABLES: frozenset[str] = frozenset({"bash", "sh", "zsh", "dash", "ksh"})
PACKAGE_RUNNERS: frozenset[str] = frozenset({"uv", "poetry", "pdm", "pipenv"})
NODE_EXEC_RUNNERS: frozenset[str] = frozenset({"npx", "pnpx", "bunx"})
_PYTHON_BIN_RE: re.Pattern[str] = re.compile(r"^(?:py|python(?:\d+(?:\.\d+)*)?)$")
_SHELL_PREFIX_KEYWORDS: frozenset[str] = frozenset({"if", "then", "elif", "else", "do", "while", "until", "!"})

_ENV_VALUE_OPTS: frozenset[str] = frozenset({"-C", "--chdir", "-P", "-a", "--argv0"})
_PRE_RUN_VALUE_OPTS: frozenset[str] = frozenset(
    {"-C", "--directory", "--project", "--python", "-p", "--config-file", "--cache-dir"}
)
_RUN_VALUE_OPTS: frozenset[str] = frozenset({
    "-w", "--with", "-p", "--python", "--extra", "--group", "--directory",
    "--project", "--env-file", "--with-editable", "--with-requirements", "-C",
    "--package", "--only-group", "--no-group",
})
_NODE_RUNNER_VALUE_OPTS: frozenset[str] = frozenset(
    {"-p", "--package", "-c", "--call", "--shell", "-w", "--workspace", "--cwd", "--userconfig"}
)
_TIMEOUT_VALUE_OPTS: frozenset[str] = frozenset({"-k", "--kill-after", "-s", "--signal"})
_PYTHON_VALUE_OPTS: frozenset[str] = frozenset({"-W", "-X", "--check-hash-based-pycs"})
_SHELL_VALUE_OPTS: frozenset[str] = frozenset({"-o", "+o", "-O", "+O", "--rcfile", "--init-file"})
_SIMPLE_WRAPPERS: dict[str, tuple[frozenset[str], str]] = {
    "nice": (frozenset({"-n", "--adjustment"}), "n"),
    "nohup": (frozenset(), ""),
    "time": (frozenset({"-f", "--format", "-o", "--output"}), "fo"),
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


def _consume_short_cluster_arg(
    tokens: Sequence[str], idx: int, pos: int, chars: str
) -> tuple[str | None, int]:
    """Extract value for short option at chars[pos] inside tokens[idx] and return next index."""
    if pos + 1 < len(chars):
        return chars[pos + 1 :], idx + 1
    if idx + 1 < len(tokens):
        return tokens[idx + 1], idx + 2
    return None, idx + 1


def _advance_flag_token(
    tokens: Sequence[str], idx: int, value_opts: frozenset[str], short_value_chars: str
) -> int:
    """Advance past one option token (and any consumed value argument) starting at idx."""
    tok = tokens[idx]
    if tok.startswith("--"):
        return idx + 2 if (tok in value_opts and "=" not in tok and idx + 1 < len(tokens)) else idx + 1
    chars = tok[1:]
    hit = next((pos for pos, ch in enumerate(chars) if ch in short_value_chars), -1)
    if hit != -1:
        _, next_idx = _consume_short_cluster_arg(tokens, idx, hit, chars)
        return next_idx
    if tok in value_opts and idx + 1 < len(tokens):
        return idx + 2
    return idx + 1


def _skip_opts(
    tokens: Sequence[str],
    start: int,
    value_opts: frozenset[str],
    *,
    short_value_chars: str = "",
) -> list[str]:
    """Skip option flags starting at index start, honoring '--', clusters, and value options."""
    idx, n = start, len(tokens)
    while idx < n:
        tok = tokens[idx]
        if tok == "--":
            return list(tokens[idx + 1 :])
        if tok.startswith("-") and len(tok) > 1:
            idx = _advance_flag_token(tokens, idx, value_opts, short_value_chars)
            continue
        break
    return list(tokens[idx:])


def _extract_named_opt(
    tokens: Sequence[str], idx: int, short: str, long: str, stop_chars: str
) -> tuple[bool, str | None, int]:
    """Match --long[=val] or -short inside a cluster before stop_chars; return (matched, val, next_idx)."""
    tok = tokens[idx]
    if tok == long:
        return (True, tokens[idx + 1], idx + 2) if idx + 1 < len(tokens) else (True, None, idx + 1)
    if tok.startswith(f"{long}="):
        return True, tok.split("=", 1)[1], idx + 1
    if tok.startswith("-") and not tok.startswith("--") and len(tok) > 1:
        chars = tok[1:]
        for pos, ch in enumerate(chars):
            if ch == short:
                val, next_idx = _consume_short_cluster_arg(tokens, idx, pos, chars)
                return True, val, next_idx
            if ch in stop_chars:
                break
    return False, None, idx


def _record_env_unset(
    name: str | None, assigned: dict[str, str], unset_from_base: set[str], cleared: bool
) -> None:
    """Apply an 'env -u NAME' operation to inline/base env tracking."""
    if not name:
        return
    assigned.pop(name, None)
    if not cleared:
        unset_from_base.add(name)


def _unwrap_env(
    tokens: list[str], assigned: dict[str, str], unset_from_base: set[str], cleared: bool
) -> tuple[list[str], bool]:
    """Unwrap 'env' options, recording -, -i, -u/--unset, and continuing through -S/--split-string."""
    idx, n, split_budget = 1, len(tokens), 8
    while idx < n:
        tok = tokens[idx]
        if tok == "--":
            idx += 1
            break
        if tok in ("-", "-i", "--ignore-environment"):
            cleared = True
            unset_from_base.clear()
            assigned.clear()
            idx += 1
            continue
        if not tok.startswith("-") or len(tok) == 1:
            break
        if not tok.startswith("--"):
            for ch in tok[1:]:
                if ch in "uSCPa":
                    break
                if ch == "i":
                    cleared = True
                    unset_from_base.clear()
                    assigned.clear()
        matched_u, unset_val, next_idx = _extract_named_opt(tokens, idx, "u", "--unset", "SCaP")
        if matched_u:
            _record_env_unset(unset_val, assigned, unset_from_base, cleared)
            idx = next_idx
            continue
        matched_s, split_val, next_idx = _extract_named_opt(tokens, idx, "S", "--split-string", "uCaP")
        if matched_s:
            if split_budget > 0:
                split_budget -= 1
                tokens = (tokenize_shell(split_val) if split_val else []) + tokens[next_idx:]
                idx, n = 0, len(tokens)
            else:
                idx = next_idx
            continue
        idx = _advance_flag_token(tokens, idx, _ENV_VALUE_OPTS, "CPa")
    return tokens[idx:], cleared


def _unwrap_exec(
    tokens: Sequence[str], assigned: dict[str, str], unset_from_base: set[str], cleared: bool
) -> tuple[list[str], bool]:
    """Unwrap Bash 'exec [-cl] [-a name] [--] <cmd...>', clearing env when -c is active."""
    idx, n = 1, len(tokens)
    while idx < n:
        tok = tokens[idx]
        if tok == "--":
            idx += 1
            break
        if not tok.startswith("-") or tok == "-":
            break
        if tok.startswith("--"):
            idx += 1
            continue
        chars = tok[1:]
        next_idx = idx + 1
        for pos, ch in enumerate(chars):
            if ch == "a":
                _, next_idx = _consume_short_cluster_arg(tokens, idx, pos, chars)
                break
            if ch == "c":
                cleared = True
                assigned.clear()
                unset_from_base.clear()
        idx = next_idx
    return list(tokens[idx:]), cleared


def _unwrap_package_runner(tokens: list[str]) -> list[str] | None:
    """Unwrap '<runner> [global_opts] run [run_opts] [-m mod] <cmd...>'; return None if not 'run'."""
    head = normalize_executable_name(tokens[0])
    rest = _skip_opts(tokens, 1, _PRE_RUN_VALUE_OPTS, short_value_chars="Cp")
    if not rest or rest[0].lower() != "run":
        return None
    if head != "uv":
        return _skip_opts(rest, 1, _RUN_VALUE_OPTS, short_value_chars="wpC")
    args, idx, n = rest[1:], 0, len(rest) - 1
    while idx < n:
        tok = args[idx]
        if tok == "--":
            return list(args[idx + 1 :])
        matched_m, mod_val, next_idx = _extract_named_opt(args, idx, "m", "--module", "wpC")
        if matched_m:
            return ["python", "-m", mod_val, *args[next_idx:]] if mod_val else []
        if tok.startswith("-") and len(tok) > 1:
            idx = _advance_flag_token(args, idx, _RUN_VALUE_OPTS, "wpC")
            continue
        return list(args[idx:])
    return []


def _unwrap_node_runner(tokens: list[str]) -> tuple[list[str], str | None]:
    """Unwrap npx/pnpx/bunx flags; return (tokens, shell_c_payload) when -c/--call is given."""
    idx, n = 1, len(tokens)
    while idx < n:
        tok = tokens[idx]
        if tok == "--":
            return list(tokens[idx + 1 :]), None
        matched_c, call_val, _ = _extract_named_opt(tokens, idx, "c", "--call", "pw")
        if matched_c:
            return (list(tokens), call_val) if call_val is not None else ([], None)
        if tok.startswith("-") and len(tok) > 1:
            idx = _advance_flag_token(tokens, idx, _NODE_RUNNER_VALUE_OPTS, "pw")
            continue
        return list(tokens[idx:]), None
    return [], None


def _unwrap_command_builtin(tokens: list[str]) -> list[str] | None:
    """Unwrap 'command [-p] [--] <cmd...>'; return None when query-only (-v/-V)."""
    for tok in tokens[1:]:
        if tok == "--" or not tok.startswith("-"):
            break
        if not tok.startswith("--") and ("v" in tok[1:] or "V" in tok[1:]):
            return None
    return _skip_opts(tokens, 1, frozenset())


def extract_shell_c_payload(tokens: Sequence[str]) -> str | None:
    """Extract inner command string for POSIX shell -c (including -euo/-co and single '-')."""
    if not tokens or normalize_executable_name(tokens[0]) not in SHELL_EXECUTABLES:
        return None
    idx, has_c = 1, False
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in ("--", "-"):
            idx += 1
            break
        if tok.startswith("--"):
            idx += 2 if (tok in _SHELL_VALUE_OPTS and "=" not in tok) else 1
        elif (tok.startswith("-") or tok.startswith("+")) and len(tok) > 1:
            if tok.startswith("-") and "c" in tok[1:]:
                has_c = True
            idx += 1 + sum(1 for ch in tok[1:] if ch in ("o", "O"))
        else:
            break
    return tokens[idx] if (has_c and idx < len(tokens)) else None


def _scan_python_invocation(tokens: Sequence[str]) -> tuple[str | None, list[str], str | None]:
    """Return (module_name, module_args, inline_code) for a Python interpreter invocation."""
    if not tokens or not is_python_executable(tokens[0]):
        return None, [], None
    idx, n = 1, len(tokens)
    while idx < n:
        tok = tokens[idx]
        if tok in ("--", "-") or not tok.startswith("-"):
            return None, [], None
        if tok.startswith("--"):
            idx = _advance_flag_token(tokens, idx, _PYTHON_VALUE_OPTS, "")
            continue
        chars, pos, consumed_next = tok[1:], 0, False
        while pos < len(chars):
            ch = chars[pos]
            if ch in ("W", "X"):
                consumed_next = pos + 1 >= len(chars)
                break
            if ch == "m":
                mod_val, next_idx = _consume_short_cluster_arg(tokens, idx, pos, chars)
                return (mod_val.lower(), list(tokens[next_idx:]), None) if mod_val else (None, [], None)
            if ch == "c":
                code, _ = _consume_short_cluster_arg(tokens, idx, pos, chars)
                return None, [], code
            pos += 1
        idx += 2 if consumed_next else 1
    return None, [], None


def extract_python_module(tokens: Sequence[str]) -> tuple[str, list[str]] | None:
    """Extract (module_name, remaining_args) for 'python [-opts] -m <module> ...'."""
    mod, rest, _ = _scan_python_invocation(tokens)
    return (mod, rest) if mod is not None else None


def extract_python_inline_code(tokens: Sequence[str]) -> str | None:
    """Extract inline code argument for 'python [-opts] -c <code>' invocations."""
    return _scan_python_invocation(tokens)[2]


def unwrap_command_tokens(tokens: Sequence[str]) -> UnwrappedCommand:
    """Strip arbitrarily chained leading keywords, env assignments, and wrappers from tokens."""
    cur = list(tokens)
    assigned: dict[str, str] = {}
    unset_from_base: set[str] = set()
    cleared = False
    node_payload: str | None = None
    while cur:
        first = cur[0]
        if first in _SHELL_PREFIX_KEYWORDS:
            cur = cur[1:]
            continue
        if ENV_VAR_PATTERN.match(first):
            name, val = first.split("=", 1)
            assigned[name] = val
            cur = cur[1:]
            continue
        prev = list(cur)
        head = normalize_executable_name(first)
        if head == "env":
            cur, cleared = _unwrap_env(cur, assigned, unset_from_base, cleared)
        elif head in PACKAGE_RUNNERS:
            unwrapped = _unwrap_package_runner(cur)
            if unwrapped is None:
                break
            cur = unwrapped
        elif head in NODE_EXEC_RUNNERS:
            cur, node_payload = _unwrap_node_runner(cur)
            if node_payload is not None:
                break
        elif head == "exec":
            cur, cleared = _unwrap_exec(cur, assigned, unset_from_base, cleared)
        elif head in _SIMPLE_WRAPPERS:
            val_opts, short_chars = _SIMPLE_WRAPPERS[head]
            cur = _skip_opts(cur, 1, val_opts, short_value_chars=short_chars)
        elif head == "timeout":
            rest = _skip_opts(cur, 1, _TIMEOUT_VALUE_OPTS, short_value_chars="ks")
            cur = rest[1:] if rest else []
        elif head == "command":
            unwrapped_cmd = _unwrap_command_builtin(cur)
            if unwrapped_cmd is None:
                break
            cur = unwrapped_cmd
        else:
            break
        if cur == prev and node_payload is None:
            break
    return UnwrappedCommand(
        tokens=tuple(cur),
        inline_env=assigned,
        unset_env=frozenset(unset_from_base),
        cleared_env=cleared,
        shell_c_payload=node_payload if node_payload is not None else extract_shell_c_payload(cur),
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
