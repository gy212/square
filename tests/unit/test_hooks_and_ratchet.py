"""Regression tests for check_runner scoping/safety, hook_session parsing, hooks protocol, and bootstrap edges."""

import json
import os
from pathlib import Path

import pytest

from harness.cases.registry import CaseRegistry
from harness.cli import check_runner, hook_session
from harness.cli.bootstrap import init_project
from harness.cli.check_runner import run_baseline, run_check
from harness.cli.entrypoint import main
from harness.cli.hooks import evaluate_hook_stdin
from harness.config.schema import CaseConfig
from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import AntiPatternCase, BadMotivationType


class TestCheckRunnerLifecycle:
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

        assert run_baseline(proj) == 0
        assert "entry_ceiling=2" in capsys.readouterr().out
        assert run_baseline(proj, check_only=True) == 0
        _ = capsys.readouterr()

        file_a.write_text(
            '"""Module A."""\n\n\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_check(proj) == 0
        assert "[PASS]" in capsys.readouterr().out
        assert run_check(proj, no_baseline=True) == 1
        _ = capsys.readouterr()

        file_c = proj / "c.py"
        file_c.write_text(
            '"""Module C."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_check(proj) == 1
        assert "新增违规" in capsys.readouterr().out
        file_c.unlink()

        file_b.write_text('"""Module B."""\n\nVALUE = 1\n', encoding="utf-8")
        assert run_check(proj) == 1
        assert "Hint: Violations decreased" in capsys.readouterr().out

        assert run_check(proj, update_baseline=True) == 0
        assert "entry_ceiling=1" in capsys.readouterr().out
        assert run_check(proj) == 0
        _ = capsys.readouterr()

        file_a.write_text('"""Module A."""\n\nVALUE = 2\n', encoding="utf-8")
        assert run_check(proj, update_baseline=True) == 0
        assert "entry_ceiling=0" in capsys.readouterr().out

        cfg_data = json.loads((proj / ".harness.json").read_text(encoding="utf-8"))
        cfg_data["rules"]["ratchet_ceiling"] = 0
        (proj / ".harness.json").write_text(json.dumps(cfg_data), encoding="utf-8")

        file_a.write_text(
            '"""Module A."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_check(proj, update_baseline=True) == 1
        assert "exceed rules.ratchet_ceiling (0)" in capsys.readouterr().out
        assert run_baseline(proj) == 1
        _ = capsys.readouterr()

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

        assert run_check(proj / "sub_a") == 0
        assert "[PASS]" in capsys.readouterr().out

        assert run_check(proj / "sub_a", update_baseline=True) == 2
        assert "Cannot overwrite repository baseline" in capsys.readouterr().err
        assert run_baseline(proj / "sub_a") == 2
        _ = capsys.readouterr()
        persisted = json.loads((proj / ".harness-baseline.json").read_text(encoding="utf-8"))
        assert persisted["entry_ceiling"] == 2

        indep_base = tmp_path / "sub_a_only.json"
        assert run_check(proj / "sub_a", baseline_path=indep_base, update_baseline=True) == 0
        assert indep_base.is_file()
        _ = capsys.readouterr()

        (proj / "sub_a" / "a.py").write_text('"""Sub A."""\n\nVAL = 1\n', encoding="utf-8")
        assert run_check(proj / "sub_a") == 1
        assert "Hint: Violations decreased" in capsys.readouterr().out

        persisted["entry_ceiling"] = 0
        (proj / ".harness-baseline.json").write_text(json.dumps(persisted), encoding="utf-8")
        cfg_data = json.loads((proj / ".harness.json").read_text(encoding="utf-8"))
        cfg_data["rules"]["ratchet_ceiling"] = 0
        (proj / ".harness.json").write_text(json.dumps(cfg_data), encoding="utf-8")
        assert run_check(proj / "sub_b" / "b.py") == 1
        assert "exceed rules.ratchet_ceiling (0)" in capsys.readouterr().out
        assert run_check(proj) == 1
        _ = capsys.readouterr()


class TestCheckRunnerRegressions:
    """Verify P1-1, P1-2, P0-7, CR#7/#8/#9/#22/#23/#26/#50/#51 in check_runner."""

    def test_external_target_does_not_leak_caller_cwd_config(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        caller_cwd = tmp_path / "caller_workspace"
        caller_cwd.mkdir()
        (caller_cwd / ".harness.json").write_text(
            json.dumps({
                "version": "1.0.0",
                "project_name": "caller",
                "rules": {"allowed_layers": ["db", "api"]},
            }),
            encoding="utf-8",
        )
        ext_proj = tmp_path / "external_proj"
        (ext_proj / "db").mkdir(parents=True)
        (ext_proj / "api").mkdir()
        (ext_proj / "db" / "__init__.py").write_text('"""DB."""\n', encoding="utf-8")
        (ext_proj / "api" / "__init__.py").write_text('"""API."""\n', encoding="utf-8")
        (ext_proj / "api" / "routes.py").write_text('"""Routes."""\n\nX = 1\n', encoding="utf-8")
        (ext_proj / "db" / "models.py").write_text(
            '"""Models."""\n\nimport api.routes\n', encoding="utf-8"
        )

        monkeypatch.chdir(caller_cwd)
        assert run_check(ext_proj) == 0
        assert "[PASS]" in capsys.readouterr().out

    def test_empty_py_target_respects_active_baseline_and_tightens(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        proj = tmp_path / "emptied_proj"
        proj.mkdir()
        init_project(proj)
        bad = proj / "bad.py"
        bad.write_text(
            '"""Bad."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_baseline(proj) == 0
        assert "entry_ceiling=1" in capsys.readouterr().out

        bad.unlink()
        assert run_check(proj) == 1
        out = capsys.readouterr().out
        assert "违规完全消除" in out
        assert "Hint: Violations decreased" in out

        assert run_check(proj, update_baseline=True) == 0
        assert "entry_ceiling=0" in capsys.readouterr().out
        assert run_check(proj) == 0
        _ = capsys.readouterr()

    def test_scan_errors_block_baseline_overwrite_and_unreadable_dir(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        proj = tmp_path / "syntax_proj"
        proj.mkdir()
        init_project(proj)
        mod = proj / "mod.py"
        mod.write_text(
            '"""Mod."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n',
            encoding="utf-8",
        )
        assert run_baseline(proj) == 0
        _ = capsys.readouterr()
        original_baseline = (proj / ".harness-baseline.json").read_text(encoding="utf-8")

        mod.write_text("def broken(:\n    pass\n", encoding="utf-8")
        assert run_check(proj, update_baseline=True) == 2
        assert "scan/parse error" in capsys.readouterr().err
        assert (proj / ".harness-baseline.json").read_text(encoding="utf-8") == original_baseline

        assert run_baseline(proj) == 2
        assert "scan/parse error" in capsys.readouterr().err
        assert (proj / ".harness-baseline.json").read_text(encoding="utf-8") == original_baseline

        if os.geteuid() != 0:
            unreadable = tmp_path / "unreadable_proj"
            secret_dir = unreadable / "locked"
            secret_dir.mkdir(parents=True)
            (secret_dir / "hidden.py").write_text('"""Hidden."""\n', encoding="utf-8")
            os.chmod(secret_dir, 0o000)
            try:
                assert run_check(unreadable) == 1
                assert "scan_error" in capsys.readouterr().out
                assert run_baseline(unreadable) == 2
                assert "scan/parse error" in capsys.readouterr().err
            finally:
                os.chmod(secret_dir, 0o755)

    def test_partial_scan_validates_raw_ceiling_before_scoping(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        proj = tmp_path / "tamper_proj"
        (proj / "sub_a").mkdir(parents=True)
        (proj / "sub_b").mkdir(parents=True)
        init_project(proj)
        (proj / "sub_a" / "a.py").write_text(
            '"""A."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n', encoding="utf-8"
        )
        (proj / "sub_b" / "b.py").write_text('"""B."""\n\nX = 1\n', encoding="utf-8")
        assert run_baseline(proj) == 0
        _ = capsys.readouterr()

        base_path = proj / ".harness-baseline.json"
        data = json.loads(base_path.read_text(encoding="utf-8"))
        data["entry_ceiling"] = 99
        base_path.write_text(json.dumps(data), encoding="utf-8")

        assert run_check(proj / "sub_b") == 1
        assert "below ceiling (99)" in capsys.readouterr().out

        data["entry_ceiling"] = 0
        base_path.write_text(json.dumps(data), encoding="utf-8")
        assert run_check(proj / "sub_b") == 1
        assert "exceeded ceiling (0)" in capsys.readouterr().out

    def test_import_cycles_scoped_only_when_full_cycle_in_target(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        proj = tmp_path / "cycle_proj"
        (proj / "pkg_a").mkdir(parents=True)
        (proj / "pkg_b").mkdir(parents=True)
        (proj / "sub").mkdir(parents=True)
        for pkg in ("pkg_a", "pkg_b", "sub"):
            (proj / pkg / "__init__.py").write_text('"""Pkg."""\n', encoding="utf-8")
        init_project(proj)

        (proj / "pkg_a" / "a.py").write_text('"""A."""\n\nimport pkg_b.b\n', encoding="utf-8")
        (proj / "pkg_b" / "b.py").write_text('"""B."""\n\nimport pkg_a.a\n', encoding="utf-8")
        (proj / "sub" / "x.py").write_text('"""X."""\n\nimport sub.y\n', encoding="utf-8")
        (proj / "sub" / "y.py").write_text('"""Y."""\n\nimport sub.x\n', encoding="utf-8")
        assert run_baseline(proj) == 0
        _ = capsys.readouterr()

        assert run_check(proj / "pkg_a" / "a.py") == 0
        assert "[PASS]" in capsys.readouterr().out
        assert run_check(proj / "pkg_a") == 0
        assert "[PASS]" in capsys.readouterr().out

        assert run_check(proj / "sub") == 0
        assert "[PASS]" in capsys.readouterr().out
        (proj / "sub" / "x.py").write_text('"""X."""\n\nVAL = 1\n', encoding="utf-8")
        assert run_check(proj / "sub") == 1
        assert "import_cycles" in capsys.readouterr().out

    def test_baseline_check_only_reuses_context_and_guards_ancestor_baseline(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        mono = tmp_path / "monorepo"
        pkg_a = mono / "packages" / "pkg_a"
        pkg_a.mkdir(parents=True)
        init_project(mono)
        (mono / ".harness-baseline.json").write_text(
            json.dumps({"schema_version": "1.0", "entry_ceiling": 0, "entries": {}}),
            encoding="utf-8",
        )
        (pkg_a / "pyproject.toml").write_text('[project]\nname = "pkg-a"\n', encoding="utf-8")
        (pkg_a / "mod.py").write_text('"""Mod."""\n\nVAL = 1\n', encoding="utf-8")

        calls = 0
        orig_build = check_runner.build_project_context

        def _counting_build(*args: object, **kwargs: object) -> object:
            nonlocal calls
            calls += 1
            return orig_build(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(check_runner, "build_project_context", _counting_build)
        assert run_baseline(mono, check_only=True) == 0
        _ = capsys.readouterr()
        assert calls == 1

        ancestor_base = mono / ".harness-baseline.json"
        assert run_check(pkg_a, baseline_path=ancestor_base, update_baseline=True) == 2
        assert "ancestor baseline" in capsys.readouterr().err
        assert run_baseline(pkg_a, output_path=ancestor_base) == 2
        assert "ancestor baseline" in capsys.readouterr().err

        independent_out = tmp_path / "independent_pkg_a.json"
        assert run_baseline(pkg_a, output_path=independent_out) == 0
        assert independent_out.is_file()
        _ = capsys.readouterr()
        assert run_baseline(pkg_a, output_path=independent_out) == 0
        _ = capsys.readouterr()

    def test_mixed_change_suppresses_tighten_hint_and_update_warns_growth(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        proj = tmp_path / "mixed_proj"
        proj.mkdir()
        init_project(proj)
        file_a = proj / "a.py"
        file_b = proj / "b.py"
        file_a.write_text(
            '"""A."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n', encoding="utf-8"
        )
        file_b.write_text('"""B."""\n\nVAL = 1\n', encoding="utf-8")
        assert run_baseline(proj) == 0
        _ = capsys.readouterr()

        file_a.write_text('"""A."""\n\nVAL = 1\n', encoding="utf-8")
        file_b.write_text(
            '"""B."""\n\ntry:\n    pass\nexcept Exception:\n    pass\n', encoding="utf-8"
        )
        assert run_check(proj) == 1
        mixed_out = capsys.readouterr().out
        assert "新增违规" in mixed_out
        assert "违规完全消除" in mixed_out
        assert "Hint: Violations decreased" not in mixed_out

        assert run_check(proj, update_baseline=True) == 0
        update_out = capsys.readouterr().out
        assert "WARNING: Baseline update registered 1 new or increased" in update_out
        assert "b.py" in update_out


class TestHookSessionAndProtocolRegressions:
    """Verify P1-7 command detection, P0-8 host schemas, P1-8 workspacePaths/modified_files, CR#55."""

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest tests/a.py",
            "square check .",
            "square --config .harness.json check .",
            "ruff check harness/",
            "go test ./...",
            "go vet ./...",
            "cargo test",
            "cargo check --workspace",
            "cargo clippy --all-targets",
            "npm test",
            "npm run lint",
            "pnpm lint",
            "yarn test",
            "mvn -f pom.xml test",
            "gradle check",
            "PYTHONPATH=. uv run --with pytest pytest tests/a.py",
            "env -u FOO python3 -m harness.cli.entrypoint --config .harness.json check .",
            "npx -y vitest run app.ts",
            "echo ok && ruff check .",
        ],
    )
    def test_verification_command_positive_cases(self, cmd: str) -> None:
        assert hook_session.is_verification_command(cmd) is True

    @pytest.mark.parametrize(
        "cmd",
        [
            "",
            "ls go",
            "cat pytest.ini",
            "echo ruff check",
            "square init .",
            "square baseline .",
            "ruff format harness/",
            "go build ./...",
            "cargo build",
            "npm install",
            "python3 -m http.server 8000",
            "mvn -DskipTests package",
            'echo "pytest"',
        ],
    )
    def test_verification_command_negative_cases(self, cmd: str) -> None:
        assert hook_session.is_verification_command(cmd) is False

    def test_p08_antigravity_ask_and_claude_standard_deny_and_dangerous_cmd(self) -> None:
        agy_allow = evaluate_hook_stdin(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": "cat README.md"}}},
            agent="antigravity",
        )
        assert agy_allow == {"decision": "ask"}

        agy_danger = evaluate_hook_stdin(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": "rm -rf /"}}},
            agent="antigravity",
        )
        assert agy_danger == {"decision": "ask"}

        agy_intercept = evaluate_hook_stdin(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": "md5sum foo.py"}}},
            agent="antigravity",
        )
        assert agy_intercept["decision"] == "deny"

        claude_deny = evaluate_hook_stdin(
            {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "pytest"}},
            agent="claude",
        )
        assert "decision" not in claude_deny
        assert claude_deny["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
        assert claude_deny["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_p18_modified_files_still_baselines_workspace_and_supports_workspace_paths(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(hook_session, "SESSION_DIR", tmp_path / "hook_sessions")
        work = tmp_path / "work"
        work.mkdir()
        file_a = work / "a.py"
        file_b = work / "b.py"
        file_a.write_text("x = 1\n", encoding="utf-8")
        file_b.write_text("y = 2\n", encoding="utf-8")

        sid = "mod_unlink_session"
        first = {
            "conversationId": sid,
            "workspacePaths": [str(work)],
            "modified_files": ["a.py"],
            "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest a.py"}},
        }
        assert evaluate_hook_stdin(first, agent="antigravity") == {"decision": "ask"}

        second = {
            "conversationId": sid,
            "workspacePaths": [str(work)],
            "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest a.py"}},
        }
        assert evaluate_hook_stdin(second, agent="antigravity")["decision"] == "deny"

        file_b.unlink()
        assert evaluate_hook_stdin(second, agent="antigravity") == {"decision": "ask"}

    def test_hook_post_test_readonly_inspection_and_buck_passing_boundaries(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Hook allows post-test source inspection and normal echo while blocking duplicate test and permission queries."""
        monkeypatch.setattr(hook_session, "SESSION_DIR", tmp_path / "hook_sessions")
        work = tmp_path / "work"
        work.mkdir()
        (work / "a.py").write_text("x = 1\n", encoding="utf-8")
        sid = "post_read_and_echo_session"

        def _invoke(cmd: str) -> dict[str, object]:
            return evaluate_hook_stdin(
                {
                    "conversationId": sid,
                    "cwd": str(work),
                    "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
                },
                agent="antigravity",
            )

        assert _invoke("pytest a.py") == {"decision": "ask"}
        assert _invoke("sed -n '1,10p' a.py") == {"decision": "ask"}
        assert _invoke("nl -ba a.py") == {"decision": "ask"}
        assert _invoke("pytest a.py")["decision"] == "deny"
        assert _invoke('echo "请确认下版本"') == {"decision": "ask"}
        assert _invoke('echo "需要我继续修改吗？"')["decision"] == "deny"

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

    def test_cr55_explicit_config_path_resolves_relative_case_registry(
        self, tmp_path: Path
    ) -> None:
        cfg_dir = tmp_path / "ext_cfg_home"
        cfg_dir.mkdir()
        cfg_file = cfg_dir / "custom.json"
        cfg_file.write_text("{}", encoding="utf-8")
        cases_file = cfg_dir / ".harness" / "cases.jsonl"
        CaseRegistry(cases_file).add_case(
            AntiPatternCase(
                case_id="case_ext_01",
                motivation=BadMotivationType.DEFENSIVE_ANXIETY,
                title="外部配置案例",
                bad_code_or_behavior="md5sum a.py",
                guided_code_or_rule="直接运行单测",
                fatal_cause_analysis="哈希校验无效",
            )
        )
        other_cwd = tmp_path / "unrelated_cwd"
        other_cwd.mkdir()
        out = evaluate_hook_stdin(
            {
                "cwd": str(other_cwd),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "md5sum a.py"}},
            },
            agent="antigravity",
            case_config=CaseConfig(),
            config_path=cfg_file,
        )
        assert out["decision"] == "deny"
        assert "case_ext_01" in out["reason"]


class TestBootstrapEdgeCases:
    """Verify CR#19, CR#20, CR#21, CR#49 in bootstrap.py."""

    def test_cr20_invalid_python_bin_fails_before_writing_files(self, tmp_path: Path) -> None:
        proj = tmp_path / "dirty_guard"
        proj.mkdir()
        with pytest.raises(ConfigurationError):
            init_project(proj, python_bin="   ")
        assert list(proj.iterdir()) == []

    def test_cr49_pypy_and_exact_match_claude_hook_upsert(self, tmp_path: Path) -> None:
        proj = tmp_path / "claude_upsert"
        (proj / ".claude").mkdir(parents=True)
        settings = proj / ".claude" / "settings.json"
        settings.write_text(
            json.dumps({
                "hooks": {
                    "PreToolUse": [
                        {
                            "matcher": "Bash",
                            "hooks": [
                                {"type": "command", "command": "pypy3 -m harness.cli.entrypoint hook --agent claude"}
                            ],
                        }
                    ]
                }
            }),
            encoding="utf-8",
        )
        res1 = init_project(proj)
        assert res1["files"][".claude/settings.json"] == "updated"
        pre = json.loads(settings.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        assert len(pre) == 1
        assert pre[0]["hooks"][0]["command"] == "square hook --agent claude"

        settings.write_text(
            json.dumps({
                "hooks": {
                    "PreToolUse": [
                        {
                            "matcher": "Bash",
                            "hooks": [{"type": "command", "command": "pypy3 -m harness.cli.entrypoint hook --agent claude"}],
                        },
                        {
                            "matcher": "Bash",
                            "hooks": [{"type": "command", "command": "square hook --agent claude"}],
                        },
                    ]
                }
            }),
            encoding="utf-8",
        )
        res2 = init_project(proj)
        assert res2["files"][".claude/settings.json"] == "unchanged"

    def test_cr19_custom_core_hooks_path_skips_pre_commit(self, tmp_path: Path) -> None:
        repo = tmp_path / "custom_hooks_repo"
        (repo / ".git").mkdir(parents=True)
        (repo / ".git" / "config").write_text(
            "[core]\n\trepositoryformatversion = 0\n\thooksPath = .githooks\n",
            encoding="utf-8",
        )
        res = init_project(repo)
        assert res["files"][".git/hooks/pre-commit"] == "skipped"
        assert not (repo / ".git" / "hooks" / "pre-commit").exists()

        (repo / ".git" / "config").write_text(
            "[core]\n\thooksPath = .githooks\n\thooksPath =\n",
            encoding="utf-8",
        )
        res_empty = init_project(repo)
        assert res_empty["files"][".git/hooks/pre-commit"] == "created"
        assert (repo / ".git" / "hooks" / "pre-commit").is_file()

    def test_cr21_linked_worktree_skips_different_interpreter_unless_forced(
        self, tmp_path: Path
    ) -> None:
        main_repo = tmp_path / "main_repo"
        (main_repo / ".git").mkdir(parents=True)
        init_project(main_repo, python_bin="python3.11")
        shared_hook = main_repo / ".git" / "hooks" / "pre-commit"
        main_content = shared_hook.read_text(encoding="utf-8")
        assert "python3.11" in main_content

        wt_git = main_repo / ".git" / "worktrees" / "wt_b"
        wt_git.mkdir(parents=True)
        (wt_git / "commondir").write_text("../..\n", encoding="utf-8")
        wt_dir = tmp_path / "wt_b"
        wt_dir.mkdir()
        (wt_dir / ".git").write_text(f"gitdir: {wt_git}\n", encoding="utf-8")

        skip_res = init_project(wt_dir, python_bin="python3.12", force=False)
        assert skip_res["files"][str(shared_hook)] == "skipped"
        assert shared_hook.read_text(encoding="utf-8") == main_content

        same_res = init_project(wt_dir, python_bin="python3.11", force=False)
        assert same_res["files"][str(shared_hook)] == "unchanged"

        force_res = init_project(wt_dir, python_bin="python3.12", force=True)
        assert force_res["files"][str(shared_hook)] == "updated"
        assert "python3.12" in shared_hook.read_text(encoding="utf-8")

    def test_p1_r2_init_create_baseline_refuses_scan_errors_and_exits_2(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        proj = tmp_path / "broken_init_baseline"
        proj.mkdir()
        (proj / "broken.py").write_text("def broken(:\n    pass\n", encoding="utf-8")

        with pytest.raises(ConfigurationError, match="broken.py"):
            init_project(proj, create_baseline=True)
        assert not (proj / ".harness-baseline.json").exists()

        assert main(["init", str(proj), "--baseline"]) == 2
        assert "broken.py" in capsys.readouterr().err
        assert not (proj / ".harness-baseline.json").exists()

        (proj / "broken.py").write_text('"""Fixed."""\n\nVAL = 1\n', encoding="utf-8")
        assert main(["init", str(proj), "--baseline"]) == 0
        _ = capsys.readouterr()
        assert (proj / ".harness-baseline.json").is_file()
