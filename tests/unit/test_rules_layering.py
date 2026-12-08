"""Unit tests for L2 layering, cycle detection, private symbol, and primitives rules."""

import ast
from pathlib import Path

from harness.ast.standard_parser import StandardAstParser
from harness.config.schema import RuleConfig
from harness.foundation.types import Severity
from harness.rules.engine import ModuleContext, ProjectContext
from harness.rules.layering_rule import (
    CycleDetectionRule,
    LayeringRule,
    PrivateSymbolRule,
)
from harness.rules.primitives_rule import PrimitivesRule


def _create_module_context(
    rel_path: str,
    module_name: str,
    code: str,
    is_pkg: bool = False,
    is_test: bool = False,
) -> ModuleContext:
    """Build a ModuleContext from source code for isolated rule tests."""
    tree = ast.parse(code, filename=rel_path)
    lines = code.count("\n") + (0 if code.endswith("\n") else 1)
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
    """Build a ProjectContext from a dict of modules."""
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

    def test_five_node_cycle_and_disconnected_sccs_detected(self) -> None:
        """5-node cycle reports all members and disconnected cycles emit one violation per SCC."""
        ring_mods = {
            f"harness.node{i}": _create_module_context(
                f"harness/node{i}.py",
                f"harness.node{i}",
                f"import harness.node{1 if i == 5 else i + 1}\n",
            )
            for i in range(1, 6)
        }
        ring_v = CycleDetectionRule().check(_create_project_context(ring_mods))
        assert len(ring_v) == 1
        assert all(f"harness.node{i}" in ring_v[0].message for i in range(1, 6))

        multi_mods = {
            "harness.c1a": _create_module_context("harness/c1a.py", "harness.c1a", "import harness.c1b\n"),
            "harness.c1b": _create_module_context("harness/c1b.py", "harness.c1b", "import harness.c1a\n"),
            "harness.c2c": _create_module_context("harness/c2c.py", "harness.c2c", "import harness.c2d\n"),
            "harness.c2d": _create_module_context("harness/c2d.py", "harness.c2d", "import harness.c2c\n"),
            "harness.c3e": _create_module_context("harness/c3e.py", "harness.c3e", "import harness.c3f\n"),
            "harness.c3f": _create_module_context("harness/c3f.py", "harness.c3f", "val = 1\n"),
        }
        assert len(CycleDetectionRule().check(_create_project_context(multi_mods))) == 2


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

    def test_private_aliased_import_caught_and_dunder_exports_allowed(self) -> None:
        """Aliased private import is blocked while dunder exports like __version__/__all__ pass."""
        mods = {
            "harness.consumer": _create_module_context(
                "harness/consumer.py",
                "harness.consumer",
                "from harness.provider import _secret as my_secret\n",
            ),
            "harness.clean": _create_module_context(
                "harness/clean.py",
                "harness.clean",
                "from harness.provider import __version__, __all__\n",
            ),
            "harness.provider": _create_module_context(
                "harness/provider.py",
                "harness.provider",
                "_secret = 42\n__version__ = '1.0'\n__all__ = ['__version__']\n",
            ),
        }
        violations = PrivateSymbolRule().check(_create_project_context(mods))
        assert len(violations) == 1
        assert "_secret" in violations[0].message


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
