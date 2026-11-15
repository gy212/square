"""Agent lifecycle hook adapters for Claude Code, Codex, and Antigravity."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
import json
import os
from pathlib import Path
import shlex
import stat
import time
from typing import Any

from harness.config.schema import GateConfig
from harness.foundation.atomic_io import atomic_read_json, atomic_write_json
from harness.foundation.exceptions import AtomicIOError
from harness.foundation.types import ExecutionContext, GateStatus, InterceptResult
from harness.perception.classifier import CommandInterceptor
from harness.perception.router import TieredRouter

_SHELL_TOOL_NAMES: frozenset[str] = frozenset(
    {"bash", "shell", "run_command", "sh", "exec", "execute_command", "terminal"}
)
_WRITE_TOOL_NAMES: frozenset[str] = frozenset({
    "edit", "edit_file", "multi_edit", "write", "write_file",
    "write_to_file", "replace_file_content", "multi_replace_file_content",
    "notebookedit",
})
_COMMAND_KEYS: tuple[str, ...] = (
    "CommandLine", "commandLine", "command_line", "command", "cmd",
)
_SESSION_DIR = Path.home() / ".cache" / "square" / "hook_sessions"
_MAX_SESSION_HISTORY = 20
_SOURCE_EXTENSIONS: frozenset[str] = frozenset(
    {".py", ".json", ".yaml", ".yml", ".toml", ".sh", ".md"}
)
_IGNORED_MTIME_DIRS: frozenset[str] = frozenset({
    ".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
    ".venv", "venv", ".agents", ".claude", "node_modules",
})
_VERIFY_EXECUTABLES: frozenset[str] = frozenset(
    {"pytest", "py.test", "unittest", "mypy", "flake8"}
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


def _is_verification_command(command: str) -> bool:
    """Return True when command executes tests, linters, or static architecture checks."""
    lowered = command.strip().lower()
    if not lowered:
        return False
    for phrase in ("square check", "harness.cli.entrypoint check", "ruff check"):
        if phrase in lowered:
            return True
    try:
        tokens = shlex.split(lowered)
    except ValueError:
        tokens = lowered.split()
    for tok in tokens:
        if Path(tok).name in _VERIFY_EXECUTABLES:
            return True
    return False


def _ensure_safe_session_dir(session_dir: Path) -> bool:
    """Ensure session_dir is an owned, non-symlink 0700 directory."""
    parent = session_dir.parent
    if session_dir.is_symlink() or (parent.is_symlink() and parent != Path("/tmp")):
        return False
    try:
        session_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        st = os.lstat(session_dir)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
        return False
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        return False
    if (st.st_mode & 0o077) != 0:
        try:
            os.chmod(session_dir, 0o700)
        except OSError:
            return False
    return True


def _is_safe_session_file(session_path: Path) -> bool:
    """Return True if session_path is absent or an owned regular non-symlink file."""
    if session_path.is_symlink():
        return False
    try:
        st = os.lstat(session_path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
        return False
    return not (hasattr(os, "getuid") and st.st_uid != os.getuid())


def _scan_workspace_state(cwd: str) -> dict[str, int]:
    """Snapshot relative paths and mtime_ns of source/config files in cwd."""
    if not cwd or not Path(cwd).is_dir():
        return {}
    root = Path(cwd)
    inventory: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _IGNORED_MTIME_DIRS)
        cur_dir = Path(dirpath)
        for filename in sorted(filenames):
            if Path(filename).suffix.lower() not in _SOURCE_EXTENSIONS:
                continue
            file_path = cur_dir / filename
            try:
                inventory[file_path.relative_to(root).as_posix()] = file_path.stat().st_mtime_ns
            except OSError:
                continue
    return inventory


def _parse_workspace_files(raw: Any) -> dict[str, int] | None:
    """Parse validated relative-path -> mtime_ns inventory from session payload."""
    if not isinstance(raw, Mapping):
        return None
    return {
        key: val for key, val in raw.items()
        if isinstance(key, str) and isinstance(val, int) and not isinstance(val, bool)
    }


def _has_workspace_edits_since(
    cwd: str,
    updated_at: float,
    expected_files: Mapping[str, int] | None = None,
    current_files: Mapping[str, int] | None = None,
) -> bool:
    """Return True if workspace files were added, deleted, or modified since baseline."""
    if not cwd or not Path(cwd).is_dir():
        return False
    observed = dict(current_files) if current_files is not None else _scan_workspace_state(cwd)
    if expected_files is not None:
        return observed != dict(expected_files)
    if updated_at <= 0:
        return False
    return any((ns / 1_000_000_000.0) > updated_at for ns in observed.values())


def _load_session_state(
    session_id: str, cwd: str = "", current_files: Mapping[str, int] | None = None,
) -> tuple[list[str], float | None, dict[str, int] | None]:
    """Load validated history and baseline metadata for a hook session."""
    if not session_id or not _ensure_safe_session_dir(_SESSION_DIR):
        return [], None, None
    session_path = _SESSION_DIR / f"{session_id}.json"
    if not session_path.exists() or not _is_safe_session_file(session_path):
        return [], None, None
    try:
        data = atomic_read_json(session_path)
    except (AtomicIOError, OSError):
        return [], None, None
    if not isinstance(data, dict):
        return [], None, None
    raw_ts = data.get("updated_at")
    session_ts = (
        float(raw_ts)
        if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool)
        else None
    )
    session_files = _parse_workspace_files(data.get("workspace_files"))
    if (session_ts is not None or session_files is not None) and _has_workspace_edits_since(
        cwd, session_ts or 0.0, expected_files=session_files, current_files=current_files
    ):
        _save_session_history(session_id, ())
        return [], None, None
    raw_history = data.get("history")
    if not isinstance(raw_history, list):
        return [], None, None
    history = [item for item in raw_history if isinstance(item, str) and item.strip()]
    return (history, session_ts, session_files) if history else ([], None, None)


def _load_session_history(session_id: str, cwd: str = "") -> list[str]:
    """Load recent verification command history for a hook session."""
    history, _, _ = _load_session_state(session_id, cwd=cwd)
    return history


def _save_session_history(
    session_id: str,
    history: Sequence[str],
    *,
    updated_at: float | None = None,
    workspace_files: Mapping[str, int] | None = None,
) -> None:
    """Persist bounded command history and baseline state atomically for a hook session."""
    if not session_id:
        return
    if not _ensure_safe_session_dir(_SESSION_DIR):
        raise AtomicIOError(
            "Refusing unsafe hook session directory.", target_path=str(_SESSION_DIR), action="write"
        )
    session_path = _SESSION_DIR / f"{session_id}.json"
    if not _is_safe_session_file(session_path):
        raise AtomicIOError(
            "Refusing symlink or unowned hook session file.",
            target_path=str(session_path), action="write",
        )
    payload: dict[str, Any] = {
        "history": list(history[-_MAX_SESSION_HISTORY:]),
        "updated_at": float(updated_at) if updated_at is not None else time.time(),
    }
    if workspace_files is not None:
        payload["workspace_files"] = dict(workspace_files)
    try:
        atomic_write_json(session_path, payload)
        os.chmod(session_path, 0o600)
    except (AtomicIOError, OSError) as err:
        raise AtomicIOError(
            f"Failed to persist hook session history: {err}",
            target_path=str(session_path), action="write",
        ) from err


def _clear_session_if_write_tool(payload: Mapping[str, Any]) -> None:
    """Reset stored command history when an edit or write tool modifies project files."""
    if _extract_tool_name(payload) not in _WRITE_TOOL_NAMES:
        return
    session_id = _extract_session_id(payload)
    if session_id:
        _save_session_history(session_id, ())


def _extract_modified_files(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """Extract modified file list from hook payload when provided by host."""
    raw = payload.get("modified_files")
    if isinstance(raw, (list, tuple)):
        return tuple(item for item in raw if isinstance(item, str) and item.strip())
    return ()


def _run_command_interception(
    command: str,
    payload: Mapping[str, Any],
    gate_config: GateConfig | None = None,
    interceptor: CommandInterceptor | None = None,
) -> InterceptResult:
    """Evaluate a command through unified CommandInterceptor and session tracking."""
    cfg = gate_config or GateConfig()
    active_interceptor = interceptor or CommandInterceptor(cfg)
    raw_cwd = payload.get("cwd")
    cwd = raw_cwd if isinstance(raw_cwd, str) else ""
    modified_files = _extract_modified_files(payload)

    session_id = _extract_session_id(payload)
    history: list[str] = []
    check_ts = time.time()
    current_files = (
        _scan_workspace_state(cwd)
        if (session_id and cwd and not modified_files and Path(cwd).is_dir())
        else None
    )
    baseline_ts: float | None = None
    baseline_files: dict[str, int] | None = None

    if session_id:
        if modified_files:
            _save_session_history(session_id, ())
        else:
            history, baseline_ts, baseline_files = _load_session_state(
                session_id, cwd=cwd, current_files=current_files
            )

    exec_ctx = ExecutionContext(
        command=command,
        working_dir=cwd,
        modified_files=modified_files,
        history_commands=tuple(history),
    )
    result = active_interceptor.intercept(command, context=exec_ctx)

    if (
        session_id
        and result.status == GateStatus.ALLOW
        and _is_verification_command(command)
    ):
        history.append(command)
        effective_ts = baseline_ts if (history[:-1] and baseline_ts is not None) else check_ts
        effective_files = (
            baseline_files
            if (history[:-1] and baseline_files is not None)
            else current_files
        )
        _save_session_history(
            session_id,
            history,
            updated_at=effective_ts,
            workspace_files=effective_files,
        )

    return result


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


def _format_allow_decision(resolved_agent: str) -> dict[str, Any]:
    """Format agent-specific allow response JSON without overriding host permissions."""
    if resolved_agent == "antigravity":
        return {"decision": "allow"}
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
        return {"decision": "block", "reason": reason}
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
        return self._claude_adapter.on_tool_call({"tool": "bash", "command": command})

    def after_command(self, command: str, result: Any) -> dict[str, Any]:
        """Handle command result post-execution."""
        return {"status": "completed"}


AntigravityHook = AntigravityHookAdapter
