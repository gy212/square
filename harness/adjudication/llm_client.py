"""Zero-dependency HTTP LLM client, parser, and fail-closed merger for semantic review."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import json
import os
import re
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from harness.adjudication.prompt_bundle import ReviewPromptBundle
from harness.config.schema import ReviewConfig
from harness.foundation.exceptions import AdjudicationError
from harness.foundation.types import BladeResult, BladeType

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


def _redact_secret(text: str, secret: str) -> str:
    """Scrub API key occurrences from error strings before raising exceptions."""
    if not secret:
        return text
    return text.replace(secret, "[REDACTED]")


def _default_transport(req: urllib.request.Request, timeout: int) -> str:
    """Execute HTTP request via standard library urllib.request."""
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _strip_json_fence(raw_text: str) -> str:
    """Strip optional outer markdown code fences around JSON output."""
    trimmed = raw_text.strip()
    match = _CODE_FENCE_RE.match(trimmed)
    if match:
        return match.group(1).strip()
    return trimmed


def _to_p1_cause(cause: str) -> str:
    """Normalize a fatal cause tag to P1 for lenient strictness capping."""
    cleaned = re.sub(r"^\[P[01]\]\s*", "", cause.strip()).strip()
    cleaned = cleaned.replace("P0", "P1")
    return f"[P1] {cleaned}" if cleaned else "[P1] 存在待关注语义缺陷"


def _normalize_llm_blade(item: Any) -> BladeResult:
    """Validate and convert a single JSON blade entry into a BladeResult."""
    if not isinstance(item, dict):
        raise AdjudicationError("Each LLM blade item must be a JSON object")

    raw_blade = item.get("blade")
    try:
        blade = BladeType(raw_blade)
    except ValueError as err:
        raise AdjudicationError(f"Unknown BladeType in LLM response: {raw_blade!r}") from err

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

    severity = item.get("severity", "NONE" if passed else "P0")
    if not isinstance(severity, str) or severity not in ("NONE", "P0", "P1"):
        raise AdjudicationError(
            f"Blade '{blade.value}' invalid severity {severity!r}; expected NONE, P0, or P1"
        )

    if passed:
        return BladeResult(
            blade=blade,
            passed=True,
            score=1.0,
            observations=observations,
        )

    cause_text = (fatal_cause or "").strip()
    if not cause_text:
        raise AdjudicationError(
            f"Failing blade '{blade.value}' must provide a non-empty fatal_cause"
        )
    is_p1 = severity == "P1" or ("[P1]" in cause_text and "P0" not in cause_text)
    level_tag = "P1" if is_p1 else "P0"
    if cause_text.startswith(("[P0]", "[P1]")):
        tagged = cause_text
    else:
        tagged = f"[{level_tag}] {cause_text}"
    score = 0.5 if is_p1 else 0.0
    return BladeResult(
        blade=blade,
        passed=False,
        score=score,
        observations=observations,
        fatal_cause=tagged,
        remediation=(remediation or "").strip() or None,
    )


def parse_semantic_review_response(
    raw_text: str,
    active_blades: Sequence[BladeType] | None = None,
) -> list[BladeResult]:
    """Parse and strictly validate LLM semantic review JSON into BladeResult entries."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise AdjudicationError("LLM semantic review returned an empty response")

    cleaned = _strip_json_fence(raw_text)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as err:
        raise AdjudicationError(f"LLM semantic review returned invalid JSON: {err}") from err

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
    return parsed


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
        if not det.passed:
            # Deterministic failure is authoritative and cannot be overridden to pass.
            score = min(det.score, llm.score) if not llm.passed else det.score
            cause = det.fatal_cause
            if strictness == "lenient":
                cause = _to_p1_cause(cause or (llm.fatal_cause or ""))
                if score == 0.0:
                    score = 0.4
            elif not llm.passed:
                det_is_p0 = det.score == 0.0 or (
                    bool(det.fatal_cause)
                    and "P0" in det.fatal_cause
                    and "[P1]" not in det.fatal_cause
                )
                llm_is_p0 = llm.score == 0.0 or (
                    bool(llm.fatal_cause)
                    and "P0" in llm.fatal_cause
                    and "[P1]" not in llm.fatal_cause
                )
                if not det_is_p0 and (llm_is_p0 or llm.score < det.score):
                    if llm.fatal_cause and det.fatal_cause:
                        cause = f"{llm.fatal_cause}；{det.fatal_cause}"
                    else:
                        cause = llm.fatal_cause or det.fatal_cause
            merged.append(
                BladeResult(
                    blade=det.blade,
                    passed=False,
                    score=score,
                    observations=obs,
                    fatal_cause=cause,
                    remediation=det.remediation or llm.remediation,
                )
            )
        elif not llm.passed:
            if strictness == "lenient":
                cause = _to_p1_cause(llm.fatal_cause or "")
                score = max(0.4, llm.score) if llm.score == 0.0 else llm.score
            else:
                cause = llm.fatal_cause
                score = llm.score
            merged.append(
                BladeResult(
                    blade=det.blade,
                    passed=False,
                    score=score,
                    observations=obs,
                    fatal_cause=cause,
                    remediation=llm.remediation,
                )
            )
        else:
            merged.append(
                BladeResult(
                    blade=det.blade,
                    passed=True,
                    score=min(det.score, llm.score),
                    observations=obs,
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
        base = (self._config.llm_base_url or _DEFAULT_BASE_URLS[provider]).rstrip("/")
        if provider == "openai":
            url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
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
            if base.endswith("/v1/messages"):
                url = base
            elif base.endswith("/v1"):
                url = f"{base}/messages"
            else:
                url = f"{base}/v1/messages"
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
            if ":generateContent" in base:
                url = base
            else:
                encoded_model = urllib.parse.quote(model, safe="")
                url = f"{base}/models/{encoded_model}:generateContent"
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
            ) from err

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
                p.get("text", "") for p in parts if isinstance(p, dict) and "text" in p
            )
        except (KeyError, IndexError, TypeError) as err:
            raise AdjudicationError(
                f"Unexpected response structure from provider '{provider}': {err}"
            ) from err

    def review(self, bundle: ReviewPromptBundle) -> list[BladeResult]:
        """Send prompt bundle to configured LLM provider and return validated BladeResults."""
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
                body = (
                    read_data.decode("utf-8")
                    if isinstance(read_data, bytes)
                    else str(read_data)
                )
            else:
                raise AdjudicationError(
                    f"Unsupported transport return type: {type(raw_resp).__name__}"
                )
        except urllib.error.HTTPError as err:
            safe_reason = _redact_secret(str(err.reason), api_key)
            raise AdjudicationError(
                f"LLM HTTP request failed for '{provider}' with status {err.code}: {safe_reason}"
            ) from err
        except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError) as err:
            safe_msg = _redact_secret(str(err), api_key)
            raise AdjudicationError(
                f"LLM request failed for '{provider}': {safe_msg}"
            ) from err

        assistant_text = self._extract_provider_text(provider, body)
        return parse_semantic_review_response(
            assistant_text, active_blades=bundle.active_blades
        )
