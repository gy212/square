"""Inverted pyramid and structured JSON report generator aligned with specs/review_contract.md."""

from __future__ import annotations

from collections.abc import Sequence
import json
import re
from typing import TYPE_CHECKING, Any

from harness.adjudication.diff_inspector import split_diff_blocks
from harness.foundation.types import (
    BladeResult,
    BladeType,
    Verdict,
    resolve_blade_severity,
)

if TYPE_CHECKING:
    from harness.adjudication.repo_audit import RepoAuditFacts


_LOCATION_PATH_RE = re.compile(
    r"`([\w.\-/]+(?:/[\w.\-/]*|\.[A-Za-z][A-Za-z0-9]{0,7}))`"
    r"|(?<![\w./\-])([\w.\-]+(?:/[\w.\-]+)+\.[A-Za-z][A-Za-z0-9]{0,7})(?![\w./\-])"
)
_FILE_URI_LINK_RE = re.compile(r"\[([^\]]+)\]\(file:///[^)]+\)")
_FILE_URI_RAW_RE = re.compile(r"file:///+([^\s)\]`\"'>]+)")
_SEVERITY_PREFIX_RE = re.compile(r"^\[P[01]\]\s*")
_BLADE_NAMES: dict[BladeType, str] = {
    BladeType.ROOT_CAUSE: "维度一：根因定位",
    BladeType.ABSTRACTION_GRANULARITY: "维度二：抽象粒度",
    BladeType.EVOLUTION_THOROUGHNESS: "维度三：演进彻底性",
    BladeType.COMPLEXITY_ROI: "维度四：复杂度控制",
    BladeType.INDEPENDENT_VERIFICATION: "维度五：验证独立性",
}


def _sanitize_file_uris(text: str) -> str:
    """Replace any local file:/// links with clean repo-relative text."""
    no_links = _FILE_URI_LINK_RE.sub(r"`\1`", text)
    return _FILE_URI_RAW_RE.sub(r"\1", no_links)


def normalize_p2_suggestions(p2_suggestions: Sequence[str]) -> tuple[str, ...]:
    """Sanitize file:/// URIs and deduplicate non-empty P2 suggestions preserving order."""
    return tuple(
        dict.fromkeys(
            cleaned
            for item in p2_suggestions
            if (cleaned := _sanitize_file_uris(item.strip()).strip())
        )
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
    ) -> str:
        """Render markdown report in inverted pyramid or linear diagnostic layout."""
        verdict_label = self._get_verdict_label(verdict)
        failing_blades = [b for b in blade_evaluations if not b.passed]
        clean_p2 = normalize_p2_suggestions(p2_suggestions)
        safe_fatal = _sanitize_file_uris(fatal_cause)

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
            )

        lines: list[str] = [
            "# PR 审查报告",
            f"- **评审结论**：{verdict_label}",
            f"- **核心结论**：{safe_fatal}",
        ]
        if verdict == Verdict.REJECT_REFACTOR:
            primary_direction = self._extract_primary_remediation(failing_blades)
            if primary_direction:
                lines.append(f"- **核心整改方向**：{primary_direction}")

        lines.extend(["", "## 1. 架构与路线评审", ""])

        if verdict == Verdict.MERGE:
            lines.append("当前提交方案切中源头本质，启用的审查维度全面通过，已完整闭环。")
            lines.append("")
            if clean_p2:
                lines.extend(self._render_p2_suggestions(clean_p2))
        elif verdict == Verdict.COMMENT:
            if failing_blades:
                lines.extend(self._render_approach_table(failing_blades))
            else:
                lines.append(
                    "当前处于 Draft 预审阶段，核心架构方向未发现明显偏差，可在转为 Ready 前继续完善实现与验证。"
                )
                lines.append("")
            if clean_p2:
                lines.append("- **早期方向参考**：")
                for suggestion in clean_p2:
                    lines.append(f"  - {suggestion}")
                lines.append("")
        elif verdict == Verdict.REJECT_REFACTOR:
            if failing_blades:
                lines.extend(self._render_approach_table(failing_blades))
            lines.extend(
                self._render_macro_rejection_evidence(
                    baseline, failing_blades, pr_diff, safe_fatal
                )
            )
            lines.append("## 3. 复审验收标准")
            lines.append("")
            lines.extend(self._render_acceptance_criteria(failing_blades))
        else:
            if failing_blades:
                lines.extend(self._render_approach_table(failing_blades))
            else:
                lines.append("当前方案主线方向成立，但存在需在合并前补齐的具体问题。")
                lines.append("")
            lines.append("## 2. 阻断问题清单")
            lines.append("")
            if failing_blades:
                lines.extend(self._render_blocking_items(failing_blades, pr_diff))
            else:
                lines.append(f"### [P1-1] {safe_fatal}")
                lines.append("")
                lines.append(f"- **问题本质**：{safe_fatal}")
                lines.append("- **修复方案**：按架构契约补齐缺失项后再提交复审。")
                lines.append("")
            lines.append("## 3. 复审验收标准")
            lines.append("")
            lines.extend(self._render_acceptance_criteria(failing_blades))

        return _sanitize_file_uris("\n".join(lines).strip()) + "\n"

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
    ) -> str:
        """Render linear blade-by-blade diagnostic report with verdict placed at the bottom."""
        lines: list[str] = ["# PR 诊断报告（线性展开模式）", "", "## 1. 分维度审查明细", ""]
        for b in blade_evaluations:
            dim = _BLADE_NAMES.get(b.blade, b.blade.value)
            status = "通过" if b.passed else "未通过"
            lines.append(f"### {dim}（{status}，score={b.score:.1f}）")
            if b.observations:
                for obs in b.observations:
                    lines.append(f"- {_sanitize_file_uris(obs)}")
            if not b.passed and b.fatal_cause:
                lines.append(f"- **阻断原因**：{_sanitize_file_uris(b.fatal_cause)}")
            if not b.passed and b.remediation:
                lines.append(f"- **修复建议**：{_sanitize_file_uris(b.remediation)}")
            lines.append("")

        if verdict == Verdict.REJECT_REFACTOR:
            lines.append("## 2. 宏观驳回证据")
            lines.append("")
            lines.extend(
                self._render_macro_rejection_evidence(
                    baseline, failing_blades, pr_diff, fatal_cause
                )
            )
        elif verdict == Verdict.HOLD and failing_blades:
            lines.append("## 2. 阻断问题清单")
            lines.append("")
            lines.extend(self._render_blocking_items(failing_blades, pr_diff))
        elif verdict == Verdict.MERGE and p2_suggestions:
            lines.extend(self._render_p2_suggestions(p2_suggestions))
        elif verdict == Verdict.COMMENT and p2_suggestions:
            lines.append("## 2. 早期方向参考")
            lines.append("")
            for suggestion in p2_suggestions:
                lines.append(f"- {suggestion}")
            lines.append("")

        lines.extend(
            [
                "## 最终裁决",
                f"- **评审结论**：{verdict_label}",
                f"- **核心结论**：{fatal_cause}",
            ]
        )
        return _sanitize_file_uris("\n".join(lines).strip()) + "\n"

    @staticmethod
    def _serialize_repo_facts(repo_facts: RepoAuditFacts | None) -> dict[str, Any] | None:
        """Serialize optional RepoAuditFacts into a JSON-compatible dictionary."""
        if repo_facts is None:
            return None
        return {
            "repo_root": repo_facts.repo_root,
            "diff_paths": list(repo_facts.diff_paths),
            "deleted_files": list(repo_facts.deleted_files),
            "deleted_symbols": [
                {"path": p, "symbol": s} for p, s in repo_facts.deleted_symbols
            ],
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
                    "message": _sanitize_file_uris(v.message),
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
    ) -> str:
        """Serialize adjudication verdict, blades, baseline, and repo facts as JSON."""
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

        clean_p2 = normalize_p2_suggestions(p2_suggestions)
        payload = {
            "verdict": verdict.value,
            "verdict_label": self._get_verdict_label(verdict).strip("`"),
            "fatal_cause": _sanitize_file_uris(fatal_cause),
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
                    "score": b.score,
                    "observations": [_sanitize_file_uris(obs) for obs in b.observations],
                    "fatal_cause": _sanitize_file_uris(b.fatal_cause)
                    if b.fatal_cause is not None
                    else None,
                    "remediation": _sanitize_file_uris(b.remediation)
                    if b.remediation is not None
                    else None,
                }
                for b in blade_evaluations
            ],
            "repo_facts": self._serialize_repo_facts(repo_facts),
            "p2_suggestions": list(clean_p2),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    @staticmethod
    def _get_verdict_label(verdict: Verdict) -> str:
        """Return backticked verdict label per specs/review_contract.md."""
        if verdict == Verdict.REJECT_REFACTOR:
            return "`驳回重构`"
        if verdict == Verdict.HOLD:
            return "`暂缓合并`"
        if verdict == Verdict.COMMENT:
            return "`早期意见`"
        return "`准予合并`"

    @staticmethod
    def _is_p0_blade(blade_res: BladeResult) -> bool:
        """Determine whether a failing blade represents a P0 blocker."""
        return resolve_blade_severity(blade_res) == "P0"

    @staticmethod
    def _extract_primary_remediation(failing_blades: list[BladeResult]) -> str:
        """Extract concise primary remediation direction for REJECT_REFACTOR headline."""
        p0_first = sorted(failing_blades, key=lambda b: 0 if resolve_blade_severity(b) == "P0" else 1)
        seen: list[str] = []
        for b in p0_first:
            if b.remediation and (cleaned := b.remediation.strip()) and cleaned not in seen:
                seen.append(cleaned)
        return "；".join(seen[:2])

    @staticmethod
    def _render_p2_suggestions(p2_suggestions: Sequence[str]) -> list[str]:
        """Render optional non-blocking P2 suggestions appendix under Verdict.MERGE."""
        lines = ["## 附：非阻断建议（P2）", ""]
        for item in p2_suggestions:
            lines.append(f"- {item}")
        lines.append("")
        return lines

    def _render_approach_table(self, failing_blades: list[BladeResult]) -> list[str]:
        """Render 3-column architecture route table per specs/review_contract.md §5."""
        rows: list[str] = [
            "| 评审维度 | 当前方案缺陷 | 建议重构方案 |",
            "| :--- | :--- | :--- |",
        ]
        for b in failing_blades:
            dimension = _BLADE_NAMES.get(b.blade, b.blade.value)
            flaw = b.fatal_cause or "违反架构设计准则"
            remediation = b.remediation or "退回第一性原理从源头重构"
            rows.append(f"| **{dimension}** | {flaw} | {remediation} |")
        rows.append("")
        return rows

    @staticmethod
    def _extract_blade_paths(blade: BladeResult, pr_diff: str) -> list[str]:
        """Extract concrete offending repo-relative file paths from blade diagnostics or single-file diff."""
        diff_files = list(dict.fromkeys(p for p, _ in split_diff_blocks(pr_diff) if p))
        sorted_diff_files = sorted(diff_files, key=len, reverse=True)
        extracted: list[str] = []
        for text in (blade.fatal_cause or "", *blade.observations):
            clean_text = _sanitize_file_uris(text)
            for match in _LOCATION_PATH_RE.finditer(clean_text):
                backticked = (match.group(1) or "").strip()
                if backticked and backticked not in extracted:
                    extracted.append(backticked)
            for diff_path in sorted_diff_files:
                if diff_path in extracted or any(diff_path in ext for ext in extracted):
                    continue
                if _text_mentions_diff_path(clean_text, diff_path):
                    extracted.append(diff_path)
            for match in _LOCATION_PATH_RE.finditer(clean_text):
                bare = (match.group(2) or "").strip()
                if bare and bare not in extracted and not any(dp in bare for dp in extracted):
                    extracted.append(bare)
        if extracted:
            return extracted
        if len(diff_files) == 1:
            return [diff_files[0]]
        return []

    def _extract_blade_location(self, blade: BladeResult, pr_diff: str) -> str:
        """Format extracted file paths for HOLD blocking item locations."""
        paths = self._extract_blade_paths(blade, pr_diff)
        if paths:
            return "、".join(f"`{path}`" for path in paths)
        return "未定位到单一文件（见上述检查项）"

    def _render_macro_rejection_evidence(
        self,
        baseline: Any,
        failing_blades: list[BladeResult],
        pr_diff: str,
        fatal_cause: str,
    ) -> list[str]:
        """Render macro rejection evidence (simpler equivalent design + concrete cost) for REJECT_REFACTOR."""
        remediations = list(
            dict.fromkeys(
                b.remediation.strip() for b in failing_blades if b.remediation and b.remediation.strip()
            )
        )
        simpler_core = "；".join(remediations) if remediations else "回归领域源头唯一事实来源（SSOT）实施统一抽象重构"
        if baseline is not None and baseline.expected_layer and baseline.expected_layer != "foundation/domain":
            simpler_plan = f"收口至 `{baseline.expected_layer}`（{baseline.ideal_approach}）：{simpler_core}"
        else:
            simpler_plan = simpler_core

        clean_headline = _SEVERITY_PREFIX_RE.sub("", fatal_cause).strip()
        cost_items: list[str] = []
        paths: list[str] = []
        for b in failing_blades:
            for p in self._extract_blade_paths(b, pr_diff):
                if p not in paths:
                    paths.append(p)
            for obs in b.observations:
                cleaned = obs.strip()
                if cleaned and cleaned != clean_headline and cleaned not in cost_items:
                    cost_items.append(cleaned)
        if not cost_items:
            dims = list(dict.fromkeys(_BLADE_NAMES.get(b.blade, b.blade.value) for b in failing_blades))
            if dims:
                cost_items.append(
                    f"原方案在 {'、'.join(dims)} 偏离源头抽象边界，直接合入将放大后续同级场景维护与演进返工代价"
                )
            else:
                cost_items.append("原方案偏离核心架构边界，继续沿现有路线修补将显著增加维护与演进代价")

        lines = [
            "- **宏观驳回证据**：",
            f"  - **更简等价方案**：{simpler_plan}",
            f"  - **原方案演进与缺陷代价**：{'；'.join(cost_items)}",
        ]
        if paths:
            lines.append(f"  - **涉及路径**：{'、'.join(f'`{p}`' for p in paths)}")
        lines.append("")
        return lines

    def _render_blocking_items(
        self,
        failing_blades: list[BladeResult],
        pr_diff: str,
    ) -> list[str]:
        """Render P0 -> P1 ordered blocking items for HOLD verdict with concrete observations."""
        items: list[str] = []
        ordered = sorted(failing_blades, key=lambda b: 0 if self._is_p0_blade(b) else 1)

        p0_count = p1_count = 0
        for b in ordered:
            if self._is_p0_blade(b):
                p0_count += 1
                tag = f"[P0-{p0_count}]"
            else:
                p1_count += 1
                tag = f"[P1-{p1_count}]"

            location = self._extract_blade_location(b, pr_diff)
            raw_title = b.fatal_cause or f"{b.blade.value} 违规"
            title = _SEVERITY_PREFIX_RE.sub("", raw_title).strip()
            dim_name = _BLADE_NAMES.get(b.blade, b.blade.value)
            observed = "；".join(o.strip() for o in b.observations if o.strip())
            remediation = b.remediation or "按领域规范在源头完成修复与闭环"

            items.append(f"### {tag} {title}")
            items.append("")
            items.append(f"- **代码位置**：{location}")
            items.append(f"- **问题本质**：命中`{dim_name}`，{observed or title}")
            if observed:
                items.append(f"- **复现对比**：预期满足`{dim_name}`闭环要求；实测发现：{observed}。")
            items.append(f"- **修复方案**：{remediation}")
            items.append("")

        return items

    @staticmethod
    def _render_acceptance_criteria(failing_blades: list[BladeResult]) -> list[str]:
        """Render deduplicated checklist re-review acceptance criteria."""
        criteria: list[str] = []
        seen: set[str] = set()
        for b in failing_blades:
            remediation = (b.remediation or f"修正 {b.blade.value} 问题").strip()
            if remediation in seen:
                continue
            seen.add(remediation)
            criteria.append(f"- [ ] **{remediation}**：消除对应阻断项并完成源头闭环验证。")
        criteria.append(
            "- [ ] **独立实证与复审反审通过**：补充触发与同级场景定向验证，且新增/修改风险单元无边界回归。"
        )
        criteria.append("")
        return criteria
