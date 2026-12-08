"""Quote-aware shell lexical scanner, tokenizer, compound splitter, and redirection scanner."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
import re
import shlex

from harness.perception.shell_subshell import (
    COMMENT_PRECEDING_CHARS,
    LexFrame,
    iter_shell_events,
)

__all__ = [
    "extract_subshells",
    "has_unclosed_quote",
    "has_unsafe_shell_syntax",
    "mask_quoted_literals",
    "scan_stage_redirections",
    "split_compound_command",
    "split_sub_commands",
    "strip_line_continuations",
    "tokenize_shell",
    "unescape_backtick_body",
]

_ANSI_C_SIMPLE_ESCAPES: dict[str, str] = {
    "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n",
    "r": "\r", "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?",
}
_HEX_ESC_WIDTHS: dict[str, int] = {"x": 2, "u": 4, "U": 8}
_HEX_CHARS: frozenset[str] = frozenset("0123456789abcdefABCDEF")
_OCT_CHARS: frozenset[str] = frozenset("01234567")
_RE_FD_DUP_TARGET: re.Pattern[str] = re.compile(r"^(?:[0-9]+-?|-)$")
_REDIR_OPS: tuple[str, ...] = ("<<<", "<<-", "&>>", "&>", ">&", ">>", ">|", "<<", "<&", "<>")
_SUBSHELL_CMD_START_CHARS: frozenset[str] = frozenset({"", ";", "&", "|", "\n", "\r", "(", "{"})
_UNSAFE_SYNTAX_EVENTS: frozenset[str] = frozenset(
    {
        "cmd_sub_open",
        "arith_open",
        "backtick_open",
        "redir_op",
        "subshell_open",
        "proc_sub_open",
        "brace_group_open",
    }
)


@dataclass(slots=True)
class _BufEntry:
    """Buffered own-frame body with O(1) trailing non-whitespace tracking."""

    frame: LexFrame
    chunks: list[str] = field(default_factory=list)
    last_non_ws: str = ""

    def append(self, piece: str) -> None:
        """Append piece and maintain the last non-space/tab character in O(len(piece))."""
        self.chunks.append(piece)
        stripped = piece.rstrip(" \t")
        if stripped:
            self.last_non_ws = stripped[-1]


def _blank_preserving_newlines(text: str) -> str:
    """Replace non-newline characters with spaces while keeping line breaks intact."""
    return "".join(ch if ch in ("\n", "\r") else " " for ch in text)


def unescape_backtick_body(text: str, *, in_double_quote: bool) -> str:
    """Unescape one layer of POSIX backtick escapes (`\\``, `\\\\`, `\\$`, and `\\"` in dquotes)."""
    if "\\" not in text:
        return text
    out: list[str] = []
    pos, n = 0, len(text)
    while pos < n:
        if text[pos] == "\\" and pos + 1 < n:
            nxt = text[pos + 1]
            if nxt in ("`", "\\", "$") or (in_double_quote and nxt == '"'):
                out.append(nxt)
                pos += 2
                continue
        out.append(text[pos])
        pos += 1
    return "".join(out)


def strip_line_continuations(command: str) -> str:
    """Remove quote-aware POSIX line continuations (\\\\\\n and \\\\\\r\\n) outside single/ANSI-C/comments."""
    if "\\" not in command:
        return command
    chunks: list[str] = []
    chunk_start = 0
    for kind, start, end, _ in iter_shell_events(command):
        if kind == "line_cont":
            if start > chunk_start:
                chunks.append(command[chunk_start:start])
            chunk_start = end
    if chunk_start == 0:
        return command
    if chunk_start < len(command):
        chunks.append(command[chunk_start:])
    return "".join(chunks)


def mask_quoted_literals(command: str) -> str:
    """Mask quoted literals, ${...} bodies, and comments while keeping active subshells intact."""
    if not command:
        return ""
    suspend_stack: list[tuple[Iterator[tuple[str, int, int, LexFrame]], list[str], str]] = []
    cur_text = strip_line_continuations(command)
    cur_gen = iter_shell_events(cur_text)
    cur_out: list[str] = []
    bt_start = -1
    while True:
        kind, start, end, frame = next(cur_gen)
        if kind == "eof":
            if bt_start != -1:
                cur_out.append("`" + _blank_preserving_newlines(cur_text[bt_start:]))
                bt_start = -1
            if not suspend_stack:
                return "".join(cur_out)
            finished = "".join(cur_out) + "`"
            cur_gen, cur_out, cur_text = suspend_stack.pop()
            cur_out.append(finished)
            continue
        if bt_start != -1:
            if kind == "backtick_close":
                raw_bt = cur_text[bt_start:start]
                unescaped = strip_line_continuations(
                    unescape_backtick_body(raw_bt, in_double_quote=frame.in_dquote)
                )
                suspend_stack.append((cur_gen, cur_out, cur_text))
                cur_text, cur_gen = unescaped, iter_shell_events(unescaped)
                cur_out, bt_start = ["`"], -1
            continue
        if kind == "backtick_open":
            bt_start = end
        elif kind in ("comment", "quote_text", "quote_escape", "param_text"):
            cur_out.append(_blank_preserving_newlines(cur_text[start:end]))
        elif kind == "escape" and end - start == 2:
            escaped_ch = cur_text[start + 1]
            cur_out.append(" " + escaped_ch if escaped_ch in ("\n", "\r") else "__")
        else:
            cur_out.append(cur_text[start:end])


def has_unclosed_quote(command: str) -> bool:
    """Return True when command ends inside an unclosed quote or dangling backslash."""
    pending: deque[str] = deque([strip_line_continuations(command)])
    while pending:
        text = pending.popleft()
        for kind, start, end, frame in iter_shell_events(text):
            if kind == "backtick_close":
                raw = text[frame.inner_start : frame.close_start]
                unescaped = strip_line_continuations(
                    unescape_backtick_body(raw, in_double_quote=frame.in_dquote)
                )
                if any(ch in unescaped for ch in ("'", '"', "`", "\\")):
                    pending.append(unescaped)
            elif kind == "eof" and (start != 0 or end != 0):
                return True
    return False


def has_unsafe_shell_syntax(command: str) -> bool:
    """Return True when command contains unquoted redirections, subshells, brace groups, or unclosed syntax."""
    stripped = strip_line_continuations(command)
    for kind, start, end, frame in iter_shell_events(stripped):
        if kind in _UNSAFE_SYNTAX_EVENTS:
            return True
        if kind == "eof" and (start != 0 or end != 0 or frame.has_outer_content):
            return True
    return False


def _decode_ansi_c_escape(raw: str, idx: int) -> tuple[str, int]:
    """Decode one ANSI-C escape sequence starting right after backslash at idx."""
    n = len(raw)
    if idx >= n:
        return "\\", idx
    esc = raw[idx]
    if esc in _ANSI_C_SIMPLE_ESCAPES:
        return _ANSI_C_SIMPLE_ESCAPES[esc], idx + 1
    if esc in _HEX_ESC_WIDTHS:
        max_len = _HEX_ESC_WIDTHS[esc]
        end = idx + 1
        while end < n and end - (idx + 1) < max_len and raw[end] in _HEX_CHARS:
            end += 1
        if end == idx + 1:
            return "\\" + esc, idx + 1
        codepoint = int(raw[idx + 1 : end], 16)
        return (chr(codepoint), end) if codepoint <= 0x10FFFF else ("\\" + raw[idx:end], end)
    if esc in _OCT_CHARS:
        end = idx + 1
        while end < n and end - idx < 3 and raw[end] in _OCT_CHARS:
            end += 1
        return chr(int(raw[idx:end], 8) & 0xFF), end
    if esc == "c" and idx + 1 < n:
        ctrl_ch = raw[idx + 1]
        next_idx = idx + 3 if (ctrl_ch == "\\" and idx + 2 < n and raw[idx + 2] == "\\") else idx + 2
        return ("\x7f" if ctrl_ch == "?" else chr(ord(ctrl_ch) & 0x1F)), next_idx
    return "\\" + esc, idx + 1


def _decode_ansi_c_literal(body: str) -> str:
    """Decode inner body of a Bash $'...' literal with C-string NUL truncation."""
    if "\\" not in body and "\x00" not in body:
        return body
    out: list[str] = []
    pos, n = 0, len(body)
    while pos < n:
        ch = body[pos]
        if ch == "\x00":
            break
        if ch != "\\":
            out.append(ch)
            pos += 1
            continue
        decoded, pos = _decode_ansi_c_escape(body, pos + 1)
        if decoded == "\x00":
            break
        out.append(decoded)
    return "".join(out)


def _prepare_for_shlex(cmd_str: str) -> str:
    """Strip top-level comments and normalize top-level $'...' and $\"...\" literals for shlex."""
    if not cmd_str:
        return cmd_str
    out: list[str] = []
    top_ansic_start = -1
    for kind, start, end, frame in iter_shell_events(cmd_str):
        if kind == "eof":
            if top_ansic_start != -1:
                out.append(cmd_str[top_ansic_start:])
            break
        if top_ansic_start != -1:
            if kind == "ansic_close" and frame.parent_top_level:
                decoded = _decode_ansi_c_literal(cmd_str[frame.inner_start : frame.close_start])
                out.append(shlex.quote(decoded))
                top_ansic_start = -1
            continue
        if kind == "comment" and frame.is_top_level:
            continue
        if kind == "ansic_open" and frame.parent_top_level:
            top_ansic_start = start
            continue
        if kind == "dquote_open" and frame.parent_top_level and frame.is_localized:
            out.append('"')
            continue
        out.append(cmd_str[start:end])
    return "".join(out)


def tokenize_shell(cmd_str: str) -> list[str]:
    """Tokenize a shell command string safely with line continuations, comments, and ANSI-C/$"" literals."""
    prepared = _prepare_for_shlex(strip_line_continuations(cmd_str))
    try:
        return shlex.split(prepared, comments=False)
    except ValueError:
        return prepared.split()


def _flush_segment(parts: list[str], current: list[str]) -> list[str]:
    """Append stripped segment to parts when non-empty and return a fresh buffer."""
    part = "".join(current).strip()
    if part:
        parts.append(part)
    return []


def split_compound_command(command: str, *, split_pipes: bool = True) -> list[str]:
    """Split compound shell command into segments while respecting quotes, comments, case, and |&."""
    if not command:
        return []
    stripped = strip_line_continuations(command)
    parts: list[str] = []
    current: list[str] = []
    for kind, start, end, frame in iter_shell_events(stripped):
        if kind == "eof":
            break
        at_top = frame.kind == "root" or (
            frame.kind == "case" and frame.case_phase == "in_body" and frame.is_top_level
        )
        if frame.is_top_level and kind == "comment":
            continue
        if (at_top and kind == "sep") or (frame.is_top_level and kind == "case_sep"):
            current = _flush_segment(parts, current)
            continue
        if at_top and kind == "pipe":
            if split_pipes:
                current = _flush_segment(parts, current)
            else:
                current.append(stripped[start:end])
            continue
        if frame.is_top_level and kind == "case_pattern_close":
            current.append(stripped[start:end])
            current = _flush_segment(parts, current)
            continue
        if frame.parent_top_level and kind == "arith_close" and frame.started_at_cmd_start:
            current.append(stripped[start:end])
            current = _flush_segment(parts, current)
            continue
        if frame.is_top_level and kind == "func_body_kw":
            current = _flush_segment(parts, current)
            current.append(stripped[start:end])
            continue
        if frame.is_top_level and kind == "case_esac":
            current = _flush_segment(parts, current)
            current.append(stripped[start:end])
            current = _flush_segment(parts, current)
            continue
        current.append(stripped[start:end])
    _flush_segment(parts, current)
    return parts


def _trim_trailing_chars(out: list[str], count: int) -> None:
    """Remove exactly count trailing characters across buffered string chunks."""
    while count > 0 and out:
        tail = out.pop()
        if len(tail) > count:
            out.append(tail[:-count])
            break
        count -= len(tail)


def _consume_redir_word(stage: str, pos: int) -> tuple[int, str, bool]:
    """Consume one shell operand from pos; return (end_pos, raw_word, had_quotes)."""
    n, k = len(stage), pos
    while k < n and stage[k] in " \t":
        k += 1
    if k >= n or stage[k] in ";&|#\r\n)" or (stage[k] in (">", "<") and stage[k : k + 2] not in (">(", "<(")):
        return k, "", False
    sub = stage[k:]
    had_quotes = False
    end_rel = len(sub)
    for kind, start, end, frame in iter_shell_events(sub):
        if kind == "eof":
            break
        if kind in ("squote_open", "dquote_open", "ansic_open", "escape"):
            had_quotes = True
        if frame.kind != "root":
            continue
        if kind in ("ws", "sep", "pipe", "comment"):
            end_rel = start
            break
        if kind == "text" and sub[start:end] == ")":
            end_rel = start
            break
        if kind == "redir_op" and not (start == 0 and sub.startswith((">(", "<("))):
            end_rel = start
            break
    return k + end_rel, sub[:end_rel], had_quotes


def scan_stage_redirections(stage: str) -> tuple[bool, str]:
    """Scan raw stage outside quotes/subshells for stdout file redirections and strip unquoted redirs."""
    stripped = strip_line_continuations(stage)
    has_stdout_file = False
    out: list[str] = []
    skip_until = 0
    for kind, start, end, frame in iter_shell_events(stripped):
        if kind == "eof":
            break
        if start < skip_until:
            continue
        at_top = frame.kind == "root" or (
            frame.kind == "case" and frame.case_phase == "in_body" and frame.is_top_level
        )
        if frame.is_top_level and kind == "comment":
            continue
        if at_top and kind == "redir_op":
            ch = stripped[start]
            is_amp_redir = stripped.startswith("&>", start)
            is_angle_redir = ch in (">", "<") and stripped[start : start + 2] not in (">(", "<(")
            if is_amp_redir or is_angle_redir:
                fd_start = start
                while is_angle_redir and fd_start > 0 and stripped[fd_start - 1].isdigit():
                    fd_start -= 1
                fd_ok = (
                    is_angle_redir
                    and fd_start < start
                    and (fd_start == 0 or stripped[fd_start - 1] in COMMENT_PRECEDING_CHARS)
                )
                fd_str = stripped[fd_start:start] if fd_ok else ""
                op = next((p for p in _REDIR_OPS if stripped.startswith(p, start)), ch)
                end_pos, word, had_quotes = _consume_redir_word(stripped, start + len(op))
                if word:
                    if fd_str:
                        _trim_trailing_chars(out, len(fd_str))
                    is_fd_dup = op == ">&" and not had_quotes and bool(_RE_FD_DUP_TARGET.match(word))
                    if is_amp_redir or (
                        ch == ">" and not is_fd_dup and fd_str in ("", "1") and (op != ">&" or not fd_str)
                    ):
                        has_stdout_file = True
                    out.append(" ")
                    skip_until = end_pos
                    continue
        out.append(stripped[start:end])
    return has_stdout_file, "".join(out)


def _subshell_placeholder(kind: str, last_non_ws: str) -> str:
    """Return O(1) parent-frame placeholder for an omitted nested subshell or substitution."""
    if kind in ("subshell_open", "brace_group_open"):
        return " "
    return " " if last_non_ws in _SUBSHELL_CMD_START_CHARS else "$(_)"


def _extract_pass_items(
    text: str, seen: set[str], pending: deque[str], queued: set[str]
) -> list[tuple[int, str]]:
    """Run one single-pass linear scan collecting own-frame bodies without copying child subshells."""
    items: list[tuple[int, str]] = []
    buf_stack: list[_BufEntry] = []
    for kind, start, end, frame in iter_shell_events(text):
        if kind == "eof":
            break
        if kind in ("cmd_sub_open", "subshell_open", "proc_sub_open", "brace_group_open"):
            if buf_stack:
                buf_stack[-1].append(_subshell_placeholder(kind, buf_stack[-1].last_non_ws))
            buf_stack.append(_BufEntry(frame))
            continue
        if kind == "arith_open":
            buf_stack.append(_BufEntry(frame))
            continue
        if kind == "arith_close":
            closed = buf_stack.pop().frame
            if buf_stack:
                placeholder = "((_));" if closed.started_at_cmd_start else "$((_))"
                buf_stack[-1].append(placeholder)
            continue
        if kind == "arith_to_cmdsub":
            entry = buf_stack.pop()
            if not (frame.child_count == 1 and not frame.has_outer_content):
                body = "".join(entry.chunks).strip()
                if body and body.strip(";\t \r\n"):
                    items.append((frame.outer_start, body))
                    if any(ch in body for ch in ("(", "{", "`")) and body not in seen and body not in queued:
                        queued.add(body)
                        pending.append(body)
            if buf_stack:
                buf_stack[-1].append(_subshell_placeholder("cmd_sub_open", buf_stack[-1].last_non_ws))
            buf_stack.append(_BufEntry(entry.frame, [" "]))
            continue
        if kind in ("cmd_sub_close", "subshell_close", "proc_sub_close", "brace_close"):
            own_entry = buf_stack.pop()
            if kind == "subshell_close" and buf_stack and buf_stack[-1].frame.hdr_state == "func_ready":
                buf_stack[-1].append("()")
                continue
            if frame.child_count == 1 and not frame.has_outer_content:
                continue
            body = "".join(own_entry.chunks).strip()
            if frame.kind == "brace_group":
                body = body.rstrip(";").strip()
            if body and body.strip(";\t \r\n"):
                items.append((frame.outer_start, body))
            continue
        if kind == "backtick_open":
            if buf_stack:
                buf_stack[-1].append(_subshell_placeholder("backtick_open", buf_stack[-1].last_non_ws))
            continue
        if kind == "backtick_close":
            raw_inner = text[frame.inner_start : frame.close_start].strip()
            if raw_inner:
                unescaped = strip_line_continuations(
                    unescape_backtick_body(raw_inner, in_double_quote=frame.in_dquote)
                ).strip()
                if unescaped:
                    items.append((frame.outer_start, unescaped))
                    if (
                        any(ch in unescaped for ch in ("(", "{", "`"))
                        and unescaped not in seen
                        and unescaped not in queued
                    ):
                        queued.add(unescaped)
                        pending.append(unescaped)
            continue
        if buf_stack and frame.kind != "backtick":
            buf_stack[-1].append(text[start:end])
    return items


def extract_subshells(cmd_str: str) -> list[str]:
    """Extract command bodies from subshells, brace groups, and backticks in linear time."""
    stripped = strip_line_continuations(cmd_str)
    if not any(ch in stripped for ch in ("(", "{", "`")):
        return []
    seen: set[str] = {stripped.strip()}
    queued: set[str] = set(seen)
    ordered: list[str] = []
    pending: deque[str] = deque([stripped])
    while pending:
        text = pending.popleft()
        pass_items = _extract_pass_items(text, seen, pending, queued)
        pass_items.sort(key=lambda item: item[0])
        for _, item in pass_items:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
    return ordered


def split_sub_commands(cmd_str: str) -> list[str]:
    """Split compound shell commands and extract nested subshell command segments."""
    parts = split_compound_command(cmd_str)
    subshells = extract_subshells(cmd_str)
    expanded: list[str] = []
    for sub in subshells:
        expanded.extend(split_compound_command(sub))
    return list(dict.fromkeys(parts + subshells + expanded))
