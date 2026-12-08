"""Agent lifecycle hook adapters for Claude Code, Codex, and Antigravity."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
import json
import logging
from pathlib import Path
import time
from typing import Any

from harness.cases.registry import CaseRegistry
from harness.cli.hook_session import (
    is_verification_command,
    load_session_state,
    save_session_history,
    scan_workspace_state,
    session_lock,
)
from harness.config.loader import resolve_config_relative_path
from harness.config.schema import CaseConfig, GateConfig
from harness.foundation.exceptions import AtomicIOError, CaseRegistryError
from harness.foundation.types import ExecutionContext, GateStatus, InterceptResult
from harness.perception.classifier import CommandInterceptor
from harness.perception.router import TieredRouter

_logger = logging.getLogger(__name__)

_SHELL_TOOL_NAMES: frozenset[str] = frozenset(
    {"bash", "shell", "run_command", "sh", "exec", "execute_command", "terminal"}
)
_WRITE_TOOL_NAMES: frozenset[str] = frozenset({
    "edit",
    "edit_file",
    "multi_edit",
    "write",
    "write_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "notebookedit",
})
_COMMAND_KEYS: tuple[str, ...] = (
    "CommandLine",
    "commandLine",
    "command_line",
    "command",
    "cmd",
)


def parse_hook_stdin(raw_input: str) -> dict[str, Any]:
    """Parse JSON stdin payload safely, returning an empty dict on blank or invalid input."""
    if not isinstance(raw_input, str) or not raw_input.strip():
        return {}
    try:
        parsed = json.loads(raw_input)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return parsed


def _resolve_hook_agent(payload: Mapping[str, Any], agent: str) -> str:
    """Resolve target agent protocol from explicit flag or payload shape."""
    normalized = agent.strip().lower() if isinstance(agent, str) else "auto"
    if normalized in ("antigravity", "claude", "codex"):
        return normalized
    if normalized != "auto":
        raise ValueError(f"Unsupported hook agent: {agent}")
    if "toolCall" in payload:
        return "antigravity"
    if "tool_input" in payload or "hook_event_name" in payload:
        return "claude"
    return "codex"


def _extract_cmd_from_value(obj: Any) -> str:
    """Extract stripped command string from a dict or string value."""
    if isinstance(obj, str):
        return obj.strip()
    if isinstance(obj, dict):
        for key in _COMMAND_KEYS:
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return ""


def _extract_tool_name(payload: Mapping[str, Any]) -> str:
    """Extract normalized lowercase tool name from hook payload if present."""
    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        name = tool_call.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip().lower()
    raw_name = payload.get("tool_name") or payload.get("tool")
    if isinstance(raw_name, str) and raw_name.strip():
        return raw_name.strip().lower()
    return ""


def _is_non_shell_tool(name: Any) -> bool:
    """Return True when an explicit non-empty tool name is not a shell command tool."""
    if isinstance(name, str) and name.strip():
        return name.strip().lower() not in _SHELL_TOOL_NAMES
    return False


def _extract_hook_command(payload: Mapping[str, Any]) -> str:
    """Extract shell command text uniformly from Antigravity, Claude Code, or Codex payloads."""
    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        if _is_non_shell_tool(tool_call.get("name")):
            return ""
        raw_args = tool_call.get("args")
        if raw_args is None:
            raw_args = tool_call.get("arguments") or tool_call.get("input")
        cmd = _extract_cmd_from_value(raw_args)
        if cmd:
            return cmd
        cmd = _extract_cmd_from_value(tool_call)
        if cmd:
            return cmd

    if _is_non_shell_tool(payload.get("tool_name") or payload.get("tool")):
        return ""

    raw_input = (
        payload.get("tool_input") if "tool_input" in payload else payload.get("input")
    )
    nested_cmd = _extract_cmd_from_value(raw_input)
    if nested_cmd:
        return nested_cmd

    return _extract_cmd_from_value(payload)


def _extract_session_id(payload: Mapping[str, Any]) -> str:
    """Extract sanitized session identifier for cross-invocation duplicate-check tracking."""
    for key in ("conversationId", "session_id", "sessionId"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            safe = "".join(
                ch for ch in val.strip() if ch.isalnum() or ch in ("_", "-")
            )
            if safe:
                return safe[:128]
    return ""


def _safe_save_session_history(
    session_id: str,
    history: list[str] | tuple[str, ...],
    *,
    updated_at: float | None = None,
    workspace_files: Mapping[str, int] | None = None,
) -> None:
    """Persist hook session history, failing open on read-only or unsafe session storage."""
    try:
        save_session_history(
            session_id,
            history,
            updated_at=updated_at,
            workspace_files=workspace_files,
        )
    except (AtomicIOError, OSError) as err:
        _logger.debug("Skipping hook session persistence for %s: %s", session_id, err)


def _clear_session_if_write_tool(payload: Mapping[str, Any]) -> None:
    """Reset stored command history when an edit or write tool modifies project files."""
    if _extract_tool_name(payload) not in _WRITE_TOOL_NAMES:
        return
    session_id = _extract_session_id(payload)
    if session_id:
        _safe_save_session_history(session_id, ())


def _extract_modified_files(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """Extract modified file list from hook payload when provided by host."""
    raw = payload.get("modified_files")
    if isinstance(raw, (list, tuple)):
        return tuple(item for item in raw if isinstance(item, str) and item.strip())
    return ()


def _resolve_hook_workspace_dir(payload: Mapping[str, Any]) -> str:
    """Resolve workspace directory from payload 'cwd' or 'workspacePaths'."""
    raw_cwd = payload.get("cwd")
    if isinstance(raw_cwd, str) and raw_cwd.strip():
        return raw_cwd.strip()
    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, (list, tuple)):
        for item in workspace_paths:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return ""


def _extract_history_fallback(payload: Mapping[str, Any]) -> list[str]:
    """Extract explicit history_commands from adapter context when no session ID is active."""
    raw = payload.get("history_commands")
    if isinstance(raw, (list, tuple)):
        return [item for item in raw if isinstance(item, str) and item.strip()]
    return []


def _evaluate_session_command(
    command: str,
    active_interceptor: CommandInterceptor,
    cwd: str,
    modified_files: tuple[str, ...],
    session_id: str,
) -> InterceptResult:
    """Evaluate command under session lock and update verification history when allowed."""
    history: list[str] = []
    baseline_ts: float | None = None
    baseline_files: dict[str, int] | None = None
    check_ts = time.time()

    if modified_files:
        _safe_save_session_history(session_id, ())
    else:
        history, baseline_ts, baseline_files = load_session_state(session_id, cwd=cwd)

    exec_ctx = ExecutionContext(
        command=command,
        working_dir=cwd,
        modified_files=modified_files,
        history_commands=tuple(history),
    )
    result = active_interceptor.intercept(command, context=exec_ctx)

    if result.status == GateStatus.ALLOW and is_verification_command(command):
        history.append(command)
        has_prior = bool(history[:-1])
        effective_ts = baseline_ts if (has_prior and baseline_ts is not None) else check_ts
        if has_prior and baseline_files is not None:
            effective_files: dict[str, int] | None = baseline_files
        elif cwd and Path(cwd).is_dir():
            effective_files = scan_workspace_state(cwd)
        else:
            effective_files = None
        _safe_save_session_history(
            session_id,
            history,
            updated_at=effective_ts,
            workspace_files=effective_files,
        )
    return result


def _run_command_interception(
    command: str,
    payload: Mapping[str, Any],
    gate_config: GateConfig | None = None,
    interceptor: CommandInterceptor | None = None,
) -> InterceptResult:
    """Evaluate a command through unified CommandInterceptor and session tracking."""
    cfg = gate_config or GateConfig()
    active_interceptor = interceptor or CommandInterceptor(cfg)
    cwd = _resolve_hook_workspace_dir(payload)
    modified_files = _extract_modified_files(payload)
    session_id = _extract_session_id(payload)

    if session_id:
        with session_lock(session_id):
            return _evaluate_session_command(
                command, active_interceptor, cwd, modified_files, session_id
            )

    history = [] if modified_files else _extract_history_fallback(payload)
    exec_ctx = ExecutionContext(
        command=command,
        working_dir=cwd,
        modified_files=modified_files,
        history_commands=tuple(history),
    )
    return active_interceptor.intercept(command, context=exec_ctx)


def _adapter_decision_from_result(result: InterceptResult) -> dict[str, Any]:
    """Translate InterceptResult into structured Python adapter return dict."""
    if result.status == GateStatus.FAST_PATH:
        return {
            "action": "allow",
            "allow": True,
            "reason": "Fast-path bypass approved",
        }
    if result.status == GateStatus.INTERCEPT_WITH_QUESTION:
        return {
            "action": "intercept",
            "allow": False,
            "question": result.question,
            "reason": result.reason,
            "motivation": result.motivation.value if result.motivation else None,
        }
    if result.status == GateStatus.BLOCK:
        return {
            "action": "block",
            "allow": False,
            "reason": result.reason,
        }
    return {"action": "allow", "allow": True}


def _extract_reason_text(result: InterceptResult) -> str:
    """Build non-empty explanation combining question and guidance from InterceptResult."""
    question = (result.question or "").strip()
    reason = (result.reason or "").strip()
    if question and reason:
        if question in reason:
            return reason
        return f"{question}\n{reason}"
    if question:
        return question
    if reason:
        return reason
    return "Command blocked by Square perception gate."


def _load_case_hint_text(
    payload: Mapping[str, Any],
    result: InterceptResult,
    case_config: CaseConfig | None,
    config_path: Path | None = None,
) -> str:
    """Load compact historical case reminder when an interception matches a motivation."""
    if case_config is None or result.motivation is None:
        return ""
    if case_config.max_few_shot_examples <= 0:
        return ""

    workspace_dir = _resolve_hook_workspace_dir(payload)
    start_dir = Path(workspace_dir) if workspace_dir else Path.cwd()
    cases_path = resolve_config_relative_path(
        case_config.registry_path, start_dir=start_dir, config_path=config_path
    ).resolve()
    if not cases_path.is_file():
        return ""

    limit = min(2, case_config.max_few_shot_examples)
    try:
        return CaseRegistry(cases_path).format_hook_hint(
            result.motivation, limit=limit
        )
    except CaseRegistryError as err:
        return f"[CaseRegistry warning: {err}]"


def _format_allow_decision(resolved_agent: str) -> dict[str, Any]:
    """Format agent-specific allow response JSON without overriding host permissions."""
    if resolved_agent == "antigravity":
        return {"decision": "ask"}
    if resolved_agent == "claude":
        return {}
    return {"allow": True, "action": "proceed"}


def _format_deny_decision(
    resolved_agent: str,
    result: InterceptResult,
    reason: str,
) -> dict[str, Any]:
    """Format agent-specific deny/block response JSON."""
    if resolved_agent == "antigravity":
        return {"decision": "deny", "reason": reason}
    if resolved_agent == "claude":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    action = "block" if result.status == GateStatus.BLOCK else "intercept"
    return {
        "allow": False,
        "action": action,
        "decision": "block",
        "reason": reason,
        "motivation": result.motivation.value if result.motivation else None,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        },
    }


def evaluate_hook_stdin(
    payload: Mapping[str, Any],
    agent: str = "auto",
    config: GateConfig | None = None,
    case_config: CaseConfig | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate parsed hook stdin payload via shared CommandInterceptor gate."""
    safe_payload = payload if isinstance(payload, Mapping) else {}
    resolved_agent = _resolve_hook_agent(safe_payload, agent)
    cmd = _extract_hook_command(safe_payload)
    if not cmd:
        _clear_session_if_write_tool(safe_payload)
        return _format_allow_decision(resolved_agent)

    result = _run_command_interception(cmd, safe_payload, config)
    if result.status in (GateStatus.INTERCEPT_WITH_QUESTION, GateStatus.BLOCK):
        reason_text = _extract_reason_text(result)
        hint_text = _load_case_hint_text(
            safe_payload, result, case_config, config_path=config_path
        )
        if hint_text:
            reason_text = f"{reason_text}\n{hint_text}"
        return _format_deny_decision(resolved_agent, result, reason_text)

    return _format_allow_decision(resolved_agent)


class AgentHook(ABC):
    """Abstract base protocol for agent lifecycle hook integrations."""

    @abstractmethod
    def on_tool_call(self, event: dict[str, Any]) -> dict[str, Any]:
        """Intercept and evaluate agent tool invocation event."""


class ClaudeCodeHookAdapter(AgentHook):
    """Lifecycle hook adapter for Claude Code agent tool invocations."""

    def __init__(self, config: GateConfig | None = None) -> None:
        self._config = config or GateConfig()
        self._router = TieredRouter(self._config)
        self._interceptor = CommandInterceptor(self._config, router=self._router)

    def on_tool_call(self, event: dict[str, Any]) -> dict[str, Any]:
        """Intercept tool call events via unified command extraction and gate evaluation."""
        if not isinstance(event, dict):
            return {"action": "allow", "allow": True}

        cmd = _extract_hook_command(event)
        if not cmd:
            _clear_session_if_write_tool(event)
            return {"action": "allow", "allow": True}

        result = _run_command_interception(
            cmd, event, self._config, interceptor=self._interceptor
        )
        return _adapter_decision_from_result(result)

    def pre_tool_call(self, tool: str, tool_input: dict[str, Any]) -> dict[str, Any]:
        """Intercept pre-tool execution events."""
        return self.on_tool_call(
            {"event": "pre_tool_call", "tool": tool, "input": tool_input}
        )

    def post_tool_call(
        self, tool: str, tool_input: dict[str, Any], tool_output: Any
    ) -> dict[str, Any]:
        """Handle post-tool execution results."""
        return {"action": "allow", "allow": True}


ClaudeCodeHook = ClaudeCodeHookAdapter


class CodexHookAdapter(AgentHook):
    """Lifecycle hook adapter for Codex agent environments."""

    def __init__(self, config: GateConfig | None = None) -> None:
        self._claude_adapter = ClaudeCodeHookAdapter(config)

    def on_tool_call(self, event: dict[str, Any]) -> dict[str, Any]:
        """Evaluate Codex tool invocation."""
        return self._claude_adapter.on_tool_call(event)

    def pre_exec(self, command: str) -> dict[str, Any]:
        """Inspect command before running in Codex shell session."""
        return self._claude_adapter.on_tool_call({"tool": "bash", "command": command})

    def post_exec(self, command: str, exit_code: int, output: str) -> dict[str, Any]:
        """Process command results after execution in Codex."""
        return {"status": "ok"}


CodexHook = CodexHookAdapter


class AntigravityHookAdapter(AgentHook):
    """Lifecycle hook adapter for Antigravity subagent environments."""

    def __init__(self, config: GateConfig | None = None) -> None:
        self._claude_adapter = ClaudeCodeHookAdapter(config)

    def on_tool_call(self, event: dict[str, Any]) -> dict[str, Any]:
        """Evaluate Antigravity agent tool event."""
        return self._claude_adapter.on_tool_call(event)

    def before_command(
        self, command: str, context: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Inspect command before running in subagent session."""
        event: dict[str, Any] = {"tool": "bash", "command": command}
        if isinstance(context, Mapping):
            for key in (
                "cwd",
                "workspacePaths",
                "conversationId",
                "session_id",
                "sessionId",
                "modified_files",
                "history_commands",
            ):
                if key in context:
                    event[key] = context[key]
            if "cwd" not in event and isinstance(context.get("working_dir"), str):
                event["cwd"] = context["working_dir"]
        return self._claude_adapter.on_tool_call(event)

    def after_command(self, command: str, result: Any) -> dict[str, Any]:
        """Handle command result post-execution."""
        return {"status": "completed"}


AntigravityHook = AntigravityHookAdapter
