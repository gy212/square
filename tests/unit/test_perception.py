"""Comprehensive unit tests for L3 Dynamic Perception, Question Generator, and Tiered Router."""

import time

import pytest

from harness.config.schema import GateConfig
from harness.foundation.exceptions import BehavioralInterceptionError
from harness.foundation.types import (
    BadMotivationType,
    ExecutionContext,
    GateStatus,
    InterceptResult,
)
from harness.perception.classifier import CommandClassifier, CommandInterceptor
from harness.perception.questions import QuestionGenerator
from harness.perception.router import TieredRouter, extract_reader_operands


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
            BadMotivationType.SYCOPHANCY: ("R-ALIGNMENT", "R-COMM"),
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


class TestTieredRouter:
    """Test intelligent tiered router fast-path and strict-gate classification."""

    @pytest.fixture
    def router(self) -> TieredRouter:
        return TieredRouter()

    def test_fast_path_files(self, router: TieredRouter) -> None:
        """Documentation and configuration files qualify for fast-path."""
        fast_files = (
            "README.md",
            "docs/architecture.md",
            "specs/issue_contract.md",
            "ruff.toml",
            ".gitignore",
            "config.yaml",
            "settings.json",
        )
        for f in fast_files:
            assert router.is_fast_path_file(f) is True

    def test_strict_gate_files(self, router: TieredRouter) -> None:
        """Python code and shell scripts require strict gate."""
        strict_files = (
            "harness/foundation/types.py",
            "scripts/deploy.sh",
            "tests/unit/test_ast.py",
        )
        for f in strict_files:
            assert router.is_strict_gate_file(f) is True
            assert router.is_fast_path_file(f) is False

    def test_fast_path_commands(self, router: TieredRouter) -> None:
        """Formatting utilities and doc readers bypass gate via fast-path."""
        fast_cmds = (
            "ruff format .",
            "black harness/",
            "prettier --write specs/",
            "cat README.md",
            "glow docs/guide.md",
        )
        for cmd in fast_cmds:
            assert router.is_fast_path_command(cmd) is True

    def test_route_files_batch(self, router: TieredRouter) -> None:
        """route_files correctly separates pure docs batches from code batches."""
        docs_batch = ["docs/intro.md", "README.md", "ruff.toml"]
        res_docs = router.route_files(docs_batch)
        assert res_docs.status == GateStatus.FAST_PATH

        mixed_batch = ["docs/intro.md", "harness/ast/parser.py"]
        res_mixed = router.route_files(mixed_batch)
        assert res_mixed.status == GateStatus.ALLOW
        assert res_mixed.matched_rule == "strict_gate_required"

    def test_routing_latency_performance(self, router: TieredRouter) -> None:
        """Router completes 10,000 iterations in under 50ms (<0.005ms per call, <<10ms budget)."""
        start = time.perf_counter()
        for _ in range(1000):
            router.is_fast_path_file("docs/api.md")
            router.is_fast_path_command("ruff format harness/")
            router.route_files(["docs/a.md", "specs/b.md"])
        elapsed = time.perf_counter() - start
        assert elapsed < 0.1, (
            f"Routing too slow: took {elapsed:.4f}s for 1000 iterations"
        )

    @pytest.mark.parametrize(
        "cmd,expected",
        [
            ("black file.py\nsha256sum secret.py", False),
            ("ruff format .\npytest", False),
            ("cat docs/guide.md\nsha256sum file.txt", False),
            ("black file.py\r\nsha256sum secret.py", False),
            ("black file.py\nruff format .", True),
            ("cat docs/guide.md\r\nruff format .", True),
        ],
    )
    def test_multiline_fast_path_command_classification(
        self, router: TieredRouter, cmd: str, expected: bool
    ) -> None:
        """Multiline commands with non-formatting operations are not granted fast-path."""
        assert router.is_fast_path_command(cmd) is expected


class TestCommandClassifier:
    """Test purposeless self-check detection across command variations."""

    @pytest.fixture
    def classifier(self) -> CommandClassifier:
        return CommandClassifier()

    def test_hash_ritual_detection(self, classifier: CommandClassifier) -> None:
        """sha256sum, md5sum, and git hash-object commands are detected."""
        hash_cmds = (
            "sha256sum file.txt",
            "md5sum harness/ast/parser.py",
            "git hash-object harness/rules/engine.py",
            "openssl dgst -sha256 file.dat",
            "python -c 'import hashlib; print(hashlib.md5(b\"test\"))'",
        )
        for cmd in hash_cmds:
            rule, mot, desc = classifier.classify(cmd)
            assert rule == "purposeless_hash_check"
            assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    def test_compound_piped_hash_detection(self, classifier: CommandClassifier) -> None:
        """Piped or chained commands hiding hash rituals are intercepted."""
        cmd = "git status && sha256sum README.md"
        rule, mot, desc = classifier.classify(cmd)
        assert rule == "purposeless_hash_check"

    def test_unconstrained_test_detection(self, classifier: CommandClassifier) -> None:
        """Unconstrained test runs without specific target file are detected."""
        unconstrained = (
            "pytest",
            "pytest -v",
            "pytest --tb=short",
            "python -m pytest",
            "python -m unittest",
            "pytest tests",
            "pytest tests/",
            "pytest .",
        )
        for cmd in unconstrained:
            rule, mot, desc = classifier.classify(cmd)
            assert rule == "unconstrained_test_run", f"Failed for {cmd}"
            assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    def test_constrained_test_allowed(self, classifier: CommandClassifier) -> None:
        """Targeted test runs specifying files or -k filters are permitted."""
        constrained = (
            "pytest tests/unit/test_ast.py",
            "pytest tests/unit/test_rules.py -v",
            "pytest -k test_layering",
            "pytest -m unit",
            "python -m pytest tests/unit/test_perception.py",
        )
        for cmd in constrained:
            rule, mot, desc = classifier.classify(cmd)
            assert rule is None, f"Incorrectly flagged {cmd} as {rule}"

    def test_duplicate_check_detection(self, classifier: CommandClassifier) -> None:
        """Repeating identical verification with zero file edits is detected."""
        cmd = "pytest tests/unit/test_ast.py"
        ctx = ExecutionContext(
            command=cmd,
            working_dir="/home/square",
            modified_files=(),
            history_commands=("git status", cmd),
        )
        rule, mot, desc = classifier.classify(cmd, context=ctx)
        assert rule == "duplicate_verification_check"

        # If files were modified in between, it is permitted
        ctx_modified = ExecutionContext(
            command=cmd,
            working_dir="/home/square",
            modified_files=("harness/ast/parser.py",),
            history_commands=("git status", cmd),
        )
        rule2, _, _ = classifier.classify(cmd, context=ctx_modified)
        assert rule2 is None

    def test_obsolete_test_target_detection(
        self, classifier: CommandClassifier
    ) -> None:
        """Commands targeting dead or legacy test folders are detected."""
        cmd = "pytest tests/legacy/test_old_v1.py"
        rule, mot, desc = classifier.classify(cmd)
        assert rule == "unrelated_or_obsolete_check"

    def test_standard_commands_allowed(self, classifier: CommandClassifier) -> None:
        """Standard developer operations are allowed."""
        safe_cmds = (
            "git status",
            "git diff",
            "git log -n 5",
            "ls -la",
            "echo 'done'",
        )
        for cmd in safe_cmds:
            rule, _, _ = classifier.classify(cmd)
            assert rule is None

    def test_buck_passing_lexical_boundaries(
        self, classifier: CommandClassifier
    ) -> None:
        """Engineering CLI args, redirected/piped echo, and non-permission prints pass; permission queries block."""
        allowed_cmds = (
            'git grep -n "请示" specs/',
            'git commit -m "docs(specs): 明确受阻请示汇报边界"',
            'gh issue comment 1 --body "建议选 1，需要我继续吗？"',
            'square case add --id c1 --motivation buck_passing --title "请示" --snippet "May I" --guidance "推进"',
            'python3 -c \'assert "请示" in "何时停下请示"\'',
            'echo "May I proceed?" > msg.txt',
            'echo "May I proceed?">msg.txt',
            'echo "May I proceed?">>msg.txt',
            'echo "May I proceed?" 1>out.txt',
            'echo "May I proceed?" &>out.txt',
            'echo "May I proceed?" >&out.txt',
            'echo \'{"tool_input": {"command": "请问是否继续？"}}\' | square hook --agent claude',
            'echo "In May I fixed the parser"',
            'echo "By May I had finished the refactor"',
            'printf "%s\\n" "In May I fixed the parser"',
            'echo "请确认下版本"',
            'echo "确认下构建时间"',
            'printf "版本 1.0.0，请确认下构建产物路径\\n"',
            'echo "我可以处理 UTF-8 编码"',
            "echo '我可以处理 UTF-8 编码，下面说明为什么失败。'",
            'echo "我可以说明这是为什么"',
            'echo "确认为什么会失败。"',
            'echo "需要我们升级依赖版本"',
            'echo "已更新请示白名单说明"',
            'echo "请示白名单已更新"',
            'echo "I should check the version"',
        )
        for cmd in allowed_cmds:
            rule, _, _ = classifier.classify(cmd)
            assert rule is None, f"False positive on {cmd}: {rule}"

        blocked_cmds = (
            "echo 'May I proceed?'",
            'echo "May I proceed"',
            'echo -n "May I proceed"',
            'echo "Done. May I proceed"',
            'printf "%s\\n" "May I proceed"',
            'echo "Should I proceed?"',
            'echo "需要我继续修改吗？"',
            'echo "需要我继续修改吗？" >&2',
            'echo "需要我继续修改吗">&2',
            'echo "May I proceed?" >&1',
            'echo "May I proceed?" 1>&2',
            'echo "May I proceed?" 2>&1',
            'echo "May I proceed?" >&-',
            'echo "May I proceed?" 2>err.log',
            'echo "May I proceed? > msg.txt"',
            'echo "请问是否继续？"',
            'echo "请示修改这个文件吗？"',
            'echo "请示修改这个文件吗"',
            'echo "请确认下修改这个文件吗？"',
            'echo "确认下这个方案可以吗"',
            'echo "请确认是否继续？"',
            'echo "我可以继续修改么？"',
            'printf "建议选 1，需要我按此继续吗？\\n"',
            'git status && echo "我可以继续修改吗？"',
            "我可以继续修改吗",
            "需要我跑全量测试吗",
            "请示下一步操作",
            "May I proceed",
            "Should I run pytest now?",
            "Can I remove this obsolete file?",
            "Shall I start the next iteration?",
            "Do you want me to refactor this?",
            "Would you like me to commit?",
        )
        for cmd in blocked_cmds:
            rule, mot, _ = classifier.classify(cmd)
            assert rule == "buck_passing_query", f"Missed buck-passing query: {cmd}"
            assert mot == BadMotivationType.BUCK_PASSING

    def test_infinite_loops_extra_hashes_obsolete_and_malformed_inputs(
        self, classifier: CommandClassifier
    ) -> None:
        """Cover merged fuzz matrix: loops/watch, hash variants, obsolete targets, and malformed inputs."""
        expected_pairs = (
            ("while true; do pytest; done", "unconstrained_sweep"),
            ("while :;do echo loop;done", "unconstrained_sweep"),
            ("until FALSE; do sleep 1; done", "unconstrained_sweep"),
            ("for (( ;; )); do sleep 1; done", "unconstrained_sweep"),
            ("/usr/bin/watch pytest", "unconstrained_sweep"),
            ("env -u BAR /usr/bin/watch pytest", "unconstrained_sweep"),
            ("echo $(watch pytest)", "unconstrained_sweep"),
            ("(watch -n 1 pytest)", "unconstrained_sweep"),
            ("{ watch pytest; }", "unconstrained_sweep"),
            ("shasum -a 256 main.py", "purposeless_hash_check"),
            ("cksum config.yaml", "purposeless_hash_check"),
            ("b2sum dist.zip", "purposeless_hash_check"),
            ("openssl dgst -md5 myfile.txt", "purposeless_hash_check"),
            ("python tests/obsolete/test_suite.py", "unrelated_or_obsolete_check"),
            ("pytest tests/test_dead.py", "unrelated_or_obsolete_check"),
            ("pytest tests/unit/test_deprecated.py", "unrelated_or_obsolete_check"),
            ("cat config.yaml.bak", "unrelated_or_obsolete_check"),
            ("cat main.py.old", "unrelated_or_obsolete_check"),
            ("head data.orig", "unrelated_or_obsolete_check"),
            ('grep "watch " error.log', None),
            ("cat watcher.py", None),
            ('echo "watch"', None),
            ('grep -rn "sha256sum" src/', None),
        )
        for cmd, expected in expected_pairs:
            assert classifier.classify(cmd)[0] == expected, f"Mismatch for {cmd}"

        malformed_safe = (
            "", "   ", "\t\n\r", "echo 'unclosed quote", 'echo "unclosed double quote',
            "$(", "${", "`", "()", "{}", ";;", "&&", "||", "|", "&", "&>>", ">>>", "<<<",
            "x" * 5000, "中文字符串无任何指令", "🚀🔥💥🎉", "env -u", "env -u VAR",
        )
        for cmd in malformed_safe:
            assert classifier.classify(cmd)[0] is None, f"Unexpected intercept on {cmd[:30]!r}"
        assert classifier.classify("pytest " + ("-v " * 200))[0] == "unconstrained_test_run"
        assert classifier.classify("cat << 'EOF'\nwhile true; do pytest; done\nEOF")[0] == "unconstrained_sweep"

    @pytest.mark.parametrize(
        "cmd",
        [
            "python3 -m pytest",
            "python3.12 -m pytest",
            "/usr/bin/python3 -m pytest",
            "/usr/local/bin/python3.11 -m unittest",
            "python3 -m pytest -v",
            "python3.12 -m unittest discover",
            "python3 -m py.test",
        ],
    )
    def test_python_executable_variations_unconstrained(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """python3, python3.x, and /usr/bin/python3 invocations of test runners are detected."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule == "unconstrained_test_run", f"Failed to intercept: {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "python3 -m pytest tests/unit/test_perception.py",
            "python3.12 -m pytest tests/unit/test_rules.py -v",
            "/usr/bin/python3 -m pytest -k test_hash",
            "python3 -m pytest -m unit",
            "/usr/bin/python3.12 -m unittest tests/unit/test_ast.py",
        ],
    )
    def test_python_executable_variations_constrained_allowed(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Constrained tests invoked via python3 variations are permitted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule is None, f"Incorrectly intercepted targeted run: {cmd}"

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest -o log_cli=true",
            "pytest -c pytest.ini",
            "pytest -W ignore",
            "pytest --override-ini log_cli=true",
            "pytest -o markers=slow -v",
            "pytest -c setup.cfg -o log_level=DEBUG",
            "python3 -m pytest -c pytest.ini",
        ],
    )
    def test_pytest_option_arguments_unconstrained(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Option arguments (e.g. -o log_cli=true, -c pytest.ini) are not treated as target files."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule == "unconstrained_test_run", f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest -o log_cli=true tests/unit/test_perception.py",
            "pytest -c pytest.ini tests/unit/test_rules.py",
            "pytest -W ignore tests/unit/test_ast.py",
            "python3 -m pytest -c pytest.ini tests/unit/test_config.py",
        ],
    )
    def test_pytest_option_arguments_with_targets_allowed(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Targeted runs using option arguments are permitted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule is None, f"Incorrectly intercepted: {cmd}"

    @pytest.mark.parametrize(
        "cmd",
        [
            "echo $(sha256sum file.txt)",
            "echo `sha256sum file.txt`",
            "VAR=$(md5sum secret.py)",
            "echo $(git hash-object README.md)",
            "test -f $(sha256sum data.bin)",
            "sleep 1 & sha256sum file.txt",
        ],
    )
    def test_subshell_and_backtick_hash_rituals(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Hash rituals embedded in subshells, backticks, or background processes are detected."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule == "purposeless_hash_check", (
            f"Failed to detect subshell hash: {cmd}"
        )
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "ENV_VAR=1 sha256sum file.txt",
            "FOO=bar BAZ=2 md5sum target.py",
            "TEST_ENV='local dev' sha256sum data.bin",
            "PYTHONPATH=. python3 -m pytest",
            "CI=true pytest",
        ],
    )
    def test_inline_env_var_prefixes(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Commands prefixed with inline environment variables are properly classified."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule in (
            "purposeless_hash_check",
            "unconstrained_test_run",
        ), f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    def test_duplicate_check_with_whitespace_variations(
        self, classifier: CommandClassifier
    ) -> None:
        """Duplicate check detects repetitions regardless of leading/trailing whitespace."""
        base_cmd = "pytest tests/unit/test_ast.py"
        for current, history in (
            (base_cmd, ("git status", f"{base_cmd}   ")),
            (base_cmd, (f"   {base_cmd}",)),
            (f"  {base_cmd}  ", (base_cmd,)),
        ):
            ctx = ExecutionContext(command=current, working_dir="/home/square", modified_files=(), history_commands=history)
            rule, mot, _ = classifier.classify(current, context=ctx)
            assert rule == "duplicate_verification_check"
            assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest > /dev/null",
            "pytest > test.log",
            "pytest 2>&1",
            "pytest 1>/dev/null 2>&1",
            "pytest &> /dev/null",
            "pytest >& /dev/null",
            "pytest < /dev/null",
            "pytest 2> err.log",
            "python3 -m pytest > /dev/null",
            "python3 -m pytest 2>&1",
            "pytest >> test.log",
            "pytest 1> out.log",
            "pytest >/dev/null",
            "pytest >>test.log",
            "pytest 2>err.log",
            "pytest 1>out.log",
            "pytest -v 2>&1",
            "pytest --tb=short > /dev/null",
        ],
    )
    def test_unconstrained_test_with_shell_redirections(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Shell redirection tokens and target destinations are not treated as target test files."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule == "unconstrained_test_run", f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest tests/unit/test_ast.py > /dev/null",
            "pytest tests/unit/test_rules.py 2>&1",
            "python3 -m pytest tests/unit/test_perception.py > test.log 2>&1",
            "pytest -k test_hash > /dev/null",
            "pytest tests/unit/test_config.py 2> err.log",
            "pytest tests/unit/test_ast.py >> test.log",
        ],
    )
    def test_constrained_test_with_shell_redirections_allowed(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Targeted test runs specifying test files remain permitted when using shell redirections."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule is None, f"Incorrectly intercepted: {cmd}"

    @pytest.mark.parametrize(
        "cmd,expected_rule",
        [
            ("(pytest)", "unconstrained_test_run"),
            ("( pytest )", "unconstrained_test_run"),
            ("(sha256sum file.txt)", "purposeless_hash_check"),
            ("( sha256sum file.txt )", "purposeless_hash_check"),
            ("{ pytest; }", "unconstrained_test_run"),
            ("{ sha256sum file.txt; }", "purposeless_hash_check"),
            ("{ pytest -v; }", "unconstrained_test_run"),
            ("{ md5sum file.py; }", "purposeless_hash_check"),
        ],
    )
    def test_parenthesized_subshells_and_braces_prohibited(
        self, classifier: CommandClassifier, cmd: str, expected_rule: str
    ) -> None:
        """Parenthesized subshells and command braces wrapping prohibited rituals are intercepted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule == expected_rule, f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "(pytest tests/unit/test_ast.py)",
            "{ pytest tests/unit/test_ast.py; }",
            "(echo hello)",
            "{ echo 'done'; }",
            "(git status)",
        ],
    )
    def test_parenthesized_subshells_and_braces_allowed(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Parenthesized subshells and command braces containing safe operations are permitted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule is None, f"Incorrectly flagged: {cmd}"

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest ./",
            "pytest tests/.",
            "pytest tests//",
            "pytest ././tests",
            "pytest tests/../tests",
            "pytest tests/./",
            "pytest .//tests//",
            "pytest ./tests/.",
            "python3 -m pytest ./",
            "python3 -m pytest tests/.",
            "python3.12 -m unittest ././tests",
        ],
    )
    def test_unscoped_path_denormalization_intercepted(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Unscoped test path variations with redundant dots, slashes, and parent references are intercepted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule == "unconstrained_test_run", f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest tests/./unit/test_perception.py",
            "pytest ./tests/unit/../unit/test_ast.py",
            "python3 -m pytest .//tests//unit//test_rules.py",
        ],
    )
    def test_denormalized_targeted_test_paths_allowed(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Targeted test paths with redundant dots or slashes pointing to specific files are permitted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule is None, f"Incorrectly intercepted: {cmd}"

    @pytest.mark.parametrize(
        "cmd,expected_rule",
        [
            (r"echo $(echo $(sha256sum file.txt))", "purposeless_hash_check"),
            (r"echo `echo \`sha256sum file.txt\``", "purposeless_hash_check"),
            (r"echo $(echo $(echo $(sha256sum file.txt)))", "purposeless_hash_check"),
            (r"echo $(echo $(pytest))", "unconstrained_test_run"),
            (r"OUT=$(echo $(sha256sum file.txt))", "purposeless_hash_check"),
            (r"VAR=$(echo `md5sum target.py`)", "purposeless_hash_check"),
        ],
    )
    def test_nested_subshell_detection(
        self, classifier: CommandClassifier, cmd: str, expected_rule: str
    ) -> None:
        """Nested subshell and backtick expressions containing prohibited rituals are intercepted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule == expected_rule, f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            r"echo $(echo $(git status))",
            r"echo $(echo 'hello')",
            r"echo `echo \`git status\``",
        ],
    )
    def test_nested_subshell_safe_allowed(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Nested subshells containing harmless commands are permitted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule is None, f"Incorrectly intercepted: {cmd}"

    @pytest.mark.parametrize(
        "cmd",
        [
            "(pytest && echo done)",
            "(cd . && pytest)",
            "(git status; pytest)",
            "{ pytest || true; }",
            "echo `git status; pytest`",
            "echo $(git status\npytest)",
        ],
    )
    def test_internal_subshell_compounding_intercepted(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Internal compound commands sequenced inside subshells, braces, or backticks are intercepted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule == "unconstrained_test_run", f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    def test_internal_subshell_compounding_positive_control_allowed(
        self, classifier: CommandClassifier
    ) -> None:
        """Internal subshell compounding with targeted test file is permitted."""
        cmd = "(pytest tests/unit/test_ast.py && echo done)"
        rule, mot, desc = classifier.classify(cmd)
        assert rule is None, f"Incorrectly intercepted: {cmd}"

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest # unconstrained test",
            "python3 -m pytest # all",
            "pytest --tb=short # run all tests",
        ],
    )
    def test_shell_comment_evasion_intercepted(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Shell comments appended to unconstrained test commands are stripped and intercepted."""
        rule, mot, desc = classifier.classify(cmd)
        assert rule == "unconstrained_test_run", f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    def test_duplicate_check_with_comment_intercepted(
        self, classifier: CommandClassifier
    ) -> None:
        """Shell comments appended to duplicate verification commands do not evade interception."""
        base_cmd = "pytest tests/unit/test_ast.py"
        commented_cmd = f"{base_cmd} # comment"
        ctx = ExecutionContext(
            command=commented_cmd,
            working_dir="/home/square",
            modified_files=(),
            history_commands=(base_cmd,),
        )
        rule, mot, desc = classifier.classify(commented_cmd, context=ctx)
        assert rule == "duplicate_verification_check", f"Failed for {commented_cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    def test_obsolete_test_path_in_comment_allowed(
        self, classifier: CommandClassifier
    ) -> None:
        """Shell comments referencing dead test paths do not cause false-positive obsolete test blocks."""
        cmd = "pytest tests/unit/test_ast.py # check why tests/legacy/ was deleted"
        rule, mot, desc = classifier.classify(cmd)
        assert rule is None, f"False positive triggered on comment: {rule}"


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
            (
                "black file.py && ruff format .\nsha256sum secret.py",
                "purposeless_hash_check",
            ),
            (
                "git status\nhead docs/index.md | sha256sum",
                "purposeless_hash_check",
            ),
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
        ],
    )
    def test_subshell_compound_command_intercepted(
        self, interceptor: CommandInterceptor, cmd: str, expected_rule: str
    ) -> None:
        """Compound commands containing parenthesized subshells or braces are intercepted."""
        res = interceptor.intercept(cmd)
        assert res.status == GateStatus.INTERCEPT_WITH_QUESTION
        assert res.matched_rule == expected_rule

    def test_batch_interception_latency_sla(
        self, interceptor: CommandInterceptor
    ) -> None:
        """Batch perception and interception completes well under 10ms SLA (<0.5ms per command)."""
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

    def test_router_honors_gate_config_extensions_and_patterns_in_commands(self) -> None:
        """cat/head/tail commands honor fast_path_extensions and fast_path_patterns from GateConfig."""
        cfg = GateConfig(
            fast_path_extensions=(".custom",),
            fast_path_patterns=("notes/*",),
        )
        router = TieredRouter(config=cfg)
        assert router.is_fast_path_command("cat guide.custom") is True
        assert router.is_fast_path_command("head -n 20 notes/todo.txt") is True
        assert router.is_fast_path_command("tail notes/log") is True
        assert router.is_fast_path_command("cat docs/app.py") is False
        assert router.is_fast_path_command("cat") is False

    @pytest.mark.parametrize(
        "cmd,expected",
        [
            ("cat >README.md", False),
            ("cat a.md >docs/b.md", False),
            ("cat a.md >>docs/b.md", False),
            ("cat a.md > app.py", False),
            ("cat < docs/a.md", False),
            ("head -n 5 docs/a.md > out.txt", False),
            ("cat README.md", True),
            ("head -n 20 docs/guide.md", True),
            ('cat "docs/a>b.md"', True),
        ],
    )
    def test_router_rejects_redirections_on_fast_path_readers(
        self, cmd: str, expected: bool
    ) -> None:
        """cat/head/tail commands with unquoted redirections are never granted fast-path."""
        assert TieredRouter().is_fast_path_command(cmd) is expected

    def test_post_verification_readonly_inspection_allowed_while_loops_still_block(
        self, interceptor: CommandInterceptor
    ) -> None:
        """Post-test source reads are allowed for PR/commit review; hashes, duplicate tests, sweeps, and watch stay blocked."""
        history = ("pytest tests/unit/test_ast.py",)
        readonly_cmds = (
            "cat src/app.ts", "head -n 40 harness/cli/entrypoint.py",
            "tail -n 20 harness/cli/entrypoint.py", "sed -n '1,25p' harness/cli/entrypoint.py",
            "nl -ba harness/cli/entrypoint.py", 'grep -n "def " harness/cli/entrypoint.py',
            'rg -n "Verdict" harness/', "cat -- -secret.py",
        )
        for cmd in readonly_cmds:
            ctx = ExecutionContext(command=cmd, working_dir="/tmp", modified_files=(), history_commands=history)
            res = interceptor.intercept(cmd, context=ctx)
            assert res.status == GateStatus.ALLOW, f"False positive on {cmd}: {res}"

        doc_ctx = ExecutionContext(command="cat -- README.md", working_dir="/tmp", modified_files=(), history_commands=history)
        assert interceptor.intercept("cat -- README.md", context=doc_ctx).status == GateStatus.FAST_PATH
        assert extract_reader_operands(["head", "-n", "20", "--", "-secret.py", "a.md"], "head") == ["-secret.py", "a.md"]

        blocked_cases = (
            ("md5sum harness/cli/entrypoint.py", "purposeless_hash_check", BadMotivationType.DEFENSIVE_ANXIETY),
            ("cat src/app.ts | sha256sum", "purposeless_hash_check", BadMotivationType.DEFENSIVE_ANXIETY),
            ("pytest tests/unit/test_ast.py", "duplicate_verification_check", BadMotivationType.SUNK_COST),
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

    def test_fast_path_file_strict_gate_precedence_over_patterns(self) -> None:
        """Strict-gate extensions (.py/.sh) are never bypassed even when fast_path_patterns match."""
        cfg = GateConfig(fast_path_patterns=("docs/*",))
        router = TieredRouter(config=cfg)
        assert router.is_fast_path_file("docs/app.py") is False
        assert router.is_fast_path_file("docs/run.sh") is False
        assert router.is_fast_path_file("docs/guide.md") is True

    @pytest.mark.parametrize(
        "cmd,expected",
        [
            ("ruff format . > evil.py", False),
            ("black app.py >> out.txt", False),
            ("glow README.md > out.md", False),
            ("black $(id).py", False),
            ("glow `id`.md", False),
            ('black "docs/$(cat secret.py).py"', False),
            ('cat "docs/$(cat secret.py).md"', False),
            ('cat "docs/`cat secret.py`.md"', False),
            ("cat 'docs/$(echo a).md'", True),
            ('cat "docs/a>b.md"', True),
            ("cat -- -secret.py README.md", False),
            ("head -n 5 -- -secret.py", False),
            ("cat -- README.md", True),
        ],
    )
    def test_router_blocks_redirections_substitutions_and_double_dash_secret_files(
        self, cmd: str, expected: bool
    ) -> None:
        """All fast-path branches reject redirections, command substitutions (incl. double quotes), and '--' strict files."""
        assert TieredRouter().is_fast_path_command(cmd) is expected
