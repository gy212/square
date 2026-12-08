"""Unit tests for hook session wrapper parsing, locking, fail-open IO, and scan gating."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

from harness.cases.registry import CaseRegistry
from harness.cli import hook_session, hooks
from harness.cli.hooks import evaluate_hook_stdin
from harness.config.schema import CaseConfig
from harness.foundation.exceptions import AtomicIOError
from harness.foundation.types import AntiPatternCase, BadMotivationType

_REPO_ROOT = Path(__file__).resolve().parents[2]


class TestHookSessionAndProtocolRegressions:
    """Verify command detection via shared shell_parser, host schemas, and case hints."""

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
            "uv run pytest",
            "poetry run pytest tests/a.py",
            "timeout 60 pytest tests/a.py",
            "timeout -s KILL 60 pytest",
            "nice -n 5 pytest",
            "nice -n 5 ruff check",
            "nohup pytest",
            'bash -c "pytest"',
            'bash -c "pytest tests/unit/test_config.py"',
            'bash -lc "timeout 60 uv run pytest tests/a.py"',
            "env -u FOO python3 -m harness.cli.entrypoint --config .harness.json check .",
            "python3 -m harness.cli.entrypoint check",
            "python3 -m pytest tests/a.py",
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
            "echo pytest",
            "echo ruff check",
            'git commit -m "pytest"',
            "square init .",
            "square baseline .",
            "ruff format harness/",
            "python3 -m ruff format harness/",
            'bash -c "echo pytest"',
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


class TestHookSessionRuntimeHardening:
    """Verify read-only HOME fail-open, file locking concurrency, and lazy workspace scans."""

    def test_readonly_home_and_session_dir_fail_open_in_process_and_cli(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        work = tmp_path / "work"
        work.mkdir()
        src = work / "a.py"
        src.write_text("x = 1\n", encoding="utf-8")

        ro_sess = tmp_path / "ro_sessions"
        monkeypatch.setattr(hook_session, "SESSION_DIR", ro_sess)
        hook_session.save_session_history(
            "ro_sess_1", ["pytest a.py"], workspace_files={"a.py": src.stat().st_mtime_ns}
        )
        src.write_text("x = 2\n", encoding="utf-8")
        os.utime(src, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns + 1_000_000))

        if os.geteuid() != 0:
            os.chmod(ro_sess, 0o500)
            try:
                assert hook_session.load_session_history("ro_sess_1", cwd=str(work)) == []
                with pytest.raises(AtomicIOError):
                    hook_session.save_session_history("ro_sess_1", ["pytest a.py"])
                assert evaluate_hook_stdin(
                    {
                        "conversationId": "ro_sess_1",
                        "cwd": str(work),
                        "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest a.py"}},
                    },
                    agent="antigravity",
                ) == {"decision": "ask"}
                assert evaluate_hook_stdin(
                    {
                        "conversationId": "ro_sess_1",
                        "toolCall": {"name": "edit_file", "args": {"TargetFile": str(src)}},
                    },
                    agent="antigravity",
                ) == {"decision": "ask"}
            finally:
                os.chmod(ro_sess, stat.S_IRWXU)

        blocked_home = tmp_path / "blocked_home_file"
        blocked_home.write_text("not a dir", encoding="utf-8")
        ro_home = tmp_path / "ro_home"
        ro_home.mkdir()
        if os.geteuid() != 0:
            os.chmod(ro_home, 0o555)
        try:
            for fake_home in ([ro_home, blocked_home] if os.geteuid() != 0 else [blocked_home]):
                env = os.environ.copy()
                env["HOME"] = str(fake_home)
                env["PYTHONPATH"] = str(_REPO_ROOT)
                for tool_payload in (
                    {
                        "conversationId": "cli_ro_sess",
                        "cwd": str(work),
                        "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest a.py"}},
                    },
                    {
                        "conversationId": "cli_ro_sess",
                        "cwd": str(work),
                        "toolCall": {"name": "edit_file", "args": {"TargetFile": str(src)}},
                    },
                ):
                    proc = subprocess.run(
                        [sys.executable, "-m", "harness.cli.entrypoint", "hook", "--agent", "antigravity"],
                        input=json.dumps(tool_payload),
                        text=True,
                        capture_output=True,
                        cwd=str(work),
                        env=env,
                        check=False,
                        timeout=15,
                    )
                    assert proc.returncode == 0
                    assert proc.stderr == ""
                    assert json.loads(proc.stdout) == {"decision": "ask"}
        finally:
            if os.geteuid() != 0:
                os.chmod(ro_home, stat.S_IRWXU)

    def test_concurrent_multithread_and_multiprocess_session_writes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sess_dir = tmp_path / "concurrent_sessions"
        monkeypatch.setattr(hook_session, "SESSION_DIR", sess_dir)
        work = tmp_path / "work"
        work.mkdir()
        (work / "mod.py").write_text("x = 1\n", encoding="utf-8")

        thread_sid = "thread_concurrent_sess"

        def _thread_worker(idx: int) -> dict[str, object]:
            return evaluate_hook_stdin(
                {
                    "conversationId": thread_sid,
                    "cwd": str(work),
                    "toolCall": {
                        "name": "run_command",
                        "args": {"CommandLine": f"pytest tests/unit/test_m{idx}.py"},
                    },
                },
                agent="antigravity",
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            thread_results = list(pool.map(_thread_worker, range(8)))

        assert all(res == {"decision": "ask"} for res in thread_results)
        saved_thread = json.loads((sess_dir / f"{thread_sid}.json").read_text(encoding="utf-8"))
        assert len(saved_thread["history"]) == 8
        assert set(saved_thread["history"]) == {
            f"pytest tests/unit/test_m{i}.py" for i in range(8)
        }

        proc_home = tmp_path / "proc_home"
        proc_home.mkdir()
        proc_env = os.environ.copy()
        proc_env["HOME"] = str(proc_home)
        proc_env["PYTHONPATH"] = str(_REPO_ROOT)
        proc_sid = "proc_concurrent_sess"
        num_procs = 6

        def _proc_worker(idx: int) -> subprocess.CompletedProcess[str]:
            payload = json.dumps({
                "conversationId": proc_sid,
                "cwd": str(work),
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": f"pytest tests/unit/test_p{idx}.py"},
                },
            })
            return subprocess.run(
                [sys.executable, "-m", "harness.cli.entrypoint", "hook", "--agent", "antigravity"],
                input=payload,
                text=True,
                capture_output=True,
                cwd=str(work),
                env=proc_env,
                check=False,
                timeout=30,
            )

        with ThreadPoolExecutor(max_workers=6) as pool:
            proc_results = list(pool.map(_proc_worker, range(num_procs)))

        for proc in proc_results:
            assert proc.returncode == 0
            assert proc.stderr == ""
            assert json.loads(proc.stdout) == {"decision": "ask"}

        proc_file = proc_home / ".cache" / "square" / "hook_sessions" / f"{proc_sid}.json"
        saved_proc = json.loads(proc_file.read_text(encoding="utf-8"))
        assert len(saved_proc["history"]) == num_procs
        assert set(saved_proc["history"]) == {
            f"pytest tests/unit/test_p{i}.py" for i in range(num_procs)
        }
        assert stat.S_IMODE(proc_file.stat().st_mode) == 0o600

    def test_missing_home_import_and_runtime_degrade_gracefully(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        work = tmp_path / "work"
        work.mkdir()
        (work / "a.py").write_text("x = 1\n", encoding="utf-8")

        probe_script = "\n".join([
            "import io, json, sys",
            "from pathlib import Path",
            "Path.home = classmethod(lambda cls: (_ for _ in ()).throw(RuntimeError('no home')))",
            "import harness.cli.entrypoint as entry",
            "from harness.cli import hook_session",
            "from harness.cli.hooks import evaluate_hook_stdin",
            "assert hook_session.SESSION_DIR is None",
            "cwd = sys.argv[1]",
            "agy = evaluate_hook_stdin({'conversationId': 'nh_agy', 'cwd': cwd, 'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'pytest a.py'}}}, agent='antigravity')",
            "claude = evaluate_hook_stdin({'session_id': 'nh_claude', 'cwd': cwd, 'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'tool_input': {'command': 'pytest a.py'}}, agent='claude')",
            "codex = evaluate_hook_stdin({'sessionId': 'nh_codex', 'cwd': cwd, 'command': 'pytest a.py'}, agent='codex')",
            "write_ok = evaluate_hook_stdin({'conversationId': 'nh_agy', 'cwd': cwd, 'toolCall': {'name': 'edit_file', 'args': {'TargetFile': 'a.py'}}}, agent='antigravity')",
            "deny_out = evaluate_hook_stdin({'conversationId': 'nh_agy', 'cwd': cwd, 'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'md5sum a.py'}}}, agent='antigravity')",
            "sys.stdin = io.StringIO(json.dumps({'conversationId': 'nh_cli', 'cwd': cwd, 'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'pytest a.py'}}}))",
            "cli_buf = io.StringIO()",
            "orig_stdout = sys.stdout",
            "sys.stdout = cli_buf",
            "rc = entry.main(['hook', '--agent', 'antigravity'])",
            "sys.stdout = orig_stdout",
            "print(json.dumps({'agy': agy, 'claude': claude, 'codex': codex, 'write_ok': write_ok, 'deny_out': deny_out, 'rc': rc, 'cli_out': json.loads(cli_buf.getvalue())}))",
        ])
        env = os.environ.copy()
        env["PYTHONPATH"] = str(_REPO_ROOT)
        env.pop("HOME", None)
        proc = subprocess.run(
            [sys.executable, "-c", probe_script, str(work)],
            text=True,
            capture_output=True,
            cwd=str(work),
            env=env,
            check=False,
            timeout=15,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stderr == ""
        out = json.loads(proc.stdout)
        assert out["agy"] == {"decision": "ask"}
        assert out["claude"] == {}
        assert out["codex"] == {"allow": True, "action": "proceed"}
        assert out["write_ok"] == {"decision": "ask"}
        assert out["deny_out"]["decision"] == "deny"
        assert out["rc"] == 0
        assert out["cli_out"] == {"decision": "ask"}

        def _broken_home(cls: type[Path]) -> Path:
            raise RuntimeError("no home")

        monkeypatch.setattr(Path, "home", classmethod(_broken_home))
        assert hook_session.load_session_history("runtime_no_home", cwd=str(work)) == []
        with pytest.raises(AtomicIOError):
            hook_session.save_session_history("runtime_no_home", ["pytest a.py"])
        assert evaluate_hook_stdin(
            {
                "conversationId": "runtime_no_home",
                "cwd": str(work),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest a.py"}},
            },
            agent="antigravity",
        ) == {"decision": "ask"}

    def test_lock_symlink_not_followed_and_sentinel_untouched(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sess_dir = tmp_path / "lock_guard_sessions"
        sess_dir.mkdir(mode=0o700)
        monkeypatch.setattr(hook_session, "SESSION_DIR", sess_dir)

        work = tmp_path / "work"
        work.mkdir()
        (work / "a.py").write_text("x = 1\n", encoding="utf-8")

        outside_sentinel = tmp_path / "outside_sentinel.txt"
        outside_sentinel.write_text("SENTINEL_INTACT", encoding="utf-8")
        os.chmod(outside_sentinel, 0o644)
        sentinel_before = outside_sentinel.stat()

        sid = "symlink_lock_sess"
        lock_link = sess_dir / f"{sid}.json.lock"
        lock_link.symlink_to(outside_sentinel)

        dangling_target = tmp_path / "dangling_target.txt"
        dangling_sid = "dangling_lock_sess"
        dangling_link = sess_dir / f"{dangling_sid}.json.lock"
        dangling_link.symlink_to(dangling_target)

        assert evaluate_hook_stdin(
            {
                "conversationId": sid,
                "cwd": str(work),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest a.py"}},
            },
            agent="antigravity",
        ) == {"decision": "ask"}
        assert evaluate_hook_stdin(
            {
                "conversationId": dangling_sid,
                "cwd": str(work),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest a.py"}},
            },
            agent="antigravity",
        ) == {"decision": "ask"}

        assert outside_sentinel.read_text(encoding="utf-8") == "SENTINEL_INTACT"
        sentinel_after = outside_sentinel.stat()
        assert stat.S_IMODE(sentinel_after.st_mode) == 0o644
        assert sentinel_after.st_mtime_ns == sentinel_before.st_mtime_ns
        assert lock_link.is_symlink()
        assert not dangling_target.exists()
        assert dangling_link.is_symlink()

    def test_skip_workspace_scan_without_history_and_invalidate_on_config_fixtures(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(hook_session, "SESSION_DIR", tmp_path / "sessions")
        work = tmp_path / "work"
        work.mkdir()
        (work / "a.py").write_text("x = 1\n", encoding="utf-8")
        fixture_files = {
            ".txt": work / "fixture.txt",
            ".ini": work / "pytest.ini",
            ".cfg": work / "setup.cfg",
            ".env": work / "app.env",
            "dot_env": work / ".env",
            ".xml": work / "data.xml",
            ".csv": work / "rows.csv",
        }
        for path in fixture_files.values():
            path.write_text("v1\n", encoding="utf-8")

        scan_calls = 0
        orig_scan = hook_session.scan_workspace_state

        def _counting_scan(cwd: str) -> dict[str, int]:
            nonlocal scan_calls
            scan_calls += 1
            return orig_scan(cwd)

        monkeypatch.setattr(hook_session, "scan_workspace_state", _counting_scan)
        monkeypatch.setattr(hooks, "scan_workspace_state", _counting_scan)

        sid = "lazy_scan_session"
        for non_verify_cmd in ("git status", "echo ok", "cat README.md"):
            assert evaluate_hook_stdin(
                {
                    "conversationId": sid,
                    "cwd": str(work),
                    "toolCall": {"name": "run_command", "args": {"CommandLine": non_verify_cmd}},
                },
                agent="antigravity",
            ) == {"decision": "ask"}
        assert evaluate_hook_stdin(
            {
                "conversationId": sid,
                "cwd": str(work),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest"}},
            },
            agent="antigravity",
        )["decision"] == "deny"
        assert scan_calls == 0

        assert evaluate_hook_stdin(
            {
                "conversationId": sid,
                "cwd": str(work),
                "toolCall": {"name": "edit_file", "args": {"TargetFile": str(work / "a.py")}},
            },
            agent="antigravity",
        ) == {"decision": "ask"}
        assert evaluate_hook_stdin(
            {
                "conversationId": sid,
                "cwd": str(work),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}},
            },
            agent="antigravity",
        ) == {"decision": "ask"}
        assert scan_calls == 0

        verify_payload = {
            "conversationId": sid,
            "cwd": str(work),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "uv run pytest a.py"}},
        }
        assert evaluate_hook_stdin(verify_payload, agent="antigravity") == {"decision": "ask"}
        assert scan_calls == 1
        assert evaluate_hook_stdin(verify_payload, agent="antigravity")["decision"] == "deny"
        assert scan_calls == 2

        for idx, path in enumerate(fixture_files.values(), 1):
            path.write_text(f"v{idx + 1}\n", encoding="utf-8")
            os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1_000_000 * idx))
            prev_scans = scan_calls
            assert evaluate_hook_stdin(
                {
                    "conversationId": sid,
                    "cwd": str(work),
                    "toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}},
                },
                agent="antigravity",
            ) == {"decision": "ask"}
            assert scan_calls == prev_scans + 1
            assert evaluate_hook_stdin(verify_payload, agent="antigravity") == {"decision": "ask"}
