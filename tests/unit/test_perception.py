"""Unit tests for QuestionGenerator and CommandInterceptor integration gate."""

import pytest

from harness.config.schema import GateConfig
from harness.foundation.exceptions import BehavioralInterceptionError
from harness.foundation.types import (
    BadMotivationType,
    ExecutionContext,
    GateStatus,
    InterceptResult,
)
from harness.perception.classifier import CommandInterceptor
from harness.perception.questions import QuestionGenerator


class TestQuestionGenerator:
    """Test reflective heuristic questions and actionable cognitive guidance prompts."""

    @pytest.fixture
    def generator(self) -> QuestionGenerator:
        return QuestionGenerator()

    def test_all_motivations_have_distinct_questions(
        self, generator: QuestionGenerator
    ) -> None:
        """Every BadMotivationType generates a non-empty question."""
        questions: set[str] = set()
        for motivation in BadMotivationType:
            q = generator.generate_question(motivation)
            assert len(q) > 0
            questions.add(q)
        assert len(questions) == len(BadMotivationType)

    def test_defensive_anxiety_exact_quote(self, generator: QuestionGenerator) -> None:
        """DEFENSIVE_ANXIETY question must strictly contain the required iron rule."""
        q = generator.generate_question(BadMotivationType.DEFENSIVE_ANXIETY)
        assert "该检查是否能改变当前具体决策？若不能请跳过并直奔业务核心！" in q

    def test_questions_align_with_engineering_contract_ssot(
        self, generator: QuestionGenerator
    ) -> None:
        """All 9 motivation prompts drop legacy slogans and align with R-* contract rules."""
        expected_ids = {
            BadMotivationType.DEFENSIVE_ANXIETY: ("R-MIN-VERIFY", "R-COMM"),
            BadMotivationType.SHORTCUTTING: ("R-ONTOLOGY",),
            BadMotivationType.LEGACY_DUAL_TRACK: ("R-SSOT",),
            BadMotivationType.SUNK_COST: ("R-FIRST-PRINCIPLES",),
            BadMotivationType.COMPLICITY_METRIC_INFLATION: ("R-TEST", "R-WORKFLOW"),
            BadMotivationType.CHEATING_COMPRESSION: ("R-COHESION", "R-COMM"),
            BadMotivationType.WALL_PLASTERING: ("R-FAIL-FAST",),
            BadMotivationType.BUCK_PASSING: ("R-ALIGNMENT", "R-COMM"),
            BadMotivationType.SYCOPHANCY: ("R-ALIGNMENT", "R-COMM", "R-WORKFLOW"),
        }
        for motivation, rule_ids in expected_ids.items():
            q = generator.generate_question(motivation)
            assert "物理常识" not in q
            assert "奥卡姆" not in q
            for rule_id in rule_ids:
                assert rule_id in q

        sunk_q = generator.generate_question(BadMotivationType.SUNK_COST)
        assert "退回最小因果与不变量检验" in sunk_q
        assert "核心架构假设" in sunk_q and "复杂度失控" in sunk_q
        assert "最小诊断" in sunk_q and "连续 2 轮" in sunk_q
        assert "第 1 轮" not in sunk_q

        metric_q = generator.generate_question(BadMotivationType.COMPLICITY_METRIC_INFLATION)
        assert "毒药测试" in metric_q and "PR 堆砌测试数字" in metric_q

        legacy_q = generator.generate_question(BadMotivationType.LEGACY_DUAL_TRACK)
        assert "分阶段交付" in legacy_q and "Issue" in legacy_q

    def test_guidance_for_specific_rules(self, generator: QuestionGenerator) -> None:
        """Specific rules emit targeted guidance."""
        rules = (
            "purposeless_hash_check",
            "unconstrained_test_run",
            "duplicate_verification_check",
            "unrelated_or_obsolete_check",
        )
        for r in rules:
            guide = generator.generate_guidance(r)
            assert len(guide) > 0

    def test_reflective_prompt_structure(self, generator: QuestionGenerator) -> None:
        """Prompt combines question, guidance, and 4-element check reminder."""
        prompt = generator.generate_reflective_prompt(
            BadMotivationType.DEFENSIVE_ANXIETY,
            "purposeless_hash_check",
        )
        assert "【动机拦截】" in prompt
        assert "【行动准绳】" in prompt
        assert "【四要素准入自检】" in prompt

    def test_invalid_motivation_raises_value_error(
        self, generator: QuestionGenerator
    ) -> None:
        """Generating question for invalid or non-BadMotivationType raises ValueError."""
        with pytest.raises(ValueError, match="Invalid motivation type"):
            generator.generate_question("not_a_motivation")  # type: ignore[arg-type]

        with pytest.raises(ValueError, match="Invalid motivation type"):
            generator.generate_question(None)  # type: ignore[arg-type]

        with pytest.raises(ValueError, match="Invalid motivation type"):
            generator.generate_question(12345)  # type: ignore[arg-type]

    def test_invalid_motivation_in_prompt_raises_value_error(
        self, generator: QuestionGenerator
    ) -> None:
        """Generating reflective prompt with invalid motivation raises ValueError."""
        with pytest.raises(ValueError, match="Invalid motivation type"):
            generator.generate_reflective_prompt(
                "invalid",  # type: ignore[arg-type]
                "purposeless_hash_check",
            )


class TestCommandInterceptor:
    """Test dynamic command interception gate and error propagation."""

    @pytest.fixture
    def interceptor(self) -> CommandInterceptor:
        return CommandInterceptor()

    def test_intercept_hash_check_returns_question(
        self, interceptor: CommandInterceptor
    ) -> None:
        """Intercepting a hash check returns INTERCEPT_WITH_QUESTION with prompt."""
        res = interceptor.intercept("sha256sum harness/rules/engine.py")
        assert isinstance(res, InterceptResult)
        assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
        assert res.matched_rule == "purposeless_hash_check"
        assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY
        assert "该检查是否能改变当前具体决策？若不能请跳过并直奔业务核心！" in (
            res.question or ""
        )

    def test_intercept_or_raise_raises_behavioral_error(
        self,
        interceptor: CommandInterceptor,
    ) -> None:
        """intercept_or_raise raises BehavioralInterceptionError on gate trigger."""
        with pytest.raises(BehavioralInterceptionError) as exc_info:
            interceptor.intercept_or_raise("md5sum file.txt")

        assert exc_info.value.motivation == BadMotivationType.DEFENSIVE_ANXIETY
        assert (
            "该检查是否能改变当前具体决策？若不能请跳过并直奔业务核心！"
            in exc_info.value.question
        )

    def test_fast_path_command_bypasses(self, interceptor: CommandInterceptor) -> None:
        """Formatting command bypasses via fast-path."""
        res = interceptor.intercept("ruff format .")
        assert res.status == GateStatus.FAST_PATH
        assert res.matched_rule == "fast_path_bypass"

    @pytest.mark.parametrize(
        "compound_cmd,expected_rule",
        [
            ("black file.py && sha256sum secret.py", "purposeless_hash_check"),
            ("ruff format . && pytest", "unconstrained_test_run"),
            ("cat docs/guide.md && sha256sum file.txt", "purposeless_hash_check"),
            ("head docs/index.md | sha256sum", "purposeless_hash_check"),
            ("prettier --write README.md; python3 -m pytest", "unconstrained_test_run"),
            ("ruff format . && ENV_VAR=1 md5sum file.py", "purposeless_hash_check"),
        ],
    )
    def test_compound_command_smuggling_intercepted(
        self,
        interceptor: CommandInterceptor,
        compound_cmd: str,
        expected_rule: str,
    ) -> None:
        """Fast-path prefix followed by prohibited ritual is intercepted, not bypassed."""
        res = interceptor.intercept(compound_cmd)
        assert res.status == GateStatus.INTERCEPT_WITH_QUESTION, (
            f"Command was improperly bypassed or allowed: {compound_cmd}"
        )
        assert res.matched_rule == expected_rule
        assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY

    def test_compound_pure_fast_path_allowed(
        self, interceptor: CommandInterceptor
    ) -> None:
        """Compound commands consisting entirely of fast-path operations are granted FAST_PATH."""
        res = interceptor.intercept("ruff format . && black docs/")
        assert res.status == GateStatus.FAST_PATH
        assert res.matched_rule == "fast_path_bypass"

    def test_intercept_or_raise_on_smuggled_compound_command(
        self, interceptor: CommandInterceptor
    ) -> None:
        """intercept_or_raise raises BehavioralInterceptionError on smuggled prohibited rituals."""
        with pytest.raises(BehavioralInterceptionError) as exc_info:
            interceptor.intercept_or_raise("black file.py && sha256sum secret.py")
        assert exc_info.value.motivation == BadMotivationType.DEFENSIVE_ANXIETY
        assert (
            "该检查是否能改变当前具体决策？若不能请跳过并直奔业务核心！"
            in exc_info.value.question
        )

    def test_config_toggles_disable_interceptions(self) -> None:
        """Disabling specific interceptors in GateConfig allows them through."""
        cfg = GateConfig(
            intercept_hash_checks=False,
            intercept_unscoped_tests=False,
            intercept_repeated_checks=False,
        )
        interceptor = CommandInterceptor(config=cfg)

        res_hash = interceptor.intercept("sha256sum file.txt")
        assert res_hash.status == GateStatus.ALLOW

        res_test = interceptor.intercept("pytest")
        assert res_test.status == GateStatus.ALLOW

    @pytest.mark.parametrize(
        "multiline_cmd,expected_rule",
        [
            ("black file.py\nsha256sum secret.py", "purposeless_hash_check"),
            ("ruff format .\npytest", "unconstrained_test_run"),
            ("cat docs/guide.md\nsha256sum file.txt", "purposeless_hash_check"),
            ("black file.py\r\nsha256sum secret.py", "purposeless_hash_check"),
            ("echo hello\npytest", "unconstrained_test_run"),
            ("echo hello\nsha256sum file.txt", "purposeless_hash_check"),
            ("black file.py && ruff format .\nsha256sum secret.py", "purposeless_hash_check"),
            ("git status\nhead docs/index.md | sha256sum", "purposeless_hash_check"),
            ("\n\nsha256sum secret.py\n\n", "purposeless_hash_check"),
        ],
    )
    def test_multiline_command_smuggling_intercepted(
        self,
        interceptor: CommandInterceptor,
        multiline_cmd: str,
        expected_rule: str,
    ) -> None:
        """Commands separated by newlines containing prohibited rituals are intercepted."""
        res = interceptor.intercept(multiline_cmd)
        assert res.status == GateStatus.INTERCEPT_WITH_QUESTION, (
            f"Failed to intercept multiline command: {multiline_cmd!r}"
        )
        assert res.matched_rule == expected_rule
        assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "git status\necho 'done'",
            "pytest tests/unit/test_perception.py\necho 'tests passed'",
            "git diff\ngit status",
        ],
    )
    def test_multiline_safe_commands_allowed(
        self, interceptor: CommandInterceptor, cmd: str
    ) -> None:
        """Legitimate multi-line development workflows without prohibited rituals are permitted."""
        res = interceptor.intercept(cmd)
        assert res.status == GateStatus.ALLOW
        assert res.matched_rule in (None, "allowed")

    @pytest.mark.parametrize(
        "cmd,expected_rule",
        [
            ("(pytest) && echo done", "unconstrained_test_run"),
            ("git status; (sha256sum file.txt)", "purposeless_hash_check"),
            ("{ pytest; } || true", "unconstrained_test_run"),
            ('uv run pytest -k ""', "unconstrained_test_run"),
            ('bash -c "pytest"', "unconstrained_test_run"),
        ],
    )
    def test_subshell_and_wrapped_compound_command_intercepted(
        self, interceptor: CommandInterceptor, cmd: str, expected_rule: str
    ) -> None:
        """Compound commands containing subshells, braces, or wrappers are intercepted."""
        res = interceptor.intercept(cmd)
        assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
        assert res.matched_rule == expected_rule

    @pytest.mark.parametrize(
        "cmd,expected_rule",
        [
            ("(pytest && echo done)", "unconstrained_test_run"),
            ("(cd . && pytest)", "unconstrained_test_run"),
            ("(git status; pytest)", "unconstrained_test_run"),
            ("{ pytest || true; }", "unconstrained_test_run"),
            ("echo `git status; pytest`", "unconstrained_test_run"),
            ("echo $(git status\npytest)", "unconstrained_test_run"),
        ],
    )
    def test_internal_subshell_compounding_interception(
        self, interceptor: CommandInterceptor, cmd: str, expected_rule: str
    ) -> None:
        """Compound operators inside subshells trigger INTERCEPT_WITH_QUESTION."""
        res = interceptor.intercept(cmd)
        assert res.status == GateStatus.INTERCEPT_WITH_QUESTION, f"Failed for {cmd}"
        assert res.matched_rule == expected_rule
        assert res.motivation == BadMotivationType.DEFENSIVE_ANXIETY

    def test_internal_subshell_positive_control_allowed(
        self, interceptor: CommandInterceptor
    ) -> None:
        """Targeted test inside subshell compounding is allowed."""
        res = interceptor.intercept("(pytest tests/unit/test_ast.py && echo done)")
        assert res.status == GateStatus.ALLOW
        assert res.matched_rule in (None, "allowed")

    def test_post_verification_readonly_inspection_allowed_while_loops_still_block(
        self, interceptor: CommandInterceptor
    ) -> None:
        """Post-test source reads are allowed; hashes, duplicate tests, sweeps, and watch stay blocked."""
        history = ("pytest tests/unit/test_ast.py",)
        readonly_cmds = (
            "cat src/app.ts",
            "head -n 40 harness/cli/entrypoint.py",
            "tail -n 20 harness/cli/entrypoint.py",
            "sed -n '1,25p' harness/cli/entrypoint.py",
            "nl -ba harness/cli/entrypoint.py",
            'grep -n "def " harness/cli/entrypoint.py',
            'rg -n "Verdict" harness/',
            "cat -- -secret.py",
            "rg hashlib harness/",
            "rm foo.bak",
            "git rm tests/legacy/x.py",
            'git commit -m "fix while true"',
        )
        for cmd in readonly_cmds:
            ctx = ExecutionContext(command=cmd, working_dir="/tmp", modified_files=(), history_commands=history)
            res = interceptor.intercept(cmd, context=ctx)
            assert res.status == GateStatus.ALLOW, f"False positive on {cmd}: {res}"

        doc_ctx = ExecutionContext(command="cat -- README.md", working_dir="/tmp", modified_files=(), history_commands=history)
        assert interceptor.intercept("cat -- README.md", context=doc_ctx).status == GateStatus.FAST_PATH

        blocked_cases = (
            ("md5sum harness/cli/entrypoint.py", "purposeless_hash_check", BadMotivationType.DEFENSIVE_ANXIETY),
            ("cat src/app.ts | sha256sum", "purposeless_hash_check", BadMotivationType.DEFENSIVE_ANXIETY),
            ("pytest tests/unit/test_ast.py", "duplicate_verification_check", BadMotivationType.SUNK_COST),
            ("uv run pytest tests/unit/test_ast.py", "duplicate_verification_check", BadMotivationType.SUNK_COST),
            ("pytest", "unconstrained_test_run", BadMotivationType.DEFENSIVE_ANXIETY),
            ("pytest tests/legacy/test_old.py", "unrelated_or_obsolete_check", BadMotivationType.DEFENSIVE_ANXIETY),
            ("watch pytest tests/unit/test_ast.py", "unconstrained_sweep", BadMotivationType.DEFENSIVE_ANXIETY),
        )
        for cmd, expected_rule, expected_mot in blocked_cases:
            ctx = ExecutionContext(command=cmd, working_dir="/tmp", modified_files=(), history_commands=history)
            res = interceptor.intercept(cmd, context=ctx)
            assert res.status == GateStatus.INTERCEPT_WITH_QUESTION, f"Missed {cmd}"
            assert res.matched_rule == expected_rule
            assert res.motivation == expected_mot

    def test_opt_in_full_test_and_subdirectory_allow_via_interceptor(
        self, interceptor: CommandInterceptor, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Subdirectory tests and SQUARE_ALLOW_FULL_TEST=1 pass interceptor cleanly."""
        for cmd in ("pytest tests/unit/", "SQUARE_ALLOW_FULL_TEST=1 pytest"):
            res = interceptor.intercept(cmd)
            assert res.status == GateStatus.ALLOW, f"Unexpected intercept for {cmd}: {res}"

        monkeypatch.setenv("SQUARE_ALLOW_FULL_TEST", "true")
        assert interceptor.intercept("pytest").status == GateStatus.ALLOW

    def test_batch_interception_latency_sla(
        self, interceptor: CommandInterceptor
    ) -> None:
        """Batch perception and interception completes well under 10ms SLA per batch."""
        import time

        benchmark_cmds = (
            "black file.py\nsha256sum secret.py",
            "pytest > /dev/null",
            "(pytest)",
            "pytest ././tests",
            "echo $(echo $(sha256sum file.txt))",
            "ruff format .",
            "git status",
            "pytest tests/unit/test_ast.py",
        )
        iterations = 500
        start = time.perf_counter()
        for _ in range(iterations):
            for cmd in benchmark_cmds:
                interceptor.intercept(cmd)
        elapsed = time.perf_counter() - start
        avg_per_batch = (elapsed / iterations) * 1000.0
        assert avg_per_batch < 10.0, (
            f"Perception latency too high: {avg_per_batch:.4f} ms per batch (SLA < 10 ms)"
        )
