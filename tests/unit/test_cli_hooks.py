"""Unit tests covering square hook CLI case hint injection and Python agent hook adapters."""

import io
import json
from pathlib import Path
import sys

import pytest

from harness.cases.registry import CaseRegistry
from harness.cli import hook_session
from harness.cli.entrypoint import main
from harness.cli.hooks import (
    AntigravityHookAdapter,
    ClaudeCodeHookAdapter,
    CodexHookAdapter,
)
from harness.foundation.types import AntiPatternCase, BadMotivationType


class TestAgentHooksAndCliHook:
    """Test square hook CLI case hint injection and Python hook adapters."""

    def test_cli_hook_injects_case_hint_on_block_and_skips_missing_db(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        payload_blocked = json.dumps(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "md5sum core.py"},
                "cwd": str(tmp_path),
            }
        )
        monkeypatch.setattr(sys, "stdin", io.StringIO(payload_blocked))
        assert main(["hook", "--agent", "claude"]) == 0
        decision_no_db = json.loads(capsys.readouterr().out)
        hook_out_no_db = decision_no_db["hookSpecificOutput"]
        assert hook_out_no_db["hookEventName"] == "PreToolUse"
        assert hook_out_no_db["permissionDecision"] == "deny"
        assert "decision" not in decision_no_db
        assert "历史案例参考" not in hook_out_no_db["permissionDecisionReason"]

        registry = CaseRegistry(tmp_path / ".harness" / "cases.jsonl")
        registry.add_case(
            AntiPatternCase(
                case_id="hook_hash_1",
                motivation=BadMotivationType.DEFENSIVE_ANXIETY,
                title="Stop running purposeless hash checks",
                bad_code_or_behavior="md5sum file.py",
                guided_code_or_rule="Run targeted pytest instead",
                fatal_cause_analysis="Defensive anxiety loop",
            )
        )
        monkeypatch.setattr(sys, "stdin", io.StringIO(payload_blocked))
        assert main(["hook", "--agent", "claude"]) == 0
        decision_with_db = json.loads(capsys.readouterr().out)
        hook_out_with_db = decision_with_db["hookSpecificOutput"]
        assert hook_out_with_db["permissionDecision"] == "deny"
        assert "历史案例参考" in hook_out_with_db["permissionDecisionReason"]
        assert "hook_hash_1" in hook_out_with_db["permissionDecisionReason"]

    def test_claude_hook_intercepts_bash_hash_check(self) -> None:
        adapter = ClaudeCodeHookAdapter()
        decision = adapter.on_tool_call(
            {"event": "pre_tool_call", "tool": "bash", "command": "md5sum file.py"}
        )
        assert decision["action"] in ("intercept", "block")
        assert decision["allow"] is False
        assert "question" in decision

    def test_claude_hook_allows_fast_path_and_non_shell(self) -> None:
        adapter = ClaudeCodeHookAdapter()
        fast_dec = adapter.on_tool_call({"tool": "bash", "command": "cat README.md"})
        assert fast_dec["action"] == "allow"
        assert fast_dec["allow"] is True
        assert adapter.on_tool_call({"tool": "read_file", "path": "test.py"})["allow"] is True

    def test_claude_pre_and_post_tool_call(self) -> None:
        adapter = ClaudeCodeHookAdapter()
        assert adapter.pre_tool_call("bash", {"command": "sha256sum x.py"})["allow"] is False
        assert adapter.post_tool_call("bash", {"command": "ls"}, "out")["allow"] is True

    def test_codex_and_antigravity_hook_adapters(self) -> None:
        codex = CodexHookAdapter()
        assert codex.pre_exec("md5sum target.py")["allow"] is False
        assert codex.post_exec("cmd", 0, "out") == {"status": "ok"}

        agy = AntigravityHookAdapter()
        assert agy.before_command("md5sum state.py")["allow"] is False
        assert agy.after_command("cmd", "res") == {"status": "completed"}

    def test_cli_hook_antigravity_ask_and_explicit_config_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(hook_session, "SESSION_DIR", tmp_path / "hook_sessions")
        allow_payload = json.dumps({
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "pytest tests/unit/test_cli.py -k help"},
            },
            "cwd": str(tmp_path),
        })
        monkeypatch.setattr(sys, "stdin", io.StringIO(allow_payload))
        assert main(["hook", "--agent", "antigravity"]) == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "ask"}

        deny_payload = json.dumps({
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "md5sum a.py"},
            },
            "cwd": str(tmp_path),
        })
        monkeypatch.setattr(sys, "stdin", io.StringIO(deny_payload))
        assert main(["hook", "--agent", "antigravity"]) == 0
        deny_out = json.loads(capsys.readouterr().out)
        assert deny_out["decision"] == "deny"
        assert deny_out["reason"]

        cfg_dir = tmp_path / "trusted_cfg"
        cfg_dir.mkdir()
        cfg_file = cfg_dir / "custom.json"
        cfg_file.write_text(json.dumps({"version": "1.0.0", "project_name": "cfg_hook", "cases": {"registry_path": "vault/cases.jsonl", "max_few_shot_examples": 2}}), encoding="utf-8")
        CaseRegistry(cfg_dir / "vault" / "cases.jsonl").add_case(
            AntiPatternCase(case_id="cfg_hook_case", motivation=BadMotivationType.DEFENSIVE_ANXIETY, title="Trusted Hook Case", bad_code_or_behavior="md5sum a.py", guided_code_or_rule="Use pytest", fatal_cause_analysis="Hash ritual")
        )
        other_cwd = tmp_path / "unrelated_cwd"
        other_cwd.mkdir()
        block_payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "md5sum a.py"}, "cwd": str(other_cwd)})
        monkeypatch.setattr(sys, "stdin", io.StringIO(block_payload))
        assert main(["hook", "--agent", "claude", "--config", str(cfg_file)]) == 0
        out = json.loads(capsys.readouterr().out)
        assert "cfg_hook_case" in out["hookSpecificOutput"]["permissionDecisionReason"]

    def test_claude_hook_handles_abnormal_payloads_and_command_field_aliases(self) -> None:
        """ClaudeCodeHookAdapter safely tolerates malformed payloads and intercepts CommandLine/cmd/sh."""
        adapter = ClaudeCodeHookAdapter()
        for safe_event in (
            {},
            {"random_key": 1, "tool": "other_tool"},
            {"tool": "bash", "input": None},
            {"tool": "bash", "input": "echo hello"},
            {"tool": "bash", "command": 12345},
        ):
            res = adapter.on_tool_call(safe_event)
            assert res["allow"] is True and res["action"] == "allow"

        for intercept_event in (
            {"tool": "bash", "input": {"CommandLine": "sha256sum secret.txt"}},
            {"tool": "bash", "input": {"cmd": "sha256sum secret.txt"}},
            {"tool": "sh", "input": {"command": "sha256sum secret.txt"}},
        ):
            assert adapter.on_tool_call(intercept_event)["action"] == "intercept"

    def test_antigravity_adapter_before_command_forwards_context(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """AntigravityHookAdapter.before_command propagates cwd, session_id, modified_files, and history_commands."""
        monkeypatch.setattr(hook_session, "SESSION_DIR", tmp_path / "hook_sessions")
        work = tmp_path / "work"
        work.mkdir()
        (work / "a.py").write_text("x = 1\n", encoding="utf-8")

        agy = AntigravityHookAdapter()
        ctx = {"cwd": str(work), "session_id": "agy_ctx_sess"}
        assert agy.before_command("pytest a.py", context=ctx)["allow"] is True
        dup = agy.before_command("pytest a.py", context=ctx)
        assert dup["allow"] is False
        assert dup["action"] == "intercept"

        reset_ctx = {"working_dir": str(work), "session_id": "agy_ctx_sess", "modified_files": ["a.py"]}
        assert agy.before_command("pytest a.py", context=reset_ctx)["allow"] is True

        stateless_dup = agy.before_command(
            "pytest a.py",
            context={"history_commands": ["pytest a.py"], "modified_files": ()},
        )
        assert stateless_dup["allow"] is False
        assert agy.before_command(
            "md5sum a.py",
            context={"tool": "read_file", "cwd": str(work)},
        )["allow"] is False
