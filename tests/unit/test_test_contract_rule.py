"""Unit tests for TestContractRule, test module context discovery, and CLI check."""

from pathlib import Path

import pytest

from harness.cli.entrypoint import main
from harness.config.loader import load_config_from_str
from harness.config.schema import RuleConfig
from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import Severity, Violation
from harness.rules.engine import ProjectContext, RuleEngine, build_project_context
from harness.rules.test_contract_rule import TestContractRule


def _run_rule(
    tmp_path: Path,
    files: dict[str, str],
    rule_config: RuleConfig | None = None,
) -> list[Violation]:
    """Write test files under tmp_path and evaluate TestContractRule."""
    for rel_path, content in files.items():
        target = tmp_path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    ctx: ProjectContext = build_project_context(
        tmp_path, scan_dirs=(".",), rule_config=rule_config
    )
    return TestContractRule().check(ctx)


class TestTestContractBlockingRules:
    """Verify the three ERROR-level blocking categories in TestContractRule."""

    def test_quota_padding_docstring_comment_and_tier_quotas_blocked(
        self, tmp_path: Path
    ) -> None:
        """Hardcoded quota declarations in docstring, comment, and TIER_QUOTAS are ERRORs."""
        quota_line = "Total: " + "Exactly 25 tests."
        doc_code = f'"""{quota_line}"""\nfrom pkg.svc import run\ndef test_ok() -> None:\n    assert run() == 1\n'
        comment_code = (
            f"# {quota_line}\nfrom pkg.svc import run\n"
            "def test_ok() -> None:\n    assert run() == 1\n"
        )
        const_code = (
            "from pkg.svc import run\n"
            "TIER_QUOTAS = {1: 100}\n"
            "def test_ok() -> None:\n    assert run() == 1\n"
        )
        # Ordinary string literals inside functions must not trigger self-falsification.
        literal_code = (
            "from pkg.svc import run\n"
            "def test_ok() -> None:\n"
            f'    sample = "{quota_line}"\n'
            "    assert run(sample) is not None\n"
        )

        violations = _run_rule(
            tmp_path,
            {
                "tests/test_doc_quota.py": doc_code,
                "tests/test_comment_quota.py": comment_code,
                "tests/test_const_quota.py": const_code,
                "tests/test_literal_safe.py": literal_code,
            },
        )
        quota_errors = [
            v
            for v in violations
            if v.rule_name == "test_quota_padding" and v.severity == Severity.ERROR
        ]
        assert {v.path for v in quota_errors} == {
            "tests/test_doc_quota.py",
            "tests/test_comment_quota.py",
            "tests/test_const_quota.py",
        }

    def test_private_import_and_defensive_getattr_blocked(
        self, tmp_path: Path
    ) -> None:
        """Cross-module private imports and 3-arg getattr on _attr raise ERRORs."""
        code_import = (
            "from pkg.svc import _secret\n"
            "def test_priv() -> None:\n"
            "    assert _secret() == 1\n"
        )
        code_getattr = (
            "from pkg.svc import Svc\n"
            "def test_wall() -> None:\n"
            "    obj = Svc()\n"
            '    assert getattr(obj, "_x", None) is None\n'
        )
        code_dunder_ok = (
            "from pkg.svc import __version__\n"
            "def test_dunder() -> None:\n"
            "    assert isinstance(__version__, str)\n"
        )

        violations = _run_rule(
            tmp_path,
            {
                "tests/test_priv_import.py": code_import,
                "tests/test_priv_getattr.py": code_getattr,
                "tests/test_dunder_ok.py": code_dunder_ok,
            },
        )
        priv_errors = [
            v
            for v in violations
            if v.rule_name == "test_private_import" and v.severity == Severity.ERROR
        ]
        assert len(priv_errors) == 2
        assert {v.path for v in priv_errors} == {
            "tests/test_priv_import.py",
            "tests/test_priv_getattr.py",
        }

    def test_vacuous_assertions_and_empty_tests_blocked(
        self, tmp_path: Path
    ) -> None:
        """Tautological asserts and assertion-free test functions are ERRORs."""
        code = (
            "from pkg.svc import run\n\n"
            "def test_true_const() -> None:\n"
            "    _ = run()\n"
            "    assert True\n\n"
            "def test_same_const_cmp() -> None:\n"
            "    _ = run()\n"
            "    assert 1 == 1\n\n"
            "def test_bool_or_true() -> None:\n"
            "    x = run()\n"
            "    assert x or True\n\n"
            "def test_empty() -> None:\n"
            "    _ = run()\n"
            "    pass\n\n"
            "async def test_async_empty() -> None:\n"
            "    await run()\n"
        )
        violations = _run_rule(tmp_path, {"tests/test_vacuous.py": code})
        vacuous = [
            v
            for v in violations
            if v.rule_name == "test_vacuous_assertion" and v.severity == Severity.ERROR
        ]
        assert len(vacuous) == 5
        assert {v.lineno for v in vacuous} == {5, 9, 13, 15, 19}


class TestTestContractWarningRules:
    """Verify the five WARNING-level governance rules in TestContractRule."""

    def test_ephemeral_naming_warning(self, tmp_path: Path) -> None:
        """Milestone/round/probe test filenames emit test_ephemeral_naming WARNING."""
        clean_body = "from pkg.svc import run\ndef test_ok() -> None:\n    assert run() == 1\n"
        violations = _run_rule(
            tmp_path,
            {
                "tests/test_m2_chal1.py": clean_body,
                "tests/unit/test_svc.py": clean_body,
            },
        )
        ephemeral = [v for v in violations if v.rule_name == "test_ephemeral_naming"]
        assert len(ephemeral) == 1
        assert ephemeral[0].path == "tests/test_m2_chal1.py"
        assert ephemeral[0].severity == Severity.WARNING

    def test_private_method_call_warning(self, tmp_path: Path) -> None:
        """Calling obj._helper() on non-whitelisted receiver emits WARNING."""
        code = (
            "from pkg.svc import Svc\n"
            "def test_priv_call() -> None:\n"
            "    svc = Svc()\n"
            "    assert svc._helper() == 1\n"
        )
        violations = _run_rule(tmp_path, {"tests/test_priv_call.py": code})
        priv_warn = [v for v in violations if v.rule_name == "test_private_access"]
        assert len(priv_warn) == 1
        assert priv_warn[0].severity == Severity.WARNING
        assert priv_warn[0].lineno == 4

    def test_raw_doc_assertion_warning(self, tmp_path: Path) -> None:
        """Tests reading specs/*.md via .read_text() emit test_raw_doc_assertion WARNING."""
        code = (
            "from pathlib import Path\n"
            "from pkg.svc import run\n"
            "def test_doc_literal() -> None:\n"
            '    text = Path("specs/pr_contract.md").read_text(encoding="utf-8")\n'
            '    assert run(text) != ""\n'
        )
        violations = _run_rule(tmp_path, {"tests/test_doc_read.py": code})
        doc_warn = [v for v in violations if v.rule_name == "test_raw_doc_assertion"]
        assert len(doc_warn) == 1
        assert doc_warn[0].severity == Severity.WARNING
        assert doc_warn[0].lineno == 4

    def test_ungrounded_local_self_check_warning(self, tmp_path: Path) -> None:
        """Tests without production imports, custom fixtures, or exec emit WARNING."""
        code = (
            "import re\n\n"
            "def test_local_regex_only() -> None:\n"
            '    assert re.match(r"^a+$", "aaa") is not None\n\n'
            "class TestLocalOnly:\n"
            "    def test_builtin_only(self) -> None:\n"
            "        assert sorted([2, 1]) == [1, 2]\n"
        )
        violations = _run_rule(tmp_path, {"tests/test_ungrounded.py": code})
        ungrounded = [v for v in violations if v.rule_name == "test_ungrounded_case"]
        assert len(ungrounded) == 2
        assert all(v.severity == Severity.WARNING for v in ungrounded)
        assert {v.lineno for v in ungrounded} == {3, 7}

    def test_module_line_budget_warning(self, tmp_path: Path) -> None:
        """Test module exceeding warn_test_module_lines emits test_module_budget WARNING."""
        exact_lines = [
            "from pkg.svc import run",
            "def test_exact() -> None:",
        ] + [f"    v_{i} = {i}" for i in range(7)] + ["    assert run(v_0) == 0"]
        exact_code = "\n".join(exact_lines) + "\n"
        over_code = exact_code + "x_extra = 1\n"
        violations = _run_rule(
            tmp_path,
            {
                "tests/test_exact.py": exact_code,
                "tests/test_long.py": over_code,
            },
            rule_config=RuleConfig(warn_test_module_lines=10),
        )
        budget = [v for v in violations if v.rule_name == "test_module_budget"]
        assert len(budget) == 1
        assert budget[0].path == "tests/test_long.py"
        assert budget[0].severity == Severity.WARNING


class TestTestContractAllowancesAndConfig:
    """Verify valid patterns do not false-positive and configuration toggles work."""

    def test_legitimate_patterns_pass_with_zero_violations(
        self, tmp_path: Path
    ) -> None:
        """setup_method, raises, custom assertions, skip, relative imports, and self._local pass."""
        helper_code = "def _x() -> int:\n    return 7\n"
        valid_code = (
            "import pytest\n"
            "from pkg.svc import Svc, fail_op\n"
            "from .helper import _x\n\n"
            "class TestSvc:\n"
            "    def setup_method(self) -> None:\n"
            "        self.svc = Svc()\n\n"
            "    def _local(self) -> int:\n"
            "        return _x()\n\n"
            "    def test_setup_and_local_private(self) -> None:\n"
            "        assert self.svc.compute(self._local()) == 7\n\n"
            "    def test_raises_check(self) -> None:\n"
            "        with pytest.raises(ValueError):\n"
            "            fail_op()\n\n"
            "def test_custom_assertion_fixture(assertions) -> None:\n"
            "    assertions.assert_ok(True)\n\n"
            '@pytest.mark.skip(reason="not ready")\n'
            "def test_skipped_with_grounded_fixture(svc_client) -> None:\n"
            "    pass\n"
        )
        violations = _run_rule(
            tmp_path,
            {
                "tests/__init__.py": "",
                "tests/helper.py": helper_code,
                "tests/test_valid_suite.py": valid_code,
            },
        )
        assert violations == []

    def test_disable_enforce_test_contract_via_config(self, tmp_path: Path) -> None:
        """Setting enforce_test_contract=False skips TestContractRule in rule and engine."""
        bad_test = "from pkg.svc import _secret\ndef test_empty():\n    pass\n"
        violations = _run_rule(
            tmp_path,
            {"tests/test_bad.py": bad_test},
            rule_config=RuleConfig(enforce_test_contract=False),
        )
        assert violations == []

        engine = RuleEngine(config=RuleConfig(enforce_test_contract=False))
        engine_violations = engine.check_directory(tmp_path)
        assert not any(
            v.rule_name.startswith("test_") for v in engine_violations
        )

    def test_config_loader_parses_and_validates_test_contract_fields(self) -> None:
        """Loader accepts valid test contract config and rejects invalid thresholds/types."""
        cfg = load_config_from_str(
            '{"rules": {"enforce_test_contract": false, "warn_test_module_lines": 120}}',
            format_hint="json",
        )
        assert cfg.rules.enforce_test_contract is False
        assert cfg.rules.warn_test_module_lines == 120

        with pytest.raises(ConfigurationError) as exc_zero:
            load_config_from_str(
                '{"rules": {"warn_test_module_lines": 0}}', format_hint="json"
            )
        assert "warn_test_module_lines" in str(exc_zero.value.key or exc_zero.value)

        with pytest.raises(ConfigurationError) as exc_bool:
            load_config_from_str(
                '{"rules": {"warn_test_module_lines": true}}', format_hint="json"
            )
        assert "warn_test_module_lines" in str(exc_bool.value.key or exc_bool.value)


class TestTestContractEngineAndCliIntegration:
    """Verify RuleEngine directory checks, ancestor path coordinates, and CLI exit codes."""

    def test_engine_check_directory_and_ancestor_test_dir_coordinates(
        self, tmp_path: Path
    ) -> None:
        """Engine keeps production/test modules isolated even under /test/ ancestor dirs."""
        repo = tmp_path / "test" / "myproj"
        prod_mod = repo / "harness" / "svc.py"
        prod_mod.parent.mkdir(parents=True, exist_ok=True)
        prod_mod.write_text('"""Domain service."""\ndef ok() -> int:\n    return 1\n')

        test_mod = repo / "tests" / "test_svc.py"
        test_mod.parent.mkdir(parents=True, exist_ok=True)
        test_mod.write_text(
            "from harness.svc import ok\ndef test_ok() -> None:\n    assert ok() == 1\n"
        )

        ctx = build_project_context(repo, scan_dirs=("harness", "tests"))
        assert "harness.svc" in ctx.modules
        assert "tests/test_svc.py" in ctx.test_modules
        assert "tests.test_svc" not in ctx.modules
        assert RuleEngine().check_directory(repo) == []

    def test_cli_check_repo_and_tests_subdir_exit_codes(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """CLI check exits 1 on test ERRORs and 0 on clean tests for both repo and tests/."""
        prod = tmp_path / "harness" / "svc.py"
        prod.parent.mkdir(parents=True, exist_ok=True)
        prod.write_text('"""Service."""\ndef run() -> int:\n    return 1\n')

        bad_test = tmp_path / "tests" / "test_bad.py"
        bad_test.parent.mkdir(parents=True, exist_ok=True)
        bad_test.write_text(
            "from harness.svc import _secret\ndef test_bad() -> None:\n    assert True\n"
        )

        assert main(["check", str(tmp_path)]) == 1
        err_out = capsys.readouterr().out
        assert "test_private_import" in err_out
        assert "test_vacuous_assertion" in err_out

        assert main(["check", str(tmp_path / "tests")]) == 1
        sub_err_out = capsys.readouterr().out
        assert "test_private_import" in sub_err_out

        bad_test.write_text(
            "from harness.svc import run\ndef test_good() -> None:\n    assert run() == 1\n"
        )
        assert main(["check", str(tmp_path)]) == 0
        assert main(["check", str(tmp_path / "tests")]) == 0

    def test_project_root_named_test_still_enforces_production_rules(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A repository whose directory name is 'test' must classify harness/ as production."""
        marked_repo = tmp_path / "marked" / "test"
        (marked_repo / ".harness.json").parent.mkdir(parents=True, exist_ok=True)
        (marked_repo / ".harness.json").write_text("{}", encoding="utf-8")
        (marked_repo / "harness").mkdir()
        (marked_repo / "harness" / "utils.py").write_text(
            '"""Utils."""\ndef bad() -> None:\n    pass\n', encoding="utf-8"
        )
        ctx_marked = build_project_context(marked_repo, scan_dirs=(".",))
        assert "harness.utils" in ctx_marked.modules
        assert ctx_marked.test_modules == {}
        assert main(["check", str(marked_repo)]) == 1
        assert "junk_drawer" in capsys.readouterr().out

        unmarked_repo = tmp_path / "unmarked" / "test"
        (unmarked_repo / "harness").mkdir(parents=True)
        (unmarked_repo / "harness" / "utils.py").write_text(
            '"""Utils."""\ndef bad() -> None:\n    pass\n', encoding="utf-8"
        )
        ctx_unmarked = build_project_context(unmarked_repo, scan_dirs=(".",))
        assert "harness.utils" in ctx_unmarked.modules
        assert ctx_unmarked.test_modules == {}
        assert main(["check", str(unmarked_repo)]) == 1
        assert "junk_drawer" in capsys.readouterr().out

    def test_check_nested_tests_subdir_consistent_with_tests_root(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Scanning tests/unit classifies files as test_modules and blocks ERRORs like tests/."""
        for label, with_marker in (("marked", True), ("unmarked", False)):
            repo = tmp_path / label
            (repo / "harness").mkdir(parents=True)
            (repo / "harness" / "svc.py").write_text(
                '"""Service."""\ndef ok() -> int:\n    return 1\n', encoding="utf-8"
            )
            if with_marker:
                (repo / ".harness.json").write_text("{}", encoding="utf-8")
            bad = repo / "tests" / "unit" / "test_bad.py"
            bad.parent.mkdir(parents=True, exist_ok=True)
            bad.write_text(
                "from harness.svc import _priv\n"
                "def test_bad() -> None:\n"
                "    assert True\n",
                encoding="utf-8",
            )

            ctx_sub = build_project_context(repo / "tests" / "unit", scan_dirs=(".",))
            ctx_root = build_project_context(repo / "tests", scan_dirs=(".",))
            assert "tests/unit/test_bad.py" in ctx_sub.test_modules
            assert "tests/unit/test_bad.py" in ctx_root.test_modules
            assert ctx_sub.modules == {}

            assert main(["check", str(repo / "tests")]) == 1
            out_tests = capsys.readouterr().out
            assert "test_private_import" in out_tests
            assert main(["check", str(repo / "tests" / "unit")]) == 1
            out_unit = capsys.readouterr().out
            assert "test_private_import" in out_unit
            assert "test_vacuous_assertion" in out_unit

    def test_unmarked_regular_pkg_under_test_named_root_and_tests_fixtures(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Unmarked package under 'test' stays prod root while proj/tests/fixtures resolves to proj."""
        test_root = tmp_path / "unmarked" / "test"
        (test_root / "pkg").mkdir(parents=True)
        (test_root / "pkg" / "__init__.py").write_text('"""Pkg."""\n', encoding="utf-8")
        (test_root / "pkg" / "utils.py").write_text(
            '"""Utils."""\ndef bad() -> None:\n    pass\n', encoding="utf-8"
        )
        ctx_pkg = build_project_context(test_root, scan_dirs=(".",))
        assert ctx_pkg.root_path == test_root.resolve()
        assert {"pkg", "pkg.utils"}.issubset(ctx_pkg.modules)
        assert ctx_pkg.test_modules == {}
        assert main(["check", str(test_root)]) == 1
        assert "junk_drawer" in capsys.readouterr().out

        proj = tmp_path / "proj"
        (proj / "pkg").mkdir(parents=True)
        (proj / "pkg" / "app.py").write_text(
            '"""App."""\ndef ok() -> int:\n    return 1\n', encoding="utf-8"
        )
        (proj / "tests" / "fixtures").mkdir(parents=True)
        (proj / "tests" / "fixtures" / "helper.py").write_text(
            "def val() -> int:\n    return 1\n", encoding="utf-8"
        )
        (proj / "tests" / "test_app.py").write_text(
            "from pkg.app import ok\ndef test_ok() -> None:\n    assert ok() == 1\n",
            encoding="utf-8",
        )
        ctx_tests = build_project_context(proj / "tests", scan_dirs=(".",))
        assert ctx_tests.root_path == proj.resolve()
        assert ctx_tests.modules == {}
        assert "tests/test_app.py" in ctx_tests.test_modules
        assert "tests/fixtures/helper.py" in ctx_tests.test_modules

    def test_tests_pytest_ini_and_unmarked_nested_non_harness_pkg(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """tests/pytest.ini and unmarked/pkg + tests/unit both resolve root to parent repo."""
        repo = tmp_path / "repo"
        (repo / "tests").mkdir(parents=True)
        (repo / "tests" / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        (repo / "tests" / "test_svc.py").write_text(
            "from pkg.svc import run\ndef test_ok() -> None:\n    assert run() == 1\n",
            encoding="utf-8",
        )
        ctx_ini = build_project_context(repo / "tests", scan_dirs=(".",))
        assert ctx_ini.root_path == repo.resolve()
        assert ctx_ini.modules == {}
        assert "tests/test_svc.py" in ctx_ini.test_modules

        unmarked = tmp_path / "unmarked_pkg"
        (unmarked / "pkg").mkdir(parents=True)
        (unmarked / "pkg" / "svc.py").write_text(
            '"""Svc."""\ndef run() -> int:\n    return 1\n', encoding="utf-8"
        )
        (unmarked / "tests" / "unit").mkdir(parents=True)
        (unmarked / "tests" / "unit" / "test_bad.py").write_text(
            "from pkg.svc import run\ndef test_bad() -> None:\n    assert True\n",
            encoding="utf-8",
        )
        ctx_unit = build_project_context(unmarked / "tests" / "unit", scan_dirs=(".",))
        assert ctx_unit.root_path == unmarked.resolve()
        assert ctx_unit.modules == {}
        assert "tests/unit/test_bad.py" in ctx_unit.test_modules
        assert main(["check", str(unmarked / "tests" / "unit")]) == 1
        assert "test_vacuous_assertion" in capsys.readouterr().out

    def test_unmarked_symlink_and_self_loop_dirs_skipped(self, tmp_path: Path) -> None:
        """Directory symlinks, self-loops, and symlinked files are not followed during scan."""
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "utils.py").write_text(
            '"""Outside."""\ndef leak() -> int:\n    return 1\n', encoding="utf-8"
        )
        unmarked = tmp_path / "unmarked_sym"
        (unmarked / "pkg").mkdir(parents=True)
        (unmarked / "pkg" / "__init__.py").write_text('"""Pkg."""\n', encoding="utf-8")
        (unmarked / "pkg" / "svc.py").write_text(
            '"""Svc."""\ndef ok() -> int:\n    return 1\n', encoding="utf-8"
        )
        (unmarked / "loop").symlink_to(unmarked)
        (unmarked / "ext").symlink_to(outside)
        (unmarked / "pkg" / "evil.py").symlink_to(outside / "utils.py")

        ctx = build_project_context(unmarked, scan_dirs=(".",))
        assert ctx.root_path == unmarked.resolve()
        assert set(ctx.modules) == {"pkg", "pkg.svc"}
        assert ctx.test_modules == {}


class TestTestContractHardeningRegressions:
    """Regression coverage for private imports, tautologies, skip markers, and fixed-point grounding."""

    def test_private_module_imports_blocked_while_dunder_getattr_allowed(
        self, tmp_path: Path
    ) -> None:
        """import pkg._priv and from pkg._internal import PublicApi fail; __name__ getattr passes."""
        code_bad_import = (
            "import pkg._priv\n"
            "from pkg._internal import PublicApi\n"
            "def test_imports() -> None:\n"
            "    assert PublicApi() is not None\n"
        )
        code_dunder_getattr = (
            "from pkg.api import PublicApi\n"
            "def test_dunder_name() -> None:\n"
            '    assert getattr(PublicApi, "__name__", "") == "PublicApi"\n'
        )
        violations = _run_rule(
            tmp_path,
            {
                "tests/test_bad_imports.py": code_bad_import,
                "tests/test_dunder_getattr.py": code_dunder_getattr,
            },
        )
        priv = [v for v in violations if v.rule_name == "test_private_import"]
        assert len(priv) == 2
        assert all(v.path == "tests/test_bad_imports.py" for v in priv)
        assert {v.lineno for v in priv} == {1, 2}

    def test_nonempty_container_not_false_ne_tautologies_and_check_call_blocked(
        self, tmp_path: Path
    ) -> None:
        """PublicApi().check() without assert and assert [1]/not False/1 != 2 are blocked."""
        code = (
            "from pkg.api import PublicApi\n\n"
            "def test_no_assert_check_call() -> None:\n"
            "    PublicApi().check()\n\n"
            "def test_tautologies() -> None:\n"
            "    _ = PublicApi()\n"
            "    assert [1]\n"
            "    assert not False\n"
            "    assert 1 != 2\n"
        )
        violations = _run_rule(tmp_path, {"tests/test_hard_vacuous.py": code})
        vac = [
            v
            for v in violations
            if v.rule_name == "test_vacuous_assertion" and v.severity == Severity.ERROR
        ]
        assert {v.lineno for v in vac} == {3, 8, 9, 10}

    def test_path_join_specs_read_warns_while_tmp_path_non_spec_passes(
        self, tmp_path: Path
    ) -> None:
        """(Path('specs') / 'pr_contract.md').read_text() warns; tmp_path README does not."""
        code_spec_join = (
            "from pathlib import Path\n"
            "from pkg.api import PublicApi\n"
            "def test_div_spec() -> None:\n"
            '    raw = (Path("specs") / "pr_contract.md").read_text(encoding="utf-8")\n'
            "    assert PublicApi.parse(raw) is not None\n"
        )
        code_tmp_doc = (
            "from pathlib import Path\n"
            "from pkg.api import PublicApi\n"
            "def test_tmp_readme(tmp_path: Path) -> None:\n"
            '    p = tmp_path / "README.md"\n'
            '    p.write_text("# hi", encoding="utf-8")\n'
            "    assert PublicApi.parse(p.read_text(encoding='utf-8')) is not None\n"
        )
        violations = _run_rule(
            tmp_path,
            {
                "tests/test_spec_join.py": code_spec_join,
                "tests/test_tmp_doc.py": code_tmp_doc,
            },
        )
        doc_warns = [v for v in violations if v.rule_name == "test_raw_doc_assertion"]
        assert len(doc_warns) == 1
        assert doc_warns[0].path == "tests/test_spec_join.py"
        assert doc_warns[0].lineno == 4

    def test_parametrize_ungrounded_and_skip_arg_not_exempted(
        self, tmp_path: Path
    ) -> None:
        """Parametrized args do not count as custom fixtures and skip_value args do not skip."""
        code = (
            "import pytest\n\n"
            "skip_value = 1\n\n"
            '@pytest.mark.parametrize("x", [1])\n'
            "def test_param_ungrounded(x: int) -> None:\n"
            "    assert x == 1\n\n"
            '@pytest.mark.parametrize("v", [skip_value])\n'
            "def test_param_empty_not_exempt(v: int) -> None:\n"
            "    pass\n"
        )
        violations = _run_rule(tmp_path, {"tests/test_param.py": code})
        ungrounded = [v for v in violations if v.rule_name == "test_ungrounded_case"]
        vacuous = [v for v in violations if v.rule_name == "test_vacuous_assertion"]
        assert {v.lineno for v in ungrounded} == {6, 10}
        assert [v.lineno for v in vacuous] == [10]

    def test_nested_uncalled_helper_and_bare_pytest_raises_blocked(
        self, tmp_path: Path
    ) -> None:
        """Nested uncalled def helper assert and bare pytest.raises reference are rejected."""
        code = (
            "import pytest\n"
            "from pkg.svc import run\n\n"
            "def test_nested_uncalled() -> None:\n"
            "    _ = run()\n"
            "    def helper() -> None:\n"
            "        assert run() == 1\n\n"
            "def test_bare_raises() -> None:\n"
            "    _ = pytest.raises\n"
            "    _ = run()\n"
        )
        violations = _run_rule(tmp_path, {"tests/test_nested_bare.py": code})
        vac = [v for v in violations if v.rule_name == "test_vacuous_assertion"]
        assert {v.lineno for v in vac} == {4, 9}

    def test_class_and_module_skip_markers_and_four_hop_grounding_pass(
        self, tmp_path: Path
    ) -> None:
        """Class-level/module-level skip exempts empty tests; 4-hop helper chain grounds."""
        code_cls_skip = (
            "import pytest\n"
            "from pkg.svc import run\n\n"
            '@pytest.mark.skip(reason="pending")\n'
            "class TestSkipped:\n"
            "    def test_empty(self) -> None:\n"
            "        _ = run()\n"
        )
        code_mod_skip = (
            "import pytest\n"
            "from pkg.svc import run\n\n"
            'pytestmark = pytest.mark.skip(reason="module disabled")\n\n'
            "def test_empty() -> None:\n"
            "    _ = run()\n"
        )
        code_four_hops = (
            "from pkg.svc import run\n\n"
            "def a() -> int:\n"
            "    return b()\n\n"
            "def b() -> int:\n"
            "    return c()\n\n"
            "def c() -> int:\n"
            "    return d()\n\n"
            "def d() -> int:\n"
            "    return run()\n\n"
            "def test_chain() -> None:\n"
            "    assert a() == 1\n"
        )
        violations = _run_rule(
            tmp_path,
            {
                "tests/test_cls_skip.py": code_cls_skip,
                "tests/test_mod_skip.py": code_mod_skip,
                "tests/test_chain.py": code_four_hops,
            },
        )
        assert violations == []

    def test_starred_container_unpacking_and_concrete_elements(
        self, tmp_path: Path
    ) -> None:
        """Pure starred unpacking passes while concrete elements or known non-empty unpacks fail."""
        code_pass = (
            "from pkg.svc import gen, mapping\n\n"
            "def test_starred_ok() -> None:\n"
            "    assert [*gen()]\n"
            "    assert (*gen(),)\n"
            "    assert {*gen()}\n"
            "    assert {**mapping()}\n"
        )
        code_fail = (
            "from pkg.svc import gen, mapping\n\n"
            "def test_starred_vacuous() -> None:\n"
            "    assert [1, *gen()]\n"
            "    assert (*gen(), 2)\n"
            "    assert {*gen(), 0}\n"
            '    assert {**mapping(), "k": 1}\n'
            "    assert [*(1, 2)]\n"
            '    assert {**{"a": 1}}\n'
        )
        violations = _run_rule(
            tmp_path,
            {"tests/test_star_ok.py": code_pass, "tests/test_star_bad.py": code_fail},
        )
        vac = [v for v in violations if v.rule_name == "test_vacuous_assertion"]
        assert all(v.path == "tests/test_star_bad.py" for v in vac)
        assert {v.lineno for v in vac} == {4, 5, 6, 7, 8, 9}

    def test_tmp_path_specs_join_safe_while_real_specs_read_warns(
        self, tmp_path: Path
    ) -> None:
        """Temp-fixture /specs/ reads pass while real repo specs/ reads in same or other fn warn."""
        code_safe = (
            "from pathlib import Path\n"
            "from pkg.svc import parse\n\n"
            "def test_tmp_specs(tmp_path: Path, tmp_path_factory, sandbox_env) -> None:\n"
            '    p = tmp_path / "specs" / "a.md"\n'
            '    d = tmp_path_factory.mktemp("specs") / "b.md"\n'
            '    s = sandbox_env.root_dir / "specs" / "c.md"\n'
            '    fstr = f"{tmp_path}/specs/d.md"\n'
            "    _ = open(fstr)\n"
            "    assert parse(p.read_text(), d.read_bytes(), s.read_text()) is not None\n"
        )
        code_mixed = (
            "from pathlib import Path\n"
            "from pkg.svc import parse\n"
            '_REPO_ROOT = Path("repo")\n\n'
            "def test_mixed_specs(tmp_path: Path) -> None:\n"
            '    p = tmp_path / "specs" / "custom.md"\n'
            "    _ = p.read_text()\n"
            '    real = (_REPO_ROOT / "specs" / "pr_contract.md").read_text()\n'
            "    assert parse(real) is not None\n"
        )
        violations = _run_rule(
            tmp_path,
            {"tests/test_tmp_specs.py": code_safe, "tests/test_mixed_specs.py": code_mixed},
        )
        doc_warns = [v for v in violations if v.rule_name == "test_raw_doc_assertion"]
        assert len(doc_warns) == 1
        assert doc_warns[0].path == "tests/test_mixed_specs.py"
        assert doc_warns[0].lineno == 8

    def test_nested_helper_calls_and_local_shadowing(self, tmp_path: Path) -> None:
        """Called nested assert helpers pass; uncalled or shadowed no-assert helpers fail."""
        code = (
            "from pkg.svc import run\n\n"
            "def helper(x: int) -> None:\n"
            "    assert x == 1\n\n"
            "def test_nested_called_ok() -> None:\n"
            "    def check_item(v: int) -> None:\n"
            "        assert v == 1\n"
            "    check_item(run())\n\n"
            "def test_nested_uncalled_bad() -> None:\n"
            "    _ = run()\n"
            "    def check_item() -> None:\n"
            "        assert run() == 1\n\n"
            "def test_nested_shadowed_bad() -> None:\n"
            "    def helper() -> int:\n"
            "        return run()\n"
            "    helper()\n"
        )
        violations = _run_rule(tmp_path, {"tests/test_nested_helpers.py": code})
        vac = [v for v in violations if v.rule_name == "test_vacuous_assertion"]
        assert {v.lineno for v in vac} == {11, 16}

    def test_subclass_override_verification_and_super_delegation(
        self, tmp_path: Path
    ) -> None:
        """No-assert subclass override fails while un-overridden inherit and super().verify pass."""
        code = (
            "from pkg.svc import run\n\n"
            "class Base:\n"
            "    def verify(self, x: int) -> None:\n"
            "        assert x == 1\n\n"
            "class ChildBad(Base):\n"
            "    def verify(self, x: int) -> None:\n"
            "        pass\n\n"
            "class ChildInherit(Base):\n"
            "    pass\n\n"
            "class ChildSuper(Base):\n"
            "    def verify(self, x: int) -> None:\n"
            "        super().verify(x)\n\n"
            "def test_child_bad() -> None:\n"
            "    ChildBad().verify(run())\n\n"
            "class TestBadSelf(Base):\n"
            "    def verify(self, x: int) -> None:\n"
            "        pass\n"
            "    def test_bad_self(self) -> None:\n"
            "        self.verify(run())\n\n"
            "def test_child_ok() -> None:\n"
            "    ChildInherit().verify(run())\n"
            "    ChildSuper().verify(run())\n"
        )
        violations = _run_rule(tmp_path, {"tests/test_subclass_verify.py": code})
        vac = [v for v in violations if v.rule_name == "test_vacuous_assertion"]
        assert {v.lineno for v in vac} == {18, 24}
