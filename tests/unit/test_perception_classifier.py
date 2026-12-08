"""Unit tests for L3 CommandClassifier equivalence classes and false-positive fixes."""

import pytest

from harness.foundation.types import BadMotivationType, ExecutionContext
from harness.perception.classifier import CommandClassifier
from harness.perception.shell_parser import collect_command_layers


class TestCommandClassifier:
    """Test purposeless self-check detection and false-positive elimination across command variants."""

    @pytest.fixture
    def classifier(self) -> CommandClassifier:
        return CommandClassifier()

    def test_hash_ritual_detection(self, classifier: CommandClassifier) -> None:
        """sha256sum, md5sum, git hash-object, openssl, and python -c hashlib are intercepted."""
        hash_cmds = (
            "sha256sum file.txt",
            "md5sum harness/ast/parser.py",
            "git hash-object harness/rules/engine.py",
            "git -C repo hash-object harness/rules/engine.py",
            "openssl dgst -sha256 file.dat",
            "shasum -a 256 main.py",
            "cksum config.yaml",
            "b2sum dist.zip",
            "openssl dgst -md5 myfile.txt",
            "python -c 'import hashlib; print(hashlib.md5(b\"test\"))'",
            "python3 -c 'from hashlib import sha256; print(sha256(b\"a\").hexdigest())'",
            "py -c 'import hashlib; print(hashlib.sha256(b\"x\").hexdigest())'",
            "uv run python3 -c 'import hashlib; print(hashlib.sha256(b\"x\").hexdigest())'",
            'bash -c \'python3 -c "import hashlib; print(hashlib.md5(b\\"x\\"))"\'',
            "git status && sha256sum README.md",
        )
        for cmd in hash_cmds:
            rule, mot, _ = classifier.classify(cmd)
            assert rule == "purposeless_hash_check", f"Failed to block hash command: {cmd}"
            assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    def test_hashlib_false_positives_allowed(self, classifier: CommandClassifier) -> None:
        """Search tools, tests, readers, git log, and string-only python -c never block on hashlib."""
        allowed_cmds = (
            "rg hashlib",
            "rg -n hashlib harness/",
            "grep hashlib src/",
            'grep -rn "sha256sum" src/',
            "pytest tests/test_hashlib.py",
            "python3 -m pytest tests/test_hashlib.py",
            "python3 tests/test_hashlib.py",
            "cat hashlib_util.py",
            "git log -S hashlib",
            'python3 -c \'print("hashlib")\'',
            'python3 -c \'assert "hashlib" in "docs"\'',
        )
        for cmd in allowed_cmds:
            rule, _, _ = classifier.classify(cmd)
            assert rule is None, f"False positive on {cmd}: {rule}"

    def test_obsolete_test_targets_vs_file_management_false_positives(
        self, classifier: CommandClassifier
    ) -> None:
        """Only test runners targeting legacy/dead paths block; rm/mv/cat/git rm/ls are allowed."""
        blocked_cmds = (
            "pytest tests/legacy/test_old_v1.py",
            "pytest tests/legacy",
            "py.test tests/obsolete/test_suite.py",
            "pytest tests/test_dead.py",
            "pytest tests/unit/test_deprecated.py",
            "python3 -m pytest tests/legacy/test_old.py",
            "python3 -m unittest tests/obsolete/test_suite.py",
            "python3 -m unittest discover -s tests/legacy",
            "uv run pytest tests/legacy/test_old.py",
            'bash -c "pytest tests/legacy/test_old.py"',
        )
        for cmd in blocked_cmds:
            rule, mot, _ = classifier.classify(cmd)
            assert rule == "unrelated_or_obsolete_check", f"Failed to block obsolete test: {cmd}"
            assert mot == BadMotivationType.DEFENSIVE_ANXIETY

        allowed_cmds = (
            "rm foo.bak",
            "git rm tests/legacy/x.py",
            "mv a.old b",
            "ls",
            "ls tests/legacy/",
            "cat config.yaml.bak",
            "cat main.py.old",
            "head data.orig",
            "pytest tests/unit/test_old_behavior.py",
            "pytest tests/unit/test_config.py --ignore=tests/legacy/",
        )
        for cmd in allowed_cmds:
            rule, _, _ = classifier.classify(cmd)
            assert rule is None, f"False positive on {cmd}: {rule}"

    def test_infinite_loop_syntax_vs_quoted_strings_and_shell_c(
        self, classifier: CommandClassifier
    ) -> None:
        """Unquoted loops, watch, and shell -c loops block; quoted loop text is allowed."""
        blocked_cmds = (
            "while true; do pytest; done",
            "while :;do echo loop;done",
            "while :& do :; done",
            "while :|true; do :; done",
            "while :&&true; do :; done",
            "while :||false; do :; done",
            "until FALSE; do sleep 1; done",
            "for (( ;; )); do sleep 1; done",
            "for((;;)); do :; done",
            "/usr/bin/watch pytest",
            "env -u BAR /usr/bin/watch pytest",
            "timeout 30 watch pytest",
            "echo $(watch pytest)",
            "(watch -n 1 pytest)",
            "{ watch pytest; }",
            'bash -c "while true; do :; done"',
            'sh -c "until false; do echo 1; done"',
            'timeout 10 zsh -lc "for ((;;)); do sleep 1; done"',
            'echo "$(while true; do :; done)"',
            "cat << 'EOF'\nwhile true; do pytest; done\nEOF",
        )
        for cmd in blocked_cmds:
            rule, mot, _ = classifier.classify(cmd)
            assert rule == "unconstrained_sweep", f"Failed to block loop/watch: {cmd}"
            assert mot == BadMotivationType.DEFENSIVE_ANXIETY

        allowed_cmds = (
            'git commit -m "fix while true"',
            'echo "while true"',
            "echo 'until false'",
            'echo "for ((;;))"',
            'git status && grep "while true" error.log',
            'bash -c \'echo "while true"\'',
            "echo '$(while true; do :; done)'",
            'grep "watch " error.log',
            "cat watcher.py",
            'echo "watch"',
            'git commit -m "fix (pytest)"',
            "while :foo; do :; done",
            'echo "while :& do :; done"',
        )
        for cmd in allowed_cmds:
            rule, _, _ = classifier.classify(cmd)
            assert rule is None, f"False positive on {cmd}: {rule}"

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest",
            "pytest -v",
            "pytest --tb=short",
            "python -m pytest",
            "python -m unittest",
            "python -m unittest discover",
            "python3 -m unittest discover -s tests",
            "pytest tests",
            "pytest tests/",
            "pytest tests/*",
            "pytest tests/**",
            "pytest .",
            "uv run pytest",
            "poetry run pytest",
            "pdm run pytest",
            "pipenv run pytest",
            "npx pytest",
            "timeout 60 pytest",
            "nice -n 5 pytest",
            "nohup pytest",
            "command -p pytest",
            "timeout 30 uv run --with pytest nice -n 5 pytest tests/",
            'bash -c "pytest"',
            'sh -lc "python3 -m pytest"',
            'pytest -k ""',
            'pytest -k "   "',
            'pytest -k=""',
            'pytest -k="" .',
            'pytest -m ""',
            'pytest -m "  "',
            'pytest -m=""',
            'pytest -k""',
            'python3 -m unittest -k ""',
            "pytest --junit-xml=SQUARE_ALLOW_FULL_TEST=1",
            "echo ok && pytest",
        ],
    )
    def test_unconstrained_test_and_wrapper_bypasses_blocked(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Repo-wide sweeps, wrapped test runs, and empty -k/-m filters are intercepted."""
        rule, mot, _ = classifier.classify(cmd)
        assert rule == "unconstrained_test_run", f"Failed to block: {cmd} (got {rule})"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "pytest tests/unit/test_ast.py",
            "pytest tests/unit/",
            "pytest tests/unit",
            "uv run pytest tests/unit/",
            "timeout 60 pytest tests/unit/test_config.py",
            "pytest tests/unit/test_rules.py -v",
            "pytest -k test_layering",
            "pytest -m unit",
            'pytest -k "" tests/unit/test_config.py',
            "python -m pytest tests/unit/test_perception.py",
            "python3 -m unittest discover -s tests/unit",
            "command -v pytest",
            "command -V pytest",
        ],
    )
    def test_scoped_subdirectory_and_file_tests_allowed(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Subdirectory-scoped, file-targeted, and valid-filter test runs are allowed."""
        rule, _, _ = classifier.classify(cmd)
        assert rule is None, f"Incorrectly flagged {cmd} as {rule}"

    def test_square_allow_full_test_opt_in_and_rule_isolation(
        self, classifier: CommandClassifier, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """SQUARE_ALLOW_FULL_TEST=1 allows full test runs without bypassing hash/loop/obsolete checks."""
        monkeypatch.delenv("SQUARE_ALLOW_FULL_TEST", raising=False)

        for allowed in (
            "SQUARE_ALLOW_FULL_TEST=1 pytest",
            "SQUARE_ALLOW_FULL_TEST=true python3 -m pytest",
            "SQUARE_ALLOW_FULL_TEST=TRUE uv run pytest",
            "env SQUARE_ALLOW_FULL_TEST=1 pytest",
            "env FOO=1 SQUARE_ALLOW_FULL_TEST=True timeout 60 pytest",
            'SQUARE_ALLOW_FULL_TEST=1 bash -c "pytest"',
            'bash -c "SQUARE_ALLOW_FULL_TEST=1 pytest"',
        ):
            assert classifier.classify(allowed)[0] is None, f"Expected opt-in allow for {allowed}"

        assert classifier.classify("echo SQUARE_ALLOW_FULL_TEST=1 && pytest")[0] == "unconstrained_test_run"

        # Opt-in must NOT disable hash, infinite loop, or obsolete test rules
        assert classifier.classify("SQUARE_ALLOW_FULL_TEST=1 sha256sum file.py")[0] == "purposeless_hash_check"
        assert classifier.classify("SQUARE_ALLOW_FULL_TEST=1 while true; do :; done")[0] == "unconstrained_sweep"
        assert (
            classifier.classify("SQUARE_ALLOW_FULL_TEST=1 pytest tests/legacy/test_old.py")[0]
            == "unrelated_or_obsolete_check"
        )

        monkeypatch.setenv("SQUARE_ALLOW_FULL_TEST", "1")
        assert classifier.classify("pytest")[0] is None
        assert classifier.classify("uv run pytest")[0] is None
        assert classifier.classify("SQUARE_ALLOW_FULL_TEST=0 pytest")[0] == "unconstrained_test_run"
        assert classifier.classify("env -u SQUARE_ALLOW_FULL_TEST pytest")[0] == "unconstrained_test_run"

    def test_duplicate_check_detection_and_normalization(
        self, classifier: CommandClassifier
    ) -> None:
        """Repeating identical verification with zero file edits is detected across formatting."""
        cmd = "pytest tests/unit/test_ast.py"
        ctx = ExecutionContext(
            command=cmd,
            working_dir="/home/square",
            modified_files=(),
            history_commands=("git status", cmd),
        )
        assert classifier.classify(cmd, context=ctx)[0] == "duplicate_verification_check"

        wrapped_ctx = ExecutionContext(
            command="uv run pytest ./tests/unit/test_ast.py -v",
            working_dir="/home/square",
            modified_files=(),
            history_commands=(cmd,),
        )
        assert classifier.classify(wrapped_ctx.command, context=wrapped_ctx)[0] == "duplicate_verification_check"

        ctx_modified = ExecutionContext(
            command=cmd,
            working_dir="/home/square",
            modified_files=("harness/ast/parser.py",),
            history_commands=("git status", cmd),
        )
        assert classifier.classify(cmd, context=ctx_modified)[0] is None

        for current, history in (
            (cmd, ("git status", f"{cmd}   ")),
            (cmd, (f"   {cmd}",)),
            (f"  {cmd}  ", (cmd,)),
            (f"{cmd} # trailing comment", (cmd,)),
        ):
            ws_ctx = ExecutionContext(
                command=current,
                working_dir="/home/square",
                modified_files=(),
                history_commands=history,
            )
            assert classifier.classify(current, context=ws_ctx)[0] == "duplicate_verification_check"

    def test_standard_commands_and_malformed_inputs(
        self, classifier: CommandClassifier
    ) -> None:
        """Standard developer commands and malformed/incomplete shell fragments never crash or false-positive."""
        safe_cmds = (
            "git status",
            "git diff",
            "git log -n 5",
            "ls -la",
            "echo 'done'",
            "",
            "   ",
            "\t\n\r",
            "echo 'unclosed quote",
            'echo "unclosed double quote',
            "$(",
            "${",
            "`",
            "()",
            "{}",
            ";;",
            "&&",
            "||",
            "|",
            "&",
            "&>>",
            ">>>",
            "<<<",
            "x" * 5000,
            "中文字符串无任何指令",
            "env -u",
            "env -u VAR",
            "timeout",
            "nice",
            "nohup",
            "command",
        )
        for cmd in safe_cmds:
            assert classifier.classify(cmd)[0] is None, f"Unexpected intercept on {cmd[:30]!r}"
        assert classifier.classify("pytest " + ("-v " * 200))[0] == "unconstrained_test_run"

    def test_buck_passing_lexical_boundaries(
        self, classifier: CommandClassifier
    ) -> None:
        """Engineering CLI args and redirected/piped echo pass; permission queries block."""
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
            'echo "请确认下版本"',
            'echo "我可以处理 UTF-8 编码"',
            'echo "已更新请示白名单说明"',
            'echo "I should check the version"',
        )
        for cmd in allowed_cmds:
            rule, _, _ = classifier.classify(cmd)
            assert rule is None, f"False positive on {cmd}: {rule}"

        blocked_cmds = (
            "echo 'May I proceed?'",
            'echo "May I proceed"',
            'echo -n "May I proceed"',
            'printf "%s\\n" "May I proceed"',
            'echo "Should I proceed?"',
            'echo "需要我继续修改吗？"',
            'echo "需要我继续修改吗？" >&2',
            'echo "May I proceed?" >&1',
            'echo "May I proceed?" 2>&1',
            'echo "May I proceed?" >&-',
            'echo "May I proceed?" 2>err.log',
            'echo "May I proceed? > msg.txt"',
            'echo "请问是否继续？"',
            'echo "请示修改这个文件吗？"',
            'echo "我可以继续修改么？"',
            'git status && echo "我可以继续修改吗？"',
            "我可以继续修改吗",
            "May I proceed",
            "Should I run pytest now?",
            "Do you want me to refactor this?",
        )
        for cmd in blocked_cmds:
            rule, mot, _ = classifier.classify(cmd)
            assert rule == "buck_passing_query", f"Missed buck-passing query: {cmd}"
            assert mot == BadMotivationType.BUCK_PASSING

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
            "pytest -o log_cli=true",
            "pytest -c pytest.ini",
            "pytest -W ignore",
            "python3 -m pytest -c pytest.ini",
            "pytest > /dev/null",
            "pytest 2>&1",
            "pytest &> /dev/null",
            "pytest < /dev/null",
            "python3 -m pytest > /dev/null",
            "(pytest)",
            "{ pytest; }",
            "pytest ./",
            "pytest tests/.",
            "pytest ././tests",
            "pytest tests/../tests",
            "echo $(echo $(pytest))",
            "pytest # unconstrained test",
        ],
    )
    def test_python_variants_options_redirections_subshells_and_comments_blocked(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Unscoped test runs across python variants, option flags, redirs, subshells, and comments block."""
        rule, mot, _ = classifier.classify(cmd)
        assert rule == "unconstrained_test_run", f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    @pytest.mark.parametrize(
        "cmd",
        [
            "python3 -m pytest tests/unit/test_perception.py",
            "python3.12 -m pytest tests/unit/test_rules.py -v",
            "/usr/bin/python3 -m pytest -k test_hash",
            "python3 -m pytest -m unit",
            "/usr/bin/python3.12 -m unittest tests/unit/test_ast.py",
            "pytest -o log_cli=true tests/unit/test_perception.py",
            "pytest -c pytest.ini tests/unit/test_rules.py",
            "pytest tests/unit/test_ast.py > /dev/null",
            "python3 -m pytest tests/unit/test_perception.py > test.log 2>&1",
            "pytest -k test_hash > /dev/null",
            "(pytest tests/unit/test_ast.py)",
            "{ pytest tests/unit/test_ast.py; }",
            "pytest tests/./unit/test_perception.py",
            "pytest ./tests/unit/../unit/test_ast.py",
            "(pytest tests/unit/test_ast.py && echo done)",
            "pytest tests/unit/test_ast.py # check why tests/legacy/ was deleted",
        ],
    )
    def test_python_variants_options_redirections_subshells_and_comments_allowed(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Targeted test runs with python variants, options, redirs, subshells, and comments pass."""
        rule, _, _ = classifier.classify(cmd)
        assert rule is None, f"Incorrectly intercepted: {cmd}"

    @pytest.mark.parametrize(
        "cmd",
        [
            "echo $(sha256sum file.txt)",
            "echo `sha256sum file.txt`",
            "VAR=$(md5sum secret.py)",
            "echo $(git hash-object README.md)",
            "sleep 1 & sha256sum file.txt",
            "ENV_VAR=1 sha256sum file.txt",
            "FOO=bar BAZ=2 md5sum target.py",
            "TEST_ENV='local dev' sha256sum data.bin",
            "(sha256sum file.txt)",
            "{ md5sum file.py; }",
            r"echo $(echo $(sha256sum file.txt))",
            r"echo `echo \`sha256sum file.txt\``",
            r"OUT=$(echo $(sha256sum file.txt))",
        ],
    )
    def test_subshell_backtick_and_env_hash_rituals(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Hash rituals wrapped in subshells, backticks, braces, or inline env vars are intercepted."""
        rule, mot, _ = classifier.classify(cmd)
        assert rule == "purposeless_hash_check", f"Failed for {cmd}"
        assert mot == BadMotivationType.DEFENSIVE_ANXIETY

    def test_duplicate_leading_comment_intercepted(
        self, classifier: CommandClassifier
    ) -> None:
        """Leading shell comments before duplicate checks do not blank out the command."""
        ctx = ExecutionContext(
            command="# comment line\npytest tests/unit/test_ast.py",
            working_dir="/home/square",
            modified_files=(),
            history_commands=("pytest tests/unit/test_ast.py",),
        )
        assert classifier.classify(ctx.command, context=ctx)[0] == "duplicate_verification_check"

    def test_lexical_comment_and_ansi_c_interception_boundaries(
        self, classifier: CommandClassifier
    ) -> None:
        """Comments, mid-word #, ANSI-C $'...', and non-subshell braces/arithmetic classify accurately."""
        blocked = (
            ("# don't\npytest", "unconstrained_test_run"),
            ("SQUARE_ALLOW_FULL_TEST=1#comment pytest", "unconstrained_test_run"),
            ("bash -c $'pytest'", "unconstrained_test_run"),
            ("$'sha256sum' file.py", "purposeless_hash_check"),
            (r"black 'a\' && pytest", "unconstrained_test_run"),
            ('echo "$(\n# note )\npytest\n)"', "unconstrained_test_run"),
            ("echo $'May I proceed?'", "buck_passing_query"),
            ("bash -c $'echo \\'May I proceed?\\'\\npytest'", "buck_passing_query"),
        )
        for cmd, expected_rule in blocked:
            rule, _, _ = classifier.classify(cmd)
            assert rule == expected_rule, f"Failed for {cmd}: got {rule}"

        for allowed_cmd in (
            "SQUARE_ALLOW_FULL_TEST=$'1' pytest",
            "echo {pytest}",
            "echo $((pytest))",
            "echo $((watch + 1))",
        ):
            rule, _, _ = classifier.classify(allowed_cmd)
            assert rule is None, f"False positive on {allowed_cmd}: {rule}"

    def test_python_options_wrappers_and_control_flow_interception(
        self, classifier: CommandClassifier, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Option clusters, wrappers, env -S/-, and control-flow prefixes intercept tests and hashes."""
        blocked_tests = (
            "python3 -Wonce -m pytest",
            "python3 -Wignore::DeprecationWarning -m pytest",
            "python3 -Xtracemalloc -m pytest",
            "python3 -um pytest",
            "python3 -Bm pytest",
            'bash -euo pipefail -c "pytest"',
            'bash -co errexit "pytest"',
            'sh -c - "pytest"',
            "env -vC /tmp pytest",
            'env -S "-u FOO pytest"',
            "timeout -vk 5 10 pytest",
            'npx -c "pytest"',
            "uv run --package pkg pytest",
            "uv run --only-group dev pytest",
            "uv run --no-group lint pytest",
            "uv run -m unittest",
            "if true; then pytest; fi",
            "if false; then echo no; else pytest; fi",
            "! pytest",
            "exec pytest",
            "time pytest",
            "time -p pytest",
        )
        for cmd in blocked_tests:
            assert classifier.classify(cmd)[0] == "unconstrained_test_run", f"Missed {cmd}"

        monkeypatch.setenv("SQUARE_ALLOW_FULL_TEST", "1")
        for clear_cmd in (
            "env - pytest",
            "env -iu SQUARE_ALLOW_FULL_TEST pytest",
            'env -S "-i pytest"',
            'env -S "-u SQUARE_ALLOW_FULL_TEST pytest"',
        ):
            assert classifier.classify(clear_cmd)[0] == "unconstrained_test_run", f"Missed {clear_cmd}"
        monkeypatch.delenv("SQUARE_ALLOW_FULL_TEST", raising=False)

        blocked_hashes = (
            "python3 -Wonce -c \"import hashlib; print(hashlib.md5(b'x'))\"",
            'env -S "-C /tmp sha256sum file.py"',
            'npx --call "sha256sum file.py"',
            'for f in harness/*.py; do sha256sum "$f"; done',
            "! sha256sum file.py",
        )
        for cmd in blocked_hashes:
            assert classifier.classify(cmd)[0] == "purposeless_hash_check", f"Missed {cmd}"

        for allowed in (
            "python3 -Wonce -m pytest tests/unit/test_ast.py",
            "uv run -m unittest discover -s tests/unit",
            "if true; then pytest tests/unit/test_ast.py; fi",
        ):
            assert classifier.classify(allowed)[0] is None, f"False positive on {allowed}"

    def test_mixed_targets_runner_options_and_redirection_boundaries(
        self, classifier: CommandClassifier
    ) -> None:
        """Mixed unscoped/scoped targets block; quoted redir args in pytest -k and echo handle cleanly."""
        for cmd in (
            "pytest . tests/unit/test_ast.py",
            "pytest tests/ tests/unit/test_ast.py",
            "python3 -m unittest discover -stests",
            "pytest --numprocesses auto",
            "pytest --dist loadscope",
            "pytest --assert plain",
            "pytest --tx popen",
            "pytest --rsyncdir src",
        ):
            assert classifier.classify(cmd)[0] == "unconstrained_test_run", f"Missed {cmd}"

        for cmd in (
            "python3 -m unittest discover tests/unit",
            "python3 -m unittest discover -stests/unit",
            "python3 -m unittest discover -s=tests/unit",
            'pytest -k ">foo"',
            'pytest -k "<foo"',
            "pytest --numprocesses auto tests/unit/test_ast.py",
        ):
            assert classifier.classify(cmd)[0] is None, f"False positive on {cmd}"

        for cmd in (
            'echo ">May I proceed?"',
            'echo ">" "May I proceed?"',
            'bash -c \'echo "May I proceed?"\'',
            'npx -c \'echo "May I proceed?"\'',
            'echo "May I proceed?" # > out.txt',
        ):
            assert classifier.classify(cmd)[0] == "buck_passing_query", f"Missed {cmd}"

        for cmd in (
            'echo "May I proceed?" |& cat',
            'bash -c \'echo "May I proceed?"\' > out.txt',
            'bash -c \'echo "May I proceed?" > out.txt\'',
            'bash -c \'git grep -n "May I proceed?"\'',
        ):
            assert classifier.classify(cmd)[0] is None, f"False positive on {cmd}"

    def test_recursion_hardening_and_loop_command_position(
        self, classifier: CommandClassifier
    ) -> None:
        """Deep nesting does not trigger RecursionError; loops match only at command position."""
        deep_safe = "(" * 1500 + "echo ok" + ")" * 1500
        deep_quoted_sub = '"' + "$(" * 1500 + "echo ok" + ")" * 1500 + '"'
        deep_shell_c = "echo ok"
        for _ in range(18):
            escaped = deep_shell_c.replace("\\", "\\\\").replace('"', '\\"')
            deep_shell_c = f'bash -c "{escaped}"'
        _, layers = collect_command_layers(deep_shell_c)
        assert len(layers) >= 9
        for cmd in (deep_safe, deep_quoted_sub, deep_shell_c):
            assert classifier.classify(cmd)[0] is None

        deep_history = ExecutionContext(
            command=deep_shell_c, working_dir="/home/square", modified_files=(), history_commands=(deep_shell_c,)
        )
        assert classifier.classify(deep_shell_c, context=deep_history)[0] == "duplicate_verification_check"

        for allowed_search in (
            "rg while true harness/",
            r"rg while\ true harness/",
            "git grep -n while true",
            r'echo "`echo \"while true; do :; done\"`"',
            "echo `echo while true`",
        ):
            assert classifier.classify(allowed_search)[0] is None, f"False positive on {allowed_search}"

        for real_loop in (
            "while true; do :; done",
            'echo "$(while true; do :; done)"',
            "echo `while true; do :; done`",
            'echo "`while true; do :; done`"',
            "echo `until false; do :; done`",
            "echo `for ((;;)); do :; done`",
            "case x in x) while true; do :; done;; esac",
            "case x in x)while true; do :; done;; esac",
            'bash -c "while true; do :; done"',
            "if true; then while true; do :; done; fi",
        ):
            assert classifier.classify(real_loop)[0] == "unconstrained_sweep", f"Missed {real_loop}"

    def test_short_option_clusters_and_unittest_durations(
        self, classifier: CommandClassifier
    ) -> None:
        """Short-option clusters and unittest --durations handle filters, targets, and value args."""
        blocked = (
            "pytest -vr a",
            "pytest -vW ignore",
            "pytest -vWignore",
            "pytest -vo log_cli=false",
            "pytest -vc pyproject.toml",
            "pytest -vn auto",
            "python3 -m unittest --durations 5",
            "python3 -m unittest discover --durations 5",
            "python3 -m unittest --durations=5",
            "python3 -m unittest discover --durations=5",
            'pytest -vk ""',
            'pytest -vk=""',
            'pytest -qm "  "',
            "python3 -m unittest discover -vstests",
        )
        for cmd in blocked:
            rule, mot, _ = classifier.classify(cmd)
            assert rule == "unconstrained_test_run", f"Missed bypass {cmd} (got {rule})"
            assert mot == BadMotivationType.DEFENSIVE_ANXIETY

        allowed = (
            "pytest -vktest_hash_ritual_detection",
            "pytest -vk tests",
            "pytest -qmunit",
            "pytest -qm tests",
            "pytest -qm unit .",
            "python3 -m unittest discover -vstests/unit",
            "python3 -m unittest discover -vs=tests/unit",
            "python3 -m unittest discover --durations 5 -s tests/unit",
            "pytest -vr a tests/unit/test_ast.py",
        )
        for cmd in allowed:
            rule, _, _ = classifier.classify(cmd)
            assert rule is None, f"False positive on {cmd}: {rule}"

    def test_event_stream_loop_command_position_and_buck_passing_continuations(
        self, classifier: CommandClassifier
    ) -> None:
        """Unquoted substitutions never trigger loop false positives; time -- and continued queries block."""
        for allowed_cmd in (
            "echo $(echo ok) while true",
            "echo $(echo ok) until false",
            "echo $(echo ok) while :",
            "echo $((1+1)) while true",
            "echo `echo ok` while true",
            'echo `echo "ok"` while true',
            "echo a=$(pwd) while true",
            "echo $(case x in a) echo hi ;; esac) while true",
            "rg $(echo -n) while true",
            "git log $(echo -n) while true",
            "cat <(echo a) while true",
            "$(echo ok) while true",
            '"echo" while true',
            "time -- -p while true; do :; done",
            "case x in while) echo hi ;; esac",
        ):
            assert classifier.classify(allowed_cmd)[0] is None, f"False positive on {allowed_cmd!r}"

        for blocked_loop in (
            "time -- while true; do :; done",
            "time -p -- while true; do :; done",
            "f() while true; do :; done; f",
            "cat <(while true; do :; done)",
            "echo $(( (while true; do :; done) ) )",
            "echo ${a:-{} && while true; do :; done",
            r'echo `echo "\$(while true; do :; done)"`',
        ):
            assert classifier.classify(blocked_loop)[0] == "unconstrained_sweep", f"Missed {blocked_loop!r}"

        for buck_cmd in (
            'echo "May\\\n I proceed?"',
            'echo "Should\\\n I proceed?"',
            'echo "需要\\\n我继续吗？"',
        ):
            assert classifier.classify(buck_cmd)[0] == "buck_passing_query", f"Missed {buck_cmd!r}"
        assert classifier.classify("echo 'May\\\n I proceed?'")[0] is None
        assert classifier.classify('echo "May\\\n I proceed?" > msg.txt')[0] is None
