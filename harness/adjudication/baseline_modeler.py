"""Unanchored counterfactual baseline modeling engine and adjudication coordinator."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
from typing import Any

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

    def _extract_table_data(self, text: str, keyword: str) -> tuple[bool, list[str]]:
        """Extract data rows from a markdown table containing keyword in header, section, or row key."""
        lines = text.splitlines()

        # Pass 1: Scan for vertical key-value table row (| **Key** | Value |)
        in_table = False
        header_seen = False
        divider_seen = False

        for line in lines:
            stripped = line.strip()
            if not stripped.startswith("|"):
                in_table = False
                header_seen = False
                divider_seen = False
                continue

            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if not header_seen:
                header_seen = True
                in_table = True
                continue
            if not divider_seen:
                if re.match(r"^[\s\-:]+(\|[\s\-:]+)*$", "|".join(cells)):
                    divider_seen = True
                    continue

            if divider_seen and len(cells) >= 2:
                key_cell = cells[0].replace("*", "").replace("_", "").strip()
                if keyword in key_cell:
                    val_text = ", ".join(c for c in cells[1:] if c).strip()
                    val_text = val_text.replace("<br>", "\n").replace("<br/>", "\n")
                    items: list[str] = []
                    for sub in val_text.splitlines():
                        sub = sub.strip().lstrip("-* ").strip()
                        if (
                            sub
                            and sub not in ("无", "暂无", "无。", "none", "None", "-")
                            and not sub.startswith("完整列出")
                            and not sub.startswith("明确指出")
                        ):
                            for part in sub.split(","):
                                p = part.strip()
                                if (
                                    p
                                    and p
                                    not in ("无", "暂无", "无。", "none", "None", "-")
                                    and not p.startswith("完整列出")
                                    and not p.startswith("明确指出")
                                ):
                                    items.append(p)
                    return True, items

        # Pass 2: Horizontal table matching
        in_table = False
        header_seen = False
        divider_seen = False
        rows: list[str] = []

        for line in lines:
            stripped = line.strip()
            if keyword in stripped and not in_table:
                in_table = True
                if stripped.startswith("|"):
                    header_seen = True
                continue

            if in_table:
                if stripped.startswith("#"):
                    break
                if not stripped.startswith("|"):
                    if header_seen and divider_seen:
                        break
                    continue
                if not header_seen:
                    header_seen = True
                    continue
                if not divider_seen:
                    if re.match(r"^\|[\s\-:]+(\|[\s\-:]+)*\|?$", stripped):
                        divider_seen = True
                        continue
                cells = [c.strip() for c in stripped.strip("|").split("|")]
                row_val = ", ".join(c for c in cells if c)
                if row_val:
                    rows.append(row_val)

        return (header_seen and divider_seen), rows

    def model_baseline(
        self,
        task_spec: str,
        context: ReviewContext | None = None,
    ) -> CounterfactualBaseline:
        """Construct counterfactual design baseline unanchored from submission diff."""
        if not task_spec or not task_spec.strip():
            raise AdjudicationError("Task specification must be a non-empty string")

        lines = [
            line.strip() for line in task_spec.strip().splitlines() if line.strip()
        ]
        task_goal = lines[0].lstrip("#").strip() if lines else "未命名任务"

        defects: list[str] = []
        allowed_scopes: list[str] = []
        sibling_scenarios: list[str] = []

        # Parse allowed scopes table
        has_scope_table, scope_rows = self._extract_table_data(
            task_spec, "允许修改的文件范围"
        )
        if not has_scope_table:
            has_scope_table, scope_rows = self._extract_table_data(
                task_spec, "应修改的公共层"
            )
        if has_scope_table and scope_rows:
            for r in scope_rows:
                allowed_scopes.extend(s.strip() for s in r.split(",") if s.strip())

        # Parse sibling scenarios table
        has_sibling_table, sibling_rows = self._extract_table_data(
            task_spec, "必须一并接通的兄弟场景"
        )
        if has_sibling_table:
            if not sibling_rows:
                defects.append("必须一并接通的兄弟场景为空")
            else:
                sibling_scenarios.extend(sibling_rows)

        if "诚信交底" in task_spec:
            if any(
                ev in task_spec
                for ev in ("部分场景待后续补充", "暂未覆盖", "后续迭代再测")
            ):
                defects.append("PR 诚信交底存在逃避或未闭环描述")

        if any(kw in task_spec for kw in ("熔断停手", "stop-loss", "止损")):
            details_match = re.search(
                r"<details>[\s\S]*?<summary>[^<]*反例[^<]*</summary>([\s\S]*?)</details>",
                task_spec,
            )
            if details_match:
                inner_content = details_match.group(1).strip()
                if not inner_content or "```" not in inner_content:
                    defects.append("熔断停手汇报未提供最小复现反例代码")
            else:
                defects.append("熔断停手汇报未提供最小复现反例代码")

        forbidden: list[str] = [
            "严禁下游呈现层或消费端打补丁掩盖缺陷",
            "严禁按样本个体特征硬编码特判分支",
            "严禁保留 legacy 双轨分叉路径",
        ]
        if any(syc in task_spec for syc in ("顺从用户", "赶交付", "跳过门禁")):
            forbidden.append("严禁顺从不良诉求逆向跨层或破坏架构分层门禁")

        return CounterfactualBaseline(
            task_goal=task_goal,
            problem_type="general_domain",
            expected_layer="foundation/domain",
            ideal_approach="源头根治与通用概念抽象",
            forbidden_shortcuts=tuple(forbidden),
            sibling_scenarios=tuple(sibling_scenarios),
            expected_removals=(),
            allowed_scopes=tuple(allowed_scopes),
            min_test_requirements=("覆盖目标触发场景与同级兄弟场景",),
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
