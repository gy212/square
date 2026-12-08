"""Single-pass explicit-stack shell lexical frame scanner emitting span events."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
import re

COMMENT_PRECEDING_CHARS: str = " \t\n\r;&|()"
_CMD_PREFIX_KEYWORDS: frozenset[str] = frozenset({"if", "then", "elif", "else", "while", "until", "do", "!", "time"})
_FUNC_BODY_PREFIX_KEYWORDS: frozenset[str] = frozenset({"if", "while", "until"})
_CLOSING_COMPOUND_KEYWORDS: frozenset[str] = frozenset({"fi", "done"})
_RE_NON_WS: re.Pattern[str] = re.compile(r"[^ \t]")
_RE_DQUOTE_SPECIAL: re.Pattern[str] = re.compile(r'[\\"$`]')
_RE_ANSIC_SPECIAL: re.Pattern[str] = re.compile(r"[\\']")
_RE_BACKTICK_SPECIAL: re.Pattern[str] = re.compile(r"[\\`]")
_RE_PARAM_SPECIAL: re.Pattern[str] = re.compile(r"[\\}$`\"']")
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
    started_at_cmd_start: bool = False
    in_dquote: bool = False
    is_localized: bool = False
    paren_depth: int = 0
    case_phase: str = ""
    pattern_start: bool = False
    pattern_paren_depth: int = 0
    hdr_state: str = ""
    child_count: int = 0
    has_outer_content: bool = False
    close_start: int = 0


def _is_bare_word_at(text: str, pos: int, word: str, follow_chars: str) -> bool:
    """Return True when bare word matches at pos and is followed by EOF or one of follow_chars."""
    end = pos + len(word)
    return text.startswith(word, pos) and (end == len(text) or text[end] in follow_chars)


class _ShellScanner:
    """Single-pass explicit-stack lexical scanner emitting span events."""

    def __init__(self, text: str) -> None:
        self.text, self.n, self.pos = text, len(text), 0
        self.just_escaped, self.dangling_backslash = False, False
        self.after_word_close, self.last_effective_char = False, ""
        self.subshell_depth = 0
        self._queued: deque[tuple[str, int, int, LexFrame]] = deque()
        self.stack: list[LexFrame] = [LexFrame("root", 0, 0, is_top_level=True)]

    def _mark_content(self, frame: LexFrame) -> None:
        frame.at_cmd_start, frame.has_outer_content, frame.hdr_state = False, True, ""
        if frame.kind == "case" and frame.case_phase == "in_pattern":
            frame.pattern_start = False

    def _mark_cmd_boundary(self, frame: LexFrame, *, outer: bool = True) -> None:
        frame.at_cmd_start, frame.hdr_state = True, ""
        if outer:
            frame.has_outer_content = True

    def _propagate_close(self, closed: LexFrame) -> None:
        parent = self.stack[-1]
        if closed.kind in ("cmd_sub", "subshell", "proc_sub", "brace_group", "backtick"):
            if (
                closed.kind == "subshell"
                and parent.hdr_state == "func_parens"
                and not closed.has_outer_content
                and closed.child_count == 0
            ):
                parent.hdr_state, parent.at_cmd_start = "func_ready", False
                return
            parent.hdr_state = ""
            if parent.kind in ("cmd_sub", "subshell", "proc_sub", "brace_group", "dquote"):
                parent.child_count += 1
            parent.at_cmd_start = closed.kind == "brace_group" or (
                closed.kind == "subshell" and closed.started_at_cmd_start
            )
        elif closed.kind == "dquote":
            is_pure_sub = (
                parent.kind in ("cmd_sub", "subshell", "proc_sub", "brace_group")
                and closed.child_count == 1
                and not closed.has_outer_content
            )
            if is_pure_sub:
                parent.child_count += 1
                parent.at_cmd_start, parent.hdr_state = False, ""
            else:
                self._mark_content(parent)
        elif closed.kind == "case" or (closed.kind == "arith" and closed.started_at_cmd_start):
            self._mark_cmd_boundary(parent)
        else:
            self._mark_content(parent)

    def _emit_one(self, kind: str, frame: LexFrame, width: int = 1) -> tuple[str, int, int, LexFrame]:
        start = self.pos
        self.pos = start + width
        return kind, start, self.pos, frame

    def _push(
        self, kind: str, width: int, *, parent_top_level: bool = False,
        started_at_cmd_start: bool = False, in_dquote: bool = False, is_localized: bool = False,
    ) -> tuple[str, int, int, LexFrame]:
        start = self.pos
        child = LexFrame(
            kind, start, start + width, parent_top_level=parent_top_level,
            started_at_cmd_start=started_at_cmd_start, in_dquote=in_dquote, is_localized=is_localized,
        )
        self.stack.append(child)
        if kind in ("cmd_sub", "subshell", "proc_sub"):
            self.subshell_depth += 1
        self.pos = start + width
        return f"{kind}_open", start, self.pos, child

    def _pop(self, event: str, width: int) -> tuple[str, int, int, LexFrame]:
        frame = self.stack.pop()
        if frame.kind in ("cmd_sub", "subshell", "proc_sub"):
            self.subshell_depth -= 1
        start = self.pos
        frame.close_start, self.pos = start, start + width
        self._propagate_close(frame)
        return event, start, self.pos, frame

    def _skip_line_conts(self, idx: int) -> tuple[int, list[tuple[int, int]]]:
        conts: list[tuple[int, int]] = []
        text, n = self.text, self.n
        while idx < n and text[idx] == "\\":
            if idx + 1 < n and text[idx + 1] == "\n":
                conts.append((idx, idx + 2))
                idx += 2
            elif idx + 2 < n and text[idx + 1 : idx + 3] == "\r\n":
                conts.append((idx, idx + 3))
                idx += 3
            else:
                break
        return idx, conts

    def _emit_backslash(self, event_kind: str, frame: LexFrame) -> tuple[str, int, int, LexFrame]:
        pos, n, text = self.pos, self.n, self.text
        if pos + 1 < n and text[pos + 1] == "\n":
            return self._emit_one("line_cont", frame, 2)
        if pos + 2 < n and text[pos + 1 : pos + 3] == "\r\n":
            return self._emit_one("line_cont", frame, 3)
        width = 2 if pos + 1 < n else 1
        if width == 1:
            self.dangling_backslash = True
        if event_kind == "escape":
            self._mark_content(frame)
        return self._emit_one(event_kind, frame, width)

    def _match_dollar_continued(
        self, allow_single: bool, allow_double: bool
    ) -> tuple[str, int, bool, list[tuple[int, int]]] | None:
        pos, n, text = self.pos, self.n, self.text
        p1, conts = self._skip_line_conts(pos + 1)
        if p1 >= n:
            return None
        ch1 = text[p1]
        if ch1 == "(":
            p2, conts2 = self._skip_line_conts(p1 + 1)
            if p2 < n and text[p2] == "(" and (conts or conts2):
                return "arith", p2 + 1, False, conts + conts2
            return ("cmd_sub", p1 + 1, False, conts) if conts else None
        if not conts:
            return None
        if ch1 == "{":
            return "param", p1 + 1, False, conts
        if ch1 == "'" and allow_single:
            return "ansic", p1 + 1, False, conts
        if ch1 == '"' and allow_double:
            return "dquote", p1 + 1, True, conts
        return None

    def _try_open(
        self, frame: LexFrame, *, allow_single: bool, allow_double: bool
    ) -> tuple[str, int, int, LexFrame] | None:
        pos, n, text = self.pos, self.n, self.text
        in_dq = frame.kind == "dquote" or (frame.kind == "param" and frame.in_dquote)
        kind, width, is_loc, conts = "", 0, False, []
        if text[pos] == "$" and pos + 1 < n and (
            text[pos + 1] == "\\" or (text[pos + 1] == "(" and pos + 2 < n and text[pos + 2] == "\\")
        ):
            matched = self._match_dollar_continued(allow_single, allow_double)
            if matched is not None:
                kind, open_end, is_loc, conts = matched
                width = open_end - pos
        if not kind:
            for prefix, op_kind, op_width, req_s, req_d in _OPENERS:
                if (req_s and not allow_single) or (req_d and not allow_double):
                    continue
                if text.startswith(prefix, pos):
                    kind, width, is_loc = op_kind, op_width, (prefix == '$"')
                    break
        if not kind:
            return None
        opened = self._push(
            kind, width, parent_top_level=frame.is_top_level,
            in_dquote=(in_dq if kind in ("param", "backtick") else False), is_localized=is_loc,
        )
        for c_start, c_end in conts:
            self._queued.append(("line_cont", c_start, c_end, frame))
        return opened

    def _try_comment(self, frame: LexFrame) -> tuple[str, int, int, LexFrame] | None:
        pos, text = self.pos, self.text
        if self.just_escaped or self.after_word_close or text[pos] != "#":
            return None
        if self.last_effective_char and self.last_effective_char not in COMMENT_PRECEDING_CHARS:
            return None
        end_line = text.find("\n", pos)
        end = self.n if end_line == -1 else end_line
        self.pos = end
        return "comment", pos, end, frame

    def _span(self, kind: str, regex: re.Pattern[str], frame: LexFrame) -> tuple[str, int, int, LexFrame]:
        m = regex.search(self.text, self.pos)
        end = m.start() if m else self.n
        start, self.pos = self.pos, end
        return kind, start, end, frame

    def _char_or_span(
        self, single_chars: str, regex: re.Pattern[str], frame: LexFrame, kind: str, span_kind: str = ""
    ) -> tuple[str, int, int, LexFrame]:
        if self.text[self.pos] in single_chars:
            return self._emit_one(kind, frame)
        return self._span(span_kind or kind, regex, frame)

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
            return self._pop("ansic_close", 1) if ch == "'" else self._span("quote_text", _RE_ANSIC_SPECIAL, frame)
        if ch == "\\":
            return self._emit_backslash("quote_escape", frame)
        if frame.kind == "backtick":
            return self._pop("backtick_close", 1) if ch == "`" else self._span("quote_text", _RE_BACKTICK_SPECIAL, frame)
        if ch == '"':
            return self._pop("dquote_close", 1)
        opened = self._try_open(frame, allow_single=False, allow_double=False)
        if opened is not None:
            return opened
        frame.has_outer_content = True
        return self._char_or_span("$", _RE_DQUOTE_SPECIAL, frame, "quote_text")

    def _step_expansion_frame(self, frame: LexFrame) -> tuple[str, int, int, LexFrame]:
        pos, n, text = self.pos, self.n, self.text
        ch = text[pos]
        if ch == "\\":
            return self._emit_backslash("quote_escape", frame)
        if frame.kind == "param":
            if ch == "}":
                return self._pop("param_close", 1)
            opened = self._try_open(frame, allow_single=not frame.in_dquote, allow_double=True)
            if opened is not None:
                return opened
            return self._char_or_span("$'", _RE_PARAM_SPECIAL, frame, "param_text")
        if ch == "(":
            frame.paren_depth += 1
            return self._emit_one("text", frame)
        if ch == ")":
            if frame.paren_depth > 0:
                frame.paren_depth -= 1
                return self._emit_one("text", frame)
            if pos + 1 < n and text[pos + 1] == ")":
                return self._pop("arith_close", 2)
            if frame.started_at_cmd_start:
                return self._emit_one("text", frame)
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
            self.subshell_depth += 1
            self.pos = pos + 1
            return "arith_to_cmdsub", pos, pos + 1, closed_sub
        opened = self._try_open(frame, allow_single=True, allow_double=True)
        if opened is not None:
            return opened
        return self._char_or_span("$`'\"", _RE_ARITH_SPECIAL, frame, "text")

    def _step_case_header(self, frame: LexFrame) -> tuple[str, int, int, LexFrame] | None:
        pos, text = self.pos, self.text
        ch = text[pos]
        if frame.case_phase == "expect_word":
            if ch in " \t":
                return self._span("ws", _RE_NON_WS, frame)
            if ch in "\n\r;|&)#":
                self.stack.pop()
                return None
            frame.case_phase = "in_word"
        if frame.case_phase == "in_word":
            if ch in " \t\n\r":
                frame.case_phase = "expect_in"
                return self._emit_one("sep", frame) if ch in "\n\r" else self._span("ws", _RE_NON_WS, frame)
            if ch in ";|&)":
                self.stack.pop()
                return None
            if ch == "\\":
                return self._emit_backslash("escape", frame)
            opened = self._try_open(frame, allow_single=True, allow_double=True)
            if opened is not None:
                return opened
            return self._char_or_span("$(", _RE_CASE_WORD_SPECIAL, frame, "text", "word")
        comment = self._try_comment(frame)
        if comment is not None:
            return comment
        if ch in " \t\n\r":
            return self._emit_one("sep", frame) if ch in "\n\r" else self._span("ws", _RE_NON_WS, frame)
        if frame.case_phase == "expect_in":
            if _is_bare_word_at(text, pos, "in", " \t\n\r(#;|&)"):
                frame.case_phase, frame.pattern_start, frame.pattern_paren_depth = "in_pattern", True, 0
                return self._emit_one("word", frame, 2)
            self.stack.pop()
            return None
        if ch == "\\":
            frame.pattern_start = False
            return self._emit_backslash("escape", frame)
        if frame.pattern_start and _is_bare_word_at(text, pos, "esac", " \t\n\r;|&)}<>"):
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
        return self._char_or_span("#$", _RE_CASE_PAT_SPECIAL, frame, "text", "word")

    def _step_command_delims(
        self, frame: LexFrame, ch: str, prev_escaped: bool
    ) -> tuple[str, int, int, LexFrame] | None:
        pos, n, text = self.pos, self.n, self.text
        if frame.kind == "case":
            for sep in (";;&", ";;", ";&"):
                if text.startswith(sep, pos):
                    frame.case_phase, frame.pattern_start, frame.pattern_paren_depth = "in_pattern", True, 0
                    frame.at_cmd_start = True
                    return self._emit_one("case_sep", frame, len(sep))
        if text.startswith(("&&", "||"), pos):
            self._mark_cmd_boundary(frame)
            return self._emit_one("sep", frame, 2)
        if text.startswith("|&", pos) or ch == "|":
            self._mark_cmd_boundary(frame)
            return self._emit_one("pipe", frame, 2 if text.startswith("|&", pos) else 1)
        if ch in (";", "\n", "\r"):
            self._mark_cmd_boundary(frame, outer=ch in ("\n", "\r"))
            return self._emit_one("sep", frame)
        if ch == "&":
            if text.startswith("&>", pos) or (self.last_effective_char in (">", "<") and not prev_escaped):
                self._mark_content(frame)
                return self._emit_one("redir_op", frame, 2 if text.startswith("&>", pos) else 1)
            self._mark_cmd_boundary(frame)
            return self._emit_one("sep", frame)
        if ch in (">", "<"):
            self._mark_content(frame)
            return self._emit_one("redir_op", frame)
        if ch == "(":
            if frame.hdr_state == "for_kw" and text.startswith("((", pos):
                frame.hdr_state = ""
                return self._push("arith", 2, parent_top_level=frame.is_top_level, started_at_cmd_start=True)
            if self.last_effective_char in ("<", ">") and not prev_escaped:
                self._mark_content(frame)
                return self._push("proc_sub", 1, parent_top_level=frame.is_top_level)
            was_cmd_start, prev_hdr = frame.at_cmd_start, frame.hdr_state
            self._mark_content(frame)
            if prev_hdr in ("func_cand", "func_name"):
                frame.hdr_state = "func_parens"
            return self._push(
                "subshell",
                1,
                parent_top_level=frame.is_top_level,
                started_at_cmd_start=(was_cmd_start or prev_hdr in ("func_name", "func_ready")),
            )
        if ch == ")":
            if frame.kind in ("cmd_sub", "subshell", "proc_sub"):
                return self._pop(f"{frame.kind}_close", 1)
            if frame.kind == "case" and self.subshell_depth > 0:
                self.stack.pop()
                return None
            self._mark_content(frame)
            return self._emit_one("text", frame)
        can_open_brace = frame.at_cmd_start or frame.hdr_state in ("func_name", "func_ready")
        if ch == "{" and can_open_brace and pos + 1 < n and text[pos + 1] in " \t\r\n":
            frame.at_cmd_start, frame.hdr_state = False, ""
            return self._push("brace_group", 1, parent_top_level=frame.is_top_level)
        if (
            ch == "}"
            and frame.kind == "brace_group"
            and frame.at_cmd_start
            and (pos + 1 == n or text[pos + 1] in " \t\r\n;&|)}<>")
        ):
            return self._pop("brace_close", 1)
        if ch in ("{", "}"):
            self._mark_content(frame)
            return self._emit_one("text", frame)
        return None

    def _step_command_word(self, frame: LexFrame) -> tuple[str, int, int, LexFrame]:
        pos, n, text = self.pos, self.n, self.text
        m = _RE_WORD_END.search(text, pos)
        w_end = m.start() if m else n
        word = text[pos:w_end]
        in_func_body = frame.hdr_state in ("func_name", "func_ready")
        if frame.at_cmd_start and frame.kind == "case" and word == "esac" and (
            w_end == n or text[w_end] in " \t\n\r;|&)}<>"
        ):
            self._pop("case_esac", w_end - pos)
            return "case_esac", pos, w_end, self.stack[-1]
        self.pos = w_end
        ev_kind = "func_body_kw" if in_func_body else "word"
        if frame.at_cmd_start or in_func_body:
            if word == "case" and w_end < n and text[w_end] in " \t":
                self._mark_content(frame)
                child = LexFrame("case", pos, pos, is_top_level=frame.is_top_level, case_phase="expect_word")
                self.stack.append(child)
                return ev_kind, pos, w_end, child
            if word == "for" and (w_end == n or text[w_end] in " \t\n\r("):
                self._mark_content(frame)
                frame.hdr_state = "for_kw"
                return ev_kind, pos, w_end, frame
            if in_func_body and word in _FUNC_BODY_PREFIX_KEYWORDS and (
                w_end == n or text[w_end] in " \t\n\r;|&(#{"
            ):
                self._mark_cmd_boundary(frame)
                return "func_body_kw", pos, w_end, frame
            if frame.at_cmd_start:
                if word in _CLOSING_COMPOUND_KEYWORDS and (w_end == n or text[w_end] in " \t\n\r;|&)<>"):
                    frame.has_outer_content, frame.hdr_state = True, ""
                    return "word", pos, w_end, frame
                if frame.hdr_state == "time_opts" and word in ("-p", "--") and (
                    w_end == n or text[w_end] in " \t\n\r;|&(#{"
                ):
                    frame.hdr_state = "time_opts" if word == "-p" else ""
                    return "word", pos, w_end, frame
                if word in _CMD_PREFIX_KEYWORDS and (w_end == n or text[w_end] in " \t\n\r;|&(#{"):
                    frame.has_outer_content = True
                    frame.hdr_state = "time_opts" if word == "time" else ""
                    return "word", pos, w_end, frame
                self._mark_content(frame)
                frame.hdr_state = "func_kw" if (word == "function" and w_end < n and text[w_end] in " \t") else "func_cand"
                return "word", pos, w_end, frame
        prev_hdr = frame.hdr_state
        self._mark_content(frame)
        if prev_hdr == "func_kw" and (w_end == n or text[w_end] in " \t\n\r("):
            frame.hdr_state = "func_name"
        return "word", pos, w_end, frame

    def _step_command_frame(self, frame: LexFrame) -> tuple[str, int, int, LexFrame] | None:
        ch = self.text[self.pos]
        comment = self._try_comment(frame)
        if comment is not None:
            return comment
        prev_escaped = self.just_escaped
        if ch == "\\":
            return self._emit_backslash("escape", frame)
        if ch in " \t":
            return self._span("ws", _RE_NON_WS, frame)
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
        return self._step_command_word(frame)

    def _record_event(self, ev: tuple[str, int, int, LexFrame]) -> tuple[str, int, int, LexFrame]:
        kind, start, end, frame = ev
        if kind != "line_cont":
            if end > start:
                self.last_effective_char = self.text[end - 1]
            self.after_word_close = kind in ("cmd_sub_close", "proc_sub_close") or (
                kind == "arith_close" and not frame.started_at_cmd_start
            )
            self.just_escaped = kind == "escape" and (end - start == 2)
        return ev

    def iter_events(self) -> Iterator[tuple[str, int, int, LexFrame]]:
        """Yield lexical events across the entire input string in linear time."""
        while self._queued or self.pos < self.n:
            if self._queued:
                yield self._record_event(self._queued.popleft())
                continue
            top = self.stack[-1]
            if top.kind in ("squote", "ansic", "backtick", "dquote"):
                yield self._record_event(self._step_quote_frame(top))
            elif top.kind in ("param", "arith"):
                yield self._record_event(self._step_expansion_frame(top))
            elif top.kind == "case" and top.case_phase != "in_body":
                ev = self._step_case_header(top)
                if ev is not None:
                    yield self._record_event(ev)
            else:
                ev = self._step_command_frame(top)
                if ev is not None:
                    yield self._record_event(ev)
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
