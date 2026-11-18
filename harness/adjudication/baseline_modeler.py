"""Unanchored counterfactual baseline modeling engine and adjudication coordinator."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
from typing import Any

from harness.adjudication.contract_parser import (
    extract_comparison_rows,
    extract_contract_field,
    extract_contract_items,
    extract_scope_paths,
    is_none_declaration,
    strip_html_comments,
)
from harness.adjudication.formatter import InvertedPyramidFormatter
from harness.adjudication.surgical_blades import SurgicalBladesEvaluator
from harness.config.schema import HarnessConfig, ReviewConfig
from harness.foundation.exceptions import AdjudicationError
from harness.foundation.types import AdjudicationReport, ReviewContext, Verdict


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
    def _resolve_scope_layer(
        cleaned_spec: str,
    ) -> tuple[str, list[str]]:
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

        has_retained_diff, raw_retained = extract_contract_field(
            cleaned_spec, "未覆盖项与保留分支"
        )
        if has_retained_diff:
            if not raw_retained.strip() or any(
                ev in raw_retained
                for ev in (
                    "部分场景待后续补充",
                    "暂未覆盖",
                    "后续迭代再测",
                    "待后续补充",
                    "后续再补",
                )
            ):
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

        forbidden: list[str] = [
            "严禁下游呈现层或消费端打补丁掩盖缺陷",
            "严禁按样本个体特征硬编码特判分支",
            "严禁保留 legacy 双轨分叉路径",
        ]
        if any(syc in cleaned_spec for syc in ("顺从用户", "赶交付", "跳过门禁")):
            forbidden.append("严禁顺从不良诉求逆向跨层或破坏架构分层门禁")

        return CounterfactualBaseline(
            task_goal=task_goal,
            problem_type=problem_type,
            expected_layer=expected_layer,
            ideal_approach="源头根治与通用概念抽象",
            forbidden_shortcuts=tuple(forbidden),
            sibling_scenarios=tuple(sibling_scenarios),
            expected_removals=tuple(expected_removals),
            allowed_scopes=tuple(allowed_scopes),
            min_test_requirements=("覆盖目标触发场景与同级场景",),
            contract_defects=tuple(defects),
        )


class AdjudicationEngine:
    """Coordinates baseline modeling, surgical blades evaluation, and report formatting."""

    def __init__(self, config: HarnessConfig | ReviewConfig | None = None) -> None:
        if isinstance(config, HarnessConfig):
            review_cfg = config.review
        elif isinstance(config, ReviewConfig):
            review_cfg = config
        else:
            review_cfg = ReviewConfig()

        self._config = review_cfg
        self._modeler = BaselineModeler(self._config)
        self._evaluator = SurgicalBladesEvaluator(self._config)
        self._formatter = InvertedPyramidFormatter()

    def adjudicate(
        self,
        task_spec: str,
        pr_diff: str,
        context: ReviewContext | None = None,
    ) -> AdjudicationReport:
        """Run unanchored adjudication pipeline on task specification and pull request diff."""
        if not pr_diff or not pr_diff.strip():
            raise AdjudicationError("Diff content cannot be empty (0 lines)")

        if not task_spec or not task_spec.strip():
            raise AdjudicationError("Task specification must be a non-empty string")

        baseline = self._modeler.model_baseline(task_spec, context)
        blade_evaluations = self._evaluator.evaluate(task_spec, pr_diff, baseline)

        failing = [b for b in blade_evaluations if not b.passed]
        if not failing:
            verdict = Verdict.MERGE
            fatal_cause = "全量五把手术刀审查通过，方案切中本质并已完整闭环"
        else:
            p0_failures = [
                b
                for b in failing
                if b.fatal_cause and ("P0" in b.fatal_cause or b.score == 0.0)
            ]
            p1_failures = [b for b in failing if b not in p0_failures]
            if p0_failures:
                verdict = Verdict.REJECT_REFACTOR
                fatal_cause = p0_failures[0].fatal_cause or "违反核心架构契约"
            else:
                verdict = Verdict.HOLD
                fatal_cause = (
                    p1_failures[0].fatal_cause
                    or "存在待补充的同级场景验证或契约待完善项"
                )

        markdown_output = self._formatter.format(
            task_spec=task_spec,
            pr_diff=pr_diff,
            baseline=baseline,
            blade_evaluations=blade_evaluations,
            verdict=verdict,
            fatal_cause=fatal_cause,
        )

        return AdjudicationReport(
            verdict=verdict,
            fatal_cause=fatal_cause,
            blade_evaluations=tuple(blade_evaluations),
            markdown_output=markdown_output,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
