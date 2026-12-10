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
from harness.foundation.markdown_scan import (
    ScannedMarkdownLine,
    extract_single_backtick_spans,
    has_fenced_details_block,
    scan_markdown_document,
    split_markdown_table_row_raw,
    strip_inline_code_spans,
    strip_markdown_html_comments,
    unescape_markdown_table_cell,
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
        assert blade_res.is_macro_route is False
        macro_blade = BladeResult(
            blade=BladeType.ROOT_CAUSE,
            passed=False,
            score=0.0,
            fatal_cause="[P0] Macro direction mismatch",
            severity="P0",
            is_macro_route=True,
        )
        assert macro_blade.is_macro_route is True
        with pytest.raises(FrozenInstanceError):
            macro_blade.is_macro_route = False  # type: ignore[misc]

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


class TestMarkdownScanPrimitives:
    """Test CommonMark-aware L0 markdown lexical scanning primitives."""

    def test_strip_inline_code_spans_escapes_and_exact_backtick_runs(self) -> None:
        # Escaped backticks must NOT open code spans (checked BEFORE unescaping)
        assert strip_inline_code_spans(r"keep \`<占位符>\` literal") == r"keep \`<占位符>\` literal"
        assert strip_inline_code_spans(r"double \\`code` stripped") == r"double \\ stripped"
        assert strip_inline_code_spans(r"triple \\\`not_code` stays") == r"triple \\\`not_code` stays"
        # Backslash inside code span is literal in CommonMark
        assert strip_inline_code_spans(r"`code\` after") == " after"
        # Exact run-length matching: unclosed single backtick does not match double backticks
        assert strip_inline_code_spans("unclosed `<!-- real") == "unclosed `<!-- real"
        assert strip_inline_code_spans("``a`` <!-- bare --> ``b``") == " <!-- bare --> "
        assert strip_inline_code_spans("`` `<!--` `` ok") == " ok"
        assert strip_inline_code_spans("```a``b``") == "```a"
        assert extract_single_backtick_spans("A `<占位符>` B `` `<忽略>` `` C \\`<转义>`") == ("<占位符>",)

    def test_scan_markdown_document_fences_and_multiline_html_comments(self) -> None:
        doc = (
            "说明 `<!--` 起始符。\n"
            "\n"
            "## 1. 正常章节\n"
            "\n"
            "说明 `-->` 闭合符。\n"
            "<!--\n"
            "```\n"
            "## 注释内假章节\n"
            "-->\n"
            "## 2. 注释后真实章节\n"
            "~~~markdown\n"
            "<!-- 围栏内注释 -->\n"
            "## 围栏内假章节\n"
            "~~~\n"
            "````markdown\n"
            "```\n"
            "still fenced\n"
            "````\n"
        )
        scanned = scan_markdown_document(doc)
        assert all(isinstance(ln, ScannedMarkdownLine) for ln in scanned)
        # Cross-paragraph inline-code `<!--` ... `-->` must NOT swallow ## 1
        assert scanned[0].has_html_comment is False and scanned[0].in_html_comment is False
        assert scanned[2].text_no_comment == "## 1. 正常章节" and scanned[2].in_html_comment is False
        assert scanned[4].in_html_comment is False
        # Real multiline comment hides inner fence and heading; fence inside comment does not open
        assert scanned[5].has_html_comment is True and scanned[5].in_html_comment is True
        assert scanned[6].in_fence is False and scanned[6].in_html_comment is True
        assert scanned[7].in_html_comment is True and scanned[7].text_no_comment == ""
        assert scanned[8].in_html_comment is True
        # Heading immediately after comment closes is visible
        assert scanned[9].in_html_comment is False and scanned[9].text_no_comment == "## 2. 注释后真实章节"
        # Tilde fence protects inner comment and heading
        assert scanned[10].in_fence is True and scanned[11].in_fence is True
        assert scanned[11].has_html_comment is False and scanned[12].in_fence is True
        # 4-backtick outer fence is not closed by 3-backtick inner line
        assert scanned[14].in_fence is True and scanned[15].in_fence is True and scanned[16].in_fence is True

        stripped = strip_markdown_html_comments(doc)
        assert "## 1. 正常章节" in stripped
        assert "## 注释内假章节" not in stripped
        assert "## 2. 注释后真实章节" in stripped
        assert "<!-- 围栏内注释 -->" in stripped

    def test_split_table_row_raw_and_details_fenced_blocks(self) -> None:
        # Unclosed backtick must not swallow subsequent pipes; escaped backtick is not code
        assert split_markdown_table_row_raw("| `unclosed | cell2 | cell3 |") == ["`unclosed", "cell2", "cell3"]
        assert split_markdown_table_row_raw(r"| \`<占位符>\` | a \| b | tail \\|") == [
            r"\`<占位符>\`",
            r"a \| b",
            r"tail \\",
        ]
        assert split_markdown_table_row_raw("| `` `a | b` `` | `x | y` | ok |") == [
            "`` `a | b` ``",
            "`x | y`",
            "ok",
        ]
        assert unescape_markdown_table_cell(r"a \| b") == "a | b"
        assert unescape_markdown_table_cell(r"tail \\") == "tail \\"
        assert unescape_markdown_table_cell(r"`keep \| inside` and \| out") == r"`keep \| inside` and | out"
        # CommonMark §2.4: non-punctuation backslashes (Windows paths / regex) must be preserved
        assert split_markdown_table_row_raw(r"| C:\temp\foo | \d+\n | a \| b |") == [
            r"C:\temp\foo",
            r"\d+\n",
            r"a \| b",
        ]
        assert unescape_markdown_table_cell(r"C:\temp\foo") == r"C:\temp\foo"
        assert unescape_markdown_table_cell(r"\d+\n\w+") == r"\d+\n\w+"

        valid_details = "<details>\n<summary>反例</summary>\n\n```python\nassert 1 == 2\n```\n</details>\n"
        tilde_details = "<details>\n<summary>反例</summary>\n\n~~~text\nerror output\n~~~\n</details>\n"
        empty_fence = "<details>\n<summary>反例</summary>\n\n```python\n```\n</details>\n"
        fenced_example = "````markdown\n" + valid_details + "````\n"
        inline_code_tags = "请用 `<details>` 包裹：\n\n```python\nprint(1)\n```\n\n结束用 `</details>`。\n"
        valid_then_empty = (
            "<details>\n<summary>反例</summary>\n\n```python\nprint(1)\n```\n\n```\n```\n</details>\n"
        )
        assert has_fenced_details_block(valid_details) is True
        assert has_fenced_details_block(tilde_details) is True
        assert has_fenced_details_block(empty_fence) is False
        assert has_fenced_details_block(fenced_example) is False
        assert has_fenced_details_block(inline_code_tags) is False
        assert has_fenced_details_block(valid_then_empty) is True
