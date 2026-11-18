"""Inverted pyramid report generator aligned with specs/review_contract.md."""

from __future__ import annotations

import re
from typing import Any

from harness.adjudication.diff_inspector import split_diff_blocks
from harness.foundation.types import BladeResult, BladeType, Verdict


_LOCATION_PATH_RE = re.compile(
    r"`([\w.\-/]+(?:/[\w.\-/]*|\.[A-Za-z][A-Za-z0-9]{0,7}))`"
    r"|(?<![\w./\-])([\w.\-]+(?:/[\w.\-]+)+\.[A-Za-z][A-Za-z0-9]{0,7})(?![\w./\-])"
)


def _is_path_boundary_char(ch: str, adjacent_path_ch: str) -> bool:
    """Return True when ch acts as a valid delimiter next to adjacent_path_ch."""
    if ch in "_./-":
        return False
    if ch.isascii() and ch.isalnum():
        return False
    if not adjacent_path_ch.isascii() and ch.isalnum():
        return False
    return True


def _text_mentions_diff_path(text: str, diff_path: str) -> bool:
    """Return True when text references diff_path on valid word/path boundaries."""
    if not diff_path or diff_path not in text:
        return False
    start = 0
    path_len = len(diff_path)
    text_len = len(text)
    while True:
        idx = text.find(diff_path, start)
        if idx == -1:
            return False
        left_ok = idx == 0 or _is_path_boundary_char(text[idx - 1], diff_path[0])
        right_idx = idx + path_len
        right_ok = right_idx == text_len or _is_path_boundary_char(
            text[right_idx], diff_path[-1]
        )
        if left_ok and right_ok:
            return True
        start = idx + 1


class InvertedPyramidFormatter:
    """Formats adjudication results into formal inverted pyramid review reports."""

    def format(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: Any,
        blade_evaluations: list[BladeResult],
        verdict: Verdict,
        fatal_cause: str,
    ) -> str:
        """Render markdown report with verdict and summary in the opening lines."""
        verdict_label = self._get_verdict_label(verdict)
        failing_blades = [b for b in blade_evaluations if not b.passed]

        lines: list[str] = [
            "# PR 审查报告",
            f"- **评审结论**：{verdict_label}",
            f"- **核心结论**：{fatal_cause}",
            "",
            "## 1. 架构与路线评审",
            "",
        ]

        if failing_blades:
            lines.extend(self._render_approach_table(failing_blades))
        else:
            lines.append(
                "当前提交方案切中源头本质，五个评审维度（根因定位、抽象粒度、演进彻底性、复杂度控制、验证独立性）全面通过，已完整闭环。"
            )
            lines.append("")

        if verdict != Verdict.MERGE or failing_blades:
            lines.append("## 2. 阻断问题清单")
            lines.append("")
            if failing_blades:
                lines.extend(self._render_blocking_items(failing_blades, pr_diff))
            else:
                lines.append(
                    f"### [P1-1] {fatal_cause}"
                )
                lines.append("")
                lines.append("- **代码位置**：待整改模块核心变更点")
                lines.append(f"- **问题本质**：{fatal_cause}")
                lines.append(
                    "- **复现对比**：预期满足审查闭环标准，当前存在未解除的阻断条件。"
                )
                lines.append("- **修复方案**：按架构契约完成源头修复与验证闭环。")
                lines.append(
                    "- **测试缺口**：需补充触发场景与同级场景的独立验证。"
                )
                lines.append("")

            lines.append("## 3. 复审验收标准")
            lines.append("")
            lines.extend(self._render_acceptance_criteria(failing_blades))

        return "\n".join(lines).strip() + "\n"

    @staticmethod
    def _get_verdict_label(verdict: Verdict) -> str:
        """Return backticked verdict label per specs/review_contract.md."""
        if verdict == Verdict.REJECT_REFACTOR:
            return "`驳回重构`"
        if verdict == Verdict.HOLD:
            return "`暂缓合并`"
        return "`准予合并`"

    @staticmethod
    def _is_p0_blade(blade_res: BladeResult) -> bool:
        """Determine whether a failing blade represents a P0 blocker."""
        return bool(
            blade_res.blade
            in (BladeType.ROOT_CAUSE, BladeType.ABSTRACTION_GRANULARITY)
            or (blade_res.fatal_cause and "P0" in blade_res.fatal_cause)
            or blade_res.score == 0.0
        )

    def _render_approach_table(self, failing_blades: list[BladeResult]) -> list[str]:
        """Render 3-column architecture route table per specs/review_contract.md §5."""
        rows: list[str] = [
            "| 评审维度 | 当前方案缺陷 | 建议重构方案 |",
            "| :--- | :--- | :--- |",
        ]
        blade_names = {
            BladeType.ROOT_CAUSE: "维度一：根因定位",
            BladeType.ABSTRACTION_GRANULARITY: "维度二：抽象粒度",
            BladeType.EVOLUTION_THOROUGHNESS: "维度三：演进彻底性",
            BladeType.COMPLEXITY_ROI: "维度四：复杂度控制",
            BladeType.INDEPENDENT_VERIFICATION: "维度五：验证独立性",
        }
        for b in failing_blades:
            dimension = blade_names.get(b.blade, b.blade.value)
            flaw = b.fatal_cause or "违反架构设计准则"
            remediation = b.remediation or "退回第一性原理从源头重构"
            rows.append(f"| **{dimension}** | {flaw} | {remediation} |")
        rows.append("")
        return rows

    @staticmethod
    def _extract_blade_location(blade: BladeResult, pr_diff: str) -> str:
        """Extract specific offending file paths from blade diagnostics or single-file diff."""
        diff_files = list(dict.fromkeys(p for p, _ in split_diff_blocks(pr_diff) if p))
        sorted_diff_files = sorted(diff_files, key=len, reverse=True)
        extracted: list[str] = []
        for text in (blade.fatal_cause or "", *blade.observations):
            for match in _LOCATION_PATH_RE.finditer(text):
                backticked = (match.group(1) or "").strip()
                if backticked and backticked not in extracted:
                    extracted.append(backticked)
            for diff_path in sorted_diff_files:
                if diff_path in extracted or any(diff_path in ext for ext in extracted):
                    continue
                if _text_mentions_diff_path(text, diff_path):
                    extracted.append(diff_path)
            for match in _LOCATION_PATH_RE.finditer(text):
                bare = (match.group(2) or "").strip()
                if (
                    bare
                    and bare not in extracted
                    and not any(dp in bare for dp in extracted)
                ):
                    extracted.append(bare)
        if extracted:
            return "、".join(f"`{path}`" for path in extracted)

        if len(diff_files) == 1:
            return f"`{diff_files[0]}`"
        return "待整改模块核心变更点"

    def _render_blocking_items(
        self,
        failing_blades: list[BladeResult],
        pr_diff: str,
    ) -> list[str]:
        """Render P0 -> P1 ordered blocking items with all five mandatory fields."""
        items: list[str] = []
        ordered = sorted(
            failing_blades,
            key=lambda b: 0 if self._is_p0_blade(b) else 1,
        )

        p0_count = 0
        p1_count = 0
        for b in ordered:
            if self._is_p0_blade(b):
                p0_count += 1
                tag = f"[P0-{p0_count}]"
            else:
                p1_count += 1
                tag = f"[P1-{p1_count}]"

            location = self._extract_blade_location(b, pr_diff)

            raw_title = b.fatal_cause or f"{b.blade.value} 违规"
            title = (
                raw_title[4:].strip() if raw_title.startswith("[P0]") else raw_title
            )
            observed = (
                "；".join(b.observations)
                if b.observations
                else "当前变更违反架构或协议闭环要求"
            )
            remediation = b.remediation or "按领域规范在源头重构为通用抽象"

            items.append(f"### {tag} {title}")
            items.append("")
            items.append(f"- **代码位置**：{location}")
            items.append(f"- **问题本质**：{title}")
            items.append(
                f"- **复现对比**：在当前变更输入下，预期在唯一事实源头闭环且同级场景一致生效；实际表现为：{observed}。"
            )
            items.append(f"- **修复方案**：{remediation}")
            items.append(
                "- **测试缺口**：需补充触发场景与同级场景的独立验证，并推翻任何保护错误特判或假协议的毒药测试。"
            )
            items.append("")

        return items

    @staticmethod
    def _render_acceptance_criteria(failing_blades: list[BladeResult]) -> list[str]:
        """Render checklist re-review acceptance criteria."""
        criteria: list[str] = []
        for b in failing_blades:
            remediation = b.remediation or f"修正 {b.blade.value} 问题"
            criteria.append(f"- [ ] **{remediation}**：彻底消除阻断项并完成源头闭环验证。")
        criteria.append(
            "- [ ] **独立实证与新代码反审通过**：补充触发场景与同级场景定向测试，且修补新引入代码通过外部协议、词法变体、路径坐标系与状态四态实查。"
        )
        criteria.append("")
        return criteria
