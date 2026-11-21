"""Unit tests covering L5 case models and registry persistence."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path

import pytest

from harness.cases.models import (
    case_from_dict,
    case_to_dict,
    validate_case,
)
from harness.cases.registry import CaseRegistry
from harness.config.schema import CaseConfig
from harness.foundation.exceptions import CaseRegistryError, HarnessError
from harness.foundation.types import AntiPatternCase, BadMotivationType


class TestAntiPatternCaseModels:
    """Test case validation, serialization, and deserialization primitives."""

    def test_validate_case_success(self) -> None:
        case = AntiPatternCase(
            case_id="case_001",
            motivation=BadMotivationType.SHORTCUTTING,
            title="Sample Shortcut",
            bad_code_or_behavior="if sample == 1: pass",
            guided_code_or_rule="Extract policy",
            fatal_cause_analysis="Violates abstraction",
            tags=("test", "shortcut"),
        )
        assert validate_case(case) is None

    def test_validate_case_non_instance_raises(self) -> None:
        with pytest.raises(CaseRegistryError):
            validate_case("not_a_case")  # type: ignore[arg-type]

    def test_validate_case_empty_id_raises(self) -> None:
        case = AntiPatternCase(
            case_id="",
            motivation=BadMotivationType.SHORTCUTTING,
            title="Title",
            bad_code_or_behavior="bad()",
            guided_code_or_rule="good()",
            fatal_cause_analysis="cause",
        )
        with pytest.raises(CaseRegistryError):
            validate_case(case)

    def test_validate_case_path_traversal_id_raises(self) -> None:
        case = AntiPatternCase(
            case_id="../../etc/passwd",
            motivation=BadMotivationType.SHORTCUTTING,
            title="Title",
            bad_code_or_behavior="bad()",
            guided_code_or_rule="good()",
            fatal_cause_analysis="cause",
        )
        with pytest.raises(CaseRegistryError):
            validate_case(case)

    def test_validate_case_invalid_motivation_raises(self) -> None:
        case = AntiPatternCase(
            case_id="valid_id",
            motivation="unknown_motivation_type",  # type: ignore[arg-type]
            title="Title",
            bad_code_or_behavior="bad()",
            guided_code_or_rule="good()",
            fatal_cause_analysis="cause",
        )
        with pytest.raises(CaseRegistryError):
            validate_case(case)

    def test_validate_case_empty_fields_raise(self) -> None:
        for field_name in (
            "title",
            "bad_code_or_behavior",
            "guided_code_or_rule",
            "fatal_cause_analysis",
        ):
            kwargs = {
                "case_id": "valid_id",
                "motivation": BadMotivationType.SHORTCUTTING,
                "title": "Title",
                "bad_code_or_behavior": "bad()",
                "guided_code_or_rule": "good()",
                "fatal_cause_analysis": "cause",
            }
            kwargs[field_name] = "   "
            with pytest.raises(CaseRegistryError):
                validate_case(AntiPatternCase(**kwargs))

    def test_case_dict_roundtrip(self) -> None:
        original = AntiPatternCase(
            case_id="roundtrip_01",
            motivation=BadMotivationType.DEFENSIVE_ANXIETY,
            title="Obsessive Hashing",
            bad_code_or_behavior="md5sum f.py",
            guided_code_or_rule="Cease checking",
            fatal_cause_analysis="Performative check",
            tags=("hash", "anxiety"),
            created_at="2026-11-14T00:00:00Z",
        )
        data = case_to_dict(original)
        assert data["case_id"] == "roundtrip_01"
        assert data["motivation"] == "defensive_anxiety"

        reconstructed = case_from_dict(data)
        assert reconstructed.case_id == original.case_id
        assert reconstructed.motivation == original.motivation
        assert reconstructed.title == original.title
        assert reconstructed.tags == original.tags

    def test_case_from_dict_non_dict_raises(self) -> None:
        with pytest.raises(CaseRegistryError):
            case_from_dict("invalid_payload")  # type: ignore[arg-type]


class TestCaseRegistryPersistence:
    """Test CaseRegistry atomic JSONL operations, concurrency, and querying."""

    def test_add_and_get_case(self, tmp_path: Path) -> None:
        db_file = tmp_path / "cases.jsonl"
        registry = CaseRegistry(db_file)
        assert registry.storage_path == db_file.resolve()

        case = AntiPatternCase(
            case_id="c_01",
            motivation=BadMotivationType.SHORTCUTTING,
            title="Sample Branch",
            bad_code_or_behavior="if x == 1: pass",
            guided_code_or_rule="Extract strategy",
            fatal_cause_analysis="Ad hoc shortcut",
        )
        registry.add_case(case)

        fetched = registry.get_case("c_01")
        assert fetched is not None
        assert fetched.case_id == "c_01"
        assert fetched.title == "Sample Branch"

    def test_duplicate_case_id_rejected(self, tmp_path: Path) -> None:
        db_file = tmp_path / "cases.jsonl"
        registry = CaseRegistry(db_file)
        case = AntiPatternCase(
            case_id="dup_id",
            motivation=BadMotivationType.SHORTCUTTING,
            title="T",
            bad_code_or_behavior="b",
            guided_code_or_rule="g",
            fatal_cause_analysis="c",
        )
        registry.add_case(case)
        with pytest.raises(HarnessError):
            registry.add_case(case)

    def test_get_nonexistent_returns_none(self, tmp_path: Path) -> None:
        registry = CaseRegistry(tmp_path / "absent.jsonl")
        assert registry.get_case("missing") is None

    def test_query_empty_file_returns_empty_list(self, tmp_path: Path) -> None:
        db_file = tmp_path / "empty.jsonl"
        db_file.write_text("", encoding="utf-8")
        registry = CaseRegistry(db_file)
        assert registry.list_cases() == []

    def test_list_cases_with_motivation_and_keyword_filters(
        self, tmp_path: Path
    ) -> None:
        registry = CaseRegistry(tmp_path / "cases.jsonl")
        c1 = AntiPatternCase(
            "c1",
            BadMotivationType.SHORTCUTTING,
            "Alpha Strategy",
            "b",
            "g",
            "f",
            ("tag1",),
        )
        c2 = AntiPatternCase(
            "c2",
            BadMotivationType.SHORTCUTTING,
            "Beta Strategy",
            "b",
            "g",
            "f",
            ("tag2",),
        )
        c3 = AntiPatternCase(
            "c3",
            BadMotivationType.DEFENSIVE_ANXIETY,
            "Gamma Check",
            "b",
            "g",
            "f",
            ("tag1",),
        )
        registry.add_case(c1)
        registry.add_case(c2)
        registry.add_case(c3)

        assert len(registry.list_cases(motivation=BadMotivationType.SHORTCUTTING)) == 2
        assert len(registry.list_cases(tag="tag1")) == 2
        assert len(registry.list_cases(filter_by="Gamma")) == 1

    def test_export_few_shot_prompt_and_alias(self, tmp_path: Path) -> None:
        registry = CaseRegistry(tmp_path / "cases.jsonl")
        c = AntiPatternCase(
            "c1",
            BadMotivationType.SHORTCUTTING,
            "Observed Anti-Pattern",
            "bad()",
            "good()",
            "Fatal cause summary",
        )
        registry.add_case(c)

        prompt = registry.export_few_shot_prompt(limit=2)
        assert "Observed Anti-Pattern" in prompt
        assert "bad()" in prompt
        assert "good()" in prompt

        alias_prompt = registry.get_few_shot_examples(
            motivation_type=BadMotivationType.SHORTCUTTING, limit=2
        )
        assert alias_prompt == prompt

    def test_export_few_shot_prompt_empty_when_no_cases(self, tmp_path: Path) -> None:
        registry = CaseRegistry(tmp_path / "empty.jsonl")
        assert registry.export_few_shot_prompt() == ""

    def test_concurrent_multithreaded_adds(self, tmp_path: Path) -> None:
        db_file = tmp_path / "concurrent.jsonl"
        registry = CaseRegistry(db_file)

        def _worker(i: int) -> None:
            case = AntiPatternCase(
                case_id=f"thread_case_{i}",
                motivation=BadMotivationType.SHORTCUTTING,
                title=f"Concurrent Item {i}",
                bad_code_or_behavior=f"bad_{i}()",
                guided_code_or_rule=f"good_{i}()",
                fatal_cause_analysis=f"cause_{i}",
            )
            registry.add_case(case)

        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(_worker, i) for i in range(15)]
            for fut in as_completed(futures):
                fut.result()

        lines = [
            line.strip()
            for line in db_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert len(lines) == 15
        for line in lines:
            parsed = json.loads(line)
            assert "thread_case_" in parsed["case_id"]

    def test_null_byte_snippet_handled_safely(self, tmp_path: Path) -> None:
        registry = CaseRegistry(tmp_path / "null_byte.jsonl")
        case = AntiPatternCase(
            case_id="null_byte_case",
            motivation=BadMotivationType.SHORTCUTTING,
            title="Contains Null Byte",
            bad_code_or_behavior="payload = '\x00'",
            guided_code_or_rule="payload = ''",
            fatal_cause_analysis="Zero byte payload",
        )
        registry.add_case(case)
        loaded = registry.get_case("null_byte_case")
        assert loaded is not None
        assert loaded.case_id == "null_byte_case"

    def test_default_path_matches_case_config_and_format_hook_hint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        default_reg = CaseRegistry()
        expected = (tmp_path / CaseConfig().registry_path).resolve()
        assert default_reg.storage_path == expected

        c1 = AntiPatternCase(
            case_id="hook_01",
            motivation=BadMotivationType.DEFENSIVE_ANXIETY,
            title="禁止无意义哈希自检",
            bad_code_or_behavior="md5sum f.py",
            guided_code_or_rule="单点测试验证即停",
            fatal_cause_analysis="重复校验浪费配额",
        )
        c2 = AntiPatternCase(
            case_id="hook_02",
            motivation=BadMotivationType.DEFENSIVE_ANXIETY,
            title="禁止全量盲跑测试",
            bad_code_or_behavior="pytest",
            guided_code_or_rule="仅定向跑受影响单测",
            fatal_cause_analysis="无边界全量扫跑",
        )
        c3 = AntiPatternCase(
            case_id="hook_03",
            motivation=BadMotivationType.DEFENSIVE_ANXIETY,
            title="第三条案例应受 limit=2 限制",
            bad_code_or_behavior="sha256sum a.py",
            guided_code_or_rule="省略无意义校验",
            fatal_cause_analysis="冗余校验",
        )
        default_reg.add_case(c1)
        default_reg.add_case(c2)
        default_reg.add_case(c3)

        hint = default_reg.format_hook_hint(BadMotivationType.DEFENSIVE_ANXIETY, limit=2)
        assert "hook_01" in hint
        assert "hook_02" in hint
        assert "hook_03" not in hint
        assert "单点测试验证即停" in hint
        assert default_reg.format_hook_hint(BadMotivationType.SHORTCUTTING) == ""
        assert default_reg.format_hook_hint(BadMotivationType.DEFENSIVE_ANXIETY, limit=0) == ""

        # Corrupt JSONL fails fast with CaseRegistryError
        expected.write_text("{corrupt json\n", encoding="utf-8")
        with pytest.raises(CaseRegistryError):
            default_reg.list_cases()

    def test_readonly_queries_do_not_create_absent_dir_or_lock_file(
        self, tmp_path: Path
    ) -> None:
        absent_dir = tmp_path / "absent_dir"
        absent_reg = CaseRegistry(absent_dir / "cases.jsonl")
        assert absent_reg.list_cases() == []
        assert absent_reg.get_case("missing") is None
        assert not absent_dir.exists()

        ro_dir = tmp_path / "readonly_dir"
        ro_reg = CaseRegistry(ro_dir / "cases.jsonl")
        ro_reg.add_case(
            AntiPatternCase(
                case_id="ro_01",
                motivation=BadMotivationType.SHORTCUTTING,
                title="Read-only check",
                bad_code_or_behavior="bad()",
                guided_code_or_rule="good()",
                fatal_cause_analysis="cause",
            )
        )
        lock_file = Path(f"{ro_reg.storage_path}.lock")
        if lock_file.exists():
            lock_file.unlink()
        ro_dir.chmod(0o555)
        try:
            assert ro_reg.get_case("ro_01") is not None
            assert len(ro_reg.list_cases()) == 1
            assert not lock_file.exists()
        finally:
            ro_dir.chmod(0o755)

    def test_unicode_line_separators_preserved_in_jsonl(self, tmp_path: Path) -> None:
        registry = CaseRegistry(tmp_path / "unicode_sep.jsonl")
        c1 = AntiPatternCase(
            case_id="u2028_01",
            motivation=BadMotivationType.SHORTCUTTING,
            title="Contains U+2028\u2028and U+2029\u2029",
            bad_code_or_behavior="x = '\u2028'",
            guided_code_or_rule="x = ''",
            fatal_cause_analysis="Line separator\u2029must not split JSONL",
        )
        c2 = AntiPatternCase(
            case_id="u2028_02",
            motivation=BadMotivationType.DEFENSIVE_ANXIETY,
            title="Second Record",
            bad_code_or_behavior="md5sum a.py",
            guided_code_or_rule="single check",
            fatal_cause_analysis="redundant",
        )
        registry.add_case(c1)
        registry.add_case(c2)
        fetched = registry.get_case("u2028_01")
        assert fetched is not None
        assert "\u2028" in fetched.title
        assert len(registry.list_cases()) == 2

    def test_list_cases_intersects_motivation_and_filter_by(
        self, tmp_path: Path
    ) -> None:
        registry = CaseRegistry(tmp_path / "intersect.jsonl")
        registry.add_case(
            AntiPatternCase(
                "s1",
                BadMotivationType.SHORTCUTTING,
                "Alpha Shortcut",
                "bad",
                "good",
                "cause",
            )
        )
        registry.add_case(
            AntiPatternCase(
                "d1",
                BadMotivationType.DEFENSIVE_ANXIETY,
                "Alpha Anxiety",
                "bad",
                "good",
                "cause",
            )
        )
        assert (
            registry.list_cases(
                motivation=BadMotivationType.SHORTCUTTING,
                filter_by=BadMotivationType.DEFENSIVE_ANXIETY,
            )
            == []
        )
        matched = registry.list_cases(
            motivation=BadMotivationType.SHORTCUTTING, filter_by="Alpha"
        )
        assert [c.case_id for c in matched] == ["s1"]

    def test_msvcrt_lock_fallback_used_when_fcntl_absent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import harness.cases.registry as reg_mod

        calls: list[tuple[int, int]] = []

        class _FakeMsvcrt:
            LK_LOCK = 1
            LK_UNLCK = 2

            @staticmethod
            def locking(fd: int, mode: int, nbytes: int) -> None:
                calls.append((mode, nbytes))

        monkeypatch.setattr(reg_mod, "fcntl", None)
        monkeypatch.setattr(reg_mod, "msvcrt", _FakeMsvcrt)

        registry = CaseRegistry(tmp_path / "win.jsonl")
        registry.add_case(
            AntiPatternCase(
                "win_01",
                BadMotivationType.SHORTCUTTING,
                "Win Lock",
                "bad()",
                "good()",
                "cause",
            )
        )
        assert calls == [(1, 1), (2, 1)]
        assert registry.get_case("win_01") is not None
