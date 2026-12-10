"""Inverted pyramid, linear diagnostic, and structured JSON report generator aligned with specs/review_contract.md."""

from __future__ import annotations

from collections.abc import Sequence
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any

from harness.adjudication.diff_inspector import split_diff_blocks
from harness.adjudication.location_sanitizer import (
    append_location,
    collapse_inline_text,
    extract_blade_paths,
    normalize_p2_suggestions,
    resolve_pr_header,
    sanitize_file_uris,
)
from harness.foundation.types import BladeResult, BladeType, Verdict, resolve_blade_severity

if TYPE_CHECKING:
    from harness.adjudication.repo_audit import RepoAuditFacts

__all__ = ["InvertedPyramidFormatter", "normalize_p2_suggestions"]

_SEVERITY_PREFIX_RE = re.compile(r"^\[P[01]\]\s*")
_VERDICT_LABELS: dict[Verdict, str] = {
    Verdict.REJECT_REFACTOR: "`驳回重构`",
    Verdict.HOLD: "`暂缓合并`",
    Verdict.COMMENT: "`早期意见`",
    Verdict.MERGE: "`准予合并`",
}
_BLADE_NAMES: dict[BladeType, str] = {
    BladeType.ROOT_CAUSE: "维度一：根因定位",
    BladeType.ABSTRACTION_GRANULARITY: "维度二：抽象粒度",
    BladeType.EVOLUTION_THOROUGHNESS: "维度三：演进彻底性",
    BladeType.COMPLEXITY_ROI: "维度四：复杂度控制",
    BladeType.INDEPENDENT_VERIFICATION: "维度五：验证独立性",
}
_BLADE_TEST_GAPS: dict[BladeType, str] = {
    BladeType.ROOT_CAUSE: "补充覆盖源头公共层触发路径与作用域边界的定向回归测试",
    BladeType.ABSTRACTION_GRANULARITY: "补充同级兄弟场景的统一行为对照测试，验证无局部特判遗漏",
    BladeType.EVOLUTION_THOROUGHNESS: "补充旧路径清理与全仓调用方迁移后的闭环验证测试",
    BladeType.COMPLEXITY_ROI: "补充精简重构后的等价行为与边界条件定向测试",
    BladeType.INDEPENDENT_VERIFICATION: "补齐独立业务语义断言并推翻未披露篡改或永真同谋测试",
}


class InvertedPyramidFormatter:
    """Formats adjudication results into inverted pyramid, linear, or JSON review reports."""

    def format(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: Any,
        blade_evaluations: list[BladeResult],
        verdict: Verdict,
        fatal_cause: str,
        *,
        enforce_inverted_pyramid: bool = True,
        p2_suggestions: Sequence[str] = (),
        repo_root: str | Path | None = None,
        review_target: str = "",
    ) -> str:
        """Render markdown report in inverted pyramid or linear diagnostic layout."""
        diff_paths = tuple(dict.fromkeys(p for p, _ in split_diff_blocks(pr_diff) if p))
        verdict_label = _VERDICT_LABELS[verdict]
        failing_blades = [b for b in blade_evaluations if not b.passed]
        clean_p2 = normalize_p2_suggestions(p2_suggestions, repo_root=repo_root, diff_paths=diff_paths)
        safe_fatal = collapse_inline_text(
            sanitize_file_uris(fatal_cause, repo_root=repo_root, diff_paths=diff_paths)
        )
        h1_title, resolved_target = resolve_pr_header(review_target)

        if not enforce_inverted_pyramid:
            return self._format_linear(
                pr_diff=pr_diff,
                baseline=baseline,
                blade_evaluations=blade_evaluations,
                failing_blades=failing_blades,
                verdict=verdict,
                verdict_label=verdict_label,
                fatal_cause=safe_fatal,
                p2_suggestions=clean_p2,
                repo_root=repo_root,
                diff_paths=diff_paths,
                review_target=resolved_target,
            )

        lines: list[str] = [
            h1_title,
            f"- **审查对象**：{resolved_target}",
            f"- **评审结论**：{verdict_label}",
            f"- **核心结论**：{safe_fatal}",
            "",
            "## 1. 架构与路线评审",
            "",
        ]
        lines.extend(
            self._render_verdict_body(
                verdict=verdict,
                baseline=baseline,
                failing_blades=failing_blades,
                pr_diff=pr_diff,
                safe_fatal=safe_fatal,
                clean_p2=clean_p2,
                repo_root=repo_root,
                diff_paths=diff_paths,
            )
        )
        return sanitize_file_uris("\n".join(lines).strip(), repo_root=repo_root, diff_paths=diff_paths) + "\n"

    def _render_verdict_body(
        self,
        *,
        verdict: Verdict,
        baseline: Any,
        failing_blades: list[BladeResult],
        pr_diff: str,
        safe_fatal: str,
        clean_p2: tuple[str, ...],
        repo_root: str | Path | None,
        diff_paths: tuple[str, ...],
    ) -> list[str]:
        """Render verdict-specific body sections with zero numbering gaps."""
        lines: list[str] = []
        if verdict == Verdict.MERGE:
            lines.extend(["当前提交方案切中源头本质，启用的审查维度全面通过，已完整闭环。", ""])
            if clean_p2:
                lines.extend(self._render_p2_suggestions(clean_p2))
            return lines
        if verdict == Verdict.COMMENT:
            if failing_blades:
                lines.extend(self._render_approach_table(failing_blades))
            else:
                lines.extend(["当前处于 Draft 预审阶段，核心架构方向未发现明显偏差，可在转为 Ready 前继续完善实现与验证。", ""])
            if clean_p2:
                lines.extend(self._render_p2_suggestions(clean_p2))
            return lines
        if verdict == Verdict.REJECT_REFACTOR:
            table_blades = failing_blades or [
                BladeResult(
                    blade=BladeType.ROOT_CAUSE,
                    passed=False,
                    score=0.0,
                    fatal_cause=safe_fatal,
                    remediation="回归领域源头唯一事实来源（SSOT）实施重构",
                    severity="P0",
                    is_macro_route=True,
                )
            ]
            lines.extend(self._render_approach_table(table_blades))
            lines.extend(
                self._render_macro_rejection_evidence(
                    baseline, failing_blades, pr_diff, safe_fatal, repo_root=repo_root, diff_paths=diff_paths
                )
            )
            lines.extend(["## 2. 复审验收标准", ""])
            lines.extend(self._render_acceptance_criteria(failing_blades))
            return lines

        if failing_blades:
            lines.extend(self._render_approach_table(failing_blades))
        else:
            lines.extend(["当前方案主线方向成立，但存在需在合并前补齐的具体问题。", ""])
        lines.extend(["## 2. 阻断问题清单", ""])
        hold_blades = failing_blades or [
            BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=False,
                score=0.5,
                fatal_cause=f"[P1] {safe_fatal}",
                remediation="按架构契约补齐缺失项后再提交复审。",
                severity="P1",
            )
        ]
        lines.extend(self._render_blocking_items(hold_blades, pr_diff, repo_root=repo_root, diff_paths=diff_paths))
        lines.extend(["## 3. 复审验收标准", ""])
        lines.extend(self._render_acceptance_criteria(failing_blades))
        if clean_p2:
            lines.extend(self._render_p2_suggestions(clean_p2))
        return lines

    def _format_linear(
        self,
        *,
        pr_diff: str,
        baseline: Any,
        blade_evaluations: list[BladeResult],
        failing_blades: list[BladeResult],
        verdict: Verdict,
        verdict_label: str,
        fatal_cause: str,
        p2_suggestions: tuple[str, ...] = (),
        repo_root: str | Path | None = None,
        diff_paths: tuple[str, ...] = (),
        review_target: str = "本地变更",
    ) -> str:
        """Render linear blade-by-blade diagnostic report with verdict placed at the bottom."""
        lines: list[str] = ["# PR 诊断报告（线性展开模式）", "", "## 1. 分维度审查明细", ""]
        for b in blade_evaluations:
            dim = _BLADE_NAMES.get(b.blade, b.blade.value)
            status = "通过" if b.passed else "未通过"
            lines.append(f"### {dim}（{status}，score={b.score:.1f}）")
            for obs in b.observations:
                clean_obs = collapse_inline_text(sanitize_file_uris(obs, repo_root=repo_root, diff_paths=diff_paths))
                if clean_obs:
                    lines.append(f"- {clean_obs}")
            if not b.passed and b.fatal_cause:
                clean_cause = collapse_inline_text(
                    sanitize_file_uris(b.fatal_cause, repo_root=repo_root, diff_paths=diff_paths)
                )
                if clean_cause:
                    lines.append(f"- **阻断原因**：{clean_cause}")
            if not b.passed and b.remediation:
                clean_rem = collapse_inline_text(
                    sanitize_file_uris(b.remediation, repo_root=repo_root, diff_paths=diff_paths)
                )
                if clean_rem:
                    lines.append(f"- **修复建议**：{clean_rem}")
            lines.append("")

        if verdict == Verdict.REJECT_REFACTOR:
            lines.extend(["## 2. 宏观驳回证据", ""])
            lines.extend(
                self._render_macro_rejection_evidence(
                    baseline, failing_blades, pr_diff, fatal_cause, repo_root=repo_root, diff_paths=diff_paths
                )
            )
        elif verdict == Verdict.HOLD and failing_blades:
            lines.extend(["## 2. 阻断问题清单", ""])
            lines.extend(
                self._render_blocking_items(failing_blades, pr_diff, repo_root=repo_root, diff_paths=diff_paths)
            )
        if verdict in (Verdict.MERGE, Verdict.COMMENT, Verdict.HOLD) and p2_suggestions:
            lines.extend(self._render_p2_suggestions(p2_suggestions))

        lines.extend(
            [
                "## 最终裁决",
                f"- **审查对象**：{review_target}",
                f"- **评审结论**：{verdict_label}",
                f"- **核心结论**：{fatal_cause}",
            ]
        )
        return sanitize_file_uris("\n".join(lines).strip(), repo_root=repo_root, diff_paths=diff_paths) + "\n"

    @staticmethod
    def _serialize_repo_facts(
        repo_facts: RepoAuditFacts | None,
        *,
        repo_root: str | Path | None = None,
        diff_paths: Sequence[str] = (),
    ) -> dict[str, Any] | None:
        """Serialize optional RepoAuditFacts into a JSON-compatible dictionary."""
        if repo_facts is None:
            return None
        eff_root = repo_root if repo_root is not None else repo_facts.repo_root
        return {
            "repo_root": repo_facts.repo_root,
            "diff_paths": list(repo_facts.diff_paths),
            "deleted_files": list(repo_facts.deleted_files),
            "deleted_symbols": [{"path": p, "symbol": s} for p, s in repo_facts.deleted_symbols],
            "residual_references": [
                {"rel_path": r.rel_path, "lineno": r.lineno, "kind": r.kind, "symbol": r.symbol}
                for r in repo_facts.residual_references
            ],
            "sibling_modules": list(repo_facts.sibling_modules),
            "module_callers": [
                {"rel_path": c.rel_path, "lineno": c.lineno, "kind": c.kind, "symbol": c.symbol}
                for c in repo_facts.module_callers
            ],
            "incremental_violations": [
                {
                    "rule_name": v.rule_name,
                    "path": v.path,
                    "lineno": v.lineno,
                    "severity": v.severity.value,
                    "message": sanitize_file_uris(v.message, repo_root=eff_root, diff_paths=diff_paths),
                }
                for v in repo_facts.incremental_violations
            ],
            "index_truncated": repo_facts.index_truncated,
            "truncation_reason": repo_facts.truncation_reason,
            "scan_errors": list(repo_facts.scan_errors),
        }

    def format_json(
        self,
        *,
        task_spec: str,
        pr_diff: str,
        baseline: Any,
        blade_evaluations: list[BladeResult],
        verdict: Verdict,
        fatal_cause: str,
        repo_facts: RepoAuditFacts | None = None,
        semantic_review_used: bool = False,
        llm_provider: str | None = None,
        llm_model: str | None = None,
        created_at: str = "",
        p2_suggestions: Sequence[str] = (),
        repo_root: str | Path | None = None,
        review_target: str = "",
    ) -> str:
        """Serialize adjudication verdict, blades, baseline, and repo facts as JSON."""
        diff_paths = tuple(dict.fromkeys(p for p, _ in split_diff_blocks(pr_diff) if p))
        eff_root: str | Path | None = repo_root
        if eff_root is None and repo_facts is not None:
            eff_root = repo_facts.repo_root
        baseline_data = None
        if baseline is not None:
            baseline_data = {
                "task_goal": baseline.task_goal,
                "problem_type": baseline.problem_type,
                "expected_layer": baseline.expected_layer,
                "allowed_scopes": list(baseline.allowed_scopes),
                "sibling_scenarios": list(baseline.sibling_scenarios),
                "expected_removals": list(baseline.expected_removals),
                "contract_defects": list(baseline.contract_defects),
            }
        clean_p2 = normalize_p2_suggestions(p2_suggestions, repo_root=eff_root, diff_paths=diff_paths)
        _, resolved_target = resolve_pr_header(review_target)
        payload = {
            "review_target": resolved_target,
            "verdict": verdict.value,
            "verdict_label": _VERDICT_LABELS[verdict].strip("`"),
            "fatal_cause": sanitize_file_uris(fatal_cause, repo_root=eff_root, diff_paths=diff_paths),
            "semantic_review_used": semantic_review_used,
            "llm_provider": llm_provider,
            "llm_model": llm_model,
            "created_at": created_at,
            "baseline": baseline_data,
            "blades": [
                {
                    "blade": b.blade.value,
                    "passed": b.passed,
                    "severity": resolve_blade_severity(b),
                    "is_macro_route": b.is_macro_route,
                    "score": b.score,
                    "observations": [
                        sanitize_file_uris(obs, repo_root=eff_root, diff_paths=diff_paths)
                        for obs in b.observations
                    ],
                    "fatal_cause": (
                        sanitize_file_uris(b.fatal_cause, repo_root=eff_root, diff_paths=diff_paths)
                        if b.fatal_cause is not None
                        else None
                    ),
                    "remediation": (
                        sanitize_file_uris(b.remediation, repo_root=eff_root, diff_paths=diff_paths)
                        if b.remediation is not None
                        else None
                    ),
                }
                for b in blade_evaluations
            ],
            "repo_facts": self._serialize_repo_facts(repo_facts, repo_root=eff_root, diff_paths=diff_paths),
            "p2_suggestions": list(clean_p2),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    @staticmethod
    def _render_p2_suggestions(p2_suggestions: Sequence[str]) -> list[str]:
        """Render optional non-blocking P2 suggestions appendix for MERGE/COMMENT/HOLD verdicts."""
        return ["## 附：非阻断建议（P2）", "", *[f"- {item}" for item in p2_suggestions], ""]

    def _render_approach_table(self, failing_blades: list[BladeResult]) -> list[str]:
        """Render 3-column architecture route table per specs/review_contract.md."""
        rows: list[str] = ["| 评审维度 | 当前方案缺陷 | 建议重构方案 |", "| :--- | :--- | :--- |"]
        for b in failing_blades:
            dimension = _BLADE_NAMES.get(b.blade, b.blade.value)
            flaw = (collapse_inline_text(b.fatal_cause or "") or "违反架构设计准则").replace("|", "\\|")
            remediation = (collapse_inline_text(b.remediation or "") or "退回第一性原理从源头重构").replace(
                "|", "\\|"
            )
            rows.append(f"| **{dimension}** | {flaw} | {remediation} |")
        rows.append("")
        return rows

    @staticmethod
    def _extract_blade_location(
        blade: BladeResult,
        pr_diff: str,
        *,
        repo_root: str | Path | None = None,
        diff_paths: Sequence[str] = (),
    ) -> str:
        """Format extracted file paths for HOLD blocking item locations."""
        paths = extract_blade_paths(blade, pr_diff, repo_root=repo_root, diff_paths=diff_paths)
        return "、".join(f"`{path}`" for path in paths) if paths else "未定位到单一文件（见上述检查项）"

    def _render_macro_rejection_evidence(
        self,
        baseline: Any,
        failing_blades: list[BladeResult],
        pr_diff: str,
        fatal_cause: str,
        *,
        repo_root: str | Path | None = None,
        diff_paths: Sequence[str] = (),
    ) -> list[str]:
        """Render macro rejection evidence aligned with specs/review_contract.md."""
        remediations = list(
            dict.fromkeys(
                clean
                for b in failing_blades
                if b.remediation and (clean := collapse_inline_text(b.remediation))
            )
        )
        simpler_core = "；".join(remediations) if remediations else "回归领域源头唯一事实来源（SSOT）实施统一抽象重构"
        expected_layer = collapse_inline_text(baseline.expected_layer) if (baseline is not None and baseline.expected_layer) else ""
        if baseline is not None and expected_layer and expected_layer != "foundation/domain":
            ideal = collapse_inline_text(baseline.ideal_approach)
            simpler_plan = f"收口至 `{expected_layer}`（{ideal}）：{simpler_core}"
        else:
            simpler_plan = simpler_core

        clean_headline = _SEVERITY_PREFIX_RE.sub("", collapse_inline_text(fatal_cause)).strip()
        cost_items: list[str] = []
        paths: list[str] = []
        for b in failing_blades:
            for p in extract_blade_paths(b, pr_diff, repo_root=repo_root, diff_paths=diff_paths):
                append_location(paths, p)
            for obs in b.observations:
                if (cleaned := collapse_inline_text(obs)) and cleaned != clean_headline and cleaned not in cost_items:
                    cost_items.append(cleaned)
        if not cost_items:
            dims = list(dict.fromkeys(_BLADE_NAMES.get(b.blade, b.blade.value) for b in failing_blades))
            cost_items.append(
                f"原方案在 {'、'.join(dims)} 偏离源头抽象边界，直接合入将放大后续同级场景维护与演进返工代价"
                if dims
                else "原方案偏离核心架构边界，继续沿现有路线修补将显著增加维护与演进代价"
            )

        path_display = "、".join(f"`{p}`" for p in paths) if paths else "未定位到单一文件（见上述检查项）"
        return [
            "- **宏观驳回证据**：",
            f"  - **更简等价方案草图**：{simpler_plan}",
            f"  - **原方案代价对比**：{'；'.join(cost_items)}",
            f"  - **涉及路径**：{path_display}",
            "",
        ]

    def _render_blocking_items(
        self,
        failing_blades: list[BladeResult],
        pr_diff: str,
        *,
        repo_root: str | Path | None = None,
        diff_paths: Sequence[str] = (),
    ) -> list[str]:
        """Render P0 -> P1 ordered blocking items with all 5 mandatory sub-keys."""
        items: list[str] = []
        ordered = sorted(failing_blades, key=lambda b: 0 if resolve_blade_severity(b) == "P0" else 1)
        p0_count = p1_count = 0
        for b in ordered:
            if resolve_blade_severity(b) == "P0":
                p0_count += 1
                tag = f"[P0-{p0_count}]"
            else:
                p1_count += 1
                tag = f"[P1-{p1_count}]"
            location = self._extract_blade_location(b, pr_diff, repo_root=repo_root, diff_paths=diff_paths)
            raw_cause = collapse_inline_text(b.fatal_cause or "")
            title = _SEVERITY_PREFIX_RE.sub("", raw_cause).strip() or f"{b.blade.value} 违规"
            dim_name = _BLADE_NAMES.get(b.blade, b.blade.value)
            observed = "；".join(clean for o in b.observations if (clean := collapse_inline_text(o)))
            remediation = collapse_inline_text(b.remediation or "") or "按领域规范在源头完成修复与闭环"
            contrast = (
                f"预期满足`{dim_name}`闭环要求；实测发现：{observed}。"
                if observed
                else f"预期满足`{dim_name}`闭环要求；当前实现触发阻断：{title}。"
            )
            test_gap = _BLADE_TEST_GAPS.get(b.blade, "补充覆盖触发路径、同级场景与边界条件的独立验证测试")
            gap_line = f"{test_gap}（针对 {location}）" if location.startswith("`") else test_gap
            items.extend(
                [
                    f"### {tag} {title}",
                    "",
                    f"- **代码位置**：{location}",
                    f"- **问题本质**：命中`{dim_name}`，{observed or title}",
                    f"- **复现对比**：{contrast}",
                    f"- **修复方案**：{remediation}",
                    f"- **测试缺口**：{gap_line}",
                    "",
                ]
            )
        return items

    @staticmethod
    def _render_acceptance_criteria(failing_blades: list[BladeResult]) -> list[str]:
        """Render deduplicated checklist re-review acceptance criteria."""
        criteria: list[str] = []
        seen: set[str] = set()
        for b in failing_blades:
            remediation = collapse_inline_text(b.remediation or "") or f"修正 {b.blade.value} 问题"
            if remediation not in seen:
                seen.add(remediation)
                criteria.append(f"- [ ] **{remediation}**：消除对应阻断项并完成源头闭环验证。")
        criteria.append("- [ ] **独立实证与复审反审通过**：补充触发与同级场景定向验证，且新增/修改风险单元无边界回归。")
        criteria.append("")
        return criteria
