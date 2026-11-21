"""Zero-dependency HTTP LLM client, parser, and fail-closed merger for semantic review."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import json
import os
import re
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from harness.adjudication.prompt_bundle import ReviewPromptBundle
from harness.config.schema import ReviewConfig, validate_llm_base_url
from harness.foundation.exceptions import AdjudicationError, ConfigurationError
from harness.foundation.types import BladeResult, BladeType, resolve_blade_severity

_DEFAULT_API_KEY_ENV: dict[str, str] = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
}
_DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
}
_ANTHROPIC_VERSION = "2023-06-01"
_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n([\s\S]*?)\n\s*```\s*$", re.IGNORECASE)
_LEADING_SEVERITY_RE = re.compile(r"^\[P[01]\]\s*")


def _redact_secret(text: str, secret: str) -> str:
    """Scrub API key occurrences from error strings before raising exceptions."""
    return text.replace(secret, "[REDACTED]") if secret else text


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject HTTP 3xx redirects to prevent cross-origin credential leakage."""

    def http_error_302(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
    ) -> Any:
        if fp is not None:
            fp.close()
        raise AdjudicationError(
            f"LLM HTTP redirect ({code}) is disabled for credential safety"
        ) from None

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _build_no_redirect_opener() -> urllib.request.OpenerDirector:
    """Construct an OpenerDirector limited to HTTP/HTTPS with redirects blocked."""
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.HTTPHandler())
    if hasattr(urllib.request, "HTTPSHandler"):
        opener.add_handler(urllib.request.HTTPSHandler())
    opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
    opener.add_handler(_NoRedirectHandler())
    opener.add_handler(urllib.request.HTTPErrorProcessor())
    return opener


def _default_transport(req: urllib.request.Request, timeout: int) -> str:
    """Execute HTTP/HTTPS request via restricted non-redirecting OpenerDirector."""
    opener = _build_no_redirect_opener()
    with opener.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _strip_json_fence(raw_text: str) -> str:
    """Strip optional outer markdown code fences around JSON output."""
    trimmed = raw_text.strip()
    match = _CODE_FENCE_RE.match(trimmed)
    return match.group(1).strip() if match else trimmed


def _strip_severity_tag(cause: str) -> str:
    """Remove only a leading [P0] or [P1] prefix tag without touching inner text."""
    return _LEADING_SEVERITY_RE.sub("", cause.strip()).strip()


def _to_p1_cause(cause: str) -> str:
    """Normalize a fatal cause leading tag to [P1] for lenient strictness capping."""
    cleaned = _strip_severity_tag(cause)
    return f"[P1] {cleaned}" if cleaned else "[P1] 存在待关注语义缺陷"


def _merge_causes(causes: Sequence[str | None], *, level: str) -> str | None:
    """Merge and deduplicate non-empty failure causes under a single canonical level tag."""
    parts: list[str] = []
    seen: set[str] = set()
    for raw in causes:
        if not raw:
            continue
        cleaned = _strip_severity_tag(raw)
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            parts.append(cleaned)
    if not parts:
        return None
    return f"[{level}] {'；'.join(parts)}"


def _merge_remediations(first: str | None, second: str | None) -> str | None:
    """Merge and deduplicate non-empty remediation strings."""
    parts: list[str] = []
    seen: set[str] = set()
    for raw in (first, second):
        if raw and (cleaned := raw.strip()) and cleaned not in seen:
            seen.add(cleaned)
            parts.append(cleaned)
    return "；".join(parts) if parts else None


def _normalize_llm_blade(item: Any) -> BladeResult:
    """Validate and convert a single JSON blade entry into a BladeResult."""
    if not isinstance(item, dict):
        raise AdjudicationError("Each LLM blade item must be a JSON object")

    raw_blade = item.get("blade")
    try:
        blade = BladeType(raw_blade)
    except ValueError:
        raise AdjudicationError(f"Unknown BladeType in LLM response: {raw_blade!r}") from None

    passed = item.get("passed")
    if not isinstance(passed, bool):
        raise AdjudicationError(f"Blade '{blade.value}' field 'passed' must be a boolean")

    raw_obs = item.get("observations", [])
    if not isinstance(raw_obs, list) or not all(isinstance(x, str) for x in raw_obs):
        raise AdjudicationError(
            f"Blade '{blade.value}' field 'observations' must be a list of strings"
        )
    observations = tuple(x.strip() for x in raw_obs if x.strip())

    fatal_cause = item.get("fatal_cause")
    remediation = item.get("remediation")
    if fatal_cause is not None and not isinstance(fatal_cause, str):
        raise AdjudicationError(f"Blade '{blade.value}' fatal_cause must be string or null")
    if remediation is not None and not isinstance(remediation, str):
        raise AdjudicationError(f"Blade '{blade.value}' remediation must be string or null")

    default_severity = "NONE" if passed else "P0"
    severity = item["severity"] if "severity" in item else default_severity
    if not isinstance(severity, str) or severity not in ("NONE", "P0", "P1"):
        raise AdjudicationError(
            f"Blade '{blade.value}' invalid severity {severity!r}; expected NONE, P0, or P1"
        )

    if passed:
        if severity != "NONE":
            raise AdjudicationError(
                f"Passing blade '{blade.value}' must have severity 'NONE', got {severity!r}"
            )
        if fatal_cause is not None and fatal_cause.strip():
            raise AdjudicationError(
                f"Passing blade '{blade.value}' must not include non-empty fatal_cause"
            )
        return BladeResult(
            blade=blade,
            passed=True,
            score=1.0,
            observations=observations,
            severity="NONE",
        )

    if severity not in ("P0", "P1"):
        raise AdjudicationError(
            f"Failing blade '{blade.value}' must have severity 'P0' or 'P1', got {severity!r}"
        )
    cause_text = (fatal_cause or "").strip()
    if not cause_text:
        raise AdjudicationError(
            f"Failing blade '{blade.value}' must provide a non-empty fatal_cause"
        )
    cleaned_cause = _strip_severity_tag(cause_text)
    tagged = f"[{severity}] {cleaned_cause}" if cleaned_cause else f"[{severity}] {cause_text}"
    score = 0.5 if severity == "P1" else 0.0
    return BladeResult(
        blade=blade,
        passed=False,
        score=score,
        observations=observations,
        fatal_cause=tagged,
        remediation=(remediation or "").strip() or None,
        severity=severity,
    )


@dataclass(frozen=True)
class SemanticReviewResult:
    """Parsed LLM semantic review blades and optional non-blocking P2 suggestions."""

    blades: tuple[BladeResult, ...]
    p2_suggestions: tuple[str, ...] = ()


def _parse_p2_suggestions(raw_p2: Any) -> tuple[str, ...]:
    """Validate optional p2_suggestions list from LLM semantic review payload."""
    if raw_p2 is None:
        return ()
    if not isinstance(raw_p2, list) or not all(isinstance(x, str) for x in raw_p2):
        raise AdjudicationError(
            "LLM semantic review field 'p2_suggestions' must be a list of strings"
        )
    return tuple(dict.fromkeys(x.strip() for x in raw_p2 if x.strip()))


def parse_semantic_review_payload(
    raw_text: str,
    active_blades: Sequence[BladeType] | None = None,
) -> SemanticReviewResult:
    """Parse and strictly validate LLM semantic review JSON into blades and P2 suggestions."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise AdjudicationError("LLM semantic review returned an empty response")

    cleaned = _strip_json_fence(raw_text)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as err:
        raise AdjudicationError(f"LLM semantic review returned invalid JSON: {err}") from None

    if not isinstance(payload, dict) or not isinstance(payload.get("blades"), list):
        raise AdjudicationError("LLM semantic review JSON must contain a 'blades' list")

    allowed = set(active_blades) if active_blades is not None else None
    parsed: list[BladeResult] = []
    seen: set[BladeType] = set()
    for item in payload["blades"]:
        res = _normalize_llm_blade(item)
        if allowed is not None and res.blade not in allowed:
            continue
        if res.blade in seen:
            raise AdjudicationError(f"Duplicate blade '{res.blade.value}' in LLM response")
        seen.add(res.blade)
        parsed.append(res)

    if allowed and seen != allowed:
        missing = ", ".join(sorted(b.value for b in (allowed - seen)))
        raise AdjudicationError(f"LLM semantic review omitted active blades: {missing}")

    p2_suggestions = _parse_p2_suggestions(payload.get("p2_suggestions"))
    return SemanticReviewResult(blades=tuple(parsed), p2_suggestions=p2_suggestions)


def parse_semantic_review_response(
    raw_text: str,
    active_blades: Sequence[BladeType] | None = None,
) -> list[BladeResult]:
    """Parse and strictly validate LLM semantic review JSON into BladeResult entries."""
    return list(parse_semantic_review_payload(raw_text, active_blades=active_blades).blades)


def _dedup_observations(*groups: Sequence[str]) -> tuple[str, ...]:
    """Merge observation sequences while preserving order and removing duplicates."""
    merged: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for item in group:
            if item and item not in seen:
                seen.add(item)
                merged.append(item)
    return tuple(merged)


def _merge_both_failed(
    det: BladeResult, llm: BladeResult, obs: tuple[str, ...], strictness: str
) -> BladeResult:
    """Merge deterministic and LLM failures while deduplicating causes and remediations."""
    det_sev = resolve_blade_severity(det)
    llm_sev = resolve_blade_severity(llm)
    raw_score = min(det.score, llm.score)
    if strictness == "lenient":
        level = "P1"
        score = 0.4 if raw_score == 0.0 else raw_score
        cause = _merge_causes((det.fatal_cause, llm.fatal_cause), level="P1")
        remediation = _merge_remediations(det.remediation, llm.remediation)
    elif det_sev != "P0" and (llm_sev == "P0" or llm.score < det.score):
        level = "P0" if llm_sev == "P0" else det_sev
        score = raw_score
        cause = _merge_causes((llm.fatal_cause, det.fatal_cause), level=level)
        remediation = _merge_remediations(llm.remediation, det.remediation)
    else:
        level = "P0" if (det_sev == "P0" or llm_sev == "P0") else "P1"
        score = raw_score
        cause = _merge_causes((det.fatal_cause, llm.fatal_cause), level=level)
        remediation = _merge_remediations(det.remediation, llm.remediation)

    return BladeResult(
        blade=det.blade,
        passed=False,
        score=score,
        observations=obs,
        fatal_cause=cause,
        remediation=remediation,
        severity=level,
    )


def merge_blade_evaluations(
    det_blades: Sequence[BladeResult],
    llm_blades: Sequence[BladeResult],
    *,
    strictness: str = "strict",
) -> tuple[BladeResult, ...]:
    """Merge deterministic and LLM blade evaluations with Fail-Closed invariants."""
    llm_by_blade = {b.blade: b for b in llm_blades}
    merged: list[BladeResult] = []

    for det in det_blades:
        llm = llm_by_blade.pop(det.blade, None)
        if llm is None:
            merged.append(det)
            continue

        obs = _dedup_observations(det.observations, llm.observations)
        if not det.passed and not llm.passed:
            merged.append(_merge_both_failed(det, llm, obs, strictness))
        elif not det.passed:
            # Deterministic failure is authoritative and cannot be overridden to pass.
            det_sev = resolve_blade_severity(det)
            if strictness == "lenient":
                level = "P1"
                score = 0.4 if det.score == 0.0 else det.score
                cause = _to_p1_cause(det.fatal_cause or "")
            else:
                level = det_sev
                score = det.score
                cause = det.fatal_cause
            merged.append(
                BladeResult(
                    blade=det.blade,
                    passed=False,
                    score=score,
                    observations=obs,
                    fatal_cause=cause,
                    remediation=det.remediation,
                    severity=level,
                )
            )
        elif not llm.passed:
            llm_sev = resolve_blade_severity(llm)
            if strictness == "lenient":
                level = "P1"
                score = max(0.4, llm.score) if llm.score == 0.0 else llm.score
                cause = _to_p1_cause(llm.fatal_cause or "")
            else:
                level = llm_sev
                score = llm.score
                cause = llm.fatal_cause
            merged.append(
                BladeResult(
                    blade=det.blade,
                    passed=False,
                    score=score,
                    observations=obs,
                    fatal_cause=cause,
                    remediation=llm.remediation,
                    severity=level,
                )
            )
        else:
            merged.append(
                BladeResult(
                    blade=det.blade,
                    passed=True,
                    score=min(det.score, llm.score),
                    observations=obs,
                    severity="NONE",
                )
            )

    for extra in llm_by_blade.values():
        if not extra.passed and strictness == "lenient":
            merged.append(
                BladeResult(
                    blade=extra.blade,
                    passed=False,
                    score=max(0.4, extra.score) if extra.score == 0.0 else extra.score,
                    observations=extra.observations,
                    fatal_cause=_to_p1_cause(extra.fatal_cause or ""),
                    remediation=extra.remediation,
                    severity="P1",
                )
            )
        else:
            merged.append(extra)
    return tuple(merged)


class LlmReviewClient:
    """Provider-agnostic HTTP LLM client using only Python stdlib urllib."""

    def __init__(
        self,
        config: ReviewConfig,
        transport: Callable[[urllib.request.Request, int], Any] | None = None,
    ) -> None:
        self._config = config
        self._transport = transport or _default_transport

    def _resolve_credentials(self) -> tuple[str, str, str]:
        """Validate provider/model and load API key from configured environment variable."""
        provider = self._config.llm_provider
        model = self._config.llm_model
        if not provider or provider not in _DEFAULT_API_KEY_ENV:
            raise AdjudicationError(
                f"LLM provider is not configured or unsupported: {provider!r}"
            )
        if not model or not model.strip():
            raise AdjudicationError("LLM model must be configured when calling LLM review")

        env_name = self._config.llm_api_key_env or _DEFAULT_API_KEY_ENV[provider]
        api_key = os.environ.get(env_name, "").strip()
        if not api_key:
            raise AdjudicationError(
                f"Missing API key in environment variable '{env_name}' for provider '{provider}'"
            )
        return provider, model.strip(), api_key

    def _build_request(
        self,
        provider: str,
        model: str,
        api_key: str,
        bundle: ReviewPromptBundle,
    ) -> urllib.request.Request:
        """Build provider-specific HTTP Request without putting secrets into URLs."""
        raw_base = self._config.llm_base_url or _DEFAULT_BASE_URLS[provider]
        try:
            validated_base = validate_llm_base_url(raw_base)
        except ConfigurationError as err:
            raise AdjudicationError(str(err)) from None

        parts = urllib.parse.urlsplit(validated_base)
        base_path = parts.path.rstrip("/")

        if provider == "openai":
            new_path = (
                base_path
                if base_path.endswith("/chat/completions")
                else f"{base_path}/chat/completions"
            )
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            }
            payload: dict[str, Any] = {
                "model": model,
                "max_tokens": self._config.llm_max_tokens,
                "temperature": 0.0,
                "messages": [
                    {"role": "system", "content": bundle.system_prompt},
                    {"role": "user", "content": bundle.user_prompt},
                ],
            }
        elif provider == "anthropic":
            if base_path.endswith("/v1/messages"):
                new_path = base_path
            elif base_path.endswith("/v1"):
                new_path = f"{base_path}/messages"
            else:
                new_path = f"{base_path}/v1/messages"
            headers = {
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": _ANTHROPIC_VERSION,
            }
            payload = {
                "model": model,
                "max_tokens": self._config.llm_max_tokens,
                "system": bundle.system_prompt,
                "messages": [{"role": "user", "content": bundle.user_prompt}],
            }
        else:
            if ":generateContent" in base_path:
                new_path = base_path
            else:
                encoded_model = urllib.parse.quote(model.removeprefix("models/"), safe="")
                new_path = f"{base_path}/models/{encoded_model}:generateContent"
            headers = {
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            }
            payload = {
                "system_instruction": {"parts": [{"text": bundle.system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": bundle.user_prompt}]}],
                "generationConfig": {
                    "maxOutputTokens": self._config.llm_max_tokens,
                    "temperature": 0.0,
                },
            }

        url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, new_path, parts.query, ""))
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return urllib.request.Request(url=url, data=data, headers=headers, method="POST")

    @staticmethod
    def _extract_provider_text(provider: str, raw_body: str) -> str:
        """Extract assistant text content from provider JSON response."""
        try:
            data = json.loads(raw_body)
        except json.JSONDecodeError as err:
            raise AdjudicationError(
                f"Provider '{provider}' returned non-JSON HTTP body: {err}"
            ) from None

        try:
            if provider == "openai":
                content = data["choices"][0]["message"]["content"]
                if isinstance(content, str):
                    return content
                if isinstance(content, list):
                    return "".join(
                        part.get("text", "") for part in content if isinstance(part, dict)
                    )
                raise TypeError("OpenAI message content must be string or block list")
            if provider == "anthropic":
                blocks = data["content"]
                return "".join(
                    b.get("text", "")
                    for b in blocks
                    if isinstance(b, dict) and b.get("type") == "text"
                )
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(
                p.get("text", "")
                for p in parts
                if isinstance(p, dict)
                and p.get("thought") is not True
                and isinstance(p.get("text"), str)
            )
        except (KeyError, IndexError, TypeError) as err:
            raise AdjudicationError(
                f"Unexpected response structure from provider '{provider}': {err}"
            ) from None

    def review_payload(self, bundle: ReviewPromptBundle) -> SemanticReviewResult:
        """Send prompt bundle to configured LLM provider and return blades with P2 suggestions."""
        provider, model, api_key = self._resolve_credentials()
        req = self._build_request(provider, model, api_key, bundle)
        try:
            raw_resp = self._transport(req, self._config.llm_timeout_seconds)
            if isinstance(raw_resp, bytes):
                body = raw_resp.decode("utf-8")
            elif isinstance(raw_resp, str):
                body = raw_resp
            elif hasattr(raw_resp, "read"):
                read_data = raw_resp.read()
                body = read_data.decode("utf-8") if isinstance(read_data, bytes) else str(read_data)
            else:
                raise AdjudicationError(
                    f"Unsupported transport return type: {type(raw_resp).__name__}"
                )
        except urllib.error.HTTPError as err:
            safe_reason = _redact_secret(str(err.reason), api_key)
            err.close()
            raise AdjudicationError(
                f"LLM HTTP request failed for '{provider}' with status {err.code}: {safe_reason}"
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError) as err:
            safe_msg = _redact_secret(str(err), api_key)
            raise AdjudicationError(
                f"LLM request failed for '{provider}': {safe_msg}"
            ) from None

        assistant_text = self._extract_provider_text(provider, body)
        return parse_semantic_review_payload(assistant_text, active_blades=bundle.active_blades)

    def review(self, bundle: ReviewPromptBundle) -> list[BladeResult]:
        """Send prompt bundle to configured LLM provider and return validated BladeResults."""
        return list(self.review_payload(bundle).blades)
