"""CommonMark-aware lexical scanner for Markdown fences, inline code, HTML comments, and tables."""

from __future__ import annotations

from dataclasses import dataclass
import re

_FENCE_OPEN_RE = re.compile(r"^(`{3,}|~{3,})(.*)$")
_DETAILS_OPEN_RE = re.compile(r"<details(?:\s[^>]*)?>", re.IGNORECASE)
_DETAILS_CLOSE_RE = re.compile(r"</details\s*>", re.IGNORECASE)
_ASCII_PUNCT: frozenset[str] = frozenset(r"""!"#$%&'()*+,-./:;<=>?@[\]^_`{|}~""")


@dataclass(frozen=True)
class ScannedMarkdownLine:
    """Lexical classification of a single Markdown document line."""

    lineno: int
    raw: str
    in_fence: bool
    in_html_comment: bool
    text_no_comment: str
    text_no_code: str
    has_html_comment: bool


def match_fence_open(stripped: str) -> str | None:
    """Return opening fence delimiter run when stripped line opens a fenced code block."""
    match = _FENCE_OPEN_RE.match(stripped)
    if not match:
        return None
    marker, rest = match.group(1), match.group(2)
    return None if marker[0] == "`" and "`" in rest else marker


def is_fence_close(stripped: str, fence_prefix: str) -> bool:
    """Return True when stripped line closes the active fenced code block."""
    return bool(
        stripped
        and stripped.startswith(fence_prefix)
        and not stripped.strip(fence_prefix[0])
    )


def _find_closing_backtick_run(text: str, start: int, run_len: int) -> int:
    """Return start index of the next backtick run with exact length run_len, or -1."""
    total = len(text)
    pos = start
    while pos < total:
        idx = text.find("`", pos)
        if idx == -1:
            return -1
        end = idx
        while end < total and text[end] == "`":
            end += 1
        if end - idx == run_len:
            return idx
        pos = end
    return -1


def strip_inline_code_spans(text: str) -> str:
    """Strip CommonMark inline code spans respecting backslash escapes and exact backtick runs."""
    out: list[str] = []
    idx, total = 0, len(text)
    while idx < total:
        ch = text[idx]
        if ch == "\\" and idx + 1 < total and text[idx + 1] in ("\\", "`"):
            out.append(text[idx : idx + 2])
            idx += 2
            continue
        if ch != "`":
            out.append(ch)
            idx += 1
            continue
        run_end = idx
        while run_end < total and text[run_end] == "`":
            run_end += 1
        run_len = run_end - idx
        close_pos = _find_closing_backtick_run(text, run_end, run_len)
        if close_pos != -1:
            idx = close_pos + run_len
        else:
            out.append(text[idx:run_end])
            idx = run_end
    return "".join(out)


def extract_single_backtick_spans(text: str) -> tuple[str, ...]:
    """Return inner contents of exact single-backtick inline code spans respecting escapes."""
    spans: list[str] = []
    idx, total = 0, len(text)
    while idx < total:
        ch = text[idx]
        if ch == "\\" and idx + 1 < total and text[idx + 1] in ("\\", "`"):
            idx += 2
            continue
        if ch != "`":
            idx += 1
            continue
        run_end = idx
        while run_end < total and text[run_end] == "`":
            run_end += 1
        run_len = run_end - idx
        close_pos = _find_closing_backtick_run(text, run_end, run_len)
        if close_pos != -1:
            if run_len == 1:
                spans.append(text[run_end:close_pos])
            idx = close_pos + run_len
        else:
            idx = run_end
    return tuple(spans)


def _scan_non_fence_line(
    raw: str, comment_open: bool
) -> tuple[str, str, bool, bool, bool]:
    """Scan one non-fenced Markdown line for HTML comments and inline code spans."""
    no_comment: list[str] = []
    no_code: list[str] = []
    idx, total = 0, len(raw)
    has_html_comment = False
    saw_comment = comment_open

    while idx < total:
        if comment_open:
            close_pos = raw.find("-->", idx)
            if close_pos == -1:
                idx = total
                break
            idx = close_pos + 3
            comment_open = False
            continue

        ch = raw[idx]
        if ch == "\\" and idx + 1 < total and raw[idx + 1] in _ASCII_PUNCT:
            pair = raw[idx : idx + 2]
            no_comment.append(pair)
            no_code.append(pair)
            idx += 2
            continue

        if ch == "`":
            run_end = idx
            while run_end < total and raw[run_end] == "`":
                run_end += 1
            run_len = run_end - idx
            close_pos = _find_closing_backtick_run(raw, run_end, run_len)
            if close_pos != -1:
                no_comment.append(raw[idx : close_pos + run_len])
                idx = close_pos + run_len
            else:
                ticks = raw[idx:run_end]
                no_comment.append(ticks)
                no_code.append(ticks)
                idx = run_end
            continue

        if raw.startswith("<!--", idx):
            has_html_comment = True
            saw_comment = True
            close_pos = raw.find("-->", idx + 2)
            if close_pos == -1:
                comment_open = True
                idx = total
                break
            idx = close_pos + 3
            continue

        no_comment.append(ch)
        no_code.append(ch)
        idx += 1

    text_no_comment = "".join(no_comment)
    text_no_code = "".join(no_code)
    in_html_comment = saw_comment and not text_no_comment.strip()
    return text_no_comment, text_no_code, comment_open, has_html_comment, in_html_comment


def scan_markdown_document(text: str) -> tuple[ScannedMarkdownLine, ...]:
    """Scan a Markdown document tracking fenced code blocks, inline code, and multiline HTML comments."""
    scanned: list[ScannedMarkdownLine] = []
    fence_prefix: str | None = None
    comment_open = False

    for lineno, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if fence_prefix is not None:
            if is_fence_close(stripped, fence_prefix):
                fence_prefix = None
            scanned.append(
                ScannedMarkdownLine(lineno, raw, True, False, raw, "", False)
            )
            continue

        if not comment_open:
            opened = match_fence_open(stripped)
            if opened is not None:
                fence_prefix = opened
                scanned.append(
                    ScannedMarkdownLine(lineno, raw, True, False, raw, "", False)
                )
                continue

        no_comment, no_code, comment_open, has_comment, in_comment = _scan_non_fence_line(
            raw, comment_open
        )
        scanned.append(
            ScannedMarkdownLine(
                lineno, raw, False, in_comment, no_comment, no_code, has_comment
            )
        )

    return tuple(scanned)


def strip_markdown_html_comments(text: str) -> str:
    """Strip non-fenced, non-inline-code HTML comments while preserving code spans and fences."""
    if not text:
        return ""
    lines = [line.text_no_comment for line in scan_markdown_document(text)]
    joined = "\n".join(lines)
    return f"{joined}\n" if text.endswith("\n") else joined


def split_markdown_table_row_raw(row: str) -> list[str]:
    """Split a Markdown table row into raw un-unescaped cells respecting escapes and exact backticks."""
    body = row.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and (len(body) - 1 - len(body[:-1].rstrip("\\"))) % 2 == 0:
        body = body[:-1]

    cells: list[str] = []
    buf: list[str] = []
    idx, total = 0, len(body)
    while idx < total:
        ch = body[idx]
        if ch == "\\" and idx + 1 < total and body[idx + 1] in _ASCII_PUNCT:
            buf.append(body[idx : idx + 2])
            idx += 2
            continue
        if ch == "`":
            run_end = idx
            while run_end < total and body[run_end] == "`":
                run_end += 1
            run_len = run_end - idx
            close_pos = _find_closing_backtick_run(body, run_end, run_len)
            if close_pos != -1:
                buf.append(body[idx : close_pos + run_len])
                idx = close_pos + run_len
            else:
                buf.append(body[idx:run_end])
                idx = run_end
            continue
        if ch == "|":
            cells.append("".join(buf).strip())
            buf = []
            idx += 1
            continue
        buf.append(ch)
        idx += 1
    cells.append("".join(buf).strip())
    return cells


def unescape_markdown_table_cell(raw_cell: str) -> str:
    """Unescape Markdown backslash escapes outside CommonMark inline code spans."""
    out: list[str] = []
    idx, total = 0, len(raw_cell)
    while idx < total:
        ch = raw_cell[idx]
        if ch == "\\" and idx + 1 < total and raw_cell[idx + 1] in _ASCII_PUNCT:
            out.append(raw_cell[idx + 1])
            idx += 2
            continue
        if ch == "`":
            run_end = idx
            while run_end < total and raw_cell[run_end] == "`":
                run_end += 1
            run_len = run_end - idx
            close_pos = _find_closing_backtick_run(raw_cell, run_end, run_len)
            if close_pos != -1:
                out.append(raw_cell[idx : close_pos + run_len])
                idx = close_pos + run_len
            else:
                out.append(raw_cell[idx:run_end])
                idx = run_end
            continue
        out.append(ch)
        idx += 1
    return "".join(out).strip()


def has_fenced_details_block(text: str) -> bool:
    """Return True when text contains a non-fenced <details> block with a non-empty fenced code block."""
    scanned = scan_markdown_document(text)
    in_details = False
    code_fence_prefix: str | None = None
    cur_fence_has_body = False
    has_valid_block = False

    for sline in scanned:
        if not in_details:
            if sline.in_fence or sline.in_html_comment:
                continue
            if _DETAILS_OPEN_RE.search(sline.text_no_code):
                in_details = not _DETAILS_CLOSE_RE.search(sline.text_no_code)
                code_fence_prefix = None
                cur_fence_has_body = False
                has_valid_block = False
            continue
        if code_fence_prefix is not None:
            stripped_raw = sline.raw.strip()
            if is_fence_close(stripped_raw, code_fence_prefix):
                if cur_fence_has_body:
                    has_valid_block = True
                code_fence_prefix = None
                cur_fence_has_body = False
            elif stripped_raw:
                cur_fence_has_body = True
            continue
        if sline.in_html_comment:
            continue
        if not sline.in_fence and _DETAILS_CLOSE_RE.search(sline.text_no_code):
            if has_valid_block:
                return True
            in_details = False
            has_valid_block = False
            continue
        if sline.in_fence:
            opened = match_fence_open(sline.raw.strip())
            if opened is not None:
                code_fence_prefix = opened
                cur_fence_has_body = False
    return False
