"""CLI runner and output formatter for Issue and PR contract validation."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from harness.adjudication import (
    ContractValidationIssue,
    ContractValidationResult,
    validate_issue_contract,
    validate_pr_contract,
)
from harness.foundation.types import Severity

_CONTRACT_TYPES: frozenset[str] = frozenset({"issue", "pr"})
_CONTRACT_MODES: frozenset[str] = frozenset({"auto", "standard", "lightweight"})
_OUTPUT_FORMATS: frozenset[str] = frozenset({"text", "json"})
_TYPE_LABELS: dict[str, str] = {"issue": "Issue", "pr": "PR"}
_MODE_LABELS: dict[str, str] = {
    "standard": "标准版",
    "lightweight": "轻量版",
    "auto": "自动",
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


def _read_contract_input(file_path: str | Path) -> str | int:
    """Read contract Markdown text from file path or stdin ('-'), failing fast on errors."""
    raw_target = str(file_path)
    if raw_target == "-":
        try:
            return sys.stdin.read()
        except (OSError, UnicodeDecodeError) as err:
            sys.stderr.write(
                f"Error: Failed to read contract content from stdin: {err}\n"
            )
            return 2

    target = Path(raw_target)
    if not target.exists():
        sys.stderr.write(f"Error: Contract file not found: {raw_target}\n")
        return 2
    if target.is_dir():
        sys.stderr.write(
            f"Error: Contract path is a directory, expected a file: {raw_target}\n"
        )
        return 2
    try:
        return target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        sys.stderr.write(f"Error: Failed to read contract file '{raw_target}': {err}\n")
        return 2


def run_contract_check(
    *,
    contract_type: str,
    file_path: str | Path,
    title: str | None = None,
    mode: str = "auto",
    output_format: str = "text",
) -> int:
    """Validate an Issue or PR contract document and emit formatted output."""
    if contract_type not in _CONTRACT_TYPES:
        sys.stderr.write(
            f"Error: Unsupported contract type '{contract_type}'. Must be 'issue' or 'pr'.\n"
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

    loaded = _read_contract_input(file_path)
    if isinstance(loaded, int):
        return loaded

    try:
        if contract_type == "issue":
            result = validate_issue_contract(loaded, title=title, mode=mode)
        else:
            result = validate_pr_contract(loaded, title=title, mode=mode)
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
