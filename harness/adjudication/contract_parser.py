"""Structured markdown parser for engineering contracts."""

from __future__ import annotations

import re

_HTML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_TOP_BULLET_KEY_RE = re.compile(
    r"^\s*[-*]\s+\*\*[^*\n]+?(?:\*\*\s*[：:]|[：:]\s*\*\*)"
)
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
_COMPARISON_HEADERS: tuple[tuple[str, str, str], ...] = (
    ("验证场景", "当前表现", "预期表现"),
    ("验证场景", "变更前表现", "变更后表现"),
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

        for next_line in lines[idx + 1 :]:
            stripped = next_line.strip()
            if not stripped:
                continue
            if (
                stripped.startswith("#")
                or stripped.startswith("|")
                or stripped.startswith("<details")
                or stripped.startswith("```")
            ):
                break
            next_indent = len(next_line) - len(next_line.lstrip(" \t"))
            if next_indent <= base_indent and _TOP_BULLET_KEY_RE.match(next_line):
                break
            if next_indent <= base_indent:
                break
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

    for line in lines:
        if not skipping:
            match = key_pattern.match(line)
            if match:
                skipping = True
                base_indent = len(match.group(1))
                continue
            kept.append(line)
            continue

        stripped = line.strip()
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
        if normalized_line.startswith("<") and normalized_line.endswith(">"):
            continue

        for part in re.split(r"[,，、;；]", normalized_line):
            item = _normalize_inline_token(part)
            if (
                not item
                or is_none_declaration(item)
                or any(item.startswith(p) for p in _PLACEHOLDER_PREFIXES)
                or (item.startswith("<") and item.endswith(">"))
            ):
                continue
            items.append(item)

    return True, items


def extract_scope_paths(scope_items: list[str]) -> list[str]:
    """Extract concrete module or directory path scopes from '目标公共层' items."""
    scopes: list[str] = []
    path_token_re = re.compile(
        r"([A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-/*]*|[A-Za-z0-9_.\-/]+\.(?:py|sh|json|ya?ml|toml|md))"
    )
    module_token_re = re.compile(r"^[a-z_][a-z0-9_.]*$")

    for item in scope_items:
        clean = item.split("#", 1)[0].strip()
        if re.match(r"^[A-Za-z0-9_./\-*]+$", clean) and (
            "/" in clean or "." in clean or module_token_re.match(clean)
        ):
            scopes.append(clean)
            continue

        for match in path_token_re.finditer(item):
            token = match.group(1).split("#", 1)[0].strip()
            if token and token not in scopes:
                scopes.append(token)

    return scopes


def _split_markdown_row(line: str) -> list[str]:
    """Split a Markdown table row into trimmed cells respecting inline code spans and '\\|'."""
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith(r"\|"):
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
            if any(c.startswith("<") and c.endswith(">") for c in cells):
                continue
            rows.append((cells[0], cells[1], cells[2]))

    return rows
