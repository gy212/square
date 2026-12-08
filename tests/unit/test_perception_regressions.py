"""Regression tests for L3 perception router action mapping and verification command unwrapping."""

import time

import pytest

from harness.cli.hook_session import is_verification_command
from harness.perception.router import RouteAction, TieredRouter


def test_tiered_router_route_actions_and_latency() -> None:
    """TieredRouter.route classifies docs batches as FAST_PATH under 10ms and code as STRICT_GATE."""
    router = TieredRouter()
    start = time.perf_counter()
    action_fast = router.route(["docs/README.md"])
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    assert action_fast == RouteAction.FAST_PATH
    assert elapsed_ms < 10.0

    assert router.route(["harness/perception/router.py"]) == RouteAction.STRICT_GATE
    assert router.route(["README.md", "harness/cli/entrypoint.py"]) == RouteAction.STRICT_GATE


class TestVerificationCommandUnwrapping:
    """Verify hook_session.is_verification_command inherits all P1-1 option and wrapper fixes."""

    @pytest.mark.parametrize(
        "cmd",
        [
            "python3 -Wonce -m pytest",
            "python3 -Wignore::DeprecationWarning -m pytest tests/unit/test_ast.py",
            "python3 -Xtracemalloc -m pytest",
            "python3 -um pytest",
            "python3 -Bm pytest",
            'bash -euo pipefail -c "pytest"',
            'bash -co errexit "pytest"',
            'sh -c - "pytest"',
            "env - pytest",
            "env -vC /tmp pytest",
            'env -S "-u FOO pytest"',
            'env -S "-i pytest"',
            "timeout -vk 5 10 pytest",
            'npx -c "pytest"',
            'pnpx --call "pytest tests/unit/test_ast.py"',
            "uv run --package app --only-group dev --no-group lint pytest",
            "uv run -m unittest",
            "uv run --module pytest tests/unit/",
            "if true; then pytest; fi",
            "if false; then echo no; else pytest; fi",
            "if false; then echo no; elif true; then pytest; fi",
            "! pytest",
            "exec pytest",
            "time pytest",
            "time -p pytest",
            "python3 -Wonce -m harness.cli.entrypoint check .",
            "uv run -m harness.cli.entrypoint check .",
            "# comment line\npytest tests/unit/test_ast.py",
            "bash -c $'pytest'",
        ],
    )
    def test_wrapped_and_control_flow_verification_commands_detected(self, cmd: str) -> None:
        assert is_verification_command(cmd) is True

    @pytest.mark.parametrize(
        "cmd",
        [
            'if true; then echo pytest; fi',
            'bash -co errexit "echo pytest"',
            'npx -c "echo pytest"',
            "uv run -m http.server 8000",
            "time echo pytest",
            "! echo pytest",
        ],
    )
    def test_wrapped_non_verification_commands_remain_false(self, cmd: str) -> None:
        assert is_verification_command(cmd) is False
