"""Quote-aware shell lexical scanner, comment skipper, compound splitter, and subshell extractor."""

from __future__ import annotations

from collections import deque
import re
import shlex

_COMMENT_PRECEDING_CHARS: str = " \t\n\r;&|()"
_ANSI_C_SIMPLE_ESCAPES: dict[str, str] = {
    "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n",
    "r": "\r", "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?",
}
_HEX_ESC_WIDTHS: dict[str, int] = {"x": 2, "u": 4, "U": 8}
_HEX_CHARS: frozenset[str] = frozenset("0123456789abcdefABCDEF")
_OCT_CHARS: frozenset[str] = frozenset("01234567")
_RE_FD_DUP_TARGET: re.Pattern[str] = re.compile(r"^(?:[0-9]+-?|-)$")
_REDIR_OPS: tuple[str, ...] = ("<<<", "<<-", "&>>", "&>", ">&", ">>", ">|", "<<", "<&", "<>")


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


def skip_word_start_comment(
    text: str, pos: int, quote: str, *, just_escaped: bool = False
) -> int | None:
    """Return index of trailing newline (or end-of-text) when pos begins a word-start '#' comment."""
    if quote != "" or just_escaped or text[pos] != "#":
        return None
    if pos > 0 and text[pos - 1] not in _COMMENT_PRECEDING_CHARS:
        return None
    end_line = text.find("\n", pos)
    return len(text) if end_line == -1 else end_line


def _step_comment_or_quote(
    text: str, pos: int, quote: str, *, just_escaped: bool = False
) -> tuple[str, int, str, bool] | None:
    """Advance past one word-start comment or quoted/escaped unit; return None if unquoted raw."""
    comment_end = skip_word_start_comment(text, pos, quote, just_escaped=just_escaped)
    if comment_end is not None:
        return "comment", comment_end, quote, False
    step = advance_shell_quote(text, pos, quote)
    if step is not None:
        next_pos, next_quote = step
        next_escaped = quote == "" and text[pos] == "\\" and next_quote == ""
        return "quote", next_pos, next_quote, next_escaped
    return None


def has_unclosed_quote(command: str) -> bool:
    """Return True when command ends inside an unclosed quote or dangling unquoted backslash."""
    n, pos, quote, just_escaped = len(command), 0, "", False
    while pos < n:
        step = _step_comment_or_quote(command, pos, quote, just_escaped=just_escaped)
        if step is not None:
            _, pos, quote, just_escaped = step
            continue
        if quote == "" and command[pos] == "\\" and pos + 1 == n:
            return True
        just_escaped = False
        pos += 1
    return quote != ""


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
        return ("\x7f" if ctrl_ch == "?" else chr(ord(ctrl_ch.upper()) ^ 0x40)), idx + 2
    return "\\" + esc, idx + 1


def _decode_ansi_c_literal(body: str) -> str:
    """Decode inner body of a Bash $'...' literal into its runtime string."""
    if "\\" not in body:
        return body
    out: list[str] = []
    pos, n = 0, len(body)
    while pos < n:
        if body[pos] != "\\":
            out.append(body[pos])
            pos += 1
            continue
        decoded, pos = _decode_ansi_c_escape(body, pos + 1)
        out.append(decoded)
    return "".join(out)


def _find_ansi_c_end(text: str, body_start: int) -> int | None:
    """Return index of closing single quote for $'...' starting at body_start, or None."""
    pos, n = body_start, len(text)
    while pos < n:
        ch = text[pos]
        if ch == "\\" and pos + 1 < n:
            pos += 2
            continue
        if ch == "'":
            return pos
        pos += 1
    return None


def _prepare_for_shlex(cmd_str: str) -> str:
    """Strip true word-start '#' comments and normalize unquoted $'...' for shlex."""
    if "#" not in cmd_str and "$'" not in cmd_str:
        return cmd_str
    n, pos, quote, just_escaped = len(cmd_str), 0, "", False
    out: list[str] = []
    while pos < n:
        if quote == "" and cmd_str.startswith("$'", pos):
            end_pos = _find_ansi_c_end(cmd_str, pos + 2)
            if end_pos is not None:
                out.append(shlex.quote(_decode_ansi_c_literal(cmd_str[pos + 2 : end_pos])))
                pos = end_pos + 1
                just_escaped = False
                continue
        step = _step_comment_or_quote(cmd_str, pos, quote, just_escaped=just_escaped)
        if step is not None:
            kind, next_pos, quote, just_escaped = step
            if kind == "quote":
                out.append(cmd_str[pos:next_pos])
            pos = next_pos
            continue
        just_escaped = False
        out.append(cmd_str[pos])
        pos += 1
    return "".join(out)


def tokenize_shell(cmd_str: str) -> list[str]:
    """Tokenize a shell command string safely with word-start comments and ANSI-C literals."""
    prepared = _prepare_for_shlex(cmd_str)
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
    """Split compound shell command into segments while respecting quotes, comments, and |&."""
    if not command:
        return []
    parts: list[str] = []
    current: list[str] = []
    n, pos, quote, just_escaped = len(command), 0, "", False
    while pos < n:
        step = _step_comment_or_quote(command, pos, quote, just_escaped=just_escaped)
        if step is not None:
            kind, next_pos, quote, just_escaped = step
            if kind == "quote":
                current.append(command[pos:next_pos])
            pos = next_pos
            continue
        just_escaped = False
        ch = command[pos]
        if command.startswith(("&&", "||"), pos) or (split_pipes and command.startswith("|&", pos)):
            current = _flush_segment(parts, current)
            pos += 2
            continue
        if command.startswith("|&", pos):
            current.append("|&")
            pos += 2
            continue
        if ch in (";", "\n", "\r") or (split_pipes and ch == "|"):
            current = _flush_segment(parts, current)
            pos += 1
            continue
        if ch == "&" and not command.startswith("&>", pos) and not (pos > 0 and command[pos - 1] in (">", "<")):
            current = _flush_segment(parts, current)
            pos += 1
            continue
        current.append(ch)
        pos += 1
    _flush_segment(parts, current)
    return parts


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


def _unescape_backtick_body(text: str, *, in_double_quote: bool) -> str:
    """Unescape backtick escapes (and double quotes inside double-quoted backticks)."""
    if "\\" not in text:
        return text
    out: list[str] = []
    pos, n = 0, len(text)
    while pos < n:
        if text[pos] == "\\" and pos + 1 < n:
            nxt = text[pos + 1]
            if nxt in ("`", "\\") or (in_double_quote and nxt == '"'):
                out.append(nxt)
                pos += 2
                continue
        out.append(text[pos])
        pos += 1
    return "".join(out)


def _find_balanced_close(text: str, start: int, open_ch: str, close_ch: str) -> int | None:
    """Find matching close delimiter from start while respecting quotes and word-start comments."""
    depth, pos, quote, just_escaped = 1, start, "", False
    n = len(text)
    while pos < n:
        step = _step_comment_or_quote(text, pos, quote, just_escaped=just_escaped)
        if step is not None:
            _, pos, quote, just_escaped = step
            continue
        just_escaped = False
        if text[pos] == open_ch:
            depth += 1
        elif text[pos] == close_ch:
            depth -= 1
            if depth == 0:
                return pos
        pos += 1
    return None


def _find_arithmetic_end(text: str, pos: int) -> int | None:
    """Return closing ')' index of $((...)) starting at pos if balanced as arithmetic, else None."""
    if not text.startswith("$((", pos):
        return None
    inner_close = _find_balanced_close(text, pos + 3, "(", ")")
    if inner_close is not None and inner_close + 1 < len(text) and text[inner_close + 1] == ")":
        return inner_close + 1
    return None


def mask_quoted_literals(command: str, *, max_depth: int = 16) -> str:
    """Mask quoted literals and comments while preserving active subshells up to max_depth."""
    if not command:
        return ""
    n, pos, quote, just_escaped = len(command), 0, "", False
    out: list[str] = []
    while pos < n:
        ch = command[pos]
        if quote == '"' and max_depth > 0:
            if ch == "$" and pos + 1 < n and command[pos + 1] == "(":
                end_pos = _find_balanced_close(command, pos + 2, "(", ")")
                if end_pos is not None:
                    inner = mask_quoted_literals(command[pos + 2 : end_pos], max_depth=max_depth - 1)
                    out.append("$(" + inner + ")")
                    pos = end_pos + 1
                    just_escaped = False
                    continue
            if ch == "`":
                end_pos = _find_unescaped_backtick_end(command, pos + 1)
                if end_pos is not None:
                    unescaped = _unescape_backtick_body(command[pos + 1 : end_pos], in_double_quote=True)
                    out.append("`" + mask_quoted_literals(unescaped, max_depth=max_depth - 1) + "`")
                    pos = end_pos + 1
                    just_escaped = False
                    continue
        step = _step_comment_or_quote(command, pos, quote, just_escaped=just_escaped)
        if step is not None:
            kind, next_pos, next_quote, just_escaped = step
            if kind == "comment":
                out.append(_blank_preserving_newlines(command[pos:next_pos]))
            elif (not quote and next_quote) or (quote and not next_quote):
                out.append(command[pos:next_pos])
            elif not quote and ch == "\\":
                escaped_ch = command[pos + 1]
                out.append(" " + escaped_ch if escaped_ch in ("\n", "\r") else "__")
            else:
                out.append(_blank_preserving_newlines(command[pos:next_pos]))
            pos, quote = next_pos, next_quote
            continue
        just_escaped = False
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
    n, i, quote, just_escaped, has_stdout_file = len(stage), 0, "", False, False
    out: list[str] = []
    while i < n:
        step = _step_comment_or_quote(stage, i, quote, just_escaped=just_escaped)
        if step is not None:
            kind, next_i, quote, just_escaped = step
            if kind == "quote":
                out.append(stage[i:next_i])
            i = next_i
            continue
        just_escaped = False
        ch = stage[i]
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


def _scan_subshells_once(text: str, *, allow_bare_groups: bool = True) -> list[tuple[str, bool]]:
    """Extract immediate subshell bodies from text as (body, bare_groups_allowed) pairs."""
    items: list[tuple[str, bool]] = []
    n, pos, quote, just_escaped = len(text), 0, "", False
    while pos < n:
        ch = text[pos]
        if quote in ("", '"'):
            arith_end = _find_arithmetic_end(text, pos)
            if arith_end is not None:
                arith_inner = text[pos + 3 : arith_end - 1].strip()
                if arith_inner and ("$(" in arith_inner or "`" in arith_inner):
                    items.append((arith_inner, False))
                pos, just_escaped = arith_end + 1, False
                continue
            if ch == "$" and pos + 1 < n and text[pos + 1] == "(":
                end_pos = _find_balanced_close(text, pos + 2, "(", ")")
                if end_pos is not None:
                    body = text[pos + 2 : end_pos].strip()
                    if body:
                        items.append((body, True))
                    pos, just_escaped = end_pos + 1, False
                    continue
            if ch == "`":
                end_pos = _find_unescaped_backtick_end(text, pos + 1)
                if end_pos is not None:
                    raw_inner = text[pos + 1 : end_pos].strip()
                    if raw_inner:
                        items.append((_unescape_backtick_body(raw_inner, in_double_quote=(quote == '"')), True))
                    pos, just_escaped = end_pos + 1, False
                    continue
        step = _step_comment_or_quote(text, pos, quote, just_escaped=just_escaped)
        if step is not None:
            _, pos, quote, just_escaped = step
            continue
        just_escaped = False
        is_brace = (
            ch == "{"
            and (pos == 0 or text[pos - 1] in " \t;&|\r\n(")
            and pos + 1 < n
            and text[pos + 1] in " \t\r\n"
        )
        if quote == "" and allow_bare_groups and (ch == "(" or is_brace):
            end_pos = _find_balanced_close(text, pos + 1, ch, ")" if ch == "(" else "}")
            if end_pos is not None:
                inner = text[pos + 1 : end_pos].strip()
                body = inner.rstrip(";") if ch == "{" else inner
                if body:
                    items.append((body, True))
                pos = end_pos + 1
                continue
        pos += 1
    return items


def extract_subshells(cmd_str: str, *, max_depth: int = 16) -> list[str]:
    """Extract command expressions iteratively from subshells, brace groups, and backticks."""
    if max_depth <= 0 or not any(ch in cmd_str for ch in ("(", "{", "`")):
        return []
    target = cmd_str.strip()
    seen: set[str] = {target}
    ordered: list[str] = []
    queue: deque[tuple[str, int, bool]] = deque([(cmd_str, 0, True)])
    while queue:
        text, depth, allow_bare = queue.popleft()
        if depth >= max_depth:
            continue
        for child, child_bare in _scan_subshells_once(text, allow_bare_groups=allow_bare):
            if child not in seen:
                seen.add(child)
                if child_bare:
                    ordered.append(child)
                if any(ch in child for ch in ("(", "{", "`")):
                    queue.append((child, depth + 1, child_bare))
    return ordered


def split_sub_commands(cmd_str: str) -> list[str]:
    """Split compound shell commands and extract nested subshell command segments."""
    parts = split_compound_command(cmd_str)
    subshells = extract_subshells(cmd_str)
    expanded: list[str] = []
    for sub in subshells:
        expanded.extend(split_compound_command(sub))
    return list(dict.fromkeys(parts + subshells + expanded))
