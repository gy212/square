"""Inverted pyramid and structured JSON report generator aligned with specs/review_contract.md."""

from __future__ import annotations

from collections.abc import Sequence
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any

from harness.adjudication.diff_inspector import split_diff_blocks
from harness.foundation.types import BladeResult, BladeType, Verdict, resolve_blade_severity

if TYPE_CHECKING:
    from harness.adjudication.repo_audit import RepoAuditFacts


_LINE_ANCHOR_PART = r"(?:#L\d+(?:-L?\d+)?|:\d+(?::\d+)?)"
_LOCATION_PATH_RE = re.compile(
    rf"`([\w.\-/]+(?:/[\w.\-/]*|\.[A-Za-z][A-Za-z0-9]{{0,7}})(?:{_LINE_ANCHOR_PART})?)`"
    rf"|(?<![A-Za-z0-9_./\-])([A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)+\.[A-Za-z][A-Za-z0-9]{{0,7}}(?:{_LINE_ANCHOR_PART})?)(?![A-Za-z0-9_./\-])"
)
_PR_NUMBER_RE = re.compile(
    r"^(?:PR\s*[-#]?\s*|#)?([1-9]\d*)(?:(\s+.*))?$", re.IGNORECASE
)
_COLON_LINE_RE = re.compile(r":(\d+)(?::\d+)?$")
_INLINE_ANCHOR_RE = re.compile(r"^(#L\d+(?:-L?\d+)?|:\d+(?::\d+)?)")
_FILE_URI_LINK_RE = re.compile(r"\[([^\]]+)\]\(file://[^)]+\)", re.IGNORECASE)
_FILE_URI_RAW_RE = re.compile(r"file://(?:/+)?([^\s)\]`\"'>,;，。；：！？、）】》”’]+)", re.IGNORECASE)
_FILE_URI_BARE_SCHEME_RE = re.compile(r"file:///*", re.IGNORECASE)
_URI_ANCHOR_RE = re.compile(r"^(.*?)(#L\d+(?:-L?\d+)?|:\d+(?::\d+)?)$")
_HOME_USER_PREFIX_RE = re.compile(r"^(?:[A-Za-z]:/)?(?:home|Users)/[^/]+/(.+)$")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:/(.+)$")
_KNOWN_TOP_DIRS: frozenset[str] = frozenset(
    {"harness", "src", "tests", "test", "docs", "specs", "pkg", "app", "lib", "core", "ui", "cli", "config", "scripts"}
)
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


def _relativize_uri_path(
    raw_path: str,
    *,
    repo_root: str | Path | None = None,
    diff_paths: Sequence[str] = (),
) -> str:
    """Convert an extracted file:// URI path into a clean repo-relative path."""
    cleaned = raw_path.replace("\\", "/")
    if cleaned.lower().startswith("localhost/"):
        cleaned = cleaned[len("localhost/") :]
    anchor = ""
    if (anchor_match := _URI_ANCHOR_RE.match(cleaned)) and anchor_match.group(1):
        cleaned, anchor = anchor_match.group(1), anchor_match.group(2)

    candidate = cleaned.lstrip("/")
    abs_candidate = f"/{candidate}"
    if repo_root is not None:
        raw_root = str(repo_root).replace("\\", "/").rstrip("/")
        resolved_root = str(Path(repo_root).resolve()).replace("\\", "/").rstrip("/")
        for prefix in dict.fromkeys(p for p in (resolved_root, raw_root) if p):
            norm_prefix = prefix.lstrip("/")
            for target in (abs_candidate, candidate):
                if target.startswith(f"{prefix}/"):
                    return f"{target[len(prefix) + 1 :]}{anchor}"
                if norm_prefix and target.startswith(f"{norm_prefix}/"):
                    return f"{target[len(norm_prefix) + 1 :]}{anchor}"

    norm_diffs = sorted(
        {p.strip().replace("\\", "/").lstrip("./") for p in diff_paths if p and p.strip()},
        key=len,
        reverse=True,
    )
    for dp in norm_diffs:
        if candidate == dp or candidate.endswith(f"/{dp}"):
            return f"{dp}{anchor}"
    cwd_prefix = str(Path.cwd().resolve()).replace("\\", "/").rstrip("/")
    if cwd_prefix and abs_candidate.startswith(f"{cwd_prefix}/"):
        return f"{abs_candidate[len(cwd_prefix) + 1 :]}{anchor}"
    if (home_match := _HOME_USER_PREFIX_RE.match(candidate)) and home_match.group(1):
        after_user = home_match.group(1)
        parts = after_user.split("/")
        if len(parts) >= 3 and parts[0] not in _KNOWN_TOP_DIRS and parts[1] in _KNOWN_TOP_DIRS:
            return f"{'/'.join(parts[1:])}{anchor}"
        return f"{after_user}{anchor}"
    if (drive_match := _DRIVE_PREFIX_RE.match(candidate)) and drive_match.group(1):
        return f"{drive_match.group(1)}{anchor}"
    return f"{candidate}{anchor}"


def _sanitize_file_uris(
    text: str,
    *,
    repo_root: str | Path | None = None,
    diff_paths: Sequence[str] = (),
) -> str:
    """Replace any local file:// links or bare schemes (case-insensitive) with clean text."""
    no_links = _FILE_URI_LINK_RE.sub(r"`\1`", text)
    no_paths = _FILE_URI_RAW_RE.sub(
        lambda m: _relativize_uri_path(m.group(1), repo_root=repo_root, diff_paths=diff_paths),
        no_links,
    )
    return _FILE_URI_BARE_SCHEME_RE.sub("本地文件协议", no_paths)


def normalize_p2_suggestions(
    p2_suggestions: Sequence[str],
    *,
    repo_root: str | Path | None = None,
    diff_paths: Sequence[str] = (),
) -> tuple[str, ...]:
    """Sanitize file:// URIs and deduplicate non-empty P2 suggestions preserving order."""
    return tuple(
        dict.fromkeys(
            cleaned
            for item in p2_suggestions
            if (cleaned := _sanitize_file_uris(item.strip(), repo_root=repo_root, diff_paths=diff_paths).strip())
        )
    )


def _is_path_boundary_char(ch: str, adjacent_path_ch: str) -> bool:
    """Return True when ch acts as a valid delimiter next to adjacent_path_ch."""
    if ch in "_./-" or (ch.isascii() and ch.isalnum()):
        return False
    return not (not adjacent_path_ch.isascii() and ch.isalnum())


def _resolve_pr_header(review_target: str) -> tuple[str, str]:
    """Resolve H1 title and 审查对象 text from an optional PR identifier."""
    cleaned = " ".join(review_target.split())
    if not cleaned:
        return "# PR 审查报告", "本地变更"
    if match := _PR_NUMBER_RE.match(cleaned):
        pr_num = match.group(1)
        extra = (match.group(2) or "").strip()
        target = f"PR #{pr_num} {extra}" if extra else f"PR #{pr_num}"
        return f"# PR #{pr_num} 审查报告", target
    return "# PR 审查报告", cleaned


def _normalize_location(raw: str) -> str:
    """Normalize :lineno[:col] suffix to #Llineno while preserving #L anchors."""
    return _COLON_LINE_RE.sub(r"#L\1", raw.strip())


def _strip_location_anchor(loc: str) -> str:
    """Return path portion without trailing #L... or :line anchor."""
    match = _URI_ANCHOR_RE.match(loc)
    return match.group(1) if match and match.group(1) else loc


def _append_location(extracted: list[str], candidate: str) -> None:
    """Append normalized path location, upgrading bare path entries when line info arrives."""
    norm = _normalize_location(candidate)
    if not norm or norm in extracted:
        return
    base = _strip_location_anchor(norm)
    if base == norm:
        if any(_strip_location_anchor(ext) == base for ext in extracted):
            return
        extracted.append(norm)
        return
    if base in extracted:
        extracted[extracted.index(base)] = norm
        return
    extracted.append(norm)


def _extract_diff_path_locations(text: str, diff_path: str) -> list[str]:
    """Extract all valid boundary mentions of diff_path along with any trailing line anchor."""
    if not diff_path or diff_path not in text:
        return []
    found: list[str] = []
    start, path_len, text_len = 0, len(diff_path), len(text)
    while (idx := text.find(diff_path, start)) != -1:
        left_ok = idx == 0 or _is_path_boundary_char(text[idx - 1], diff_path[0])
        right_idx = idx + path_len
        right_ok = right_idx == text_len or _is_path_boundary_char(text[right_idx], diff_path[-1])
        if left_ok and right_ok:
            anchor_match = _INLINE_ANCHOR_RE.match(text[right_idx:])
            anchor = anchor_match.group(1) if anchor_match else ""
            _append_location(found, f"{diff_path}{anchor}")
        start = idx + 1
    return found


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
        safe_fatal = _sanitize_file_uris(fatal_cause, repo_root=repo_root, diff_paths=diff_paths)

        if not enforce_inverted_pyramid:
            return self._format_linear(
                pr_diff=pr_diff, baseline=baseline, blade_evaluations=blade_evaluations,
                failing_blades=failing_blades, verdict=verdict, verdict_label=verdict_label,
                fatal_cause=safe_fatal, p2_suggestions=clean_p2, repo_root=repo_root, diff_paths=diff_paths,
            )

        h1_title, resolved_target = _resolve_pr_header(review_target)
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
                verdict=verdict, baseline=baseline, failing_blades=failing_blades, pr_diff=pr_diff,
                safe_fatal=safe_fatal, clean_p2=clean_p2, repo_root=repo_root, diff_paths=diff_paths,
            )
        )
        return _sanitize_file_uris("\n".join(lines).strip(), repo_root=repo_root, diff_paths=diff_paths) + "\n"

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
                    blade=BladeType.ROOT_CAUSE, passed=False, score=0.0,
                    fatal_cause=safe_fatal, remediation="回归领域源头唯一事实来源（SSOT）实施重构",
                    severity="P0", is_macro_route=True,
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
                blade=BladeType.ROOT_CAUSE, passed=False, score=0.5,
                fatal_cause=f"[P1] {safe_fatal}", remediation="按架构契约补齐缺失项后再提交复审。",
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
    ) -> str:
        """Render linear blade-by-blade diagnostic report with verdict placed at the bottom."""
        lines: list[str] = ["# PR 诊断报告（线性展开模式）", "", "## 1. 分维度审查明细", ""]
        for b in blade_evaluations:
            dim = _BLADE_NAMES.get(b.blade, b.blade.value)
            status = "通过" if b.passed else "未通过"
            lines.append(f"### {dim}（{status}，score={b.score:.1f}）")
            for obs in b.observations:
                lines.append(f"- {_sanitize_file_uris(obs, repo_root=repo_root, diff_paths=diff_paths)}")
            if not b.passed and b.fatal_cause:
                lines.append(f"- **阻断原因**：{_sanitize_file_uris(b.fatal_cause, repo_root=repo_root, diff_paths=diff_paths)}")
            if not b.passed and b.remediation:
                lines.append(f"- **修复建议**：{_sanitize_file_uris(b.remediation, repo_root=repo_root, diff_paths=diff_paths)}")
            lines.append("")

        if verdict == Verdict.REJECT_REFACTOR:
            lines.extend(["## 2. 宏观驳回证据", ""])
            lines.extend(self._render_macro_rejection_evidence(baseline, failing_blades, pr_diff, fatal_cause, repo_root=repo_root, diff_paths=diff_paths))
        elif verdict == Verdict.HOLD and failing_blades:
            lines.extend(["## 2. 阻断问题清单", ""])
            lines.extend(self._render_blocking_items(failing_blades, pr_diff, repo_root=repo_root, diff_paths=diff_paths))
        if verdict in (Verdict.MERGE, Verdict.COMMENT, Verdict.HOLD) and p2_suggestions:
            lines.extend(self._render_p2_suggestions(p2_suggestions))

        lines.extend(["## 最终裁决", f"- **评审结论**：{verdict_label}", f"- **核心结论**：{fatal_cause}"])
        return _sanitize_file_uris("\n".join(lines).strip(), repo_root=repo_root, diff_paths=diff_paths) + "\n"

    @staticmethod
    def _serialize_repo_facts(
        repo_facts: RepoAuditFacts | None, *, repo_root: str | Path | None = None, diff_paths: Sequence[str] = ()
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
                    "rule_name": v.rule_name, "path": v.path, "lineno": v.lineno, "severity": v.severity.value,
                    "message": _sanitize_file_uris(v.message, repo_root=eff_root, diff_paths=diff_paths),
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
    ) -> str:
        """Serialize adjudication verdict, blades, baseline, and repo facts as JSON."""
        diff_paths = tuple(dict.fromkeys(p for p, _ in split_diff_blocks(pr_diff) if p))
        eff_root: str | Path | None = repo_root
        if eff_root is None and repo_facts is not None:
            eff_root = repo_facts.repo_root
        baseline_data = None
        if baseline is not None:
            baseline_data = {
                "task_goal": baseline.task_goal, "problem_type": baseline.problem_type,
                "expected_layer": baseline.expected_layer, "allowed_scopes": list(baseline.allowed_scopes),
                "sibling_scenarios": list(baseline.sibling_scenarios),
                "expected_removals": list(baseline.expected_removals),
                "contract_defects": list(baseline.contract_defects),
            }
        clean_p2 = normalize_p2_suggestions(p2_suggestions, repo_root=eff_root, diff_paths=diff_paths)
        payload = {
            "verdict": verdict.value,
            "verdict_label": _VERDICT_LABELS[verdict].strip("`"),
            "fatal_cause": _sanitize_file_uris(fatal_cause, repo_root=eff_root, diff_paths=diff_paths),
            "semantic_review_used": semantic_review_used,
            "llm_provider": llm_provider,
            "llm_model": llm_model,
            "created_at": created_at,
            "baseline": baseline_data,
            "blades": [
                {
                    "blade": b.blade.value, "passed": b.passed, "severity": resolve_blade_severity(b),
                    "is_macro_route": b.is_macro_route, "score": b.score,
                    "observations": [_sanitize_file_uris(obs, repo_root=eff_root, diff_paths=diff_paths) for obs in b.observations],
                    "fatal_cause": _sanitize_file_uris(b.fatal_cause, repo_root=eff_root, diff_paths=diff_paths) if b.fatal_cause is not None else None,
                    "remediation": _sanitize_file_uris(b.remediation, repo_root=eff_root, diff_paths=diff_paths) if b.remediation is not None else None,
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
            flaw = (b.fatal_cause or "违反架构设计准则").replace("|", "\\|").replace("\n", " ").strip()
            remediation = (b.remediation or "退回第一性原理从源头重构").replace("|", "\\|").replace("\n", " ").strip()
            rows.append(f"| **{dimension}** | {flaw} | {remediation} |")
        rows.append("")
        return rows

    @staticmethod
    def _extract_blade_paths(
        blade: BladeResult, pr_diff: str, *, repo_root: str | Path | None = None, diff_paths: Sequence[str] = ()
    ) -> list[str]:
        """Extract concrete repo-relative file paths (preserving line anchors) from diagnostics."""
        diff_files = list(diff_paths) if diff_paths else list(dict.fromkeys(p for p, _ in split_diff_blocks(pr_diff) if p))
        sorted_diff_files = sorted(diff_files, key=len, reverse=True)
        extracted: list[str] = []
        for text in (blade.fatal_cause or "", *blade.observations):
            clean_text = _sanitize_file_uris(text, repo_root=repo_root, diff_paths=diff_files)
            for match in _LOCATION_PATH_RE.finditer(clean_text):
                if backticked := (match.group(1) or "").strip():
                    _append_location(extracted, backticked)
            for diff_path in sorted_diff_files:
                for loc in _extract_diff_path_locations(clean_text, diff_path):
                    _append_location(extracted, loc)
            for match in _LOCATION_PATH_RE.finditer(clean_text):
                if bare := (match.group(2) or "").strip():
                    _append_location(extracted, bare)
        if extracted:
            return extracted
        return [diff_files[0]] if len(diff_files) == 1 else []

    def _extract_blade_location(
        self, blade: BladeResult, pr_diff: str, *, repo_root: str | Path | None = None, diff_paths: Sequence[str] = ()
    ) -> str:
        """Format extracted file paths for HOLD blocking item locations."""
        paths = self._extract_blade_paths(blade, pr_diff, repo_root=repo_root, diff_paths=diff_paths)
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
        remediations = list(dict.fromkeys(b.remediation.strip() for b in failing_blades if b.remediation and b.remediation.strip()))
        simpler_core = "；".join(remediations) if remediations else "回归领域源头唯一事实来源（SSOT）实施统一抽象重构"
        if baseline is not None and baseline.expected_layer and baseline.expected_layer != "foundation/domain":
            simpler_plan = f"收口至 `{baseline.expected_layer}`（{baseline.ideal_approach}）：{simpler_core}"
        else:
            simpler_plan = simpler_core

        clean_headline = _SEVERITY_PREFIX_RE.sub("", fatal_cause).strip()
        cost_items: list[str] = []
        paths: list[str] = []
        for b in failing_blades:
            for p in self._extract_blade_paths(b, pr_diff, repo_root=repo_root, diff_paths=diff_paths):
                _append_location(paths, p)
            for obs in b.observations:
                if (cleaned := obs.strip()) and cleaned != clean_headline and cleaned not in cost_items:
                    cost_items.append(cleaned)
        if not cost_items:
            dims = list(dict.fromkeys(_BLADE_NAMES.get(b.blade, b.blade.value) for b in failing_blades))
            cost_items.append(
                f"原方案在 {'、'.join(dims)} 偏离源头抽象边界，直接合入将放大后续同级场景维护与演进返工代价"
                if dims
                else "原方案偏离核心架构边界，继续沿现有路线修补将显著增加维护与演进代价"
            )

        path_display = "、".join(f"`{p}`" for p in paths) if paths else "未定位到单一文件（见上述检查项）"
        lines = [
            "- **宏观驳回证据**：",
            f"  - **更简等价方案草图**：{simpler_plan}",
            f"  - **原方案代价对比**：{'；'.join(cost_items)}",
            f"  - **涉及路径**：{path_display}",
            "",
        ]
        return lines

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
            title = _SEVERITY_PREFIX_RE.sub("", b.fatal_cause or f"{b.blade.value} 违规").strip()
            dim_name = _BLADE_NAMES.get(b.blade, b.blade.value)
            observed = "；".join(o.strip() for o in b.observations if o.strip())
            remediation = b.remediation or "按领域规范在源头完成修复与闭环"
            contrast = (
                f"预期满足`{dim_name}`闭环要求；实测发现：{observed}。"
                if observed
                else f"预期满足`{dim_name}`闭环要求；当前实现触发阻断：{title}。"
            )
            test_gap = _BLADE_TEST_GAPS.get(b.blade, "补充覆盖触发路径、同级场景与边界条件的独立验证测试")
            gap_line = f"{test_gap}（针对 {location}）" if location.startswith("`") else test_gap
            items.extend(
                [
                    f"### {tag} {title}", "",
                    f"- **代码位置**：{location}",
                    f"- **问题本质**：命中`{dim_name}`，{observed or title}",
                    f"- **复现对比**：{contrast}",
                    f"- **修复方案**：{remediation}",
                    f"- **测试缺口**：{gap_line}", "",
                ]
            )
        return items

    @staticmethod
    def _render_acceptance_criteria(failing_blades: list[BladeResult]) -> list[str]:
        """Render deduplicated checklist re-review acceptance criteria."""
        criteria: list[str] = []
        seen: set[str] = set()
        for b in failing_blades:
            remediation = (b.remediation or f"修正 {b.blade.value} 问题").strip()
            if remediation not in seen:
                seen.add(remediation)
                criteria.append(f"- [ ] **{remediation}**：消除对应阻断项并完成源头闭环验证。")
        criteria.append("- [ ] **独立实证与复审反审通过**：补充触发与同级场景定向验证，且新增/修改风险单元无边界回归。")
        criteria.append("")
        return criteria
