"""Quote-aware shell scanner, command wrapper unwrapper, and execution opt-in parser."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shlex

from harness.perception.router import TieredRouter

ENV_VAR_PATTERN: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$", re.DOTALL)
FULL_TEST_ALLOW_ENV: str = "SQUARE_ALLOW_FULL_TEST"
_FULL_TEST_TRUTHY: frozenset[str] = frozenset({"1", "true"})

SHELL_EXECUTABLES: frozenset[str] = frozenset({"bash", "sh", "zsh", "dash", "ksh"})
PACKAGE_RUNNERS: frozenset[str] = frozenset({"uv", "poetry", "pdm", "pipenv"})
NODE_EXEC_RUNNERS: frozenset[str] = frozenset({"npx", "pnpx", "bunx"})
_PYTHON_BIN_RE: re.Pattern[str] = re.compile(r"^(?:py|python(?:\d+(?:\.\d+)*)?)$")

RE_SELF_CONTAINED_REDIR: re.Pattern[str] = re.compile(r"^[0-9]*(?:>&|<&)[0-9\-]+$")
RE_STANDALONE_REDIR: re.Pattern[str] = re.compile(r"^(?:[0-9]*(?:>>|>&|>\||>|<<<|<<-|<<|<>|<)|&>>|&>)$")
RE_ATTACHED_REDIR: re.Pattern[str] = re.compile(r"^(?:[0-9]*(?:>>|>&|>\||>|<<<|<<-|<<|<>|<&|<)|&>>|&>)\S+")
_RE_FD_DUP_TARGET: re.Pattern[str] = re.compile(r"^(?:[0-9]+-?|-)$")
_REDIR_OPS: tuple[str, ...] = ("<<<", "<<-", "&>>", "&>", ">&", ">>", ">|", "<<", "<&", "<>")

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


def tokenize_shell(cmd_str: str) -> list[str]:
    """Tokenize a shell command string safely with POSIX comment stripping."""
    try:
        return shlex.split(cmd_str, comments=True)
    except ValueError:
        clean_lines = [line.split("#", 1)[0] for line in cmd_str.splitlines()]
        return " ".join(clean_lines).split()


def advance_shell_quote(text: str, pos: int, quote: str) -> tuple[int, str] | None:
    """Advance past one quoted or backslash-escaped unit; return None for unquoted char."""
    ch = text[pos]
    if quote == "'":
        return pos + 1, ("" if ch == "'" else "'")
    if quote in ('"', "$'"):
        if ch == "\\" and pos + 1 < len(text):
            return pos + 2, quote
        end_ch = '"' if quote == '"' else "'"
        return pos + 1, ("" if ch == end_ch else quote)
    if ch == "\\" and pos + 1 < len(text):
        return pos + 2, ""
    if ch == "$" and pos + 1 < len(text) and text[pos + 1] == "'":
        return pos + 2, "$'"
    if ch in ("'", '"'):
        return pos + 1, ch
    return None


def _blank_preserving_newlines(text: str) -> str:
    """Replace non-newline characters with spaces while keeping line breaks intact."""
    return "".join(ch if ch in ("\n", "\r") else " " for ch in text)


def _find_unescaped_backtick_end(text: str, start: int) -> int | None:
    """Find index of closing backtick taking escaped backticks into account."""
    pos = start
    while pos < len(text):
        end_pos = text.find("`", pos)
        if end_pos == -1:
            return None
        slashes = 0
        back = end_pos - 1
        while back >= start and text[back] == "\\":
            slashes += 1
            back -= 1
        if slashes % 2 == 0:
            return end_pos
        pos = end_pos + 1
    return None


def _find_balanced_close(text: str, start: int, open_ch: str, close_ch: str) -> int | None:
    """Find matching close delimiter from start while respecting shell quotes."""
    depth, pos, quote = 1, start, ""
    while pos < len(text):
        step = advance_shell_quote(text, pos, quote)
        if step is not None:
            pos, quote = step
            continue
        if text[pos] == open_ch:
            depth += 1
        elif text[pos] == close_ch:
            depth -= 1
            if depth == 0:
                return pos
        pos += 1
    return None


def mask_quoted_literals(command: str) -> str:
    """Mask single- and double-quoted string literals and shell comments outside subshells."""
    if not command:
        return ""
    n, pos, quote, out = len(command), 0, "", []
    while pos < n:
        ch = command[pos]
        if quote == '"':
            if ch == "$" and pos + 1 < n and command[pos + 1] == "(":
                end_pos = _find_balanced_close(command, pos + 2, "(", ")")
                if end_pos is not None:
                    out.append("$(" + mask_quoted_literals(command[pos + 2 : end_pos]) + ")")
                    pos = end_pos + 1
                    continue
            if ch == "`":
                end_pos = _find_unescaped_backtick_end(command, pos + 1)
                if end_pos is not None:
                    out.append("`" + mask_quoted_literals(command[pos + 1 : end_pos].replace(r"\`", "`")) + "`")
                    pos = end_pos + 1
                    continue
        step = advance_shell_quote(command, pos, quote)
        if step is not None:
            next_pos, next_quote = step
            if (not quote and next_quote) or (quote and not next_quote):
                out.append(command[pos:next_pos])
            else:
                out.append(_blank_preserving_newlines(command[pos:next_pos]))
            pos, quote = next_pos, next_quote
            continue
        if ch == "#" and (pos == 0 or command[pos - 1] in " \t\n\r;&|()"):
            end_line = command.find("\n", pos)
            tail = command[pos:] if end_line == -1 else command[pos:end_line]
            out.append(_blank_preserving_newlines(tail))
            if end_line == -1:
                break
            pos = end_line
            continue
        out.append(ch)
        pos += 1
    return "".join(out)


def _consume_redir_word(stage: str, pos: int) -> tuple[int, str, bool]:
    """Consume one shell operand from pos; return (end_pos, raw_word, had_quotes)."""
    n, k = len(stage), pos
    while k < n and stage[k] in " \t":
        k += 1
    if k >= n or stage[k] in ";&|#\r\n)" or (stage[k] in (">", "<") and stage[k : k + 2] not in (">(", "<(")):
        return k, "", False
    start, quote, had_quotes = k, "", False
    while k < n:
        if not quote and (
            stage[k] in " \t;&|#\r\n)"
            or (stage[k] in (">", "<") and not (k == start and stage[k : k + 2] in (">(", "<(")))
        ):
            break
        step = advance_shell_quote(stage, k, quote)
        if step is not None:
            had_quotes = True
            k, quote = step
            continue
        k += 1
    return k, stage[start:k], had_quotes


def scan_stage_redirections(stage: str) -> tuple[bool, str]:
    """Scan raw stage outside quotes for stdout file redirections and strip unquoted redirs."""
    n, i, quote, has_stdout_file = len(stage), 0, "", False
    out: list[str] = []
    while i < n:
        step = advance_shell_quote(stage, i, quote)
        if step is not None:
            next_i, quote = step
            out.append(stage[i:next_i])
            i = next_i
            continue
        ch = stage[i]
        if ch == "#" and (i == 0 or stage[i - 1] in " \t"):
            break
        is_amp_redir = ch == "&" and stage[i : i + 2] == "&>"
        is_angle_redir = ch in (">", "<") and stage[i : i + 2] not in (">(", "<(")
        if is_amp_redir or is_angle_redir:
            fd_start = i
            while is_angle_redir and fd_start > 0 and stage[fd_start - 1].isdigit():
                fd_start -= 1
            fd_ok = is_angle_redir and fd_start < i and (fd_start == 0 or stage[fd_start - 1] in " \t;&|()")
            fd_str = stage[fd_start:i] if fd_ok else ""
            op = next((p for p in _REDIR_OPS if stage.startswith(p, i)), ch)
            end_pos, word, had_quotes = _consume_redir_word(stage, i + len(op))
            if word:
                if fd_str:
                    del out[-len(fd_str) :]
                is_fd_dup = op == ">&" and not had_quotes and bool(_RE_FD_DUP_TARGET.match(word))
                if is_amp_redir or (
                    ch == ">" and not is_fd_dup and fd_str in ("", "1") and (op != ">&" or not fd_str)
                ):
                    has_stdout_file = True
                out.append(" ")
                i = end_pos
                continue
        out.append(ch)
        i += 1
    return has_stdout_file, "".join(out)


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


def _record_subshell(results: list[str], inner: str, *, unescape_backtick: bool = False) -> None:
    """Append non-empty extracted subshell expression and its recursive children."""
    cleaned = inner.strip()
    if not cleaned:
        return
    results.append(cleaned)
    target = cleaned.replace(r"\`", "`") if unescape_backtick else cleaned
    if target != cleaned:
        results.append(target)
    results.extend(extract_subshells(target))


def _extract_subshells_quoted_aware(text: str) -> list[str]:
    """Extract subshells $(...), <(...), >(...), (...), {...}, and backticks respecting quotes."""
    results, n, pos, quote = [], len(text), 0, ""
    while pos < n:
        ch = text[pos]
        if quote != '"':
            step = advance_shell_quote(text, pos, quote)
            if step is not None:
                pos, quote = step
                continue
            if ch in ("(", "{") and (ch != "{" or pos == 0 or text[pos - 1] in " \t;&|\r\n("):
                end_pos = _find_balanced_close(text, pos + 1, ch, ")" if ch == "(" else "}")
                if end_pos is not None:
                    inner = text[pos + 1 : end_pos].strip()
                    _record_subshell(results, inner.rstrip(";") if ch == "{" else inner)
                    pos = end_pos + 1
                    continue
        elif ch == "\\" and pos + 1 < n:
            pos += 2
            continue
        elif ch == '"':
            quote = ""
            pos += 1
            continue
        if ch == "$" and pos + 1 < n and text[pos + 1] == "(":
            end_pos = _find_balanced_close(text, pos + 2, "(", ")")
            if end_pos is not None:
                _record_subshell(results, text[pos + 2 : end_pos])
                pos = end_pos + 1
                continue
        if ch == "`":
            end_pos = _find_unescaped_backtick_end(text, pos + 1)
            if end_pos is not None:
                _record_subshell(results, text[pos + 1 : end_pos], unescape_backtick=True)
                pos = end_pos + 1
                continue
        pos += 1
    return results


def extract_subshells(cmd_str: str) -> list[str]:
    """Extract command expressions from unsingle-quoted subshells, groups, and backticks."""
    if not any(ch in cmd_str for ch in ("(", "{", "`")):
        return []
    target = cmd_str.strip()
    return list(dict.fromkeys(item for item in _extract_subshells_quoted_aware(cmd_str) if item != target))


def split_sub_commands(cmd_str: str) -> list[str]:
    """Split compound shell commands and extract nested subshell command segments."""
    parts = TieredRouter.split_compound_command(cmd_str)
    subshells = extract_subshells(cmd_str)
    expanded: list[str] = []
    for sub in subshells:
        expanded.extend(TieredRouter.split_compound_command(sub))
    return list(dict.fromkeys(parts + subshells + expanded))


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
