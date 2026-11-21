"""Public API exports for command-line dispatcher and agent hooks."""

from __future__ import annotations

from harness.cli.bootstrap import build_hook_command, init_project
from harness.cli.check_runner import run_baseline, run_check
from harness.cli.contract_runner import (
    format_contract_result_json,
    format_contract_result_text,
    run_contract_check,
)
from harness.cli.hook_session import (
    SESSION_DIR,
    is_verification_command,
    load_session_history,
    load_session_state,
    save_session_history,
    scan_workspace_state,
)
from harness.cli.hooks import (
    AgentHook,
    AntigravityHook,
    AntigravityHookAdapter,
    ClaudeCodeHook,
    ClaudeCodeHookAdapter,
    CodexHook,
    CodexHookAdapter,
    evaluate_hook_stdin,
    parse_hook_stdin,
)
from harness.cli.review_runner import (
    run_case_add,
    run_case_export,
    run_case_list,
    run_review,
)

__all__ = [
    "AgentHook",
    "AntigravityHook",
    "AntigravityHookAdapter",
    "ClaudeCodeHook",
    "ClaudeCodeHookAdapter",
    "CodexHook",
    "CodexHookAdapter",
    "SESSION_DIR",
    "build_hook_command",
    "evaluate_hook_stdin",
    "format_contract_result_json",
    "format_contract_result_text",
    "init_project",
    "is_verification_command",
    "load_session_history",
    "load_session_state",
    "parse_hook_stdin",
    "run_baseline",
    "run_case_add",
    "run_case_export",
    "run_case_list",
    "run_check",
    "run_contract_check",
    "run_review",
    "save_session_history",
    "scan_workspace_state",
]
