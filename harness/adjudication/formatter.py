"""Inverted pyramid report generator for pull request adjudication."""

from __future__ import annotations

from typing import Any

from harness.foundation.types import BladeResult, BladeType, Verdict


class InvertedPyramidFormatter:
    """Formats adjudication results into inverted pyramid review reports."""

    def format(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: Any,
        blade_evaluations: list[BladeResult],
        verdict: Verdict,
        fatal_cause: str,
    ) -> str:
        """Render markdown report with verdict and fatal cause in the first three lines."""
        verdict_badge = self._get_verdict_badge(verdict)

        lines: list[str] = [
            "# PR 审查报告",
            f"> - **最终裁决**：{verdict_badge}",
            f"> - **一句话总结**：{fatal_cause}",
            "",
            "---",
            "",
            "## 1. 做法审视：这样做真的对吗？",
            "",
        ]

        failing_blades = [b for b in blade_evaluations if not b.passed]
        if failing_blades:
            lines.extend(self._render_approach_table(failing_blades))
        else:
            lines.append(
                "当前提交方案切中本质，五把手术刀（根因、抽象、破立、复杂度、验证）全面通过，已完整闭环。"
            )
            lines.append("")

        lines.extend(["---", ""])
        lines.append("## 2. 必改阻断项（按 P0/P1 严重度排序，无阻断则省略本节）")
        lines.append("")

        if failing_blades:
            lines.extend(self._render_blocking_items(failing_blades))
        else:
            lines.append("无阻断项。所有必改项与架构契约均已满足。")
            lines.append("")

        lines.extend(["---", ""])
        lines.append("## 3. 复审验收标准（改完满足这几条即可过）")
        lines.append("")
        lines.extend(self._render_acceptance_criteria(failing_blades))

        return "\n".join(lines).strip() + "\n"

    def _get_verdict_badge(self, verdict: Verdict) -> str:
        """Return formatted badge string for given verdict."""
        if verdict == Verdict.REJECT_REFACTOR:
            return "🔴 **驳回重构（方向错误）**"
        if verdict == Verdict.HOLD:
            return "🟡 **暂不合并（存在架构断层或更优解需返工）**"
        return "🟢 **直接合并（做法正确且已闭环）**"

    def _render_approach_table(self, failing_blades: list[BladeResult]) -> list[str]:
        """Render markdown comparison table for failing blades."""
        rows: list[str] = [
            "| 审视维度 | 当前 PR 的做法（症结所在） | 更优解法（应该怎么做） |",
            "| :--- | :--- | :--- |",
        ]
        blade_names = {
            BladeType.ROOT_CAUSE: "根因定位审视",
            BladeType.ABSTRACTION_GRANULARITY: "抽象粒度审视",
            BladeType.EVOLUTION_THOROUGHNESS: "破立演进审视",
            BladeType.COMPLEXITY_ROI: "复杂度代价审视",
            BladeType.INDEPENDENT_VERIFICATION: "验证独立性审视",
        }
        for b in failing_blades:
            dimension = blade_names.get(b.blade, b.blade.value)
            flaw = b.fatal_cause or "违反架构设计准则"
            remediation = b.remediation or "退回第一性原理重构"
            rows.append(f"| **{dimension}** | {flaw} | {remediation} |")
        rows.append("")
        return rows

    def _render_blocking_items(self, failing_blades: list[BladeResult]) -> list[str]:
        """Render detailed P0 and P1 blocking issue sections."""
        items: list[str] = []
        p0_count = 0
        p1_count = 0

        for b in failing_blades:
            is_p0 = b.blade in (
                BladeType.ROOT_CAUSE,
                BladeType.ABSTRACTION_GRANULARITY,
            ) or (b.fatal_cause and "P0" in b.fatal_cause)

            if is_p0:
                p0_count += 1
                tag = f"🔴 [P0-{p0_count}]"
            else:
                p1_count += 1
                tag = f"🟡 [P1-{p1_count}]"

            raw_title = b.fatal_cause or f"{b.blade.value} 违规"
            title = raw_title[4:].strip() if raw_title.startswith("[P0]") else raw_title
            items.append(f"### {tag} {title}")
            items.append("")
            items.append("- **代码位置**：待整改模块核心变更点")
            items.append(f"- **问题本质（为什么错）**：{title}")
            remediation = b.remediation or "按领域规范重构为通用抽象"
            items.append(f"- **应该怎么改**：{remediation}")
            items.append("- **对应测试缺口**：需补充同级兄弟场景验证，杜绝毒药测试")
            items.append("")

        return items

    def _render_acceptance_criteria(
        self, failing_blades: list[BladeResult]
    ) -> list[str]:
        """Render numbered acceptance checklist."""
        if not failing_blades:
            return ["1. 保持当前测试与架构规范全绿即可合入。", ""]

        criteria: list[str] = []
        idx = 1
        for b in failing_blades:
            remediation = b.remediation or f"修正 {b.blade.value} 问题"
            criteria.append(f"{idx}. **{remediation}**：彻底消除阻断项并闭环验证。")
            idx += 1
        criteria.append(
            f"{idx}. **全量测试通过**：补充触发场景与兄弟场景测试，确保独立验证通过。"
        )
        criteria.append("")
        return criteria
