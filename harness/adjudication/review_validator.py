"""Deterministic four-state PR Review report validator aligned with specs/review_contract.md."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re

from harness.adjudication.contract_parser import extract_contract_field, is_template_placeholder
from harness.foundation.markdown_scan import (
    ScannedMarkdownLine,
    is_fence_close,
    match_fence_open,
    split_markdown_table_row_raw,
    unescape_markdown_table_cell,
)

_H1_HEADING_RE = re.compile(r"^#(?!#)(?:\s+(.*)|\s*)$")
_H2_HEADING_RE = re.compile(r"^##(?!#)\s+(.*)$")
_H3_HEADING_RE = re.compile(r"^###(?!#)\s+(.*)$")
_NUMBERED_H2_RE = re.compile(r"^(\d+)[\.、\s]\s*(.*)$")
_REVIEW_H1_RE = re.compile(r"^PR(?:\s+#([1-9]\d*))?\s+审查报告$")
_REVIEW_BULLET_KEY_RE = re.compile(r"^[-*]\s+\*\*\s*([^*：:]+?)\s*(?:\*\*\s*[：:]|[：:]\s*\*\*)\s*(.*)$")
_REVIEW_LIST_ITEM_RE = re.compile(r"^(?:[-*+]|\d+[.)、])\s+")
_EMPTY_LIST_MARKER_RE = re.compile(r"^(?:[-*+]|\d+[.)、])\s*$")
_HR_RE = re.compile(r"^[-*_]{3,}\s*$")
_BARE_NONE_RE = re.compile(r"^(?:无|暂无|none|n/a)[。.\s]*$", re.IGNORECASE)
_DETAILS_OPEN_RE = re.compile(r"<details(?:\s[^>]*)?>", re.IGNORECASE)
_DETAILS_CLOSE_RE = re.compile(r"</details\s*>", re.IGNORECASE)
_TABLE_DIVIDER_CELL_RE = re.compile(r"^[\s\-:]+$")
_REVIEW_BLOCKING_H3_RE = re.compile(r"^\[(P[01])-(\d+)\]\s+\S")
_REVIEW_CHECKBOX_RE = re.compile(r"^[-*]\s+\[[ xX]\]\s+\S")
_REVIEW_SHA_PLACEHOLDER_RE = re.compile(r"`<sha>`|<sha>", re.IGNORECASE)

_REVIEW_VERDICT_MAP: dict[str, str] = {"驳回重构": "reject_refactor", "暂缓合并": "hold", "准予合并": "merge", "早期意见": "comment"}
_REVIEW_EXPECTED_SECTIONS: dict[str, tuple[str, ...]] = {
    "reject_refactor": ("架构与路线评审", "复审验收标准"),
    "hold": ("架构与路线评审", "阻断问题清单", "复审验收标准"),
    "merge": ("架构与路线评审",),
    "comment": ("架构与路线评审",),
}
_REVIEW_P2_ALLOWED_VERDICTS: frozenset[str] = frozenset({"hold", "merge", "comment"})
_REVIEW_P2_TITLE = "附：非阻断建议（P2）"
_REVIEW_ALLOWED_TOP_KEYS: frozenset[str] = frozenset({"审查对象", "评审结论", "核心结论"})
_REVIEW_HOLD_ITEM_KEYS: tuple[str, ...] = ("代码位置", "问题本质", "复现对比", "修复方案", "测试缺口")
_REVIEW_MACRO_REJECT_KEYS: tuple[str, ...] = ("宏观驳回证据", "更简等价方案草图", "原方案代价对比", "涉及路径")
_REVIEW_ARCH_TABLE_HEADER: tuple[str, str, str] = ("评审维度", "当前方案缺陷", "建议重构方案")
_REVIEW_CANONICAL_DIMENSIONS: frozenset[str] = frozenset({
    "维度一：根因定位",
    "维度二：抽象粒度",
    "维度三：演进彻底性",
    "维度四：复杂度控制",
    "维度五：验证独立性",
})


@dataclass(frozen=True)
class ReviewFinding:
    """Single compliance finding emitted by the Review report structural validator."""

    code: str
    message: str
    lineno: int | None = None


@dataclass(frozen=True)
class ReviewValidationOutcome:
    """Structured structural validation outcome for a PR Review markdown report."""

    verdict_mode: str
    title: str
    findings: tuple[ReviewFinding, ...] = ()


def _add_finding(
    findings: list[ReviewFinding], code: str, message: str, lineno: int | None = None
) -> None:
    """Append a structured ReviewFinding."""
    findings.append(ReviewFinding(code=code, message=message, lineno=lineno))


def _slice_sections_by_heading(
    lines: Sequence[ScannedMarkdownLine], heading_re: re.Pattern[str]
) -> tuple[list[ScannedMarkdownLine], list[tuple[str, int, list[ScannedMarkdownLine]]]]:
    """Split scanned lines into preamble and heading-delimited sections outside fences/comments."""
    preamble: list[ScannedMarkdownLine] = []
    sections: list[tuple[str, int, list[ScannedMarkdownLine]]] = []
    current: list[ScannedMarkdownLine] | None = None
    for sline in lines:
        if not sline.in_fence and not sline.in_html_comment:
            if match := heading_re.match(sline.text_no_comment.strip()):
                current = []
                sections.append((match.group(1).strip(), sline.lineno, current))
                continue
        (preamble if current is None else current).append(sline)
    return preamble, sections


def _check_required_review_fields(
    findings: list[ReviewFinding], text: str, keys: tuple[str, ...],
    *, prefix: str = "", lineno: int | None = None,
) -> None:
    """Validate presence and non-emptiness for required bullet fields in a Review section."""
    for key in keys:
        found, raw_val = extract_contract_field(text, key)
        if not found:
            _add_finding(findings, "missing_field", f"{prefix}缺少必填字段：{key}", lineno)
        elif not raw_val.strip():
            _add_finding(findings, "empty_field", f"{prefix}必填字段“{key}”内容为空，确无内容时请显式填写“无”", lineno)


def _find_bullet_key_lineno(
    sec_lines: Sequence[ScannedMarkdownLine], target_key: str, default_lineno: int
) -> int:
    """Return first non-fenced, non-comment line number defining target_key as a bullet key."""
    for sline in sec_lines:
        if sline.in_fence or sline.in_html_comment:
            continue
        match = _REVIEW_BULLET_KEY_RE.match(sline.text_no_comment.strip())
        if match and match.group(1).strip() == target_key:
            return sline.lineno
    return default_lineno


def _has_meaningful_section_content(
    sec_lines: Sequence[ScannedMarkdownLine], *, reject_bare_none: bool = False
) -> bool:
    """Return True when section contains substantive content outside comments and <details> blocks."""
    meaningful_items: list[str] = []
    in_details = False
    fence_prefix: str | None = None

    for sline in sec_lines:
        if in_details:
            if not sline.in_fence and not sline.in_html_comment:
                if _DETAILS_CLOSE_RE.search(sline.text_no_code):
                    in_details = False
            continue
        if sline.in_html_comment:
            continue
        if sline.in_fence:
            raw_stripped = sline.raw.strip()
            if fence_prefix is None:
                fence_prefix = match_fence_open(raw_stripped)
                continue
            if is_fence_close(raw_stripped, fence_prefix):
                fence_prefix = None
                continue
            if raw_stripped:
                meaningful_items.append(raw_stripped)
            continue

        fence_prefix = None
        if _DETAILS_OPEN_RE.search(sline.text_no_code):
            if not _DETAILS_CLOSE_RE.search(sline.text_no_code):
                in_details = True
            continue
        stripped = sline.text_no_comment.strip()
        if not stripped or _HR_RE.match(stripped) or _EMPTY_LIST_MARKER_RE.match(stripped):
            continue
        cleaned = _REVIEW_LIST_ITEM_RE.sub("", stripped).strip().strip("`").strip()
        if cleaned:
            meaningful_items.append(cleaned)

    if not meaningful_items:
        return False
    if reject_bare_none and all(_BARE_NONE_RE.fullmatch(item) for item in meaningful_items):
        return False
    return True


def _validate_review_h1(
    h1_headings: Sequence[tuple[str, int]], findings: list[ReviewFinding]
) -> str:
    """Validate single Review H1 heading and return resolved H1 title."""
    if not h1_headings:
        _add_finding(findings, "missing_title", "评审报告缺少一级标题（`# PR 审查报告` 或 `# PR #<编号> 审查报告`）")
        return ""
    resolved_h1, h1_lineno = h1_headings[0]
    if not _REVIEW_H1_RE.fullmatch(resolved_h1):
        _add_finding(findings, "invalid_title", f"评审报告一级标题不合规：{resolved_h1!r}，须为 `# PR 审查报告` 或 `# PR #<编号> 审查报告`", h1_lineno)
    for _, extra_lineno in h1_headings[1:]:
        _add_finding(findings, "duplicate_h1", "评审报告正文中禁止出现多个一级标题", extra_lineno)
    return resolved_h1


def _collect_top_summary_keys(
    preamble: Sequence[ScannedMarkdownLine],
    first_h1_lineno: int | None,
    findings: list[ReviewFinding],
) -> dict[str, tuple[list[str], int]]:
    """Parse top-of-screen keys with indented continuations while rejecting duplicates and stray content."""
    found_keys: dict[str, tuple[list[str], int]] = {}
    active_key: str | None = None
    active_base_indent = 0
    in_key_fence: str | None = None
    in_stray_fence: str | None = None

    for sline in preamble:
        if in_key_fence is not None:
            raw_stripped = sline.raw.strip()
            if is_fence_close(raw_stripped, in_key_fence):
                in_key_fence = None
            elif raw_stripped and active_key in _REVIEW_ALLOWED_TOP_KEYS:
                found_keys[active_key][0].append(raw_stripped)
            continue
        if in_stray_fence is not None:
            if is_fence_close(sline.raw.strip(), in_stray_fence):
                in_stray_fence = None
            continue
        if sline.in_html_comment:
            continue
        if sline.in_fence:
            indent = len(sline.raw) - len(sline.raw.lstrip(" \t"))
            opened = match_fence_open(sline.raw.strip())
            if active_key is not None and indent > active_base_indent:
                in_key_fence = opened
            else:
                active_key = None
                in_stray_fence = opened
                _add_finding(findings, "unexpected_preamble", "评审报告首屏禁止出现多余代码块或自由正文", sline.lineno)
            continue

        text_line = sline.text_no_comment
        stripped = text_line.strip()
        if not stripped:
            continue
        if _H1_HEADING_RE.match(stripped):
            active_key = None
            continue
        if first_h1_lineno is not None and sline.lineno < first_h1_lineno:
            _add_finding(findings, "unexpected_preamble", "评审报告一级标题前禁止出现多余内容", sline.lineno)
            continue

        indent = len(text_line) - len(text_line.lstrip(" \t"))
        if active_key is not None and indent > active_base_indent:
            if active_key in _REVIEW_ALLOWED_TOP_KEYS and not _EMPTY_LIST_MARKER_RE.match(stripped):
                found_keys[active_key][0].append(stripped)
            continue

        active_key = None
        if indent == 0 and (match := _REVIEW_BULLET_KEY_RE.match(stripped)):
            key, val = match.group(1).strip(), match.group(2).strip()
            if key not in _REVIEW_ALLOWED_TOP_KEYS:
                _add_finding(findings, "unexpected_field", f"评审报告首屏仅允许“审查对象 / 评审结论 / 核心结论”，禁止多余字段：{key}", sline.lineno)
                active_key, active_base_indent = "__unexpected__", indent
            elif key in found_keys:
                _add_finding(findings, "duplicate_field", f"评审报告首屏禁止重复字段：{key}", sline.lineno)
                active_key, active_base_indent = "__duplicate__", indent
            else:
                found_keys[key] = ([val] if val else [], sline.lineno)
                active_key, active_base_indent = key, indent
            continue

        if _REVIEW_LIST_ITEM_RE.match(stripped) or _EMPTY_LIST_MARKER_RE.match(stripped):
            _add_finding(findings, "unexpected_preamble", "评审报告首屏禁止出现除 3 个规范字段外的多余列表项", sline.lineno)
        else:
            _add_finding(findings, "unexpected_preamble", "评审报告首屏禁止出现自由段落或多余正文", sline.lineno)
    return found_keys


def _validate_review_top_summary(
    preamble: Sequence[ScannedMarkdownLine],
    first_h1_lineno: int | None,
    findings: list[ReviewFinding],
) -> str:
    """Validate review top-of-screen 3 fields and return resolved canonical verdict mode."""
    found_keys = _collect_top_summary_keys(preamble, first_h1_lineno, findings)
    for key in ("审查对象", "核心结论"):
        if key not in found_keys:
            _add_finding(findings, "missing_field", f"评审报告首屏缺少必填字段：{key}")
        elif not "\n".join(found_keys[key][0]).strip():
            _add_finding(findings, "empty_field", f"首屏字段“{key}”不能为空", found_keys[key][1])

    if "评审结论" not in found_keys:
        _add_finding(findings, "missing_field", "评审报告首屏缺少必填字段：评审结论")
        return "unknown"

    verdict_lines, verdict_lineno = found_keys["评审结论"]
    verdict_raw = "\n".join(verdict_lines).strip()
    if not verdict_raw:
        _add_finding(findings, "empty_field", "首屏字段“评审结论”不能为空", verdict_lineno)
        return "unknown"
    if "|" in verdict_raw:
        _add_finding(findings, "placeholder", "“评审结论”残留未选定多选模板占位符", verdict_lineno)
        return "unknown"
    cleaned_verdict = verdict_raw.strip("` \t")
    if cleaned_verdict not in _REVIEW_VERDICT_MAP:
        _add_finding(findings, "invalid_verdict", f"“评审结论”须为 `驳回重构` / `暂缓合并` / `准予合并` / `早期意见` 之一，当前为：{verdict_raw}", verdict_lineno)
        return "unknown"
    return _REVIEW_VERDICT_MAP[cleaned_verdict]


def _scan_architecture_tables(
    sec1_lines: Sequence[ScannedMarkdownLine],
    verdict_mode: str,
    findings: list[ReviewFinding],
) -> tuple[int, int, int | None]:
    """Scan 3-column architecture review tables in section 1 and validate dimension names."""
    table_count = 0
    valid_row_count = 0
    first_table_lineno: int | None = None
    in_table = False
    divider_seen = False
    pending_header_lineno: int | None = None

    for sline in sec1_lines:
        if sline.in_fence or sline.in_html_comment:
            in_table = divider_seen = False
            continue
        stripped = sline.text_no_comment.strip()
        if not stripped.startswith("|"):
            in_table = divider_seen = False
            continue
        raw_cells = split_markdown_table_row_raw(stripped)
        if not in_table:
            header_cells = tuple(unescape_markdown_table_cell(c).strip("*` \t") for c in raw_cells)
            if header_cells == _REVIEW_ARCH_TABLE_HEADER:
                in_table, divider_seen, pending_header_lineno = True, False, sline.lineno
            continue
        if not divider_seen:
            if len(raw_cells) == 3 and all(_TABLE_DIVIDER_CELL_RE.match(c) for c in raw_cells):
                divider_seen = True
                table_count += 1
                if first_table_lineno is None:
                    first_table_lineno = pending_header_lineno
            else:
                in_table = False
            continue

        cells = tuple(unescape_markdown_table_cell(c) for c in raw_cells)
        if verdict_mode == "merge":
            continue
        if len(cells) != 3:
            _add_finding(findings, "invalid_architecture_table", "`## 1` 架构评审表数据行须严格包含 3 列", sline.lineno)
            continue
        if cells[0].strip():
            norm_dim = cells[0].replace("**", "").strip()
            if norm_dim not in _REVIEW_CANONICAL_DIMENSIONS:
                _add_finding(findings, "invalid_review_dimension", f"`## 1` 架构评审表第 1 列维度名不合规：{norm_dim!r}，须为五维手术刀规范名称之一", sline.lineno)
        if not all(c.strip() for c in cells):
            _add_finding(findings, "empty_field", "`## 1` 架构评审表存在空单元格", sline.lineno)
            continue
        if not any(is_template_placeholder(c) for c in raw_cells):
            valid_row_count += 1

    return table_count, valid_row_count, first_table_lineno


def _validate_review_section1(
    sec1_lines: Sequence[ScannedMarkdownLine],
    sec1_lineno: int,
    verdict_mode: str,
    findings: list[ReviewFinding],
) -> None:
    """Validate section 1 non-emptiness, 3-column table rules, canonical dimensions, and macro keys."""
    if not _has_meaningful_section_content(sec1_lines):
        _add_finding(findings, "empty_section", "`## 1. 架构与路线评审` 正文不能为空", sec1_lineno)

    table_count, valid_row_count, first_table_lineno = _scan_architecture_tables(
        sec1_lines, verdict_mode, findings
    )
    if verdict_mode == "merge":
        if table_count > 0:
            _add_finding(findings, "unexpected_architecture_table", "`准予合并` 的 `## 1. 架构与路线评审` 禁止出现架构缺陷表，无宏观缺陷时请用 1–2 句肯定核心设计", first_table_lineno)
    elif verdict_mode == "reject_refactor":
        if table_count == 0 or valid_row_count == 0:
            _add_finding(findings, "missing_architecture_table", "`驳回重构` 的 `## 1. 架构与路线评审` 必须包含 3 列架构评审表且至少 1 条有效数据行", first_table_lineno or sec1_lineno)
    elif table_count > 0 and valid_row_count == 0:
        _add_finding(findings, "missing_architecture_table", "`## 1. 架构与路线评审` 中的 3 列架构评审表须包含至少 1 条有效数据行", first_table_lineno or sec1_lineno)

    sec1_text = "\n".join(ln.raw for ln in sec1_lines)
    if verdict_mode == "reject_refactor":
        _check_required_review_fields(findings, sec1_text, _REVIEW_MACRO_REJECT_KEYS, prefix="`驳回重构` `## 1` ")
        return

    for forbidden_key in _REVIEW_MACRO_REJECT_KEYS:
        if extract_contract_field(sec1_text, forbidden_key)[0]:
            key_lineno = _find_bullet_key_lineno(sec1_lines, forbidden_key, sec1_lineno)
            _add_finding(findings, "unexpected_field", f"评审结论 `{verdict_mode}` 下 `## 1` 禁止残留 `驳回重构` 专属字段：{forbidden_key}", key_lineno)


def _validate_review_hold_items(
    sec_lines: Sequence[ScannedMarkdownLine], findings: list[ReviewFinding]
) -> None:
    """Validate HOLD blocking items: positive IDs, P0 -> P1 ordering, uniqueness, and 5 mandatory keys."""
    _, items = _slice_sections_by_heading(sec_lines, _H3_HEADING_RE)
    if not items:
        _add_finding(findings, "missing_blocking_item", "`## 2. 阻断问题清单` 须包含至少 1 条 `### [P0/P1-序号]` 阻断项")
        return

    seen_ids: set[tuple[str, int]] = set()
    seen_p1 = False
    for title, lineno, body in items:
        match = _REVIEW_BLOCKING_H3_RE.match(title)
        if not match:
            _add_finding(findings, "invalid_blocking_heading", f"阻断项标题须以 `[P0-序号]` 或 `[P1-序号]` 开头并附简明标题：{title}", lineno)
        else:
            level, raw_num = match.group(1), match.group(2)
            item_num = int(raw_num)
            if item_num < 1 or raw_num.startswith("0"):
                _add_finding(findings, "invalid_blocking_heading", f"阻断项序号须为 >= 1 的正整数，非法标题：{title}", lineno)
            else:
                item_key = (level, item_num)
                if item_key in seen_ids:
                    _add_finding(findings, "duplicate_blocking_item", f"阻断项编号重复：`[{level}-{item_num}]`", lineno)
                else:
                    seen_ids.add(item_key)
                if level == "P1":
                    seen_p1 = True
                elif seen_p1:
                    _add_finding(findings, "blocking_item_order", f"阻断项排序不合规：`[{level}-{item_num}]` 必须排在所有 `P1` 阻断项之前", lineno)

        body_text = "\n".join(ln.raw for ln in body)
        _check_required_review_fields(findings, body_text, _REVIEW_HOLD_ITEM_KEYS, prefix=f"阻断项 `{title}` ", lineno=lineno)


def _validate_review_appendices(
    appendices: Sequence[tuple[int, str, int, list[ScannedMarkdownLine]]],
    last_numbered_idx: int,
    verdict_mode: str,
    findings: list[ReviewFinding],
) -> None:
    """Validate optional P2 appendix eligibility, uniqueness, trailing position, and non-empty body."""
    seen_p2 = False
    for app_idx, app_title, lineno, app_lines in appendices:
        if app_title != _REVIEW_P2_TITLE:
            _add_finding(findings, "unexpected_section", f"非预期的附录章节标题：{app_title}", lineno)
            continue
        if verdict_mode not in _REVIEW_P2_ALLOWED_VERDICTS:
            _add_finding(findings, "unexpected_section", f"评审结论 `{verdict_mode}` 下禁止附带 `## {_REVIEW_P2_TITLE}`", lineno)
            continue
        if seen_p2:
            _add_finding(findings, "duplicate_section", f"评审报告中禁止重复出现多个 `## {_REVIEW_P2_TITLE}`", lineno)
        else:
            seen_p2 = True
        if last_numbered_idx >= 0 and app_idx < last_numbered_idx:
            _add_finding(findings, "section_order", f"`## {_REVIEW_P2_TITLE}` 必须位于所有带编号章节之后", lineno)
        if not _has_meaningful_section_content(app_lines, reject_bare_none=True):
            _add_finding(findings, "empty_section", f"`## {_REVIEW_P2_TITLE}` 正文不能为空，无建议时请省略整个附录", lineno)


def _validate_review_sections(
    sections: Sequence[tuple[str, int, list[ScannedMarkdownLine]]],
    verdict_mode: str,
    findings: list[ReviewFinding],
) -> None:
    """Validate review H2 numbering continuity, verdict-specific sections, and section contents."""
    numbered: list[tuple[int, int, str, int, list[ScannedMarkdownLine]]] = []
    appendices: list[tuple[int, str, int, list[ScannedMarkdownLine]]] = []
    for sec_idx, (raw_title, lineno, sec_lines) in enumerate(sections):
        if num_match := _NUMBERED_H2_RE.match(raw_title):
            numbered.append((sec_idx, int(num_match.group(1)), num_match.group(2).strip(), lineno, sec_lines))
        else:
            appendices.append((sec_idx, raw_title, lineno, sec_lines))

    for exp_idx, (_, act_num, _, lineno, _) in enumerate(numbered, start=1):
        if act_num != exp_idx:
            _add_finding(findings, "section_numbering", f"评审报告章节编号不连续：期望 `## {exp_idx}.`，实际为 `## {act_num}.`", lineno)
            break
    if verdict_mode not in _REVIEW_EXPECTED_SECTIONS:
        return

    expected_names = _REVIEW_EXPECTED_SECTIONS[verdict_mode]
    actual_names = tuple(name for _, _, name, _, _ in numbered)
    for idx, exp_name in enumerate(expected_names, start=1):
        if exp_name not in actual_names:
            _add_finding(findings, "missing_section", f"缺少必填章节：`## {idx}. {exp_name}`")
    seen_numbered_names: set[str] = set()
    for _, _, act_name, lineno, _ in numbered:
        if act_name not in expected_names:
            _add_finding(findings, "unexpected_section", f"评审结论 `{verdict_mode}` 下不应出现章节：{act_name}", lineno)
        elif act_name in seen_numbered_names:
            _add_finding(findings, "duplicate_section", f"评审报告中禁止重复出现章节：{act_name}", lineno)
        seen_numbered_names.add(act_name)
    if len(actual_names) == len(expected_names) and set(actual_names) == set(expected_names) and actual_names != expected_names:
        _add_finding(findings, "section_order", f"评审章节顺序不合规：期望 {' -> '.join(expected_names)}")

    last_numbered_idx = max((sec_idx for sec_idx, _, _, _, _ in numbered), default=-1)
    _validate_review_appendices(appendices, last_numbered_idx, verdict_mode, findings)

    sec_by_name: dict[str, tuple[int, list[ScannedMarkdownLine]]] = {}
    for _, _, name, lineno, sec_lines in numbered:
        sec_by_name.setdefault(name, (lineno, sec_lines))

    if "架构与路线评审" in sec_by_name:
        sec1_lineno, sec1_lines = sec_by_name["架构与路线评审"]
        _validate_review_section1(sec1_lines, sec1_lineno, verdict_mode, findings)
    if verdict_mode == "hold" and "阻断问题清单" in sec_by_name:
        _validate_review_hold_items(sec_by_name["阻断问题清单"][1], findings)
    if verdict_mode in ("reject_refactor", "hold") and "复审验收标准" in sec_by_name:
        has_checkbox = any(
            not ln.in_fence and not ln.in_html_comment and _REVIEW_CHECKBOX_RE.match(ln.text_no_comment.strip())
            for ln in sec_by_name["复审验收标准"][1]
        )
        if not has_checkbox:
            _add_finding(findings, "missing_acceptance_item", "`复审验收标准` 须包含至少 1 条 `- [ ]` 验收项")


def validate_review_structure(
    lines: Sequence[ScannedMarkdownLine], h1_headings: Sequence[tuple[str, int]]
) -> ReviewValidationOutcome:
    """Validate Review report H1, top summary, and four-state section structure."""
    findings: list[ReviewFinding] = []
    resolved_h1 = _validate_review_h1(h1_headings, findings)
    for sline in lines:
        if not sline.in_fence and not sline.in_html_comment and _REVIEW_SHA_PLACEHOLDER_RE.search(sline.text_no_comment):
            _add_finding(findings, "placeholder", "评审报告残留未替换的 `<sha>` 占位符", sline.lineno)

    preamble, sections = _slice_sections_by_heading(lines, _H2_HEADING_RE)
    first_h1_lineno = h1_headings[0][1] if h1_headings else None
    verdict_mode = _validate_review_top_summary(preamble, first_h1_lineno, findings)
    _validate_review_sections(sections, verdict_mode, findings)
    return ReviewValidationOutcome(verdict_mode=verdict_mode, title=resolved_h1, findings=tuple(findings))
