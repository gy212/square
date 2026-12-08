"""Single-pass explicit-stack shell frame scanner, subshell extractor, and literal masker."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import re

COMMENT_PRECEDING_CHARS: str = " \t\n\r;&|()"
_CMD_PREFIX_KEYWORDS: frozenset[str] = frozenset(
    {"if", "then", "elif", "else", "while", "until", "do", "!", "time"}
)
_RE_DQUOTE_SPECIAL: re.Pattern[str] = re.compile(r'[\\"$`]')
_RE_ANSIC_SPECIAL: re.Pattern[str] = re.compile(r"[\\']")
_RE_BACKTICK_SPECIAL: re.Pattern[str] = re.compile(r"[\\`]")
_RE_PARAM_SPECIAL: re.Pattern[str] = re.compile(r"[\\{}$`\"']")
_RE_ARITH_SPECIAL: re.Pattern[str] = re.compile(r"[\\()$`'\"]")
_RE_CASE_WORD_SPECIAL: re.Pattern[str] = re.compile(r"[ \t\n\r\\'$`();&|\"]")
_RE_CASE_PAT_SPECIAL: re.Pattern[str] = re.compile(r"[ \t\n\r#\\'$`()\"]")
_RE_WORD_END: re.Pattern[str] = re.compile(r"[ \t\n\r#\\'$`();&|{}\"><]")
_OPENERS: tuple[tuple[str, str, int, bool, bool], ...] = (
    ("$((", "arith", 3, False, False),
    ("$(", "cmd_sub", 2, False, False),
    ("${", "param", 2, False, False),
    ("$'", "ansic", 2, True, False),
    ('$"', "dquote", 2, False, True),
    ("`", "backtick", 1, False, False),
    ("'", "squote", 1, True, False),
    ('"', "dquote", 1, False, True),
)


@dataclass(slots=True)
class LexFrame:
    """Explicit stack frame for single-pass shell lexical scanning."""

    kind: str
    outer_start: int
    inner_start: int
    is_top_level: bool = False
    parent_top_level: bool = False
    at_cmd_start: bool = True
    in_dquote: bool = False
    is_localized: bool = False
    paren_depth: int = 0
    brace_depth: int = 0
    case_phase: str = ""
    pattern_start: bool = False
    pattern_paren_depth: int = 0
    hdr_state: str = ""
    child_count: int = 0
    has_outer_content: bool = False
    close_start: int = 0


def _blank_preserving_newlines(text: str) -> str:
    """Replace non-newline characters with spaces while keeping line breaks intact."""
    return "".join(ch if ch in ("\n", "\r") else " " for ch in text)


def unescape_backtick_body(text: str, *, in_double_quote: bool) -> str:
    """Unescape one layer of backtick escapes (and escaped double quotes inside double quotes)."""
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


def _is_bare_word_at(text: str, pos: int, word: str, follow_chars: str) -> bool:
    """Return True when bare word matches at pos and is followed by EOF or one of follow_chars."""
    end = pos + len(word)
    return text.startswith(word, pos) and (end == len(text) or text[end] in follow_chars)


class _ShellScanner:
    """Single-pass explicit-stack lexical scanner emitting span events."""

    def __init__(self, text: str) -> None:
        self.text, self.n, self.pos = text, len(text), 0
        self.just_escaped, self.dangling_backslash = False, False
        self.stack: list[LexFrame] = [LexFrame("root", 0, 0, is_top_level=True)]

    def _mark_content(self, frame: LexFrame) -> None:
        frame.at_cmd_start = False
        frame.has_outer_content = True
        frame.hdr_state = ""
        if frame.kind == "case" and frame.case_phase == "in_pattern":
            frame.pattern_start = False

    def _propagate_close(self, closed: LexFrame) -> None:
        parent = self.stack[-1]
        if closed.kind in ("cmd_sub", "subshell", "brace_group", "backtick"):
            if (
                closed.kind == "subshell"
                and parent.hdr_state == "func_parens"
                and not closed.has_outer_content
                and closed.child_count == 0
            ):
                parent.hdr_state = "func_ready"
                parent.at_cmd_start = False
                return
            parent.hdr_state = ""
            if parent.kind in ("cmd_sub", "subshell", "brace_group", "dquote"):
                parent.child_count += 1
            parent.at_cmd_start = closed.kind == "brace_group"
        elif closed.kind == "dquote":
            is_pure_sub = (
                parent.kind in ("cmd_sub", "subshell", "brace_group")
                and closed.child_count == 1
                and not closed.has_outer_content
            )
            if is_pure_sub:
                parent.child_count += 1
                parent.at_cmd_start = False
                parent.hdr_state = ""
            else:
                self._mark_content(parent)
        elif closed.kind == "case":
            parent.at_cmd_start, parent.has_outer_content = True, True
        else:
            self._mark_content(parent)

    def _emit_one(self, kind: str, frame: LexFrame, width: int = 1) -> tuple[str, int, int, LexFrame]:
        start = self.pos
        self.pos = start + width
        return kind, start, self.pos, frame

    def _push(
        self,
        kind: str,
        width: int,
        *,
        parent_top_level: bool = False,
        in_dquote: bool = False,
        is_localized: bool = False,
    ) -> tuple[str, int, int, LexFrame]:
        start = self.pos
        child = LexFrame(
            kind,
            start,
            start + width,
            parent_top_level=parent_top_level,
            in_dquote=in_dquote,
            is_localized=is_localized,
        )
        self.stack.append(child)
        self.pos = start + width
        return f"{kind}_open", start, self.pos, child

    def _pop(self, event: str, width: int) -> tuple[str, int, int, LexFrame]:
        frame = self.stack.pop()
        start = self.pos
        frame.close_start = start
        self.pos = start + width
        self._propagate_close(frame)
        return event, start, self.pos, frame

    def _emit_backslash(self, event_kind: str, frame: LexFrame) -> tuple[str, int, int, LexFrame]:
        pos, n, text = self.pos, self.n, self.text
        if pos + 1 < n and text[pos + 1] == "\n":
            self.just_escaped = False
            return self._emit_one("line_cont", frame, 2)
        if pos + 2 < n and text[pos + 1 : pos + 3] == "\r\n":
            self.just_escaped = False
            return self._emit_one("line_cont", frame, 3)
        width = 2 if pos + 1 < n else 1
        if width == 1:
            self.dangling_backslash = True
        self.just_escaped = event_kind == "escape" and width == 2
        if event_kind == "escape":
            self._mark_content(frame)
        return self._emit_one(event_kind, frame, width)

    def _try_open(
        self, frame: LexFrame, *, allow_single: bool, allow_double: bool
    ) -> tuple[str, int, int, LexFrame] | None:
        pos, text = self.pos, self.text
        in_dq = frame.kind == "dquote" or (frame.kind == "param" and frame.in_dquote)
        for prefix, kind, width, req_s, req_d in _OPENERS:
            if (req_s and not allow_single) or (req_d and not allow_double):
                continue
            if text.startswith(prefix, pos):
                return self._push(
                    kind,
                    width,
                    parent_top_level=frame.is_top_level,
                    in_dquote=(in_dq if kind in ("param", "backtick") else False),
                    is_localized=(prefix == '$"'),
                )
        return None

    def _try_comment(self, frame: LexFrame) -> tuple[str, int, int, LexFrame] | None:
        pos, text = self.pos, self.text
        if self.just_escaped or text[pos] != "#":
            return None
        if pos > 0 and text[pos - 1] not in COMMENT_PRECEDING_CHARS:
            return None
        end_line = text.find("\n", pos)
        end = self.n if end_line == -1 else end_line
        self.pos, self.just_escaped = end, False
        return "comment", pos, end, frame

    def _span(self, kind: str, regex: re.Pattern[str], frame: LexFrame) -> tuple[str, int, int, LexFrame]:
        m = regex.search(self.text, self.pos)
        end = m.start() if m else self.n
        start, self.pos = self.pos, end
        return kind, start, end, frame

    def _step_quote_frame(self, frame: LexFrame) -> tuple[str, int, int, LexFrame]:
        pos, n, text = self.pos, self.n, self.text
        ch = text[pos]
        if frame.kind == "squote":
            end = text.find("'", pos)
            if end == -1 or end > pos:
                target = n if end == -1 else end
                self.pos = target
                return "quote_text", pos, target, frame
            return self._pop("squote_close", 1)
        if frame.kind == "ansic":
            if ch == "\\":
                width = 2 if pos + 1 < n else 1
                self.dangling_backslash = self.dangling_backslash or width == 1
                return self._emit_one("quote_escape", frame, width)
            if ch == "'":
                return self._pop("ansic_close", 1)
            return self._span("quote_text", _RE_ANSIC_SPECIAL, frame)
        if frame.kind == "backtick":
            if ch == "\\":
                return self._emit_backslash("quote_escape", frame)
            return self._pop("backtick_close", 1) if ch == "`" else self._span("quote_text", _RE_BACKTICK_SPECIAL, frame)
        if ch == "\\":
            return self._emit_backslash("quote_escape", frame)
        if ch == '"':
            return self._pop("dquote_close", 1)
        opened = self._try_open(frame, allow_single=False, allow_double=False)
        if opened is not None:
            return opened
        frame.has_outer_content = True
        if ch == "$":
            return self._emit_one("quote_text", frame)
        return self._span("quote_text", _RE_DQUOTE_SPECIAL, frame)

    def _step_expansion_frame(self, frame: LexFrame) -> tuple[str, int, int, LexFrame]:
        pos, n, text = self.pos, self.n, self.text
        ch = text[pos]
        if ch == "\\":
            return self._emit_backslash("quote_escape", frame)
        if frame.kind == "param":
            if ch == "{":
                frame.brace_depth += 1
                return self._emit_one("param_text", frame)
            if ch == "}":
                if frame.brace_depth > 0:
                    frame.brace_depth -= 1
                    return self._emit_one("param_text", frame)
                return self._pop("param_close", 1)
            opened = self._try_open(frame, allow_single=not frame.in_dquote, allow_double=True)
            if opened is not None:
                return opened
            return self._emit_one("param_text", frame) if ch in ("$", "'") else self._span("param_text", _RE_PARAM_SPECIAL, frame)
        if ch == "(":
            frame.paren_depth += 1
            return self._emit_one("text", frame)
        if ch == ")":
            if frame.paren_depth > 0:
                frame.paren_depth -= 1
                return self._emit_one("text", frame)
            if pos + 1 < n and text[pos + 1] == ")":
                return self._pop("arith_close", 2)
            closed_sub = LexFrame(
                "subshell",
                frame.outer_start + 1,
                frame.inner_start,
                child_count=frame.child_count,
                has_outer_content=frame.has_outer_content,
                close_start=pos,
            )
            frame.kind, frame.inner_start = "cmd_sub", frame.outer_start + 2
            frame.child_count, frame.has_outer_content = 1, False
            self.pos = pos + 1
            return "arith_to_cmdsub", pos, pos + 1, closed_sub
        opened = self._try_open(frame, allow_single=True, allow_double=True)
        if opened is not None:
            return opened
        return self._emit_one("text", frame) if ch in ("$", "`", "'", '"') else self._span("text", _RE_ARITH_SPECIAL, frame)

    def _step_case_header(self, frame: LexFrame) -> tuple[str, int, int, LexFrame] | None:
        pos, text = self.pos, self.text
        ch = text[pos]
        if frame.case_phase == "expect_word":
            if ch in " \t":
                return self._emit_one("ws", frame)
            if ch in "\n\r;|&)#":
                self.stack.pop()
                return None
            frame.case_phase = "in_word"
        if frame.case_phase == "in_word":
            if ch in " \t\n\r":
                frame.case_phase = "expect_in"
                return self._emit_one("sep" if ch in "\n\r" else "ws", frame)
            if ch in ";|&)":
                self.stack.pop()
                return None
            if ch == "\\":
                return self._emit_backslash("escape", frame)
            opened = self._try_open(frame, allow_single=True, allow_double=True)
            if opened is not None:
                return opened
            return self._emit_one("text", frame) if ch in ("$", "(") else self._span("word", _RE_CASE_WORD_SPECIAL, frame)
        comment = self._try_comment(frame)
        if comment is not None:
            return comment
        if ch in " \t\n\r":
            return self._emit_one("sep" if ch in "\n\r" else "ws", frame)
        if frame.case_phase == "expect_in":
            if _is_bare_word_at(text, pos, "in", " \t\n\r(#;|&)"):
                frame.case_phase, frame.pattern_start, frame.pattern_paren_depth = "in_pattern", True, 0
                return self._emit_one("word", frame, 2)
            self.stack.pop()
            return None
        if ch == "\\":
            frame.pattern_start = False
            return self._emit_backslash("escape", frame)
        if frame.pattern_start and _is_bare_word_at(text, pos, "esac", " \t\n\r;|&)}"):
            self._pop("case_esac", 4)
            return "case_esac", pos, pos + 4, self.stack[-1]
        if frame.pattern_start and ch == "(":
            frame.pattern_start = False
            return self._emit_one("case_pattern_open", frame)
        if ch == "(":
            frame.pattern_start = False
            frame.pattern_paren_depth += 1
            return self._emit_one("text", frame)
        if ch == ")":
            if frame.pattern_paren_depth > 0:
                frame.pattern_paren_depth -= 1
                return self._emit_one("text", frame)
            frame.case_phase, frame.at_cmd_start = "in_body", True
            return self._emit_one("case_pattern_close", frame)
        frame.pattern_start = False
        opened = self._try_open(frame, allow_single=True, allow_double=True)
        if opened is not None:
            return opened
        return self._emit_one("text", frame) if ch in ("#", "$") else self._span("word", _RE_CASE_PAT_SPECIAL, frame)

    def _step_command_delims(
        self, frame: LexFrame, ch: str, prev_escaped: bool
    ) -> tuple[str, int, int, LexFrame] | None:
        pos, n, text = self.pos, self.n, self.text
        if frame.kind == "case":
            for sep in (";;&", ";;", ";&"):
                if text.startswith(sep, pos):
                    frame.case_phase = "in_pattern"
                    frame.pattern_start, frame.pattern_paren_depth, frame.at_cmd_start = True, 0, True
                    return self._emit_one("case_sep", frame, len(sep))
        if text.startswith(("&&", "||"), pos):
            frame.at_cmd_start, frame.has_outer_content, frame.hdr_state = True, True, ""
            return self._emit_one("sep", frame, 2)
        if text.startswith("|&", pos) or ch == "|":
            frame.at_cmd_start, frame.has_outer_content, frame.hdr_state = True, True, ""
            return self._emit_one("pipe", frame, 2 if text.startswith("|&", pos) else 1)
        if ch in (";", "\n", "\r"):
            frame.at_cmd_start, frame.hdr_state = True, ""
            if ch in ("\n", "\r"):
                frame.has_outer_content = True
            return self._emit_one("sep", frame)
        if ch == "&":
            if text.startswith("&>", pos) or (pos > 0 and text[pos - 1] in (">", "<") and not prev_escaped):
                self._mark_content(frame)
                return self._emit_one("redir_op", frame, 2 if text.startswith("&>", pos) else 1)
            frame.at_cmd_start, frame.has_outer_content, frame.hdr_state = True, True, ""
            return self._emit_one("sep", frame)
        if ch in (">", "<"):
            self._mark_content(frame)
            return self._emit_one("redir_op", frame)
        if ch == "(":
            prev_hdr = frame.hdr_state
            self._mark_content(frame)
            if prev_hdr in ("func_cand", "func_name"):
                frame.hdr_state = "func_parens"
            return self._push("subshell", 1)
        if ch == ")":
            if frame.kind in ("cmd_sub", "subshell"):
                return self._pop(f"{frame.kind}_close", 1)
            if frame.kind == "case" and any(f.kind in ("cmd_sub", "subshell") for f in self.stack):
                self.stack.pop()
                return None
            self._mark_content(frame)
            return self._emit_one("text", frame)
        can_open_brace = frame.at_cmd_start or frame.hdr_state in ("func_name", "func_ready")
        if ch == "{" and can_open_brace and pos + 1 < n and text[pos + 1] in " \t\r\n":
            frame.at_cmd_start, frame.hdr_state = False, ""
            return self._push("brace_group", 1)
        if ch == "}" and frame.kind == "brace_group" and frame.at_cmd_start and (
            pos + 1 == n or text[pos + 1] in " \t\r\n;&|)}"
        ):
            return self._pop("brace_close", 1)
        if ch in ("{", "}"):
            self._mark_content(frame)
            return self._emit_one("text", frame)
        return None

    def _step_command_frame(self, frame: LexFrame) -> tuple[str, int, int, LexFrame] | None:
        pos, n, text = self.pos, self.n, self.text
        ch = text[pos]
        comment = self._try_comment(frame)
        if comment is not None:
            return comment
        prev_escaped = self.just_escaped
        self.just_escaped = False
        if ch == "\\":
            return self._emit_backslash("escape", frame)
        if ch in " \t":
            return self._emit_one("ws", frame)
        opened = self._try_open(frame, allow_single=True, allow_double=True)
        if opened is not None:
            frame.at_cmd_start, frame.hdr_state = False, ""
            if opened[0] not in ("cmd_sub_open", "backtick_open") and not (
                opened[0] == "dquote_open" and not opened[3].is_localized
            ):
                frame.has_outer_content = True
            return opened
        delim = self._step_command_delims(frame, ch, prev_escaped)
        if delim is not None or self.stack[-1] is not frame:
            return delim
        if ch in ("#", "$"):
            self._mark_content(frame)
            return self._emit_one("text", frame)
        m = _RE_WORD_END.search(text, pos)
        w_end = m.start() if m else n
        word = text[pos:w_end]
        if frame.at_cmd_start:
            if frame.kind == "case" and word == "esac" and (
                w_end == n or text[w_end] in " \t\n\r;|&)}"
            ):
                self._pop("case_esac", w_end - pos)
                return "case_esac", pos, w_end, self.stack[-1]
            if word == "case" and w_end < n and text[w_end] in " \t":
                self._mark_content(frame)
                child = LexFrame("case", pos, pos, is_top_level=frame.is_top_level, case_phase="expect_word")
                self.stack.append(child)
                self.pos = w_end
                return "word", pos, w_end, child
            if frame.hdr_state == "time_opts" and word in ("-p", "--") and (
                w_end == n or text[w_end] in " \t\n\r;|&(#{"
            ):
                frame.hdr_state = "time_opts" if word == "-p" else ""
                self.pos = w_end
                return "word", pos, w_end, frame
            if word in _CMD_PREFIX_KEYWORDS and (w_end == n or text[w_end] in " \t\n\r;|&(#{"):
                frame.has_outer_content = True
                frame.hdr_state = "time_opts" if word == "time" else ""
                self.pos = w_end
                return "word", pos, w_end, frame
            if word == "function" and w_end < n and text[w_end] in " \t":
                self._mark_content(frame)
                frame.hdr_state = "func_kw"
                self.pos = w_end
                return "word", pos, w_end, frame
            self._mark_content(frame)
            frame.hdr_state = "func_cand"
            self.pos = w_end
            return "word", pos, w_end, frame
        prev_hdr = frame.hdr_state
        self._mark_content(frame)
        if prev_hdr == "func_kw" and (w_end == n or text[w_end] in " \t\n\r("):
            frame.hdr_state = "func_name"
        self.pos = w_end
        return "word", pos, w_end, frame

    def iter_events(self) -> Iterator[tuple[str, int, int, LexFrame]]:
        """Yield lexical events across the entire input string in linear time."""
        while self.pos < self.n:
            top = self.stack[-1]
            if top.kind in ("squote", "ansic", "backtick", "dquote"):
                yield self._step_quote_frame(top)
            elif top.kind in ("param", "arith"):
                yield self._step_expansion_frame(top)
            elif top.kind == "case" and top.case_phase != "in_body":
                ev = self._step_case_header(top)
                if ev is not None:
                    yield ev
            else:
                ev = self._step_command_frame(top)
                if ev is not None:
                    yield ev
        has_open_quote = any(f.kind in ("squote", "dquote", "ansic", "backtick") for f in self.stack)
        yield (
            "eof",
            int(self.dangling_backslash),
            int(has_open_quote),
            LexFrame("eof", self.n, self.n, has_outer_content=len(self.stack) > 1),
        )


def iter_shell_events(text: str) -> Iterator[tuple[str, int, int, LexFrame]]:
    """Yield single-pass explicit-stack shell lexical events for text."""
    return _ShellScanner(text).iter_events()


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
