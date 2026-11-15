"""Architecture allowlist baseline registry enforcing zero baseline exceptions."""

ENTRY_CEILING: int = 0

LAYERING_ALLOWLIST: dict[str, int] = {}
CYCLE_ALLOWLIST: dict[str, int] = {}
PRIVATE_ALLOWLIST: dict[str, int] = {}
PRIMITIVES_ALLOWLIST: dict[str, int] = {}
MODULE_BUDGET_ALLOWLIST: dict[str, int] = {}
FUNCTION_BUDGET_ALLOWLIST: dict[str, int] = {}
FAIL_FAST_ALLOWLIST: dict[str, int] = {}
ANTI_CHEAT_ALLOWLIST: dict[str, int] = {}

ALL_TABLES: tuple[dict[str, int], ...] = (
    LAYERING_ALLOWLIST,
    CYCLE_ALLOWLIST,
    PRIVATE_ALLOWLIST,
    PRIMITIVES_ALLOWLIST,
    MODULE_BUDGET_ALLOWLIST,
    FUNCTION_BUDGET_ALLOWLIST,
    FAIL_FAST_ALLOWLIST,
    ANTI_CHEAT_ALLOWLIST,
)
