"""Anti-pattern trophy case domain models and validation primitives."""

from __future__ import annotations

import re
from typing import Any

from harness.foundation.exceptions import CaseRegistryError
from harness.foundation.types import AntiPatternCase, BadMotivationType

_VALID_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_\-]+$")


def validate_case(case: AntiPatternCase) -> None:
    """Validate AntiPatternCase invariants and raise CaseRegistryError on violation."""
    if not isinstance(case, AntiPatternCase):
        raise CaseRegistryError(
            f"Expected AntiPatternCase instance, got {type(case).__name__}"
        )

    if not case.case_id or not isinstance(case.case_id, str):
        raise CaseRegistryError("case_id must be a non-empty string")

    if not _VALID_ID_PATTERN.match(case.case_id) or ".." in case.case_id:
        raise CaseRegistryError(
            f"Invalid case_id format or path traversal detected: {case.case_id!r}"
        )

    valid_motivations = set(BadMotivationType)
    if isinstance(case.motivation, str):
        try:
            _ = BadMotivationType(case.motivation)
        except ValueError as err:
            raise CaseRegistryError(
                f"Invalid motivation type: {case.motivation!r}"
            ) from err
    elif case.motivation not in valid_motivations:
        raise CaseRegistryError(f"Invalid motivation type: {case.motivation!r}")

    for field_name in (
        "title",
        "bad_code_or_behavior",
        "guided_code_or_rule",
        "fatal_cause_analysis",
    ):
        val = getattr(case, field_name, None)
        if not val or not isinstance(val, str) or not val.strip():
            raise CaseRegistryError(f"Field {field_name} must be a non-empty string")

    if not isinstance(case.tags, (tuple, list, set)):
        raise CaseRegistryError(
            f"tags must be a collection of strings, got {type(case.tags).__name__}"
        )

    for tag in case.tags:
        if not isinstance(tag, str) or not tag.strip():
            raise CaseRegistryError(
                f"All elements in tags must be non-empty strings, got: {tag!r}"
            )


def case_to_dict(case: AntiPatternCase) -> dict[str, Any]:
    """Serialize an AntiPatternCase instance into a dictionary."""
    return {
        "case_id": case.case_id,
        "motivation": case.motivation.value
        if isinstance(case.motivation, BadMotivationType)
        else str(case.motivation),
        "title": case.title,
        "bad_code_or_behavior": case.bad_code_or_behavior,
        "guided_code_or_rule": case.guided_code_or_rule,
        "fatal_cause_analysis": case.fatal_cause_analysis,
        "tags": list(case.tags),
        "created_at": case.created_at,
    }


def case_from_dict(data: dict[str, Any]) -> AntiPatternCase:
    """Deserialize an AntiPatternCase instance from a dictionary."""
    if not isinstance(data, dict):
        raise CaseRegistryError(
            f"Expected dictionary for case deserialization, got {type(data).__name__}"
        )

    raw_case_id = data.get("case_id")
    if (
        raw_case_id is None
        or not isinstance(raw_case_id, str)
        or not raw_case_id.strip()
    ):
        raise CaseRegistryError("case_id must be a non-empty string")

    motivation_raw = data.get("motivation")
    try:
        motivation = (
            BadMotivationType(motivation_raw)
            if motivation_raw
            else BadMotivationType.SHORTCUTTING
        )
    except ValueError as err:
        raise CaseRegistryError(f"Unknown motivation: {motivation_raw}") from err

    raw_tags = data.get("tags", ())
    if raw_tags is None:
        raw_tags = ()
    elif not isinstance(raw_tags, (list, tuple)):
        raise CaseRegistryError(
            f"Expected list or tuple for tags, got {type(raw_tags).__name__}"
        )

    case = AntiPatternCase(
        case_id=raw_case_id,
        motivation=motivation,
        title=data.get("title") if isinstance(data.get("title"), str) else "",
        bad_code_or_behavior=data.get("bad_code_or_behavior")
        if isinstance(data.get("bad_code_or_behavior"), str)
        else "",
        guided_code_or_rule=data.get("guided_code_or_rule")
        if isinstance(data.get("guided_code_or_rule"), str)
        else "",
        fatal_cause_analysis=data.get("fatal_cause_analysis")
        if isinstance(data.get("fatal_cause_analysis"), str)
        else "",
        tags=tuple(raw_tags),
        created_at=str(data.get("created_at") or ""),
    )
    validate_case(case)
    return case
