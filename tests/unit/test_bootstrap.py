"""Unit tests for Square project bootstrapper, layering enforcement, and stdin hook CLI integration."""

import io
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys

import pytest

from harness.cli import hooks as hooks_mod
from harness.cli.bootstrap import (
    SQUARE_MARKER_END,
    SQUARE_MARKER_START,
    build_hook_command,
    init_project,
)
from harness.cli.entrypoint import main
from harness.cli.hooks import ClaudeCodeHookAdapter, evaluate_hook_stdin, parse_hook_stdin
from harness.config.loader import discover_config_file, load_config
from harness.foundation.exceptions import AtomicIOError, ConfigurationError


class TestBootstrapInitProject:
    """Verify init_project and harness init CLI behavior across repository layouts."""

    def test_init_empty_directory_creates_defaults(self, tmp_path: Path) -> None:
        summary = init_project(tmp_path)

        assert summary["project_name"] == tmp_path.name
        assert summary["detected_packages"] == []
        assert summary["allowed_layers"] == []
        assert ".git/hooks/pre-commit" not in summary["files"]
        assert not (tmp_path / ".git").exists()

        config = load_config(tmp_path / ".harness.json")
        assert config.project_name == tmp_path.name
        assert config.rules.allowed_layers == ()

        expected_python = shlex.quote(os.path.abspath(sys.executable))
        expected_agy = build_hook_command("hook --agent antigravity")
        expected_claude = build_hook_command("hook --agent claude")
        expected_pre = build_hook_command("check .")
        assert expected_agy.startswith(expected_python)
        assert expected_claude.startswith(expected_python)
        assert expected_pre.startswith(expected_python)

        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            content = (tmp_path / doc_name).read_text(encoding="utf-8")
            assert SQUARE_MARKER_START in content
            assert SQUARE_MARKER_END in content
            assert "square check ." in content
            assert "root cause" in content.lower()
            assert "utils" in content
            assert "getattr" in content
            assert "targeted tests" in content.lower()
            assert "## 摘要" in content
            assert "## 1. 架构变更与清理" in content
            assert "根因修改位置" in content
            assert "同级场景覆盖" in content
            assert "已移除旧路径" in content
            assert "未覆盖项与保留分支" in content
            assert "## 2. 变更前后行为对照" in content
            assert "## 3. 测试与验证说明" in content
            assert "变更测试断言说明" in content
            assert "Communication Contract" in content

        repo_root = Path(__file__).resolve().parents[2]
        sync_dir = tmp_path / "repo_sync"
        sync_dir.mkdir()
        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            shutil.copy2(repo_root / doc_name, sync_dir / doc_name)
        sync_res = init_project(sync_dir)
        assert sync_res["files"]["AGENTS.md"] == "unchanged"
        assert sync_res["files"]["CLAUDE.md"] == "unchanged"

        agy_hooks = json.loads(
            (tmp_path / ".agents" / "hooks.json").read_text(encoding="utf-8")
        )
        assert agy_hooks["square"]["PreToolUse"][0]["matcher"] == "run_command"
        assert agy_hooks["square"]["PreToolUse"][0]["hooks"][0]["command"] == expected_agy

        claude_settings = json.loads(
            (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8")
        )
        pre_hooks = claude_settings["hooks"]["PreToolUse"]
        assert pre_hooks[0]["matcher"] == "Bash"
        assert pre_hooks[0]["hooks"][0]["command"] == expected_claude

    def test_init_detects_packages_without_inventing_layer_order(
        self, tmp_path: Path
    ) -> None:
        for pkg in ("core_api", "billing"):
            pkg_dir = tmp_path / pkg
            pkg_dir.mkdir()
            (pkg_dir / "__init__.py").write_text("", encoding="utf-8")

        for ignored in (
            "tests",
            "docs",
            ".git",
            ".venv",
            ".agents",
            ".claude",
            "__pycache__",
        ):
            ignored_dir = tmp_path / ignored
            ignored_dir.mkdir()
            (ignored_dir / "__init__.py").write_text("", encoding="utf-8")

        scripts_dir = tmp_path / "scripts"
        scripts_dir.mkdir()
        (scripts_dir / "helper.py").write_text("x = 1\n", encoding="utf-8")

        summary = init_project(tmp_path)
        assert summary["detected_packages"] == ["billing", "core_api"]
        assert summary["allowed_layers"] == []

        config = load_config(tmp_path / ".harness.json")
        assert config.rules.allowed_layers == ()

    def test_init_with_git_installs_executable_pre_commit_and_respects_custom_hook(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / ".git").mkdir()

        first = init_project(tmp_path)
        assert first["files"][".git/hooks/pre-commit"] == "created"

        hook_path = tmp_path / ".git" / "hooks" / "pre-commit"
        assert hook_path.is_file()
        mode = stat.S_IMODE(hook_path.stat().st_mode)
        assert mode == 0o755
        hook_text = hook_path.read_text(encoding="utf-8")
        assert "# square-managed" in hook_text
        assert build_hook_command("check .") in hook_text

        second = init_project(tmp_path)
        assert second["files"][".git/hooks/pre-commit"] == "unchanged"

        custom_script = "#!/bin/sh\necho custom-hook\n"
        hook_path.write_text(custom_script, encoding="utf-8")
        skipped = init_project(tmp_path, force=False)
        assert skipped["files"][".git/hooks/pre-commit"] == "skipped"
        assert hook_path.read_text(encoding="utf-8") == custom_script

        forced = init_project(tmp_path, force=True)
        assert forced["files"][".git/hooks/pre-commit"] == "updated"
        assert "# square-managed" in hook_path.read_text(encoding="utf-8")
        assert stat.S_IMODE(hook_path.stat().st_mode) == 0o755

    def test_init_idempotent_preserves_existing_user_content_and_upgrades_bare_cmd(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "AGENTS.md").write_text(
            "# Team Agents\n\nKeep this header.\n", encoding="utf-8"
        )
        (tmp_path / "CLAUDE.md").write_text(
            f"# User Intro\n\n{SQUARE_MARKER_START}\nstale content\n{SQUARE_MARKER_END}\n\n# User Footer\n",
            encoding="utf-8",
        )
        (tmp_path / ".agents").mkdir()
        (tmp_path / ".agents" / "hooks.json").write_text(
            json.dumps(
                {
                    "lint-checker": {
                        "PostToolUse": [
                            {
                                "matcher": "run_command",
                                "hooks": [{"type": "command", "command": "echo lint"}],
                            }
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        (tmp_path / ".claude").mkdir()
        (tmp_path / ".claude" / "settings.json").write_text(
            json.dumps(
                {
                    "permissions": {"allow": ["Read"]},
                    "hooks": {
                        "PostToolUse": [
                            {
                                "matcher": "Edit",
                                "hooks": [{"type": "command", "command": "ruff format"}],
                            }
                        ],
                        "PreToolUse": [
                            {
                                "matcher": "Bash",
                                "hooks": [{"type": "command", "command": "echo custom"}],
                            },
                            {
                                "matcher": "Bash",
                                "hooks": [
                                    {
                                        "type": "command",
                                        "command": "echo 'harness.cli.entrypoint hook --agent claude'",
                                    }
                                ],
                            },
                            {
                                "matcher": "Bash",
                                "hooks": [
                                    {
                                        "type": "command",
                                        "command": "python3 -m harness.cli.entrypoint hook --agent claude",
                                    }
                                ],
                            },
                        ],
                    },
                }
            ),
            encoding="utf-8",
        )
        (tmp_path / ".harness.json").write_text(
            json.dumps({"version": "1.0.0", "project_name": "custom-name"}),
            encoding="utf-8",
        )

        first = init_project(tmp_path, force=False)
        assert first["files"][".harness.json"] == "skipped"
        assert first["files"]["AGENTS.md"] == "updated"
        assert first["files"]["CLAUDE.md"] == "updated"
        assert first["files"][".agents/hooks.json"] == "updated"
        assert first["files"][".claude/settings.json"] == "updated"

        agents_text = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
        assert agents_text.startswith("# Team Agents\n\nKeep this header.")
        assert agents_text.count(SQUARE_MARKER_START) == 1

        claude_text = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
        assert claude_text.startswith("# User Intro\n\n")
        assert claude_text.endswith("\n\n# User Footer\n")
        assert "stale content" not in claude_text
        assert claude_text.count(SQUARE_MARKER_START) == 1

        agy_data = json.loads(
            (tmp_path / ".agents" / "hooks.json").read_text(encoding="utf-8")
        )
        assert "lint-checker" in agy_data
        assert "square" in agy_data

        claude_data = json.loads(
            (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8")
        )
        assert claude_data["permissions"] == {"allow": ["Read"]}
        assert len(claude_data["hooks"]["PostToolUse"]) == 1
        assert len(claude_data["hooks"]["PreToolUse"]) == 3
        assert (
            claude_data["hooks"]["PreToolUse"][1]["hooks"][0]["command"]
            == "echo 'harness.cli.entrypoint hook --agent claude'"
        )
        assert claude_data["hooks"]["PreToolUse"][2]["hooks"][0]["command"] == (
            build_hook_command("hook --agent claude")
        )

        harness_data = json.loads(
            (tmp_path / ".harness.json").read_text(encoding="utf-8")
        )
        assert harness_data["project_name"] == "custom-name"

        second = init_project(tmp_path, force=False)
        assert second["files"][".harness.json"] == "skipped"
        assert second["files"]["AGENTS.md"] == "unchanged"
        assert second["files"]["CLAUDE.md"] == "unchanged"
        assert second["files"][".agents/hooks.json"] == "unchanged"
        assert second["files"][".claude/settings.json"] == "unchanged"

        (tmp_path / "AGENTS.md").write_text(
            f"# Header\n\n{SQUARE_MARKER_START}\nlegacy agents block\n{SQUARE_MARKER_END}\n",
            encoding="utf-8",
        )
        upgraded = init_project(tmp_path, force=False)
        assert upgraded["files"]["AGENTS.md"] == "updated"
        assert "Communication Contract" in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
        assert "Communication Contract" in claude_text

        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            (tmp_path / doc_name).unlink()
        recreated = init_project(tmp_path, force=False)
        assert recreated["files"]["AGENTS.md"] == "created"
        assert recreated["files"]["CLAUDE.md"] == "created"
        reentered = init_project(tmp_path, force=False)
        assert reentered["files"]["AGENTS.md"] == "unchanged"
        assert reentered["files"]["CLAUDE.md"] == "unchanged"

        forced = init_project(tmp_path, force=True)
        assert forced["files"][".harness.json"] == "updated"
        overwritten = json.loads(
            (tmp_path / ".harness.json").read_text(encoding="utf-8")
        )
        assert overwritten["project_name"] == tmp_path.name

    def test_init_markdown_marker_boundaries_and_corruption(
        self, tmp_path: Path
    ) -> None:
        safe_doc = (
            f"# Guide\n仅在 `{SQUARE_MARKER_START} ... {SQUARE_MARKER_END}` 内托管。\n\n"
            f"```markdown\n{SQUARE_MARKER_START}\ndemo\n{SQUARE_MARKER_END}\n```\n"
        )
        (tmp_path / "AGENTS.md").write_text(safe_doc, encoding="utf-8")
        res1 = init_project(tmp_path)
        assert res1["files"]["AGENTS.md"] == "updated"
        merged = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
        assert merged.startswith(safe_doc)
        assert init_project(tmp_path)["files"]["AGENTS.md"] == "unchanged"

        bad_payloads = (
            f"# Intro\n{SQUARE_MARKER_END}\n",
            f"# Intro\n{SQUARE_MARKER_START}\n\n## User Custom\nKeep me!\n",
            f"{SQUARE_MARKER_END}\nmid\n{SQUARE_MARKER_START}\n",
            f"{SQUARE_MARKER_START}\na\n{SQUARE_MARKER_END}\n{SQUARE_MARKER_START}\nb\n{SQUARE_MARKER_END}\n",
            f"## Header {SQUARE_MARKER_START}\n{SQUARE_MARKER_END}\n",
        )
        for idx, raw in enumerate(bad_payloads):
            case_dir = tmp_path / f"bad_{idx}"
            case_dir.mkdir()
            target = case_dir / "AGENTS.md"
            target.write_text(raw, encoding="utf-8")
            with pytest.raises(ConfigurationError):
                init_project(case_dir)
            assert target.read_text(encoding="utf-8") == raw

    def test_cli_init_json_and_text_and_missing_dir(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["init", str(tmp_path), "--json"])
        assert code == 0
        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert payload["project_name"] == tmp_path.name
        assert payload["files"][".harness.json"] == "created"

        text_code = main(["init", str(tmp_path)])
        assert text_code == 0
        text_out = capsys.readouterr().out
        assert "Initialized Square" in text_out

        err_code = main(["init", str(tmp_path / "does_not_exist")])
        assert err_code == 2


class TestExternalProjectCheckAndSelfDogfood:
    """Verify LayeringRule consumes allowed_layers on external repos and check . passes cleanly."""

    def test_external_project_reverse_layer_and_cycle_enforced_by_check(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        for pkg in ("db", "api"):
            pkg_dir = tmp_path / pkg
            pkg_dir.mkdir()
            (pkg_dir / "__init__.py").write_text('"""Package init."""\n', encoding="utf-8")

        (tmp_path / "db" / "models.py").write_text(
            '"""Database models."""\n\nimport api.routes\n',
            encoding="utf-8",
        )
        (tmp_path / "api" / "routes.py").write_text(
            '"""API routes."""\n\nimport db.models\n',
            encoding="utf-8",
        )

        init_code = main(["init", str(tmp_path), "--layers", "db,api"])
        assert init_code == 0
        _ = capsys.readouterr()

        cfg = load_config(tmp_path / ".harness.json")
        assert cfg.rules.allowed_layers == ("db", "api")

        fail_code = main(["check", str(tmp_path)])
        assert fail_code == 1
        fail_out = capsys.readouterr().out
        assert "[layering]" in fail_out
        assert "Reverse layer import" in fail_out
        assert "[import_cycles]" in fail_out

        (tmp_path / "db" / "models.py").write_text(
            '"""Database models."""\n\nVALUE = 1\n',
            encoding="utf-8",
        )
        pass_code = main(["check", str(tmp_path)])
        assert pass_code == 0
        pass_out = capsys.readouterr().out
        assert "0 architecture violations" in pass_out

    def test_square_repo_entrypoint_check_passes_with_zero_warnings_on_stderr(
        self,
    ) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        proc = subprocess.run(
            [sys.executable, "-m", "harness.cli.entrypoint", "check", "."],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0
        assert "RuntimeWarning" not in proc.stderr
        assert proc.stderr == ""


class TestHookStdinCLI:
    """Verify evaluate_hook_stdin, single-track adapters, config discovery, and session dedup."""

    def test_antigravity_hook_allow_and_deny_via_cli(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        allow_payload = {
            "toolCall": {
                "id": "toolu_01",
                "name": "run_command",
                "args": {"CommandLine": "cat README.md"},
            }
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(allow_payload)))
        code = main(["hook", "--agent", "antigravity"])
        assert code == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "allow"}

        unscoped_payload = {
            "toolCall": {
                "id": "toolu_02",
                "name": "run_command",
                "args": {"CommandLine": "pytest"},
            }
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(unscoped_payload)))
        code = main(["hook", "--agent", "auto"])
        assert code == 0
        out = json.loads(capsys.readouterr().out)
        assert out["decision"] == "deny"
        assert "该检查是否能改变当前具体决策" in out["reason"]

        hash_payload = {
            "toolCall": {
                "id": "toolu_03",
                "name": "run_command",
                "args": {"CommandLine": "md5sum harness/cli/hooks.py"},
            }
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(hash_payload)))
        code = main(["hook", "--agent", "antigravity"])
        assert code == 0
        hash_out = json.loads(capsys.readouterr().out)
        assert hash_out["decision"] == "deny"
        assert "哈希值核对" in hash_out["reason"]

        non_shell_payload = {
            "toolCall": {
                "id": "toolu_04",
                "name": "view_file",
                "args": {
                    "AbsolutePath": str(Path(__file__).resolve().parents[2] / "README.md")
                },
            }
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(non_shell_payload)))
        code = main(["hook", "--agent", "antigravity"])
        assert code == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "allow"}

    def test_claude_hook_defers_allow_and_blocks_via_cli_and_adapter(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        allow_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "ruff format harness/"},
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(allow_payload)))
        code = main(["hook", "--agent", "claude"])
        assert code == 0
        assert json.loads(capsys.readouterr().out) == {}

        block_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "pytest ."},
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(block_payload)))
        code = main(["hook", "--agent", "auto"])
        assert code == 0
        out = json.loads(capsys.readouterr().out)
        assert out["decision"] == "block"
        assert "该检查是否能改变当前具体决策" in out["reason"]

        adapter_decision = ClaudeCodeHookAdapter().on_tool_call(block_payload)
        assert adapter_decision["allow"] is False
        assert adapter_decision["action"] == "intercept"

        read_tool_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Read",
            "tool_input": {"file_path": "harness/cli/hooks.py"},
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(read_tool_payload)))
        code = main(["hook", "--agent", "claude"])
        assert code == 0
        assert json.loads(capsys.readouterr().out) == {}

    def test_codex_and_invalid_empty_stdin_handling(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        codex_block = evaluate_hook_stdin({"command": "md5sum state.py"}, agent="auto")
        assert codex_block["allow"] is False
        assert codex_block["action"] == "intercept"
        assert codex_block["decision"] == "block"
        assert (
            codex_block["hookSpecificOutput"]["permissionDecision"] == "deny"
        )
        assert "reason" in codex_block

        codex_allow = evaluate_hook_stdin({"command": "cat docs/spec.md"}, agent="codex")
        assert codex_allow == {"allow": True, "action": "proceed"}

        assert parse_hook_stdin("") == {}
        assert parse_hook_stdin("{invalid json") == {}
        assert parse_hook_stdin("[1, 2, 3]") == {}

        for raw, agent, expected_dict in (
            ("", "antigravity", {"decision": "allow"}),
            ("{bad json", "claude", {}),
            ("   \n", "auto", {"allow": True, "action": "proceed"}),
        ):
            monkeypatch.setattr("sys.stdin", io.StringIO(raw))
            code = main(["hook", "--agent", agent])
            assert code == 0
            assert json.loads(capsys.readouterr().out) == expected_dict

    def test_hook_upward_config_discovery_stops_at_git_root_and_tracks_session_dedup(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        outer_cfg = tmp_path / ".harness.json"
        outer_cfg.write_text(
            json.dumps({"version": "1.0.0", "project_name": "outer"}),
            encoding="utf-8",
        )
        repo_dir = tmp_path / "repo"
        (repo_dir / ".git").mkdir(parents=True)
        sub_dir = repo_dir / "src" / "pkg" / "sub"
        sub_dir.mkdir(parents=True)

        assert discover_config_file(sub_dir) is None

        repo_cfg = repo_dir / ".harness.json"
        repo_cfg.write_text(
            json.dumps(
                {
                    "version": "1.0.0",
                    "project_name": "inner-repo",
                    "gates": {"intercept_unscoped_tests": False},
                }
            ),
            encoding="utf-8",
        )
        assert discover_config_file(sub_dir) == repo_cfg.resolve()

        payload = {
            "cwd": str(sub_dir),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest"}},
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        code = main(["hook", "--agent", "antigravity"])
        assert code == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "allow"}

        monkeypatch.setattr(
            "harness.cli.hooks._SESSION_DIR", tmp_path / "hook_sessions"
        )
        sid = "test_session_dedup"
        scoped_event = {
            "conversationId": sid,
            "tool_name": "Bash",
            "tool_input": {"command": "pytest tests/unit/test_bootstrap.py"},
        }
        first = evaluate_hook_stdin(scoped_event, agent="claude")
        assert first == {}

        second = evaluate_hook_stdin(scoped_event, agent="claude")
        assert second["decision"] == "block"

        edit_event = {
            "conversationId": sid,
            "tool_name": "Edit",
            "tool_input": {"file_path": "harness/cli/bootstrap.py"},
        }
        assert evaluate_hook_stdin(edit_event, agent="claude") == {}
        third = evaluate_hook_stdin(scoped_event, agent="claude")
        assert third == {}

    def test_venv_hook_command_preserves_symlink_and_runs_isolated(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        symlink_dir = tmp_path / "fake_venv" / "bin"
        symlink_dir.mkdir(parents=True)
        fake_py = symlink_dir / "python"
        fake_py.symlink_to(sys.executable)
        monkeypatch.setattr(sys, "executable", str(fake_py))
        assert build_hook_command("hook --agent claude").startswith(
            f"{shlex.quote(str(fake_py))} -m harness.cli.entrypoint"
        )
        monkeypatch.undo()

        repo_root = Path(__file__).resolve().parents[2]
        venv_dir = tmp_path / "real_venv"
        subprocess.run(
            [sys.executable, "-m", "venv", "--without-pip", str(venv_dir)],
            check=True,
        )
        venv_py = venv_dir / "bin" / "python"
        site_packages = next(venv_dir.glob("lib/python*/site-packages"))
        (site_packages / "square.pth").write_text(f"{repo_root}\n", encoding="utf-8")

        proj = tmp_path / "proj"
        proj.mkdir()
        env = {**os.environ, "PYTHONNOUSERSITE": "1"}
        subprocess.run(
            [str(venv_py), "-m", "harness.cli.entrypoint", "init", str(proj)],
            env=env,
            check=True,
        )
        agy_cmd = json.loads(
            (proj / ".agents" / "hooks.json").read_text(encoding="utf-8")
        )["square"]["PreToolUse"][0]["hooks"][0]["command"]
        assert str(venv_py) in agy_cmd

        hook_proc = subprocess.run(
            shlex.split(agy_cmd),
            input=json.dumps(
                {
                    "toolCall": {
                        "name": "run_command",
                        "args": {"CommandLine": "cat README.md"},
                    }
                }
            ),
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )
        assert hook_proc.returncode == 0
        assert json.loads(hook_proc.stdout) == {"decision": "allow"}

    def test_layering_intra_package_submodule_root_script_src_and_test_ancestor(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # 1. Intra-package api.db -> api.routes must pass under --layers db,api
        proj = tmp_path / "test" / "myproj"
        (proj / "db").mkdir(parents=True)
        (proj / "api").mkdir()
        (proj / "db" / "__init__.py").write_text('"""DB pkg."""\n', encoding="utf-8")
        (proj / "api" / "__init__.py").write_text('"""API pkg."""\n', encoding="utf-8")
        (proj / "api" / "routes.py").write_text(
            '"""Routes."""\n\nVAL = 1\n', encoding="utf-8"
        )
        (proj / "api" / "db.py").write_text(
            '"""API DB helper."""\n\nimport api.routes\n', encoding="utf-8"
        )
        assert main(["init", str(proj), "--layers", "db,api"]) == 0
        _ = capsys.readouterr()
        assert main(["check", str(proj)]) == 0
        _ = capsys.readouterr()

        # 2. Parent `from api import routes` caught
        (proj / "db" / "models.py").write_text(
            '"""Models."""\n\nfrom api import routes\n', encoding="utf-8"
        )
        assert main(["check", str(proj)]) == 1
        assert "[layering]" in capsys.readouterr().out
        (proj / "db" / "models.py").unlink()

        # Relative `from .. import api` caught in nested package layout
        nested = tmp_path / "nested_repo"
        (nested / "pkg" / "db").mkdir(parents=True)
        (nested / "pkg" / "api").mkdir()
        (nested / "pkg" / "__init__.py").write_text('"""Pkg."""\n', encoding="utf-8")
        (nested / "pkg" / "db" / "__init__.py").write_text('"""DB."""\n', encoding="utf-8")
        (nested / "pkg" / "api" / "__init__.py").write_text('"""API."""\n', encoding="utf-8")
        (nested / "pkg" / "db" / "models.py").write_text(
            '"""Models."""\n\nfrom .. import api\n', encoding="utf-8"
        )
        assert main(["init", str(nested), "--layers", "db,api"]) == 0
        _ = capsys.readouterr()
        assert main(["check", str(nested)]) == 1
        assert "[layering]" in capsys.readouterr().out

        # 3. Root non-package script is scanned
        (proj / "bad_root.py").write_text(
            '"""Root script."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert main(["check", str(proj)]) == 1
        assert "[fail_fast_silent_swallowing]" in capsys.readouterr().out

        # 4. src/ layout enforces layering cleanly
        src_proj = tmp_path / "src_repo"
        (src_proj / "src" / "db").mkdir(parents=True)
        (src_proj / "src" / "api").mkdir(parents=True)
        (src_proj / "src" / "db" / "__init__.py").write_text('"""DB."""\n', encoding="utf-8")
        (src_proj / "src" / "api" / "__init__.py").write_text('"""API."""\n', encoding="utf-8")
        (src_proj / "src" / "api" / "routes.py").write_text('"""R."""\n', encoding="utf-8")
        (src_proj / "src" / "db" / "models.py").write_text(
            '"""M."""\n\nimport api.routes\n', encoding="utf-8"
        )
        assert main(["init", str(src_proj), "--layers", "db,api"]) == 0
        _ = capsys.readouterr()
        assert main(["check", str(src_proj)]) == 1
        assert "[layering]" in capsys.readouterr().out

    def test_session_dir_security_deletion_invalidation_and_baseline_preservation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert hooks_mod._SESSION_DIR == Path.home() / ".cache" / "square" / "hook_sessions"

        # Symlink session file rejection
        safe_sessions = tmp_path / "sessions"
        monkeypatch.setattr(hooks_mod, "_SESSION_DIR", safe_sessions)
        safe_sessions.mkdir(mode=0o700)
        victim = tmp_path / "victim.json"
        victim.write_text("KEEP_ME", encoding="utf-8")
        (safe_sessions / "sym_sess.json").symlink_to(victim)
        with pytest.raises(AtomicIOError):
            hooks_mod._save_session_history("sym_sess", ["pytest tests/a.py"])
        assert victim.read_text(encoding="utf-8") == "KEEP_ME"

        # Symlink session directory rejection
        sym_dir = tmp_path / "sym_sessions"
        sym_dir.symlink_to(tmp_path)
        monkeypatch.setattr(hooks_mod, "_SESSION_DIR", sym_dir)
        assert hooks_mod._load_session_history("any") == []
        with pytest.raises(AtomicIOError):
            hooks_mod._save_session_history("any", ["pytest tests/a.py"])

        # File deletion invalidates session dedup + baseline preserved when appending
        private_sessions = tmp_path / "private_sessions"
        monkeypatch.setattr(hooks_mod, "_SESSION_DIR", private_sessions)
        work = tmp_path / "work"
        work.mkdir()
        file_a = work / "a.py"
        file_b = work / "b.py"
        file_a.write_text("x = 1\n", encoding="utf-8")
        file_b.write_text("y = 2\n", encoding="utf-8")

        sid = "baseline_test"
        ev1 = {
            "conversationId": sid,
            "cwd": str(work),
            "tool_name": "Bash",
            "tool_input": {"command": "pytest a.py"},
        }
        assert evaluate_hook_stdin(ev1, agent="claude") == {}
        assert stat.S_IMODE(private_sessions.stat().st_mode) == 0o700

        session_file = private_sessions / f"{sid}.json"
        saved1 = json.loads(session_file.read_text(encoding="utf-8"))
        assert set(saved1["workspace_files"]) == {"a.py", "b.py"}

        ev2 = {
            "conversationId": sid,
            "cwd": str(work),
            "tool_name": "Bash",
            "tool_input": {"command": "ruff check a.py"},
        }
        assert evaluate_hook_stdin(ev2, agent="claude") == {}
        saved2 = json.loads(session_file.read_text(encoding="utf-8"))
        assert saved2["updated_at"] == saved1["updated_at"]
        assert saved2["workspace_files"] == saved1["workspace_files"]

        # Duplicate before deletion -> blocked
        dup = evaluate_hook_stdin(ev1, agent="claude")
        assert dup["decision"] == "block"

        # Deleting b.py invalidates session even without newer mtime
        file_b.unlink()
        after_del = evaluate_hook_stdin(ev1, agent="claude")
        assert after_del == {}
