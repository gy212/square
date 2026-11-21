"""Unit tests covering L6 command-line entrypoint, runners, and agent hook adapters."""

import io
import json
from pathlib import Path
import sys

import pytest

from harness.cases.registry import CaseRegistry
from harness.cli.entrypoint import main
from harness.cli.hooks import (
    AntigravityHookAdapter,
    ClaudeCodeHookAdapter,
    CodexHookAdapter,
)
from harness.foundation.types import AntiPatternCase, BadMotivationType


def _write_clean_py(path: Path, body: str = "def execute() -> int:\n    return 42\n") -> None:
    """Write a valid Python module with head responsibility docstring."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'"""Clean domain module."""\n\n{body}', encoding="utf-8")


def _write_violating_py(path: Path, fn_name: str = "peek") -> None:
    """Write a Python module containing a blocking FailFast defensive getattr violation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '"""Violating module."""\n\n'
        f"def {fn_name}(obj: object) -> object:\n"
        '    return getattr(obj, "_secret", None)\n',
        encoding="utf-8",
    )


class TestCliBasicsAndIntercept:
    """Test CLI help, invalid commands, and command interception subcommands."""

    def test_cli_help(self, capsys: pytest.CaptureFixture[str]) -> None:
        code = main(["--help"])
        assert code == 0
        out = capsys.readouterr().out
        for cmd in ("check", "baseline", "intercept", "review", "case", "init", "hook"):
            assert cmd in out

    def test_cli_invalid_subcommand(self) -> None:
        assert main(["nonexistent_subcmd_xyz"]) == 2

    def test_cli_intercept_purposeless_hash_exits_10(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["intercept", "md5sum core.py"])
        assert code == 10
        assert "决策质询" in capsys.readouterr().out

    def test_cli_intercept_fast_path_exits_0(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["intercept", "cat docs/guide.md"])
        assert code == 0
        assert "FAST_PATH" in capsys.readouterr().out


class TestCliCheckAndBaseline:
    """Test square check, square baseline, and square init CLI integrations."""

    def test_cli_check_nonexistent_config_and_missing_path_exit_2(
        self, tmp_path: Path
    ) -> None:
        assert main(["check", ".", "--config", "missing_conf_999.yaml"]) == 2
        assert main(["check", str(tmp_path / "does_not_exist")]) == 2

    def test_cli_check_single_file_and_zero_py_dir(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        clean_file = tmp_path / "clean_mod.py"
        _write_clean_py(clean_file)
        assert main(["check", str(clean_file)]) == 0
        assert "0 architecture violations" in capsys.readouterr().out

        bad_file = tmp_path / "bad_mod.py"
        _write_violating_py(bad_file)
        assert main(["check", str(bad_file)]) == 1
        _ = capsys.readouterr()

        empty_dir = tmp_path / "js_only"
        empty_dir.mkdir()
        (empty_dir / "index.ts").write_text("export const x = 1;\n", encoding="utf-8")
        assert main(["check", str(empty_dir)]) == 0
        assert "[WARN] No Python (.py) files found" in capsys.readouterr().out

    def test_cli_baseline_and_check_lifecycle(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / ".harness.json").write_text(
            json.dumps(
                {
                    "version": "1.0.0",
                    "project_name": "legacy_app",
                    "rules": {"allowed_layers": [], "ratchet_ceiling": None},
                }
            ),
            encoding="utf-8",
        )
        mod_a = tmp_path / "app" / "mod_a.py"
        _write_violating_py(mod_a, "peek_a")

        assert main(["baseline", str(tmp_path)]) == 0
        baseline_file = tmp_path / ".harness-baseline.json"
        assert baseline_file.is_file()
        assert "entry_ceiling=1" in capsys.readouterr().out

        assert main(["baseline", str(tmp_path), "--check"]) == 0
        assert main(["check", str(tmp_path), "--no-baseline"]) == 1
        _ = capsys.readouterr()

        mod_b = tmp_path / "app" / "mod_b.py"
        _write_violating_py(mod_b, "peek_b")
        assert main(["check", str(tmp_path), "--baseline", str(baseline_file)]) == 1
        _ = capsys.readouterr()

        assert main(["check", str(tmp_path), "--update-baseline"]) == 0
        updated = json.loads(baseline_file.read_text(encoding="utf-8"))
        assert updated["entry_ceiling"] == 2

    def test_cli_init_with_baseline_and_python_bin(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        pkg_file = tmp_path / "svc" / "__init__.py"
        pkg_file.parent.mkdir(parents=True)
        pkg_file.write_text('"""Service package."""\n', encoding="utf-8")
        _write_clean_py(tmp_path / "svc" / "core.py")

        custom_py = "/usr/bin/python3"
        code = main(
            [
                "init",
                str(tmp_path),
                "--baseline",
                "--python-bin",
                custom_py,
                "--json",
            ]
        )
        assert code == 0
        summary = json.loads(capsys.readouterr().out)
        assert summary["baseline_entries"] == 0
        assert (tmp_path / ".harness-baseline.json").is_file()
        hooks_data = json.loads(
            (tmp_path / ".agents" / "hooks.json").read_text(encoding="utf-8")
        )
        hook_cmd = hooks_data["square"]["PreToolUse"][0]["hooks"][0]["command"]
        assert custom_py in hook_cmd


class TestCliReviewAndCases:
    """Test square review repository audit, prompt emission, JSON output, and cases."""

    def test_cli_review_empty_diff_and_missing_repo_exit_2(
        self, tmp_path: Path
    ) -> None:
        task_file = tmp_path / "task.md"
        task_file.write_text("# 任务说明\n", encoding="utf-8")
        empty_diff = tmp_path / "empty.diff"
        empty_diff.write_text("", encoding="utf-8")

        assert main(["review", "--task-spec", str(task_file), "--diff", str(empty_diff)]) == 2
        assert main(
            [
                "review",
                "--task-spec",
                str(task_file),
                "--diff",
                "diff --git a/a.py b/a.py\n+x = 1\n",
                "--repo",
                str(tmp_path / "missing_repo"),
            ]
        ) == 2

    def test_cli_review_scope_rejection_and_atomic_output(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        task_file = tmp_path / "task.md"
        task_file.write_text(
            "# 修复配置校验\n- **目标公共层**：`harness/config/loader.py`\n",
            encoding="utf-8",
        )
        out_of_scope_diff = (
            "diff --git a/harness/cli/entrypoint.py b/harness/cli/entrypoint.py\n"
            "--- a/harness/cli/entrypoint.py\n"
            "+++ b/harness/cli/entrypoint.py\n"
            "@@ -1,2 +1,3 @@\n"
            "+x = 1\n"
        )
        diff_file = tmp_path / "scope.diff"
        diff_file.write_text(out_of_scope_diff, encoding="utf-8")
        out_report = tmp_path / "nested" / "report.md"

        code = main(
            [
                "review",
                "--task",
                str(task_file),
                "--diff",
                str(diff_file),
                "--no-repo",
                "--output",
                str(out_report),
            ]
        )
        assert code == 1
        stdout_text = capsys.readouterr().out
        assert "驳回重构" in stdout_text
        assert out_report.is_file()
        assert "驳回重构" in out_report.read_text(encoding="utf-8")

    def test_cli_review_approval_and_json_format(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        task_file = tmp_path / "task.md"
        task_file.write_text(
            "# 统一在源头支持空配置优雅降级\n"
            "- **目标公共层**：`harness/config/loader.py`\n",
            encoding="utf-8",
        )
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

        code = main(
            [
                "review",
                "--task-spec",
                str(task_file),
                "--diff",
                str(diff_file),
                "--no-repo",
                "--format",
                "json",
            ]
        )
        assert code == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["verdict"] == "merge"
        assert payload["semantic_review_used"] is False

    def test_cli_review_repo_blocks_residual_ref_and_no_repo_skips(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo_dir = tmp_path / "repo"
        _write_clean_py(repo_dir / "pkg" / "__init__.py", "")
        _write_clean_py(
            repo_dir / "pkg" / "old_mod.py",
            "def legacy_helper() -> int:\n    return 1\n\ndef keep() -> int:\n    return 2\n",
        )
        _write_clean_py(
            repo_dir / "pkg" / "caller.py",
            "from pkg.old_mod import legacy_helper\n\ndef run() -> int:\n    return legacy_helper()\n",
        )
        diff_text = (
            "diff --git a/pkg/old_mod.py b/pkg/old_mod.py\n"
            "--- a/pkg/old_mod.py\n"
            "+++ b/pkg/old_mod.py\n"
            "@@ -3,3 +3,0 @@\n"
            "-def legacy_helper() -> int:\n"
            "-    return 1\n"
        )
        diff_file = tmp_path / "rm.diff"
        diff_file.write_text(diff_text, encoding="utf-8")

        repo_code = main(
            [
                "review",
                "--task",
                "# 清理废弃 helper\n- **目标公共层**：`pkg/old_mod.py`\n",
                "--diff",
                str(diff_file),
                "--repo",
                str(repo_dir),
            ]
        )
        assert repo_code == 1
        assert "pkg/caller.py" in capsys.readouterr().out

        no_repo_code = main(
            [
                "review",
                "--task",
                "# 清理废弃 helper\n- **目标公共层**：`pkg/old_mod.py`\n",
                "--diff",
                str(diff_file),
                "--no-repo",
            ]
        )
        assert no_repo_code == 0

    def test_cli_review_emit_prompt_cases_db_and_no_llm(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cfg_file = tmp_path / ".harness.json"
        cfg_file.write_text(
            json.dumps(
                {
                    "version": "1.0.0",
                    "project_name": "demo",
                    "review": {
                        "llm_provider": "openai",
                        "llm_model": "gpt-4o",
                        "llm_api_key_env": "MISSING_TEST_API_KEY_999",
                    },
                }
            ),
            encoding="utf-8",
        )
        cases_file = tmp_path / "cases.jsonl"
        CaseRegistry(cases_file).add_case(
            AntiPatternCase(
                case_id="case_cli_inject_1",
                motivation=BadMotivationType.SHORTCUTTING,
                title="Sample hardcode anti-pattern",
                bad_code_or_behavior="if user == 'alice': return 1",
                guided_code_or_rule="Use role lookup table",
                fatal_cause_analysis="Hardcoded individual branch",
            )
        )
        diff_text = "diff --git a/core.py b/core.py\n--- a/core.py\n+++ b/core.py\n+x = 1\n"

        emit_code = main(
            [
                "review",
                "--task",
                "# 通用重构",
                "--diff",
                diff_text,
                "--no-repo",
                "--config",
                str(cfg_file),
                "--cases-db",
                str(cases_file),
                "--emit-prompt",
            ]
        )
        assert emit_code == 0
        prompt_out = capsys.readouterr().out
        assert "Square 独立审查提示词包" in prompt_out
        assert "Sample hardcode anti-pattern" in prompt_out

        no_llm_code = main(
            [
                "review",
                "--task",
                "# 通用重构",
                "--diff",
                diff_text,
                "--no-repo",
                "--config",
                str(cfg_file),
                "--no-llm",
            ]
        )
        assert no_llm_code == 0

        corrupt_db = tmp_path / "corrupt.jsonl"
        corrupt_db.write_text("{bad json\n", encoding="utf-8")
        assert (
            main(
                [
                    "review",
                    "--task",
                    "# 通用重构",
                    "--diff",
                    diff_text,
                    "--no-repo",
                    "--cases-db",
                    str(corrupt_db),
                ]
            )
            == 1
        )
        assert (
            main(
                [
                    "review",
                    "--task",
                    "# 通用重构",
                    "--diff",
                    diff_text,
                    "--no-repo",
                    "--llm-provider",
                    "openai",
                ]
            )
            == 2
        )

    def test_cli_case_add_list_and_export(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        db_file = tmp_path / "cases.jsonl"
        assert main(["case", "export", "--db", str(db_file)]) == 0
        assert capsys.readouterr().out == ""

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

        assert main(["case", "list", "--db", str(db_file), "--format", "json"]) == 0
        parsed = json.loads(capsys.readouterr().out)
        assert len(parsed) == 1
        assert parsed[0]["case_id"] == "cli_test_case_1"

        assert main(["case", "list", "--db", str(db_file), "--format", "text"]) == 0
        assert "cli_test_case_1" in capsys.readouterr().out

        export_code = main(
            [
                "case",
                "export",
                "--db",
                str(db_file),
                "--motivation",
                "shortcutting",
                "--limit",
                "1",
            ]
        )
        assert export_code == 0
        exported = capsys.readouterr().out
        assert "CLI Shortcut Title" in exported
        assert "Extract abstraction" in exported

    def test_cli_review_emit_prompt_json_and_orphan_llm_flag_exits_2(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cases_file = tmp_path / "cases.jsonl"
        CaseRegistry(cases_file).add_case(
            AntiPatternCase(
                case_id="emit_json_case_1",
                motivation=BadMotivationType.SHORTCUTTING,
                title="Emit JSON Case",
                bad_code_or_behavior="if k == 'x': return 1",
                guided_code_or_rule="Use generic lookup",
                fatal_cause_analysis="Hardcoded branch",
            )
        )
        diff_text = "diff --git a/core.py b/core.py\n--- a/core.py\n+++ b/core.py\n+x = 1\n"

        emit_json_code = main(
            [
                "review",
                "--task",
                "# 通用抽象",
                "--diff",
                diff_text,
                "--no-repo",
                "--cases-db",
                str(cases_file),
                "--emit-prompt",
                "--format",
                "json",
            ]
        )
        assert emit_json_code == 0
        parsed = json.loads(capsys.readouterr().out)
        assert parsed["mode"] == "prompt_bundle"
        assert parsed["injected_cases_count"] == 1
        assert "Emit JSON Case" in parsed["prompt_bundle_markdown"]

        assert (
            main(
                [
                    "review",
                    "--task",
                    "# 通用抽象",
                    "--diff",
                    diff_text,
                    "--no-repo",
                    "--llm-model",
                    "gpt-4o",
                ]
            )
            == 2
        )
        assert (
            main(
                [
                    "review",
                    "--task",
                    "# 通用抽象",
                    "--diff",
                    diff_text,
                    "--no-repo",
                    "--llm-base-url",
                    "https://api.example.com/v1",
                ]
            )
            == 2
        )

    def test_cli_subdir_resolves_repo_root_cases_registry(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        repo_root = tmp_path / "demo_repo"
        sub_dir = repo_root / "pkg" / "nested"
        sub_dir.mkdir(parents=True)
        (repo_root / ".harness.json").write_text(
            json.dumps(
                {
                    "version": "1.0.0",
                    "project_name": "demo_repo",
                    "cases": {"registry_path": ".harness/cases.jsonl", "max_few_shot_examples": 5},
                }
            ),
            encoding="utf-8",
        )
        CaseRegistry(repo_root / ".harness" / "cases.jsonl").add_case(
            AntiPatternCase(
                case_id="root_case_01",
                motivation=BadMotivationType.SHORTCUTTING,
                title="Root Repo Shared Case",
                bad_code_or_behavior="if id == 1: pass",
                guided_code_or_rule="Handle all ids uniformly",
                fatal_cause_analysis="Special-case shortcut",
            )
        )

        monkeypatch.chdir(sub_dir)
        assert main(["case", "list", "--format", "json"]) == 0
        listed = json.loads(capsys.readouterr().out)
        assert [item["case_id"] for item in listed] == ["root_case_01"]

        assert main(["case", "export"]) == 0
        assert "Root Repo Shared Case" in capsys.readouterr().out

        diff_text = "diff --git a/core.py b/core.py\n--- a/core.py\n+++ b/core.py\n+x = 1\n"
        assert (
            main(
                [
                    "review",
                    "--task",
                    "# 子目录审查",
                    "--diff",
                    diff_text,
                    "--no-repo",
                    "--emit-prompt",
                ]
            )
            == 0
        )
        assert "Root Repo Shared Case" in capsys.readouterr().out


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
        assert decision_no_db["decision"] == "block"
        assert "历史案例参考" not in decision_no_db["reason"]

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
        assert decision_with_db["decision"] == "block"
        assert "历史案例参考" in decision_with_db["reason"]
        assert "hook_hash_1" in decision_with_db["reason"]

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
