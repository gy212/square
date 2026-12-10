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

from harness.cli import hook_session
from harness.cli.bootstrap import (
    SQUARE_MARKER_END,
    SQUARE_MARKER_START,
    build_hook_command,
    detect_top_level_packages,
    init_project,
)
from harness.cli.entrypoint import main
from harness.cli.hooks import ClaudeCodeHookAdapter, evaluate_hook_stdin, parse_hook_stdin
from harness.config.loader import discover_config_file, load_config
from harness.foundation.exceptions import (
    ArchitectureViolationError,
    AtomicIOError,
    ConfigurationError,
)


class TestBootstrapInitProject:
    """Verify init_project, hook command modes, worktrees, and src/ package detection."""

    def test_init_empty_directory_creates_defaults_and_new_schema(self, tmp_path: Path) -> None:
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
        assert len(raw_cfg["review"]) == 12
        assert raw_cfg["review"]["max_diff_chars"] == 32000

        expected_python = shlex.quote(os.path.abspath(sys.executable))
        expected_agy = build_hook_command("hook --agent antigravity")
        expected_claude = build_hook_command("hook --agent claude")
        expected_pre = build_hook_command("check .", portable=False)
        assert expected_agy == "square hook --agent antigravity"
        assert expected_claude == "square hook --agent claude"
        assert expected_pre.startswith(expected_python)

        agents_doc = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
        claude_doc = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
        for doc_text in (agents_doc, claude_doc):
            assert SQUARE_MARKER_START in doc_text and SQUARE_MARKER_END in doc_text
        for token in (
            "square check .", "R-COHESION", "R-SSOT", "R-SECURITY", "R-RELIABILITY",
            "R-WORKFLOW", "<= 35", "防过度工程", "连续 2 轮", "宽泛 `except` 静默吞异常",
            "`feat`", "`fix`", "`refactor`", "`perf`", "`docs`", "`test`", "`chore`",
        ):
            assert token in agents_doc
        assert "except: pass" not in agents_doc
        assert "Square Constraint Engineering Rules" not in agents_doc
        assert "## 1. 架构变更与清理" not in agents_doc
        assert "AGENTS.md" in claude_doc and "SSOT" in claude_doc
        assert "square check ." not in claude_doc and len(claude_doc) < len(agents_doc)

        repo_root = Path(__file__).resolve().parents[2]
        sync_dir = tmp_path / "repo_sync"
        (sync_dir / "specs").mkdir(parents=True)
        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            shutil.copy2(repo_root / doc_name, sync_dir / doc_name)
        shutil.copy2(
            repo_root / "specs" / "engineering_contract.md",
            sync_dir / "specs" / "engineering_contract.md",
        )
        sync_res = init_project(sync_dir)
        assert sync_res["files"]["AGENTS.md"] == "unchanged"
        assert sync_res["files"]["CLAUDE.md"] == "unchanged"
        sync_agents = (sync_dir / "AGENTS.md").read_text(encoding="utf-8")
        assert "Square 约束工程门禁入口" in sync_agents and "R-WORKFLOW" in sync_agents
        assert "R-COHESION" not in sync_agents and "R-TEST" not in sync_agents

        agy_hooks = json.loads((tmp_path / ".agents" / "hooks.json").read_text(encoding="utf-8"))
        assert agy_hooks["square"]["PreToolUse"][0]["matcher"] == "run_command"
        assert agy_hooks["square"]["PreToolUse"][0]["hooks"][0]["command"] == expected_agy

        claude_settings = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
        pre_hooks = claude_settings["hooks"]["PreToolUse"]
        assert pre_hooks[0]["matcher"] == "Bash"
        assert pre_hooks[0]["hooks"][0]["command"] == expected_claude

    def test_init_full_specs_pointer_lifecycle_and_negative_boundaries(self, tmp_path: Path) -> None:
        spec_repo = tmp_path / "full_specs_repo"
        contract_file = spec_repo / "specs" / "engineering_contract.md"
        contract_file.parent.mkdir(parents=True)
        contract_file.write_text("# Contract\n", encoding="utf-8")

        created = init_project(spec_repo)
        assert created["files"]["AGENTS.md"] == "created"
        ptr_doc = (spec_repo / "AGENTS.md").read_text(encoding="utf-8")
        for token in (
            SQUARE_MARKER_START, SQUARE_MARKER_END, "Square 约束工程门禁入口",
            "specs/engineering_contract.md", "specs/communication_contract.md",
            "square check .", "R-WORKFLOW", "<= 35",
            "`feat`", "`fix`", "`refactor`", "`perf`", "`docs`", "`test`", "`chore`",
        ):
            assert token in ptr_doc
        for omitted in ("R-COHESION", "R-TEST", "R-SECURITY", "R-RELIABILITY"):
            assert omitted not in ptr_doc
        assert init_project(spec_repo)["files"]["AGENTS.md"] == "unchanged"

        contract_file.unlink()
        switched_full = init_project(spec_repo)
        assert switched_full["files"]["AGENTS.md"] == "updated"
        full_doc = (spec_repo / "AGENTS.md").read_text(encoding="utf-8")
        assert "R-COHESION" in full_doc and "R-SECURITY" in full_doc and "R-RELIABILITY" in full_doc
        assert "Square 约束工程门禁入口" not in full_doc
        assert init_project(spec_repo)["files"]["AGENTS.md"] == "unchanged"

        contract_file.write_text("# Contract Restored\n", encoding="utf-8")
        switched_back = init_project(spec_repo)
        assert switched_back["files"]["AGENTS.md"] == "updated"
        assert (spec_repo / "AGENTS.md").read_text(encoding="utf-8") == ptr_doc
        assert init_project(spec_repo)["files"]["AGENTS.md"] == "unchanged"

        # Negative boundaries: directory named engineering_contract.md or missing engineering_contract.md
        dir_repo = tmp_path / "specs_dir_boundary"
        (dir_repo / "specs" / "engineering_contract.md").mkdir(parents=True)
        init_project(dir_repo)
        assert "R-COHESION" in (dir_repo / "AGENTS.md").read_text(encoding="utf-8")

        partial_repo = tmp_path / "specs_partial_boundary"
        (partial_repo / "specs").mkdir(parents=True)
        (partial_repo / "specs" / "communication_contract.md").write_text("# Comm\n", encoding="utf-8")
        init_project(partial_repo)
        assert "R-COHESION" in (partial_repo / "AGENTS.md").read_text(encoding="utf-8")

    def test_init_detects_root_and_src_packages_with_expanded_exclusions(self, tmp_path: Path) -> None:
        for pkg in ("core_api", "billing"):
            pkg_dir = tmp_path / pkg
            pkg_dir.mkdir()
            (pkg_dir / "__init__.py").write_text("", encoding="utf-8")

        for ignored in (
            "tests", "docs", ".git", ".venv", "venv", "node_modules", "dist",
            "build", ".tox", ".nox", ".agents", ".claude", "__pycache__",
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

    def test_init_with_git_and_worktree_installs_pre_commit(self, tmp_path: Path) -> None:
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
        assert init_project(repo, force=False)["files"][".git/hooks/pre-commit"] == "skipped"
        assert hook_path.read_text(encoding="utf-8") == custom_script
        assert init_project(repo, force=True)["files"][".git/hooks/pre-commit"] == "updated"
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
        (sub_dir / ".git").write_text(f"gitdir: {os.path.relpath(sub_git, sub_dir)}\n", encoding="utf-8")
        sub_res = init_project(sub_dir)
        sub_hook = sub_git / "hooks" / "pre-commit"
        assert sub_hook.is_file()
        assert sub_res["files"][str(sub_hook)] == "created"

    def test_init_idempotent_preserves_user_content_and_upgrades_hooks(self, tmp_path: Path) -> None:
        (tmp_path / "AGENTS.md").write_text("# Team Agents\n\nKeep this header.\n", encoding="utf-8")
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

        updated_agents = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
        assert updated_agents.startswith("# Team Agents\n\nKeep this header.\n")
        assert "R-COHESION" in updated_agents
        updated_claude = (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
        assert "# User Intro" in updated_claude and "# Footer" in updated_claude
        assert "stale" not in updated_claude and "square check ." not in updated_claude
        assert "AGENTS.md" in updated_claude

        claude_data = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
        assert claude_data["permissions"] == {"allow": ["Read"]}
        assert len(claude_data["hooks"]["PreToolUse"]) == 3
        assert claude_data["hooks"]["PreToolUse"][1]["hooks"][0]["command"] == "echo 'harness.cli.entrypoint hook --agent claude'"
        assert claude_data["hooks"]["PreToolUse"][2]["hooks"][0]["command"] == "square hook --agent claude"

        second = init_project(tmp_path, force=False)
        assert second["files"] == {
            ".harness.json": "skipped", "AGENTS.md": "unchanged", "CLAUDE.md": "unchanged",
            ".agents/hooks.json": "unchanged", ".claude/settings.json": "unchanged",
        }

        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            (tmp_path / doc_name).unlink()
        recreated = init_project(tmp_path, force=False)
        assert recreated["files"]["AGENTS.md"] == recreated["files"]["CLAUDE.md"] == "created"
        reentered = init_project(tmp_path, force=False)
        assert reentered["files"]["AGENTS.md"] == reentered["files"]["CLAUDE.md"] == "unchanged"

        forced = init_project(tmp_path, force=True)
        assert forced["files"][".harness.json"] == "updated"
        assert json.loads((tmp_path / ".harness.json").read_text(encoding="utf-8"))["project_name"] == tmp_path.name

    def test_init_markdown_marker_boundaries_and_corruption(self, tmp_path: Path) -> None:
        safe_doc = (
            f"# Guide\n仅在 `{SQUARE_MARKER_START} ... {SQUARE_MARKER_END}` 内托管。\n"
            f"双反引号含单反引号：`` `{SQUARE_MARKER_START}` `` 与 `` `{SQUARE_MARKER_END}` ``。\n\n"
            f"```markdown\n{SQUARE_MARKER_START}\ndemo\n{SQUARE_MARKER_END}\n```\n"
            f"~~~markdown\n{SQUARE_MARKER_START}\ntilde\n{SQUARE_MARKER_END}\n~~~\n"
        )
        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            (tmp_path / doc_name).write_text(safe_doc, encoding="utf-8")
        first = init_project(tmp_path)
        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            assert first["files"][doc_name] == "updated"
            assert (tmp_path / doc_name).read_text(encoding="utf-8").startswith(safe_doc)
        second = init_project(tmp_path)
        assert second["files"]["AGENTS.md"] == second["files"]["CLAUDE.md"] == "unchanged"

        bad_payloads = (
            f"# Intro\n{SQUARE_MARKER_END}\n",
            f"# Intro\n{SQUARE_MARKER_START}\n\n## User Custom\n",
            f"{SQUARE_MARKER_END}\nmid\n{SQUARE_MARKER_START}\n",
            f"{SQUARE_MARKER_START}\na\n{SQUARE_MARKER_END}\n{SQUARE_MARKER_START}\nb\n{SQUARE_MARKER_END}\n",
            f"## Header {SQUARE_MARKER_START}\n{SQUARE_MARKER_END}\n",
            f"``a`b`` {SQUARE_MARKER_START} ``c`d``\n",
            f"\\` {SQUARE_MARKER_START} \\`\n",
        )
        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            for idx, raw in enumerate(bad_payloads):
                case_dir = tmp_path / f"bad_{doc_name}_{idx}"
                case_dir.mkdir()
                target = case_dir / doc_name
                target.write_text(raw, encoding="utf-8")
                with pytest.raises(ConfigurationError):
                    init_project(case_dir)
                assert target.read_text(encoding="utf-8") == raw

    def test_init_markdown_symlink_ssot_and_boundary_safety(self, tmp_path: Path) -> None:
        # Valid in-repo SSOT symlink: CLAUDE.md -> AGENTS.md stays unchanged and preserves full AGENTS.md
        ssot_repo = tmp_path / "ssot_symlink"
        ssot_repo.mkdir()
        (ssot_repo / "AGENTS.md").write_text("# Team SSOT\n", encoding="utf-8")
        (ssot_repo / "CLAUDE.md").symlink_to("AGENTS.md")
        r1 = init_project(ssot_repo)
        assert r1["files"]["AGENTS.md"] == "updated"
        assert r1["files"]["CLAUDE.md"] == "unchanged"
        assert (ssot_repo / "CLAUDE.md").is_symlink()
        agents_text = (ssot_repo / "AGENTS.md").read_text(encoding="utf-8")
        assert "R-COHESION" in agents_text and "square check ." in agents_text
        r2 = init_project(ssot_repo)
        assert r2["files"]["AGENTS.md"] == r2["files"]["CLAUDE.md"] == "unchanged"

        # Outside-repo, dangling, and reverse symlinks must fail fast without writing targets
        outside = tmp_path / "host_secret.md"
        outside.write_text("DO_NOT_TOUCH\n", encoding="utf-8")
        for doc_name in ("AGENTS.md", "CLAUDE.md"):
            esc_dir = tmp_path / f"escape_{doc_name}"
            esc_dir.mkdir()
            (esc_dir / doc_name).symlink_to(outside)
            with pytest.raises(ConfigurationError):
                init_project(esc_dir)
            assert outside.read_text(encoding="utf-8") == "DO_NOT_TOUCH\n"

            dang_dir = tmp_path / f"dangling_{doc_name}"
            dang_dir.mkdir()
            (dang_dir / doc_name).symlink_to("missing_target.md")
            with pytest.raises(ConfigurationError):
                init_project(dang_dir)

        rev_dir = tmp_path / "reverse_symlink"
        rev_dir.mkdir()
        (rev_dir / "CLAUDE.md").write_text("# Original Claude\n", encoding="utf-8")
        (rev_dir / "AGENTS.md").symlink_to("CLAUDE.md")
        with pytest.raises(ConfigurationError):
            init_project(rev_dir)
        assert (rev_dir / "CLAUDE.md").read_text(encoding="utf-8") == "# Original Claude\n"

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
        agy_cmd = json.loads((proj / ".agents" / "hooks.json").read_text(encoding="utf-8"))["square"]["PreToolUse"][0]["hooks"][0]["command"]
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

    def test_cli_init_json_and_text_and_missing_dir(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["init", str(tmp_path), "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["project_name"] == tmp_path.name
        assert payload["files"][".harness.json"] == "created"

        assert main(["init", str(tmp_path)]) == 0
        assert "Initialized Square" in capsys.readouterr().out
        assert main(["init", str(tmp_path / "does_not_exist")]) == 2


class TestExternalProjectCheckAndSelfDogfood:
    """Verify LayeringRule consumes allowed_layers on external repos and check . passes cleanly."""

    def test_external_project_reverse_layer_and_cycle_enforced_by_check(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        for pkg in ("db", "api"):
            pkg_dir = tmp_path / pkg
            pkg_dir.mkdir()
            (pkg_dir / "__init__.py").write_text('"""Package init."""\n', encoding="utf-8")

        (tmp_path / "db" / "models.py").write_text('"""Database models."""\n\nimport api.routes\n', encoding="utf-8")
        (tmp_path / "api" / "routes.py").write_text('"""API routes."""\n\nimport db.models\n', encoding="utf-8")

        assert main(["init", str(tmp_path), "--layers", "db,api"]) == 0
        _ = capsys.readouterr()
        assert load_config(tmp_path / ".harness.json").rules.allowed_layers == ("db", "api")

        assert main(["check", str(tmp_path)]) == 1
        fail_out = capsys.readouterr().out
        assert "[layering]" in fail_out
        assert "Reverse layer import" in fail_out
        assert "[import_cycles]" in fail_out

        (tmp_path / "db" / "models.py").write_text('"""Database models."""\n\nVALUE = 1\n', encoding="utf-8")
        assert main(["check", str(tmp_path)]) == 0
        assert "0 architecture violations" in capsys.readouterr().out

    def test_square_repo_entrypoint_check_passes_with_zero_warnings_on_stderr(self) -> None:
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

    def test_antigravity_hook_allow_and_deny_via_cli(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        allow_payload = {"toolCall": {"id": "toolu_01", "name": "run_command", "args": {"CommandLine": "cat README.md"}}}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(allow_payload)))
        assert main(["hook", "--agent", "antigravity"]) == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "ask"}

        unscoped_payload = {"toolCall": {"id": "toolu_02", "name": "run_command", "args": {"CommandLine": "pytest"}}}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(unscoped_payload)))
        assert main(["hook", "--agent", "auto"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["decision"] == "deny" and "该检查是否能改变当前具体决策" in out["reason"]

        hash_payload = {"toolCall": {"id": "toolu_03", "name": "run_command", "args": {"CommandLine": "md5sum harness/cli/hooks.py"}}}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(hash_payload)))
        assert main(["hook", "--agent", "antigravity"]) == 0
        hash_out = json.loads(capsys.readouterr().out)
        assert hash_out["decision"] == "deny" and "哈希值核对" in hash_out["reason"]

        non_shell_payload = {"toolCall": {"id": "toolu_04", "name": "view_file", "args": {"AbsolutePath": str(Path(__file__).resolve().parents[2] / "README.md")}}}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(non_shell_payload)))
        assert main(["hook", "--agent", "antigravity"]) == 0
        assert json.loads(capsys.readouterr().out) == {"decision": "ask"}

    def test_claude_hook_defers_allow_and_blocks_via_cli_and_adapter(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        allow_payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ruff format harness/"}}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(allow_payload)))
        assert main(["hook", "--agent", "claude"]) == 0
        assert json.loads(capsys.readouterr().out) == {}

        block_payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "pytest ."}}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(block_payload)))
        assert main(["hook", "--agent", "auto"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert "decision" not in out
        assert out["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "该检查是否能改变当前具体决策" in out["hookSpecificOutput"]["permissionDecisionReason"]

        adapter_decision = ClaudeCodeHookAdapter().on_tool_call(block_payload)
        assert adapter_decision["allow"] is False and adapter_decision["action"] == "intercept"

        read_tool_payload = {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "harness/cli/hooks.py"}}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(read_tool_payload)))
        assert main(["hook", "--agent", "claude"]) == 0
        assert json.loads(capsys.readouterr().out) == {}

    def test_codex_and_invalid_empty_stdin_handling(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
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
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / ".harness.json").write_text(json.dumps({"version": "1.0.0", "project_name": "outer"}), encoding="utf-8")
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
        vitest_event = {"conversationId": sid, "cwd": str(poly_work), "tool_name": "Bash", "tool_input": {"command": "vitest run app.ts"}}
        assert evaluate_hook_stdin(vitest_event, agent="claude") == {}
        assert evaluate_hook_stdin(vitest_event, agent="claude")["hookSpecificOutput"]["permissionDecision"] == "deny"

        ts_file.write_text("export const a = 2;\n", encoding="utf-8")
        os.utime(ts_file, ns=(ts_file.stat().st_atime_ns, ts_file.stat().st_mtime_ns + 1_000_000))
        assert evaluate_hook_stdin(vitest_event, agent="claude") == {}

        assert evaluate_hook_stdin(vitest_event, agent="claude")["hookSpecificOutput"]["permissionDecision"] == "deny"
        edit_event = {"conversationId": sid, "tool_name": "Edit", "tool_input": {"file_path": str(ts_file)}}
        assert evaluate_hook_stdin(edit_event, agent="claude") == {}
        assert evaluate_hook_stdin(vitest_event, agent="claude") == {}

    def test_venv_hook_command_preserves_symlink_and_runs_isolated(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        symlink_dir = tmp_path / "fake_venv" / "bin"
        symlink_dir.mkdir(parents=True)
        fake_py = symlink_dir / "python"
        fake_py.symlink_to(sys.executable)
        monkeypatch.setattr(sys, "executable", str(fake_py))
        assert build_hook_command("hook --agent claude", portable=False).startswith(f"{shlex.quote(str(fake_py))} -m harness.cli.entrypoint")
        assert build_hook_command("hook --agent claude", python_bin=str(fake_py)).startswith(f"{shlex.quote(str(fake_py))} -m harness.cli.entrypoint")
        monkeypatch.undo()

        repo_root = Path(__file__).resolve().parents[2]
        venv_dir = tmp_path / "real_venv"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv_dir)], check=True)
        venv_py = venv_dir / "bin" / "python"
        site_packages = next(venv_dir.glob("lib/python*/site-packages"))
        (site_packages / "square.pth").write_text(f"{repo_root}\n", encoding="utf-8")

        proj = tmp_path / "proj"
        proj.mkdir()
        init_project(proj, python_bin=str(venv_py))
        agy_cmd = json.loads((proj / ".agents" / "hooks.json").read_text(encoding="utf-8"))["square"]["PreToolUse"][0]["hooks"][0]["command"]
        assert str(venv_py) in agy_cmd

        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env["PYTHONNOUSERSITE"] = "1"
        hook_proc = subprocess.run(
            shlex.split(agy_cmd), cwd=str(proj),
            input=json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "cat README.md"}}}),
            text=True, capture_output=True, env=env, check=False,
        )
        assert hook_proc.returncode == 0
        assert json.loads(hook_proc.stdout) == {"decision": "ask"}

    def test_layering_intra_package_submodule_root_script_src_and_test_ancestor(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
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
        assert hook_session.SESSION_DIR == Path.home() / ".cache" / "square" / "hook_sessions"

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
        ev1 = {"conversationId": sid, "cwd": str(work), "tool_name": "Bash", "tool_input": {"command": "pytest a.py"}}
        assert evaluate_hook_stdin(ev1, agent="claude") == {}
        assert stat.S_IMODE(private_sessions.stat().st_mode) == 0o700

        session_file = private_sessions / f"{sid}.json"
        saved1 = json.loads(session_file.read_text(encoding="utf-8"))
        assert set(saved1["workspace_files"]) == {"a.py", "b.py"}

        ev2 = {"conversationId": sid, "cwd": str(work), "tool_name": "Bash", "tool_input": {"command": "ruff check a.py"}}
        assert evaluate_hook_stdin(ev2, agent="claude") == {}
        saved2 = json.loads(session_file.read_text(encoding="utf-8"))
        assert saved2["updated_at"] == saved1["updated_at"]
        assert saved2["workspace_files"] == saved1["workspace_files"]

        assert evaluate_hook_stdin(ev1, agent="claude")["hookSpecificOutput"]["permissionDecision"] == "deny"

        file_b.unlink()
        assert evaluate_hook_stdin(ev1, agent="claude") == {}
