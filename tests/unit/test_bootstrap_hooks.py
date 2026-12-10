"""Unit tests for host agent PreToolUse stdin hooks, venv isolation, and hook_session lifecycle."""

import io
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys

import pytest

from harness.cli import hook_session
from harness.cli.bootstrap import build_hook_command, init_project
from harness.cli.entrypoint import main
from harness.cli.hooks import ClaudeCodeHookAdapter, evaluate_hook_stdin, parse_hook_stdin
from harness.config.loader import discover_config_file
from harness.foundation.exceptions import AtomicIOError


class TestHookStdinCLI:
    """Verify evaluate_hook_stdin, hook_session polyglot tracking, venv isolation, and layout checks."""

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
        assert main(["hook", "--agent", "antigravity"]) == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "ask"}

        unscoped_payload = {
            "toolCall": {
                "id": "toolu_02",
                "name": "run_command",
                "args": {"CommandLine": "pytest"},
            }
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(unscoped_payload)))
        assert main(["hook", "--agent", "auto"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["decision"] == "deny" and "该检查是否能改变当前具体决策" in out["reason"]

        hash_payload = {
            "toolCall": {
                "id": "toolu_03",
                "name": "run_command",
                "args": {"CommandLine": "md5sum harness/cli/hooks.py"},
            }
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(hash_payload)))
        assert main(["hook", "--agent", "antigravity"]) == 0
        hash_out = json.loads(capsys.readouterr().out)
        assert hash_out["decision"] == "deny" and "哈希值核对" in hash_out["reason"]

        non_shell_payload = {
            "toolCall": {
                "id": "toolu_04",
                "name": "view_file",
                "args": {"AbsolutePath": str(Path(__file__).resolve().parents[2] / "README.md")},
            }
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(non_shell_payload)))
        assert main(["hook", "--agent", "antigravity"]) == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "ask"}

    def test_claude_hook_defers_allow_and_blocks_via_cli_and_adapter(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        allow_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "ruff format harness/"},
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(allow_payload)))
        assert main(["hook", "--agent", "claude"]) == 0
        assert json.loads(capsys.readouterr().out) == {}

        block_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "pytest ."},
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(block_payload)))
        assert main(["hook", "--agent", "auto"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert "decision" not in out
        assert out["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "该检查是否能改变当前具体决策" in out["hookSpecificOutput"]["permissionDecisionReason"]

        adapter_decision = ClaudeCodeHookAdapter().on_tool_call(block_payload)
        assert adapter_decision["allow"] is False and adapter_decision["action"] == "intercept"

        read_tool_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Read",
            "tool_input": {"file_path": "harness/cli/hooks.py"},
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(read_tool_payload)))
        assert main(["hook", "--agent", "claude"]) == 0
        assert json.loads(capsys.readouterr().out) == {}

    def test_codex_and_invalid_empty_stdin_handling(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        codex_block = evaluate_hook_stdin({"command": "md5sum state.py"}, agent="auto")
        assert codex_block["allow"] is False
        assert codex_block["action"] == "intercept"
        assert codex_block["decision"] == "block"
        assert codex_block["hookSpecificOutput"]["permissionDecision"] == "deny"

        codex_allow = evaluate_hook_stdin({"command": "cat docs/spec.md"}, agent="codex")
        assert codex_allow == {"allow": True, "action": "proceed"}

        assert parse_hook_stdin("") == {}
        assert parse_hook_stdin("{invalid json") == {}
        assert parse_hook_stdin("[1, 2, 3]") == {}

        for raw, agent, expected_dict in (
            ("", "antigravity", {"decision": "ask"}),
            ("{bad json", "claude", {}),
            ("   \n", "auto", {"allow": True, "action": "proceed"}),
        ):
            monkeypatch.setattr("sys.stdin", io.StringIO(raw))
            assert main(["hook", "--agent", agent]) == 0
            assert json.loads(capsys.readouterr().out) == expected_dict

    def test_hook_upward_config_discovery_and_polyglot_session_dedup(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        (tmp_path / ".harness.json").write_text(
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
            json.dumps({
                "version": "1.0.0",
                "project_name": "inner-repo",
                "gates": {"intercept_unscoped_tests": False},
            }),
            encoding="utf-8",
        )
        assert discover_config_file(sub_dir) == repo_cfg.resolve()

        payload = {
            "cwd": str(sub_dir),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest"}},
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        assert main(["hook", "--agent", "antigravity"]) == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "ask"}

        monkeypatch.setattr(hook_session, "SESSION_DIR", tmp_path / "hook_sessions")
        poly_work = tmp_path / "poly_work"
        (poly_work / "node_modules").mkdir(parents=True)
        (poly_work / "dist").mkdir()
        (poly_work / "node_modules" / "pkg.js").write_text("x\n", encoding="utf-8")
        (poly_work / "dist" / "out.js").write_text("y\n", encoding="utf-8")
        ts_file = poly_work / "app.ts"
        go_file = poly_work / "main.go"
        ts_file.write_text("export const a = 1;\n", encoding="utf-8")
        go_file.write_text("package main\n", encoding="utf-8")

        state = hook_session.scan_workspace_state(str(poly_work))
        assert set(state) == {"app.ts", "main.go"}

        sid = "poly_session_dedup"
        vitest_event = {
            "conversationId": sid,
            "cwd": str(poly_work),
            "tool_name": "Bash",
            "tool_input": {"command": "vitest run app.ts"},
        }
        assert evaluate_hook_stdin(vitest_event, agent="claude") == {}
        assert (
            evaluate_hook_stdin(vitest_event, agent="claude")["hookSpecificOutput"][
                "permissionDecision"
            ]
            == "deny"
        )

        ts_file.write_text("export const a = 2;\n", encoding="utf-8")
        os.utime(ts_file, ns=(ts_file.stat().st_atime_ns, ts_file.stat().st_mtime_ns + 1_000_000))
        assert evaluate_hook_stdin(vitest_event, agent="claude") == {}

        assert (
            evaluate_hook_stdin(vitest_event, agent="claude")["hookSpecificOutput"][
                "permissionDecision"
            ]
            == "deny"
        )
        edit_event = {
            "conversationId": sid,
            "tool_name": "Edit",
            "tool_input": {"file_path": str(ts_file)},
        }
        assert evaluate_hook_stdin(edit_event, agent="claude") == {}
        assert evaluate_hook_stdin(vitest_event, agent="claude") == {}

    def test_venv_hook_command_preserves_symlink_and_runs_isolated(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        symlink_dir = tmp_path / "fake_venv" / "bin"
        symlink_dir.mkdir(parents=True)
        fake_py = symlink_dir / "python"
        fake_py.symlink_to(sys.executable)
        monkeypatch.setattr(sys, "executable", str(fake_py))
        assert build_hook_command("hook --agent claude", portable=False).startswith(
            f"{shlex.quote(str(fake_py))} -m harness.cli.entrypoint"
        )
        assert build_hook_command(
            "hook --agent claude", python_bin=str(fake_py)
        ).startswith(f"{shlex.quote(str(fake_py))} -m harness.cli.entrypoint")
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
        init_project(proj, python_bin=str(venv_py))
        agy_cmd = json.loads(
            (proj / ".agents" / "hooks.json").read_text(encoding="utf-8")
        )["square"]["PreToolUse"][0]["hooks"][0]["command"]
        assert str(venv_py) in agy_cmd

        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env["PYTHONNOUSERSITE"] = "1"
        hook_proc = subprocess.run(
            shlex.split(agy_cmd),
            cwd=str(proj),
            input=json.dumps({
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": "cat README.md"},
                }
            }),
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )
        assert hook_proc.returncode == 0
        assert json.loads(hook_proc.stdout) == {"decision": "ask"}

    def test_layering_intra_package_submodule_root_script_src_and_test_ancestor(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        proj = tmp_path / "test" / "myproj"
        (proj / "db").mkdir(parents=True)
        (proj / "api").mkdir()
        (proj / "db" / "__init__.py").write_text('"""DB pkg."""\n', encoding="utf-8")
        (proj / "api" / "__init__.py").write_text('"""API pkg."""\n', encoding="utf-8")
        (proj / "api" / "routes.py").write_text('"""Routes."""\n\nVAL = 1\n', encoding="utf-8")
        (proj / "api" / "db.py").write_text(
            '"""API DB helper."""\n\nimport api.routes\n', encoding="utf-8"
        )
        assert main(["init", str(proj), "--layers", "db,api"]) == 0
        _ = capsys.readouterr()
        assert main(["check", str(proj)]) == 0
        _ = capsys.readouterr()

        (proj / "db" / "models.py").write_text(
            '"""Models."""\n\nfrom api import routes\n', encoding="utf-8"
        )
        assert main(["check", str(proj)]) == 1
        assert "[layering]" in capsys.readouterr().out
        (proj / "db" / "models.py").unlink()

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

        (proj / "bad_root.py").write_text(
            '"""Root script."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert main(["check", str(proj)]) == 1
        assert "[fail_fast_silent_swallowing]" in capsys.readouterr().out
        (proj / "bad_root.py").unlink()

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
        assert (
            hook_session.SESSION_DIR
            == Path.home() / ".cache" / "square" / "hook_sessions"
        )

        safe_sessions = tmp_path / "sessions"
        monkeypatch.setattr(hook_session, "SESSION_DIR", safe_sessions)
        safe_sessions.mkdir(mode=0o700)
        victim = tmp_path / "victim.json"
        victim.write_text("KEEP_ME", encoding="utf-8")
        (safe_sessions / "sym_sess.json").symlink_to(victim)
        with pytest.raises(AtomicIOError):
            hook_session.save_session_history("sym_sess", ["pytest tests/a.py"])
        assert victim.read_text(encoding="utf-8") == "KEEP_ME"

        sym_dir = tmp_path / "sym_sessions"
        sym_dir.symlink_to(tmp_path)
        monkeypatch.setattr(hook_session, "SESSION_DIR", sym_dir)
        assert hook_session.load_session_history("any") == []
        with pytest.raises(AtomicIOError):
            hook_session.save_session_history("any", ["pytest tests/a.py"])

        private_sessions = tmp_path / "private_sessions"
        monkeypatch.setattr(hook_session, "SESSION_DIR", private_sessions)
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

        assert (
            evaluate_hook_stdin(ev1, agent="claude")["hookSpecificOutput"][
                "permissionDecision"
            ]
            == "deny"
        )

        file_b.unlink()
        assert evaluate_hook_stdin(ev1, agent="claude") == {}
