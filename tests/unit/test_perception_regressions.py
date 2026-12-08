"""Regression tests for L3 perception router action mapping."""

import time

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
