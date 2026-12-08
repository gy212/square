"""Root pytest fixtures isolating SQUARE_ALLOW_FULL_TEST across all tests."""

from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def isolate_square_allow_full_test_env() -> Iterator[None]:
    """Clear SQUARE_ALLOW_FULL_TEST from os.environ per test to prevent opt-in leakage."""
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("SQUARE_ALLOW_FULL_TEST", raising=False)
        yield
