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
        assert {v.lineno for v in ungrounded} == {3, 6}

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
