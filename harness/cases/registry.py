"""Anti-pattern trophy case registry with persistent storage and retrieval."""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading

from harness.cases.models import case_from_dict, case_to_dict, validate_case
from harness.foundation.exceptions import CaseRegistryError
from harness.foundation.types import AntiPatternCase, BadMotivationType


class CaseRegistry:
    """Thread-safe persistent anti-pattern trophy database backed by JSONL storage."""

    def __init__(self, storage_path: str | Path | None = None) -> None:
        self._path = Path(storage_path or ".harness/cases.jsonl").resolve()
        self._lock = threading.RLock()

    @property
    def storage_path(self) -> Path:
        """Return the filesystem path to the underlying JSONL file."""
        return self._path

    def _read_records(self) -> dict[str, AntiPatternCase]:
        """Read and parse all valid records from the JSONL storage."""
        if not self._path.exists() or self._path.stat().st_size == 0:
            return {}

        records: dict[str, AntiPatternCase] = {}
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                for line in f:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    data = json.loads(stripped)
                    case = case_from_dict(data)
                    records[case.case_id] = case
        except (OSError, json.JSONDecodeError) as err:
            raise CaseRegistryError(
                f"Failed to read cases from {self._path}: {err}"
            ) from err
        return records

    def add_case(self, case: AntiPatternCase) -> None:
        """Validate and append an AntiPatternCase record with atomic persistence."""
        validate_case(case)
        with self._lock:
            existing = self._read_records()
            if case.case_id in existing:
                raise CaseRegistryError(
                    f"Duplicate case_id already exists: {case.case_id}"
                )

            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(case_to_dict(case), ensure_ascii=False)
            try:
                with open(self._path, "a", encoding="utf-8") as f:
                    f.write(payload + "\n")
                    f.flush()
                    os.fsync(f.fileno())
            except OSError as err:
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
        effective_motivation = motivation
        if filter_by is not None:
            if isinstance(filter_by, BadMotivationType) or (
                isinstance(filter_by, str) and filter_by in valid_motivation_values
            ):
                effective_motivation = filter_by

        results: list[AntiPatternCase] = []
        for case in records.values():
            if effective_motivation is not None:
                target_val = (
                    effective_motivation.value
                    if isinstance(effective_motivation, BadMotivationType)
                    else str(effective_motivation)
                )
                case_val = (
                    case.motivation.value
                    if isinstance(case.motivation, BadMotivationType)
                    else str(case.motivation)
                )
                if target_val != case_val:
                    continue

            if tag is not None and tag not in case.tags:
                continue

            if isinstance(filter_by, str) and filter_by not in valid_motivation_values:
                kw = filter_by.lower()
                matched = (
                    kw in case.title.lower()
                    or kw in case.fatal_cause_analysis.lower()
                    or kw in case.bad_code_or_behavior.lower()
                    or any(kw in t.lower() for t in case.tags)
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
        cases = self.list_cases(motivation=motivation)[:limit]
        if not cases:
            return ""

        sections = ["## 战绩案例库（Few-Shot 认知解毒脚手架与反模式参考）\n"]
        for idx, c in enumerate(cases, 1):
            sections.append(
                f"### [案例 {idx}] {c.title}\n"
                f"- **不良动机类别**：`{c.motivation.value if isinstance(c.motivation, BadMotivationType) else c.motivation}`\n"
                f"- **致命死因分析**：{c.fatal_cause_analysis}\n"
                f"- **错误代码或不良行为**：\n"
                f"```python\n{c.bad_code_or_behavior}\n```\n"
                f"- **引导纠偏准则与规范解法**：\n"
                f"```python\n{c.guided_code_or_rule}\n```\n"
            )
        return "\n".join(sections)

    def get_few_shot_examples(
        self,
        motivation_type: BadMotivationType | None = None,
        limit: int = 3,
    ) -> str:
        """Alias for export_few_shot_prompt matching specification naming."""
        return self.export_few_shot_prompt(motivation=motivation_type, limit=limit)
