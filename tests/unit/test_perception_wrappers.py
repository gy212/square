"""Unit tests for shell wrapper unwrapping, non-hanging node runners, and control-flow prefixes."""

import subprocess
import sys

import pytest

from harness import perception
from harness.cli.hook_session import is_verification_command
from harness.cli.hooks import evaluate_hook_stdin
from harness.foundation.types import BadMotivationType
from harness.perception import shell_parser
from harness.perception.classifier import CommandClassifier
from harness.perception.shell_parser import tokenize_shell, unwrap_command_tokens

VALUELESS_NODE_RUNNER_COMMANDS = (
    "npx -c",
    "npx --call",
    "pnpx -c",
    "bunx -y --call",
    "npx -yc",
    "npx --package foo -c",
    "env -S 'npx -c'",
)


class TestPerceptionWrapperUnwrapping:
    """Verify wrapper unwrapping terminates quickly, clears env on exec -c, and handles signals/loops."""

    @pytest.fixture
    def classifier(self) -> CommandClassifier:
        return CommandClassifier()

    @pytest.mark.parametrize("cmd", VALUELESS_NODE_RUNNER_COMMANDS)
    def test_valueless_node_runner_call_terminates_without_hang(
        self, classifier: CommandClassifier, cmd: str
    ) -> None:
        """Valueless -c/--call on npx/pnpx/bunx returns cleanly without infinite looping."""
        assert classifier.classify(cmd) == (None, None, None)
        assert is_verification_command(cmd) is False
        assert evaluate_hook_stdin({"tool_input": {"command": cmd}}, agent="claude") == {}

    def test_valueless_node_runner_subprocess_timeout_guard(self) -> None:
        """All 7 valueless npx/pnpx/bunx commands finish in subprocess under 2s timeout."""
        script = (
            "from harness.cli.hook_session import is_verification_command\n"
            "from harness.cli.hooks import evaluate_hook_stdin\n"
            "from harness.perception.classifier import CommandClassifier\n"
            "clf = CommandClassifier()\n"
            f"for cmd in {VALUELESS_NODE_RUNNER_COMMANDS!r}:\n"
            "    assert clf.classify(cmd)[0] is None\n"
            "    assert is_verification_command(cmd) is False\n"
            "assert evaluate_hook_stdin({'tool_input': {'command': 'npx -c'}}, agent='claude') == {}\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr

    def test_node_runner_positive_and_option_order_controls(
        self, classifier: CommandClassifier
    ) -> None:
        """Valid npx -c payload and -pc package arg unwrap accurately without false positives."""
        assert classifier.classify('npx -c "pytest"')[0] == "unconstrained_test_run"
        assert is_verification_command('npx -c "pytest"') is True
        assert classifier.classify("npx -pc pytest")[0] == "unconstrained_test_run"
        assert classifier.classify("npx -cp") == (None, None, None)
        assert classifier.classify('npx -c ""') == (None, None, None)

    def test_gnu_env_signal_options_do_not_swallow_command(
        self, classifier: CommandClassifier
    ) -> None:
        """GNU env signal flags without '=' treat the next token as the executed command."""
        assert classifier.classify("env --default-signal pytest")[0] == "unconstrained_test_run"
        assert classifier.classify("env --block-signal pytest")[0] == "unconstrained_test_run"
        assert classifier.classify("env --default-signal=PIPE pytest")[0] == "unconstrained_test_run"
        assert classifier.classify("env --ignore-signal sha256sum file.py")[0] == "purposeless_hash_check"
        assert classifier.classify("env --ignore-signal=INT sha256sum file.py")[0] == "purposeless_hash_check"
        assert classifier.classify("env --default-signal pytest tests/unit/test_ast.py")[0] is None

    def test_exec_c_clears_env_and_handles_clusters(
        self, classifier: CommandClassifier, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Bash exec -c/-ca/-lc clears SQUARE_ALLOW_FULL_TEST while exec -ac takes c as argv[0]."""
        monkeypatch.setenv("SQUARE_ALLOW_FULL_TEST", "1")
        for blocked in (
            "exec -c pytest",
            "exec -ca foo pytest",
            "exec -cafoo pytest",
            "exec -lc pytest",
            "exec -cl pytest",
            "exec -c -- pytest",
            'exec -c bash -c "pytest"',
        ):
            rule, mot, _ = classifier.classify(blocked)
            assert rule == "unconstrained_test_run", f"Expected intercept for {blocked}"
            assert mot == BadMotivationType.DEFENSIVE_ANXIETY

        for allowed in (
            "exec -ac pytest",
            "exec -l pytest",
            "exec -c env SQUARE_ALLOW_FULL_TEST=1 pytest",
        ):
            assert classifier.classify(allowed)[0] is None, f"Unexpected intercept for {allowed}"

        monkeypatch.delenv("SQUARE_ALLOW_FULL_TEST", raising=False)
        for inline_blocked in (
            "SQUARE_ALLOW_FULL_TEST=1 exec -c pytest",
            "SQUARE_ALLOW_FULL_TEST=1 exec -ca foo pytest",
            "SQUARE_ALLOW_FULL_TEST=1 exec -lc pytest",
            "exec -ac pytest",
        ):
            assert classifier.classify(inline_blocked)[0] == "unconstrained_test_run"
        assert classifier.classify("SQUARE_ALLOW_FULL_TEST=1 exec -ac pytest")[0] is None

        unwrapped_ca = unwrap_command_tokens(tokenize_shell("exec -ca foo pytest"))
        assert unwrapped_ca.cleared_env is True
        assert unwrapped_ca.tokens == ("pytest",)

        unwrapped_ac = unwrap_command_tokens(tokenize_shell("exec -ac pytest"))
        assert unwrapped_ac.cleared_env is False
        assert unwrapped_ac.tokens == ("pytest",)

    def test_while_and_until_prefix_keywords_intercept_and_detect_verification(
        self, classifier: CommandClassifier
    ) -> None:
        """while and until loop headers unwrap their condition command for classify and verification."""
        for test_cmd in (
            "while pytest; do break; done",
            "until pytest; do break; done",
            "while ! pytest; do sleep 1; done",
        ):
            assert classifier.classify(test_cmd)[0] == "unconstrained_test_run"
            assert is_verification_command(test_cmd) is True

        for hash_cmd in (
            "while sha256sum a.py; do break; done",
            "until sha256sum a.py; do break; done",
        ):
            assert classifier.classify(hash_cmd)[0] == "purposeless_hash_check"

        for safe_cmd in (
            'while read line; do echo "$line"; done',
            "while false; do echo pytest; done",
        ):
            assert classifier.classify(safe_cmd)[0] is None
            assert is_verification_command(safe_cmd) is False

    def test_dead_filter_redirections_removed(self) -> None:
        """Zero-caller filter_redirections is deleted from shell_parser and package exports."""
        assert not hasattr(shell_parser, "filter_redirections")
        assert not hasattr(perception, "filter_redirections")
