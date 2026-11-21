"""CLI runner and output formatter for Issue, PR, and Review contract validation."""

from __future__ import annotations

from collections.abc import Sequence
import json
from pathlib import Path
import stat
import sys

from harness.adjudication import (
    ContractValidationIssue,
    ContractValidationResult,
    validate_issue_contract,
    validate_pr_contract,
    validate_review_contract,
)
from harness.foundation.types import Severity

_CONTRACT_TYPES: frozenset[str] = frozenset({"issue", "pr", "review"})
_CONTRACT_MODES: frozenset[str] = frozenset({"auto", "standard", "lightweight"})
_OUTPUT_FORMATS: frozenset[str] = frozenset({"text", "json"})
_TYPE_LABELS: dict[str, str] = {"issue": "Issue", "pr": "PR", "review": "Review"}
_MODE_LABELS: dict[str, str] = {
    "standard": "标准版",
    "lightweight": "轻量版",
    "auto": "自动",
    "reject_refactor": "驳回重构",
    "hold": "暂缓合并",
    "merge": "准予合并",
    "comment": "早期意见",
    "unknown": "未识别",
}


def _severity_value(severity: Severity | str) -> str:
    """Return canonical lowercase severity string."""
    return severity.value if isinstance(severity, Severity) else str(severity).lower()


def _format_issue_line(index: int, issue: ContractValidationIssue) -> str:
    """Render a single contract validation finding for terminal output."""
    sev = _severity_value(issue.severity).upper()
    loc = f" (L{issue.lineno})" if issue.lineno is not None else ""
    return f"{index}. [{sev}][{issue.code}]{loc} {issue.message}"


def format_contract_result_text(result: ContractValidationResult) -> str:
    """Format ContractValidationResult into a clear Chinese terminal report."""
    type_label = _TYPE_LABELS.get(result.contract_type, result.contract_type)
    mode_label = _MODE_LABELS.get(result.mode, result.mode)
    title_display = result.title.strip() if result.title else "（未提供）"
    issue_count = len(result.issues)

    if result.valid:
        header = f"[PASS] {type_label} 契约校验通过（模式：{mode_label}）"
    else:
        header = (
            f"[FAIL] {type_label} 契约校验未通过"
            f"（模式：{mode_label}，共 {issue_count} 项问题）"
        )

    lines: list[str] = [
        header,
        f"标题：{title_display}",
        f"问题数：{issue_count}",
    ]
    for idx, issue in enumerate(result.issues, start=1):
        lines.append(_format_issue_line(idx, issue))
    return "\n".join(lines) + "\n"


def format_contract_result_json(result: ContractValidationResult) -> str:
    """Serialize ContractValidationResult into structured JSON output."""
    payload = {
        "contract_type": result.contract_type,
        "mode": result.mode,
        "valid": result.valid,
        "title": result.title,
        "issue_count": len(result.issues),
        "issues": [
            {
                "code": issue.code,
                "severity": _severity_value(issue.severity),
                "lineno": issue.lineno,
                "message": issue.message,
            }
            for issue in result.issues
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _read_stdin_strict() -> str | int:
    """Read contract text from stdin with strict UTF-8 decoding and single-BOM stripping."""
    try:
        buf = getattr(sys.stdin, "buffer", None)
        if buf is not None:
            return buf.read().decode("utf-8-sig", errors="strict")
        raw_text = sys.stdin.read()
        for idx, ch in enumerate(raw_text):
            if 0xD800 <= ord(ch) <= 0xDFFF:
                raise UnicodeDecodeError(
                    "utf-8", b"", idx, idx + 1, "surrogates not allowed in contract input"
                )
        return raw_text[1:] if raw_text.startswith("\ufeff") else raw_text
    except (OSError, UnicodeDecodeError) as err:
        sys.stderr.write(f"Error: Failed to read contract content from stdin: {err}\n")
        return 2


def _read_text_file(raw_target: str, *, label: str) -> str | int:
    """Read UTF-8 (optional BOM) text file safely, returning exit code 2 on I/O or decode errors."""
    target = Path(raw_target)
    try:
        st = target.stat()
        if stat.S_ISDIR(st.st_mode):
            sys.stderr.write(
                f"Error: {label} path is a directory, expected a file: {raw_target}\n"
            )
            return 2
        return target.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        sys.stderr.write(f"Error: {label} file not found: {raw_target}\n")
        return 2
    except (OSError, UnicodeDecodeError, ValueError) as err:
        sys.stderr.write(
            f"Error: Failed to read {label.lower()} file '{raw_target}': {err}\n"
        )
        return 2


def _read_contract_input(file_path: str | Path) -> str | int:
    """Read contract Markdown text from file path or stdin ('-'), failing fast on errors."""
    raw_target = str(file_path)
    if raw_target == "-":
        return _read_stdin_strict()
    return _read_text_file(raw_target, label="Contract")


def run_contract_check(
    *,
    contract_type: str,
    file_path: str | Path,
    title: str | None = None,
    mode: str = "auto",
    output_format: str = "text",
    diff_path: str | Path | None = None,
    changed_files: Sequence[str] | None = None,
    is_draft: bool = False,
) -> int:
    """Validate an Issue, PR, or Review contract document and emit formatted output."""
    if contract_type not in _CONTRACT_TYPES:
        sys.stderr.write(
            f"Error: Unsupported contract type '{contract_type}'. Must be 'issue', 'pr', or 'review'.\n"
        )
        return 2
    if mode not in _CONTRACT_MODES:
        sys.stderr.write(
            f"Error: Unsupported contract mode '{mode}'. "
            "Must be 'auto', 'standard', or 'lightweight'.\n"
        )
        return 2
    if output_format not in _OUTPUT_FORMATS:
        sys.stderr.write(
            f"Error: Unsupported output format '{output_format}'. Must be 'text' or 'json'.\n"
        )
        return 2
    if contract_type != "pr" and (diff_path is not None or changed_files or is_draft):
        sys.stderr.write(
            "Error: --diff, --changed-file, and --draft are only supported with --type pr "
            f"(got '{contract_type}').\n"
        )
        return 2

    loaded = _read_contract_input(file_path)
    if isinstance(loaded, int):
        return loaded

    diff_text: str | None = None
    if diff_path is not None:
        loaded_diff = _read_text_file(str(diff_path), label="Diff")
        if isinstance(loaded_diff, int):
            return loaded_diff
        diff_text = loaded_diff

    try:
        if contract_type == "issue":
            result = validate_issue_contract(loaded, title=title, mode=mode)
        elif contract_type == "pr":
            result = validate_pr_contract(
                loaded,
                title=title,
                mode=mode,
                is_draft=is_draft,
                changed_files=tuple(changed_files) if changed_files is not None else None,
                diff_text=diff_text,
            )
        else:
            result = validate_review_contract(loaded)
    except ValueError as err:
        sys.stderr.write(f"Error: {err}\n")
        return 2

    rendered = (
        format_contract_result_json(result)
        if output_format == "json"
        else format_contract_result_text(result)
    )
    sys.stdout.write(rendered)
    return 0 if result.valid else 1
