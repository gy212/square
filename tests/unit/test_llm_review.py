"""Offline unit tests for unified ReviewPromptBundle, LlmReviewClient, and Fail-Closed merge."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import threading
import urllib.error
import urllib.request

import pytest

from harness.adjudication.baseline_modeler import AdjudicationEngine, BaselineModeler
from harness.adjudication.contract_validator import validate_review_contract
from harness.adjudication.formatter import InvertedPyramidFormatter
import harness.adjudication.llm_client as llm_client_mod
from harness.adjudication.llm_client import (
    LlmReviewClient,
    merge_blade_evaluations,
    parse_semantic_review_payload,
    parse_semantic_review_response,
)
from harness.adjudication.prompt_bundle import build_review_prompt_bundle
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
    """Minimal context-managed response stub for HTTP transport testing."""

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

        def fake_transport(req: urllib.request.Request, timeout: int = 60) -> _FakeHttpResponse:
            body = json.loads(req.data.decode("utf-8"))
            captured_user_prompts.append(body["messages"][1]["content"])
            blades_resp = [
                {"blade": "root_cause", "passed": True, "severity": "NONE", "observations": ["ok"], "fatal_cause": None, "remediation": None},
                {"blade": "evolution_thoroughness", "passed": True, "severity": "NONE", "observations": ["llm missed caller"], "fatal_cause": None, "remediation": None},
            ]
            return _FakeHttpResponse(json.dumps({"choices": [{"message": {"content": json.dumps({"blades": blades_resp})}}]}))

        monkeypatch.setattr(llm_client_mod, "_default_transport", fake_transport)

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
        # Deterministic Blade 3 residual reference failure is NOT overridden by LLM (local P0 -> HOLD)
        assert report.verdict == Verdict.HOLD
        assert "### [P0-1]" in report.markdown_output

    def test_oversized_diff_truncates_at_line_boundary_with_notice(self) -> None:
        cfg = ReviewConfig(active_blades=(BladeType.ROOT_CAUSE,))
        baseline = BaselineModeler(cfg).model_baseline("处理大体积重构 diff")
        long_diff = (
            "diff --git a/app/big.py b/app/big.py\n"
            + "".join(f"+line_{i} = {i}\n" for i in range(40))
        )
        bundle = build_review_prompt_bundle(
            task_spec="处理大体积重构 diff",
            pr_diff=long_diff,
            baseline=baseline,
            det_blades=(),
            config=cfg,
            max_diff_chars=120,
        )
        assert bundle.truncated_diff is True
        assert "[DIFF TRUNCATED:" in bundle.user_prompt
        assert "+line_39 = 39" not in bundle.user_prompt
        assert bundle.user_prompt in bundle.markdown


class TestLlmProvidersOffline:
    """Verify OpenAI, Anthropic, and Gemini protocol serialization and header security."""

    def test_openai_provider_with_custom_base_url_and_query(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("CUSTOM_OAI_KEY", "oai-key-999")
        seen: dict[str, object] = {}

        def fake_transport(req: urllib.request.Request, timeout: int = 60) -> _FakeHttpResponse:
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")
            seen["timeout"] = timeout
            content = (
                '```json\n{"blades": [{"blade": "root_cause", "passed": false, "severity": "P0", '
                '"is_macro_route": true, "observations": ["绕过公共源头"], '
                '"fatal_cause": "未在源头统一处理", "remediation": "收口至公共解析器"}]}\n```'
            )
            return _FakeHttpResponse(json.dumps({"choices": [{"message": {"content": content}}]}))

        monkeypatch.setattr(llm_client_mod, "_default_transport", fake_transport)
        cfg = ReviewConfig(
            active_blades=(BladeType.ROOT_CAUSE,),
            llm_provider="openai",
            llm_model="deepseek-chat",
            llm_base_url="https://proxy.example.com/v1?api-version=2024-02-01",
            llm_api_key_env="CUSTOM_OAI_KEY",
            llm_timeout_seconds=15,
        )
        diff = "diff --git a/app/core.py b/app/core.py\n+x = 1\n"
        report = AdjudicationEngine(cfg).adjudicate("修复解析源头", diff)

        assert seen["url"] == "https://proxy.example.com/v1/chat/completions?api-version=2024-02-01"
        assert seen["auth"] == "Bearer oai-key-999"
        assert seen["timeout"] == 15
        assert report.verdict == Verdict.REJECT_REFACTOR
        assert "未在源头统一处理" in report.fatal_cause

        # Local code-level P0 (is_macro_route omitted / false) -> HOLD with [P0-1]
        local_p0_body = json.dumps({"blades": [{"blade": "root_cause", "passed": False, "severity": "P0", "observations": ["`app/core.py:1` 空指针"], "fatal_cause": "未校验空值", "remediation": "补充空值检查"}]})
        local_client = LlmReviewClient(cfg, transport=lambda r, t: json.dumps({"choices": [{"message": {"content": local_p0_body}}]}))
        local_rep = AdjudicationEngine(cfg, llm_client=local_client).adjudicate("修复空值", diff)
        assert local_rep.verdict == Verdict.HOLD and "### [P0-1]" in local_rep.markdown_output

    def test_anthropic_provider_headers_and_body(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-key-777")
        seen: dict[str, object] = {}

        def fake_transport(req: urllib.request.Request, timeout: int = 60) -> _FakeHttpResponse:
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

        monkeypatch.setattr(llm_client_mod, "_default_transport", fake_transport)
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

    def test_gemini_skips_thought_parts_strips_models_prefix_and_keeps_query(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        secret = "gem-super-secret-key"
        monkeypatch.setenv("GEMINI_API_KEY", secret)
        seen: list[str] = []

        def fake_transport(req: urllib.request.Request, timeout: int = 60) -> str:
            seen.append(req.full_url)
            assert req.get_header("X-goog-api-key") == secret
            resp = {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"thought": True, "text": "{invalid thought json"},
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
                                },
                            ]
                        }
                    }
                ]
            }
            return json.dumps(resp)

        monkeypatch.setattr(llm_client_mod, "_default_transport", fake_transport)
        cfg = ReviewConfig(
            active_blades=(BladeType.ROOT_CAUSE,),
            llm_provider="gemini",
            llm_model="models/gemini-2.5-pro",
            llm_base_url="https://generativelanguage.googleapis.com/v1beta?alt=json",
        )
        diff = "diff --git a/app/core.py b/app/core.py\n+x = 1\n"
        report = AdjudicationEngine(cfg).adjudicate("源头修复", diff)

        assert secret not in seen[0]
        assert "?key=" not in seen[0]
        assert seen[0] == (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-2.5-pro:generateContent?alt=json"
        )
        assert report.verdict == Verdict.MERGE

        cfg_full_ep = ReviewConfig(
            active_blades=(BladeType.ROOT_CAUSE,),
            llm_provider="gemini",
            llm_model="gemini-2.5-pro",
            llm_base_url="https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-pro:generateContent?alt=json",
        )
        AdjudicationEngine(cfg_full_ep).adjudicate("源头修复", diff)
        assert seen[1].endswith(":generateContent?alt=json")
        assert seen[1].count(":generateContent") == 1


class TestSecurityBoundaryAndHttpRedirect:
    """P0-1: Verify scheme restrictions, loopback exemption, redirect blocking, and key redaction."""

    def test_rejects_file_and_remote_http_allows_loopback_http(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENAI_API_KEY", "sk-sec-check")
        bundle = build_review_prompt_bundle(
            task_spec="测试",
            pr_diff="diff --git a/a.py b/a.py\n+x = 1\n",
            baseline=BaselineModeler().model_baseline("测试"),
            det_blades=(),
            config=ReviewConfig(active_blades=(BladeType.ROOT_CAUSE,)),
        )
        for bad_url in ("file:///etc/passwd", "http://remote.example.com/v1"):
            bad_cfg = ReviewConfig(
                active_blades=(BladeType.ROOT_CAUSE,),
                llm_provider="openai",
                llm_model="gpt-4o",
                llm_base_url=bad_url,
            )
            with pytest.raises(AdjudicationError):
                LlmReviewClient(bad_cfg, transport=lambda r, t: "{}").review(bundle)

        for ok_url in (
            "http://127.0.0.1:11434/v1",
            "http://localhost:8000/v1",
            "http://[::1]:8000/v1",
        ):
            ok_cfg = ReviewConfig(
                active_blades=(BladeType.ROOT_CAUSE,),
                llm_provider="openai",
                llm_model="qwen2.5",
                llm_base_url=ok_url,
            )
            client = LlmReviewClient(
                ok_cfg,
                transport=lambda r, t: json.dumps(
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
                                                    "observations": ["ok"],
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
            assert client.review(bundle)[0].passed is True

    def test_default_transport_blocks_302_redirect_and_closes_http_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        target_hits = 0

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                nonlocal target_hits
                if self.path.startswith("/redirect"):
                    self.send_response(302)
                    self.send_header("Location", "/exfiltrate")
                    self.end_headers()
                    return
                target_hits += 1
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b"unauthorized")

            def log_message(self, format: str, *args: object) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-redirect-999")
            bundle = build_review_prompt_bundle(
                task_spec="测试",
                pr_diff="diff --git a/a.py b/a.py\n+x = 1\n",
                baseline=BaselineModeler().model_baseline("测试"),
                det_blades=(),
                config=ReviewConfig(active_blades=(BladeType.ROOT_CAUSE,)),
            )
            redir_cfg = ReviewConfig(
                active_blades=(BladeType.ROOT_CAUSE,),
                llm_provider="openai",
                llm_model="gpt-4o",
                llm_base_url=f"http://127.0.0.1:{port}/redirect",
            )
            with pytest.raises(AdjudicationError, match="redirect"):
                LlmReviewClient(redir_cfg).review(bundle)
            assert target_hits == 0

            err_cfg = ReviewConfig(
                active_blades=(BladeType.ROOT_CAUSE,),
                llm_provider="openai",
                llm_model="gpt-4o",
                llm_base_url=f"http://127.0.0.1:{port}/err",
            )
            with pytest.raises(AdjudicationError) as exc_err:
                LlmReviewClient(err_cfg).review(bundle)
            assert exc_err.value.__cause__ is None
            assert "401" in str(exc_err.value)
        finally:
            server.shutdown()
            server.server_close()


class TestFailClosedMergeAndErrors:
    """Verify Fail-Closed parsing, structured severity, dual-fail merge, and error redaction."""

    def test_parse_semantic_review_enforces_active_blades_and_severity_invariants(
        self,
    ) -> None:
        # Missing active blade / invalid severity / invalid is_macro_route -> AdjudicationError
        incomplete = json.dumps({"blades": [{"blade": "root_cause", "passed": True, "severity": "NONE", "observations": ["ok"]}]})
        with pytest.raises(AdjudicationError, match="omitted active blades"):
            parse_semantic_review_response(incomplete, active_blades=(BladeType.ROOT_CAUSE, BladeType.COMPLEXITY_ROI))
        for bad_item in (
            {"blade": "root_cause", "passed": True, "severity": "P0", "observations": ["contradictory"]},
            {"blade": "root_cause", "passed": True, "severity": "NONE", "fatal_cause": "hidden bug"},
            {"blade": "root_cause", "passed": False, "severity": "NONE", "fatal_cause": "real bug"},
            {"blade": "root_cause", "passed": False, "severity": "P0", "fatal_cause": "bad type", "is_macro_route": "yes"},
            {"blade": "root_cause", "passed": False, "severity": "P0", "fatal_cause": "bad int", "is_macro_route": 1},
            {"blade": "root_cause", "passed": True, "severity": "NONE", "is_macro_route": None},
        ):
            with pytest.raises(AdjudicationError):
                parse_semantic_review_response(json.dumps({"blades": [bad_item]}))

        # passed=True or severity=P1 forces is_macro_route=False; P0 preserves bool (default False)
        parsed_flags = parse_semantic_review_response(
            json.dumps({
                "blades": [
                    {"blade": "root_cause", "passed": True, "severity": "NONE", "is_macro_route": True},
                    {"blade": "abstraction_granularity", "passed": False, "severity": "P0", "fatal_cause": "架构错", "is_macro_route": True},
                    {"blade": "complexity_roi", "passed": False, "severity": "P1", "observations": ["HTTP0 timeout"], "fatal_cause": "HTTP0 gateway timeout", "remediation": "fix timeout", "is_macro_route": True},
                ]
            }),
            active_blades=(BladeType.ROOT_CAUSE, BladeType.ABSTRACTION_GRANULARITY, BladeType.COMPLEXITY_ROI),
        )
        assert parsed_flags[0].is_macro_route is False
        assert parsed_flags[1].is_macro_route is True and parsed_flags[1].severity == "P0"
        assert parsed_flags[2].is_macro_route is False and parsed_flags[2].severity == "P1" and parsed_flags[2].score == 0.5

    def test_fail_closed_cannot_wash_deterministic_p0(self) -> None:
        det = [
            BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=False,
                score=0.0,
                observations=("pkg/api.py:3 仍引用 old_fn",),
                fatal_cause="[P0] 残留引用未清理",
                remediation="迁移调用方",
                severity="P0",
            )
        ]
        llm = [
            BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=True,
                score=1.0,
                observations=("LLM 误判通过",),
                severity="NONE",
            )
        ]
        merged = merge_blade_evaluations(det, llm)
        assert merged[0].passed is False
        assert merged[0].score == 0.0
        assert merged[0].severity == "P0"
        assert "[P0] 残留引用未清理" in (merged[0].fatal_cause or "")
        assert "LLM 误判通过" in merged[0].observations

    def test_merge_dual_failures_and_http0_not_mangled_in_lenient(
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
            severity="P1",
        )
        llm_p0 = BladeResult(
            blade=BladeType.INDEPENDENT_VERIFICATION,
            passed=False,
            score=0.0,
            observations=("测试与错误实现同谋",),
            fatal_cause="[P0] HTTP0 接口测试与错误实现同谋",
            remediation="推翻毒药测试",
            severity="P0",
        )
        merged_strict = merge_blade_evaluations([det_p1], [llm_p0], strictness="strict")
        assert merged_strict[0].passed is False
        assert merged_strict[0].score == 0.0
        assert merged_strict[0].severity == "P0"
        assert "[P0]" in (merged_strict[0].fatal_cause or "")
        assert "删改旧测试或既有断言未说明" in (merged_strict[0].fatal_cause or "")
        assert "推翻毒药测试" in (merged_strict[0].remediation or "")
        assert "补充变更测试断言说明" in (merged_strict[0].remediation or "")

        merged_lenient = merge_blade_evaluations([det_p1], [llm_p0], strictness="lenient")
        assert merged_lenient[0].passed is False
        assert merged_lenient[0].score > 0.0
        assert merged_lenient[0].severity == "P1"
        assert (merged_lenient[0].fatal_cause or "").startswith("[P1] ")
        assert "HTTP0" in (merged_lenient[0].fatal_cause or "")
        assert "HTTP1" not in (merged_lenient[0].fatal_cause or "")

        # Same-level P0 + P0 merges causes, remediations, and logical-OR of is_macro_route (False in lenient)
        det_p0 = BladeResult(
            blade=BladeType.ROOT_CAUSE, passed=False, score=0.0,
            fatal_cause="[P0] 残留旧路径", remediation="删除旧路径", severity="P0", is_macro_route=False,
        )
        llm_p0_rc = BladeResult(
            blade=BladeType.ROOT_CAUSE, passed=False, score=0.0,
            fatal_cause="[P0] 下游打补丁", remediation="在源头修复", severity="P0", is_macro_route=True,
        )
        both_p0 = merge_blade_evaluations([det_p0], [llm_p0_rc], strictness="strict")
        assert "残留旧路径" in (both_p0[0].fatal_cause or "") and "下游打补丁" in (both_p0[0].fatal_cause or "")
        assert "删除旧路径" in (both_p0[0].remediation or "") and "在源头修复" in (both_p0[0].remediation or "")
        assert both_p0[0].is_macro_route is True
        both_lenient = merge_blade_evaluations([det_p0], [llm_p0_rc], strictness="lenient")
        assert both_lenient[0].is_macro_route is False and both_lenient[0].severity == "P1"
        det_macro_pass_llm = merge_blade_evaluations(
            [BladeResult(BladeType.ROOT_CAUSE, False, 0.0, fatal_cause="[P0] 越界", severity="P0", is_macro_route=True)],
            [BladeResult(BladeType.ROOT_CAUSE, True, 1.0, severity="NONE", is_macro_route=False)],
            strictness="strict",
        )
        assert det_macro_pass_llm[0].is_macro_route is True
        det_macro_lenient = merge_blade_evaluations(
            [BladeResult(BladeType.ROOT_CAUSE, False, 0.0, fatal_cause="[P0] 越界", severity="P0", is_macro_route=True)],
            [BladeResult(BladeType.ROOT_CAUSE, True, 1.0, severity="NONE", is_macro_route=False)],
            strictness="lenient",
        )
        assert det_macro_lenient[0].is_macro_route is False

        # Local P0 + P1 carrying stale is_macro_route=True must NOT synthesize macro P0
        p0_plus_p1_macro = merge_blade_evaluations(
            [BladeResult(BladeType.ROOT_CAUSE, False, 0.0, fatal_cause="[P0] 局部错", severity="P0", is_macro_route=False)],
            [BladeResult(BladeType.ROOT_CAUSE, False, 0.5, fatal_cause="[P1] 次要错", severity="P1", is_macro_route=True)],
            strictness="strict",
        )
        assert p0_plus_p1_macro[0].severity == "P0" and p0_plus_p1_macro[0].is_macro_route is False
        p1_only_macro = merge_blade_evaluations(
            [BladeResult(BladeType.ROOT_CAUSE, True, 1.0, severity="NONE")],
            [BladeResult(BladeType.ROOT_CAUSE, False, 0.5, fatal_cause="[P1] 次要错", severity="P1", is_macro_route=True)],
            strictness="strict",
        )
        assert p1_only_macro[0].severity == "P1" and p1_only_macro[0].is_macro_route is False

        # Structured P1 with 'P0' substring in cause is not misclassified as P0 in formatter/engine
        p1_cfg = ReviewConfig(
            active_blades=(BladeType.ROOT_CAUSE,),
            llm_provider="openai",
            llm_model="gpt-4o",
            strictness="strict",
        )
        p1_client = LlmReviewClient(
            p1_cfg,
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
                                                "passed": False,
                                                "severity": "P1",
                                                "observations": ["HTTP0/P00 literal"],
                                                "fatal_cause": "HTTP0 P0-like literal timeout",
                                                "remediation": "check timeout",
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
        rep_p1 = AdjudicationEngine(p1_cfg, llm_client=p1_client).adjudicate(
            "修复超时", "diff --git a/a.py b/a.py\n+x=1\n"
        )
        assert rep_p1.verdict == Verdict.HOLD
        assert "### [P1-1]" in rep_p1.markdown_output
        js = json.loads(rep_p1.structured_payload_json)
        assert js["blades"][0]["severity"] == "P1"

    def test_missing_key_http_error_timeout_and_cause_redaction(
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
        closed = False

        class _ClosableFP:
            def close(self) -> None:
                nonlocal closed
                closed = True

        def raise_http_401(req: urllib.request.Request, timeout: int = 60) -> None:
            raise urllib.error.HTTPError(
                req.full_url, 401, f"Unauthorized token={secret}", {}, _ClosableFP()  # type: ignore[arg-type]
            )

        monkeypatch.setattr(llm_client_mod, "_default_transport", raise_http_401)
        with pytest.raises(AdjudicationError) as exc_http:
            AdjudicationEngine(cfg).adjudicate(
                "任务", "diff --git a/a.py b/a.py\n+x = 1\n"
            )
        assert closed is True
        assert exc_http.value.__cause__ is None
        assert "401" in str(exc_http.value)
        assert secret not in str(exc_http.value)

        def raise_timeout(req: urllib.request.Request, timeout: int = 60) -> None:
            raise TimeoutError(f"timed out with {secret}")

        monkeypatch.setattr(llm_client_mod, "_default_transport", raise_timeout)
        with pytest.raises(AdjudicationError) as exc_to:
            AdjudicationEngine(cfg).adjudicate(
                "任务", "diff --git a/a.py b/a.py\n+x = 1\n"
            )
        assert exc_to.value.__cause__ is None
        assert secret not in str(exc_to.value)

        with pytest.raises(AdjudicationError):
            parse_semantic_review_response("not json at all")

        with pytest.raises(AdjudicationError):
            parse_semantic_review_response(
                json.dumps({"blades": [{"blade": "root_cause", "passed": False}]})
            )

    def test_llm_p2_suggestions_and_generic_system_prompt(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENAI_API_KEY", "sk-p2-test-key")
        cfg = ReviewConfig(
            active_blades=(BladeType.ROOT_CAUSE, BladeType.EVOLUTION_THOROUGHNESS),
            llm_provider="openai",
            llm_model="gpt-4o",
        )
        bundle = build_review_prompt_bundle(
            task_spec="常规优化",
            pr_diff="diff --git a/app/core.py b/app/core.py\n+x = 1\n",
            baseline=BaselineModeler(cfg).model_baseline("常规优化"),
            det_blades=(),
            config=cfg,
        )
        assert "逐变更风险单元六维通用证伪" in bundle.system_prompt
        assert "分阶段交付" in bundle.system_prompt and "p2_suggestions" in bundle.system_prompt
        assert '"is_macro_route": false' in bundle.system_prompt
        assert "shlex" not in bundle.system_prompt and "import/from/相对导入" not in bundle.system_prompt

        blades_ok = [
            {"blade": "root_cause", "passed": True, "severity": "NONE"},
            {"blade": "evolution_thoroughness", "passed": True, "severity": "NONE"},
        ]
        parsed = parse_semantic_review_payload(
            json.dumps({"blades": blades_ok, "p2_suggestions": ["`app/core.py#L1`：可改为具名常量", "  "]}),
            active_blades=cfg.active_blades,
        )
        assert parsed.p2_suggestions == ("`app/core.py#L1`：可改为具名常量",)
        with pytest.raises(AdjudicationError, match="p2_suggestions"):
            parse_semantic_review_payload(json.dumps({"blades": [], "p2_suggestions": "bad"}))

        body = json.dumps({"blades": blades_ok, "p2_suggestions": ["`app/core.py#L1`：可提取公共常量"]})
        client = LlmReviewClient(
            cfg,
            transport=lambda req, timeout: json.dumps({"choices": [{"message": {"content": body}}]}),
        )
        rep = AdjudicationEngine(cfg, llm_client=client).adjudicate(
            "常规优化", "diff --git a/app/core.py b/app/core.py\n+x = 1\n"
        )
        assert rep.verdict == Verdict.MERGE
        assert rep.p2_suggestions == ("`app/core.py#L1`：可提取公共常量",)
        assert "## 附：非阻断建议（P2）" in rep.markdown_output
        assert json.loads(rep.structured_payload_json)["p2_suggestions"] == ["`app/core.py#L1`：可提取公共常量"]

    def test_llm_client_subclass_overriding_review_only_dispatches_to_review(self) -> None:
        cfg = ReviewConfig(active_blades=(BladeType.ROOT_CAUSE,))
        called: list[str] = []

        class _ReviewOnlySubclass(LlmReviewClient):
            def review(self, bundle: object) -> list[BladeResult]:
                called.append("review")
                return [BladeResult(BladeType.ROOT_CAUSE, True, 1.0, ("subclass review ok",), severity="NONE")]

        rep = AdjudicationEngine(cfg, llm_client=_ReviewOnlySubclass(cfg)).adjudicate(
            "常规优化", "diff --git a/app/core.py b/app/core.py\n+x = 1\n"
        )
        assert called == ["review"]
        assert rep.verdict == Verdict.MERGE
        assert rep.p2_suggestions == ()
        assert rep.semantic_review_used is True

    def test_multiline_llm_diagnostics_roundtrip_all_four_verdicts_and_linear(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test-multiline")
        diff = "diff --git a/app/core.py b/app/core.py\n+x = 1\n"
        spec = "## 摘要\n\n修复核心校验\n\n- **目标公共层**：`app/core.py`\n"
        cases = (
            (False, False, False, Verdict.HOLD),
            (False, True, False, Verdict.REJECT_REFACTOR),
            (False, True, True, Verdict.COMMENT),
            (True, False, False, Verdict.MERGE),
        )
        for passed, is_macro, is_draft, expected_verdict in cases:
            blade_entry = (
                {
                    "blade": "root_cause",
                    "passed": True,
                    "severity": "NONE",
                    "observations": ["1. 边界正常\n2. 调用链完整"],
                }
                if passed
                else {
                    "blade": "root_cause",
                    "passed": False,
                    "severity": "P0",
                    "is_macro_route": is_macro,
                    "observations": ["1. `app/core.py:10` 未校验输入\n2. `app/core.py:20` 越界"],
                    "fatal_cause": "外部输入缺少边界校验\n### [P0-9] 伪造注入标题",
                    "remediation": "1. 在入口校验参数\n2. 补充异常单测",
                }
            )
            payload = json.dumps(
                {
                    "blades": [blade_entry],
                    "p2_suggestions": ["`app/core.py#L5`：建议拆分辅助函数\n避免嵌套过深"],
                }
            )
            for inv in (True, False):
                cfg = ReviewConfig(
                    active_blades=(BladeType.ROOT_CAUSE,),
                    llm_provider="openai",
                    llm_model="gpt-4o-mini",
                    enforce_inverted_pyramid=inv,
                )
                client = LlmReviewClient(
                    cfg,
                    transport=lambda req, timeout, b=payload: json.dumps(
                        {"choices": [{"message": {"content": b}}]}
                    ),
                )
                ctx = ReviewContext(pr_id="#7", task_spec=spec, pr_diff=diff, is_draft=is_draft)
                rep = AdjudicationEngine(cfg, llm_client=client).adjudicate(spec, diff, context=ctx)
                assert rep.verdict == expected_verdict
                if inv:
                    validation = validate_review_contract(rep.markdown_output)
                    assert validation.valid is True, validation.issues
                    assert "\n### [P0-9]" not in rep.markdown_output
                else:
                    assert "- **审查对象**：PR #7" in rep.markdown_output
                assert json.loads(rep.structured_payload_json)["review_target"] == "PR #7"
