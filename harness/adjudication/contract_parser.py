"""Structured markdown parser for engineering contracts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_FENCE_OPEN_RE = re.compile(r"^(`{3,}|~{3,})(.*)$")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_ANGLE_PLACEHOLDER_RE = re.compile(
    r"(?<![A-Za-z0-9_])<(?![=\-\s<>])([^<>]*?(?<![=\-\s<>]))>(?![A-Za-z0-9_=])"
)
_DIGIT_RANGE_PREFIX_RE = re.compile(r"^\d+[～~\-]\d+")
_STANDALONE_BACKTICK_ANGLE_RE = re.compile(r"^`([^`]+)`$")
_NONE_DECLARATION_RE = re.compile(r"^(?:无|暂无|none|n/a)(?:[。.,，、；;：:\s—\-]|$|[（(])", re.IGNORECASE)
_PLACEHOLDER_PREFIXES = ("明确指出", "完整列出", "明确列出", "说明核心逻辑", "简述")
_HTML_TAG_NAMES = frozenset({"details", "summary", "br", "code", "pre", "sub", "sup", "a", "p", "div", "span"})
_ASCII_PLACEHOLDER_MARKERS = ("placeholder", "todo", "tbd", "issue", "...", "xxx")
SCOPE_FILE_EXTS = (".py", ".sh", ".json", ".yaml", ".yml", ".toml", ".md", ".txt", ".rst", ".ini", ".cfg")
_COMPARISON_HEADERS = (("验证场景", "当前表现", "预期表现"), ("验证场景", "变更前表现", "变更后表现"))
_ISSUE_TITLE_RE = re.compile(r"^(bug|feat|refactor|perf|docs|test|chore)\(([a-zA-Z0-9_\-/]+)\):\s+(\S.*)$")
_PR_TITLE_RE = re.compile(r"^(feat|fix|refactor|perf|docs|test|chore)\(([a-zA-Z0-9_\-/]+)\):\s+(\S.*)$")
_STAGED_SUFFIX_RE = re.compile(r"\s*\(#(\d+),\s*(\d+)/(\d+)\)$")
_TRACKING_ISSUE_RE = re.compile(r"(?<![A-Za-z0-9_/\\#])#([1-9]\d*)(?![A-Za-z0-9_])")
_H1_HEADING_RE = re.compile(r"^#(?!#)(?:\s+(.*)|\s*)$")
_WIP_TITLE_RE = re.compile(r"(?:^\s*(?:\[WIP\]|\(WIP\)|WIP[\s:：\-])|(?:\[WIP\]|\(WIP\))\s*$|未完成草稿)", re.IGNORECASE)
_WIP_WORD_RE = re.compile(r"(?<![A-Za-z0-9_])WIP(?![A-Za-z0-9_])", re.IGNORECASE)
_PR_TITLE_MAX_BODY_LEN = 35


@dataclass(frozen=True)
class ParsedPRContract:
    """Structured delivery scope, draft state, and tracking metadata from a PR contract."""

    title: str = ""
    delivery_scope: str = ""
    stage_marker: tuple[int, int, int] | None = None
    pr_status: str = ""
    is_wip: bool = False
    has_uncovered_field: bool = False
    uncovered_raw: str = ""
    tracking_issues: tuple[str, ...] = ()

    @property
    def is_staged(self) -> bool:
        """Return True when PR declares staged delivery via field or staged title suffix."""
        if self.delivery_scope == "staged":
            return True
        if self.delivery_scope == "full":
            return False
        return self.stage_marker is not None

    @property
    def is_draft(self) -> bool:
        """Return True when PR status is explicitly Draft."""
        return self.pr_status == "draft"

    @property
    def has_tracking_issue(self) -> bool:
        """Return True when uncovered/retained items bind at least one tracking Issue (#N)."""
        return bool(self.tracking_issues)


def strip_html_comments(text: str) -> str:
    """Remove HTML template guidance comments before parsing contract content."""
    return _HTML_COMMENT_RE.sub("", text)


def is_none_declaration(raw_value: str) -> bool:
    """Return True when a contract field explicitly declares '无' (with optional reason)."""
    cleaned = re.sub(r"^`([^`]+)`", r"\1", raw_value.strip()).strip()
    if not cleaned:
        return False
    if cleaned in ("-", "—"):
        return True
    return bool(_NONE_DECLARATION_RE.match(cleaned))


def _build_key_pattern(key_name: str) -> re.Pattern[str]:
    """Compile bullet key matcher supporting colon outside or inside '**...**'."""
    escaped_key = re.escape(key_name).replace(r"\ /\ ", r"\s*/\s*")
    return re.compile(r"^(\s*)[-*]\s+\*\*\s*" + escaped_key + r"\s*(?:\*\*\s*[：:]|[：:]\s*\*\*)\s*(.*)$")


def _normalize_inline_token(token: str) -> str:
    """Strip markdown links, surrounding backticks, and list markers from a token."""
    unlinked = _MARKDOWN_LINK_RE.sub(r"\1", token).strip()
    return re.sub(r"^[-*]\s+", "", unlinked).strip().strip("`").strip()


def match_fence_open(stripped: str) -> str | None:
    """Return fence delimiter prefix when stripped line opens a fenced code block."""
    match = _FENCE_OPEN_RE.match(stripped)
    if not match:
        return None
    marker, rest = match.group(1), match.group(2)
    return None if marker[0] == "`" and "`" in rest else marker


def is_fence_close(stripped: str, fence_prefix: str) -> bool:
    """Return True when stripped line closes the active fenced code block."""
    return bool(stripped and stripped.startswith(fence_prefix) and not stripped.strip(fence_prefix[0]))


def strip_inline_code_spans(text: str) -> str:
    """Strip CommonMark inline code spans supporting arbitrary matching backtick run lengths."""
    out: list[str] = []
    idx, total = 0, len(text)
    while idx < total:
        if text[idx] != "`":
            out.append(text[idx])
            idx += 1
            continue
        run_end = idx
        while run_end < total and text[run_end] == "`":
            run_end += 1
        run_len = run_end - idx
        search, close_pos = run_end, -1
        while search < total:
            pos = text.find("`" * run_len, search)
            if pos == -1:
                break
            after = pos + run_len
            while after < total and text[after] == "`":
                after += 1
            if after - pos == run_len:
                close_pos = pos
                break
            search = after
        if close_pos != -1:
            idx = close_pos + run_len
        else:
            out.append(text[idx:run_end])
            idx = run_end
    return "".join(out)


def is_template_placeholder(text: str, *, allow_standalone_backtick: bool = False) -> bool:
    """Return True when text contains an unfilled angle-bracket contract placeholder."""
    candidate = text.strip()
    if allow_standalone_backtick:
        tick_match = _STANDALONE_BACKTICK_ANGLE_RE.fullmatch(candidate)
        if tick_match:
            candidate = tick_match.group(1).strip()
    for inner in _ANGLE_PLACEHOLDER_RE.findall(candidate):
        stripped = inner.strip()
        if not stripped:
            continue
        if stripped[0].isdigit() and not _DIGIT_RANGE_PREFIX_RE.match(stripped):
            continue
        lowered = stripped.lower()
        if lowered.startswith(("http://", "https://")):
            continue
        tag_head = lowered.lstrip("/").split()[0].rstrip("/")
        if tag_head in _HTML_TAG_NAMES:
            continue
        if _CJK_RE.search(stripped) or any(m in lowered for m in _ASCII_PLACEHOLDER_MARKERS):
            return True
    return False


def extract_leading_h1_title(text: str) -> tuple[str | None, int | None]:
    """Extract leading '# Title' heading and 1-based line number when present."""
    for idx, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        match = _H1_HEADING_RE.match(stripped)
        if match:
            return (match.group(1) or "").strip(), idx
        return None, None
    return None, None


def extract_contract_field(text: str, key_name: str) -> tuple[bool, str]:
    """Extract raw value (including indented continuation lines) for '- **key_name**：value'."""
    cleaned_text = strip_html_comments(text)
    key_pattern = _build_key_pattern(key_name)
    lines = cleaned_text.splitlines()

    for idx, line in enumerate(lines):
        match = key_pattern.match(line)
        if not match:
            continue

        base_indent = len(match.group(1))
        collected: list[str] = []
        inline_val = match.group(2).strip()
        if inline_val:
            collected.append(inline_val)

        fence_prefix: str | None = None
        fence_indent = 0
        for next_line in lines[idx + 1 :]:
            stripped = next_line.strip()
            next_indent = len(next_line) - len(next_line.lstrip(" \t"))
            if fence_prefix is not None:
                if not stripped:
                    collected.append("")
                    continue
                collected.append(next_line[min(next_indent, fence_indent) :].rstrip())
                if is_fence_close(stripped, fence_prefix):
                    fence_prefix = None
                continue

            if not stripped:
                continue
            if stripped.startswith(("#", "|", "<details")) or next_indent <= base_indent:
                break
            opened_fence = match_fence_open(stripped)
            if opened_fence is not None:
                fence_prefix = opened_fence
                fence_indent = next_indent
            collected.append(stripped)

        return True, "\n".join(collected).strip()

    return False, ""


def strip_contract_field(text: str, key_name: str) -> str:
    """Return text with the specified '- **key_name**：...' block removed."""
    cleaned_text = strip_html_comments(text)
    key_pattern = _build_key_pattern(key_name)
    lines = cleaned_text.splitlines()
    kept: list[str] = []
    skipping = False
    base_indent = 0
    fence_prefix: str | None = None

    for line in lines:
        if not skipping:
            match = key_pattern.match(line)
            if match:
                skipping = True
                base_indent = len(match.group(1))
                fence_prefix = None
                continue
            kept.append(line)
            continue

        stripped = line.strip()
        if fence_prefix is not None:
            if is_fence_close(stripped, fence_prefix):
                fence_prefix = None
            continue

        if not stripped:
            kept.append(line)
            continue
        next_indent = len(line) - len(line.lstrip(" \t"))
        if stripped.startswith(("#", "|", "<details")) or next_indent <= base_indent:
            skipping = False
            kept.append(line)
            continue

        opened_fence = match_fence_open(stripped)
        if opened_fence is not None:
            fence_prefix = opened_fence

    return "\n".join(kept)


def _skip_contract_item(token: str) -> bool:
    """Return True when a parsed contract item is empty, none, or a template placeholder."""
    return (
        not token
        or is_none_declaration(token)
        or any(token.startswith(p) for p in _PLACEHOLDER_PREFIXES)
        or is_template_placeholder(token, allow_standalone_backtick=True)
    )


def extract_contract_items(text: str, key_name: str) -> tuple[bool, list[str]]:
    """Extract cleaned, non-empty, non-placeholder items from a structured bullet field."""
    found, raw_val = extract_contract_field(text, key_name)
    if not found or not raw_val or is_none_declaration(raw_val):
        return found, []

    items: list[str] = []
    for raw_line in raw_val.splitlines():
        normalized_line = _normalize_inline_token(raw_line)
        if _skip_contract_item(normalized_line):
            continue
        for part in re.split(r"[,，、;；]", normalized_line):
            item = _normalize_inline_token(part)
            if not _skip_contract_item(item):
                items.append(item)
    return True, items


_IDENT_SEG_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _normalize_scope_token(token: str) -> str:
    """Normalize dotted module scopes into slash paths while preserving file extensions."""
    cleaned = token.split("#", 1)[0].split("::", 1)[0].strip()
    if not cleaned:
        return ""
    if "/" in cleaned or "*" in cleaned or "?" in cleaned or cleaned.lower().endswith(SCOPE_FILE_EXTS):
        return cleaned
    if "." in cleaned and re.match(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+$", cleaned):
        return cleaned.replace(".", "/")
    return cleaned


def extract_scope_paths(scope_items: list[str]) -> list[str]:
    """Extract concrete module or directory path scopes from '目标公共层' items."""
    scopes: list[str] = []
    path_token_re = re.compile(
        r"([A-Za-z0-9_.\-*]+/[A-Za-z0-9_.\-/*?]*"
        r"|[A-Za-z0-9_.\-/*?]+\.(?:py|sh|json|ya?ml|toml|md|txt|rst|ini|cfg)\b"
        r"|\b[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+\b)"
    )
    module_token_re = re.compile(r"^[a-z_][a-z0-9_.]*$")

    for item in scope_items:
        clean = item.split("#", 1)[0].split("::", 1)[0].strip()
        if re.match(r"^[A-Za-z0-9_./\-*?]+$", clean) and (
            "/" in clean or "." in clean or "*" in clean or module_token_re.match(clean)
        ):
            normalized = _normalize_scope_token(clean)
            if normalized and normalized not in scopes:
                scopes.append(normalized)
            continue

        for match in path_token_re.finditer(item):
            normalized = _normalize_scope_token(match.group(1))
            if normalized and normalized not in scopes:
                scopes.append(normalized)

    return scopes


def _strip_dot_slash(raw: str) -> str:
    """Normalize backslashes to POSIX slashes and strip leading './' segments."""
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _normalize_rel_path(raw: str) -> str:
    """Normalize separators, leading dot-slash, and trailing slash when non-glob."""
    cleaned = _strip_dot_slash(raw)
    return cleaned.rstrip("/") if "*" not in cleaned else cleaned


def _translate_glob_token(match: re.Match[str]) -> str:
    """Translate a single glob segment token into regex syntax."""
    token = match.group(0)
    if token[0] == "*":
        return "[^/]*"
    if token == "?":
        return "[^/]"
    return re.escape(token)


def _glob_scope_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a segment-aware glob scope pattern into an anchored regex."""
    segs: list[str] = []
    for seg in pattern.split("/"):
        if seg == "**" and segs and segs[-1] == "**":
            continue
        segs.append(seg)

    parts: list[str] = ["^"]
    total = len(segs)
    for idx, seg in enumerate(segs):
        if seg == "**":
            if total == 1:
                parts.append(".+")
            elif idx == 0:
                parts.append("(?:[^/]+/)*")
            elif idx == total - 1:
                parts.append("/.+")
            else:
                parts.append("/(?:[^/]+/)*")
            continue
        if idx > 0 and segs[idx - 1] != "**":
            parts.append("/")
        parts.append(re.sub(r"\*+|\?|[^*?]+", _translate_glob_token, seg))

    parts.append("$")
    return re.compile("".join(parts))


def is_test_file_path(path: str) -> bool:
    """Return True when file path belongs to a test directory or root test file."""
    parts = [part for part in _strip_dot_slash(path).split("/") if part]
    if not parts:
        return False
    if any(seg in ("tests", "test") for seg in parts[:-1]):
        return True
    return len(parts) == 1 and (parts[0].startswith("test_") or parts[0].endswith("_test.py"))


def is_explicit_test_scope(scope: str) -> bool:
    """Return True when a declared scope explicitly targets test paths."""
    cleaned = _strip_dot_slash(scope).split("#", 1)[0].split("::", 1)[0].strip("/*")
    parts = [part for part in cleaned.split("/") if part]
    if not parts:
        return False
    if parts[0] in ("tests", "test") or (len(parts) > 1 and any(seg in ("tests", "test") for seg in parts)):
        return True
    return "/" not in cleaned and (cleaned.startswith("test_") or cleaned.endswith("_test.py"))


def path_matches_scope(file_path: str, scope: str) -> bool:
    """Return True when file_path falls within the normalized scope boundary."""
    f = _normalize_rel_path(file_path)
    raw_no_anchor = _strip_dot_slash(scope).split("#", 1)[0].split("::", 1)[0].strip()
    raw_ends_with_slash = raw_no_anchor.endswith("/")
    s = _normalize_rel_path(_normalize_scope_token(raw_no_anchor))
    if not f or not s:
        return False
    if "*" in s or "?" in s:
        return bool(_glob_scope_to_regex(s).fullmatch(f))
    if f == s or (not raw_ends_with_slash and f == f"{s}.py") or f.startswith(f"{s}/"):
        return True
    if "/" not in s and "." not in s:
        f_parts = [part for part in f.split("/") if part]
        if s in f_parts[:-1] or (len(f_parts) == 1 and Path(f).stem == s):
            return True
    if not raw_ends_with_slash and not s.lower().endswith(SCOPE_FILE_EXTS) and f.endswith(".py"):
        mod_prefix = f[:-12] if f.endswith("/__init__.py") else f[:-3]
        if mod_prefix and s.startswith(f"{mod_prefix}/"):
            suffix_parts = s[len(mod_prefix) + 1 :].split("/")
            if 1 <= len(suffix_parts) <= 2 and all(_IDENT_SEG_RE.fullmatch(seg) for seg in suffix_parts):
                return True
    return False


def parse_staged_suffix(text: str) -> tuple[int, int, int] | None:
    """Parse trailing '(#<Issue>, k/N)' marker when valid (issue>=1, 1<=k<=N)."""
    match = _STAGED_SUFFIX_RE.search(text)
    if not match:
        return None
    issue_num, stage_k, stage_n = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if issue_num < 1 or stage_k < 1 or stage_k > stage_n:
        return None
    return (issue_num, stage_k, stage_n)


def validate_issue_title(title: str) -> bool:
    """Validate Issue title format (7 types) and <=35-char Chinese description body."""
    if not isinstance(title, str) or not title or "\n" in title or "\r" in title or title != title.strip():
        return False
    match = _ISSUE_TITLE_RE.fullmatch(title)
    if not match:
        return False
    body = match.group(3)
    return bool(body.strip()) and len(body) <= _PR_TITLE_MAX_BODY_LEN and bool(_CJK_RE.search(body))


def validate_pr_title(title: str) -> bool:
    """Validate PR title format (7 types), optional staged suffix, and <=35-char Chinese body."""
    if not isinstance(title, str) or not title or "\n" in title or "\r" in title or title != title.strip():
        return False
    match = _PR_TITLE_RE.fullmatch(title)
    if not match:
        return False
    raw_body = match.group(3)
    suffix_match = _STAGED_SUFFIX_RE.search(raw_body)
    if suffix_match:
        if parse_staged_suffix(raw_body) is None:
            return False
        body = raw_body[: suffix_match.start()]
    else:
        body = raw_body
    return bool(body.strip()) and len(body) <= _PR_TITLE_MAX_BODY_LEN and bool(_CJK_RE.search(body))


def _pick_exclusive(has_first: bool, has_second: bool, first: str, second: str) -> str:
    """Return label only when exactly one of two mutually exclusive keywords matches."""
    if has_first and not has_second:
        return first
    if has_second and not has_first:
        return second
    return ""


def parse_pr_contract(text: str, *, title: str | None = None) -> ParsedPRContract:
    """Parse PR delivery scope, draft state, staged title marker, and tracking issues."""
    cleaned = strip_html_comments(text)
    extracted_h1, _ = extract_leading_h1_title(cleaned)
    resolved_title = title if title is not None else (extracted_h1 or "")
    stage_marker = parse_staged_suffix(resolved_title.strip())

    _, raw_scope = extract_contract_field(cleaned, "交付范围")
    delivery_scope = _pick_exclusive(
        "分阶段" in raw_scope, "完整交付" in raw_scope or "全量交付" in raw_scope, "staged", "full"
    )
    _, raw_status = extract_contract_field(cleaned, "PR 状态")
    lower_status = raw_status.lower()
    pr_status = _pick_exclusive(
        "draft" in lower_status or "草稿" in raw_status,
        "ready" in lower_status or "可合并" in raw_status or "就绪" in raw_status,
        "draft",
        "ready",
    )
    is_wip = bool(
        _WIP_TITLE_RE.search(resolved_title)
        or _WIP_WORD_RE.search(raw_scope)
        or _WIP_WORD_RE.search(raw_status)
        or any(k in raw_scope for k in ("未完成草稿", "在途草稿"))
        or any(k in raw_status for k in ("未完成草稿", "在途草稿"))
    )
    has_uncovered, raw_uncovered = extract_contract_field(cleaned, "未覆盖项与保留分支")
    tracking_issues = tuple(
        dict.fromkeys(f"#{m.group(1)}" for m in _TRACKING_ISSUE_RE.finditer(raw_uncovered))
    )
    return ParsedPRContract(
        title=resolved_title, delivery_scope=delivery_scope, stage_marker=stage_marker,
        pr_status=pr_status, is_wip=is_wip, has_uncovered_field=has_uncovered,
        uncovered_raw=raw_uncovered, tracking_issues=tracking_issues,
    )


def _split_markdown_row(line: str) -> list[str]:
    """Split a Markdown table row into trimmed cells respecting inline code spans and '\\|'."""
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and (len(row) - 1 - len(row[:-1].rstrip("\\"))) % 2 == 0:
        row = row[:-1]

    cells, buf = [], []
    tick_len = idx = 0
    total = len(row)
    while idx < total:
        ch = row[idx]
        if ch == "`":
            run_end = idx
            while run_end < total and row[run_end] == "`":
                run_end += 1
            run = run_end - idx
            if tick_len == 0 and row.find("`" * run, run_end) != -1:
                tick_len = run
            elif run == tick_len:
                tick_len = 0
            buf.append(row[idx:run_end])
            idx = run_end
            continue
        if tick_len == 0 and ch == "\\" and idx + 1 < total:
            buf.append(row[idx + 1])
            idx += 2
            continue
        if tick_len == 0 and ch == "|":
            cells.append("".join(buf).strip())
            buf = []
            idx += 1
            continue
        buf.append(ch)
        idx += 1
    cells.append("".join(buf).strip())
    return cells


def extract_comparison_rows(text: str) -> list[tuple[str, str, str]]:
    """Extract 3-column scenario comparison rows from Issue §3 or PR §2 tables."""
    rows: list[tuple[str, str, str]] = []
    in_table = divider_seen = False
    for line in strip_html_comments(text).splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            if in_table and divider_seen:
                in_table = divider_seen = False
            continue
        cells = _split_markdown_row(stripped)
        if not in_table:
            header_cells = tuple(c.strip("*` \t") for c in cells)
            if len(header_cells) == 3 and header_cells in _COMPARISON_HEADERS:
                in_table, divider_seen = True, False
            continue
        if not divider_seen:
            if len(cells) == 3 and all(re.match(r"^[\s\-:]+$", c) for c in cells):
                divider_seen = True
            else:
                in_table = False
            continue
        if len(cells) == 3 and all(cells) and not any(
            is_template_placeholder(strip_inline_code_spans(c))
            or is_template_placeholder(c, allow_standalone_backtick=True)
            and c.strip().startswith("`")
            and c.strip().endswith("`")
            for c in cells
        ):
            rows.append((cells[0], cells[1], cells[2]))
    return rows
