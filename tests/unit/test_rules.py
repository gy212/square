"""Comprehensive unit test suite for all 13 architecture and ratchet rules."""

import ast
from pathlib import Path

import pytest

from harness.config.schema import RuleConfig
from harness.foundation.exceptions import (
    ArchitectureViolationError,
    ConfigurationError,
)
from harness.foundation.types import Severity, Violation
from harness.rules.anti_cheat_rule import AntiCheatRule
from harness.rules.budget_rule import FunctionBudgetRule, ModuleBudgetRule
from harness.rules.cleanliness_rule import (
    CleanlinessRule,
    DocstringRule,
    MechanicalSlicingRule,
    PureInitRule,
)
from harness.rules.engine import (
    ModuleContext,
    ProjectContext,
    RuleEngine,
    build_project_context,
)
from harness.rules.fail_fast_rule import FailFastRule
from harness.rules.layering_rule import (
    CycleDetectionRule,
    LayeringRule,
    PrivateSymbolRule,
)
from harness.rules.primitives_rule import PrimitivesRule
from harness.rules.ratchet import (
    RatchetBaseline,
    RatchetEngine,
    aggregate_violations,
    build_baseline,
    load_baseline,
    ratchet,
    save_baseline,
    violation_fingerprint,
)
from harness.rules.test_contract_rule import TestContractRule


def _create_module_context(
    rel_path: str,
    module_name: str,
    code: str,
    is_pkg: bool = False,
    is_test: bool = False,
) -> ModuleContext:
    """Helper to build a ModuleContext from code string."""
    tree = ast.parse(code, filename=rel_path)
    lines = code.count("\n") + (0 if code.endswith("\n") else 1)
    from harness.ast.standard_parser import StandardAstParser

    tokens = tuple(StandardAstParser().get_tokens_from_source(code))
    return ModuleContext(
        rel_path=rel_path,
        module_name=module_name,
        is_pkg=is_pkg,
        tree=tree,
        lines=lines,
        raw_code=code,
        tokens=tokens,
        is_test=is_test,
    )


def _create_project_context(
    modules: dict[str, ModuleContext],
    config: RuleConfig | None = None,
) -> ProjectContext:
    """Helper to build a ProjectContext from a dict of modules."""
    return ProjectContext(
        root_path=Path(__file__).resolve().parents[2],
        modules=modules,
        config=config or RuleConfig(),
    )


class TestLayeringRule:
    """Test L0~L6 monodirectional layering and peer isolation rules."""

    def test_unidirectional_layering_passes(self) -> None:
        """L1 module importing L0 module passes cleanly."""
        m0 = _create_module_context(
            "harness/foundation/types.py",
            "harness.foundation.types",
            "class Dummy:\n    pass\n",
        )
        m1 = _create_module_context(
            "harness/config/schema.py",
            "harness.config.schema",
            "from harness.foundation.types import Dummy\n",
        )
        ctx = _create_project_context(
            {"harness.foundation.types": m0, "harness.config.schema": m1}
        )

        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_reverse_layer_import_detected(self) -> None:
        """L0 module importing L1 or L2 raises Severity.ERROR violation."""
        m0 = _create_module_context(
            "harness/foundation/types.py",
            "harness.foundation.types",
            "from harness.rules.engine import RuleEngine\n",
        )
        ctx = _create_project_context({"harness.foundation.types": m0})

        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].severity == Severity.ERROR
        assert "Reverse layer import" in violations[0].message

    def test_type_checking_import_ignored(self) -> None:
        """Imports inside 'if TYPE_CHECKING:' do not trigger runtime layering violations."""
        code = (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from harness.rules.engine import RuleEngine\n"
        )
        m0 = _create_module_context(
            "harness/foundation/types.py", "harness.foundation.types", code
        )
        ctx = _create_project_context({"harness.foundation.types": m0})

        rule = LayeringRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_layer1_peer_isolation_bidirectional_and_legal_dependencies(self) -> None:
        """L1 ast <-> config imports violate peer isolation; intra-package and downward imports pass."""
        m_ast_bad = _create_module_context(
            "harness/ast/custom.py",
            "harness.ast.custom",
            "from harness.config.schema import RuleConfig\n",
        )
        m_cfg_bad = _create_module_context(
            "harness/config/custom.py",
            "harness.config.custom",
            "from harness.ast.standard_parser import StandardAstParser\nfrom .. import ast\n",
        )
        m_ast_ok = _create_module_context(
            "harness/ast/sub.py",
            "harness.ast.sub",
            "from harness.ast.base import Base\nfrom harness.foundation.types import Severity\n",
        )
        m_cfg_ok = _create_module_context(
            "harness/config/loader.py",
            "harness.config.loader",
            "from harness.config.schema import RuleConfig\nfrom harness.foundation.exceptions import ConfigurationError\n",
        )
        m_l2_ok = _create_module_context(
            "harness/rules/sample.py",
            "harness.rules.sample",
            "from harness.ast.standard_parser import StandardAstParser\nfrom harness.config.schema import RuleConfig\n",
        )

        rule = LayeringRule()
        ast_violations = rule.check(_create_project_context({"harness.ast.custom": m_ast_bad}))
        assert len(ast_violations) == 1
        assert "Layer 1 peer isolation violation" in ast_violations[0].message
        assert ast_violations[0].symbol == "peer:harness.config.schema.RuleConfig"

        cfg_violations = rule.check(_create_project_context({"harness.config.custom": m_cfg_bad}))
        assert len(cfg_violations) == 2
        assert all("Layer 1 peer isolation violation" in v.message for v in cfg_violations)
        assert {v.symbol for v in cfg_violations} == {
            "peer:harness.ast.standard_parser.StandardAstParser",
            "peer:harness.ast",
        }

        legal_ctx = _create_project_context(
            {
                "harness.ast.sub": m_ast_ok,
                "harness.config.loader": m_cfg_ok,
                "harness.rules.sample": m_l2_ok,
            }
        )
        assert rule.check(legal_ctx) == []


class TestCycleDetectionRule:
    """Test cyclic dependency detection using Tarjan's SCC algorithm."""

    def test_acyclic_graph_passes(self) -> None:
        """DAG with no cycles produces zero violations."""
        m_a = _create_module_context("harness/a.py", "harness.a", "import harness.b\n")
        m_b = _create_module_context("harness/b.py", "harness.b", "import harness.c\n")
        m_c = _create_module_context("harness/c.py", "harness.c", "x = 1\n")
        ctx = _create_project_context(
            {"harness.a": m_a, "harness.b": m_b, "harness.c": m_c}
        )

        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_direct_two_module_cycle_detected(self) -> None:
        """A <-> B mutual import cycle is detected."""
        m_a = _create_module_context("harness/a.py", "harness.a", "import harness.b\n")
        m_b = _create_module_context("harness/b.py", "harness.b", "import harness.a\n")
        ctx = _create_project_context({"harness.a": m_a, "harness.b": m_b})

        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].rule_name == "import_cycles"
        assert "Circular dependency cycle detected" in violations[0].message

    def test_transitive_three_module_cycle_detected(self) -> None:
        """A -> B -> C -> A cycle is detected."""
        m_a = _create_module_context("harness/a.py", "harness.a", "import harness.b\n")
        m_b = _create_module_context("harness/b.py", "harness.b", "import harness.c\n")
        m_c = _create_module_context("harness/c.py", "harness.c", "import harness.a\n")
        ctx = _create_project_context(
            {"harness.a": m_a, "harness.b": m_b, "harness.c": m_c}
        )

        rule = CycleDetectionRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Circular dependency cycle detected" in violations[0].message


class TestPrivateSymbolRule:
    """Test private symbol cross-module import and access restrictions."""

    def test_cross_module_private_import_detected(self) -> None:
        """Importing private symbol from another module raises violation."""
        code = "from harness.other import _internal_helper\n"
        m = _create_module_context("harness/caller.py", "harness.caller", code)
        ctx = _create_project_context({"harness.caller": m})

        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Cross-module private symbol import forbidden" in violations[0].message

    def test_cross_module_private_attribute_access_detected(self) -> None:
        """Accessing _private attribute on imported external module raises violation."""
        code = "import harness.other as other\nval = other._secret_flag\n"
        m = _create_module_context("harness/caller.py", "harness.caller", code)
        ctx = _create_project_context({"harness.caller": m})

        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert (
            "Cross-module private attribute access forbidden" in violations[0].message
        )

    def test_internal_private_access_allowed(self) -> None:
        """Internal access on self, cls, or local variables is allowed."""
        code = (
            "class Foo:\n"
            "    def __init__(self):\n"
            "        self._internal = 42\n"
            "    def bar(self):\n"
            "        return self._internal\n"
        )
        m = _create_module_context("harness/caller.py", "harness.caller", code)
        ctx = _create_project_context({"harness.caller": m})

        rule = PrivateSymbolRule()
        violations = rule.check(ctx)
        assert len(violations) == 0


class TestPrimitivesRule:
    """Test primitive single entry point enforcement and Path receiver precision."""

    _CFG = RuleConfig(
        atomic_io_allowed_paths=("harness/foundation/atomic_io.py",),
        subprocess_allowed_paths=("harness/cli/", "tests/"),
    )

    def test_empty_allowlists_disable_primitives_for_external_projects(self) -> None:
        """Default empty allowlists produce zero violations on os.replace/subprocess.run."""
        code = "import os, subprocess\nos.replace('a', 'b')\nsubprocess.run(['ls'])\n"
        m = _create_module_context("app/io.py", "app.io", code)
        ctx = _create_project_context({"app.io": m}, config=RuleConfig())
        assert PrimitivesRule().check(ctx) == []

    def test_atomic_io_in_atomic_io_module_allowed(self) -> None:
        """os.replace called inside allowed atomic_io path passes."""
        code = "import os\nos.replace('a', 'b')\n"
        m = _create_module_context(
            "harness/foundation/atomic_io.py", "harness.foundation.atomic_io", code
        )
        ctx = _create_project_context(
            {"harness.foundation.atomic_io": m}, config=self._CFG
        )
        assert PrimitivesRule().check(ctx) == []

    def test_atomic_io_outside_atomic_io_module_flagged(self) -> None:
        """os.replace called outside allowed path raises violation with stable symbol."""
        code = "import os\nos.replace('a', 'b')\n"
        m = _create_module_context(
            "harness/rules/custom.py", "harness.rules.custom", code
        )
        ctx = _create_project_context(
            {"harness.rules.custom": m}, config=self._CFG
        )
        violations = PrimitivesRule().check(ctx)
        assert len(violations) == 1
        assert (
            "Direct atomic file operation 'os.replace' forbidden"
            in violations[0].message
        )
        assert violations[0].symbol == "atomic:os.replace"

    def test_subprocess_in_disallowed_place_flagged(self) -> None:
        """subprocess.run called outside allowed dirs/globs raises violation."""
        code = "import subprocess\nsubprocess.run(['ls'])\n"
        m = _create_module_context("harness/ast/parser.py", "harness.ast.parser", code)
        ctx = _create_project_context({"harness.ast.parser": m}, config=self._CFG)
        violations = PrimitivesRule().check(ctx)
        assert len(violations) == 1
        assert (
            "Direct subprocess call 'subprocess.run' forbidden" in violations[0].message
        )
        assert violations[0].symbol == "subprocess:subprocess.run"

    def test_path_receiver_tracking_and_non_path_exemptions(self) -> None:
        """Confirmed Path receivers trigger Path.replace/rename; dataclasses.replace and df.rename pass."""
        code = (
            "from dataclasses import replace\n"
            "from pathlib import Path\n"
            "def bad(p: Path) -> None:\n"
            "    p.rename('b')\n"
            "    Path('a').replace('b')\n"
            "    (Path('a') / 'sub').replace('c')\n"
            "def safe(cfg, df, s: str) -> None:\n"
            "    _ = replace(cfg, x=1)\n"
            "    _ = df.rename({'a': 'b'})\n"
            "    _ = s.replace('a', 'b')\n"
        )
        m = _create_module_context("app/ops.py", "app.ops", code)
        ctx = _create_project_context(
            {"app.ops": m},
            config=RuleConfig(atomic_io_allowed_paths=("app/atomic.py",)),
        )
        violations = PrimitivesRule().check(ctx)
        assert len(violations) == 3
        assert [v.lineno for v in violations] == [4, 5, 6]
        assert {v.symbol for v in violations} == {
            "atomic:Path.rename",
            "atomic:Path.replace",
        }

    def test_glob_and_prefix_allowlist_matching(self) -> None:
        """Exact file, dir/ prefix, and glob patterns allow matching paths only."""
        cfg = RuleConfig(
            subprocess_allowed_paths=("app/runners/*.py", "app/cli/"),
        )
        m_glob = _create_module_context(
            "app/runners/job.py",
            "app.runners.job",
            "import subprocess\nsubprocess.run(['ok'])\n",
        )
        m_dir = _create_module_context(
            "app/cli/main.py",
            "app.cli.main",
            "import subprocess\nsubprocess.run(['ok'])\n",
        )
        m_bad = _create_module_context(
            "app/core/svc.py",
            "app.core.svc",
            "import subprocess\nsubprocess.run(['bad'])\n",
        )
        ctx = _create_project_context(
            {"app.runners.job": m_glob, "app.cli.main": m_dir, "app.core.svc": m_bad},
            config=cfg,
        )
        violations = PrimitivesRule().check(ctx)
        assert [v.path for v in violations] == ["app/core/svc.py"]

    def test_dot_dir_allowlist_and_local_path_shadowing_and_rebind(self) -> None:
        """Dot-dirs like .scripts/ match, local class Path is not flagged, and non-Path rebind clears."""
        cfg = RuleConfig(
            atomic_io_allowed_paths=("app/atomic.py",),
            subprocess_allowed_paths=(".scripts/",),
        )
        m_dot = _create_module_context(
            ".scripts/tool.py",
            "tool",
            "import subprocess\nsubprocess.run(['ok'])\n",
        )
        m_non_dot = _create_module_context(
            "scripts/tool.py",
            "scripts.tool",
            "import subprocess\nsubprocess.run(['bad'])\n",
        )
        m_rebind = _create_module_context(
            "app/rebind.py",
            "app.rebind",
            (
                "from pathlib import Path\n"
                "def f(x: str) -> str:\n"
                "    p = Path(x)\n"
                "    p = p.name\n"
                "    return p.replace('_', '-')\n"
            ),
        )
        m_local_cls = _create_module_context(
            "app/local_cls.py",
            "app.local_cls",
            (
                "class Path:\n"
                "    def replace(self, o: str) -> str:\n"
                "        return o\n"
                "res = Path().replace('x')\n"
            ),
        )
        ctx = _create_project_context(
            {
                "tool": m_dot,
                "scripts.tool": m_non_dot,
                "app.rebind": m_rebind,
                "app.local_cls": m_local_cls,
            },
            config=cfg,
        )
        violations = PrimitivesRule().check(ctx)
        assert [(v.path, v.symbol) for v in violations] == [
            ("scripts/tool.py", "subprocess:subprocess.run")
        ]

    def test_path_return_type_self_attr_right_div_and_str_union(self) -> None:
        """Detects Path.replace/rename via -> Path, self.attr, right-div, alias P, and 'Path | None'."""
        code = (
            "from pathlib import Path as P\n"
            "def get_p() -> P:\n"
            "    return P('a')\n"
            "class Mover:\n"
            "    def move(self) -> None:\n"
            "        self.target.replace('dst')\n"
            "    def __init__(self, target: 'P | None') -> None:\n"
            "        self.target = target\n"
            "def ops() -> None:\n"
            "    get_p().replace('b')\n"
            "    ('d' / P('x')).rename(target='y')\n"
        )
        m = _create_module_context("app/advanced.py", "app.advanced", code)
        ctx = _create_project_context(
            {"app.advanced": m},
            config=RuleConfig(atomic_io_allowed_paths=("app/atomic.py",)),
        )
        violations = PrimitivesRule().check(ctx)
        assert [(v.lineno, v.symbol) for v in violations] == [
            (6, "atomic:Path.replace"),
            (10, "atomic:Path.replace"),
            (11, "atomic:Path.rename"),
        ]


class TestBudgetRules:
    """Test module and function physical line budget rules."""

    def test_module_budget_under_limit(self) -> None:
        """Module under warning limit produces zero violations."""
        code = "\n".join(f"x_{i} = {i}" for i in range(100))
        m = _create_module_context("harness/small.py", "harness.small", code)
        ctx = _create_project_context({"harness.small": m})

        rule = ModuleBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_module_budget_warning_threshold(self) -> None:
        """Module between 601 and 800 lines produces Severity.WARNING."""
        code = "\n".join(f"x_{i} = {i}" for i in range(650))
        m = _create_module_context("harness/medium.py", "harness.medium", code)
        ctx = _create_project_context({"harness.medium": m})

        rule = ModuleBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].severity == Severity.WARNING

    def test_module_budget_exceeds_max_limit(self) -> None:
        """Module > 800 lines produces Severity.ERROR."""
        code = "\n".join(f"x_{i} = {i}" for i in range(850))
        m = _create_module_context("harness/huge.py", "harness.huge", code)
        ctx = _create_project_context({"harness.huge": m})

        rule = ModuleBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].severity == Severity.ERROR

    def test_function_budget_under_limit(self) -> None:
        """Function <= 100 lines passes cleanly."""
        body = "\n".join(f"    x_{i} = {i}" for i in range(30))
        code = f"def normal():\n{body}\n"
        m = _create_module_context("harness/normal_fn.py", "harness.normal_fn", code)
        ctx = _create_project_context({"harness.normal_fn": m})

        rule = FunctionBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_function_budget_exceeds_limit(self) -> None:
        """Function > 100 lines produces Severity.ERROR."""
        body = "\n".join(f"    x_{i} = {i}" for i in range(110))
        code = f"def monster():\n{body}\n"
        m = _create_module_context("harness/monster_fn.py", "harness.monster_fn", code)
        ctx = _create_project_context({"harness.monster_fn": m})

        rule = FunctionBudgetRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert violations[0].severity == Severity.ERROR
        assert "exceeding the maximum budget of 100 lines" in violations[0].message


class TestCleanlinessRules:
    """Test junk drawer ban, pure __init__.py export, and docstring rules."""

    def test_junk_drawer_names_detected(self) -> None:
        """Modules or directories named utils, helpers, common, misc are rejected."""
        m1 = _create_module_context("harness/utils.py", "harness.utils", "x = 1\n")
        m2 = _create_module_context(
            "harness/helpers/math.py", "harness.helpers.math", "x = 1\n"
        )
        m3 = _create_module_context("harness/common.py", "harness.common", "x = 1\n")
        m4 = _create_module_context("harness/misc.py", "harness.misc", "x = 1\n")

        ctx = _create_project_context(
            {
                "harness.utils": m1,
                "harness.helpers.math": m2,
                "harness.common": m3,
                "harness.misc": m4,
            }
        )
        rule = CleanlinessRule()
        violations = rule.check(ctx)
        assert len(violations) == 4
        assert all("Junk-drawer module or directory" in v.message for v in violations)

    def test_pure_init_valid_exports_pass(self) -> None:
        """__init__.py with only docstrings, imports, __all__, and __version__ passes."""
        code = (
            '"""Public API package."""\n\n'
            "from harness.rules.engine import RuleEngine\n"
            '__version__ = "1.0.0"\n'
            '__all__ = ["RuleEngine"]\n'
        )
        m = _create_module_context(
            "harness/rules/__init__.py", "harness.rules", code, is_pkg=True
        )
        ctx = _create_project_context({"harness.rules": m})

        rule = PureInitRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_pure_init_function_or_class_rejected(self) -> None:
        """__init__.py containing class or function definitions raises violation."""
        code = '"""Public API package."""\n\ndef helper_inside_init():\n    return 42\n'
        m = _create_module_context(
            "harness/rules/__init__.py", "harness.rules", code, is_pkg=True
        )
        ctx = _create_project_context({"harness.rules": m})

        rule = PureInitRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "__init__.py must only export public API" in violations[0].message

    def test_mandatory_docstring_present_passes(self) -> None:
        """Non-empty opening docstring passes regardless of conjunction wording."""
        samples = {
            "harness.ok": _create_module_context(
                "harness/ok.py", "harness.ok", '"""Defines core domain rules and engine."""\n\nx = 1\n'
            ),
            "harness.cn_conj": _create_module_context(
                "harness/cn_conj.py",
                "harness.cn_conj",
                '"""负责校验输入以及生成报告，兼顾边界处理。"""\n\nx = 1\n',
            ),
        }
        ctx = _create_project_context(samples)

        rule = DocstringRule()
        violations = rule.check(ctx)
        assert len(violations) == 0

    def test_mandatory_docstring_missing_or_blank_rejected(self) -> None:
        """Module without docstring or with whitespace-only docstring raises violation."""
        m_missing = _create_module_context("harness/bad.py", "harness.bad", "x = 1\n")
        m_blank = _create_module_context("harness/blank.py", "harness.blank", '"""   \n\t  """\nx = 1\n')
        ctx = _create_project_context({"harness.bad": m_missing, "harness.blank": m_blank})

        rule = DocstringRule()
        violations = rule.check(ctx)
        assert len(violations) == 2
        assert all("Module docstring missing or empty" in v.message for v in violations)


class TestFailFastRule:
    """Test Fail-Fast rule: defensive getattr walling and blanket exception swallowing."""

    def test_defensive_getattr_detected(self) -> None:
        """getattr(self, '_private') walling raises violation."""
        code = (
            "class Foo:\n"
            "    def check(self):\n"
            "        return getattr(self, '_state', None)\n"
        )
        m = _create_module_context("harness/foo.py", "harness.foo", code)
        ctx = _create_project_context({"harness.foo": m})

        rule = FailFastRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert (
            "Defensive getattr walling on private attribute '_state'"
            in violations[0].message
        )

    def test_blanket_exception_swallowing_detected(self) -> None:
        """'except Exception: pass' silent swallowing raises violation."""
        code = "try:\n    risky_operation()\nexcept Exception:\n    pass\n"
        m = _create_module_context("harness/swallow.py", "harness.swallow", code)
        ctx = _create_project_context({"harness.swallow": m})

        rule = FailFastRule()
        violations = rule.check(ctx)
        assert len(violations) == 1
        assert "Silent exception swallowing detected" in violations[0].message

    def test_legitimate_reraise_passes(self) -> None:
        """Exception handler that re-raises passes cleanly."""
        code = (
            "try:\n"
            "    risky_operation()\n"
            "except Exception as exc:\n"
            "    raise RuntimeError('wrapped') from exc\n"
        )
        m = _create_module_context("harness/reraise.py", "harness.reraise", code)
        ctx = _create_project_context({"harness.reraise": m})

        rule = FailFastRule()
        violations = rule.check(ctx)
        assert len(violations) == 0


class TestAntiCheatRule:
    """Test anti-cheating compression detector."""

    @pytest.fixture
    def rule(self) -> AntiCheatRule:
        return AntiCheatRule()

    def test_semicolon_chaining_detected(self, rule: AntiCheatRule) -> None:
        """Semicolon chaining on a single line raises violation."""
        code = "a = 1; b = 2; c = 3\n"
        violations = rule.check_source(code)
        assert len(violations) == 1
        assert "semicolon chaining detected" in violations[0].message

    def test_semicolon_in_string_or_comment_ignored(self, rule: AntiCheatRule) -> None:
        """Semicolons inside strings or comments are not flagged."""
        code = "msg = 'hello; world'\n# another; comment\n"
        violations = rule.check_source(code)
        assert len(violations) == 0

    def test_nested_ternary_detected(self, rule: AntiCheatRule) -> None:
        """Nested ternary expressions are flagged."""
        code = "res = x if c1 else y if c2 else z\n"
        violations = rule.check_source(code)
        assert len(violations) == 1
        assert "nested ternary expression" in violations[0].message

    def test_single_line_compound_detected(self, rule: AntiCheatRule) -> None:
        """Compound statements on a single line are flagged."""
        code = "if ready: return 42\n"
        violations = rule.check_source(code)
        assert len(violations) == 1
        assert "single-line compound 'If' statement" in violations[0].message

    def test_single_line_try_detected(self, rule: AntiCheatRule) -> None:
        """Single-line try: statement is detected and flagged."""
        code = "try: do_work()\nexcept Exception:\n    pass\n"
        violations = rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "Try" in compound_v[0].message
        assert compound_v[0].lineno == 1

    def test_single_line_else_detected(self, rule: AntiCheatRule) -> None:
        """Single-line else: blocks across if, for, while, and try statements are flagged."""
        # 1. If-else
        code_if = "if cond:\n    do_work()\nelse: fallback()\n"
        violations_if = rule.check_source(code_if)
        compound_if = [
            v for v in violations_if if "single_line_compound" in v.rule_name
        ]
        assert len(compound_if) == 1
        assert "else" in compound_if[0].message.lower()
        assert compound_if[0].lineno == 3

        # 2. For-else
        code_for = "for x in items:\n    pass\nelse: handle_empty()\n"
        violations_for = rule.check_source(code_for)
        compound_for = [
            v for v in violations_for if "single_line_compound" in v.rule_name
        ]
        assert len(compound_for) == 1
        assert "else" in compound_for[0].message.lower()

        # 3. While-else
        code_while = "while active:\n    pass\nelse: finalize()\n"
        violations_while = rule.check_source(code_while)
        compound_while = [
            v for v in violations_while if "single_line_compound" in v.rule_name
        ]
        assert len(compound_while) == 1
        assert "else" in compound_while[0].message.lower()

    def test_single_line_finally_detected(self, rule: AntiCheatRule) -> None:
        """Single-line finally: block is detected and flagged."""
        code = "try:\n    do_work()\nfinally: cleanup()\n"
        violations = rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 1
        assert "finally" in compound_v[0].message.lower()
        assert compound_v[0].lineno == 3

    def test_multiline_try_else_finally_passes(self, rule: AntiCheatRule) -> None:
        """Properly formatted multi-line try/except/else/finally statements produce 0 violations."""
        code = (
            "try:\n"
            "    do_work()\n"
            "except ValueError:\n"
            "    recover()\n"
            "else:\n"
            "    handle_success()\n"
            "finally:\n"
            "    cleanup()\n"
        )
        violations = rule.check_source(code)
        compound_v = [v for v in violations if "single_line_compound" in v.rule_name]
        assert len(compound_v) == 0

    def test_monstrous_comprehension_detected(self, rule: AntiCheatRule) -> None:
        """Comprehension with >2 generators/filters is flagged."""
        code = "res = [x for a in range(10) for b in range(10) for x in range(10) if x > 1 if a > 1]\n"
        violations = rule.check_source(code)
        assert len(violations) == 1
        assert "monstrous ListComp" in violations[0].message


class TestRatchetAndEngine:
    """Test RatchetEngine baseline verification and RuleEngine execution."""

    def test_ratchet_zero_violations_clean_pass(self) -> None:
        """Zero actual violations and empty allowlist pass with ENTRY_CEILING = 0."""
        engine = RatchetEngine(entry_ceiling=0)
        state = engine.evaluate_all({}, {})
        assert state.current_violations == 0
        assert len(state.entries) == 0

    def test_ratchet_new_violation_rejected(self) -> None:
        """Unregistered violation causes ratchet failure."""
        engine = RatchetEngine(entry_ceiling=0)
        actual = {"layering": {"harness.a -> harness.b": 1}}
        allowed: dict[str, dict[str, int]] = {}

        state = engine.evaluate_all(actual, allowed)
        assert len(state.entries) > 0
        assert any("New unregistered violation" in err for err in state.entries)

    def test_ratchet_exceeded_baseline_rejected(self) -> None:
        """Actual count > baseline limit causes ratchet failure."""
        actual = {"mod.py": 5}
        allowed = {"mod.py": 3}
        errors = ratchet(actual, allowed, rule_name="budget")
        assert len(errors) == 1
        assert "Violation count exceeded baseline" in errors[0]

    def test_ratchet_decreased_demands_update(self) -> None:
        """Actual count < baseline limit demands allowlist update."""
        actual = {"mod.py": 2}
        allowed = {"mod.py": 5}
        errors = ratchet(actual, allowed, rule_name="budget")
        assert len(errors) == 1
        assert "Violation count decreased!" in errors[0]

    def test_ratchet_eliminated_demands_deletion(self) -> None:
        """Eliminated violation demands deletion from allowlist."""
        actual: dict[str, int] = {}
        allowed = {"old_mod.py": 1}
        errors = ratchet(actual, allowed, rule_name="layering")
        assert len(errors) == 1
        assert "Violation completely eliminated!" in errors[0]

    def test_ratchet_check_and_raise_fail_fast(self) -> None:
        """RatchetEngine.check_and_raise raises ArchitectureViolationError on error."""
        engine = RatchetEngine(entry_ceiling=0)
        actual = {"layering": {"bad_dep": 1}}
        with pytest.raises(ArchitectureViolationError) as exc_info:
            engine.check_and_raise(actual, {})
        assert exc_info.value.rule_name == "ratchet"

    def test_rule_engine_run_and_check_and_raise(self) -> None:
        """RuleEngine registers rules, executes checks, and raises on blocking violations."""
        engine = RuleEngine()
        engine.register_rules([PrivateSymbolRule(), LayeringRule()])

        bad_code = "from harness.other import _private_thing\n"
        m = _create_module_context("harness/violator.py", "harness.violator", bad_code)
        ctx = _create_project_context({"harness.violator": m})

        violations = engine.run(ctx)
        assert len(violations) > 0

        with pytest.raises(ArchitectureViolationError):
            engine.check_and_raise(ctx)

    def test_ratchet_limit_edge_cases(self) -> None:
        """ratchet() handles valid limit formats and converts invalid types to ConfigurationError."""
        # Standard int and string numeric
        assert ratchet("rule", {"k": 5}, {"k": 5}) == []
        assert ratchet("rule", {"k": 0}, {"k": 0}) == []
        assert ratchet("rule", {"k": 7}, {"k": "7"}) == []

        # Tuples of varying lengths
        assert ratchet("rule", {"k": 3}, {"k": (3,)}) == []
        assert ratchet("rule", {"k": 4}, {"k": (4, "phase1")}) == []
        assert ratchet("rule", {"k": 10}, {"k": (10, "phase2", "extra_annotation")}) == []

        # Empty tuple and empty list must raise ConfigurationError
        with pytest.raises(ConfigurationError) as exc_empty_tup:
            ratchet("rule", {"k": 1}, {"k": ()})
        assert "sequence cannot be empty" in str(exc_empty_tup.value)

        with pytest.raises(ConfigurationError) as exc_empty_lst:
            ratchet("rule", {"k": 1}, {"k": []})
        assert "sequence cannot be empty" in str(exc_empty_lst.value)

        # Booleans must raise ConfigurationError (not treated as 0 or 1)
        with pytest.raises(ConfigurationError) as exc_bool:
            ratchet("rule", {"k": 1}, {"k": True})
        assert "expected integer, got boolean" in str(exc_bool.value)

        # Negative limits must raise ConfigurationError
        with pytest.raises(ConfigurationError) as exc_neg:
            ratchet("rule", {"k": 1}, {"k": -1})
        assert "cannot be negative" in str(exc_neg.value)

        # Non-numeric string must raise ConfigurationError
        with pytest.raises(ConfigurationError) as exc_str:
            ratchet("rule", {"k": 1}, {"k": "not_a_number"})
        assert "expected integer" in str(exc_str.value)

    def test_ratchet_empty_tuple_raises_configuration_error(self) -> None:
        """ratchet() raises ConfigurationError when baseline entry has empty tuple ()."""
        actual = {"harness.module": 1}
        allowed = {"harness.module": ()}

        with pytest.raises(ConfigurationError) as exc_info:
            ratchet(actual, allowed, rule_name="layering")
        assert "sequence cannot be empty" in str(exc_info.value)

    def test_ratchet_engine_evaluate_all_empty_collections(self) -> None:
        """RatchetEngine.evaluate_all handles completely empty maps and zero ceilings."""
        engine = RatchetEngine(entry_ceiling=0)
        state = engine.evaluate_all(
            actual_by_rule={"budget": {}},
            allowed_by_rule={"budget": {}},
        )
        assert state.current_violations == 0
        assert len(state.entries) == 0


class TestScanBudgetAndNestedClosure:
    """Verify incomplete directory traversal fails fast and nested helpers retain local receiver bindings."""

    def test_scan_budget_exhaustion_raises_blocking_error_while_exact_fit_succeeds(
        self, tmp_path: Path
    ) -> None:
        """Exhausting max_scan_dirs with directories still queued raises ArchitectureViolationError."""
        (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        pkg_a = tmp_path / "pkg_a"
        pkg_b = tmp_path / "pkg_b"
        pkg_a.mkdir()
        pkg_b.mkdir()
        (pkg_a / "mod_a.py").write_text('"""Module A."""\nx = 1\n', encoding="utf-8")
        (pkg_b / "mod_b.py").write_text('"""Module B."""\ny = 2\n', encoding="utf-8")

        with pytest.raises(ArchitectureViolationError) as exc_info:
            build_project_context(tmp_path, scan_dirs=(".",), max_scan_dirs=2)
        assert exc_info.value.rule_name == "scan_budget"
        assert exc_info.value.violations[0].severity == Severity.FATAL

        complete_ctx = build_project_context(tmp_path, scan_dirs=(".",), max_scan_dirs=3)
        assert set(complete_ctx.modules) == {"pkg_a.mod_a", "pkg_b.mod_b"}

    def test_nested_helper_closing_over_local_instance_retains_verified_receiver(self) -> None:
        """Called nested helper invoking checker.verify() passes while uncalled nested helper fails."""
        code_called = (
            '"""Nested closure check."""\n'
            "from app import run\n\n"
            "class Checker:\n"
            "    def verify(self, val):\n"
            "        assert val == 1\n\n"
            "def test_called_nested_closure():\n"
            "    checker = Checker()\n"
            "    def _check():\n"
            "        checker.verify(run())\n"
            "    _check()\n"
        )
        code_uncalled = (
            '"""Uncalled nested closure check."""\n'
            "from app import run\n\n"
            "class Checker:\n"
            "    def verify(self, val):\n"
            "        assert val == 1\n\n"
            "def test_uncalled_nested_closure():\n"
            "    checker = Checker()\n"
            "    run()\n"
            "    def _check():\n"
            "        checker.verify(1)\n"
        )
        rule = TestContractRule()
        m_ok = _create_module_context("tests/test_ok.py", "tests.test_ok", code_called)
        ctx_ok = ProjectContext(root_path=Path("."), modules={}, test_modules={"tests/test_ok.py": m_ok})
        assert [v for v in rule.check(ctx_ok) if v.rule_name == "test_vacuous_assertion"] == []

        m_bad = _create_module_context("tests/test_bad.py", "tests.test_bad", code_uncalled)
        ctx_bad = ProjectContext(root_path=Path("."), modules={}, test_modules={"tests/test_bad.py": m_bad})
        vacuous = [v for v in rule.check(ctx_bad) if v.rule_name == "test_vacuous_assertion"]
        assert len(vacuous) == 1
        assert "test_uncalled_nested_closure" in vacuous[0].message

    @pytest.mark.parametrize(
        "doc_expr,expected_warn",
        [
            ('Path("specs/packs/python_cli.md").read_text()', True),
            ('(Path("specs") / "packs" / "python_cli.md").read_text()', True),
            ('Path("specs/packs/nested/rules.md").read_text()', True),
            ('Path("CLAUDE.md").read_text()', True),
            ('Path("PROJECT.md").read_text()', True),
            ('Path("specs/packs/python_cli.py").read_text()', False),
            ('(tmp_path / "specs" / "packs" / "python_cli.md").read_text()', False),
        ],
    )
    def test_raw_doc_assertion_nested_specs_claude_and_project_md(
        self, doc_expr: str, expected_warn: bool
    ) -> None:
        """Direct reads of nested specs/**/*.md, CLAUDE.md, and PROJECT.md emit test_raw_doc_assertion."""
        code = (
            "from pathlib import Path\n"
            "from app import run\n\n"
            "def test_doc_read(tmp_path):\n"
            f"    text = {doc_expr}\n"
            "    assert run(text)\n"
        )
        mod = _create_module_context("tests/test_doc_check.py", "tests.test_doc_check", code)
        ctx = ProjectContext(root_path=Path("."), modules={}, test_modules={"tests/test_doc_check.py": mod})
        warns = [v for v in TestContractRule().check(ctx) if v.rule_name == "test_raw_doc_assertion"]
        assert bool(warns) is expected_warn
        if expected_warn:
            assert warns[0].severity == Severity.WARNING


class TestRuleConfigTogglesAndExternalBoundaries:
    """Verify RuleConfig boolean switches, external scanning boundaries, and false-positive fixes."""

    @pytest.mark.parametrize(
        "toggle_name,rel_path,mod_name,is_pkg,code,expected_rule",
        [
            ("ban_utils", "app/utils.py", "app.utils", False, '"""Util."""\nx = 1\n', "junk_drawer"),
            ("ban_defensive_getattr", "app/a.py", "app.a", False, '"""A."""\nclass A:\n    def f(self):\n        return getattr(self, "_x", None)\n', "fail_fast_defensive_getattr"),
            ("ban_silent_swallowing", "app/b.py", "app.b", False, '"""B."""\ntry:\n    x = 1\nexcept Exception:\n    pass\n', "fail_fast_silent_swallowing"),
            ("ban_compression_cheating", "app/c.py", "app.c", False, '"""C."""\na = 1; b = 2\n', "anti_cheat_compression.semicolon_chaining"),
            ("ban_mechanical_slicing", "app/mod_part1.py", "app.mod_part1", False, '"""Part."""\nx = 1\n', "mechanical_slicing"),
            ("pure_init_only", "app/__init__.py", "app", True, '"""Pkg."""\ndef bad():\n    return 1\n', "pure_init"),
            ("require_docstring_responsibility", "app/d.py", "app.d", False, "x = 1\n", "mandatory_docstring"),
            ("enforce_private_symbols", "app/e.py", "app.e", False, '"""E."""\nfrom app.other import _priv\n', "private_symbols"),
        ],
    )
    def test_all_rule_toggles_gate_both_engine_and_direct_check(
        self,
        tmp_path: Path,
        toggle_name: str,
        rel_path: str,
        mod_name: str,
        is_pkg: bool,
        code: str,
        expected_rule: str,
    ) -> None:
        """Toggling each RuleConfig boolean from True to False disables both RuleEngine and rule.check."""
        target = tmp_path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(code, encoding="utf-8")

        on_cfg = RuleConfig(allowed_layers=())
        off_cfg = RuleConfig(allowed_layers=(), **{toggle_name: False})

        on_violations = RuleEngine(config=on_cfg).check_directory(tmp_path)
        off_violations = RuleEngine(config=off_cfg).check_directory(tmp_path)
        assert any(v.rule_name == expected_rule for v in on_violations)
        assert not any(v.rule_name == expected_rule for v in off_violations)

        mod = _create_module_context(rel_path, mod_name, code, is_pkg=is_pkg)
        direct_rules = [
            CleanlinessRule(), PureInitRule(), DocstringRule(),
            MechanicalSlicingRule(), FailFastRule(), PrivateSymbolRule(), AntiCheatRule(),
        ]
        direct_off = [v for r in direct_rules for v in r.check(_create_project_context({mod_name: mod}, config=off_cfg))]
        assert not any(v.rule_name == expected_rule for v in direct_off)

    def test_docstring_and_private_symbol_false_positive_fixes(self) -> None:
        """Empty __init__.py, conjunction docstrings, and stdlib private imports pass; missing/blank docs fail."""
        empty_init = _create_module_context("app/__init__.py", "app", "", is_pkg=True)
        blank_init = _create_module_context("app/__init__.py", "app", '"""   """\n', is_pkg=True)
        missing_doc = _create_module_context("app/nodoc.py", "app.nodoc", "x = 1\n")
        cn_ok = _create_module_context("app/auth.py", "app.auth", '"""用户认证和授权。"""\nx = 1\n')
        cn_conj = _create_module_context(
            "app/bill.py", "app.bill", '"""负责结算以及通知，兼顾 and 校验。"""\nx = 1\n'
        )
        stdlib_priv = _create_module_context(
            "app/ext.py", "app.ext", '"""Ext."""\nimport os\nfrom typing import _GenericAlias\n_ = os._exit\n'
        )
        proj_priv = _create_module_context(
            "app/bad.py", "app.bad", '"""Bad."""\nfrom app.auth import _secret\n'
        )

        doc_rule = DocstringRule()
        assert (
            doc_rule.check(
                _create_project_context({"app": empty_init, "app.auth": cn_ok, "app.bill": cn_conj})
            )
            == []
        )
        assert len(doc_rule.check(_create_project_context({"app": blank_init}))) == 1
        assert len(doc_rule.check(_create_project_context({"app.nodoc": missing_doc}))) == 1

        priv_rule = PrivateSymbolRule()
        assert priv_rule.check(_create_project_context({"app.ext": stdlib_priv})) == []
        assert len(priv_rule.check(_create_project_context({"app.auth": cn_ok, "app.bad": proj_priv}))) == 1

    def test_context_builder_excludes_ignored_dirs_single_file_and_is_test_ssot(
        self, tmp_path: Path
    ) -> None:
        """Context builder handles single .py files, exclude_paths, ignored dirs, src collision, and is_test."""
        (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        files = {
            "app/__init__.py": "",
            "app/svc.py": '"""Service."""\ndef run() -> int:\n    return 1\n',
            "app/test_svc.py": "from app.svc import run\ndef test_run():\n    assert run() == 1\n",
            "app/svc_test.py": "from app.svc import run\ndef test_s():\n    assert run() == 1\n",
            "conftest.py": "import pytest\n",
            "unit_tests/test_u.py": "from app.svc import run\ndef test_u():\n    assert run() == 1\n",
            "src/app/svc.py": '"""Src service."""\nx = 2\n',
            "migrations/0001.py": "x = 1\n",
            ".tox/py312/lib.py": "x = 1\n",
            "gen/skip.pb.py": "x = 1\n",
            "vendor_custom/old.py": "x = 1\n",
        }
        for rel, content in files.items():
            p = tmp_path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")

        cfg = RuleConfig(exclude_paths=("*.pb.py", "vendor_custom/"))
        ctx = build_project_context(tmp_path, rule_config=cfg)
        assert ctx.scanned_files == 7
        assert set(ctx.modules) == {"app", "app.svc", "src.app.svc"}
        assert all(not m.is_test for m in ctx.modules.values())
        assert set(ctx.test_modules) == {
            "app/test_svc.py",
            "app/svc_test.py",
            "conftest.py",
            "unit_tests/test_u.py",
        }
        assert all(m.is_test for m in ctx.test_modules.values())

        single_ctx = build_project_context(tmp_path / "app" / "svc.py")
        assert single_ctx.scanned_files == 1
        assert list(single_ctx.modules) == ["app.svc"]

    def test_ast_aware_test_module_classification_avoids_prod_blindspots(
        self, tmp_path: Path
    ) -> None:
        """Production modules named test_*/*_test stay in modules; real sibling tests go to test_modules."""
        repo_root = Path(__file__).resolve().parents[2]
        square_ctx = build_project_context(repo_root, scan_dirs=("harness",))
        assert "harness.rules.test_contract_rule" in square_ctx.modules
        assert square_ctx.modules["harness.rules.test_contract_rule"].is_test is False
        assert "harness/rules/test_contract_rule.py" not in square_ctx.test_modules

        (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        files = {
            "app/ab_test.py": "x = 1; y = 2\ntry:\n    pass\nexcept Exception:\n    pass\n",
            "app/test_client.py": '"""Client."""\nclass TestClient:\n    def get(self) -> int:\n        return 1\n',
            "app/test_billing.py": "def test_invoice() -> None:\n    assert True\n",
            "conftest.py": "import pytest\n",
        }
        for rel, content in files.items():
            p = tmp_path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")

        ctx = build_project_context(tmp_path)
        assert {"app.ab_test", "app.test_client"}.issubset(ctx.modules)
        assert ctx.modules["app.ab_test"].is_test is False
        assert ctx.modules["app.test_client"].is_test is False
        assert set(ctx.test_modules) == {"app/test_billing.py", "conftest.py"}
        assert all(m.is_test for m in ctx.test_modules.values())

        engine = RuleEngine(config=RuleConfig(allowed_layers=()))
        engine.register_rules(engine.default_rules())
        violations = engine.run(ctx)
        ab_rules = {v.rule_name for v in violations if v.path == "app/ab_test.py"}
        assert {
            "mandatory_docstring",
            "fail_fast_silent_swallowing",
            "anti_cheat_compression.semicolon_chaining",
        }.issubset(ab_rules)


class TestRatchetBaselineLifecycle:
    """Verify line-independent fingerprints, baseline persistence, and RatchetEngine evaluation."""

    def test_fingerprint_ignores_lineno_and_save_load_roundtrip(self, tmp_path: Path) -> None:
        """Fingerprints remain stable across line shifts and survive atomic save/load."""
        v1 = Violation("function_budget", "app\\billing.py", 12, "too long", Severity.ERROR, symbol="fn:pay")
        v2 = Violation("function_budget", "app/billing.py", 99, "too long", Severity.ERROR, symbol="fn:pay")
        w1 = Violation("module_budget", "app/billing.py", 1, "warn", Severity.WARNING, symbol="module_lines")
        assert violation_fingerprint(v1) == "app/billing.py::fn:pay"
        assert violation_fingerprint(v1) == violation_fingerprint(v2)

        baseline = build_baseline([v1, w1])
        assert baseline.entry_ceiling == 1
        assert baseline.entries == {"function_budget": {"app/billing.py::fn:pay": 1}}

        bl_path = tmp_path / ".harness-baseline.json"
        save_baseline(bl_path, baseline)
        loaded = load_baseline(bl_path)
        assert loaded == baseline

        engine = RatchetEngine(max_ceiling=1)
        assert engine.evaluate_violations([v2], loaded).entries == ()
        # Adding a second violation triggers regression; fixing triggers tighten demand
        v_extra = Violation("fail_fast_silent_swallowing", "app/a.py", 5, "swallow", Severity.ERROR, symbol="silent_except")
        assert len(engine.evaluate_violations([v2, v_extra], loaded).entries) == 1
        assert len(engine.evaluate_violations([], loaded).entries) > 0
        assert len(RatchetEngine(max_ceiling=0).evaluate_violations([v2], loaded).entries) > 0

        bl_path.write_text("{corrupt", encoding="utf-8")
        with pytest.raises(ConfigurationError):
            load_baseline(bl_path)
        with pytest.raises(ConfigurationError):
            load_baseline(tmp_path / "missing.json")

