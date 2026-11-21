"""Offline unit tests for unified ReviewPromptBundle, LlmReviewClient, and Fail-Closed merge."""

from __future__ import annotations

import io
import json
from pathlib import Path
import urllib.error
import urllib.request

import pytest

from harness.adjudication.baseline_modeler import AdjudicationEngine
from harness.adjudication.llm_client import (
    LlmReviewClient,
    merge_blade_evaluations,
    parse_semantic_review_response,
)
from harness.config.schema import ReviewConfig, RuleConfig
from harness.foundation.exceptions import AdjudicationError
from harness.foundation.types import (
    AntiPatternCase,
    BadMotivationType,
    BladeResult,
    BladeType,
    ReviewContext,
    Verdict,
)


class _FakeHttpResponse:
    """Minimal context-managed response stub for urllib.request.urlopen monkeypatching."""

    def __init__(self, body: str) -> None:
        self._raw = io.BytesIO(body.encode("utf-8"))

    def read(self) -> bytes:
        return self._raw.read()

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, *args: object) -> None:
        self._raw.close()


class TestPromptBundleSSOT:
    """Verify prompt bundle unifies repo facts, injected cases, and diff truncation."""

    def test_prompt_bundle_contains_repo_facts_cases_and_truncates_safely(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
        (tmp_path / "pkg" / "caller.py").write_text(
            "from pkg.old import dead_fn\n", encoding="utf-8"
        )
        monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-ssot-123")

        captured_user_prompts: list[str] = []

        def fake_urlopen(req: urllib.request.Request, timeout: int = 60) -> _FakeHttpResponse:
            body = json.loads(req.data.decode("utf-8"))
            captured_user_prompts.append(body["messages"][1]["content"])
            resp = {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "blades": [
                                        {
                                            "blade": "root_cause",
                                            "passed": True,
                                            "severity": "NONE",
                                            "observations": ["ok"],
                                            "fatal_cause": None,
                                            "remediation": None,
                                        }
                                    ]
                                }
                            )
                        }
                    }
                ]
            }
            return _FakeHttpResponse(json.dumps(resp))

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

        case = AntiPatternCase(
            case_id="case_01",
            motivation=BadMotivationType.SHORTCUTTING,
            title="禁止下游补丁",
            bad_code_or_behavior="if x is None: x = 0",
            guided_code_or_rule="在源头校验",
            fatal_cause_analysis="掩盖上游空值契约缺陷",
        )
        diff = (
            "diff --git a/pkg/old.py b/pkg/old.py\n"
            "deleted file mode 100644\n"
            "--- a/pkg/old.py\n"
            "+++ /dev/null\n"
            "-def dead_fn(): return 1\n"
        )
        ctx = ReviewContext(
            pr_id="pr-1",
            task_spec="移除旧函数",
            pr_diff=diff,
            repo_root=str(tmp_path),
            injected_cases=(case,),
        )
        cfg = ReviewConfig(
            active_blades=(BladeType.ROOT_CAUSE, BladeType.EVOLUTION_THOROUGHNESS),
            llm_provider="openai",
            llm_model="gpt-4o-mini",
        )
        report = AdjudicationEngine(cfg, rule_config=RuleConfig(allowed_layers=())).adjudicate(
            "移除旧函数", diff, context=ctx
        )

        assert len(captured_user_prompts) == 1
        sent_user = captured_user_prompts[0]
        assert "pkg/caller.py:1" in sent_user
        assert "禁止下游补丁" in sent_user
        assert sent_user in report.prompt_bundle_markdown
        assert report.semantic_review_used is True
        assert report.llm_provider == "openai"
        assert report.llm_model == "gpt-4o-mini"
        # Deterministic Blade 3 residual reference failure is NOT overridden by LLM
        assert report.verdict == Verdict.REJECT_REFACTOR


class TestLlmProvidersOffline:
    """Verify OpenAI, Anthropic, and Gemini protocol serialization and header security."""

    def test_openai_provider_with_custom_base_url(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("CUSTOM_OAI_KEY", "oai-key-999")
        seen: dict[str, object] = {}

        def fake_urlopen(req: urllib.request.Request, timeout: int = 60) -> _FakeHttpResponse:
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")
            seen["timeout"] = timeout
            payload = {
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"blades": [{"blade": "root_cause", "passed": false, "severity": "P0", "observations": ["绕过公共源头"], "fatal_cause": "未在源头统一处理", "remediation": "收口至公共解析器"}]}\n```'
                        }
                    }
                ]
            }
            return _FakeHttpResponse(json.dumps(payload))

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        cfg = ReviewConfig(
            active_blades=(BladeType.ROOT_CAUSE,),
            llm_provider="openai",
            llm_model="deepseek-chat",
            llm_base_url="https://proxy.example.com/v1",
            llm_api_key_env="CUSTOM_OAI_KEY",
            llm_timeout_seconds=15,
        )
        diff = "diff --git a/app/core.py b/app/core.py\n+x = 1\n"
        report = AdjudicationEngine(cfg).adjudicate("修复解析源头", diff)

        assert seen["url"] == "https://proxy.example.com/v1/chat/completions"
        assert seen["auth"] == "Bearer oai-key-999"
        assert seen["timeout"] == 15
        assert report.verdict == Verdict.REJECT_REFACTOR
        assert "未在源头统一处理" in report.fatal_cause

    def test_anthropic_provider_headers_and_body(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-key-777")
        seen: dict[str, object] = {}

        def fake_urlopen(req: urllib.request.Request, timeout: int = 60) -> _FakeHttpResponse:
            seen["url"] = req.full_url
            seen["api_key"] = req.get_header("X-api-key")
            seen["version"] = req.get_header("Anthropic-version")
            body = json.loads(req.data.decode("utf-8"))
            seen["system"] = body["system"]
            resp = {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "blades": [
                                    {
                                        "blade": "complexity_roi",
                                        "passed": False,
                                        "severity": "P1",
                                        "observations": ["存在可简化的重复包装"],
                                        "fatal_cause": "局部包装冗余",
                                        "remediation": "直接复用已有函数",
                                    }
                                ]
                            }
                        ),
                    }
                ]
            }
            return _FakeHttpResponse(json.dumps(resp))

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        cfg = ReviewConfig(
            active_blades=(BladeType.COMPLEXITY_ROI,),
            llm_provider="anthropic",
            llm_model="claude-3-7-sonnet",
        )
        diff = "diff --git a/app/core.py b/app/core.py\n+x = 1\n"
        report = AdjudicationEngine(cfg).adjudicate("简化模块", diff)

        assert seen["url"] == "https://api.anthropic.com/v1/messages"
        assert seen["api_key"] == "ant-key-777"
        assert seen["version"] == "2023-06-01"
        assert "反锚定独立建模" in str(seen["system"])
        assert report.verdict == Verdict.HOLD

    def test_gemini_uses_header_key_never_in_url(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        secret = "gem-super-secret-key"
        monkeypatch.setenv("GEMINI_API_KEY", secret)
        seen: dict[str, object] = {}

        def fake_urlopen(req: urllib.request.Request, timeout: int = 60) -> _FakeHttpResponse:
            seen["url"] = req.full_url
            seen["header_key"] = req.get_header("X-goog-api-key")
            resp = {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "blades": [
                                                {
                                                    "blade": "root_cause",
                                                    "passed": True,
                                                    "severity": "NONE",
                                                    "observations": ["切中源头"],
                                                    "fatal_cause": None,
                                                    "remediation": None,
                                                }
                                            ]
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }
            return _FakeHttpResponse(json.dumps(resp))

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        cfg = ReviewConfig(
            active_blades=(BladeType.ROOT_CAUSE,),
            llm_provider="gemini",
            llm_model="gemini-2.5-pro",
        )
        diff = "diff --git a/app/core.py b/app/core.py\n+x = 1\n"
        report = AdjudicationEngine(cfg).adjudicate("源头修复", diff)

        assert secret not in str(seen["url"])
        assert "?key=" not in str(seen["url"])
        assert str(seen["url"]).endswith("/models/gemini-2.5-pro:generateContent")
        assert seen["header_key"] == secret
        assert report.verdict == Verdict.MERGE


class TestFailClosedMergeAndErrors:
    """Verify Fail-Closed merging and fail-fast error handling without key leaks."""

    def test_fail_closed_cannot_wash_deterministic_p0(self) -> None:
        det = [
            BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=False,
                score=0.0,
                observations=("pkg/api.py:3 仍引用 old_fn",),
                fatal_cause="[P0] 残留引用未清理",
                remediation="迁移调用方",
            )
        ]
        llm = [
            BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=True,
                score=1.0,
                observations=("LLM 误判通过",),
            )
        ]
        merged = merge_blade_evaluations(det, llm)
        assert merged[0].passed is False
        assert merged[0].score == 0.0
        assert "[P0] 残留引用未清理" in (merged[0].fatal_cause or "")
        assert "LLM 误判通过" in merged[0].observations

    def test_merge_escalates_deterministic_p1_with_llm_p0_to_reject_refactor(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test-merge-key")
        det_p1 = BladeResult(
            blade=BladeType.INDEPENDENT_VERIFICATION,
            passed=False,
            score=0.5,
            observations=("删改旧测试未说明",),
            fatal_cause="[P1] 删改旧测试或既有断言未说明",
            remediation="补充变更测试断言说明",
        )
        llm_p0 = BladeResult(
            blade=BladeType.INDEPENDENT_VERIFICATION,
            passed=False,
            score=0.0,
            observations=("测试与错误实现同谋",),
            fatal_cause="[P0] 测试与错误实现同谋",
            remediation="推翻毒药测试",
        )
        merged_strict = merge_blade_evaluations([det_p1], [llm_p0], strictness="strict")
        assert merged_strict[0].passed is False
        assert merged_strict[0].score == 0.0
        assert "[P0]" in (merged_strict[0].fatal_cause or "")
        assert "删改旧测试或既有断言未说明" in (merged_strict[0].fatal_cause or "")

        merged_lenient = merge_blade_evaluations([det_p1], [llm_p0], strictness="lenient")
        assert merged_lenient[0].passed is False
        assert merged_lenient[0].score > 0.0
        assert "[P1]" in (merged_lenient[0].fatal_cause or "")
        assert "P0" not in (merged_lenient[0].fatal_cause or "")

        # End-to-end AdjudicationEngine with deleted test (det P1) + LLM P0 -> REJECT_REFACTOR
        cfg = ReviewConfig(
            active_blades=(BladeType.INDEPENDENT_VERIFICATION,),
            llm_provider="openai",
            llm_model="gpt-4o",
        )
        client = LlmReviewClient(
            cfg,
            transport=lambda req, timeout: json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "blades": [
                                            {
                                                "blade": "independent_verification",
                                                "passed": False,
                                                "severity": "P0",
                                                "observations": ["测试与错误实现同谋"],
                                                "fatal_cause": "测试与错误实现同谋",
                                                "remediation": "推翻毒药测试",
                                            }
                                        ]
                                    }
                                )
                            }
                        }
                    ]
                }
            ),
        )
        del_test_diff = (
            "diff --git a/tests/test_obsolete.py b/tests/test_obsolete.py\n"
            "@@ -1,3 +0,0 @@\n-def test_old():\n-    assert run() == 1\n"
        )
        rep = AdjudicationEngine(cfg, llm_client=client).adjudicate(
            "## 3. 测试与验证说明\n\n- **变更测试断言说明**：无\n",
            del_test_diff,
        )
        assert rep.verdict == Verdict.REJECT_REFACTOR
        assert "[P0]" in rep.fatal_cause

    def test_missing_key_http_error_timeout_and_bad_json_fail_fast(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cfg = ReviewConfig(
            active_blades=(BladeType.ROOT_CAUSE,),
            llm_provider="openai",
            llm_model="gpt-4o",
            llm_api_key_env="MISSING_TEST_KEY",
        )
        monkeypatch.delenv("MISSING_TEST_KEY", raising=False)
        with pytest.raises(AdjudicationError, match="MISSING_TEST_KEY"):
            AdjudicationEngine(cfg).adjudicate(
                "任务", "diff --git a/a.py b/a.py\n+x = 1\n"
            )

        secret = "sk-never-leak-this-secret"
        monkeypatch.setenv("MISSING_TEST_KEY", secret)

        def raise_http_401(req: urllib.request.Request, timeout: int = 60) -> None:
            raise urllib.error.HTTPError(
                req.full_url, 401, f"Unauthorized token={secret}", {}, None
            )

        monkeypatch.setattr(urllib.request, "urlopen", raise_http_401)
        with pytest.raises(AdjudicationError) as exc_http:
            AdjudicationEngine(cfg).adjudicate(
                "任务", "diff --git a/a.py b/a.py\n+x = 1\n"
            )
        assert "401" in str(exc_http.value)
        assert secret not in str(exc_http.value)

        def raise_timeout(req: urllib.request.Request, timeout: int = 60) -> None:
            raise TimeoutError(f"timed out with {secret}")

        monkeypatch.setattr(urllib.request, "urlopen", raise_timeout)
        with pytest.raises(AdjudicationError) as exc_to:
            AdjudicationEngine(cfg).adjudicate(
                "任务", "diff --git a/a.py b/a.py\n+x = 1\n"
            )
        assert secret not in str(exc_to.value)

        with pytest.raises(AdjudicationError):
            parse_semantic_review_response("not json at all")

        with pytest.raises(AdjudicationError):
            parse_semantic_review_response(
                json.dumps({"blades": [{"blade": "root_cause", "passed": False}]})
            )

        # Transport injection works without monkeypatching urllib
        client = LlmReviewClient(
            cfg,
            transport=lambda req, timeout: json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "blades": [
                                            {
                                                "blade": "root_cause",
                                                "passed": True,
                                                "severity": "NONE",
                                                "observations": ["transport ok"],
                                            }
                                        ]
                                    }
                                )
                            }
                        }
                    ]
                }
            ),
        )
        rep = AdjudicationEngine(cfg, llm_client=client).adjudicate(
            "任务", "diff --git a/a.py b/a.py\n+x = 1\n"
        )
        assert rep.verdict == Verdict.MERGE
        assert rep.semantic_review_used is True
