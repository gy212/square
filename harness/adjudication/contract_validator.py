"""Deterministic Issue, PR, and Review contract validator aligned with specs/*_contract.md."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
import re

from harness.adjudication.contract_parser import (
    ParsedPRContract, extract_comparison_rows, extract_contract_field,
    has_counterexample_details_block, has_stop_loss_signal, is_none_declaration,
    is_template_placeholder, is_test_file_path, parse_pr_contract,
    validate_issue_title, validate_pr_title,
)
from harness.adjudication.diff_inspector import split_diff_blocks
from harness.foundation.markdown_scan import ScannedMarkdownLine, scan_markdown_document
from harness.foundation.types import Severity

_VALID_MODES: frozenset[str] = frozenset({"auto", "standard", "lightweight"})
_PR_STANDARD_ONLY_TYPES: frozenset[str] = frozenset({"feat", "fix", "refactor", "perf"})
_ISSUE_STANDARD_ONLY_TYPES: frozenset[str] = frozenset({"feat", "refactor", "perf"})
_H1_HEADING_RE = re.compile(r"^#(?!#)(?:\s+(.*)|\s*)$")
_H2_HEADING_RE = re.compile(r"^##(?!#)\s+(.*)$")
_H3_HEADING_RE = re.compile(r"^###(?!#)\s+(.*)$")
_NUMBERED_H2_RE = re.compile(r"^(\d+)[\.、\s]\s*(.*)$")
_HEADING_NUM_PREFIX_RE = re.compile(r"^\d+[\.、\s]\s*")
_TITLE_TYPE_RE = re.compile(r"^([a-z]+)\([a-zA-Z0-9_\-/]+\):")
_FILE_URI_RE = re.compile(r"file://", re.IGNORECASE)
_LOCAL_FILE_URI_RE = re.compile(r"file://(?:/+)?([^\s`'\"<>，。；：、）】》]+)", re.IGNORECASE)
_TRACKING_ISSUE_RE = re.compile(r"(?<![A-Za-z0-9_/\\#])#([1-9]\d*)(?![A-Za-z0-9_])")
_CONTINUATION_CLAUSE_RE = re.compile(r"^(?:后续|详见|见|跟踪|绑定|退场|清理|关联)")
_EXTERNAL_DEPRECATION_KW_RE = re.compile(r"(?:外部|公共契约|公共接口|弃用期|deprecat)", re.IGNORECASE)
_DEPRECATION_PLAN_RE = re.compile(r"(?:清理计划|下线|退场|移除|周期|版本|v\d+|截至|#\d+)", re.IGNORECASE)
_REVIEW_H1_RE = re.compile(r"^PR(?:\s+#(\d+))?\s+审查报告$")
_REVIEW_BULLET_KEY_RE = re.compile(r"^[-*]\s+\*\*\s*([^*：:]+?)\s*(?:\*\*\s*[：:]|[：:]\s*\*\*)\s*(.*)$")
_REVIEW_BLOCKING_H3_RE = re.compile(r"^\[P[01]-\d+\]\s+\S")
_REVIEW_CHECKBOX_RE = re.compile(r"^[-*]\s+\[\s?[xX ]\]\s+\S")
_REVIEW_SHA_PLACEHOLDER_RE = re.compile(r"`<sha>`|<sha>", re.IGNORECASE)

_LIGHTWEIGHT_DOC_EXTS: frozenset[str] = frozenset({".md", ".rst", ".txt"})
_LIGHTWEIGHT_DOC_DIR_EXTS: frozenset[str] = frozenset({".md", ".rst", ".txt", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp"})
_LIGHTWEIGHT_META_NAMES: frozenset[str] = frozenset({
    "license", "license.txt", "notice", "changelog", "authors", "contributors", "codeowners",
    ".gitignore", ".gitattributes", ".editorconfig", ".dockerignore", ".npmignore", ".mailmap",
})
_ISSUE_SECTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "standard": (("摘要", "## 摘要"), ("现象与根因分析", "## 1. 现象与根因分析"), ("架构归属与影响范围", "## 2. 架构归属与影响范围"), ("预期行为对照", "## 3. 预期行为对照"), ("验收标准", "## 4. 验收标准")),
    "lightweight": (("摘要", "## 摘要"), ("现象与目标", "## 1. 现象与目标"), ("验收标准", "## 2. 验收标准")),
}
_PR_SECTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "standard": (("摘要", "## 摘要"), ("架构变更与清理", "## 1. 架构变更与清理"), ("变更前后行为对照", "## 2. 变更前后行为对照"), ("测试与验证说明", "## 3. 测试与验证说明")),
    "lightweight": (("摘要", "## 摘要"), ("变更清单", "## 1. 变更清单"), ("验证方式", "## 2. 验证方式")),
}
_ISSUE_REQUIRED_KEYS: dict[str, tuple[str, ...]] = {
    "standard": ("问题类别", "关联事项", "观测现象", "根因定位", "目标公共层", "同级影响范围", "待移除旧路径"),
    "lightweight": ("关联事项", "根因状态", "复现条件 / 变更范围", "当前表现与目标"),
}
_PR_REQUIRED_KEYS: dict[str, tuple[str, ...]] = {
    "standard": ("关联事项", "交付范围", "根因修改位置", "同级场景覆盖", "已移除旧路径", "未覆盖项与保留分支", "新增与更新测试", "变更测试断言说明", "最小验证命令"),
    "lightweight": ("关联事项", "已移除旧资产"),
}
_PR_STD_H2_SET: frozenset[str] = frozenset({"架构变更与清理", "变更前后行为对照", "测试与验证说明"})
_PR_STD_FIELD_KEYS: tuple[str, ...] = ("根因修改位置", "同级场景覆盖", "已移除旧路径", "未覆盖项与保留分支", "交付范围")
_REVIEW_VERDICT_MAP: dict[str, str] = {"驳回重构": "reject_refactor", "暂缓合并": "hold", "准予合并": "merge", "早期意见": "comment"}
_REVIEW_EXPECTED_SECTIONS: dict[str, tuple[str, ...]] = {
    "reject_refactor": ("架构与路线评审", "复审验收标准"), "hold": ("架构与路线评审", "阻断问题清单", "复审验收标准"),
    "merge": ("架构与路线评审",), "comment": ("架构与路线评审",),
}
_REVIEW_HOLD_ITEM_KEYS: tuple[str, ...] = ("代码位置", "问题本质", "复现对比", "修复方案", "测试缺口")
_REVIEW_ALLOWED_TOP_KEYS: frozenset[str] = frozenset({"审查对象", "评审结论", "核心结论"})


@dataclass(frozen=True)
class ContractValidationIssue:
    """Single compliance issue reported by Issue, PR, or Review contract validation."""

    code: str
    message: str
    severity: Severity = Severity.ERROR
    lineno: int | None = None


@dataclass(frozen=True)
class ContractValidationResult:
    """Structured result returned by Issue, PR, and Review contract validators."""

    contract_type: str
    mode: str
    valid: bool
    title: str
    issues: tuple[ContractValidationIssue, ...] = ()


@dataclass(frozen=True)
class _DocumentScan:
    """Single-pass Markdown lexical scan results built on L0 markdown_scan."""

    lines: tuple[ScannedMarkdownLine, ...]
    h1_headings: tuple[tuple[str, int], ...]
    raw_headings: tuple[tuple[str, int], ...]
    normalized_headings: frozenset[str]
    html_comment_lines: tuple[int, ...]
    placeholder_lines: tuple[int, ...]
    file_uri_lines: tuple[int, ...]


def _add(
    issues: list[ContractValidationIssue], code: str, message: str, lineno: int | None = None
) -> None:
    """Append a structured ContractValidationIssue."""
    issues.append(ContractValidationIssue(code=code, message=message, lineno=lineno))


def is_lightweight_eligible_paths(changed_files: Sequence[str]) -> bool:
    """Return True only when all changed_files are pure docs, non-runtime meta-config, or pure tests."""
    normalized: list[str] = []
    for raw in changed_files:
        cleaned = raw.strip().replace("\\", "/")
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        if cleaned:
            normalized.append(cleaned)
    if not normalized:
        return False
    for path_str in normalized:
        if is_test_file_path(path_str):
            continue
        lowered = path_str.lower()
        name, suffix = Path(lowered).name, Path(lowered).suffix
        if name in _LIGHTWEIGHT_META_NAMES:
            continue
        if lowered.startswith((".github/issue_template/", ".github/pull_request_template")):
            continue
        if suffix in _LIGHTWEIGHT_DOC_EXTS and not name.startswith(("requirements", "constraints")):
            continue
        if lowered.startswith(("docs/", "specs/")) and suffix in _LIGHTWEIGHT_DOC_DIR_EXTS:
            continue
        return False
    return True


def _line_has_file_uri(sline: ScannedMarkdownLine) -> bool:
    """Return True when line contains a bare file:// URI or inline-code local file:// path."""
    if _FILE_URI_RE.search(sline.text_no_code):
        return True
    return any(m.group(1).strip("/.") for m in _LOCAL_FILE_URI_RE.finditer(sline.text_no_comment))


def _scan_document(text: str) -> _DocumentScan:
    """Scan H1/H2 headings, HTML comments, placeholders, and file:// URIs via L0 markdown_scan."""
    lines = scan_markdown_document(text)
    h1s, raw_h2s, norm_h2s, comments, placeholders, uris = [], [], set(), [], [], []
    for sline in lines:
        if sline.in_fence:
            continue
        if sline.has_html_comment:
            comments.append(sline.lineno)
        if sline.in_html_comment:
            continue
        stripped = sline.text_no_comment.strip()
        if h1_m := _H1_HEADING_RE.match(stripped):
            h1s.append(((h1_m.group(1) or "").strip(), sline.lineno))
        elif h2_m := _H2_HEADING_RE.match(stripped):
            raw_text = h2_m.group(1).strip()
            raw_h2s.append((raw_text, sline.lineno))
            norm_h2s.add(_HEADING_NUM_PREFIX_RE.sub("", raw_text).strip())
        if _line_has_file_uri(sline):
            uris.append(sline.lineno)
        if is_template_placeholder(sline.text_no_comment):
            placeholders.append(sline.lineno)
    return _DocumentScan(lines, tuple(h1s), tuple(raw_h2s), frozenset(norm_h2s), tuple(comments), tuple(placeholders), tuple(uris))


def _extract_title_type(title: str) -> str:
    """Extract leading commit/contract type token from title when present."""
    match = _TITLE_TYPE_RE.match(title.strip())
    return match.group(1) if match else ""


def _pr_layout_flags(text: str, scan: _DocumentScan) -> tuple[bool, bool]:
    """Return (has_standard_pr_layout, has_lightweight_pr_layout) for a PR document."""
    has_std = bool(scan.normalized_headings & _PR_STD_H2_SET) or any(
        extract_contract_field(text, k)[0] for k in _PR_STD_FIELD_KEYS
    )
    has_light = bool(scan.normalized_headings & {"变更清单", "验证方式"}) or extract_contract_field(text, "已移除旧资产")[0]
    return has_std, has_light


def is_lightweight_pr_document(text: str) -> bool:
    """Return True when PR markdown uses lightweight sections/fields without standard PR structure."""
    has_std, has_light = _pr_layout_flags(text, _scan_document(text))
    return has_light and not has_std


def _check_title_and_h1(
    issues: list[ContractValidationIssue], scan: _DocumentScan,
    explicit_title: str | None, validator_fn: Callable[[str], bool], invalid_message: str,
) -> tuple[str, bool, int | None]:
    """Validate explicit title, forbid duplicate H1 in body, and reject missing titles."""
    for _, h1_lineno in scan.h1_headings:
        _add(issues, "duplicate_h1", "正文中禁止重复一级标题（# H1），正文应直接从 `## 摘要` 开始", h1_lineno)
    if explicit_title is not None:
        if not explicit_title.strip():
            _add(issues, "missing_title", "标题不能为空，请通过 `--title` 提供合规标题")
            return "", False, None
        resolved_title, title_lineno = explicit_title, None
    elif scan.h1_headings:
        resolved_title, title_lineno = scan.h1_headings[0]
    else:
        _add(issues, "missing_title", "缺少标题：合规正文不含 `# H1`，请通过 `--title` 显式传入标题")
        return "", False, None
    if not validator_fn(resolved_title):
        _add(issues, "invalid_title", invalid_message, title_lineno)
    return resolved_title, True, title_lineno


def _resolve_issue_mode(text: str, scan: _DocumentScan, title: str, mode: str) -> tuple[str, bool]:
    """Resolve Issue mode and report whether document uses lightweight structure."""
    has_light = (
        "现象与目标" in scan.normalized_headings
        or any(raw.startswith("2") and "验收标准" in raw for raw, _ in scan.raw_headings)
        or any(extract_contract_field(text, k)[0] for k in ("根因状态", "复现条件 / 变更范围", "当前表现与目标"))
    )
    if mode != "auto":
        return mode, has_light
    title_type = _extract_title_type(title)
    if title_type in _ISSUE_STANDARD_ONLY_TYPES and not has_stop_loss_signal(text, include_prose_keywords=False):
        return "standard", has_light
    has_std = (
        bool(scan.normalized_headings & {"现象与根因分析", "架构归属与影响范围", "预期行为对照"})
        or any(raw.startswith("4") and "验收标准" in raw for raw, _ in scan.raw_headings)
        or any(extract_contract_field(text, k)[0] for k in ("目标公共层", "同级影响范围", "待移除旧路径", "问题类别"))
    )
    if has_std:
        return "standard", has_light
    return ("lightweight", has_light) if (has_light or title_type in ("docs", "test", "chore")) else ("standard", has_light)


def _resolve_pr_mode(
    text: str, scan: _DocumentScan, title: str, mode: str, *, paths_require_standard: bool
) -> tuple[str, bool]:
    """Resolve PR mode and report whether document uses lightweight structure."""
    has_std, has_light = _pr_layout_flags(text, scan)
    if mode != "auto":
        return mode, has_light
    title_type = _extract_title_type(title)
    if title_type in _PR_STANDARD_ONLY_TYPES or paths_require_standard or has_std:
        return "standard", has_light
    return ("lightweight", has_light) if (has_light or title_type in ("docs", "test", "chore")) else ("standard", has_light)


def _is_unselected_enum_template(key: str, raw_value: str) -> bool:
    """Return True when a multi-choice template key retains unselected '|' alternatives."""
    if "|" not in raw_value:
        return False
    if key == "交付范围":
        return "分阶段" in raw_value and ("完整交付" in raw_value or "全量交付" in raw_value)
    if key == "问题类别":
        return "架构契约缺陷" in raw_value and "公共逻辑缺陷" in raw_value
    if key == "根因状态":
        return "待排查" in raw_value and ("明确范围" in raw_value or "受阻熔断" in raw_value)
    return False


def _append_clean_output_issues(issues: list[ContractValidationIssue], scan: _DocumentScan, label: str) -> None:
    """Record HTML comments, file:// URIs, and placeholder lines from scan."""
    for lineno in scan.html_comment_lines:
        _add(issues, "html_comment", f"{label}中残留未剥离的 HTML 注释（<!--），成品输出前必须移除", lineno)
    for lineno in scan.file_uri_lines:
        _add(issues, "file_uri", f"{label}中禁止包含本地文件协议绝对链接（file://），请改用仓库相对路径", lineno)
    for lineno in scan.placeholder_lines:
        _add(issues, "placeholder", f"{label}中残留未替换的模板占位符（<...>）", lineno)


def _check_required_fields(
    issues: list[ContractValidationIssue], text: str, keys: tuple[str, ...],
    *, prefix: str = "", lineno: int | None = None, check_enum: bool = False,
) -> None:
    """Validate presence, non-emptiness, and optional unselected enum markers for required keys."""
    for key in keys:
        found, raw_val = extract_contract_field(text, key)
        if not found:
            _add(issues, "missing_field", f"{prefix}缺少必填字段：{key}", lineno)
        elif not raw_val.strip():
            _add(issues, "empty_field", f"{prefix}必填字段“{key}”内容为空，确无内容时请显式填写“无”", lineno)
        elif check_enum and _is_unselected_enum_template(key, raw_val):
            _add(issues, "placeholder", f"{prefix}必填字段“{key}”残留未选定的模板选项占位符：{raw_val}", lineno)


def _append_common_issues(
    issues: list[ContractValidationIssue], text: str, scan: _DocumentScan,
    required_sections: tuple[tuple[str, str], ...], required_keys: tuple[str, ...],
) -> None:
    """Check required sections, clean output constraints, and required bullet keys."""
    for norm_name, display in required_sections:
        if norm_name not in scan.normalized_headings:
            _add(issues, "missing_section", f"缺少必填章节：{display}")
    _append_clean_output_issues(issues, scan, "正文")
    _check_required_fields(issues, text, required_keys, check_enum=True)


def _find_unbound_uncovered_items(raw_uncovered: str) -> list[str]:
    """Return uncovered sub-items that fail to bind an explicit '#<digits>' tracking Issue."""
    raw_lines = [ln.strip() for ln in raw_uncovered.splitlines() if ln.strip()]
    if not raw_lines:
        return []
    if len(raw_lines) > 1:
        items: list[str] = []
        for idx, ln in enumerate(raw_lines):
            cleaned = re.sub(r"^(?:[-*]|\d+[\.、\)）])\s*", "", ln).strip()
            if idx == 0 and cleaned.endswith(("：", ":")) and not _TRACKING_ISSUE_RE.search(cleaned):
                continue
            if cleaned and not is_none_declaration(cleaned):
                items.append(cleaned)
        return [it for it in items if not _TRACKING_ISSUE_RE.search(it)]
    line = raw_lines[0]
    if not _TRACKING_ISSUE_RE.search(line):
        return [line]
    parts = [p.strip() for p in re.split(r"[;；]", line) if p.strip()]
    if len(parts) <= 1:
        return []
    unbound: list[str] = []
    for idx, part in enumerate(parts):
        if _TRACKING_ISSUE_RE.search(part):
            continue
        if (idx == 0 and len(parts) == 2 and _CONTINUATION_CLAUSE_RE.match(parts[1])) or (
            idx > 0 and _CONTINUATION_CLAUSE_RE.match(part)
        ):
            continue
        unbound.append(part)
    return unbound


def validate_pr_delivery_closure(
    text: str, parsed: ParsedPRContract, *, effective_mode: str = "standard"
) -> list[ContractValidationIssue]:
    """Validate PR delivery scope consistency, staged tracking binding, and full-delivery closure."""
    issues: list[ContractValidationIssue] = []
    if parsed.stage_marker is not None and parsed.delivery_scope == "full":
        _add(issues, "delivery_scope_conflict", "标题携带分阶段后缀 `(#N, k/N)` 但“交付范围”声明为完整交付，存在语义冲突")
    if parsed.delivery_stage_marker is not None:
        dk, dn = parsed.delivery_stage_marker
        if dk < 1 or dk > dn:
            _add(issues, "delivery_scope_conflict", f"“交付范围”阶段序号 ({dk}/{dn}) 非法，须满足 1 <= k <= N")
        elif parsed.stage_marker is not None and parsed.stage_marker[1:] != (dk, dn):
            _add(issues, "delivery_scope_conflict", "标题分阶段序号与“交付范围”声明的阶段序号不一致")

    stage_pair = parsed.delivery_stage_marker or (parsed.stage_marker[1:] if parsed.stage_marker is not None else None)
    if parsed.is_staged:
        if parsed.has_uncovered_field:
            raw_val = parsed.uncovered_raw.strip()
            if not raw_val:
                _add(issues, "staged_tracking_missing", "分阶段交付的“未覆盖项与保留分支”不能为空，须列明剩余范围并绑定 `#<编号>`")
            elif is_none_declaration(raw_val):
                if stage_pair is None or stage_pair[0] < stage_pair[1]:
                    stage_desc = f"({stage_pair[0]}/{stage_pair[1]}) 尚未完成终阶段（k < N）" if stage_pair else "未标明终阶段 (N/N)"
                    _add(issues, "staged_uncovered_required", f"分阶段交付 {stage_desc}，“未覆盖项与保留分支”不可填“无”")
            elif _find_unbound_uncovered_items(raw_val):
                _add(issues, "staged_tracking_missing", "分阶段交付在“未覆盖项与保留分支”中存在未绑定 `#<数字>` 跟踪 Issue 的条目")
        elif effective_mode == "standard" and (stage_pair is None or stage_pair[0] < stage_pair[1]):
            _add(issues, "staged_tracking_missing", "分阶段交付标准版 PR 须填写“未覆盖项与保留分支”并逐项绑定跟踪 Issue（如 #42）")
    elif parsed.has_uncovered_field:
        raw_val = parsed.uncovered_raw.strip()
        if raw_val and not is_none_declaration(raw_val):
            has_ext_dep = bool(_EXTERNAL_DEPRECATION_KW_RE.search(raw_val) and _DEPRECATION_PLAN_RE.search(raw_val))
            if not has_ext_dep:
                _add(issues, "uncovered_in_full_delivery", "非分阶段（完整交付）PR 的“未覆盖项与保留分支”非“无”且未声明明确的外部公共契约弃用期与清理计划")
    return issues


def _finalize_result(
    contract_type: str, mode: str, title: str, issues: list[ContractValidationIssue]
) -> ContractValidationResult:
    """Build immutable ContractValidationResult with error-based validity."""
    has_error = any(i.severity in (Severity.ERROR, Severity.FATAL) for i in issues)
    return ContractValidationResult(contract_type, mode, not has_error, title, tuple(issues))


def validate_issue_contract(
    text: str, *, title: str | None = None, mode: str = "auto"
) -> ContractValidationResult:
    """Validate an Issue markdown document against specs/issue_contract.md."""
    if mode not in _VALID_MODES:
        raise ValueError(f"Invalid contract validation mode: {mode!r}")
    scan = _scan_document(text)
    issues: list[ContractValidationIssue] = []
    resolved_title, _, title_lineno = _check_title_and_h1(
        issues, scan, title, validate_issue_title,
        "Issue 标题不合规：须满足 <bug|feat|refactor|perf|docs|test|chore>(<scope>): <简体中文描述>，且冒号后中文描述正文 <= 35 字",
    )
    effective_mode, has_light = _resolve_issue_mode(text, scan, resolved_title, mode)
    title_type = _extract_title_type(resolved_title)
    is_stop_loss = has_stop_loss_signal(text, include_prose_keywords=False)
    if title_type in _ISSUE_STANDARD_ONLY_TYPES and not is_stop_loss and (effective_mode == "lightweight" or has_light):
        _add(issues, "mode_mismatch", f"Issue 类型 `{title_type}` 须使用完整根因版模板（仅 `根因状态：受阻熔断汇报` 允许走轻量版）", title_lineno)
    _append_common_issues(issues, text, scan, _ISSUE_SECTIONS[effective_mode], _ISSUE_REQUIRED_KEYS[effective_mode])
    if is_stop_loss and not has_counterexample_details_block(text):
        _add(issues, "missing_counterexample", "受阻熔断汇报必须在 `<details>` 折叠块中提供非空最小复现反例代码块")
    if effective_mode == "standard" and not extract_comparison_rows(text):
        _add(issues, "empty_comparison_table", "完整根因版 Issue 的 `## 3. 预期行为对照` 须包含至少 1 行有效对照数据")
    return _finalize_result("issue", effective_mode, resolved_title, issues)


def _collect_changed_paths(changed_files: Sequence[str] | None, diff_text: str | None) -> list[str]:
    """Collect deduplicated changed file paths from explicit changed_files and optional diff_text."""
    paths: list[str] = []
    for item in changed_files or ():
        if (cleaned := item.strip()) and cleaned not in paths:
            paths.append(cleaned)
    if diff_text and diff_text.strip():
        for diff_path, _ in split_diff_blocks(diff_text):
            if (cleaned := diff_path.strip()) and cleaned not in paths:
                paths.append(cleaned)
    return paths


def validate_pr_contract(
    text: str, *, title: str | None = None, mode: str = "auto", is_draft: bool = False,
    changed_files: Sequence[str] | None = None, diff_text: str | None = None,
) -> ContractValidationResult:
    """Validate a PR markdown document against specs/pr_contract.md."""
    if mode not in _VALID_MODES:
        raise ValueError(f"Invalid contract validation mode: {mode!r}")
    scan = _scan_document(text)
    issues: list[ContractValidationIssue] = []
    resolved_title, has_title, title_lineno = _check_title_and_h1(
        issues, scan, title, validate_pr_title,
        "PR 标题不合规：须满足 <feat|fix|refactor|perf|docs|test|chore>(<scope>): <简体中文描述>（可选附 (#<Issue编号>, k/N) 且 1<=k<=N），冒号后中文描述正文 <= 35 字",
    )
    effective_paths = _collect_changed_paths(changed_files, diff_text)
    paths_require_standard = bool(effective_paths) and not is_lightweight_eligible_paths(effective_paths)
    effective_mode, has_light = _resolve_pr_mode(text, scan, resolved_title, mode, paths_require_standard=paths_require_standard)
    title_type = _extract_title_type(resolved_title)
    if paths_require_standard and (effective_mode == "lightweight" or has_light):
        _add(issues, "mode_mismatch", "客观变更路径包含生产代码或影响运行时/静态规则语义的配置，禁止使用轻量版模板", title_lineno)
    elif title_type in _PR_STANDARD_ONLY_TYPES and (effective_mode == "lightweight" or has_light):
        _add(issues, "mode_mismatch", f"PR 类型 `{title_type}` 涉及业务代码或公共接口变动，不可使用轻量版模板", title_lineno)

    _append_common_issues(issues, text, scan, _PR_SECTIONS[effective_mode], _PR_REQUIRED_KEYS[effective_mode])
    if effective_mode == "standard":
        for core_key in ("根因修改位置", "同级场景覆盖"):
            found, raw_val = extract_contract_field(text, core_key)
            if found and raw_val.strip() and is_none_declaration(raw_val):
                _add(issues, "invalid_none_declaration", f"标准版核心字段“{core_key}”不可填写“无”，须写明具体位置与同级覆盖范围")
        if not extract_comparison_rows(text):
            _add(issues, "empty_comparison_table", "标准版 PR 的 `## 2. 变更前后行为对照` 须包含至少 1 行有效对照数据")

    parsed = parse_pr_contract(text, title=resolved_title if has_title else None, is_draft=is_draft)
    issues.extend(validate_pr_delivery_closure(text, parsed, effective_mode=effective_mode))
    if parsed.is_wip and not is_draft:
        _add(issues, "draft_mismatch", "WIP 未完成草稿必须启用 Draft 状态（--draft / is_draft=True），不可处于 Ready 状态")
    return _finalize_result("pr", effective_mode, resolved_title, issues)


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


def _validate_review_top_summary(
    preamble: list[ScannedMarkdownLine], issues: list[ContractValidationIssue]
) -> str:
    """Validate review top-of-screen 3 fields and return resolved canonical verdict mode."""
    found_keys: dict[str, tuple[str, int]] = {}
    for sline in preamble:
        if sline.in_fence or sline.in_html_comment:
            continue
        if not (match := _REVIEW_BULLET_KEY_RE.match(sline.text_no_comment.strip())):
            continue
        key, val = match.group(1).strip(), match.group(2).strip()
        if key not in _REVIEW_ALLOWED_TOP_KEYS:
            _add(issues, "unexpected_field", f"评审报告首屏仅允许“审查对象 / 评审结论 / 核心结论”，禁止多余字段：{key}", sline.lineno)
            continue
        found_keys.setdefault(key, (val, sline.lineno))

    for key in ("审查对象", "核心结论"):
        if key not in found_keys:
            _add(issues, "missing_field", f"评审报告首屏缺少必填字段：{key}")
        elif not found_keys[key][0]:
            _add(issues, "empty_field", f"首屏字段“{key}”不能为空", found_keys[key][1])
    if "评审结论" not in found_keys:
        _add(issues, "missing_field", "评审报告首屏缺少必填字段：评审结论")
        return "unknown"

    verdict_raw, verdict_lineno = found_keys["评审结论"]
    if "|" in verdict_raw:
        _add(issues, "placeholder", "“评审结论”残留未选定多选模板占位符", verdict_lineno)
        return "unknown"
    cleaned_verdict = verdict_raw.strip("` \t")
    if cleaned_verdict not in _REVIEW_VERDICT_MAP:
        _add(issues, "invalid_verdict", f"“评审结论”须为 `驳回重构` / `暂缓合并` / `准予合并` / `早期意见` 之一，当前为：{verdict_raw}", verdict_lineno)
        return "unknown"
    return _REVIEW_VERDICT_MAP[cleaned_verdict]


def _validate_review_hold_items(
    sec_lines: list[ScannedMarkdownLine], issues: list[ContractValidationIssue]
) -> None:
    """Validate that every HOLD blocking item contains all 5 mandatory non-empty sub-keys."""
    _, items = _slice_sections_by_heading(sec_lines, _H3_HEADING_RE)
    if not items:
        _add(issues, "missing_blocking_item", "`## 2. 阻断问题清单` 须包含至少 1 条 `### [P0/P1-序号]` 阻断项")
        return
    for title, lineno, body in items:
        if not _REVIEW_BLOCKING_H3_RE.match(title):
            _add(issues, "invalid_blocking_heading", f"阻断项标题须以 `[P0-序号]` 或 `[P1-序号]` 开头：{title}", lineno)
        body_text = "\n".join(ln.raw for ln in body)
        _check_required_fields(issues, body_text, _REVIEW_HOLD_ITEM_KEYS, prefix=f"阻断项 `{title}` ", lineno=lineno)


def _validate_review_sections(
    sections: list[tuple[str, int, list[ScannedMarkdownLine]]], verdict_mode: str, issues: list[ContractValidationIssue],
) -> None:
    """Validate review H2 numbering continuity, verdict-specific sections, and required body fields."""
    numbered: list[tuple[int, str, int, list[ScannedMarkdownLine]]] = []
    appendices: list[tuple[str, int]] = []
    for raw_title, lineno, sec_lines in sections:
        if num_match := _NUMBERED_H2_RE.match(raw_title):
            numbered.append((int(num_match.group(1)), num_match.group(2).strip(), lineno, sec_lines))
        else:
            appendices.append((raw_title, lineno))
    for exp_idx, (act_num, _, lineno, _) in enumerate(numbered, start=1):
        if act_num != exp_idx:
            _add(issues, "section_numbering", f"评审报告章节编号不连续：期望 `## {exp_idx}.`，实际为 `## {act_num}.`", lineno)
            break
    if verdict_mode not in _REVIEW_EXPECTED_SECTIONS:
        return
    expected_names = _REVIEW_EXPECTED_SECTIONS[verdict_mode]
    actual_names = tuple(name for _, name, _, _ in numbered)
    for idx, exp_name in enumerate(expected_names, start=1):
        if exp_name not in actual_names:
            _add(issues, "missing_section", f"缺少必填章节：`## {idx}. {exp_name}`")
    for _, act_name, lineno, _ in numbered:
        if act_name not in expected_names:
            _add(issues, "unexpected_section", f"评审结论 `{verdict_mode}` 下不应出现章节：{act_name}", lineno)
    if set(actual_names) == set(expected_names) and actual_names != expected_names:
        _add(issues, "section_order", f"评审章节顺序不合规：期望 {' -> '.join(expected_names)}")
    for app_title, lineno in appendices:
        if app_title != "附：非阻断建议（P2）" or verdict_mode not in ("merge", "comment"):
            _add(issues, "unexpected_section", f"非预期的附录章节标题：{app_title}", lineno)

    sec_by_name = {name: sec_lines for _, name, _, sec_lines in numbered}
    if verdict_mode == "reject_refactor" and "架构与路线评审" in sec_by_name:
        sec1_text = "\n".join(ln.raw for ln in sec_by_name["架构与路线评审"])
        _check_required_fields(issues, sec1_text, ("宏观驳回证据", "更简等价方案草图", "原方案代价对比", "涉及路径"), prefix="`驳回重构` `## 1` ")
    if verdict_mode == "hold" and "阻断问题清单" in sec_by_name:
        _validate_review_hold_items(sec_by_name["阻断问题清单"], issues)
    if verdict_mode in ("reject_refactor", "hold") and "复审验收标准" in sec_by_name:
        has_checkbox = any(
            not ln.in_fence and not ln.in_html_comment and _REVIEW_CHECKBOX_RE.match(ln.text_no_comment.strip())
            for ln in sec_by_name["复审验收标准"]
        )
        if not has_checkbox:
            _add(issues, "missing_acceptance_item", "`复审验收标准` 须包含至少 1 条 `- [ ]` 验收项")


def validate_review_contract(text: str) -> ContractValidationResult:
    """Validate a PR Review markdown report against specs/review_contract.md four-state rules."""
    scan = _scan_document(text)
    issues: list[ContractValidationIssue] = []
    resolved_h1 = ""
    if not scan.h1_headings:
        _add(issues, "missing_title", "评审报告缺少一级标题（`# PR 审查报告` 或 `# PR #<编号> 审查报告`）")
    else:
        resolved_h1, h1_lineno = scan.h1_headings[0]
        if not _REVIEW_H1_RE.fullmatch(resolved_h1):
            _add(issues, "invalid_title", f"评审报告一级标题不合规：{resolved_h1!r}，须为 `# PR 审查报告` 或 `# PR #<编号> 审查报告`", h1_lineno)
        for _, extra_lineno in scan.h1_headings[1:]:
            _add(issues, "duplicate_h1", "评审报告正文中禁止出现多个一级标题", extra_lineno)

    _append_clean_output_issues(issues, scan, "评审报告")
    for sline in scan.lines:
        if not sline.in_fence and not sline.in_html_comment and _REVIEW_SHA_PLACEHOLDER_RE.search(sline.text_no_comment):
            _add(issues, "placeholder", "评审报告残留未替换的 `<sha>` 占位符", sline.lineno)

    preamble, sections = _slice_sections_by_heading(scan.lines, _H2_HEADING_RE)
    verdict_mode = _validate_review_top_summary(preamble, issues)
    _validate_review_sections(sections, verdict_mode, issues)
    return _finalize_result("review", verdict_mode, resolved_h1, issues)
