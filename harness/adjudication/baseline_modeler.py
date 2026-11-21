"""Unanchored counterfactual baseline modeling engine and adjudication coordinator."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any

from harness.adjudication.contract_parser import (
    extract_comparison_rows,
    extract_contract_field,
    extract_contract_items,
    extract_scope_paths,
    is_none_declaration,
    parse_pr_contract,
    strip_html_comments,
)
from harness.adjudication.diff_inspector import split_diff_blocks
from harness.adjudication.formatter import InvertedPyramidFormatter, normalize_p2_suggestions
from harness.adjudication.llm_client import LlmReviewClient, merge_blade_evaluations
from harness.adjudication.prompt_bundle import build_review_prompt_bundle
from harness.adjudication.repo_audit import RepoAuditFacts, collect_repo_audit_facts
from harness.adjudication.surgical_blades import SurgicalBladesEvaluator
from harness.config.schema import HarnessConfig, ReviewConfig, RuleConfig
from harness.foundation.exceptions import AdjudicationError
from harness.foundation.types import (
    AdjudicationReport,
    BladeResult,
    ReviewContext,
    Severity,
    Verdict,
    resolve_blade_severity,
)


@dataclass(frozen=True)
class CounterfactualBaseline:
    """Immutable baseline derived independently from task specification prior to PR inspection."""

    task_goal: str
    problem_type: str
    expected_layer: str
    ideal_approach: str
    forbidden_shortcuts: tuple[str, ...]
    sibling_scenarios: tuple[str, ...]
    expected_removals: tuple[str, ...]
    allowed_scopes: tuple[str, ...]
    min_test_requirements: tuple[str, ...]
    stop_loss_details: dict[str, Any] = field(default_factory=dict)
    contract_defects: tuple[str, ...] = ()


class BaselineModeler:
    """Derives unanchored counterfactual baseline models solely from task specifications."""

    def __init__(self, config: ReviewConfig | None = None) -> None:
        self._config = config or ReviewConfig()

    @staticmethod
    def _extract_task_goal(cleaned_spec: str) -> str:
        """Extract concise task goal from opening heading or summary paragraph."""
        lines = [line.strip() for line in cleaned_spec.splitlines() if line.strip()]
        if not lines:
            return "未命名任务"

        first = lines[0].lstrip("#").strip()
        if first == "摘要":
            for candidate in lines[1:]:
                if candidate.startswith("#"):
                    break
                if (
                    not candidate.startswith("-")
                    and not candidate.startswith("*")
                    and not candidate.startswith("|")
                ):
                    return candidate
            return "未命名任务"
        return first or "未命名任务"

    @staticmethod
    def _extract_problem_type(task_spec: str) -> str:
        """Extract normalized problem category from Issue '问题类别' field when present."""
        found, raw_val = extract_contract_field(task_spec, "问题类别")
        if not found or not raw_val or is_none_declaration(raw_val):
            return "general_domain"
        first_part = raw_val.split("|", 1)[0].strip().strip("`").strip()
        if not first_part or (first_part.startswith("<") and first_part.endswith(">")):
            return "general_domain"
        return first_part

    @staticmethod
    def _resolve_scope_layer(cleaned_spec: str) -> tuple[str, list[str]]:
        """Resolve expected layer description with aligned module scopes."""
        has_scope, scope_items = extract_contract_items(cleaned_spec, "目标公共层")
        if has_scope and scope_items:
            scopes = extract_scope_paths(scope_items)
            if not scopes:
                _, root_mod_items = extract_contract_items(cleaned_spec, "归属模块")
                if root_mod_items:
                    scopes = extract_scope_paths(root_mod_items)
            return ", ".join(scope_items), scopes

        _, root_mod_items = extract_contract_items(cleaned_spec, "归属模块")
        if root_mod_items:
            return ", ".join(root_mod_items), extract_scope_paths(root_mod_items)
        return "foundation/domain", []

    @staticmethod
    def _collect_siblings_and_defects(
        cleaned_spec: str,
    ) -> tuple[list[str], list[str]]:
        """Extract sibling scenarios alongside contract integrity defects."""
        defects: list[str] = []
        sibling_scenarios: list[str] = []

        has_siblings, sibling_items = extract_contract_items(
            cleaned_spec, "同级影响范围"
        )
        if has_siblings:
            if not sibling_items:
                defects.append("同级影响范围为空")
            else:
                sibling_scenarios.extend(sibling_items)
        else:
            has_pr_siblings, raw_pr_siblings = extract_contract_field(
                cleaned_spec, "同级场景覆盖"
            )
            if has_pr_siblings:
                _, pr_sibling_items = extract_contract_items(
                    cleaned_spec, "同级场景覆盖"
                )
                if not pr_sibling_items and not is_none_declaration(raw_pr_siblings):
                    defects.append("同级场景覆盖为空")
                else:
                    sibling_scenarios.extend(pr_sibling_items)

        comparison_rows = extract_comparison_rows(cleaned_spec)
        if not sibling_scenarios and comparison_rows:
            for scenario_col, _, _ in comparison_rows:
                if "同级场景" in scenario_col:
                    sibling_scenarios.append(scenario_col.replace("*", "").strip())

        pr_meta = parse_pr_contract(cleaned_spec)
        if pr_meta.has_uncovered_field:
            raw_retained = pr_meta.uncovered_raw
            has_evasive = any(
                ev in raw_retained
                for ev in (
                    "部分场景待后续补充",
                    "暂未覆盖",
                    "后续迭代再测",
                    "待后续补充",
                    "后续再补",
                )
            )
            if not raw_retained.strip():
                defects.append("PR 未覆盖项与保留分支说明存在逃避或未闭环描述")
            elif pr_meta.is_staged:
                if not is_none_declaration(raw_retained) and not pr_meta.has_tracking_issue:
                    defects.append("PR 未覆盖项与保留分支说明存在逃避或未闭环描述")
            elif has_evasive:
                defects.append("PR 未覆盖项与保留分支说明存在逃避或未闭环描述")

        if any(kw in cleaned_spec for kw in ("熔断停手", "stop-loss", "止损")):
            details_match = re.search(
                r"<details>[\s\S]*?<summary>[^<]*反例[^<]*</summary>([\s\S]*?)</details>",
                cleaned_spec,
            )
            if details_match:
                inner_content = details_match.group(1).strip()
                if not inner_content or "```" not in inner_content:
                    defects.append("熔断停手汇报未提供最小复现反例代码")
            else:
                defects.append("熔断停手汇报未提供最小复现反例代码")

        return sibling_scenarios, defects

    def model_baseline(
        self,
        task_spec: str,
        context: ReviewContext | None = None,
    ) -> CounterfactualBaseline:
        """Construct counterfactual design baseline unanchored from submission diff."""
        if not task_spec or not task_spec.strip():
            raise AdjudicationError("Task specification must be a non-empty string")

        cleaned_spec = strip_html_comments(task_spec).strip()
        task_goal = self._extract_task_goal(cleaned_spec)
        problem_type = self._extract_problem_type(cleaned_spec)
        expected_layer, allowed_scopes = self._resolve_scope_layer(cleaned_spec)
        sibling_scenarios, defects = self._collect_siblings_and_defects(cleaned_spec)

        _, expected_removals = extract_contract_items(cleaned_spec, "待移除旧路径")
        if not expected_removals:
            _, expected_removals = extract_contract_items(cleaned_spec, "已移除旧路径")

        forbidden: tuple[str, ...] = (
            "严禁下游呈现层或消费端打补丁掩盖缺陷",
            "严禁按样本个体特征硬编码特判分支",
            "严禁保留 legacy 双轨分叉路径",
            "严禁逆向跨层依赖或破坏架构分层门禁",
        )

        return CounterfactualBaseline(
            task_goal=task_goal,
            problem_type=problem_type,
            expected_layer=expected_layer,
            ideal_approach="源头根治与通用概念抽象",
            forbidden_shortcuts=forbidden,
            sibling_scenarios=tuple(sibling_scenarios),
            expected_removals=tuple(expected_removals),
            allowed_scopes=tuple(allowed_scopes),
            min_test_requirements=("覆盖目标触发场景与同级场景",),
            contract_defects=tuple(defects),
        )


class AdjudicationEngine:
    """Coordinates baseline modeling, repo audit, blades evaluation, LLM review, and formatting."""

    def __init__(
        self,
        config: HarnessConfig | ReviewConfig | None = None,
        *,
        rule_config: RuleConfig | None = None,
        llm_client: LlmReviewClient | None = None,
    ) -> None:
        if isinstance(config, HarnessConfig):
            review_cfg = config.review
            eff_rule_cfg = rule_config or config.rules
        elif isinstance(config, ReviewConfig):
            review_cfg = config
            eff_rule_cfg = rule_config or RuleConfig()
        else:
            review_cfg = ReviewConfig()
            eff_rule_cfg = rule_config or RuleConfig()

        self._config = review_cfg
        self._rule_config = eff_rule_cfg
        self._llm_client = llm_client
        self._modeler = BaselineModeler(self._config)
        self._evaluator = SurgicalBladesEvaluator(self._config)
        self._formatter = InvertedPyramidFormatter()

    def _deduce_verdict(
        self,
        blade_evaluations: list[BladeResult],
        *,
        is_draft: bool = False,
    ) -> tuple[Verdict, str]:
        """Deduce final Verdict and headline fatal cause respecting strictness and Draft mode."""
        failing = [b for b in blade_evaluations if not b.passed]
        if is_draft:
            if not failing:
                return (
                    Verdict.COMMENT,
                    "Draft PR 架构方向预审通过，当前未发现明显方向性或结构偏差",
                )
            if self._config.strictness != "lenient":
                p0_failures = [b for b in failing if resolve_blade_severity(b) == "P0"]
                if p0_failures:
                    return Verdict.REJECT_REFACTOR, (
                        p0_failures[0].fatal_cause or "违反核心架构契约"
                    )
            return Verdict.COMMENT, (
                failing[0].fatal_cause or "Draft PR 早期风险提示：存在待完善项"
            )

        if not failing:
            return Verdict.MERGE, "启用维度审查全部通过，方案切中本质并已完整闭环"

        if self._config.strictness == "lenient":
            return Verdict.HOLD, (
                failing[0].fatal_cause or "存在待关注的架构契约或验证改进项"
            )

        p0_failures = [b for b in failing if resolve_blade_severity(b) == "P0"]
        if p0_failures:
            return Verdict.REJECT_REFACTOR, (
                p0_failures[0].fatal_cause or "违反核心架构契约"
            )

        p1_failures = [b for b in failing if b not in p0_failures]
        return Verdict.HOLD, (
            p1_failures[0].fatal_cause or "存在待补充的同级场景验证或契约待完善项"
        )

    @staticmethod
    def _collect_p2_suggestions(
        llm_p2: tuple[str, ...],
        final_blades: list[BladeResult],
        repo_facts: RepoAuditFacts | None,
    ) -> tuple[str, ...]:
        """Aggregate deduplicated non-blocking P2 suggestions from LLM, warnings, and soft notes."""
        items: list[str] = list(llm_p2)
        if repo_facts is not None:
            for viol in repo_facts.incremental_violations:
                if viol.severity in (Severity.WARNING, Severity.INFO):
                    items.append(f"`{viol.path}:{viol.lineno}` [{viol.rule_name}] {viol.message}")
        for blade in final_blades:
            if blade.passed and blade.score < 1.0 and len(blade.observations) > 1:
                items.extend(blade.observations[1:])
        return normalize_p2_suggestions(items)

    def _resolve_llm_client(self, use_llm: bool | None) -> LlmReviewClient | None:
        """Determine whether to invoke semantic LLM review and return the client."""
        if use_llm is False:
            return None
        if self._llm_client is not None:
            return self._llm_client
        if self._config.llm_provider is not None:
            return LlmReviewClient(self._config)
        if use_llm is True:
            raise AdjudicationError(
                "Semantic LLM review requested (use_llm=True), but no llm_provider or llm_client is configured"
            )
        return None

    def _run_semantic_review(
        self,
        det_blades: list[BladeResult],
        prompt_bundle: Any,
        use_llm: bool | None,
    ) -> tuple[list[BladeResult], tuple[str, ...], bool]:
        """Run optional semantic LLM review and merge results Fail-Closed."""
        client = self._resolve_llm_client(use_llm)
        if client is None:
            return list(det_blades), (), False
        if isinstance(client, LlmReviewClient):
            llm_payload = client.review_payload(prompt_bundle)
            llm_blades = list(llm_payload.blades)
            llm_p2 = llm_payload.p2_suggestions
        else:
            llm_blades = client.review(prompt_bundle)
            llm_p2 = ()
        merged = list(
            merge_blade_evaluations(
                det_blades, llm_blades, strictness=self._config.strictness
            )
        )
        return merged, llm_p2, True

    def adjudicate(
        self,
        task_spec: str,
        pr_diff: str,
        context: ReviewContext | None = None,
        *,
        repo_root: str | Path | None = None,
        use_llm: bool | None = None,
    ) -> AdjudicationReport:
        """Run unanchored adjudication pipeline on task specification, diff, and optional repo/LLM."""
        if not pr_diff or not pr_diff.strip():
            raise AdjudicationError("Diff content cannot be empty (0 lines)")
        if not task_spec or not task_spec.strip():
            raise AdjudicationError("Task specification must be a non-empty string")

        baseline = self._modeler.model_baseline(task_spec, context)
        diff_blocks = split_diff_blocks(pr_diff)

        eff_repo_root = repo_root
        if eff_repo_root is None and context is not None:
            eff_repo_root = context.repo_root
        repo_facts: RepoAuditFacts | None = None
        if eff_repo_root is not None and self._config.enable_repo_analysis:
            repo_facts = collect_repo_audit_facts(
                eff_repo_root,
                diff_blocks,
                expected_removals=baseline.expected_removals,
                rule_config=self._rule_config,
            )

        det_blades = self._evaluator.evaluate(
            task_spec, pr_diff, baseline, repo_facts=repo_facts
        )
        prompt_bundle = build_review_prompt_bundle(
            task_spec=task_spec,
            pr_diff=pr_diff,
            baseline=baseline,
            det_blades=det_blades,
            config=self._config,
            context=context,
            repo_facts=repo_facts,
            repo_root=eff_repo_root,
        )
        final_blades, llm_p2, semantic_review_used = self._run_semantic_review(
            det_blades, prompt_bundle, use_llm
        )

        is_draft = (context is not None and context.is_draft) or parse_pr_contract(task_spec).is_draft
        verdict, fatal_cause = self._deduce_verdict(final_blades, is_draft=is_draft)
        p2_suggestions = self._collect_p2_suggestions(llm_p2, final_blades, repo_facts)
        created_at = datetime.now(timezone.utc).isoformat()
        llm_provider = self._config.llm_provider if semantic_review_used else None
        llm_model = self._config.llm_model if semantic_review_used else None
        markdown_output = self._formatter.format(
            task_spec=task_spec, pr_diff=pr_diff, baseline=baseline,
            blade_evaluations=final_blades, verdict=verdict, fatal_cause=fatal_cause,
            enforce_inverted_pyramid=self._config.enforce_inverted_pyramid,
            p2_suggestions=p2_suggestions,
        )
        structured_payload_json = self._formatter.format_json(
            task_spec=task_spec, pr_diff=pr_diff, baseline=baseline,
            blade_evaluations=final_blades, verdict=verdict, fatal_cause=fatal_cause,
            repo_facts=repo_facts, semantic_review_used=semantic_review_used,
            llm_provider=llm_provider, llm_model=llm_model,
            created_at=created_at, p2_suggestions=p2_suggestions,
        )
        return AdjudicationReport(
            verdict=verdict, fatal_cause=fatal_cause, blade_evaluations=tuple(final_blades),
            markdown_output=markdown_output, created_at=created_at,
            prompt_bundle_markdown=prompt_bundle.markdown,
            structured_payload_json=structured_payload_json,
            semantic_review_used=semantic_review_used,
            llm_provider=llm_provider, llm_model=llm_model,
            p2_suggestions=p2_suggestions,
        )
