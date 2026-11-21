"""Unit tests for Square project bootstrapper, check_runner, hook_session, and stdin hooks."""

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

from harness.cases.registry import CaseRegistry
from harness.cli import hook_session
from harness.cli.bootstrap import (
    SQUARE_MARKER_END,
    SQUARE_MARKER_START,
    build_hook_command,
    detect_top_level_packages,
    init_project,
)
from harness.cli.check_runner import run_baseline, run_check
from harness.cli.entrypoint import main
from harness.cli.hooks import ClaudeCodeHookAdapter, evaluate_hook_stdin, parse_hook_stdin
from harness.config.loader import discover_config_file, load_config
from harness.config.schema import CaseConfig
from harness.foundation.exceptions import (
    ArchitectureViolationError,
    AtomicIOError,
    ConfigurationError,
)
from harness.foundation.types import AntiPatternCase, BadMotivationType


class TestBootstrapInitProject:
    """Verify init_project, hook command modes, worktrees, and src/ package detection."""

    def test_init_empty_directory_creates_defaults_and_new_schema(
        self, tmp_path: Path
    ) -> None:
        summary = init_project(tmp_path)

        assert summary["project_name"] == tmp_path.name
        assert summary["detected_packages"] == []
        assert summary["allowed_layers"] == []
        assert summary["baseline_entries"] is None
        assert ".git/hooks/pre-commit" not in summary["files"]
        assert not (tmp_path / ".git").exists()

        config = load_config(tmp_path / ".harness.json")
        assert config.project_name == tmp_path.name
        assert config.rules.allowed_layers == ()
        assert config.rules.atomic_io_allowed_paths == ()
        assert config.rules.subprocess_allowed_paths == ()
        assert config.rules.exclude_paths == ()
        assert config.rules.baseline_path == ".harness-baseline.json"
        assert config.rules.ratchet_ceiling is None
        assert config.cases.registry_path == ".harness/cases.jsonl"
        assert config.review.enable_repo_analysis is True
        assert config.review.llm_provider is None

        raw_cfg = json.loads((tmp_path / ".harness.json").read_text(encoding="utf-8"))
        assert "sensitivity" not in raw_cfg["gates"]
        assert "auto_sync" not in raw_cfg["cases"]
        assert len(raw_cfg["review"]) == 11

        expected_python = shlex.quote(os.path.abspath(sys.executable))
        expected_agy = build_hook_command("hook --agent antigravity")
        expected_claude = build_hook_command("hook --agent claude")
        expected_pre = build_hook_command("check .", portable=False)
        assert expected_agy == "square hook --agent antigravity"
        assert expected_claude == "square hook --agent claude"
        assert expected_pre.startswith(expected_python)

        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            content = (tmp_path / doc_name).read_text(encoding="utf-8")
            assert SQUARE_MARKER_START in content
            assert SQUARE_MARKER_END in content
            assert "square check ." in content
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
        assert (
            agy_hooks["square"]["PreToolUse"][0]["hooks"][0]["command"] == expected_agy
        )

        claude_settings = json.loads(
            (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8")
        )
        pre_hooks = claude_settings["hooks"]["PreToolUse"]
        assert pre_hooks[0]["matcher"] == "Bash"
        assert pre_hooks[0]["hooks"][0]["command"] == expected_claude

    def test_init_detects_root_and_src_packages_with_expanded_exclusions(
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
            "venv",
            "node_modules",
            "dist",
            "build",
            ".tox",
            ".nox",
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

        src_proj = tmp_path / "src_layout"
        for pkg in ("alpha", "zeta"):
            d = src_proj / "src" / pkg
            d.mkdir(parents=True)
            (d / "__init__.py").write_text("", encoding="utf-8")
        (src_proj / "src" / "dist").mkdir()
        (src_proj / "src" / "dist" / "__init__.py").write_text("", encoding="utf-8")
        assert detect_top_level_packages(src_proj) == ["alpha", "zeta"]

    def test_init_with_git_and_worktree_installs_pre_commit(
        self, tmp_path: Path
    ) -> None:
        repo = tmp_path / "std_repo"
        (repo / ".git").mkdir(parents=True)

        first = init_project(repo)
        assert first["files"][".git/hooks/pre-commit"] == "created"

        hook_path = repo / ".git" / "hooks" / "pre-commit"
        assert hook_path.is_file()
        assert stat.S_IMODE(hook_path.stat().st_mode) == 0o755
        hook_text = hook_path.read_text(encoding="utf-8")
        assert "# square-managed" in hook_text
        assert build_hook_command("check .", portable=False) in hook_text

        assert init_project(repo)["files"][".git/hooks/pre-commit"] == "unchanged"

        custom_script = "#!/bin/sh\necho custom-hook\n"
        hook_path.write_text(custom_script, encoding="utf-8")
        assert (
            init_project(repo, force=False)["files"][".git/hooks/pre-commit"]
            == "skipped"
        )
        assert hook_path.read_text(encoding="utf-8") == custom_script
        assert (
            init_project(repo, force=True)["files"][".git/hooks/pre-commit"]
            == "updated"
        )
        assert "# square-managed" in hook_path.read_text(encoding="utf-8")

        main_git = tmp_path / "main_repo" / ".git"
        wt_git = main_git / "worktrees" / "feat_a"
        wt_git.mkdir(parents=True)
        (wt_git / "commondir").write_text("../..\n", encoding="utf-8")
        wt_dir = tmp_path / "wt_feat_a"
        wt_dir.mkdir()
        (wt_dir / ".git").write_text(f"gitdir: {wt_git}\n", encoding="utf-8")

        wt_res = init_project(wt_dir)
        wt_hook = main_git / "hooks" / "pre-commit"
        assert wt_hook.is_file()
        assert wt_res["files"][str(wt_hook)] == "created"
        assert stat.S_IMODE(wt_hook.stat().st_mode) == 0o755

        sub_git = tmp_path / "main_repo" / ".git" / "modules" / "sub_a"
        sub_git.mkdir(parents=True)
        sub_dir = tmp_path / "sub_a"
        sub_dir.mkdir()
        (sub_dir / ".git").write_text(
            f"gitdir: {os.path.relpath(sub_git, sub_dir)}\n", encoding="utf-8"
        )
        sub_res = init_project(sub_dir)
        sub_hook = sub_git / "hooks" / "pre-commit"
        assert sub_hook.is_file()
        assert sub_res["files"][str(sub_hook)] == "created"

    def test_init_idempotent_preserves_user_content_and_upgrades_hooks(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "AGENTS.md").write_text(
            "# Team Agents\n\nKeep this header.\n", encoding="utf-8"
        )
        (tmp_path / "CLAUDE.md").write_text(
            f"# User Intro\n\n{SQUARE_MARKER_START}\nstale\n{SQUARE_MARKER_END}\n\n# Footer\n",
            encoding="utf-8",
        )
        (tmp_path / ".agents").mkdir()
        (tmp_path / ".agents" / "hooks.json").write_text(
            json.dumps({"lint": {"PostToolUse": []}}), encoding="utf-8"
        )
        (tmp_path / ".claude").mkdir()
        (tmp_path / ".claude" / "settings.json").write_text(
            json.dumps({
                "permissions": {"allow": ["Read"]},
                "hooks": {
                    "PostToolUse": [
                        {"matcher": "Edit", "hooks": [{"type": "command", "command": "ruff format"}]}
                    ],
                    "PreToolUse": [
                        {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo custom"}]},
                        {
                            "matcher": "Bash",
                            "hooks": [{"type": "command", "command": "echo 'harness.cli.entrypoint hook --agent claude'"}],
                        },
                        {
                            "matcher": "Bash",
                            "hooks": [{"type": "command", "command": "python3 -m harness.cli.entrypoint hook --agent claude"}],
                        },
                    ],
                },
            }),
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

        claude_data = json.loads(
            (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8")
        )
        assert claude_data["permissions"] == {"allow": ["Read"]}
        assert len(claude_data["hooks"]["PreToolUse"]) == 3
        assert (
            claude_data["hooks"]["PreToolUse"][1]["hooks"][0]["command"]
            == "echo 'harness.cli.entrypoint hook --agent claude'"
        )
        assert (
            claude_data["hooks"]["PreToolUse"][2]["hooks"][0]["command"]
            == "square hook --agent claude"
        )

        second = init_project(tmp_path, force=False)
        assert second["files"][".harness.json"] == "skipped"
        assert second["files"]["AGENTS.md"] == "unchanged"
        assert second["files"]["CLAUDE.md"] == "unchanged"
        assert second["files"][".agents/hooks.json"] == "unchanged"
        assert second["files"][".claude/settings.json"] == "unchanged"

        forced = init_project(tmp_path, force=True)
        assert forced["files"][".harness.json"] == "updated"
        assert (
            json.loads((tmp_path / ".harness.json").read_text(encoding="utf-8"))[
                "project_name"
            ]
            == tmp_path.name
        )

    def test_init_markdown_marker_boundaries_and_corruption(
        self, tmp_path: Path
    ) -> None:
        safe_doc = (
            f"# Guide\n仅在 `{SQUARE_MARKER_START} ... {SQUARE_MARKER_END}` 内托管。\n\n"
            f"```markdown\n{SQUARE_MARKER_START}\ndemo\n{SQUARE_MARKER_END}\n```\n"
        )
        (tmp_path / "AGENTS.md").write_text(safe_doc, encoding="utf-8")
        assert init_project(tmp_path)["files"]["AGENTS.md"] == "updated"
        assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8").startswith(safe_doc)
        assert init_project(tmp_path)["files"]["AGENTS.md"] == "unchanged"

        bad_payloads = (
            f"# Intro\n{SQUARE_MARKER_END}\n",
            f"# Intro\n{SQUARE_MARKER_START}\n\n## User Custom\n",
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

    def test_init_with_baseline_and_python_bin_options(self, tmp_path: Path) -> None:
        proj = tmp_path / "legacy_proj"
        proj.mkdir()
        (proj / "app.py").write_text(
            '"""App."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )

        res1 = init_project(proj, create_baseline=True, python_bin="python3")
        assert res1["baseline_entries"] == 1
        assert res1["files"][".harness-baseline.json"] == "created"
        agy_cmd = json.loads(
            (proj / ".agents" / "hooks.json").read_text(encoding="utf-8")
        )["square"]["PreToolUse"][0]["hooks"][0]["command"]
        assert agy_cmd == "python3 -m harness.cli.entrypoint hook --agent antigravity"

        res2 = init_project(proj, force=False, create_baseline=True)
        assert res2["files"][".harness-baseline.json"] == "skipped"
        assert res2["baseline_entries"] == 1

        cfg = json.loads((proj / ".harness.json").read_text(encoding="utf-8"))
        cfg["rules"]["ratchet_ceiling"] = 0
        (proj / ".harness.json").write_text(json.dumps(cfg), encoding="utf-8")
        (proj / ".harness-baseline.json").unlink()
        with pytest.raises(ArchitectureViolationError):
            init_project(proj, force=False, create_baseline=True)

        with pytest.raises(ConfigurationError):
            build_hook_command("hook --agent claude", python_bin="   ")

    def test_cli_init_json_and_text_and_missing_dir(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["init", str(tmp_path), "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["project_name"] == tmp_path.name
        assert payload["files"][".harness.json"] == "created"

        assert main(["init", str(tmp_path)]) == 0
        assert "Initialized Square" in capsys.readouterr().out
        assert main(["init", str(tmp_path / "does_not_exist")]) == 2


class TestCheckRunnerAndRatchetLifecycle:
    """Verify run_check, run_baseline, single-file checks, 0-file warnings, and 4-state ratchet."""

    def test_check_runner_missing_path_zero_py_files_and_single_file(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert run_check(tmp_path / "missing") == 2
        assert "does not exist" in capsys.readouterr().err

        assert run_check(tmp_path, config_path=tmp_path / "no_cfg.json") == 2
        _ = capsys.readouterr()

        assert (
            run_check(tmp_path, baseline_path=tmp_path / "b.json", no_baseline=True)
            == 2
        )
        _ = capsys.readouterr()

        assert run_check(tmp_path, baseline_path=tmp_path / "absent.json") == 2
        _ = capsys.readouterr()

        js_repo = tmp_path / "js_repo"
        js_repo.mkdir()
        (js_repo / "index.ts").write_text("export const x = 1;\n", encoding="utf-8")
        assert run_check(js_repo) == 0
        assert "[WARN] No Python (.py) files found" in capsys.readouterr().out

        bad_py = tmp_path / "single_bad.py"
        bad_py.write_text(
            '"""Bad."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_check(bad_py) == 1
        assert "fail_fast_silent_swallowing" in capsys.readouterr().out

        good_py = tmp_path / "single_good.py"
        good_py.write_text('"""Clean module."""\n\nVALUE = 1\n', encoding="utf-8")
        assert run_check(good_py) == 0
        assert "[PASS]" in capsys.readouterr().out

    def test_ratchet_baseline_four_state_lifecycle(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        proj = tmp_path / "ratchet_proj"
        proj.mkdir()
        init_project(proj)

        file_a = proj / "a.py"
        file_b = proj / "b.py"
        file_a.write_text(
            '"""Module A."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        file_b.write_text(
            '"""Module B."""\n\nclass C:\n    def f(self) -> int:\n        return getattr(self, "_x", 1)\n',
            encoding="utf-8",
        )

        # 1. Create baseline
        assert run_baseline(proj) == 0
        assert "entry_ceiling=2" in capsys.readouterr().out
        assert run_baseline(proj, check_only=True) == 0
        _ = capsys.readouterr()

        # Shift line numbers -> fingerprint remains valid
        file_a.write_text(
            '"""Module A."""\n\n\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_check(proj) == 0
        assert "[PASS]" in capsys.readouterr().out
        assert run_check(proj, no_baseline=True) == 1
        _ = capsys.readouterr()

        # New violation -> regression blocked
        file_c = proj / "c.py"
        file_c.write_text(
            '"""Module C."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_check(proj) == 1
        assert "新增违规" in capsys.readouterr().out
        file_c.unlink()

        # 2. Fix one violation -> prompts tightening and returns 1; then update baseline
        file_b.write_text('"""Module B."""\n\nVALUE = 1\n', encoding="utf-8")
        assert run_check(proj) == 1
        reduce_out = capsys.readouterr().out
        assert "Hint: Violations decreased" in reduce_out

        assert run_check(proj, update_baseline=True) == 0
        assert "entry_ceiling=1" in capsys.readouterr().out
        assert run_check(proj) == 0
        _ = capsys.readouterr()

        # 3. Fix remaining violation and lock ratchet_ceiling=0
        file_a.write_text('"""Module A."""\n\nVALUE = 2\n', encoding="utf-8")
        assert run_check(proj, update_baseline=True) == 0
        assert "entry_ceiling=0" in capsys.readouterr().out

        cfg_data = json.loads((proj / ".harness.json").read_text(encoding="utf-8"))
        cfg_data["rules"]["ratchet_ceiling"] = 0
        (proj / ".harness.json").write_text(json.dumps(cfg_data), encoding="utf-8")

        # 4. Re-entry with violation -> rejected by ratchet_ceiling=0
        file_a.write_text(
            '"""Module A."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_check(proj, update_baseline=True) == 1
        assert "exceed rules.ratchet_ceiling (0)" in capsys.readouterr().out
        assert run_baseline(proj) == 1
        _ = capsys.readouterr()

        # Corrupted baseline JSON -> exit 2
        (proj / ".harness-baseline.json").write_text("{bad", encoding="utf-8")
        assert run_check(proj) == 2
        _ = capsys.readouterr()
        assert run_baseline(proj, check_only=True) == 2
        _ = capsys.readouterr()

    def test_subdir_baseline_scoping_partial_write_guard_and_tamper_rejection(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        proj = tmp_path / "multi_sub_proj"
        (proj / "sub_a").mkdir(parents=True)
        (proj / "sub_b").mkdir(parents=True)
        init_project(proj)

        (proj / "sub_a" / "a.py").write_text(
            '"""Sub A."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        (proj / "sub_b" / "b.py").write_text(
            '"""Sub B."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_baseline(proj) == 0
        assert "entry_ceiling=2" in capsys.readouterr().out

        # Subdir check scopes repo baseline to sub_a/ without false-reporting sub_b/
        assert run_check(proj / "sub_a") == 0
        assert "[PASS]" in capsys.readouterr().out

        # Partial update targeting repo baseline fails fast with exit 2 and leaves baseline intact
        assert run_check(proj / "sub_a", update_baseline=True) == 2
        assert "Cannot overwrite repository baseline" in capsys.readouterr().err
        assert run_baseline(proj / "sub_a") == 2
        _ = capsys.readouterr()
        persisted = json.loads((proj / ".harness-baseline.json").read_text(encoding="utf-8"))
        assert persisted["entry_ceiling"] == 2

        # Explicit independent baseline path for subdir is permitted
        indep_base = tmp_path / "sub_a_only.json"
        assert run_check(proj / "sub_a", baseline_path=indep_base, update_baseline=True) == 0
        assert indep_base.is_file()
        _ = capsys.readouterr()

        # Fixing violation in sub_a triggers tightening hint on subdir check
        (proj / "sub_a" / "a.py").write_text('"""Sub A."""\n\nVAL = 1\n', encoding="utf-8")
        assert run_check(proj / "sub_a") == 1
        assert "Hint: Violations decreased" in capsys.readouterr().out

        # Tampered entry_ceiling=0 with non-empty entries blocked by ratchet_ceiling=0
        persisted["entry_ceiling"] = 0
        (proj / ".harness-baseline.json").write_text(json.dumps(persisted), encoding="utf-8")
        cfg_data = json.loads((proj / ".harness.json").read_text(encoding="utf-8"))
        cfg_data["rules"]["ratchet_ceiling"] = 0
        (proj / ".harness.json").write_text(json.dumps(cfg_data), encoding="utf-8")
        assert run_check(proj / "sub_b" / "b.py") == 1
        assert "exceed rules.ratchet_ceiling (0)" in capsys.readouterr().out
        assert run_check(proj) == 1
        _ = capsys.readouterr()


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
            '"""Database models."""\n\nimport api.routes\n', encoding="utf-8"
        )
        (tmp_path / "api" / "routes.py").write_text(
            '"""API routes."""\n\nimport db.models\n', encoding="utf-8"
        )

        assert main(["init", str(tmp_path), "--layers", "db,api"]) == 0
        _ = capsys.readouterr()
        assert load_config(tmp_path / ".harness.json").rules.allowed_layers == ("db", "api")

        assert main(["check", str(tmp_path)]) == 1
        fail_out = capsys.readouterr().out
        assert "[layering]" in fail_out
        assert "Reverse layer import" in fail_out
        assert "[import_cycles]" in fail_out

        (tmp_path / "db" / "models.py").write_text(
            '"""Database models."""\n\nVALUE = 1\n', encoding="utf-8"
        )
        assert main(["check", str(tmp_path)]) == 0
        assert "0 architecture violations" in capsys.readouterr().out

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
        assert proc.stderr == ""


class TestHookStdinCLI:
    """Verify evaluate_hook_stdin, hook_session polyglot tracking, and case hint injection."""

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
        assert json.loads(capsys.readouterr().out) == {"decision": "allow"}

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
        assert main(["hook", "--agent", "antigravity"]) == 0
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
        assert main(["hook", "--agent", "antigravity"]) == 0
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
            ("", "antigravity", {"decision": "allow"}),
            ("{bad json", "claude", {}),
            ("   \n", "auto", {"allow": True, "action": "proceed"}),
        ):
            monkeypatch.setattr("sys.stdin", io.StringIO(raw))
            assert main(["hook", "--agent", agent]) == 0
            assert json.loads(capsys.readouterr().out) == expected_dict

    def test_hook_case_hint_injection_and_corrupt_registry_resilience(
        self, tmp_path: Path
    ) -> None:
        payload = {
            "cwd": str(tmp_path),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "md5sum state.py"},
            },
        }
        case_cfg = CaseConfig()

        no_file_out = evaluate_hook_stdin(
            payload, agent="antigravity", case_config=case_cfg
        )
        assert no_file_out["decision"] == "deny"
        assert "历史案例参考" not in no_file_out["reason"]

        cases_file = tmp_path / case_cfg.registry_path
        registry = CaseRegistry(cases_file)
        registry.add_case(
            AntiPatternCase(
                case_id="case_hash_01",
                motivation=BadMotivationType.DEFENSIVE_ANXIETY,
                title="盲目执行文件哈希校验",
                bad_code_or_behavior="md5sum foo.py",
                guided_code_or_rule="直接运行最小单点验证命令",
                fatal_cause_analysis="用重复哈希核对伪装严谨",
            )
        )
        hinted_out = evaluate_hook_stdin(
            payload, agent="antigravity", case_config=case_cfg
        )
        assert hinted_out["decision"] == "deny"
        assert "历史案例参考：" in hinted_out["reason"]
        assert "case_hash_01" in hinted_out["reason"]

        # Running hook from nested subdir resolves repo-root .harness/cases.jsonl
        (tmp_path / ".git").mkdir()
        sub_pkg = tmp_path / "pkg" / "nested"
        sub_pkg.mkdir(parents=True)
        sub_payload = {
            "cwd": str(sub_pkg),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "md5sum state.py"},
            },
        }
        sub_out = evaluate_hook_stdin(
            sub_payload, agent="antigravity", case_config=case_cfg
        )
        assert sub_out["decision"] == "deny"
        assert "case_hash_01" in sub_out["reason"]

        cases_file.write_text("{corrupt jsonl\n", encoding="utf-8")
        warn_out = evaluate_hook_stdin(
            payload, agent="antigravity", case_config=case_cfg
        )
        assert warn_out["decision"] == "deny"
        assert "CaseRegistry warning:" in warn_out["reason"]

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
        assert json.loads(capsys.readouterr().out) == {"decision": "allow"}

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
        assert evaluate_hook_stdin(vitest_event, agent="claude")["decision"] == "block"

        ts_file.write_text("export const a = 2;\n", encoding="utf-8")
        os.utime(ts_file, ns=(ts_file.stat().st_atime_ns, ts_file.stat().st_mtime_ns + 1_000_000))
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

        env = {**os.environ, "PYTHONNOUSERSITE": "1"}
        hook_proc = subprocess.run(
            shlex.split(agy_cmd),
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
        assert json.loads(hook_proc.stdout) == {"decision": "allow"}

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

        assert evaluate_hook_stdin(ev1, agent="claude")["decision"] == "block"

        file_b.unlink()
        assert evaluate_hook_stdin(ev1, agent="claude") == {}
