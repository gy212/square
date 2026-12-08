"""Framework self-guarding architecture tests and ratchet enforcement."""

from collections import Counter
from pathlib import Path
import re
import time
import pytest

from harness.config.loader import load_config
from harness.foundation.types import Severity
from harness.perception.router import TieredRouter
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.budget_rule import FunctionBudgetRule, ModuleBudgetRule
from harness.rules.cleanliness_rule import (
    CleanlinessRule,
    DocstringRule,
    MechanicalSlicingRule,
    PureInitRule,
)
from harness.rules.engine import ProjectContext, build_project_context
from harness.rules.fail_fast_rule import FailFastRule
from harness.rules.layering_rule import (
    CycleDetectionRule,
    LayeringRule,
    PrivateSymbolRule,
)
from harness.rules.primitives_rule import PrimitivesRule
from harness.rules.ratchet import RatchetEngine, ratchet
from harness.rules.test_contract_rule import TestContractRule
from tests import architecture_allowlist as AL


@pytest.fixture(scope="module")
def project_context() -> ProjectContext:
    """Build and cache the project context for harness codebase."""
    root = Path(__file__).resolve().parents[1]
    config = load_config(root / ".harness.json").rules
    return build_project_context(root, scan_dirs=("harness",), rule_config=config)


@pytest.fixture(scope="module")
def repo_test_context() -> ProjectContext:
    """Build and cache the project context spanning harness and tests."""
    root = Path(__file__).resolve().parents[1]
    config = load_config(root / ".harness.json").rules
    return build_project_context(
        root, scan_dirs=("harness", "tests"), rule_config=config
    )


def test_entry_ceiling_is_zero() -> None:
    """Ratchet entry ceiling must strictly equal 0 with all allowlists empty."""
    assert AL.ENTRY_CEILING == 0, f"ENTRY_CEILING must be 0, got {AL.ENTRY_CEILING}"
    for table in AL.ALL_TABLES:
        assert len(table) == 0, f"Allowlist table must be empty, found {len(table)} entries: {table}"
    assert RatchetEngine(AL.ENTRY_CEILING).verify_ceiling(AL.ALL_TABLES) == []


def test_monodirectional_layering(project_context: ProjectContext) -> None:
    """Enforce strict L0~L6 monodirectional layering and peer package isolation."""
    rule = LayeringRule()
    violations = rule.check(project_context)
    actual: Counter[str] = Counter()
    for v in violations:
        actual[f"{v.path}:{v.lineno} -> {v.message}"] += 1

    errors = ratchet("layering", dict(actual), AL.LAYERING_ALLOWLIST)
    assert not errors, "\n".join(errors)
    assert len(violations) == 0, f"Found {len(violations)} layering violations"


def test_no_circular_dependencies(project_context: ProjectContext) -> None:
    """Detect circular module dependencies using Tarjan's SCC algorithm."""
    rule = CycleDetectionRule()
    violations = rule.check(project_context)
    actual: Counter[str] = Counter()
    for v in violations:
        actual[f"{v.path} -> {v.message}"] += 1

    errors = ratchet("import_cycles", dict(actual), AL.CYCLE_ALLOWLIST)
    assert not errors, "\n".join(errors)
    assert len(violations) == 0, f"Found {len(violations)} circular dependencies"


def test_private_symbol_encapsulation(project_context: ProjectContext) -> None:
    """Forbid cross-module private symbol imports and private attribute access."""
    rule = PrivateSymbolRule()
    violations = rule.check(project_context)
    actual: Counter[str] = Counter()
    for v in violations:
        actual[f"{v.path}:{v.lineno} -> {v.message}"] += 1

    errors = ratchet("private_symbols", dict(actual), AL.PRIVATE_ALLOWLIST)
    assert not errors, "\n".join(errors)
    assert len(violations) == 0, f"Found {len(violations)} private symbol violations"


def test_primitives_single_entry(project_context: ProjectContext) -> None:
    """Ensure atomic IO and low-level primitives route through designated entrypoints."""
    rule = PrimitivesRule()
    violations = rule.check(project_context)
    actual: Counter[str] = Counter()
    for v in violations:
        actual[f"{v.path}:{v.lineno} -> {v.message}"] += 1

    errors = ratchet("primitives", dict(actual), AL.PRIMITIVES_ALLOWLIST)
    assert not errors, "\n".join(errors)
    assert len(violations) == 0, f"Found {len(violations)} primitive violations"


def test_module_line_budgets(project_context: ProjectContext) -> None:
    """Modules must stay within 800 physical lines (blocking) with warning at 600 lines."""
    rule = ModuleBudgetRule()
    violations = rule.check(project_context)
    blocking = [v for v in violations if v.severity.name in ("ERROR", "FATAL")]
    actual: Counter[str] = Counter()
    for b in blocking:
        actual[f"{b.path} ({b.message})"] += 1

    errors = ratchet("module_budget", dict(actual), AL.MODULE_BUDGET_ALLOWLIST)
    assert not errors, "\n".join(errors)
    assert len(blocking) == 0, f"Found {len(blocking)} module budget blocking violations"


def test_function_line_budgets(project_context: ProjectContext) -> None:
    """Functions and methods must stay within 100 physical lines."""
    rule = FunctionBudgetRule()
    violations = rule.check(project_context)
    blocking = [v for v in violations if v.severity.name in ("ERROR", "FATAL")]
    actual: Counter[str] = Counter()
    for b in blocking:
        actual[f"{b.path}:{b.lineno} -> {b.message}"] += 1

    errors = ratchet("function_budget", dict(actual), AL.FUNCTION_BUDGET_ALLOWLIST)
    assert not errors, "\n".join(errors)
    assert len(blocking) == 0, f"Found {len(blocking)} function budget violations"


def test_zero_junk_drawer_modules(project_context: ProjectContext) -> None:
    """Zero utils/helpers/common/misc modules or directories across the framework."""
    rule = CleanlinessRule()
    violations = rule.check(project_context)
    assert len(violations) == 0, f"Found {len(violations)} junk drawer violations: {violations}"


def test_pure_init_exports(project_context: ProjectContext) -> None:
    """All __init__.py files must be pure public API exports with zero implementation logic."""
    rule = PureInitRule()
    violations = rule.check(project_context)
    assert len(violations) == 0, f"Found {len(violations)} impure __init__.py violations: {violations}"


def test_head_docstring_core_responsibility(project_context: ProjectContext) -> None:
    """Every Python module must declare a single focused responsibility in head docstring."""
    rule = DocstringRule()
    violations = rule.check(project_context)
    assert len(violations) == 0, f"Found {len(violations)} docstring violations: {violations}"


def test_no_mechanical_slicing(project_context: ProjectContext) -> None:
    """Zero mechanical slicing modules (part2, step1, _impl) across the framework."""
    rule = MechanicalSlicingRule()
    violations = rule.check(project_context)
    assert len(violations) == 0, (
        f"Found {len(violations)} mechanical slicing violations: {violations}"
    )


def test_fail_fast_and_no_defensive_getattr(project_context: ProjectContext) -> None:
    """Enforce Fail-Fast contracts: zero defensive getattr walling and no silent exception swallowing."""
    rule = FailFastRule()
    violations = rule.check(project_context)
    actual: Counter[str] = Counter()
    for v in violations:
        actual[f"{v.path}:{v.lineno} -> {v.message}"] += 1

    errors = ratchet("fail_fast", dict(actual), AL.FAIL_FAST_ALLOWLIST)
    assert not errors, "\n".join(errors)
    assert len(violations) == 0, f"Found {len(violations)} fail-fast violations"


def test_anti_cheat_compression(project_context: ProjectContext) -> None:
    """Detect compression cheating: semicolons, nested ternaries, and monstrous comprehensions."""
    rule = AntiCheatRule()
    violations = rule.check(project_context)
    actual: Counter[str] = Counter()
    for v in violations:
        actual[f"{v.path}:{v.lineno} -> {v.message}"] += 1

    errors = ratchet("anti_cheat", dict(actual), AL.ANTI_CHEAT_ALLOWLIST)
    assert not errors, "\n".join(errors)
    assert len(violations) == 0, f"Found {len(violations)} anti-cheat violations"


def test_no_gui_dependencies(project_context: ProjectContext) -> None:
    """Framework core modules must have zero GUI or desktop framework dependencies."""
    banned_gui = {"tkinter", "Tkinter", "_tkinter", "PyQt5", "PyQt6", "wx", "kivy"}
    found_gui: list[str] = []
    for mod_name, mod_ctx in project_context.modules.items():
        for stmt in mod_ctx.tree.body:
            import ast
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.name.split(".")[0] in banned_gui:
                        found_gui.append(f"{mod_ctx.rel_path}:{stmt.lineno} imports {alias.name}")
            elif isinstance(stmt, ast.ImportFrom) and stmt.module:
                if stmt.module.split(".")[0] in banned_gui:
                    found_gui.append(f"{mod_ctx.rel_path}:{stmt.lineno} imports from {stmt.module}")

    assert not found_gui, "GUI dependencies detected in framework:\n" + "\n".join(found_gui)


def test_fast_path_sla_non_code_files() -> None:
    """Intelligent tiered router fast-path latency for non-code files must be under 10ms."""
    router = TieredRouter()
    sample_files = [
        "README.md",
        "specs/engineering_contract.md",
        "config.yaml",
        ".gitignore",
        "docs/guidelines.txt",
    ]
    t0 = time.perf_counter()
    result = router.route_files(sample_files)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert result.status.name == "FAST_PATH"
    assert elapsed_ms < 10.0, f"Fast-path SLA breached: {elapsed_ms:.2f}ms >= 10.0ms"


def _parse_project_code_layout_modules(root: Path) -> set[str]:
    """Parse harness/**/*.py paths declared under PROJECT.md's Code Layout tree."""
    text = (root / "PROJECT.md").read_text(encoding="utf-8")
    section_match = re.search(
        r"^##\s+Code Layout\s*$\s*```[^\n]*\n(.*?)^```",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if section_match is None:
        return set()

    documented: set[str] = set()
    stack: list[str] = []
    tree_line_re = re.compile(r"^((?:[│|] {3}| {4})*)(?:├── |└── |\|-- |`-- )(.+)$")
    for raw_line in section_match.group(1).splitlines():
        entry = raw_line.split("#", 1)[0].rstrip()
        matched = tree_line_re.match(entry)
        if not matched:
            continue
        depth = len(matched.group(1)) // 4
        name = matched.group(2).strip()
        del stack[depth:]
        if name.endswith("/"):
            stack.append(name.rstrip("/"))
            continue
        rel_path = "/".join((*stack, name))
        if rel_path.startswith("harness/") and rel_path.endswith(".py"):
            documented.add(rel_path)
    return documented


def test_project_code_layout_matches_disk(project_context: ProjectContext) -> None:
    """PROJECT.md Code Layout must bidirectionally match all harness/**/*.py files on disk."""
    root = project_context.root_path
    documented = _parse_project_code_layout_modules(root)
    assert documented, "Failed to parse any harness/**/*.py entries from PROJECT.md Code Layout"

    actual_on_disk = {
        p.relative_to(root).as_posix()
        for p in (root / "harness").rglob("*.py")
        if "__pycache__" not in p.parts
    }
    scanned_paths = {m.rel_path for m in project_context.modules.values()}
    assert actual_on_disk == scanned_paths

    missing_from_doc = sorted(actual_on_disk - documented)
    stale_in_doc = sorted(documented - actual_on_disk)
    assert not missing_from_doc and not stale_in_doc, (
        f"PROJECT.md Code Layout drift detected. "
        f"Missing from PROJECT.md: {missing_from_doc}; "
        f"Stale in PROJECT.md: {stale_in_doc}"
    )


def _collect_test_contract_violations(
    ctx: ProjectContext, severities: tuple[Severity, ...]
) -> list[str]:
    """Run TestContractRule and format violations matching severities."""
    assert ctx.config.enforce_test_contract, (
        "enforce_test_contract must remain enabled in .harness.json"
    )
    violations = TestContractRule().check(ctx)
    return [
        f"{v.path}:{v.lineno} [{v.rule_name}] {v.message}"
        for v in violations
        if v.severity in severities
    ]


def test_test_contract_zero_blocking_violations(
    repo_test_context: ProjectContext,
) -> None:
    """Enforce TestContractRule zero blocking violations across repository tests."""
    assert not repo_test_context.scan_errors, (
        f"Scan errors detected across repository: {repo_test_context.scan_errors}"
    )
    blocking = _collect_test_contract_violations(
        repo_test_context, (Severity.ERROR, Severity.FATAL)
    )
    assert not blocking, (
        f"Found {len(blocking)} test contract blocking violations:\n"
        + "\n".join(blocking)
    )


def test_test_contract_zero_warnings(repo_test_context: ProjectContext) -> None:
    """Enforce TestContractRule zero warnings across repository tests."""
    warnings = _collect_test_contract_violations(
        repo_test_context, (Severity.WARNING,)
    )
    assert not warnings, (
        f"Found {len(warnings)} test contract warnings:\n" + "\n".join(warnings)
    )
