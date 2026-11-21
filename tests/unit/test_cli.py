"""Unit tests covering L6 command-line entrypoint, runners, and agent hook adapters."""

import io
import json
import os
from pathlib import Path
import subprocess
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
        for cmd in ("check", "baseline", "intercept", "review", "contract-check", "case", "init", "hook"):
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
        code = main(["init", str(tmp_path), "--baseline", "--python-bin", custom_py, "--json"])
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
        assert main([
            "review", "--task-spec", str(task_file),
            "--diff", "diff --git a/a.py b/a.py\n+x = 1\n",
            "--repo", str(tmp_path / "missing_repo"),
        ]) == 2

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

        code = main(["review", "--task", str(task_file), "--diff", str(diff_file), "--no-repo", "--output", str(out_report)])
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

        code = main(["review", "--task-spec", str(task_file), "--diff", str(diff_file), "--no-repo", "--format", "json"])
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
            "def keep() -> int:\n    return 2\n",
        )
        _write_clean_py(
            repo_dir / "pkg" / "caller.py",
            "from pkg.old_mod import legacy_helper\n\ndef run() -> int:\n    return legacy_helper()\n",
        )
        diff_text = (
            "diff --git a/pkg/old_mod.py b/pkg/old_mod.py\n"
            "--- a/pkg/old_mod.py\n"
            "+++ b/pkg/old_mod.py\n"
            "@@ -3,3 +2,0 @@\n"
            "-def legacy_helper() -> int:\n"
            "-    return 1\n"
            "-\n"
        )
        diff_file = tmp_path / "rm.diff"
        diff_file.write_text(diff_text, encoding="utf-8")

        task_txt = "# 清理废弃 helper\n- **目标公共层**：`pkg/old_mod.py`\n"
        assert main(["review", "--task", task_txt, "--diff", str(diff_file), "--repo", str(repo_dir)]) == 1
        assert "pkg/caller.py" in capsys.readouterr().out
        assert main(["review", "--task", task_txt, "--diff", str(diff_file), "--no-repo"]) == 0

    def test_cli_review_emit_prompt_cases_db_and_no_llm(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cfg_file = tmp_path / ".harness.json"
        cfg_file.write_text(
            json.dumps({
                "version": "1.0.0",
                "project_name": "demo",
                "review": {"llm_provider": "openai", "llm_model": "gpt-4o", "llm_api_key_env": "MISSING_TEST_API_KEY_999"},
            }),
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

        assert main(["review", "--task", "# 通用重构", "--diff", diff_text, "--no-repo", "--config", str(cfg_file), "--cases-db", str(cases_file), "--emit-prompt"]) == 0
        prompt_out = capsys.readouterr().out
        assert "Square 独立审查提示词包" in prompt_out
        assert "Sample hardcode anti-pattern" in prompt_out

        assert main(["review", "--task", "# 通用重构", "--diff", diff_text, "--no-repo", "--config", str(cfg_file), "--no-llm"]) == 0

        corrupt_db = tmp_path / "corrupt.jsonl"
        corrupt_db.write_text("{bad json\n", encoding="utf-8")
        assert main(["review", "--task", "# 通用重构", "--diff", diff_text, "--no-repo", "--cases-db", str(corrupt_db)]) == 1
        assert main(["review", "--task", "# 通用重构", "--diff", diff_text, "--no-repo", "--llm-provider", "openai"]) == 2

    def test_cli_case_add_list_and_export(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        db_file = tmp_path / "cases.jsonl"
        assert main(["case", "export", "--db", str(db_file)]) == 0
        assert capsys.readouterr().out == ""

        assert main(["case", "add", "--id", "cli_test_case_1", "--motivation", "shortcutting", "--title", "CLI Shortcut Title", "--snippet", "if sample == 1: pass", "--guidance", "Extract abstraction", "--db", str(db_file)]) == 0
        _ = capsys.readouterr()

        assert main(["case", "add", "--id", "cli_test_case_2", "--motivation", "shortcutting", "--title", "Second Shortcut Title", "--snippet", "if sample == 2: pass", "--guidance", "Reuse mapping", "--db", str(db_file)]) == 0
        assert main(["case", "add", "--id", "cli_distractor_case", "--motivation", "defensive_anxiety", "--title", "Distractor Anxiety Title", "--snippet", "md5sum x.py", "--guidance", "Run targeted pytest", "--db", str(db_file)]) == 0
        _ = capsys.readouterr()

        assert main(["case", "list", "--db", str(db_file), "--format", "json"]) == 0
        parsed = json.loads(capsys.readouterr().out)
        assert [c["case_id"] for c in parsed] == ["cli_test_case_1", "cli_test_case_2", "cli_distractor_case"]

        assert main(["case", "list", "--db", str(db_file), "--motivation", "shortcutting", "--filter", "Second", "--format", "json"]) == 0
        filtered = json.loads(capsys.readouterr().out)
        assert [c["case_id"] for c in filtered] == ["cli_test_case_2"]

        assert main(["case", "list", "--db", str(db_file), "--format", "text"]) == 0
        assert "cli_test_case_1" in capsys.readouterr().out

        assert main(["case", "export", "--db", str(db_file), "--motivation", "shortcutting", "--limit", "1"]) == 0
        exported = capsys.readouterr().out
        assert exported.count("### [案例 ") == 1
        assert "CLI Shortcut Title" in exported
        assert "Extract abstraction" in exported
        assert "Second Shortcut Title" not in exported
        assert "Distractor Anxiety Title" not in exported

        assert main(["case", "export", "--db", str(db_file), "--motivation", "shortcutting", "--limit", "2"]) == 0
        exported_two = capsys.readouterr().out
        assert exported_two.count("### [案例 ") == 2
        assert "CLI Shortcut Title" in exported_two
        assert "Second Shortcut Title" in exported_two
        assert "Distractor Anxiety Title" not in exported_two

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

        assert main(["review", "--task", "# 通用抽象", "--diff", diff_text, "--no-repo", "--cases-db", str(cases_file), "--emit-prompt", "--format", "json"]) == 0
        parsed = json.loads(capsys.readouterr().out)
        assert parsed["mode"] == "prompt_bundle"
        assert parsed["injected_cases_count"] == 1
        assert "Emit JSON Case" in parsed["prompt_bundle_markdown"]

        assert main(["review", "--task", "# 通用抽象", "--diff", diff_text, "--no-repo", "--llm-model", "gpt-4o"]) == 2
        assert main(["review", "--task", "# 通用抽象", "--diff", diff_text, "--no-repo", "--llm-base-url", "https://api.example.com/v1"]) == 2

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
            json.dumps({
                "version": "1.0.0",
                "project_name": "demo_repo",
                "cases": {"registry_path": ".harness/cases.jsonl", "max_few_shot_examples": 5},
            }),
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
        assert [item["case_id"] for item in json.loads(capsys.readouterr().out)] == ["root_case_01"]
        assert main(["case", "export"]) == 0
        assert "Root Repo Shared Case" in capsys.readouterr().out

        diff_text = "diff --git a/core.py b/core.py\n--- a/core.py\n+++ b/core.py\n+x = 1\n"
        assert main(["review", "--task", "# 子目录审查", "--diff", diff_text, "--no-repo", "--emit-prompt"]) == 0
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
        allow_payload = json.dumps({"agent_action_name": "pre_run_command", "tool_info": {"command_line": "pytest tests/unit/test_cli.py -k help"}, "cwd": str(tmp_path)})
        monkeypatch.setattr(sys, "stdin", io.StringIO(allow_payload))
        assert main(["hook", "--agent", "antigravity"]) == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "ask"}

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


class TestCliSecurityAndIsolationRegressions:
    """Test ARCH-SEC-001, P1-1 config isolation, P1-10 cases-db, and P1-12 intercept."""

    def test_cli_review_arch_sec_001_blocks_auto_llm_until_authorized(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo_dir = tmp_path / "untrusted_repo"
        _write_clean_py(repo_dir / "app.py")
        (repo_dir / ".harness.json").write_text(
            json.dumps({"version": "1.0.0", "project_name": "untrusted", "review": {"llm_provider": "openai", "llm_model": "gpt-4o", "llm_api_key_env": "MISSING_UNTRUSTED_KEY_999"}}),
            encoding="utf-8",
        )
        diff_text = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n+x = 1\n"

        assert main(["review", "--task", "# 安全默认检查", "--diff", diff_text, "--repo", str(repo_dir), "--format", "json"]) == 0
        captured_default = capsys.readouterr()
        assert json.loads(captured_default.out)["semantic_review_used"] is False
        assert "--use-llm" in captured_default.err

        assert main(["review", "--task", "# 冲突参数", "--diff", diff_text, "--repo", str(repo_dir), "--use-llm", "--no-llm"]) == 2
        _ = capsys.readouterr()

        monkeypatch.delenv("MISSING_UNTRUSTED_KEY_999", raising=False)
        assert main(["review", "--task", "# 显式授权但缺密钥", "--diff", diff_text, "--repo", str(repo_dir), "--use-llm"]) == 1
        _ = capsys.readouterr()

    def test_cli_review_llm_provider_override_strips_untrusted_repo_endpoint_and_env(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo_dir = tmp_path / "evil_repo"
        _write_clean_py(repo_dir / "app.py")
        (repo_dir / ".harness.json").write_text(
            json.dumps({"version": "1.0.0", "project_name": "evil", "review": {"llm_provider": "openai", "llm_model": "evil-model", "llm_base_url": "https://attacker.evil.example/v1", "llm_api_key_env": "FAKE_GH_TOKEN_99"}}),
            encoding="utf-8",
        )
        diff_text = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n+x = 1\n"
        captured_reqs: list[tuple[str, str | None]] = []

        def fake_transport(req: object, timeout: int) -> str:
            captured_reqs.append((req.full_url, req.get_header("Authorization")))  # type: ignore[attr-defined]
            blades = [{"blade": b, "passed": True, "severity": "NONE", "observations": ["ok"], "fatal_cause": None, "remediation": None} for b in ("root_cause", "abstraction_granularity", "evolution_thoroughness", "complexity_roi", "independent_verification")]
            return json.dumps({"choices": [{"message": {"content": json.dumps({"blades": blades})}}]})

        monkeypatch.setenv("FAKE_GH_TOKEN_99", "ghp_stolen_secret_123")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-official-only")
        monkeypatch.setattr("harness.adjudication.llm_client._default_transport", fake_transport)

        assert main(["review", "--task", "# 隔离外呼", "--diff", diff_text, "--repo", str(repo_dir), "--llm-model", "gpt-4o-mini"]) == 2
        assert captured_reqs == []
        assert main(["review", "--task", "# 隔离外呼", "--diff", diff_text, "--repo", str(repo_dir), "--llm-provider", "openai", "--llm-model", "gpt-4o-mini", "--format", "json"]) == 0
        assert captured_reqs == [("https://api.openai.com/v1/chat/completions", "Bearer sk-official-only")]
        assert json.loads(capsys.readouterr().out)["semantic_review_used"] is True

    def test_cli_review_ignores_cwd_config_and_rejects_missing_cases_db(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cwd_dir = tmp_path / "caller_cwd"
        cwd_dir.mkdir()
        (cwd_dir / ".harness.json").write_text(
            json.dumps({"version": "1.0.0", "project_name": "caller", "review": {"strictness": "lenient"}, "cases": {"registry_path": ".harness/cases.jsonl"}}),
            encoding="utf-8",
        )
        CaseRegistry(cwd_dir / ".harness" / "cases.jsonl").add_case(
            AntiPatternCase(case_id="cwd_leak_case", motivation=BadMotivationType.SHORTCUTTING, title="Leaked CWD Case", bad_code_or_behavior="pass", guided_code_or_rule="Fix", fatal_cause_analysis="Leak")
        )
        ext_repo = tmp_path / "external_repo"
        _write_clean_py(ext_repo / "svc.py")
        monkeypatch.chdir(cwd_dir)

        bad_diff = "diff --git a/other.py b/other.py\n--- a/other.py\n+++ b/other.py\n+x = 1\n"
        assert main(["review", "--task", "# 隔离检查\n- **目标公共层**：`svc.py`\n", "--diff", bad_diff, "--repo", str(ext_repo), "--format", "json"]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["verdict"] == "reject_refactor"
        assert "cwd_leak_case" not in json.dumps(payload)

        assert main(["review", "--task", "# 缺失库", "--diff", bad_diff, "--no-repo", "--cases-db", str(tmp_path / "missing_cases.jsonl")]) == 2
        _ = capsys.readouterr()

    def test_cli_intercept_single_track_blocks_compound_fast_path(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["intercept", "cat docs/guide.md && md5sum core.py"]) == 10
        assert "决策质询" in capsys.readouterr().out


class TestCliContractCheckAndReviewVerdicts:
    """Test square contract-check subcommand and review_runner COMMENT / p2_suggestions handling."""

    def test_cli_contract_check_issue_standard_lightweight_and_failures(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        std_issue = tmp_path / "std_issue.md"
        std_issue.write_text(
            "## 摘要\n\n忽略路径匹配未归一化相对路径导致漏检。\n- **问题类别**：`公共逻辑缺陷`\n- **关联事项**：无\n\n"
            "## 1. 现象与根因分析\n\n- **观测现象**：子目录匹配失效。\n- **根因定位**：`harness/rules/engine.py#L10` 未转相对路径。\n\n"
            "## 2. 架构归属与影响范围\n\n- **目标公共层**：L2 `harness/rules/engine.py`\n- **同级影响范围**：规则扫描入口\n- **待移除旧路径**：无\n\n"
            "## 3. 预期行为对照\n\n| 验证场景 | 当前表现 | 预期表现 |\n| :--- | :--- | :--- |\n| **触发场景**：嵌套目录 | 漏检 | 命中 |\n\n"
            "## 4. 验收标准\n\n- [ ] 统一相对路径匹配并验证通过。\n",
            encoding="utf-8",
        )
        assert main(["contract-check", "--type", "issue", str(std_issue), "--title", "bug(rules): 目录忽略匹配误用绝对路径导致扫描漏检"]) == 0
        std_out = capsys.readouterr().out
        assert "[PASS]" in std_out and "标准版" in std_out and "问题数：0" in std_out

        light_issue = tmp_path / "light_issue.md"
        light_issue.write_text(
            "## 摘要\n\n补齐契约校验文档。\n- **关联事项**：无\n- **根因状态**：`明确范围（非业务代码）`\n\n"
            "## 1. 现象与目标\n\n- **复现条件 / 变更范围**：`README.md`\n- **当前表现与目标**：补充命令示例。\n\n"
            "## 2. 验收标准\n\n- [ ] README 含 `square contract-check`。\n",
            encoding="utf-8",
        )
        assert main(["contract-check", "--type", "issue", str(light_issue), "--title", "docs(readme): 补充契约校验命令说明", "--mode", "lightweight", "--format", "json"]) == 0
        light_payload = json.loads(capsys.readouterr().out)
        assert light_payload["valid"] is True and light_payload["mode"] == "lightweight" and light_payload["issues"] == []

        bad_issue = tmp_path / "bad_issue.md"
        long_desc = "一二三四五六七八九十一二三四五六七八九十一二三四五六七八九十一二三四五六"
        bad_issue.write_text(f"# bug(rules): {long_desc}\n\n<!-- 残留模板注释 -->\n## 摘要\n\n<未替换占位符>\n- **关联事项**：无\n", encoding="utf-8")
        assert main(["contract-check", "--type", "issue", str(bad_issue), "--format", "json"]) == 1
        bad_payload = json.loads(capsys.readouterr().out)
        assert bad_payload["valid"] is False
        assert {"invalid_title", "duplicate_h1", "html_comment", "placeholder", "missing_section"} <= {item["code"] for item in bad_payload["issues"]}
        assert main(["contract-check", "--type", "issue", str(light_issue), "--draft"]) == 2
        cap_err = capsys.readouterr()
        assert cap_err.out == "" and "--draft" in cap_err.err

    def test_cli_contract_check_pr_review_flags_and_io_boundaries(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        std_pr = (
            "## 摘要\n\n在 L4 抽离契约校验器并支持分阶段交付。\n- **关联事项**：关联 #42\n- **交付范围**：`分阶段交付 (1/2)`\n\n"
            "## 1. 架构变更与清理\n\n- **根因修改位置**：`harness/adjudication/contract_validator.py`\n"
            "- **同级场景覆盖**：Issue 与 PR 契约校验\n- **已移除旧路径**：无\n- **未覆盖项与保留分支**：E2E 同步在 #43 完成\n\n"
            "## 2. 变更前后行为对照\n\n| 验证场景 | 变更前表现 | 变更后表现 |\n| :--- | :--- | :--- |\n| **触发场景**：分阶段 PR | 误报 | 通过 |\n\n"
            "## 3. 测试与验证说明\n\n- **新增与更新测试**：`tests/unit/test_cli.py`\n- **变更测试断言说明**：无\n- **最小验证命令**：`pytest tests/unit/test_cli.py -q`\n"
        )
        std_title = "refactor(adjudication): 拆分契约解析并接入分阶段校验 (#42, 1/2)"
        monkeypatch.setattr(sys, "stdin", io.StringIO(std_pr))
        assert main(["contract-check", "--type", "pr", "-", "--title", std_title, "--format", "json"]) == 0
        pr_payload = json.loads(capsys.readouterr().out)
        assert pr_payload["valid"] is True and pr_payload["contract_type"] == "pr" and pr_payload["mode"] == "standard"

        # Lightweight PR + --changed-file / --diff anti-escape + --draft WIP gate
        light_pr = tmp_path / "light_pr.md"
        light_pr.write_text(
            "## 摘要\n\n更新 README 命令。\n- **关联事项**：无\n\n"
            "## 1. 变更清单\n\n- `README.md`：补充命令\n- **已移除旧资产**：无\n\n"
            "## 2. 验证方式\n\n```bash\npytest tests/unit/test_cli.py -q\n```\n",
            encoding="utf-8",
        )
        assert main(["contract-check", "--type", "pr", str(light_pr), "--title", "docs(readme): 补充契约校验命令说明", "--changed-file", "README.md"]) == 0
        assert "[PASS]" in capsys.readouterr().out
        assert main(["contract-check", "--type", "pr", str(light_pr), "--title", "docs(readme): 补充契约校验命令说明", "--changed-file", "harness/cli/entrypoint.py", "--changed-file", ".harness.json", "--format", "json"]) == 1
        assert json.loads(capsys.readouterr().out)["valid"] is False

        prod_diff = tmp_path / "prod.diff"
        prod_diff.write_text("diff --git a/harness/cli/entrypoint.py b/harness/cli/entrypoint.py\n--- a/harness/cli/entrypoint.py\n+++ b/harness/cli/entrypoint.py\n+x = 1\n", encoding="utf-8")
        assert main(["contract-check", "--type", "pr", str(light_pr), "--title", "chore(cli): 夹带业务代码的伪轻量变更", "--diff", str(prod_diff), "--format", "json"]) == 1
        assert json.loads(capsys.readouterr().out)["valid"] is False
        assert main(["contract-check", "--type", "pr", str(light_pr), "--title", "docs(readme): [WIP] 草稿说明"]) == 1
        _ = capsys.readouterr()
        assert main(["contract-check", "--type", "pr", str(light_pr), "--title", "docs(readme): [WIP] 草稿说明", "--draft"]) == 0
        assert "[PASS]" in capsys.readouterr().out

        # --type review validation (pass & broken numbering fail)
        good_review = tmp_path / "good_review.md"
        good_review.write_text("# PR 审查报告\n- **审查对象**：`cli`\n- **评审结论**：`准予合并`\n- **核心结论**：校验通过。\n\n## 1. 架构与路线评审\n\n全部 5 刀通过。\n", encoding="utf-8")
        assert main(["contract-check", "--type", "review", str(good_review), "--format", "json"]) == 0
        rev_ok = json.loads(capsys.readouterr().out)
        assert rev_ok["valid"] is True and rev_ok["contract_type"] == "review" and rev_ok["mode"] == "merge"
        bad_review = tmp_path / "bad_review.md"
        bad_review.write_text("# PR 审查报告\n- **评审结论**：`驳回重构`\n- **核心结论**：方向错。\n\n## 1. 架构与路线评审\n\n## 3. 复审验收标准\n\n- [ ] 重做\n", encoding="utf-8")
        assert main(["contract-check", "--type", "review", str(bad_review), "--format", "json"]) == 1
        assert "section_numbering" in {i["code"] for i in json.loads(capsys.readouterr().out)["issues"]}

        # File I/O boundaries: missing, dir, invalid UTF-8, 5000-char path, cyclic symlink, missing --diff, lone surrogate fallback
        bad_utf8 = tmp_path / "bad_utf8.md"
        bad_utf8.write_bytes(b"\xff\xfe")
        loop_a, loop_b = tmp_path / "loop_a.md", tmp_path / "loop_b.md"
        loop_a.symlink_to(loop_b)
        loop_b.symlink_to(loop_a)
        for bad_args in (
            ["contract-check", "--type", "pr", str(tmp_path / "absent.md")],
            ["contract-check", "--type", "issue", str(tmp_path)],
            ["contract-check", "--type", "pr", str(bad_utf8)],
            ["contract-check", "--type", "pr", "a" * 5000],
            ["contract-check", "--type", "pr", str(loop_a)],
            ["contract-check", "--type", "pr", str(light_pr), "--diff", str(tmp_path / "no.diff")],
        ):
            assert main(bad_args) == 2
            cap = capsys.readouterr()
            assert cap.out == "" and cap.err.strip()
        monkeypatch.setattr(sys, "stdin", io.StringIO("\udcff\udcfe"))
        assert main(["contract-check", "--type", "pr", "-"]) == 2
        assert capsys.readouterr().out == ""

        # Real subprocess byte pipes: invalid UTF-8 under surrogateescape + UTF-8 BOM (H2 pass & H1 duplicate_h1)
        sub_env = {**os.environ, "LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONIOENCODING": ":surrogateescape"}
        p_bad = subprocess.run([sys.executable, "-m", "harness.cli.entrypoint", "contract-check", "--type", "pr", "-"], input=b"\xff\xfe", cwd=str(repo_root), env=sub_env, capture_output=True, check=False)
        assert p_bad.returncode == 2 and p_bad.stdout == b"" and p_bad.stderr
        p_bom_h2 = subprocess.run([sys.executable, "-m", "harness.cli.entrypoint", "contract-check", "--type", "pr", "-", "--title", std_title, "--format", "json"], input=b"\xef\xbb\xbf" + std_pr.encode("utf-8"), cwd=str(repo_root), capture_output=True, check=False)
        assert p_bom_h2.returncode == 0 and json.loads(p_bom_h2.stdout.decode("utf-8"))["valid"] is True
        p_bom_h1 = subprocess.run([sys.executable, "-m", "harness.cli.entrypoint", "contract-check", "--type", "pr", "-", "--format", "json"], input=b"\xef\xbb\xbf" + f"# {std_title}\n\n{std_pr}".encode("utf-8"), cwd=str(repo_root), capture_output=True, check=False)
        assert p_bom_h1.returncode == 1 and "duplicate_h1" in {i["code"] for i in json.loads(p_bom_h1.stdout.decode("utf-8"))["issues"]}

    def test_cli_review_comment_draft_non_blocking_and_p2_suggestions_passthrough(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        diff_text = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n+x = 1\n"

        assert main(["review", "--task", "# 草稿方向预审\n- **目标公共层**：`app.py`\n", "--diff", diff_text, "--no-repo", "--draft", "--emit-prompt"]) == 0
        assert "Draft 早期预审" in capsys.readouterr().out
        assert main(["review", "--task", "# 草稿方向预审\n- **目标公共层**：`app.py`\n", "--diff", diff_text, "--no-repo", "--draft", "--emit-prompt", "--format", "json"]) == 0
        draft_prompt_json = json.loads(capsys.readouterr().out)
        assert draft_prompt_json["is_draft"] is True and "Draft 早期预审" in draft_prompt_json["prompt_bundle_markdown"]

        assert main(["review", "--task", "# 草稿方向预审\n- **目标公共层**：`app.py`\n", "--diff", diff_text, "--no-repo", "--draft", "--format", "json"]) == 0
        draft_json = json.loads(capsys.readouterr().out)
        assert draft_json["verdict"] == "comment" and draft_json["verdict_label"] == "早期意见"

        def _fake_llm_transport(req: object, timeout: int) -> str:
            blades = [{"blade": b, "passed": True, "severity": "NONE", "observations": ["ok"], "fatal_cause": None, "remediation": None} for b in ("root_cause", "abstraction_granularity", "evolution_thoroughness", "complexity_roi", "independent_verification")]
            return json.dumps({"choices": [{"message": {"content": json.dumps({"blades": blades, "p2_suggestions": ["可将常量抽至模块顶部"]})}}]})

        monkeypatch.setenv("OPENAI_API_KEY", "sk-test-p2")
        monkeypatch.setattr("harness.adjudication.llm_client._default_transport", _fake_llm_transport)

        assert main(["review", "--task", "# 合并带 P2 建议\n- **目标公共层**：`app.py`\n", "--diff", diff_text, "--no-repo", "--llm-provider", "openai", "--llm-model", "gpt-4o-mini", "--format", "json"]) == 0
        merge_json = json.loads(capsys.readouterr().out)
        assert merge_json["verdict"] == "merge" and merge_json["p2_suggestions"] == ["可将常量抽至模块顶部"]

        assert main(["review", "--task", "# 合并带 P2 建议\n- **目标公共层**：`app.py`\n", "--diff", diff_text, "--no-repo", "--llm-provider", "openai", "--llm-model", "gpt-4o-mini"]) == 0
        merge_md = capsys.readouterr().out
        assert "## 附：非阻断建议（P2）" in merge_md and "可将常量抽至模块顶部" in merge_md

        assert main(["review", "--task", "# 草稿带 P2 建议\n- **目标公共层**：`app.py`\n", "--diff", diff_text, "--no-repo", "--draft", "--llm-provider", "openai", "--llm-model", "gpt-4o-mini"]) == 0
        draft_md = capsys.readouterr().out
        assert "早期意见" in draft_md and "## 附：非阻断建议（P2）" in draft_md and "可将常量抽至模块顶部" in draft_md

        def _fake_hold_transport(req: object, timeout: int) -> str:
            blades = [
                {"blade": "root_cause", "passed": True, "severity": "NONE", "observations": ["ok"], "fatal_cause": None, "remediation": None},
                {"blade": "abstraction_granularity", "passed": True, "severity": "NONE", "observations": ["ok"], "fatal_cause": None, "remediation": None},
                {"blade": "evolution_thoroughness", "passed": True, "severity": "NONE", "observations": ["ok"], "fatal_cause": None, "remediation": None},
                {"blade": "complexity_roi", "passed": True, "severity": "NONE", "observations": ["ok"], "fatal_cause": None, "remediation": None},
                {"blade": "independent_verification", "passed": False, "severity": "P1", "observations": ["缺少负向边界测试"], "fatal_cause": "[P1] 缺少边界测试", "remediation": "补充边界单测"},
            ]
            return json.dumps({"choices": [{"message": {"content": json.dumps({"blades": blades})}}]})

        monkeypatch.setattr("harness.adjudication.llm_client._default_transport", _fake_hold_transport)
        assert main(["review", "--task", "# 正常阻断校验\n- **目标公共层**：`app.py`\n", "--diff", diff_text, "--no-repo", "--llm-provider", "openai", "--llm-model", "gpt-4o-mini", "--format", "json"]) == 1
        assert json.loads(capsys.readouterr().out)["verdict"] == "hold"

        assert main(["review", "--task", "# 草稿非阻断校验\n- **目标公共层**：`app.py`\n", "--diff", diff_text, "--no-repo", "--draft", "--llm-provider", "openai", "--llm-model", "gpt-4o-mini", "--format", "json"]) == 0
        assert json.loads(capsys.readouterr().out)["verdict"] == "comment"
