"""Agent lifecycle hook adapters for Claude Code, Codex, and Antigravity."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from harness.config.schema import GateConfig
from harness.foundation.types import GateStatus
from harness.perception.classifier import CommandInterceptor
from harness.perception.router import TieredRouter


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
        """Intercept tool call events and translate to gate decisions."""
        if not isinstance(event, dict):
            return {"action": "allow", "allow": True}

        raw_tool = event.get("tool")
        tool = raw_tool if isinstance(raw_tool, str) else ""

        cmd_candidate = (
            event.get("command") or event.get("cmd") or event.get("CommandLine")
        )
        if not isinstance(cmd_candidate, str) or not cmd_candidate.strip():
            raw_input = event.get("input")
            if isinstance(raw_input, dict):
                candidate = (
                    raw_input.get("command")
                    or raw_input.get("cmd")
                    or raw_input.get("CommandLine")
                )
                cmd_candidate = candidate if isinstance(candidate, str) else ""
            elif isinstance(raw_input, str):
                cmd_candidate = raw_input
            else:
                cmd_candidate = ""

        cmd = cmd_candidate.strip() if isinstance(cmd_candidate, str) else ""

        if tool in ("bash", "shell", "run_command", "sh") and cmd:
            if self._router.is_fast_path_command(cmd):
                return {
                    "action": "allow",
                    "allow": True,
                    "reason": "Fast-path bypass approved",
                }

            result = self._interceptor.intercept(cmd)
            if result.status == GateStatus.INTERCEPT_WITH_QUESTION:
                return {
                    "action": "intercept",
                    "allow": False,
                    "question": result.question,
                    "reason": result.reason,
                    "motivation": result.motivation.value
                    if result.motivation
                    else None,
                }
            if result.status == GateStatus.BLOCK:
                return {
                    "action": "block",
                    "allow": False,
                    "reason": result.reason,
                }

        return {"action": "allow", "allow": True}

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
