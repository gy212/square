"""Structured markdown parser for engineering contracts."""

from __future__ import annotations

from pathlib import Path
import re

_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_FENCE_OPEN_RE = re.compile(r"^(`{3,}|~{3,})(.*)$")
_ANGLE_PLACEHOLDER_RE = re.compile(r"<([^<>]+)>")
_NONE_DECLARATION_RE = re.compile(
    r"^(?:无|暂无|none|n/a)(?:[。.,，、；;：:\s—\-]|$|[（(])",
    re.IGNORECASE,
)
_PLACEHOLDER_PREFIXES: tuple[str, ...] = (
    "明确指出",
    "完整列出",
    "明确列出",
    "说明核心逻辑",
    "简述",
)
_TEMPLATE_PLACEHOLDER_MARKERS: tuple[str, ...] = (
    "简述",
    "具体",
    "待移除",
    "变更前",
    "变更后",
    "当前实际",
    "当前输出",
    "当前表现",
    "预期表现",
    "预期输出",
    "同类入口",
    "缺省或极端",
    "所属",
    "共享",
    "修复后",
    "补充",
    "在此撰写",
    "本次统一",
    "本次物理",
    "目标公共",
    "同级场景清单",
    "待补充",
    "待填",
    "issue编号",
    "占位",
    "placeholder",
    "todo",
    "tbd",
)
SCOPE_FILE_EXTS: tuple[str, ...] = (
    ".py",
    ".sh",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".md",
    ".txt",
    ".rst",
    ".ini",
    ".cfg",
)
_COMPARISON_HEADERS: tuple[tuple[str, str, str], ...] = (
    ("验证场景", "当前表现", "预期表现"),
    ("验证场景", "变更前表现", "变更后表现"),
)
_ISSUE_TITLE_RE = re.compile(
    r"^(bug|feat|refactor|perf)\([a-zA-Z0-9_\-/]+\):\s+.*[\u4e00-\u9fff].*$"
)
_PR_TITLE_RE = re.compile(
    r"^(feat|fix|refactor|perf|docs|test|chore)\([a-zA-Z0-9_\-/]+\):\s+(?=\S).*[\u4e00-\u9fff].*$"
)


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
    return re.compile(
        r"^(\s*)[-*]\s+\*\*\s*"
        + escaped_key
        + r"\s*(?:\*\*\s*[：:]|[：:]\s*\*\*)\s*(.*)$"
    )


def _normalize_inline_token(token: str) -> str:
    """Strip markdown links, surrounding backticks, and list markers from a token."""
    unlinked = _MARKDOWN_LINK_RE.sub(r"\1", token).strip()
    unbulleted = re.sub(r"^[-*]\s+", "", unlinked).strip()
    return unbulleted.strip("`").strip()


def _match_fence_open(stripped: str) -> str | None:
    """Return fence delimiter prefix when stripped line opens a fenced code block."""
    match = _FENCE_OPEN_RE.match(stripped)
    if not match:
        return None
    marker, rest = match.group(1), match.group(2)
    if marker[0] == "`" and "`" in rest:
        return None
    return marker


def _is_fence_close(stripped: str, fence_prefix: str) -> bool:
    """Return True when stripped line closes the active fenced code block."""
    return bool(
        stripped
        and stripped.startswith(fence_prefix)
        and not stripped.strip(fence_prefix[0])
    )


def _is_template_placeholder(text: str) -> bool:
    """Return True when text contains a known angle-bracket contract placeholder."""
    for inner in _ANGLE_PLACEHOLDER_RE.findall(text):
        lowered = inner.strip().lower()
        if any(marker in lowered for marker in _TEMPLATE_PLACEHOLDER_MARKERS):
            return True
    return False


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
                if _is_fence_close(stripped, fence_prefix):
                    fence_prefix = None
                continue

            if not stripped:
                continue
            if (
                stripped.startswith("#")
                or stripped.startswith("|")
                or stripped.startswith("<details")
                or next_indent <= base_indent
            ):
                break
            opened_fence = _match_fence_open(stripped)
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
            if _is_fence_close(stripped, fence_prefix):
                fence_prefix = None
            continue

        if not stripped:
            kept.append(line)
            continue
        next_indent = len(line) - len(line.lstrip(" \t"))
        if (
            stripped.startswith("#")
            or stripped.startswith("|")
            or stripped.startswith("<details")
            or next_indent <= base_indent
        ):
            skipping = False
            kept.append(line)
            continue

        opened_fence = _match_fence_open(stripped)
        if opened_fence is not None:
            fence_prefix = opened_fence

    return "\n".join(kept)


def extract_contract_items(text: str, key_name: str) -> tuple[bool, list[str]]:
    """Extract cleaned, non-empty, non-placeholder items from a structured bullet field."""
    found, raw_val = extract_contract_field(text, key_name)
    if not found or not raw_val or is_none_declaration(raw_val):
        return found, []

    items: list[str] = []
    for raw_line in raw_val.splitlines():
        normalized_line = _normalize_inline_token(raw_line)
        if not normalized_line or is_none_declaration(normalized_line):
            continue
        if any(normalized_line.startswith(p) for p in _PLACEHOLDER_PREFIXES):
            continue
        if _is_template_placeholder(normalized_line):
            continue

        for part in re.split(r"[,，、;；]", normalized_line):
            item = _normalize_inline_token(part)
            if (
                not item
                or is_none_declaration(item)
                or any(item.startswith(p) for p in _PLACEHOLDER_PREFIXES)
                or _is_template_placeholder(item)
            ):
                continue
            items.append(item)

    return True, items


_IDENT_SEG_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _normalize_scope_token(token: str) -> str:
    """Normalize dotted module scopes into slash paths while preserving file extensions."""
    cleaned = token.split("#", 1)[0].split("::", 1)[0].strip()
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    if (
        "/" in cleaned
        or "*" in cleaned
        or "?" in cleaned
        or lowered.endswith(SCOPE_FILE_EXTS)
    ):
        return cleaned
    if "." in cleaned and re.match(
        r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+$", cleaned
    ):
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
            "/" in clean
            or "." in clean
            or "*" in clean
            or module_token_re.match(clean)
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


def _normalize_rel_path(raw: str) -> str:
    """Normalize separators, leading dot-slash, and trailing slash when non-glob."""
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if "*" not in cleaned:
        return cleaned.rstrip("/")
    return cleaned


def _glob_scope_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a segment-aware glob scope pattern into an anchored regex."""
    raw_segs = pattern.split("/")
    segs: list[str] = []
    for seg in raw_segs:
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
        pos = 0
        seg_len = len(seg)
        while pos < seg_len:
            ch = seg[pos]
            if ch == "*":
                while pos < seg_len and seg[pos] == "*":
                    pos += 1
                parts.append("[^/]*")
            elif ch == "?":
                parts.append("[^/]")
                pos += 1
            else:
                parts.append(re.escape(ch))
                pos += 1

    parts.append("$")
    return re.compile("".join(parts))


def is_test_file_path(path: str) -> bool:
    """Return True when file path belongs to a test directory or root test file."""
    normalized = path.strip().replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    parts = [part for part in normalized.split("/") if part]
    if not parts:
        return False
    if any(seg in ("tests", "test") for seg in parts[:-1]):
        return True
    return len(parts) == 1 and (
        parts[0].startswith("test_") or parts[0].endswith("_test.py")
    )


def is_explicit_test_scope(scope: str) -> bool:
    """Return True when a declared scope explicitly targets test paths."""
    normalized = scope.strip().replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    cleaned = normalized.split("#", 1)[0].split("::", 1)[0].strip("/*")
    if not cleaned:
        return False
    parts = [part for part in cleaned.split("/") if part]
    if not parts:
        return False
    if parts[0] in ("tests", "test"):
        return True
    if len(parts) > 1 and any(seg in ("tests", "test") for seg in parts):
        return True
    if "/" not in cleaned and (
        cleaned.startswith("test_") or cleaned.endswith("_test.py")
    ):
        return True
    return False


def path_matches_scope(file_path: str, scope: str) -> bool:
    """Return True when file_path falls within the normalized scope boundary."""
    f = _normalize_rel_path(file_path)
    raw_scope = scope.strip().replace("\\", "/")
    while raw_scope.startswith("./"):
        raw_scope = raw_scope[2:]
    raw_no_anchor = raw_scope.split("#", 1)[0].split("::", 1)[0].strip()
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
        if s in f_parts[:-1]:
            return True
        if len(f_parts) == 1 and Path(f).stem == s:
            return True
    if (
        not raw_ends_with_slash
        and not s.lower().endswith(SCOPE_FILE_EXTS)
        and f.endswith(".py")
    ):
        mod_prefix = f[:-12] if f.endswith("/__init__.py") else f[:-3]
        if mod_prefix and s.startswith(f"{mod_prefix}/"):
            suffix_parts = s[len(mod_prefix) + 1 :].split("/")
            if 1 <= len(suffix_parts) <= 2 and all(
                _IDENT_SEG_RE.fullmatch(seg) for seg in suffix_parts
            ):
                return True
    return False


def validate_issue_title(title: str) -> bool:
    """Validate single-line Issue title format, Chinese subject, and 35-char limit."""
    if not isinstance(title, str) or not title or "\n" in title or "\r" in title:
        return False
    if len(title) > 35:
        return False
    return bool(_ISSUE_TITLE_RE.fullmatch(title))


def validate_pr_title(title: str) -> bool:
    """Validate single-line PR title format, Chinese verb-object, and 35-char limit."""
    if not isinstance(title, str) or not title or "\n" in title or "\r" in title:
        return False
    if len(title) > 35:
        return False
    return bool(_PR_TITLE_RE.fullmatch(title))


def _split_markdown_row(line: str) -> list[str]:
    """Split a Markdown table row into trimmed cells respecting inline code spans and '\\|'."""
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        backslash_count = 0
        pos = len(row) - 2
        while pos >= 0 and row[pos] == "\\":
            backslash_count += 1
            pos -= 1
        if backslash_count % 2 == 0:
            row = row[:-1]

    cells: list[str] = []
    buf: list[str] = []
    tick_len = 0
    idx = 0
    total = len(row)

    while idx < total:
        ch = row[idx]
        if ch == "`":
            run_end = idx
            while run_end < total and row[run_end] == "`":
                run_end += 1
            run = run_end - idx
            if tick_len == 0:
                if row.find("`" * run, run_end) != -1:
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
    cleaned_text = strip_html_comments(text)
    lines = cleaned_text.splitlines()
    rows: list[tuple[str, str, str]] = []
    in_comparison_table = False
    divider_seen = False

    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            if in_comparison_table and divider_seen:
                in_comparison_table = False
                divider_seen = False
            continue

        cells = _split_markdown_row(stripped)
        if not in_comparison_table:
            header_cells = tuple(c.strip("*` \t") for c in cells)
            if len(header_cells) == 3 and header_cells in _COMPARISON_HEADERS:
                in_comparison_table = True
                divider_seen = False
            continue

        if not divider_seen:
            if len(cells) == 3 and all(re.match(r"^[\s\-:]+$", c) for c in cells):
                divider_seen = True
            else:
                in_comparison_table = False
            continue

        if len(cells) == 3 and all(cells):
            if any(_is_template_placeholder(c) for c in cells):
                continue
            rows.append((cells[0], cells[1], cells[2]))

    return rows
