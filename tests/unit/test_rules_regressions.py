"""Regression tests for wave-2 L2 rules, context builder, and ratchet edge cases."""

import ast
import os
from pathlib import Path
import tempfile

import pytest

from harness.ast.standard_parser import StandardAstParser
from harness.config import RuleConfig, load_config
from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import Severity
from harness.rules import (
    CycleDetectionRule,
    DocstringRule,
    FailFastRule,
    FunctionBudgetRule,
    LayeringRule,
    PrimitivesRule,
    PrivateSymbolRule,
    ProjectContext,
    PureInitRule,
    RuleEngine,
    build_project_context,
    extract_cycle_modules,
    ratchet,
)
from harness.rules.context_builder import ModuleContext


def _make_mod(
    rel_path: str,
    module_name: str,
    code: str,
    *,
    is_pkg: bool = False,
    is_test: bool = False,
) -> ModuleContext:
    """Create a ModuleContext from source code for isolated rule testing."""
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


def _make_ctx(
    modules: dict[str, ModuleContext],
    *,
    config: RuleConfig | None = None,
    test_modules: dict[str, ModuleContext] | None = None,
    project_roots: frozenset[str] = frozenset(),
) -> ProjectContext:
    """Create a ProjectContext for unit tests."""
    return ProjectContext(
        root_path=Path("/virtual_project"),
        modules=modules,
        config=config or RuleConfig(),
        test_modules=test_modules or {},
        project_roots=project_roots,
    )


class TestContextBuilderRegressions:
    """Verify ancestor ignore handling, /tmp ascent guard, project_roots, and scan_errors."""

    def test_ignored_ancestor_dir_and_explicit_migrations_target_remain_scannable(
        self, tmp_path: Path
    ) -> None:
        """Scanning inside an ignored ancestor dir or targeting migrations/custom.py directly works."""
        repo = tmp_path / "build" / "myproj"
        (repo / "pyproject.toml").parent.mkdir(parents=True)
        (repo / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        (repo / "app" / "migrations").mkdir(parents=True)
        (repo / "app" / "svc.py").write_text('"""Svc."""\nx = 1\n', encoding="utf-8")
        (repo / "app" / "migrations" / "0001.py").write_text("x = 1\n", encoding="utf-8")
        (repo / "app" / "migrations" / "custom.py").write_text('"""Custom."""\ny = 2\n', encoding="utf-8")

        repo_ctx = build_project_context(repo)
        assert set(repo_ctx.modules) == {"app.svc"}

        single_mig = build_project_context(repo / "app" / "migrations" / "custom.py")
        assert list(single_mig.modules) == ["app.migrations.custom"]

        dir_mig = build_project_context(repo / "app" / "migrations")
        assert set(dir_mig.modules) == {"app.migrations.0001", "app.migrations.custom"}

    def test_resolve_project_root_never_escapes_to_temp_root(self) -> None:
        """Scanning a tests directory directly beneath tempdir does not escape to /tmp."""
        temp_base = Path(tempfile.gettempdir()).resolve()
        test_dir = Path(tempfile.mkdtemp(dir=temp_base, prefix="square_test_root_"))
        nested_tests = test_dir / "tests"
        unit_sub = nested_tests / "unit"
        unit_sub.mkdir(parents=True)
        (unit_sub / "test_sample.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
        try:
            ctx_nested = build_project_context(unit_sub)
            assert ctx_nested.root_path != temp_base
            assert ctx_nested.root_path == test_dir
        finally:
            (unit_sub / "test_sample.py").unlink(missing_ok=True)
            unit_sub.rmdir()
            nested_tests.rmdir()
            test_dir.rmdir()

    def test_scan_errors_recorded_for_syntax_error_and_unreadable_dir(
        self, tmp_path: Path
    ) -> None:
        """Syntax errors and unreadable directories produce ERROR Violations via RuleEngine.run."""
        (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        (tmp_path / "app").mkdir()
        (tmp_path / "app" / "ok.py").write_text('"""Ok."""\nx = 1\n', encoding="utf-8")
        (tmp_path / "app" / "broken.py").write_text("def broken(:\n    pass\n", encoding="utf-8")

        locked_dir = tmp_path / "app" / "locked"
        locked_dir.mkdir()
        (locked_dir / "hidden.py").write_text('"""Hidden."""\nx = 1\n', encoding="utf-8")

        skip_broken = tmp_path / "fixtures" / "bad_syntax.py"
        skip_broken.parent.mkdir()
        skip_broken.write_text("def legacy_py2(:\n", encoding="utf-8")

        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        if not is_root:
            locked_dir.chmod(0o000)
        try:
            cfg = RuleConfig(allowed_layers=(), exclude_paths=("fixtures/",))
            ctx = build_project_context(tmp_path, rule_config=cfg)
            rules_found = {v.rule_name for v in ctx.scan_errors}
            assert "parse_error" in rules_found
            assert all(v.severity == Severity.ERROR for v in ctx.scan_errors)
            if not is_root:
                assert "scan_error" in rules_found

            engine = RuleEngine(config=cfg)
            engine.register_rules(engine.default_rules())
            run_violations = engine.run(ctx)
            assert any(v.rule_name == "parse_error" and v.path == "app/broken.py" for v in run_violations)
            assert not any(v.path == "fixtures/bad_syntax.py" for v in run_violations)
        finally:
            if not is_root:
                locked_dir.chmod(0o755)


class TestCycleAndLayeringRegressions:
    """Verify extract_cycle_modules, directed cycle display, LayeringRule, and PrivateSymbolRule."""

    def test_extract_cycle_modules_and_directed_cycle_message(self) -> None:
        """CycleDetectionRule preserves sorted symbol and reports real directed cycle path."""
        assert extract_cycle_modules("cycle:a -> b -> c") == ("a", "b", "c")
        assert extract_cycle_modules("import:a.b") == ()

        mods = {
            "app.a": _make_mod("app/a.py", "app.a", "import app.c\n"),
            "app.b": _make_mod("app/b.py", "app.b", "import app.a\n"),
            "app.c": _make_mod("app/c.py", "app.c", "import app.b\n"),
        }
        violations = CycleDetectionRule().check(_make_ctx(mods))
        assert len(violations) == 1
        assert violations[0].symbol == "cycle:app.a -> app.b -> app.c"
        assert extract_cycle_modules(violations[0].symbol) == ("app.a", "app.b", "app.c")
        assert "app.a -> app.c -> app.b -> app.a" in violations[0].message

    def test_cycle_detection_ignores_non_from_import_alias_as_submodule(self) -> None:
        """import pkg as b must not fabricate a dependency edge to pkg.b."""
        pkg_init = _make_mod("pkg/__init__.py", "pkg", "", is_pkg=True)
        pkg_a = _make_mod("pkg/a.py", "pkg.a", "import pkg as b\n")
        pkg_b = _make_mod("pkg/b.py", "pkg.b", "import pkg.a\n")
        ctx_ok = _make_ctx({"pkg": pkg_init, "pkg.a": pkg_a, "pkg.b": pkg_b})
        assert CycleDetectionRule().check(ctx_ok) == []

        pkg_a_real = _make_mod("pkg/a.py", "pkg.a", "import pkg.b\n")
        ctx_cycle = _make_ctx({"pkg": pkg_init, "pkg.a": pkg_a_real, "pkg.b": pkg_b})
        v_cycle = CycleDetectionRule().check(ctx_cycle)
        assert len(v_cycle) == 1
        assert v_cycle[0].symbol == "cycle:pkg.a -> pkg.b"

    def test_layering_slashes_short_names_non_from_multi_targets_and_l1_bidirectional(
        self,
    ) -> None:
        """Verify slash layers, api/db.py, import harness as cli, multi-import, and config->ast."""
        cfg_custom = RuleConfig(allowed_layers=("db/", "domain", "api/"))
        m_api_db = _make_mod("api/db.py", "api.db", "import domain.svc\n")
        m_my_db = _make_mod("myapp/db/models.py", "myapp.db.models", "import myapp.api.views\n")
        violations = LayeringRule().check(
            _make_ctx({"api.db": m_api_db, "myapp.db.models": m_my_db}, config=cfg_custom)
        )
        assert [v.path for v in violations] == ["myapp/db/models.py"]

        m_slash_src = _make_mod("app/db/repo.py", "app.db.repo", "import app.api.routes\n")
        cfg_slash = RuleConfig(allowed_layers=("app/db", "app/api"))
        assert len(LayeringRule().check(_make_ctx({"app.db.repo": m_slash_src}, config=cfg_slash))) == 1

        m_alias = _make_mod("harness/foundation/ok.py", "harness.foundation.ok", "import harness as cli\n")
        assert LayeringRule().check(_make_ctx({"harness.foundation.ok": m_alias})) == []

        m_multi = _make_mod("harness/ast/bad.py", "harness.ast.bad", "from harness import config, cli\n")
        v_multi = LayeringRule().check(_make_ctx({"harness.ast.bad": m_multi}))
        assert {v.symbol for v in v_multi} == {"peer:harness.config", "import:harness.cli"}

        m_cfg_to_ast = _make_mod(
            "harness/config/bad.py", "harness.config.bad", "from harness.ast.standard_parser import StandardAstParser\n"
        )
        m_cfg_rel_ast = _make_mod("harness/config/rel_bad.py", "harness.config.rel_bad", "from .. import ast\n")
        v_peer = LayeringRule().check(
            _make_ctx({"harness.config.bad": m_cfg_to_ast, "harness.config.rel_bad": m_cfg_rel_ast})
        )
        assert len(v_peer) == 2
        assert all("Layer 1 peer isolation violation" in v.message for v in v_peer)
        assert {v.symbol for v in v_peer} == {
            "peer:harness.ast.standard_parser.StandardAstParser",
            "peer:harness.ast",
        }

        m_cfg_intra = _make_mod("harness/config/loader.py", "harness.config.loader", "from harness.config.schema import RuleConfig\n")
        m_ast_intra = _make_mod("harness/ast/sub.py", "harness.ast.sub", "from harness.ast.standard_parser import StandardAstParser\n")
        assert LayeringRule().check(_make_ctx({"harness.config.loader": m_cfg_intra, "harness.ast.sub": m_ast_intra})) == []

    def test_layering_relative_parent_and_root_module_regressions(self) -> None:
        """Relative parent imports (from .. import api) and root modules are checked properly."""
        cfg = RuleConfig(allowed_layers=("db", "api"))
        m_rel = _make_mod("myapp/db/mod.py", "myapp.db.mod", "from .. import api\n")
        v_rel = LayeringRule().check(_make_ctx({"myapp.db.mod": m_rel}, config=cfg))
        assert len(v_rel) == 1
        assert v_rel[0].symbol == "import:myapp.api"

        m_root = _make_mod("bad_root.py", "bad_root", "from app.api import routes\n")
        cfg_root = RuleConfig(allowed_layers=("bad_root", "app.api"))
        v_root = LayeringRule().check(_make_ctx({"bad_root": m_root}, config=cfg_root))
        assert len(v_root) == 1

    def test_private_symbol_roots_lexical_scoping_and_four_missed_syntaxes(
        self, tmp_path: Path
    ) -> None:
        """PrivateSymbolRule works on single-file scans, isolates scopes, and catches 4 syntaxes."""
        (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        (tmp_path / "api").mkdir()
        (tmp_path / "db").mkdir()
        (tmp_path / "api" / "routes.py").write_text('"""API."""\ndef _helper():\n    pass\n', encoding="utf-8")
        (tmp_path / "db" / "models.py").write_text('"""DB."""\nfrom api.routes import _helper\n', encoding="utf-8")

        single_ctx = build_project_context(tmp_path / "db" / "models.py")
        assert "api" in single_ctx.project_roots
        v_single = PrivateSymbolRule().check(single_ctx)
        assert len(v_single) == 1
        assert v_single[0].symbol == "priv_import:api.routes._helper"

        code_scoped = (
            "import myapp.other as other\n"
            "def safe_param(other):\n"
            "    return other._local_ok\n"
            "def local_imp():\n"
            "    import myapp.sub as sub\n"
            "    return sub._secret\n"
            "def sibling_safe(sub):\n"
            "    return sub._also_ok\n"
        )
        code_four = (
            "import myapp.sub\n"
            "import myapp._internal\n"
            "from myapp._internal import pub\n"
            "from myapp.svc import Svc\n"
            "x = myapp.sub._priv\n"
            "svc: Svc = Svc()\n"
            "y = svc._priv\n"
            "z = Svc()._priv\n"
        )
        code_internal_ok = "from myapp._internal.helpers import pub\n"
        mods = {
            "myapp.scoped": _make_mod("myapp/scoped.py", "myapp.scoped", code_scoped),
            "myapp.four": _make_mod("myapp/four.py", "myapp.four", code_four),
            "myapp._internal.user": _make_mod("myapp/_internal/user.py", "myapp._internal.user", code_internal_ok),
        }
        v_priv = PrivateSymbolRule().check(_make_ctx(mods, project_roots=frozenset({"myapp"})))
        by_path = [(v.path, v.lineno, v.symbol) for v in v_priv]
        assert ("myapp/scoped.py", 6, "priv_attr:sub._secret") in by_path
        assert len([v for v in v_priv if v.path == "myapp/scoped.py"]) == 1
        assert {v.symbol for v in v_priv if v.path == "myapp/four.py"} == {
            "priv_attr:myapp.sub._priv",
            "priv_import:myapp._internal",
            "priv_attr:Svc._priv",
        }
        assert len([v for v in v_priv if v.path == "myapp/four.py" and v.symbol == "priv_import:myapp._internal"]) == 2
        assert [v for v in v_priv if v.path == "myapp/_internal/user.py"] == []

    @pytest.mark.parametrize(
        ("rel_path", "mod_name", "code", "is_pkg"),
        [
            ("pkg/mod.py", "pkg.mod", "import pkg.mod\n", False),
            ("pkg/mod.py", "pkg.mod", "from pkg import mod\n", False),
            ("pkg/mod.py", "pkg.mod", "from . import mod\n", False),
            ("pkg/mod.py", "pkg.mod", "from .mod import fn\n", False),
            ("pkg/mod.py", "pkg.mod", "from pkg.mod import fn\n", False),
            ("solo_mod.py", "solo_mod", "import solo_mod\n", False),
            ("pkg/__init__.py", "pkg", "import pkg\n", True),
            ("pkg/__init__.py", "pkg", "from . import *\n", True),
            ("pkg/__init__.py", "pkg", "from pkg import *\n", True),
            ("pkg/sub/__init__.py", "pkg.sub", "from .. import sub\n", True),
        ],
    )
    def test_cycle_detection_catches_self_imports(
        self, rel_path: str, mod_name: str, code: str, is_pkg: bool
    ) -> None:
        """Self-imports across module and package syntaxes raise a 1-node cycle."""
        mod = _make_mod(rel_path, mod_name, code, is_pkg=is_pkg)
        violations = CycleDetectionRule().check(_make_ctx({mod_name: mod}))
        assert len(violations) == 1
        assert violations[0].rule_name == "import_cycles"
        assert violations[0].symbol == f"cycle:{mod_name}"
        assert extract_cycle_modules(violations[0].symbol) == (mod_name,)
        assert f"{mod_name} -> {mod_name}" in violations[0].message

    def test_cycle_detection_allows_type_checking_self_import_and_pkg_submodule_reexport(
        self,
    ) -> None:
        """TYPE_CHECKING self-imports and package __init__.py submodule re-exports do not false-positive."""
        tc_mod = _make_mod(
            "harness/self_tc.py",
            "harness.self_tc",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import harness.self_tc\n",
        )
        pkg_init = _make_mod(
            "pkg/__init__.py",
            "pkg",
            "from . import sub\nfrom .sub import api\n",
            is_pkg=True,
        )
        pkg_sub = _make_mod("pkg/sub.py", "pkg.sub", "def api() -> int:\n    return 1\n")
        ctx = _make_ctx({"harness.self_tc": tc_mod, "pkg": pkg_init, "pkg.sub": pkg_sub})
        assert CycleDetectionRule().check(ctx) == []

    def test_cycle_detection_allows_single_file_pkg_init_and_all_repo_inits(self) -> None:
        """Single-file package __init__.py scans ignore unscanned submodules and pass all repo __init__.py files."""
        single_pkg = _make_mod(
            "pkg/__init__.py",
            "pkg",
            (
                "import pkg.c_ext\n"
                "from . import ext_c\n"
                "from pkg import ext_c_alias\n"
                "from .classifier import CommandClassifier\n"
                "from pkg.excluded_sub import helper\n"
            ),
            is_pkg=True,
        )
        nested_pkg = _make_mod(
            "pkg/sub/__init__.py",
            "pkg.sub",
            "from . import leaf\nfrom .leaf import api\n",
            is_pkg=True,
        )
        assert CycleDetectionRule().check(_make_ctx({"pkg": single_pkg})) == []
        assert CycleDetectionRule().check(_make_ctx({"pkg.sub": nested_pkg})) == []

        repo_root = Path(__file__).resolve().parents[2]
        cfg = load_config(repo_root / ".harness.json").rules
        engine = RuleEngine(config=cfg)
        engine.register_rules(engine.default_rules())
        init_files = sorted((repo_root / "harness").rglob("__init__.py"))
        perception_init = repo_root / "harness" / "perception" / "__init__.py"
        assert perception_init in init_files
        assert len(init_files) == 9
        for init_path in init_files:
            single_ctx = build_project_context(init_path, rule_config=cfg)
            assert engine.run(single_ctx) == [], f"Unexpected violation on {init_path}"

    def test_cycle_detection_full_repo_excluded_and_c_ext_submodules(
        self, tmp_path: Path
    ) -> None:
        """Full-repo scans ignore excluded/C-extension submodules in __init__.py while catching real cycles."""
        (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
        pkg_dir = tmp_path / "pkg"
        pkg_dir.mkdir()
        (pkg_dir / "__init__.py").write_text(
            (
                '"""Demo package."""\n'
                "import pkg.c_ext\n"
                "from . import ext_c\n"
                "from .excluded_sub import helper\n"
                "from pkg.excluded_sub import helper as helper_alias\n"
                "from .live_sub import ok\n"
                '__all__ = ["ext_c", "helper", "helper_alias", "ok"]\n'
            ),
            encoding="utf-8",
        )
        (pkg_dir / "excluded_sub.py").write_text(
            '"""Excluded."""\ndef helper() -> int:\n    return 1\n', encoding="utf-8"
        )
        (pkg_dir / "live_sub.py").write_text(
            '"""Live."""\ndef ok() -> int:\n    return 2\n', encoding="utf-8"
        )
        (pkg_dir / "c_ext.cpython-312-x86_64-linux-gnu.so").write_bytes(b"")

        cfg = RuleConfig(allowed_layers=(), exclude_paths=("pkg/excluded_sub.py",))
        ctx_ok = build_project_context(tmp_path, rule_config=cfg)
        assert set(ctx_ok.modules) == {"pkg", "pkg.live_sub"}
        assert CycleDetectionRule().check(ctx_ok) == []

        engine = RuleEngine(config=cfg)
        engine.register_rules(engine.default_rules())
        assert engine.run(ctx_ok) == []

        (pkg_dir / "live_sub.py").write_text(
            '"""Live cycle."""\nimport pkg\ndef ok() -> int:\n    return 2\n',
            encoding="utf-8",
        )
        ctx_cycle = build_project_context(tmp_path, rule_config=cfg)
        cycle_violations = CycleDetectionRule().check(ctx_cycle)
        assert len(cycle_violations) == 1
        assert cycle_violations[0].symbol == "cycle:pkg -> pkg.live_sub"


class TestPrimitivesAndMinorRuleRegressions:
    """Verify PrimitivesRule flow/annotations/scopes and budget/cleanliness/fail_fast/ratchet fixes."""

    _CFG = RuleConfig(atomic_io_allowed_paths=("app/atomic.py",))

    def test_primitives_control_flow_may_union_and_two_arg_class_and_rebind(self) -> None:
        """May-Union merges branches, 2-arg Path.replace/rename caught, and p = p.rename('b') tracks."""
        code = (
            "import pathlib\n"
            "from pathlib import Path\n"
            "def flow(cond: bool, flag: int) -> None:\n"
            "    tmp = None\n"
            "    if cond:\n"
            "        tmp = Path('a')\n"
            "    if tmp:\n"
            "        tmp.replace('b')\n"
            "    p = Path('x')\n"
            "    p = p.rename('y')\n"
            "    p.replace('z')\n"
            "    with open('f'):\n"
            "        w = Path('w')\n"
            "    w.replace('w2')\n"
            "    try:\n"
            "        t = Path('t')\n"
            "    except Path('e').replace('e2'):\n"
            "        pass\n"
            "    t.rename('t2')\n"
            "    match flag:\n"
            "        case 1 if p.replace('g'):\n"
            "            m = Path('m')\n"
            "        case _:\n"
            "            m = 'str'\n"
            "    m.replace('m2')\n"
            "    Path.replace('s', 'd')\n"
            "    pathlib.Path.rename('s2', 'd2')\n"
        )
        m = _make_mod("app/flow.py", "app.flow", code)
        violations = PrimitivesRule().check(_make_ctx({"app.flow": m}, config=self._CFG))
        lines = [v.lineno for v in violations]
        assert lines == [8, 10, 11, 14, 17, 19, 21, 25, 26, 27]

    def test_primitives_scoped_shadow_generics_and_relative_imports(self) -> None:
        """Local class Path stays scoped, generic Box[Path]/list[Path] ignored, relative imports safe."""
        code = (
            "from typing import Annotated, ClassVar, Final, Optional, Union\n"
            "from pathlib import Path\n"
            "from .os import replace\n"
            "def fake() -> None:\n"
            "    class Path:\n"
            "        def replace(self, t: str) -> None:\n"
            "            pass\n"
            "    Path().replace('x')\n"
            "def real(\n"
            "    p_opt: Optional[Path],\n"
            "    p_ann: Annotated[Path, 'meta'],\n"
            "    box: list[Path],\n"
            "    tup: tuple[Path, str],\n"
            ") -> None:\n"
            "    replace('a', 'b')\n"
            "    p_opt.replace('b')\n"
            "    p_ann.rename('c')\n"
            "    box.replace('x', 'y')\n"
            "    tup.replace('x', 'y')\n"
            "    Path('a').replace('b')\n"
        )
        m = _make_mod("app/scoped.py", "app.scoped", code)
        violations = PrimitivesRule().check(_make_ctx({"app.scoped": m}, config=self._CFG))
        assert [v.lineno for v in violations] == [16, 17, 20]

    def test_primitives_catches_module_qualified_path_cwd_and_home_chains(self) -> None:
        """pathlib.Path.cwd().replace(...) and pathlib.Path.home().rename(...) are caught."""
        code = (
            "import pathlib\n"
            "import pathlib as pl\n"
            "def f() -> None:\n"
            "    pathlib.Path.cwd().replace('x')\n"
            "    pl.Path.home().rename('y')\n"
        )
        m = _make_mod("app/cwd_ops.py", "app.cwd_ops", code)
        violations = PrimitivesRule().check(_make_ctx({"app.cwd_ops": m}, config=self._CFG))
        assert [(v.lineno, v.symbol) for v in violations] == [
            (4, "atomic:Path.replace"),
            (5, "atomic:Path.rename"),
        ]

    def test_budget_cleanliness_fail_fast_and_ratchet_regressions(self) -> None:
        """Verify FunctionBudgetRule qualname, PureInitRule tuple/tests, FailFastRule dunder/builtins, ratchet float."""
        long_body = "\n".join(f"        x_{i} = {i}" for i in range(105))
        m_budget = _make_mod("app/svc.py", "app.svc", f"class Svc:\n    def work(self):\n{long_body}\n")
        v_budget = FunctionBudgetRule().check(_make_ctx({"app.svc": m_budget}))
        assert len(v_budget) == 1
        assert v_budget[0].symbol == "fn:Svc.work"

        m_init_bad = _make_mod(
            "app/__init__.py", "app", '"""Pkg."""\nimport sys\na, b = 1, 2\nsys.modules["x"] = None\n', is_pkg=True
        )
        m_tests_init_bad = _make_mod(
            "tests/__init__.py", "tests", '"""Tests."""\nx = 1\n', is_pkg=True, is_test=True
        )
        v_init = PureInitRule().check(
            _make_ctx({"app": m_init_bad}, test_modules={"tests/__init__.py": m_tests_init_bad})
        )
        assert len(v_init) == 3

        m_doc_conj = _make_mod("app/conj.py", "app.conj", '"""处理解析以及校验，兼顾 and 清理。"""\nx = 1\n')
        m_doc_blank = _make_mod("app/blank.py", "app.blank", '"""   \n"""\nx = 1\n')
        m_doc_missing = _make_mod("app/nodoc.py", "app.nodoc", "x = 1\n")
        v_doc = DocstringRule().check(
            _make_ctx({"app.conj": m_doc_conj, "app.blank": m_doc_blank, "app.nodoc": m_doc_missing})
        )
        assert {v.path for v in v_doc} == {"app/blank.py", "app/nodoc.py"}

        code_ff = (
            "import builtins\n"
            "import builtins as b\n"
            "from builtins import Exception as E\n"
            "def ok(obj):\n"
            "    return getattr(obj, '__name__', ''), getattr(obj, '__dict__', None)\n"
            "def bad():\n"
            "    try:\n"
            "        x = 1\n"
            "    except builtins.Exception:\n"
            "        pass\n"
            "    try:\n"
            "        y = 1\n"
            "    except b.BaseException:\n"
            "        pass\n"
            "    try:\n"
            "        z = 1\n"
            "    except (ValueError, E):\n"
            "        pass\n"
        )
        v_ff = FailFastRule().check(_make_ctx({"app.ff": _make_mod("app/ff.py", "app.ff", code_ff)}))
        assert [v.rule_name for v in v_ff] == [
            "fail_fast_silent_swallowing",
            "fail_fast_silent_swallowing",
            "fail_fast_silent_swallowing",
        ]

        assert ratchet("rule", {"k": 7}, {"k": "7"}) == []
        with pytest.raises(ConfigurationError) as exc_float:
            ratchet("rule", {"k": 1}, {"k": 1.9})
        assert "got float" in str(exc_float.value)

    def test_anti_cheat_semicolon_in_fstring_text_vs_expression(self) -> None:
        """Semicolons in f-string literal text pass, while semicolons inside f-string expressions fail."""
        from harness.rules.anti_cheat_rule import AntiCheatRule

        rule = AntiCheatRule()
        assert rule.check_source('s = f"{x}; {y}"\n') == []
        expr_violations = rule.check_source('s = f"{x; y}"\n')
        assert len(expr_violations) == 1
        assert "semicolon" in expr_violations[0].rule_name
