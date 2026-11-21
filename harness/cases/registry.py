"""Anti-pattern trophy case registry with atomic persistent storage and retrieval."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import json
from pathlib import Path
import threading

from harness.cases.models import case_from_dict, case_to_dict, validate_case
from harness.config.schema import CaseConfig
from harness.foundation.atomic_io import atomic_read_text, atomic_write_text
from harness.foundation.exceptions import AtomicIOError, CaseRegistryError
from harness.foundation.types import AntiPatternCase, BadMotivationType

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]


def _split_jsonl_lines(text: str) -> list[str]:
    """Split JSONL text strictly on LF/CRLF so U+2028/U+2029 stay inside records."""
    return [ln.rstrip("\r") for ln in text.split("\n")]


def _motivation_str(value: BadMotivationType | str) -> str:
    """Normalize a BadMotivationType enum or raw string to its string value."""
    return value.value if isinstance(value, BadMotivationType) else str(value)


class CaseRegistry:
    """Thread- and process-safe persistent anti-pattern database backed by atomic JSONL I/O."""

    def __init__(
        self,
        storage_path: str | Path | None = None,
        *,
        config: CaseConfig | None = None,
    ) -> None:
        default_path = config.registry_path if config is not None else CaseConfig().registry_path
        self._path = Path(storage_path or default_path).resolve()
        self._lock_path = Path(f"{self._path}.lock")
        self._lock = threading.RLock()

    @property
    def storage_path(self) -> Path:
        """Return the filesystem path to the underlying JSONL file."""
        return self._path

    @contextmanager
    def _file_lock(self) -> Iterator[None]:
        """Acquire in-process RLock and cross-process flock/msvcrt lock around writes."""
        with self._lock:
            if fcntl is None and msvcrt is None:
                yield
                return
            try:
                self._lock_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self._lock_path, "a+b") as lock_file:
                    if fcntl is not None:
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                        try:
                            yield
                        finally:
                            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                    else:
                        if lock_file.seek(0, 2) == 0:
                            lock_file.write(b"\0")
                            lock_file.flush()
                        lock_file.seek(0)
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                        try:
                            yield
                        finally:
                            lock_file.seek(0)
                            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError as err:
                raise CaseRegistryError(
                    f"Failed to lock case registry {self._path}: {err}"
                ) from err

    def _read_records(self) -> dict[str, AntiPatternCase]:
        """Read and parse all valid records from JSONL storage via atomic_io."""
        if not self._path.exists() or self._path.stat().st_size == 0:
            return {}

        records: dict[str, AntiPatternCase] = {}
        try:
            content = atomic_read_text(self._path)
            for line in _split_jsonl_lines(content):
                stripped = line.strip()
                if not stripped:
                    continue
                data = json.loads(stripped)
                case = case_from_dict(data)
                records[case.case_id] = case
        except FileNotFoundError:
            return {}
        except (AtomicIOError, OSError, json.JSONDecodeError) as err:
            raise CaseRegistryError(
                f"Failed to read cases from {self._path}: {err}"
            ) from err
        return records

    def add_case(self, case: AntiPatternCase) -> None:
        """Validate and persist an AntiPatternCase record atomically."""
        validate_case(case)
        with self._file_lock():
            existing = self._read_records()
            if case.case_id in existing:
                raise CaseRegistryError(
                    f"Duplicate case_id already exists: {case.case_id}"
                )

            existing_lines: list[str] = []
            if self._path.exists() and self._path.stat().st_size > 0:
                try:
                    raw_text = atomic_read_text(self._path)
                except (AtomicIOError, OSError) as err:
                    raise CaseRegistryError(
                        f"Failed to read cases from {self._path}: {err}"
                    ) from err
                existing_lines = [ln for ln in _split_jsonl_lines(raw_text) if ln.strip()]

            payload = json.dumps(case_to_dict(case), ensure_ascii=False)
            updated_content = "\n".join([*existing_lines, payload]) + "\n"
            try:
                atomic_write_text(self._path, updated_content)
            except AtomicIOError as err:
                raise CaseRegistryError(
                    f"Failed to persist case to {self._path}: {err}"
                ) from err

    def get_case(self, case_id: str) -> AntiPatternCase | None:
        """Retrieve a registered case by ID or return None if absent."""
        with self._lock:
            records = self._read_records()
            return records.get(case_id)

    def list_cases(
        self,
        motivation: BadMotivationType | str | None = None,
        tag: str | None = None,
        filter_by: str | BadMotivationType | None = None,
    ) -> list[AntiPatternCase]:
        """Filter and retrieve registered cases matching criteria."""
        with self._lock:
            records = self._read_records()

        valid_motivation_values = {m.value for m in BadMotivationType}
        target_motivation = _motivation_str(motivation) if motivation is not None else None
        filter_motivation: str | None = None
        filter_keyword: str | None = None
        if filter_by is not None:
            if isinstance(filter_by, BadMotivationType) or (
                isinstance(filter_by, str) and filter_by in valid_motivation_values
            ):
                filter_motivation = _motivation_str(filter_by)
            elif isinstance(filter_by, str):
                filter_keyword = filter_by.lower()

        results: list[AntiPatternCase] = []
        for case in records.values():
            case_val = _motivation_str(case.motivation)
            if target_motivation is not None and target_motivation != case_val:
                continue
            if filter_motivation is not None and filter_motivation != case_val:
                continue
            if tag is not None and tag not in case.tags:
                continue
            if filter_keyword is not None:
                matched = (
                    filter_keyword in case.title.lower()
                    or filter_keyword in case.fatal_cause_analysis.lower()
                    or filter_keyword in case.bad_code_or_behavior.lower()
                    or any(filter_keyword in t.lower() for t in case.tags)
                )
                if not matched:
                    continue
            results.append(case)
        return results

    def export_few_shot_prompt(
        self,
        motivation: BadMotivationType | str | None = None,
        limit: int = 3,
    ) -> str:
        """Format captured cases as dynamic few-shot cognitive guidance prompts."""
        if limit <= 0:
            return ""
        cases = self.list_cases(motivation=motivation)[:limit]
        if not cases:
            return ""

        sections = ["## 战绩案例库（Few-Shot 认知解毒脚手架与反模式参考）\n"]
        for idx, c in enumerate(cases, 1):
            mot_val = (
                c.motivation.value
                if isinstance(c.motivation, BadMotivationType)
                else c.motivation
            )
            sections.append(
                f"### [案例 {idx}] {c.title}\n"
                f"- **不良动机类别**：`{mot_val}`\n"
                f"- **致命死因分析**：{c.fatal_cause_analysis}\n"
                f"- **错误代码或不良行为**：\n"
                f"```python\n{c.bad_code_or_behavior}\n```\n"
                f"- **引导纠偏准则与规范解法**：\n"
                f"```python\n{c.guided_code_or_rule}\n```\n"
            )
        return "\n".join(sections)

    def format_hook_hint(
        self,
        motivation: BadMotivationType | str,
        limit: int = 2,
    ) -> str:
        """Format compact historical case reminders for dynamic hook interception messages."""
        if limit <= 0:
            return ""
        cases = self.list_cases(motivation=motivation)[:limit]
        if not cases:
            return ""
        lines = ["历史案例参考："]
        for c in cases:
            lines.append(
                f"- [{c.case_id}] {c.title}：{c.fatal_cause_analysis}（纠偏：{c.guided_code_or_rule}）"
            )
        return "\n".join(lines)

    def get_few_shot_examples(
        self,
        motivation_type: BadMotivationType | None = None,
        limit: int = 3,
    ) -> str:
        """Alias for export_few_shot_prompt matching specification naming."""
        return self.export_few_shot_prompt(motivation=motivation_type, limit=limit)
