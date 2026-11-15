"""Adversarial stress-testing suite for Milestone 3 (L5 Cases & L6 CLI/Hooks).

Targeting:
1. Multi-threaded concurrent appends to CaseRegistry (20+ threads).
2. Large scale 10,000 cases query latency SLA (< 2.0s).
3. Malicious case IDs (path traversal, null bytes, empty strings, injections).
4. CLI exit codes (0, 1, 2, 10) under invalid syntax, missing args, non-existent configs, broken pipe.
5. Hook event structures, unexpected keys, and empty/non-dict inputs.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from harness.cases.models import (
    case_to_dict,
    validate_case,
)
from harness.cases.registry import CaseRegistry
from harness.cli.entrypoint import main
from harness.cli.hooks import (
    AntigravityHookAdapter,
    ClaudeCodeHookAdapter,
    CodexHookAdapter,
)
from harness.foundation.exceptions import CaseRegistryError
from harness.foundation.types import AntiPatternCase, BadMotivationType


# =============================================================================
# 1. Multi-threaded Concurrent Appends (20+ Threads)
# =============================================================================


class TestConcurrencyStress:
    """Stress test CaseRegistry under high thread concurrency (20+ threads)."""

    def test_concurrent_unique_appends_30_threads(self, tmp_path: Path) -> None:
        """Verify 30 concurrent threads appending distinct cases without loss or corruption."""
        db_file = tmp_path / "concurrent_30.jsonl"
        registry = CaseRegistry(db_file)
        n_threads = 30

        def _worker(i: int) -> int:
            case = AntiPatternCase(
                case_id=f"concurrent_case_{i:03d}",
                motivation=BadMotivationType.DEFENSIVE_ANXIETY,
                title=f"Concurrent Case {i}",
                bad_code_or_behavior=f"def check_{i}(): pass",
                guided_code_or_rule=f"def trust_{i}(): pass",
                fatal_cause_analysis=f"Performative check {i}",
                tags=(f"thread_{i}", "concurrency"),
            )
            registry.add_case(case)
            return i

        with ThreadPoolExecutor(max_workers=n_threads) as pool:
            futures = [pool.submit(_worker, i) for i in range(n_threads)]
            for fut in as_completed(futures):
                fut.result()

        # Verify all records exist
        all_cases = registry.list_cases()
        assert len(all_cases) == n_threads

        # Verify raw lines are intact and parseable
        raw_lines = [
            line.strip()
            for line in db_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert len(raw_lines) == n_threads
        for line in raw_lines:
            parsed = json.loads(line)
            assert "concurrent_case_" in parsed["case_id"]

    def test_concurrent_duplicate_race_25_threads(self, tmp_path: Path) -> None:
        """Verify 25 concurrent threads racing to add the identical case_id.

        Exactly 1 must succeed and 24 must be rejected with duplicate error.
        """
        db_file = tmp_path / "concurrent_dup.jsonl"
        registry = CaseRegistry(db_file)
        target_case = AntiPatternCase(
            case_id="race_duplicate_id",
            motivation=BadMotivationType.SYCOPHANCY,
            title="Sycophancy Race",
            bad_code_or_behavior="def flatter(): return True",
            guided_code_or_rule="def confront(): raise ValueError()",
            fatal_cause_analysis="Failure to push back",
        )

        n_workers = 25
        successes = 0
        duplicate_errors = 0
        unexpected_errors = 0

        def _race_worker(i: int) -> str:
            try:
                registry.add_case(target_case)
                return "ok"
            except CaseRegistryError as exc:
                if "Duplicate case_id" in str(exc):
                    return "duplicate"
                return f"unexpected: {exc}"
            except Exception as exc:
                return f"crash: {type(exc).__name__}: {exc}"

        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            futures = [pool.submit(_race_worker, i) for i in range(n_workers)]
            for fut in as_completed(futures):
                res = fut.result()
                if res == "ok":
                    successes += 1
                elif res == "duplicate":
                    duplicate_errors += 1
                else:
                    unexpected_errors += 1

        assert successes == 1
        assert duplicate_errors == n_workers - 1
        assert unexpected_errors == 0


# =============================================================================
# 2. Large Scale 10,000 Cases Query Latency SLA (< 2.0s)
# =============================================================================


class TestLargeScaleQuerySla:
    """Empirically test latency of querying a 10,000-case database."""

    def test_query_latency_under_sla_for_10k_cases(self, tmp_path: Path) -> None:
        """Verify query latency over 10,000 JSONL records is < 2.0s."""
        db_file = tmp_path / "cases_10k.jsonl"
        base_case = AntiPatternCase(
            case_id="case_00000",
            motivation=BadMotivationType.SHORTCUTTING,
            title="Benchmark Sample Title For Latency Stress",
            bad_code_or_behavior="def shortcut(): return 42",
            guided_code_or_rule="def correct(): return compute_via_strategy()",
            fatal_cause_analysis="Ad hoc shortcut avoiding abstraction",
            tags=("stress", "benchmark"),
        )
        data = case_to_dict(base_case)
        lines = []
        for i in range(10000):
            data["case_id"] = f"case_{i:05d}"
            if i % 3 == 0:
                data["motivation"] = BadMotivationType.DEFENSIVE_ANXIETY.value
            elif i % 3 == 1:
                data["motivation"] = BadMotivationType.SHORTCUTTING.value
            else:
                data["motivation"] = BadMotivationType.SYCOPHANCY.value
            lines.append(json.dumps(data) + "\n")
        db_file.write_text("".join(lines), encoding="utf-8")

        registry = CaseRegistry(db_file)

        # 1. Full unconstrained query
        t0 = time.perf_counter()
        all_cases = registry.list_cases()
        t_unconstrained = time.perf_counter() - t0
        assert len(all_cases) == 10000
        assert t_unconstrained < 2.0, (
            f"Unconstrained query took {t_unconstrained:.4f}s >= 2.0s"
        )

        # 2. Filtered by motivation
        t0 = time.perf_counter()
        by_motivation = registry.list_cases(motivation=BadMotivationType.SHORTCUTTING)
        t_motivation = time.perf_counter() - t0
        assert len(by_motivation) == 3333
        assert t_motivation < 2.0, f"Motivation filter took {t_motivation:.4f}s >= 2.0s"

        # 3. Filtered by keyword
        t0 = time.perf_counter()
        by_keyword = registry.list_cases(filter_by="shortcut")
        t_keyword = time.perf_counter() - t0
        assert len(by_keyword) == 10000
        assert t_keyword < 2.0, f"Keyword filter took {t_keyword:.4f}s >= 2.0s"


# =============================================================================
# 3. Malicious Case IDs & Boundary Inputs
# =============================================================================


class TestMaliciousCaseInputs:
    """Adversarially probe CaseRegistry validation against malicious inputs."""

    @pytest.mark.parametrize(
        "bad_id",
        [
            "../../etc/passwd",
            "../../../root/.ssh/id_rsa",
            "foo/../../bar",
            "..\\..\\windows\\system32",
            "/etc/passwd",
            ".",
            "..",
            "case/subcase",
            "case\x00id",
            "\x00",
            "",
            "   ",
            "\t",
            "\n",
            "case id",
            "case;rm -rf /",
            "<script>alert(1)</script>",
            "case\r\nid",
            "case$HOME",
            "case|id",
            "case&id",
            "!@#$%^&*()",
        ],
    )
    def test_malicious_case_ids_rejected(self, bad_id: str) -> None:
        """Verify pathological and traversal case IDs are blocked by validate_case."""
        case = AntiPatternCase(
            case_id=bad_id,
            motivation=BadMotivationType.SHORTCUTTING,
            title="Title",
            bad_code_or_behavior="bad()",
            guided_code_or_rule="good()",
            fatal_cause_analysis="cause",
        )
        with pytest.raises(CaseRegistryError):
            validate_case(case)

    def test_non_string_case_id_rejected(self) -> None:
        """Verify non-string types for case_id are rejected."""
        for invalid_val in (None, 12345, ["id"], {"id": 1}):
            case = AntiPatternCase(
                case_id=invalid_val,  # type: ignore[arg-type]
                motivation=BadMotivationType.SHORTCUTTING,
                title="Title",
                bad_code_or_behavior="bad()",
                guided_code_or_rule="good()",
                fatal_cause_analysis="cause",
            )
            with pytest.raises(CaseRegistryError):
                validate_case(case)

    def test_large_code_snippet_and_unicode_tags(self, tmp_path: Path) -> None:
        """Verify registry accepts valid unicode and handles large snippets safely."""
        registry = CaseRegistry(tmp_path / "unicode.jsonl")
        large_code = "x = '" + ("🔥" * 5000) + "'"
        case = AntiPatternCase(
            case_id="valid_unicode_case",
            motivation=BadMotivationType.DEFENSIVE_ANXIETY,
            title="测试中文与 Emoji",
            bad_code_or_behavior=large_code,
            guided_code_or_rule="x = 'clean'",
            fatal_cause_analysis="Performative emoji check",
            tags=("测试", "emoji_🔥", "unicode"),
        )
        registry.add_case(case)
        fetched = registry.get_case("valid_unicode_case")
        assert fetched is not None
        assert "🔥" in fetched.tags[1]
        assert len(fetched.bad_code_or_behavior) > 5000


# =============================================================================
# 4. CLI Exit Codes & Broken Pipe Handling
# =============================================================================


class TestCliExitCodes:
    """Adversarially probe CLI exit codes (0, 1, 2, 10) under varied invocations."""

    def test_cli_exit_code_2_on_unknown_subcommand(self) -> None:
        assert main(["nonexistent_subcommand"]) == 2

    def test_cli_exit_code_2_on_missing_required_args(self) -> None:
        # Intercept missing command
        assert main(["intercept"]) == 2
        # Review missing diff
        assert main(["review", "--task", "spec.md"]) == 2
        # Case add missing snippet / guidance
        assert main(["case", "add", "--id", "c1", "--motivation", "shortcutting"]) == 2
        # Case missing subcommand
        assert main(["case"]) == 2

    def test_cli_exit_code_2_on_nonexistent_config_file(self) -> None:
        missing_cfg = "non_existent_config_9999.yaml"
        assert main(["check", ".", "--config", missing_cfg]) == 2
        assert main(["intercept", "echo 1", "--config", missing_cfg]) == 2
        assert (
            main(
                [
                    "review",
                    "--task",
                    "t",
                    "--diff",
                    "d",
                    "--config",
                    missing_cfg,
                ]
            )
            == 2
        )
        assert main(["case", "list", "--config", missing_cfg]) == 2

    def test_cli_exit_code_2_on_empty_diff_review(self, tmp_path: Path) -> None:
        task_file = tmp_path / "task.md"
        task_file.write_text("# Spec\n", encoding="utf-8")
        empty_diff = tmp_path / "empty.diff"
        empty_diff.write_text("   \n", encoding="utf-8")
        code = main(
            ["review", "--task-spec", str(task_file), "--diff", str(empty_diff)]
        )
        assert code == 2

    def test_cli_exit_code_10_on_purposeless_hash(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["intercept", "md5sum core.py"])
        assert code == 10
        captured = capsys.readouterr()
        assert "决策质询" in captured.out or "INTERCEPT" in captured.out

    def test_cli_exit_code_0_on_fast_path(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["intercept", "cat docs/architecture.md"])
        assert code == 0
        captured = capsys.readouterr()
        assert "FAST_PATH" in captured.out

    def test_cli_broken_pipe_exits_0(self) -> None:
        """Verify BrokenPipeError is caught and results in clean exit code 0."""
        cmd = f"{sys.executable} -m harness.cli.entrypoint --help | head -n 1"
        proc = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        assert proc.returncode == 0


# =============================================================================
# 5. Agent Hooks & Perception Interception Edge Cases
# =============================================================================


class TestAgentHookEdgeCases:
    """Adversarially probe agent hook adapters with abnormal structures."""

    def test_hook_unexpected_keys_and_empty_event(self) -> None:
        """Verify hook handles empty dict or dict with unexpected keys safely."""
        adapter = ClaudeCodeHookAdapter()
        # Empty dict
        res_empty = adapter.on_tool_call({})
        assert res_empty.get("action") == "allow"
        assert res_empty.get("allow") is True

        # Unexpected keys
        res_extra = adapter.on_tool_call(
            {
                "random_key_1": "value",
                "nested": {"a": [1, 2, 3]},
                "tool": "other_tool",
            }
        )
        assert res_extra.get("action") == "allow"

    def test_hook_delegation_codex_and_antigravity(self) -> None:
        """Verify Codex and Antigravity hook adapters evaluate shell commands."""
        codex = CodexHookAdapter()
        res_codex = codex.pre_exec("md5sum target.py")
        assert res_codex["allow"] is False

        ag = AntigravityHookAdapter()
        res_ag = ag.before_command("sha256sum target.py")
        assert res_ag["allow"] is False


# =============================================================================
# 6. Empirical Bug Demonstrations (Vulnerabilities Found)
# =============================================================================


class TestEmpiricalBugReproductions:
    """Regression verifications for bugs fixed during adversarial remediation."""

    def test_bug_hook_crashes_on_non_dict_input(self) -> None:
        """VERIFIED FIX: ClaudeCodeHookAdapter safely handles event['input'] when None or str."""
        adapter = ClaudeCodeHookAdapter()

        # Case A: input is None
        event_none_input = {"tool": "bash", "input": None}
        res_none = adapter.on_tool_call(event_none_input)
        assert res_none["allow"] is True

        # Case B: input is a string
        event_str_input = {"tool": "bash", "input": "echo hello"}
        res_str = adapter.on_tool_call(event_str_input)
        assert res_str["allow"] is True

    def test_bug_hook_crashes_on_non_string_command(self) -> None:
        """VERIFIED FIX: Hook safely ignores non-string command values without TypeError."""
        adapter = ClaudeCodeHookAdapter()
        event_int_cmd = {"tool": "bash", "command": 12345}
        res = adapter.on_tool_call(event_int_cmd)
        assert res["allow"] is True

    def test_bug_list_cases_crashes_on_non_string_tag(self, tmp_path: Path) -> None:
        """VERIFIED FIX: validate_case rejects non-string tag elements with CaseRegistryError."""
        case = AntiPatternCase(
            case_id="case_with_int_tag",
            motivation=BadMotivationType.SHORTCUTTING,
            title="Valid Title",
            bad_code_or_behavior="bad()",
            guided_code_or_rule="good()",
            fatal_cause_analysis="cause",
            tags=(123,),  # type: ignore[arg-type]
        )
        with pytest.raises(
            CaseRegistryError,
            match="All elements in tags must be non-empty strings",
        ):
            validate_case(case)
