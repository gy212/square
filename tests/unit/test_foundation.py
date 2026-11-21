"""Unit tests covering L0 foundation primitives."""

from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

import pytest

from harness.foundation.atomic_io import (
    atomic_read_json,
    atomic_read_text,
    atomic_write_json,
    atomic_write_text,
)
from harness.foundation.exceptions import (
    AdjudicationError,
    ArchitectureViolationError,
    AtomicIOError,
    BehavioralInterceptionError,
    CaseRegistryError,
    ConfigurationError,
    GateViolationError,
    HarnessError,
)
from harness.foundation.types import (
    AdjudicationReport,
    AntiPatternCase,
    AstParseResult,
    BadMotivationType,
    BladeResult,
    BladeType,
    ExecutionContext,
    GateStatus,
    InterceptResult,
    RatchetState,
    ReviewContext,
    Severity,
    TokenInfo,
    Verdict,
    Violation,
)


class TestDomainEnums:
    """Test all domain enumeration invariants and coverage."""

    def test_bad_motivation_type_members(self) -> None:
        expected = {
            "DEFENSIVE_ANXIETY": "defensive_anxiety",
            "SYCOPHANCY": "sycophancy",
            "SHORTCUTTING": "shortcutting",
            "LEGACY_DUAL_TRACK": "legacy_dual_track",
            "SUNK_COST": "sunk_cost",
            "COMPLICITY_METRIC_INFLATION": "complicity_metric_inflation",
            "CHEATING_COMPRESSION": "cheating_compression",
            "WALL_PLASTERING": "wall_plastering",
            "BUCK_PASSING": "buck_passing",
        }
        assert len(BadMotivationType) == 9
        for name, value in expected.items():
            assert BadMotivationType[name].value == value

    def test_verdict_members(self) -> None:
        expected = {
            "REJECT_REFACTOR": "reject_refactor",
            "HOLD": "hold",
            "COMMENT": "comment",
            "MERGE": "merge",
        }
        assert len(Verdict) == 4
        for name, value in expected.items():
            assert Verdict[name].value == value

    def test_blade_type_members(self) -> None:
        expected = {
            "ROOT_CAUSE": "root_cause",
            "ABSTRACTION_GRANULARITY": "abstraction_granularity",
            "EVOLUTION_THOROUGHNESS": "evolution_thoroughness",
            "COMPLEXITY_ROI": "complexity_roi",
            "INDEPENDENT_VERIFICATION": "independent_verification",
        }
        assert len(BladeType) == 5
        for name, value in expected.items():
            assert BladeType[name].value == value

    def test_gate_status_members(self) -> None:
        expected = {
            "ALLOW": "allow",
            "FAST_PATH": "fast_path",
            "INTERCEPT_WITH_QUESTION": "intercept_with_question",
            "BLOCK": "block",
        }
        assert len(GateStatus) == 4
        for name, value in expected.items():
            assert GateStatus[name].value == value

    def test_severity_members(self) -> None:
        expected = {
            "FATAL": "fatal",
            "ERROR": "error",
            "WARNING": "warning",
            "INFO": "info",
        }
        assert len(Severity) == 4
        for name, value in expected.items():
            assert Severity[name].value == value


class TestImmutableDomainModels:
    """Test immutability, hashing, and construction of frozen dataclasses."""

    def test_violation_immutability(self) -> None:
        v = Violation(
            rule_name="layering",
            path="harness/rules/engine.py",
            lineno=42,
            message="Illegal upward import",
            severity=Severity.ERROR,
        )
        assert v.rule_name == "layering"
        assert v.lineno == 42
        with pytest.raises(FrozenInstanceError):
            v.lineno = 43  # type: ignore[misc]

    def test_ratchet_state_hashable(self) -> None:
        r1 = RatchetState(entry_ceiling=5, current_violations=2, entries=("v1", "v2"))
        r2 = RatchetState(entry_ceiling=5, current_violations=2, entries=("v1", "v2"))
        assert r1 == r2
        assert hash(r1) == hash(r2)
        s = {r1, r2}
        assert len(s) == 1

    def test_token_info_and_ast_parse_result(self) -> None:
        token = TokenInfo(
            type=1, string="def", start=(1, 0), end=(1, 3), line="def foo():\n"
        )
        assert token.string == "def"
        with pytest.raises(FrozenInstanceError):
            token.type = 2  # type: ignore[misc]

        parse_res = AstParseResult(
            rel_path="harness/ast/parser.py",
            module_name="harness.ast.parser",
            is_pkg=False,
            lines=120,
            raw_code="def foo(): pass\n",
            syntax_valid=True,
        )
        assert parse_res.syntax_valid is True
        assert parse_res.error_message is None

    def test_execution_context_and_intercept_result(self) -> None:
        ctx = ExecutionContext(
            command="git diff",
            working_dir="/home/square",
            modified_files=("a.py",),
            history_commands=("pytest",),
        )
        assert ctx.command == "git diff"

        intercept = InterceptResult(
            status=GateStatus.INTERCEPT_WITH_QUESTION,
            matched_rule="purposeless_hash_check",
            reason="Unnecessary hash verification without change",
            question="Why verify hash on untouched file?",
            motivation=BadMotivationType.DEFENSIVE_ANXIETY,
        )
        assert intercept.status == GateStatus.INTERCEPT_WITH_QUESTION
        assert intercept.motivation == BadMotivationType.DEFENSIVE_ANXIETY

    def test_blade_and_adjudication_report(self) -> None:
        blade_res = BladeResult(
            blade=BladeType.ROOT_CAUSE,
            passed=False,
            score=0.2,
            observations=("Symptom fixed downstream",),
            fatal_cause="Wiped tears in consumption view instead of root producer",
            remediation="Fix producer in foundation layer",
        )
        assert blade_res.passed is False

        review_ctx = ReviewContext(
            pr_id="PR-101",
            task_spec="Unify punch rules",
            pr_diff="+ if action == 'rear': pass",
            modified_files=("rules.py",),
        )
        assert review_ctx.pr_id == "PR-101"

        report = AdjudicationReport(
            verdict=Verdict.REJECT_REFACTOR,
            fatal_cause="Sample-anchored conditional branch",
            blade_evaluations=(blade_res,),
            markdown_output="# Verdict: REJECT",
            created_at="2026-11-14T00:00:00Z",
        )
        assert report.verdict == Verdict.REJECT_REFACTOR
        assert len(report.blade_evaluations) == 1

    def test_anti_pattern_case_immutability(self) -> None:
        case = AntiPatternCase(
            case_id="CASE-001",
            motivation=BadMotivationType.SHORTCUTTING,
            title="Hardcoded sample branch",
            bad_code_or_behavior="if action == 'punch_3': ...",
            guided_code_or_rule="Apply concept attribution three questions",
            fatal_cause_analysis="Specialized trigger instance instead of abstract law",
            tags=("ast", "rules"),
        )
        assert case.case_id == "CASE-001"
        with pytest.raises(FrozenInstanceError):
            case.title = "New title"  # type: ignore[misc]


class TestExceptionHierarchy:
    """Test domain exception hierarchy and fail-fast behavior."""

    def test_all_exceptions_inherit_harness_error(self) -> None:
        exceptions = [
            ConfigurationError("config error"),
            GateViolationError("gate error"),
            ArchitectureViolationError("arch error", rule_name="layering"),
            BehavioralInterceptionError(
                "behavior error",
                motivation=BadMotivationType.DEFENSIVE_ANXIETY,
                question="Why check?",
            ),
            AdjudicationError("adjudication error"),
            CaseRegistryError("case error"),
            AtomicIOError("io error", target_path="/tmp/f", action="write"),
        ]
        for exc in exceptions:
            assert isinstance(exc, HarnessError)
            assert isinstance(exc, Exception)

    def test_gate_violation_subclasses(self) -> None:
        arch_err = ArchitectureViolationError("Arch violation", rule_name="budgets")
        assert isinstance(arch_err, GateViolationError)

        behav_err = BehavioralInterceptionError(
            "Intercepted",
            motivation=BadMotivationType.SHORTCUTTING,
            question="Why shortcut?",
        )
        assert isinstance(behav_err, GateViolationError)

    def test_exception_string_and_details(self) -> None:
        err = HarnessError("General failure", details={"key": "val"})
        assert "General failure" in str(err)
        assert "'key': 'val'" in str(err)

        config_err = ConfigurationError(
            "Invalid field", path="harness.yaml", key="rules.max_module_lines"
        )
        assert config_err.path == "harness.yaml"
        assert config_err.key == "rules.max_module_lines"
        assert "harness.yaml" in str(config_err)

        arch_err = ArchitectureViolationError(
            "Budget exceeded",
            rule_name="budget_rule",
            violations=(Violation("budget", "foo.py", 1, "Exceeded 800 lines"),),
        )
        assert arch_err.rule_name == "budget_rule"
        assert len(arch_err.violations) == 1
        assert "violations_count" in arch_err.details

        atomic_err = AtomicIOError(
            "Write failed", target_path="/tmp/target.txt", action="write"
        )
        assert atomic_err.target_path == "/tmp/target.txt"
        assert atomic_err.action == "write"


class TestAtomicIO:
    """Test crash-safe atomic IO operations and failure handling."""

    def test_atomic_write_and_read_text(self, tmp_path: Path) -> None:
        file_path = tmp_path / "sub" / "test.txt"
        content = "Hello, Harness! 🚀\nLine 2 with Chinese: 测试原子写入"
        atomic_write_text(file_path, content)

        assert file_path.exists()
        read_back = atomic_read_text(file_path)
        assert read_back == content

    def test_atomic_write_overwrite(self, tmp_path: Path) -> None:
        file_path = tmp_path / "target.txt"
        atomic_write_text(file_path, "Initial content")
        assert atomic_read_text(file_path) == "Initial content"

        atomic_write_text(file_path, "Updated content")
        assert atomic_read_text(file_path) == "Updated content"

    def test_atomic_read_nonexistent_file_raises_not_found(
        self, tmp_path: Path
    ) -> None:
        file_path = tmp_path / "nonexistent.txt"
        with pytest.raises(FileNotFoundError):
            atomic_read_text(file_path)

    def test_atomic_write_and_read_json(self, tmp_path: Path) -> None:
        json_path = tmp_path / "config.json"
        data = {
            "name": "harness",
            "count": 42,
            "items": ["a", "b", "c"],
            "nested": {"active": True},
        }
        atomic_write_json(json_path, data)
        assert json_path.exists()

        loaded = atomic_read_json(json_path)
        assert loaded == data

    def test_atomic_read_json_invalid_syntax_raises_atomic_error(
        self, tmp_path: Path
    ) -> None:
        bad_json = tmp_path / "bad.json"
        bad_json.write_text("{ unquoted_key: 123 ", encoding="utf-8")

        with pytest.raises(AtomicIOError) as exc_info:
            atomic_read_json(bad_json)
        assert exc_info.value.action == "deserialize"

    def test_atomic_write_json_unserializable_raises_atomic_error(
        self, tmp_path: Path
    ) -> None:
        class Unserializable:
            pass

        bad_path = tmp_path / "bad_data.json"
        with pytest.raises(AtomicIOError) as exc_info:
            atomic_write_json(bad_path, {"obj": Unserializable()})
        assert exc_info.value.action == "serialize"

    def test_atomic_write_cleans_up_temp_on_replace_failure(
        self, tmp_path: Path
    ) -> None:
        target_path = tmp_path / "locked.txt"
        with patch("os.replace", side_effect=OSError("Disk write protected")):
            with pytest.raises(AtomicIOError) as exc_info:
                atomic_write_text(target_path, "Content doomed to fail")
            assert exc_info.value.action == "write"

        # Verify no .tmp files leaked in directory
        tmp_files = list(tmp_path.glob("*.tmp*"))
        assert len(tmp_files) == 0
