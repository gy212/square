"""Deterministic contract validator aligned with specs/issue_contract.md and specs/pr_contract.md."""

from __future__ import annotations

from dataclasses import dataclass
import re

from harness.adjudication.contract_parser import (
    extract_contract_field,
    extract_leading_h1_title,
    is_fence_close,
    is_none_declaration,
    is_template_placeholder,
    match_fence_open,
    parse_pr_contract,
    strip_inline_code_spans,
    validate_issue_title,
    validate_pr_title,
)
from harness.foundation.types import Severity

_VALID_MODES: frozenset[str] = frozenset({"auto", "standard", "lightweight"})
_PR_STANDARD_ONLY_TYPES: frozenset[str] = frozenset({"feat", "fix", "refactor", "perf"})
_PR_OPTIONAL_KEYS: tuple[str, ...] = ("PR 状态",)
_H2_HEADING_RE = re.compile(r"^##(?!#)\s+(.*)$")
_HEADING_NUM_PREFIX_RE = re.compile(r"^\d+[\.、\s]\s*")
_TITLE_TYPE_RE = re.compile(r"^([a-z]+)\([a-zA-Z0-9_\-/]+\):")
_DRAFT_TITLE_RE = re.compile(r"^\s*(?:\[Draft\]|Draft[\s:：\-])", re.IGNORECASE)

_ISSUE_STANDARD_SECTIONS: tuple[tuple[str, str], ...] = (
    ("摘要", "## 摘要"),
    ("现象与根因分析", "## 1. 现象与根因分析"),
    ("架构归属与影响范围", "## 2. 架构归属与影响范围"),
    ("预期行为对照", "## 3. 预期行为对照"),
    ("验收标准", "## 4. 验收标准"),
)
_ISSUE_LIGHTWEIGHT_SECTIONS: tuple[tuple[str, str], ...] = (
    ("摘要", "## 摘要"),
    ("现象与目标", "## 1. 现象与目标"),
    ("验收标准", "## 2. 验收标准"),
)
_PR_STANDARD_SECTIONS: tuple[tuple[str, str], ...] = (
    ("摘要", "## 摘要"),
    ("架构变更与清理", "## 1. 架构变更与清理"),
    ("变更前后行为对照", "## 2. 变更前后行为对照"),
    ("测试与验证说明", "## 3. 测试与验证说明"),
)
_PR_LIGHTWEIGHT_SECTIONS: tuple[tuple[str, str], ...] = (
    ("摘要", "## 摘要"),
    ("变更清单", "## 1. 变更清单"),
    ("验证方式", "## 2. 验证方式"),
)

_ISSUE_REQUIRED_KEYS: dict[str, tuple[str, ...]] = {
    "standard": (
        "问题类别", "关联事项", "观测现象", "根因定位",
        "目标公共层", "同级影响范围", "待移除旧路径",
    ),
    "lightweight": (
        "关联事项", "根因状态", "复现条件 / 变更范围", "当前表现与目标",
    ),
}
_PR_REQUIRED_KEYS: dict[str, tuple[str, ...]] = {
    "standard": (
        "关联事项", "交付范围", "根因修改位置", "同级场景覆盖",
        "已移除旧路径", "未覆盖项与保留分支", "新增与更新测试",
        "变更测试断言说明", "最小验证命令",
    ),
    "lightweight": ("关联事项", "已移除旧资产"),
}


@dataclass(frozen=True)
class ContractValidationIssue:
    """Single compliance issue reported by Issue or PR contract validation."""

    code: str
    message: str
    severity: Severity = Severity.ERROR
    lineno: int | None = None


@dataclass(frozen=True)
class ContractValidationResult:
    """Structured result returned by Issue and PR contract validators."""

    contract_type: str
    mode: str
    valid: bool
    title: str
    issues: tuple[ContractValidationIssue, ...] = ()


@dataclass(frozen=True)
class _DocumentScan:
    """Single-pass non-fenced markdown scan results."""

    raw_headings: tuple[tuple[str, int], ...]
    normalized_headings: frozenset[str]
    html_comment_lines: tuple[int, ...]
    placeholder_lines: tuple[int, ...]


def _scan_document(text: str) -> _DocumentScan:
    """Scan H2 headings, non-fenced HTML comments, and placeholder lines in one pass."""
    raw_headings: list[tuple[str, int]] = []
    normalized: set[str] = set()
    comment_lines: list[int] = []
    placeholder_lines: list[int] = []
    fence_prefix: str | None = None

    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if fence_prefix is not None:
            if is_fence_close(stripped, fence_prefix):
                fence_prefix = None
            continue
        opened = match_fence_open(stripped)
        if opened is not None:
            fence_prefix = opened
            continue

        h2_match = _H2_HEADING_RE.match(stripped)
        if h2_match:
            raw_text = h2_match.group(1).strip()
            raw_headings.append((raw_text, lineno))
            normalized.add(_HEADING_NUM_PREFIX_RE.sub("", raw_text).strip())

        line_no_inline_code = strip_inline_code_spans(line)
        if "<!--" in line_no_inline_code:
            comment_lines.append(lineno)
            continue

        if is_template_placeholder(line_no_inline_code):
            placeholder_lines.append(lineno)

    return _DocumentScan(
        raw_headings=tuple(raw_headings),
        normalized_headings=frozenset(normalized),
        html_comment_lines=tuple(comment_lines),
        placeholder_lines=tuple(placeholder_lines),
    )


def _extract_title_type(title: str) -> str:
    """Extract leading commit/contract type token from title when present."""
    match = _TITLE_TYPE_RE.match(title.strip())
    return match.group(1) if match else ""


def _resolve_title(text: str, explicit_title: str | None) -> tuple[str, bool, int | None]:
    """Resolve effective title, whether title validation applies, and optional line number."""
    if explicit_title is not None:
        return explicit_title, True, None
    extracted, lineno = extract_leading_h1_title(text)
    if extracted is not None:
        return extracted, True, lineno
    return "", False, None


def _resolve_issue_mode(text: str, scan: _DocumentScan, title: str, mode: str) -> str:
    """Resolve effective Issue contract mode ('standard' or 'lightweight')."""
    if mode != "auto":
        return mode
    has_std_heading = bool(
        scan.normalized_headings & {"现象与根因分析", "架构归属与影响范围", "预期行为对照"}
    ) or any(raw.startswith("4") and "验收标准" in raw for raw, _ in scan.raw_headings)
    has_std_field = any(
        extract_contract_field(text, key)[0]
        for key in ("目标公共层", "同级影响范围", "待移除旧路径", "问题类别")
    )
    if has_std_heading or has_std_field:
        return "standard"

    has_light_heading = "现象与目标" in scan.normalized_headings or any(
        raw.startswith("2") and "验收标准" in raw for raw, _ in scan.raw_headings
    )
    has_light_field = any(
        extract_contract_field(text, key)[0]
        for key in ("根因状态", "复现条件 / 变更范围", "当前表现与目标")
    )
    if has_light_heading or has_light_field:
        return "lightweight"
    if _extract_title_type(title) in ("docs", "test", "chore"):
        return "lightweight"
    return "standard"


def _resolve_pr_mode(text: str, scan: _DocumentScan, title: str, mode: str) -> str:
    """Resolve effective PR contract mode ('standard' or 'lightweight')."""
    if mode != "auto":
        return mode
    title_type = _extract_title_type(title)
    if title_type in _PR_STANDARD_ONLY_TYPES:
        return "standard"
    has_std_heading = bool(
        scan.normalized_headings & {"架构变更与清理", "变更前后行为对照", "测试与验证说明"}
    )
    has_std_field = any(
        extract_contract_field(text, key)[0]
        for key in ("根因修改位置", "同级场景覆盖", "已移除旧路径", "未覆盖项与保留分支", "交付范围")
    )
    if has_std_heading or has_std_field:
        return "standard"

    has_light_heading = bool(scan.normalized_headings & {"变更清单", "验证方式"})
    has_light_field = extract_contract_field(text, "已移除旧资产")[0]
    if has_light_heading or has_light_field:
        return "lightweight"
    if title_type in ("docs", "test", "chore"):
        return "lightweight"
    return "standard"


def _is_unselected_enum_template(key: str, raw_value: str) -> bool:
    """Return True when a multi-choice template key retains unselected '|' alternatives."""
    if "|" not in raw_value:
        return False
    lowered = raw_value.lower()
    if key == "交付范围":
        return "分阶段" in raw_value and ("完整交付" in raw_value or "全量交付" in raw_value)
    if key == "PR 状态":
        return "draft" in lowered and "ready" in lowered
    if key == "问题类别":
        return "架构契约缺陷" in raw_value and "公共逻辑缺陷" in raw_value
    if key == "根因状态":
        return "待排查" in raw_value and ("明确范围" in raw_value or "受阻熔断" in raw_value)
    return False


def _check_field_value(
    issues: list[ContractValidationIssue],
    key: str,
    raw_val: str,
    *,
    required: bool,
) -> None:
    """Validate non-empty value, unselected template choices, and standalone backtick placeholders."""
    stripped = raw_val.strip()
    label = "必填字段" if required else "字段"
    if not stripped:
        issues.append(
            ContractValidationIssue(
                code="empty_field",
                message=f"{label}“{key}”内容为空，确无内容时请显式填写“无”",
            )
        )
    elif _is_unselected_enum_template(key, raw_val):
        issues.append(
            ContractValidationIssue(
                code="placeholder",
                message=f"{label}“{key}”残留未选定的模板选项占位符：{raw_val}",
            )
        )
    elif (
        stripped.startswith("`")
        and stripped.endswith("`")
        and is_template_placeholder(stripped, allow_standalone_backtick=True)
    ):
        issues.append(
            ContractValidationIssue(
                code="placeholder",
                message=f"{label}“{key}”残留未替换的模板占位符：{stripped}",
            )
        )


def _append_common_issues(
    issues: list[ContractValidationIssue],
    text: str,
    scan: _DocumentScan,
    required_sections: tuple[tuple[str, str], ...],
    required_keys: tuple[str, ...],
    optional_keys: tuple[str, ...] = (),
) -> None:
    """Check required sections, HTML comments, placeholders, required keys, and optional enum keys."""
    for norm_name, display in required_sections:
        if norm_name not in scan.normalized_headings:
            issues.append(
                ContractValidationIssue(
                    code="missing_section",
                    message=f"缺少必填章节：{display}",
                )
            )

    for lineno in scan.html_comment_lines:
        issues.append(
            ContractValidationIssue(
                code="html_comment",
                message="正文中残留未剥离的 HTML 注释（<!--），成品输出前必须移除",
                lineno=lineno,
            )
        )

    for lineno in scan.placeholder_lines:
        issues.append(
            ContractValidationIssue(
                code="placeholder",
                message="正文中残留未替换的模板占位符（<...>）",
                lineno=lineno,
            )
        )

    for key in required_keys:
        found, raw_val = extract_contract_field(text, key)
        if not found:
            issues.append(
                ContractValidationIssue(
                    code="missing_field",
                    message=f"缺少必填字段：{key}",
                )
            )
            continue
        _check_field_value(issues, key, raw_val, required=True)

    for key in optional_keys:
        found, raw_val = extract_contract_field(text, key)
        if found:
            _check_field_value(issues, key, raw_val, required=False)


def _finalize_result(
    contract_type: str,
    mode: str,
    title: str,
    issues: list[ContractValidationIssue],
) -> ContractValidationResult:
    """Build immutable ContractValidationResult with error-based validity."""
    has_error = any(i.severity in (Severity.ERROR, Severity.FATAL) for i in issues)
    return ContractValidationResult(
        contract_type=contract_type,
        mode=mode,
        valid=not has_error,
        title=title,
        issues=tuple(issues),
    )


def validate_issue_contract(
    text: str,
    *,
    title: str | None = None,
    mode: str = "auto",
) -> ContractValidationResult:
    """Validate an Issue markdown document against specs/issue_contract.md."""
    if mode not in _VALID_MODES:
        raise ValueError(f"Invalid contract validation mode: {mode!r}")

    resolved_title, should_check_title, title_lineno = _resolve_title(text, title)
    scan = _scan_document(text)
    effective_mode = _resolve_issue_mode(text, scan, resolved_title, mode)
    issues: list[ContractValidationIssue] = []

    if should_check_title and not validate_issue_title(resolved_title):
        issues.append(
            ContractValidationIssue(
                code="invalid_title",
                message=(
                    "Issue 标题不合规：须满足 <bug|feat|refactor|perf|docs|test|chore>"
                    "(<scope>): <简体中文描述>，且冒号后中文描述正文 <= 35 字"
                ),
                lineno=title_lineno,
            )
        )

    sections = (
        _ISSUE_STANDARD_SECTIONS if effective_mode == "standard" else _ISSUE_LIGHTWEIGHT_SECTIONS
    )
    _append_common_issues(issues, text, scan, sections, _ISSUE_REQUIRED_KEYS[effective_mode])
    return _finalize_result("issue", effective_mode, resolved_title, issues)


def validate_pr_contract(
    text: str,
    *,
    title: str | None = None,
    mode: str = "auto",
) -> ContractValidationResult:
    """Validate a PR markdown document against specs/pr_contract.md."""
    if mode not in _VALID_MODES:
        raise ValueError(f"Invalid contract validation mode: {mode!r}")

    resolved_title, should_check_title, title_lineno = _resolve_title(text, title)
    scan = _scan_document(text)
    effective_mode = _resolve_pr_mode(text, scan, resolved_title, mode)
    issues: list[ContractValidationIssue] = []

    if should_check_title and not validate_pr_title(resolved_title):
        issues.append(
            ContractValidationIssue(
                code="invalid_title",
                message=(
                    "PR 标题不合规：须满足 <feat|fix|refactor|perf|docs|test|chore>"
                    "(<scope>): <简体中文描述>（可选附 (#<Issue编号>, k/N) 且 1<=k<=N），"
                    "冒号后中文描述正文 <= 35 字"
                ),
                lineno=title_lineno,
            )
        )

    title_type = _extract_title_type(resolved_title)
    if effective_mode == "lightweight" and title_type in _PR_STANDARD_ONLY_TYPES:
        issues.append(
            ContractValidationIssue(
                code="mode_mismatch",
                message=(
                    f"PR 类型 `{title_type}` 涉及业务代码或公共接口变动，"
                    "不可使用轻量版模板（轻量版仅限纯 docs/test/chore 变更）"
                ),
                lineno=title_lineno,
            )
        )

    sections = _PR_STANDARD_SECTIONS if effective_mode == "standard" else _PR_LIGHTWEIGHT_SECTIONS
    _append_common_issues(
        issues,
        text,
        scan,
        sections,
        _PR_REQUIRED_KEYS[effective_mode],
        optional_keys=_PR_OPTIONAL_KEYS,
    )

    parsed = parse_pr_contract(text, title=resolved_title if should_check_title else None)
    if parsed.is_staged:
        if parsed.has_uncovered_field:
            if (
                parsed.uncovered_raw.strip()
                and not is_none_declaration(parsed.uncovered_raw)
                and not parsed.has_tracking_issue
            ):
                issues.append(
                    ContractValidationIssue(
                        code="staged_tracking_missing",
                        message="分阶段交付在“未覆盖项与保留分支”中声明了未覆盖项，但未绑定后续跟踪 Issue 编号（如 #42）",
                    )
                )
        elif effective_mode == "standard" and (
            parsed.stage_marker is None or parsed.stage_marker[1] < parsed.stage_marker[2]
        ):
            issues.append(
                ContractValidationIssue(
                    code="staged_tracking_missing",
                    message="分阶段交付标准版 PR 须填写“未覆盖项与保留分支”并绑定后续跟踪 Issue 编号（如 #42）",
                )
            )

    if parsed.is_wip and not parsed.is_draft:
        issues.append(
            ContractValidationIssue(
                code="draft_mismatch",
                message="WIP 未完成草稿必须设为 Draft 状态，不可保持 Ready 或省略 Draft 标记",
            )
        )
    elif _DRAFT_TITLE_RE.search(resolved_title) and parsed.pr_status == "ready":
        issues.append(
            ContractValidationIssue(
                code="draft_mismatch",
                message="标题标记为 Draft 草稿但 PR 状态声明为 Ready，存在状态冲突",
            )
        )

    return _finalize_result("pr", effective_mode, resolved_title, issues)
