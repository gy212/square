"""Unit tests for P0-2 shell lexical boundaries and P1-1 single-pass explicit-stack scanner."""

import gc
import time

import pytest

from harness import perception
from harness.cli.hook_session import is_verification_command
from harness.cli.hooks import evaluate_hook_stdin
from harness.foundation.types import ExecutionContext, GateStatus
from harness.perception import shell_lexer, shell_parser
from harness.perception.classifier import CommandClassifier, CommandInterceptor
from harness.perception.router import TieredRouter
from harness.perception.shell_lexer import (
    extract_subshells,
    has_unclosed_quote,
    mask_quoted_literals,
    scan_stage_redirections,
    split_compound_command,
    split_sub_commands,
    strip_line_continuations,
    tokenize_shell,
)


class TestPosixLexicalBoundaries:
    """Verify POSIX line continuations, escaped redir-amps, ANSI-C/localized quotes, and mid-word '#'."""

    @pytest.fixture
    def classifier(self) -> CommandClassifier:
        return CommandClassifier()

    @pytest.fixture
    def interceptor(self) -> CommandInterceptor:
        return CommandInterceptor()

    def test_line_continuations_unquoted_dquoted_vs_preserved_contexts(
        self, classifier: CommandClassifier, interceptor: CommandInterceptor
    ) -> None:
        """Line continuations strip outside single/ANSI-C/comments and preserve even backslash counts."""
        assert strip_line_continuations("py\\\ntest") == "pytest"
        assert strip_line_continuations("py\\\r\ntest") == "pytest"
        assert strip_line_continuations('"a\\\nb"') == '"ab"'
        assert strip_line_continuations('"a\\\r\nb"') == '"ab"'
        assert strip_line_continuations("'a\\\nb'") == "'a\\\nb'"
        assert strip_line_continuations("$'a\\\nb'") == "$'a\\\nb'"
        assert strip_line_continuations("echo ok # comment \\\npytest") == "echo ok # comment \\\npytest"
        assert strip_line_continuations("a\\\\\nb") == "a\\\\\nb"
        assert strip_line_continuations("a\\\\\\\nb") == "a\\\\b"
        assert strip_line_continuations('echo "$(echo \'he\\\nllo\')"') == 'echo "$(echo \'he\\\nllo\')"'

        for cmd in (
            "black file.py \\\n# don't\npytest # '",
            "ruff format . \\\n# don't\nsha256sum README.md # '",
        ):
            res = interceptor.intercept(cmd)
            assert res.status == GateStatus.INTERCEPT_WITH_QUESTION, f"Bypassed via line-cont: {cmd}"
            assert TieredRouter().is_fast_path_command(cmd) is False

        assert classifier.classify("py\\\ntest")[0] == "unconstrained_test_run"
        assert classifier.classify("sha256\\\nsum README.md")[0] == "purposeless_hash_check"
        assert classifier.classify("wh\\\nile true; do :; done")[0] == "unconstrained_sweep"
        assert classifier.classify("echo 'py\\\ntest'")[0] is None
        assert classifier.classify("echo $'sha256\\\nsum'")[0] is None
        assert TieredRouter().is_fast_path_command("black file.py \\\n# don't\ncat README.md") is True

    def test_escaped_angle_ampersand_splits_compound_commands(
        self, classifier: CommandClassifier, interceptor: CommandInterceptor
    ) -> None:
        """Escaped \\>& / \\<& split on '&', while even backslashes \\\\>&2 preserve redirection."""
        assert split_compound_command(r"black a\>&pytest") == [r"black a\>", "pytest"]
        assert split_compound_command(r"black a\<&pytest") == [r"black a\<", "pytest"]
        assert split_compound_command(r"echo a \\>&2") == [r"echo a \\>&2"]
        assert split_compound_command(r"echo a >&2") == ["echo a >&2"]

        for cmd in (
            r"black a\>&pytest",
            r"ruff format .\>&pytest",
            r"glow README.md\>&pytest",
            r"black a\>&sha256sum README.md",
            r"black a\>&rm -rf /",
        ):
            assert interceptor.intercept(cmd).status != GateStatus.FAST_PATH
            assert TieredRouter().is_fast_path_command(cmd) is False

        assert classifier.classify(r"echo a\>&pytest")[0] == "unconstrained_test_run"
        assert classifier.classify(r"echo a\<&sha256sum README.md")[0] == "purposeless_hash_check"
        assert classifier.classify(r'echo "May I proceed?" \\>&2')[0] == "buck_passing_query"

    def test_ansi_c_nul_truncation_ctrl_escapes_and_localized_double_quotes(
        self, classifier: CommandClassifier, interceptor: CommandInterceptor
    ) -> None:
        """ANSI-C $'...' truncates at NUL, matches Bash \\cX/\\c\\\\, and $\"...\" unwraps for shlex."""
        assert tokenize_shell(r"$'\c0\c9\c4\c%\c3\c4'") == ["\x10\x19\x14\x05\x13\x14"]
        assert tokenize_shell(r"$'\c\\'") == ["\x1c"]
        assert tokenize_shell(r"$'\c\a'") == ["\x1ca"]
        assert tokenize_shell(r"$'\c?'") == ["\x7f"]
        assert tokenize_shell(r"$'pytest\0foo'") == ["pytest"]
        assert tokenize_shell(r"$'pytest\000foo'") == ["pytest"]
        assert tokenize_shell(r"$'pytest\u0000foo'") == ["pytest"]
        assert tokenize_shell(r"$'pytest\U00000000foo'") == ["pytest"]
        assert tokenize_shell(r"$'pytest\400foo'") == ["pytest"]
        assert tokenize_shell(r"$'pytest\^@foo'") == [r"pytest\^@foo"]

        assert interceptor.intercept("head -n 1 $'harness/cli/hooks.py\\x00.md'").status != GateStatus.FAST_PATH
        assert classifier.classify("$'pytest\\x00.txt'")[0] == "unconstrained_test_run"
        assert classifier.classify("$'pytest\\c@foo'")[0] == "unconstrained_test_run"
        assert classifier.classify("$'sha256sum\\0foo' README.md")[0] == "purposeless_hash_check"
        assert classifier.classify("$'pytest\\^@foo'")[0] is None

        assert tokenize_shell('$"pytest"') == ["pytest"]
        assert tokenize_shell(r'\$"pytest"') == ["$pytest"]
        assert tokenize_shell("""'$"pytest"'""") == ['$"pytest"']
        assert classifier.classify('$"pytest"')[0] == "unconstrained_test_run"
        assert classifier.classify('$"sha256sum" README.md')[0] == "purposeless_hash_check"
        assert classifier.classify('bash -c $"pytest"')[0] == "unconstrained_test_run"

    def test_midword_hash_in_redirection_and_multiline_fd_redirection(
        self, classifier: CommandClassifier
    ) -> None:
        """Mid-word '#' in redirection operands stays part of filename; multiline fd> parses cleanly."""
        assert scan_stage_redirections("> a#b pytest") == (True, "  pytest")
        assert classifier.classify("> a#b pytest")[0] == "unconstrained_test_run"
        assert classifier.classify("pytest > /tmp/run#1.log tests/unit/test_ast.py")[0] is None

        multiline_cmd = "# c\n2>err.log pytest tests/unit/test_ast.py"
        assert scan_stage_redirections(multiline_cmd) == (False, "\n  pytest tests/unit/test_ast.py")
        ctx = ExecutionContext(
            command=multiline_cmd,
            working_dir="/home/square",
            modified_files=(),
            history_commands=("pytest tests/unit/test_ast.py",),
        )
        assert classifier.classify(multiline_cmd, context=ctx)[0] == "duplicate_verification_check"


class TestSinglePassExplicitStackLexer:
    """Verify nested quotes, ${}, $(()), case patterns, arbitrary depth, and O(N) performance."""

    @pytest.fixture
    def classifier(self) -> CommandClassifier:
        return CommandClassifier()

    def test_double_quoted_cmd_sub_nested_quotes_and_param_expansions(
        self, classifier: CommandClassifier
    ) -> None:
        """Nested quotes inside \"$(...)\" and ')' inside ${...} do not corrupt outer quote state."""
        assert split_compound_command('echo "$(echo "don\'t")" && pytest') == [
            'echo "$(echo "don\'t")"',
            "pytest",
        ]
        assert has_unclosed_quote('echo "$(echo "don\'t")"') is False
        assert has_unclosed_quote('echo "$(echo "don\'t"') is True
        assert has_unclosed_quote('echo "$(echo \'unclosed)"') is True

        assert classifier.classify('echo "$(echo "don\'t")" && pytest')[0] == "unconstrained_test_run"
        assert (
            classifier.classify('echo "$(echo "don\'t")" && sha256sum README.md')[0]
            == "purposeless_hash_check"
        )
        assert classifier.classify('echo "May I proceed? $(echo "a > b")"')[0] == "buck_passing_query"

        assert classifier.classify('echo "$(echo ${a:-)} && pytest)"')[0] == "unconstrained_test_run"
        assert (
            classifier.classify('echo "$(echo ${a:-)} && while true; do :; done)"')[0]
            == "unconstrained_sweep"
        )
        assert classifier.classify('echo "${a:-while true}"')[0] is None
        assert classifier.classify('echo "${a:-$(while true; do :; done)}"')[0] == "unconstrained_sweep"

    def test_case_pattern_parens_and_nested_constructs(
        self, classifier: CommandClassifier
    ) -> None:
        """case <word> in <pattern>) ... ;; esac keeps ')' from closing enclosing subshells."""
        for cmd in (
            'echo "$(case x in a) pytest ;; esac)"',
            "echo $(case x in a) pytest ;; esac)",
            "(case x in a) pytest ;; esac)",
            'echo "$(case x in (a|b) pytest ;; esac)"',
            "case x in a|b) pytest ;; esac",
            "case x in a) sha256sum README.md ;; esac",
        ):
            rule, _, _ = classifier.classify(cmd)
            expected = "purposeless_hash_check" if "sha256sum" in cmd else "unconstrained_test_run"
            assert rule == expected, f"Failed on case command {cmd}: got {rule}"

        assert classifier.classify('echo "$(echo case x in a; echo ok)"')[0] is None
        assert classifier.classify("echo case x in a) echo ok")[0] is None
        assert classifier.classify("echo $((echo 1); (pytest))")[0] == "unconstrained_test_run"
        masked_bt_quoted = mask_quoted_literals(r'echo "`echo \"while true; do :; done\"`"')
        assert "`echo " in masked_bt_quoted
        assert "while" not in masked_bt_quoted
        assert "while true; do :; done" in mask_quoted_literals('echo "`while true; do :; done`"')

    def test_arbitrary_depth_without_silent_cap_and_linear_unclosed_perf(
        self, classifier: CommandClassifier
    ) -> None:
        """Depth > 16 never silently drops inner checks; 1500/5000 nesting stays fast in O(N) time."""
        deep_cases = (
            ("( " * 17 + "pytest" + " )" * 17, "unconstrained_test_run"),
            ("{ " * 17 + "pytest; " + "} " * 17, "unconstrained_test_run"),
            ("echo " + "$(echo " * 17 + "$(pytest)" + ")" * 17, "unconstrained_test_run"),
            ("( " * 17 + "sha256sum README.md" + " )" * 17, "purposeless_hash_check"),
            (
                'echo "' + '$(echo "' * 16 + '$(while true; do :; done)' + '")' * 16 + '"',
                "unconstrained_sweep",
            ),
            ("(" * 1500 + "pytest" + ")" * 1500, "unconstrained_test_run"),
        )
        for cmd, expected_rule in deep_cases:
            t0 = time.perf_counter()
            rule, _, _ = classifier.classify(cmd)
            elapsed = time.perf_counter() - t0
            assert rule == expected_rule, f"Failed deep nesting ({expected_rule}): got {rule}"
            assert elapsed < 0.2, f"Deep nesting too slow ({elapsed:.3f}s)"

        assert is_verification_command("( " * 17 + "pytest" + " )" * 17) is True

        unclosed_cases = (
            ("unclosed_parens", extract_subshells, "(" * 5000 + "pytest", []),
            ("unclosed_braces", extract_subshells, "{ " * 5000 + "pytest", []),
            ("unclosed_cmdsub", extract_subshells, '"' + "$(" * 5000 + '"', []),
        )
        for label, fn, payload, expected in unclosed_cases:
            t0 = time.perf_counter()
            assert fn(payload) == expected, f"Unexpected extraction on {label}"
            elapsed = time.perf_counter() - t0
            assert elapsed < 0.2, f"{label} exceeded linear time budget: {elapsed:.3f}s"

        t0 = time.perf_counter()
        masked = mask_quoted_literals('"' + "$(" * 5000 + '"')
        elapsed = time.perf_counter() - t0
        assert len(masked) == 10002
        assert elapsed < 0.2, f"unclosed mask exceeded linear time budget: {elapsed:.3f}s"

    def test_nested_nonempty_subshells_and_quoted_cmdsub_linear_time(
        self, classifier: CommandClassifier
    ) -> None:
        """Deeply nested non-empty subshells and \"$(...)\" wrappers execute in O(N) time (<0.5s)."""
        repros = (
            ("parens_1000", "(a; " * 1000 + "pytest" + ")" * 1000, "unconstrained_test_run"),
            ("cmdsub_800", "$(a; " * 800 + "pytest" + ")" * 800, "unconstrained_test_run"),
            ("brace_800", "{ a; " * 800 + "pytest; " + "} " * 800, "unconstrained_test_run"),
            ("dquote_cmdsub_1000_ok", '"$(' * 1000 + "echo ok" + ')"' * 1000, None),
            ("dquote_cmdsub_1000_pytest", '"$(' * 1000 + "pytest" + ')"' * 1000, "unconstrained_test_run"),
        )
        for label, cmd, expected_rule in repros:
            t0 = time.perf_counter()
            segs = split_sub_commands(cmd)
            rule, _, _ = classifier.classify(cmd)
            elapsed = time.perf_counter() - t0
            assert rule == expected_rule, f"Failed {label}: got {rule}"
            assert len(segs) <= 6, f"Unexpected slice explosion on {label}: {len(segs)}"
            assert elapsed < 0.5, f"{label} exceeded linear time budget: {elapsed:.3f}s"

        assert classifier.classify('(pytest -k "$(echo foo)")')[0] is None
        assert classifier.classify("(pytest -k $(echo foo))")[0] is None
        assert classifier.classify("(pytest $(echo tests/unit/test_ast.py))")[0] is None

    def test_brace_groups_after_time_function_headers_extglob_case_and_dead_exports(
        self, classifier: CommandClassifier
    ) -> None:
        """time flags, function headers, and extglob case patterns parse cleanly; dead exports removed."""
        blocked = (
            ("time -p { pytest; }", "unconstrained_test_run"),
            ("time -- { pytest; }", "unconstrained_test_run"),
            ("! time -p { pytest; }", "unconstrained_test_run"),
            ("time -p { sha256sum README.md; }", "purposeless_hash_check"),
            ("f() { pytest; }; f", "unconstrained_test_run"),
            ("f(){ pytest; }; f", "unconstrained_test_run"),
            ("f () { pytest; }; f", "unconstrained_test_run"),
            ("function f { pytest; }; f", "unconstrained_test_run"),
            ("function f() { pytest; }; f", "unconstrained_test_run"),
            ("f() { sha256sum README.md; }; f", "purposeless_hash_check"),
            ('shopt -s extglob\necho "$(case a in @(a|b)) pytest ;; esac)"', "unconstrained_test_run"),
            ('shopt -s extglob\necho "$(case a in *(a|b)) pytest ;; esac)"', "unconstrained_test_run"),
            ('shopt -s extglob\necho "$(case a in !(b)) pytest ;; esac)"', "unconstrained_test_run"),
            ('shopt -s extglob\necho "$(case a in ?(a)) sha256sum README.md ;; esac)"', "purposeless_hash_check"),
            ('shopt -s extglob\necho "$(case a in (@(a|b)) pytest ;; esac)"', "unconstrained_test_run"),
            ('shopt -s extglob\necho "$(case a in @(a|*(b|c))) pytest ;; esac)"', "unconstrained_test_run"),
        )
        for cmd, expected_rule in blocked:
            assert classifier.classify(cmd)[0] == expected_rule, f"Missed {cmd!r}"
            if expected_rule == "unconstrained_test_run":
                assert is_verification_command(cmd) is True

        for safe_cmd in ("echo {pytest}", "echo { a }", "echo { pytest; }", "time -p echo { pytest; }"):
            assert classifier.classify(safe_cmd)[0] is None
            assert extract_subshells(safe_cmd) == []

        assert not hasattr(shell_lexer, "advance_shell_quote")
        assert not hasattr(shell_lexer, "skip_word_start_comment")
        assert not hasattr(shell_parser, "advance_shell_quote")
        assert not hasattr(perception, "advance_shell_quote")

    def test_param_literal_brace_does_not_swallow_following_commands(
        self, classifier: CommandClassifier
    ) -> None:
        """Literal '{' inside ${...} (e.g. ${a:-{}, ${a//{/x}) closes at '}' without swallowing compound commands."""
        blocked = (
            ("black ${a:-{} ; pytest # }", "unconstrained_test_run", True),
            ('black "${a:-{}" && pytest # " } "', "unconstrained_test_run", True),
            ("black ${a:-{} ; sha256sum README.md # }", "purposeless_hash_check", False),
            ("black ${a:-{} ; while true; do :; done # }", "unconstrained_sweep", False),
            ("ruff format . ${a:-{} ; pytest # }", "unconstrained_test_run", True),
            ("glow README.md ${a:-{} ; pytest # }", "unconstrained_test_run", True),
            ("echo ${a:-{} && pytest", "unconstrained_test_run", True),
            ('echo "${a:-{}" && pytest', "unconstrained_test_run", True),
            ('echo "${a//{/x}" && pytest', "unconstrained_test_run", True),
            ("echo ${a:-{} && sha256sum README.md", "purposeless_hash_check", False),
            ("echo ${a:-{} && while true; do :; done", "unconstrained_sweep", False),
            ('echo "${a:-${b:-{}}}" && pytest', "unconstrained_test_run", True),
        )
        interceptor = CommandInterceptor()
        for cmd, expected_rule, expect_verify in blocked:
            assert classifier.classify(cmd)[0] == expected_rule, f"Missed {cmd!r}"
            assert interceptor.intercept(cmd).status == GateStatus.INTERCEPT_WITH_QUESTION
            assert is_verification_command(cmd) is expect_verify

        hook_resp = evaluate_hook_stdin(
            {"tool_input": {"command": "black ${a:-{} ; pytest # }"}}, agent="claude"
        )
        assert hook_resp["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert classifier.classify('echo "${a//{/x}"')[0] is None

    def test_compound_closers_redirs_func_bodies_for_arith_and_arith_fallback(
        self, classifier: CommandClassifier
    ) -> None:
        """Redirected }/esac, semicolon-less compound closers, func bodies, for((...)), and arith fallback parse cleanly."""
        blocked = (
            ("{ pytest; }>/dev/null", "unconstrained_test_run", True),
            ("{ pytest; }</dev/null", "unconstrained_test_run", True),
            ("{ sha256sum README.md; }>/dev/null", "purposeless_hash_check", False),
            ("case x in a) echo ok ;; esac>/dev/null && pytest", "unconstrained_test_run", True),
            ("case x in a) echo ok ;; esac</dev/null && sha256sum README.md", "purposeless_hash_check", False),
            ('echo "$(case x in a) pytest ;; esac>/dev/null)"', "unconstrained_test_run", True),
            ("{ (echo ok) } && pytest", "unconstrained_test_run", True),
            ("{ if true; then echo ok; fi } && pytest", "unconstrained_test_run", True),
            ("{ for i in 1; do echo $i; done } && pytest", "unconstrained_test_run", True),
            ("{ while false; do :; done } && pytest", "unconstrained_test_run", True),
            ('echo "$(f() case a in a) pytest ;; esac; f)"', "unconstrained_test_run", True),
            ("f() if { pytest; }; then :; fi; f", "unconstrained_test_run", True),
            ("f() if pytest; then :; fi; f", "unconstrained_test_run", True),
            ("function f case a in a) pytest ;; esac; f", "unconstrained_test_run", True),
            ("for ((i=0; i<1; i++)) do pytest; done", "unconstrained_test_run", True),
            ("for ((i=0; i<1; i++)) { pytest; }", "unconstrained_test_run", True),
            ("for((i=0; i<1; i++)) do pytest; done", "unconstrained_test_run", True),
            ("echo $(( (pytest) ) )", "unconstrained_test_run", True),
            ("echo $(( (echo 1; pytest) ); echo 2)", "unconstrained_test_run", True),
            ("echo $(( { pytest; } ); echo AFTER)", "unconstrained_test_run", True),
            ("echo $(( (echo 1); (pytest) ) )", "unconstrained_test_run", True),
            ("echo $(( (echo 1) && (pytest) ) )", "unconstrained_test_run", True),
        )
        for cmd, expected_rule, expect_verify in blocked:
            assert classifier.classify(cmd)[0] == expected_rule, f"Missed {cmd!r}"
            assert is_verification_command(cmd) is expect_verify, f"Verify mismatch on {cmd!r}"

        assert classifier.classify("ls @(a|b) { pytest; }")[0] is None
        assert classifier.classify("echo $(( (1 + 2) * 3 ))")[0] is None

    def test_backtick_dollar_unescape_word_close_hash_and_continued_openers(
        self, classifier: CommandClassifier
    ) -> None:
        """Backtick \\$, $(...)# / $((...))#, word-tail a\\\\n# ', and $\\\\n openers match POSIX/Bash semantics."""
        blocked = (
            (r'echo `echo "\$(pytest)"`', "unconstrained_test_run", True),
            (r'echo "`echo \"\$(pytest)\"`"', "unconstrained_test_run", True),
            (r'echo `echo "\$(sha256sum README.md)"`', "purposeless_hash_check", False),
            (r'echo `echo "\$(while true; do :; done)"`', "unconstrained_sweep", False),
            (r"echo `\$'pytest'`", "unconstrained_test_run", True),
            (r'echo `\$"pytest"`', "unconstrained_test_run", True),
            ("echo $(echo a)# && pytest", "unconstrained_test_run", True),
            ("echo $(echo a)#; pytest", "unconstrained_test_run", True),
            ("echo $(echo a)# && sha256sum README.md", "purposeless_hash_check", False),
            ("echo $(echo a)# && while true; do :; done", "unconstrained_sweep", False),
            ("echo $((1+1))# && pytest", "unconstrained_test_run", True),
            ("echo <(echo a)# && pytest", "unconstrained_test_run", True),
            ("echo a\\\n# '\n' ; wh\\\nile true; do :; done", "unconstrained_sweep", False),
            ("black a\\\n# '\n' ; wh\\\nile true; do :; done", "unconstrained_sweep", False),
            ('echo "$\\\n(echo "don\'t")" && wh\\\nile true; do :; done', "unconstrained_sweep", False),
            ("echo $\\\n'a\\'' ; wh\\\nile true; do :; done", "unconstrained_sweep", False),
        )
        for cmd, expected_rule, expect_verify in blocked:
            assert classifier.classify(cmd)[0] == expected_rule, f"Missed {cmd!r}"
            assert is_verification_command(cmd) is expect_verify

        assert "wh\\\nile" not in strip_line_continuations("echo a\\\n# '\n' ; wh\\\nile true; do :; done")
        assert split_compound_command("echo $(echo a)# && pytest") == ["echo $(echo a)#", "pytest"]
        assert classifier.classify("(echo a)# && pytest")[0] is None
        assert classifier.classify("echo $(echo a) # && pytest")[0] is None
        assert classifier.classify(r'echo `echo "\\$(pytest)"`')[0] is None
        assert is_verification_command(r'echo `echo "\\$(pytest)"`') is False

    def test_linear_scaling_guards_for_case_subshell_and_nested_arith(self) -> None:
        """All three former O(N^2) lexical shapes scale linearly (<10x for 5x input, <0.15s at k=5000)."""
        cases = (
            ("case_rparen", mask_quoted_literals, lambda k: "case x in a) " * k + ")" * k),
            ("subshell_cmdsub", extract_subshells, lambda k: "(" + "$(x)" * k + ")"),
            ("subshell_ws_cmdsub", extract_subshells, lambda k: "(" + " " * (k // 2) + "$(x)" * (k // 2) + ")"),
            ("nested_arith", extract_subshells, lambda k: "$((a+" * k + "1" + "))" * k),
        )
        for label, fn, mk in cases:
            payload_1k, payload_5k = mk(1000), mk(5000)
            fn(mk(100))
            gc.collect()
            samples_1k: list[float] = []
            for _ in range(3):
                t0 = time.perf_counter()
                fn(payload_1k)
                samples_1k.append(time.perf_counter() - t0)
            gc.collect()
            samples_5k: list[float] = []
            for _ in range(3):
                t0 = time.perf_counter()
                fn(payload_5k)
                samples_5k.append(time.perf_counter() - t0)
            d1, d5 = min(samples_1k), min(samples_5k)
            ratio = d5 / max(d1, 1e-9)
            assert ratio < 10.0, f"{label} scaled super-linearly: {ratio:.2f}x (d1={d1:.4f}s, d5={d5:.4f}s)"
            assert d5 < 0.15, f"{label} too slow at k=5000: {d5:.4f}s"
