"""Unit tests covering L6 command-line entrypoint and agent hook adapters."""

import json
from pathlib import Path

import pytest

from harness.cli.entrypoint import main
from harness.cli.hooks import (
    AntigravityHookAdapter,
    ClaudeCodeHookAdapter,
    CodexHookAdapter,
)


class TestCliEntrypoint:
    """Test CLI subcommand dispatch, arguments validation, and exit codes."""

    def test_cli_help(self, capsys: pytest.CaptureFixture[str]) -> None:
        code = main(["--help"])
        assert code == 0
        captured = capsys.readouterr()
        assert "check" in captured.out
        assert "intercept" in captured.out
        assert "review" in captured.out
        assert "case" in captured.out

    def test_cli_invalid_subcommand(self) -> None:
        code = main(["nonexistent_subcmd_xyz"])
        assert code == 2

    def test_cli_check_success(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "module.py").write_text(
            '"""Clean module."""\n\ndef execute() -> int:\n    return 42\n',
            encoding="utf-8",
        )
        code = main(["check", str(tmp_path)])
        assert code == 0
        captured = capsys.readouterr()
        assert "0 architecture violations" in captured.out

    def test_cli_check_nonexistent_config_exits_2(self) -> None:
        code = main(["check", ".", "--config", "missing_conf_999.yaml"])
        assert code == 2

    def test_cli_intercept_purposeless_hash_exits_10(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["intercept", "md5sum core.py"])
        assert code == 10
        captured = capsys.readouterr()
        assert "决策质询" in captured.out

    def test_cli_intercept_fast_path_exits_0(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["intercept", "cat docs/guide.md"])
        assert code == 0
        captured = capsys.readouterr()
        assert "FAST_PATH" in captured.out

    def test_cli_review_empty_diff_exits_2(self, tmp_path: Path) -> None:
        task_file = tmp_path / "task.md"
        task_file.write_text("# 任务说明\n", encoding="utf-8")
        empty_diff = tmp_path / "empty.diff"
        empty_diff.write_text("", encoding="utf-8")

        code = main(
            ["review", "--task-spec", str(task_file), "--diff", str(empty_diff)]
        )
        assert code == 2

    def test_cli_review_rejection_and_file_output(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        task_file = tmp_path / "task.md"
        task_file.write_text("# 修复空指针源头\n", encoding="utf-8")
        bad_diff = (
            "diff --git a/ui/view.py b/ui/view.py\n"
            "--- a/ui/view.py\n"
            "+++ b/ui/view.py\n"
            "@@ -1,2 +1,3 @@\n"
            "+val = 'default_fallback'\n"
        )
        diff_file = tmp_path / "bad.diff"
        diff_file.write_text(bad_diff, encoding="utf-8")
        out_report = tmp_path / "report.md"

        code = main(
            [
                "review",
                "--task",
                str(task_file),
                "--diff",
                str(diff_file),
                "--output",
                str(out_report),
            ]
        )
        assert code == 1
        captured = capsys.readouterr()
        assert "驳回重构" in captured.out
        assert out_report.is_file()
        assert "驳回重构" in out_report.read_text(encoding="utf-8")

    def test_cli_review_approval_exits_0(self, tmp_path: Path) -> None:
        task_file = tmp_path / "task.md"
        task_file.write_text("# 统一在源头支持空配置优雅降级\n", encoding="utf-8")
        clean_diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n"
            "+++ b/harness/config/loader.py\n"
            "@@ -40,2 +40,4 @@\n"
            "+    if not content or not content.strip():\n"
            "+        return HarnessConfig()\n"
        )
        diff_file = tmp_path / "clean.diff"
        diff_file.write_text(clean_diff, encoding="utf-8")

        code = main(["review", "--task-spec", str(task_file), "--diff", str(diff_file)])
        assert code == 0

    def test_cli_case_add_and_list_text_and_json(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        db_file = tmp_path / "cases.jsonl"
        add_code = main(
            [
                "case",
                "add",
                "--id",
                "cli_test_case_1",
                "--motivation",
                "shortcutting",
                "--title",
                "CLI Shortcut Title",
                "--snippet",
                "if sample == 1: pass",
                "--guidance",
                "Extract abstraction",
                "--db",
                str(db_file),
            ]
        )
        assert add_code == 0
        _ = capsys.readouterr()

        list_code = main(["case", "list", "--db", str(db_file), "--format", "json"])
        assert list_code == 0
        captured = capsys.readouterr()
        parsed = json.loads(captured.out)
        assert len(parsed) == 1
        assert parsed[0]["case_id"] == "cli_test_case_1"

        list_text_code = main(
            ["case", "list", "--db", str(db_file), "--format", "text"]
        )
        assert list_text_code == 0
        captured_text = capsys.readouterr()
        assert "cli_test_case_1" in captured_text.out


class TestAgentHooks:
    """Test Claude Code, Codex, and Antigravity lifecycle hook adapters."""

    def test_claude_hook_intercepts_bash_hash_check(self) -> None:
        adapter = ClaudeCodeHookAdapter()
        decision = adapter.on_tool_call(
            {
                "event": "pre_tool_call",
                "tool": "bash",
                "command": "md5sum file.py",
            }
        )
        assert decision["action"] in ("intercept", "block")
        assert decision["allow"] is False
        assert "question" in decision

    def test_claude_hook_allows_fast_path_and_non_shell(self) -> None:
        adapter = ClaudeCodeHookAdapter()
        fast_dec = adapter.on_tool_call(
            {
                "tool": "bash",
                "command": "cat README.md",
            }
        )
        assert fast_dec["action"] == "allow"
        assert fast_dec["allow"] is True

        other_tool = adapter.on_tool_call({"tool": "read_file", "path": "test.py"})
        assert other_tool["allow"] is True

    def test_claude_pre_and_post_tool_call(self) -> None:
        adapter = ClaudeCodeHookAdapter()
        pre = adapter.pre_tool_call("bash", {"command": "sha256sum x.py"})
        assert pre["allow"] is False

        post = adapter.post_tool_call("bash", {"command": "ls"}, "out")
        assert post["allow"] is True

    def test_codex_hook_pre_and_post_exec(self) -> None:
        hook = CodexHookAdapter()
        decision = hook.pre_exec("md5sum target.py")
        assert decision["allow"] is False
        assert hook.post_exec("cmd", 0, "out") == {"status": "ok"}

    def test_antigravity_hook_before_and_after_command(self) -> None:
        hook = AntigravityHookAdapter()
        decision = hook.before_command("md5sum state.py")
        assert decision["allow"] is False
        assert hook.after_command("cmd", "res") == {"status": "completed"}
