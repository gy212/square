"""Single-source review prompt bundle builder for offline export and LLM adjudication."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING

from harness.config.schema import ReviewConfig
from harness.foundation.types import (
    AntiPatternCase,
    BadMotivationType,
    BladeResult,
    BladeType,
    ReviewContext,
    resolve_blade_severity,
)

if TYPE_CHECKING:
    from harness.adjudication.baseline_modeler import CounterfactualBaseline
    from harness.adjudication.repo_audit import RepoAuditFacts

_VALID_OUTPUT_MODES: frozenset[str] = frozenset({"json", "markdown"})
_BACKTICK_RUN_RE = re.compile(r"`+")
_BLADE_DESCRIPTIONS: dict[BladeType, str] = {
    BladeType.ROOT_CAUSE: "维度一：根因定位——是在源头/SSOT根治，还是在下游消费端打补丁掩盖缺陷或越界修改？",
    BladeType.ABSTRACTION_GRANULARITY: "维度二：抽象粒度——是在提炼通用领域规律，还是针对具体样本硬编码特判或破坏模块内聚？",
    BladeType.EVOLUTION_THOROUGHNESS: (
        "维度三：演进彻底性——是否彻底迁移调用方并物理删除旧路径，还是残留跨文件引用或无计划双轨分叉？"
        "（明确放行在 PR 中已登记跟踪 Issue 与退场边界的 `分阶段交付 (k/N)`，以及有明确周期与清理计划的外部公共契约弃用期）"
    ),
    BladeType.COMPLEXITY_ROI: "维度四：复杂度控制——是否是契合本质的极简设计，还是叠床架屋的过度工程或夹带投机代码？",
    BladeType.INDEPENDENT_VERIFICATION: "维度五：验证独立性——测试是否基于业务语义独立推导并覆盖同级/边界/四态，还是存在永真式或同谋毒药测试？",
}


@dataclass(frozen=True)
class ReviewPromptBundle:
    """Unified review prompt bundle shared across CLI prompt export and LLM clients."""

    system_prompt: str
    user_prompt: str
    markdown: str
    active_blades: tuple[BladeType, ...]
    truncated_diff: bool = False
    output_mode: str = "json"


def _load_review_contract_spec(repo_root: str | Path | None) -> str | None:
    """Dynamically read specs/review_contract.md from repo_root with symlink boundary guard."""
    if repo_root is None:
        return None
    try:
        root_path = Path(repo_root).resolve()
        contract_path = root_path / "specs" / "review_contract.md"
        if not contract_path.is_file():
            return None
        resolved = contract_path.resolve()
        if not resolved.is_relative_to(root_path):
            return None
        content = resolved.read_text(encoding="utf-8").strip()
    except (OSError, RuntimeError, UnicodeDecodeError):
        return None
    return content or None


def _make_code_fence(content: str, *, min_ticks: int = 3) -> str:
    """Return a backtick fence strictly longer than any backtick run inside content."""
    max_run = max((len(m.group(0)) for m in _BACKTICK_RUN_RE.finditer(content)), default=0)
    return "`" * max(min_ticks, max_run + 1)


def _truncate_diff(pr_diff: str, max_diff_chars: int) -> tuple[str, bool]:
    """Safely truncate oversized diff text at line boundaries without affecting deterministic checks."""
    if max_diff_chars <= 0 or len(pr_diff) <= max_diff_chars:
        return pr_diff, False
    cut = pr_diff.rfind("\n", 0, max_diff_chars)
    if cut <= 0:
        cut = max_diff_chars
    omitted = len(pr_diff) - cut
    notice = (
        f"\n... [DIFF TRUNCATED: showing first {cut} of {len(pr_diff)} chars "
        f"({omitted} chars omitted; deterministic rules evaluated the full diff; "
        "请结合仓库源码按需补查被截断的变更单元，切勿在未核查完整变更时盲判通过)] ...\n"
    )
    return pr_diff[:cut] + notice, True


def _build_builtin_review_discipline(config: ReviewConfig) -> list[str]:
    """Build concise fallback review discipline when repo_root lacks specs/review_contract.md."""
    lines = ["## 核心审查纪律（内置精简回退）"]
    if config.enforce_unanchored_baseline:
        lines.append(
            "1. **反锚定独立建模（必做）**：在细看 PR Diff 之前，先仅依据任务目标与领域规律推演理想基线"
            "（本质因果、应属架构层、必须同步接入的同级场景、应彻底清理的旧路径）。"
        )
    else:
        lines.append("1. **直接聚焦变更分析**：结合任务契约与仓库硬事实，直接定位代码变更中的实质缺陷。")
    lines.extend(
        [
            "2. **宏观路线门控与状态分水岭**：",
            "   - **宏观方向错 → `驳回重构`**：核心方向错误、抽象层级颠倒、下游擦屁股、按样本硬编码、无计划双轨、过度工程或大结构红线（分层逆向/循环导入/杂物箱/机械切片）；仅此时可跳过逐行细节，聚焦论证更简等价方案与代价对比。",
            "   - **局部代码级 `P0`/`P1` → `暂缓合并`**：方向成立但存在代码级 `P0`（安全/数据损毁/协议破坏/单点毒药测试/全仓残留引用/局部静态违规）或 `P1`（边界、等价变体、生命周期、测试缺口），必须逐单元完成第 3 步并在 `## 2` 按 `P0 → P1` 编号列出。",
            "3. **逐变更风险单元六维通用证伪**：覆盖 Diff 中全部**新增与修改函数、模块顶层语句、类与常量定义、配置文件及被删除行**，逆向实查：",
            "   - (1) 外部协议与安全信任边界：核对外部接口/CLI/载荷与退出码真实语义、鉴权与权限边界、密钥不外泄，同步推翻保护假协议的同谋测试；",
            "   - (2) 语法词法与输入等价变体：穿透同义语法全集、参数等价形式、词法切分与引号/转义边界；",
            "   - (3) 路径坐标与过滤对偶：核查相对根路径坐标系、漏扫与误伤双向对偶、共享配置可移植性及求值时机；",
            "   - (4) 有状态生命周期：缓存、快照、增量跳过或会话历史须完整走查增、改、删（显式失效）、连续二次重入闭环；",
            "   - (5) 并发、资源与性能边界：核查竞态、句柄/连接/子进程释放、非预期全量扫描与极端规模输入复杂度；",
            "   - (6) 外部兼容与多步回滚：核查持久化 schema、配置与对外接口兼容承诺，以及中途失败后的状态一致性。",
            "   内外分治：外部物理与安全边界严审防御闭环；内部模块间信任类型契约，严禁要求添加 `getattr(self, '_...', None)` 或空 `except: pass` 糊墙（非核心旁路可在显式边界记录死因后降级）。",
            "   证据准入：每条代码级阻断项（P0/P1）须给出可触发的具体输入、调用序列或环境条件反例；若下方挂载了技术栈边界样例附录，请一并核查。",
        ]
    )
    return lines


def _build_markdown_output_protocol(*, is_draft: bool, has_contract_spec: bool) -> list[str]:
    """Build Markdown four-state report output protocol for independent reviewer sessions."""
    lines = [
        "## 强制输出协议（直接输出四态 Markdown 审查报告）",
        "- 请直接输出**干净成品 Markdown 审查报告正文**，不要在报告前后包裹寒暄、推理过程或额外说明，也严禁输出任何 HTML 注释（`<!-- ... -->`）或 `file://` 本地绝对链接（统一用仓库相对路径）。",
        "- 输出正文须可直接通过 `square contract-check --type review <报告文件>` 校验；若下方 Diff 发生截断，须按需补读相关源码或明确声明未核查边界，切勿盲判全量通过。",
    ]
    if is_draft:
        lines.append(
            "- 当前为 Draft 早期预审模式：`评审结论` 固定为 `` `早期意见` ``；若发现架构方向或结构偏差，在 `## 1. 架构与路线评审` 用 3 列表点破并给出重构方向，绝不输出 `宏观驳回证据` 或 `## 2. 阻断问题清单`，非阻断细节放末尾可选 `## 附：非阻断建议（P2）`。"
        )
    if not has_contract_spec:
        lines.extend(
            [
                "",
                "### 四态报告结构要点（自洽模板规范）",
                "- **一级标题**：有 PR 编号写 `# PR #<编号> 审查报告`，本地无编号写 `# PR 审查报告`。",
                "- **首屏 3 项（严禁增删）**：`- **审查对象**：`、`- **评审结论**：`（四选一：`` `驳回重构` `` / `` `暂缓合并` `` / `` `准予合并` `` / `` `早期意见` ``）、`- **核心结论**：`。",
                "- **四态章节连续编号**：",
                "  - 凡在 `## 1. 架构与路线评审` 画 3 列架构评审表，表头须严格为 `| 评审维度 | 当前方案缺陷 | 建议重构方案 |`，第 1 列维度名严格使用 `维度一：根因定位`～`维度五：验证独立性`。",
                "  - `驳回重构`：`## 1. 架构与路线评审`（必含上述 3 列表 + `- **宏观驳回证据**：` 下设 `更简等价方案草图`、`原方案代价对比`、`涉及路径`）→ `## 2. 复审验收标准`（至少 1 条 `- [ ]`，禁止附 P2）。",
                "  - `暂缓合并`：`## 1. 架构与路线评审`（禁留 `宏观驳回证据`）→ `## 2. 阻断问题清单`（按 `P0 → P1` 排序，标题 `### [P0-1]`、`### [P1-1]` 序号从 1 起不重复，每条必含 `代码位置`、`问题本质`、`复现对比`、`修复方案`、`测试缺口`）→ `## 3. 复审验收标准`（至少 1 条 `- [ ]`）+ 可选末尾 `## 附：非阻断建议（P2）`。",
                "  - `准予合并`：`## 1. 架构与路线评审`（不画缺陷表，1–2 句肯定核心设计，禁留 `宏观驳回证据`）+ 可选末尾 `## 附：非阻断建议（P2）`。",
                "  - `早期意见`：`## 1. 架构与路线评审`（有偏差画合法 3 列表、无偏差 1–2 句肯定，禁留 `宏观驳回证据`）+ 可选末尾 `## 附：非阻断建议（P2）`。",
            ]
        )
    return lines


def _build_json_output_protocol(*, has_contract_spec: bool) -> list[str]:
    """Build structured JSON output protocol for the built-in LlmReviewClient."""
    lines = ["## 强制输出格式（仅输出合法 JSON，不要额外包裹解释文字）"]
    if has_contract_spec:
        lines.append(
            "注意：上方动态挂载的 `specs/review_contract.md` 用于指导审查判断准则；本次内置 API 机器调用须严格遵守下方 JSON 输出协议，**仅输出合法 JSON**，不要输出 Markdown 报告。"
        )
    lines.extend(
        [
            "```json",
            json.dumps(
                {
                    "blades": [
                        {
                            "blade": "<active BladeType value>",
                            "passed": True,
                            "severity": "NONE",
                            "is_macro_route": False,
                            "observations": ["简明实证发现"],
                            "fatal_cause": None,
                            "remediation": None,
                        }
                    ],
                    "p2_suggestions": [
                        "可选：不阻塞合并的 P2 可读性或微优化建议（无则省略或返回空数组）"
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            "```",
            "字段约束：`severity` 仅允许 `\"NONE\"`（`passed=true` 时）、`\"P0\"` 或 `\"P1\"`（`passed=false` 时）；"
            "`is_macro_route` 为布尔值（默认 `false`），**仅当** `passed=false` 且属于宏观架构方向错误（抽象层级颠倒、下游擦屁股、按样本硬编码、无计划双轨、过度工程或大结构红线，需判 `驳回重构`）时置 `true`，局部代码级 `P0`/`P1`（含单点缺陷、残余引用、局部毒药测试、局部静态违规，应判 `暂缓合并`）与 `passed=true` 均置 `false`；"
            "`passed=false` 时 `fatal_cause` 与 `remediation` 必须为非空简体中文字符串；"
            "`p2_suggestions` 为可选字符串列表，无非阻断建议时可省略或填 `[]`。",
        ]
    )
    return lines


def _build_system_prompt(
    config: ReviewConfig,
    *,
    is_draft: bool = False,
    output_mode: str = "json",
    review_contract_text: str | None = None,
) -> str:
    """Construct shared review system prompt with mode-specific output protocol at the end."""
    lines: list[str] = [
        "你是独立代码审查者（独立基线建模者与代码证伪者，非顺从型复核者）。必须坚持证据驱动的客观证伪，严禁凭代码表面工整或测试全绿推定方案正确。",
    ]
    if is_draft:
        lines.append(
            "当前为 **Draft 早期预审模式**（对应 `早期意见` / `Comment`，不阻断合入）：重点核查核心架构方向、分层归属与明显 P0 路线偏差；"
            "统一输出非阻断 `早期意见`，发现方向偏差在 `## 1` 直接点破并给出重构方案，非阻断细节放可选 `P2` 附录。"
        )
    lines.extend(
        [
            "",
            "## 本次审查运行参数与启用维度",
            (
                "- **反锚定独立建模**：已启用（细看 Diff 前须先仅凭任务目标独立推演理想基线）。"
                if config.enforce_unanchored_baseline
                else "- **反锚定独立建模**：已关闭（直接结合任务契约与仓库硬事实分析实质缺陷）。"
            ),
            f"- **严格度档位**：`{config.strictness}`",
            "- **启用手术刀维度**（仅针对下列维度评审，未列出维度不输出）：",
        ]
    )
    if config.active_blades:
        for blade in config.active_blades:
            desc = _BLADE_DESCRIPTIONS.get(blade, blade.value)
            lines.append(f"  - `{blade.value}`: {desc}")
    else:
        lines.append("  - （当前未启用任何手术刀维度）")
    lines.append("")

    has_contract = bool(review_contract_text)
    if review_contract_text:
        lines.extend(
            [
                "## 仓库审查规范（SSOT 动态挂载：`specs/review_contract.md`）",
                "",
                review_contract_text,
                "",
            ]
        )
    else:
        lines.extend(_build_builtin_review_discipline(config))
        lines.append("")

    if output_mode == "markdown":
        lines.extend(
            _build_markdown_output_protocol(
                is_draft=is_draft, has_contract_spec=has_contract
            )
        )
    else:
        lines.extend(_build_json_output_protocol(has_contract_spec=has_contract))
    return "\n".join(lines)


def _format_repo_facts_section(repo_facts: RepoAuditFacts | None) -> list[str]:
    """Render repository AST facts and incremental rule violations into prompt lines."""
    if repo_facts is None:
        return ["## 仓库硬事实扫描", "- 未提供仓库根目录或已关闭仓内扫描（仅基于任务契约与 Diff 评审）。", ""]

    lines = [
        "## 仓库硬事实扫描（AST 索引 + 增量 RuleEngine）",
        f"- **仓库根路径**：`{repo_facts.repo_root}`",
        f"- **Diff 触及路径**：{', '.join(f'`{p}`' for p in repo_facts.diff_paths) or '无'}",
        f"- **物理删除文件**：{', '.join(f'`{p}`' for p in repo_facts.deleted_files) or '无'}",
        f"- **Diff 移除的 Python 符号**：{', '.join(f'`{p}::{s}`' for p, s in repo_facts.deleted_symbols) or '无'}",
    ]
    if repo_facts.index_truncated:
        reason = repo_facts.truncation_reason or "仓库索引达到扫描上限，未全量覆盖"
        lines.append(f"- **扫描完整性告警（截断）**：{reason}")
    if repo_facts.scan_errors:
        preview = "; ".join(f"`{e}`" for e in repo_facts.scan_errors[:10])
        lines.append(
            f"- **扫描读取/解析失败文件（{len(repo_facts.scan_errors)} 个）**：{preview}"
        )
    lines.extend(["", "### 1. 跨文件残留引用（未改文件对已删目标的引用）"])
    if repo_facts.residual_references:
        for ref in repo_facts.residual_references[:30]:
            lines.append(
                f"- `{ref.rel_path}:{ref.lineno}` [{ref.kind}] `{ref.symbol}` — `{ref.snippet}`"
            )
    else:
        lines.append("- 无未改文件残留引用。")

    lines.extend(["", "### 2. 同包兄弟模块与外部调用方"])
    lines.append(
        "- **未修改兄弟模块**："
        + (", ".join(f"`{s}`" for s in repo_facts.sibling_modules[:20]) or "无")
    )
    if repo_facts.module_callers:
        caller_desc = ", ".join(
            f"`{c.rel_path}:{c.lineno}`({c.symbol})" for c in repo_facts.module_callers[:20]
        )
        lines.append(f"- **外部调用方**：{caller_desc}")
    else:
        lines.append("- **外部调用方**：无")

    lines.extend(["", "### 3. Diff 改动文件增量静态规则违规"])
    if repo_facts.incremental_violations:
        for v in repo_facts.incremental_violations[:30]:
            lines.append(
                f"- [{v.severity.value.upper()}] `{v.path}:{v.lineno}` `{v.rule_name}`: {v.message}"
            )
    else:
        lines.append("- 零增量静态违规。")
    lines.append("")
    return lines


def _format_cases_section(context: ReviewContext | None) -> list[str]:
    """Render L6-injected anti-pattern cases or prebuilt few-shot prompt."""
    if context is None:
        return []
    if context.few_shot_prompt.strip():
        return [context.few_shot_prompt.strip(), ""]
    if not context.injected_cases:
        return []
    lines = ["## 战绩案例库（注入的历史反模式约束）", ""]
    for idx, case in enumerate(context.injected_cases, 1):
        lines.extend(_format_single_case(idx, case))
    return lines


def _format_single_case(idx: int, case: AntiPatternCase) -> list[str]:
    """Format one injected AntiPatternCase without importing L5 cases."""
    mot = case.motivation.value if isinstance(case.motivation, BadMotivationType) else str(case.motivation)
    return [
        f"### [案例 {idx}] {case.title} (`{case.case_id}`)",
        f"- **不良动机**：`{mot}`",
        f"- **死因分析**：{case.fatal_cause_analysis}",
        f"- **反例**：`{case.bad_code_or_behavior}`",
        f"- **纠偏准则**：`{case.guided_code_or_rule}`",
        "",
    ]


def _format_tech_stack_packs_section(repo_root: str | Path | None) -> list[str]:
    """Dynamically mount specs/packs/*.md boundary packs from repo_root as SSOT appendix."""
    if repo_root is None:
        return []
    root_path = Path(repo_root).resolve()
    packs_dir = root_path / "specs" / "packs"
    if not packs_dir.is_dir():
        return []

    pack_files = sorted(p for p in packs_dir.glob("*.md") if p.is_file())
    if not pack_files:
        return []

    lines: list[str] = ["## 技术栈边界样例附录（SSOT 动态挂载）", ""]
    mounted_any = False
    for pack_path in pack_files:
        resolved = pack_path.resolve()
        if not resolved.is_relative_to(root_path):
            continue
        rel_display = f"specs/packs/{pack_path.name}"
        try:
            content = resolved.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError) as err:
            lines.append(f"- 跳过无法读取的样例包 `{rel_display}`：{err}")
            lines.append("")
            mounted_any = True
            continue
        if not content:
            continue
        lines.append(f"### `{rel_display}`")
        lines.append("")
        lines.append(content)
        lines.append("")
        mounted_any = True
    return lines if mounted_any else []


def _format_det_blades_section(det_blades: Sequence[BladeResult]) -> list[str]:
    """Render deterministic pre-audit findings as structured input for semantic review."""
    lines = ["## 确定性手术刀预审结果（不可被 LLM 覆盖放行）"]
    if not det_blades:
        lines.append("- 无启用维度。")
        lines.append("")
        return lines
    for b in det_blades:
        status = "PASS" if b.passed else "FAIL"
        obs = "；".join(b.observations) if b.observations else "无"
        if not b.passed:
            sev = resolve_blade_severity(b)
            route_tag = "宏观路线" if b.is_macro_route else "代码级"
            line = f"- `{b.blade.value}` [{status}, {sev}, {route_tag}, score={b.score:.1f}]: {obs}"
            if b.fatal_cause:
                line += f" | 阻断原因: {b.fatal_cause}"
        else:
            line = f"- `{b.blade.value}` [{status}, score={b.score:.1f}]: {obs}"
        lines.append(line)
    lines.append("")
    return lines


def build_review_prompt_bundle(
    *,
    task_spec: str,
    pr_diff: str,
    baseline: CounterfactualBaseline,
    det_blades: Sequence[BladeResult],
    config: ReviewConfig,
    context: ReviewContext | None = None,
    repo_facts: RepoAuditFacts | None = None,
    repo_root: str | Path | None = None,
    max_diff_chars: int | None = None,
    is_draft: bool | None = None,
    output_mode: str = "json",
) -> ReviewPromptBundle:
    """Build the canonical review prompt bundle for CLI export and LLM semantic adjudication."""
    if output_mode not in _VALID_OUTPUT_MODES:
        raise ValueError(
            f"Unsupported prompt output_mode: {output_mode!r}; expected one of {sorted(_VALID_OUTPUT_MODES)}"
        )

    effective_is_draft = bool(
        is_draft if is_draft is not None else (context is not None and context.is_draft)
    )
    effective_max_diff_chars = (
        config.max_diff_chars if max_diff_chars is None else max_diff_chars
    )
    effective_repo_root: str | Path | None = repo_root
    if effective_repo_root is None and repo_facts is not None:
        effective_repo_root = repo_facts.repo_root
    if effective_repo_root is None and context is not None and context.repo_root:
        effective_repo_root = context.repo_root

    review_contract_text = _load_review_contract_spec(effective_repo_root)
    system_prompt = _build_system_prompt(
        config,
        is_draft=effective_is_draft,
        output_mode=output_mode,
        review_contract_text=review_contract_text,
    )
    clipped_diff, truncated = _truncate_diff(pr_diff, effective_max_diff_chars)

    user_lines: list[str] = [
        "## 任务目标与反事实基线摘要",
        f"- **任务目标**：{baseline.task_goal}",
        f"- **问题类别**：{baseline.problem_type}",
        f"- **期望归属层**：{baseline.expected_layer}",
        f"- **对齐作用域**：{', '.join(baseline.allowed_scopes) or '未显式限定'}",
        f"- **同级场景**：{', '.join(baseline.sibling_scenarios) or '未声明'}",
        f"- **待移除旧路径**：{', '.join(baseline.expected_removals) or '无'}",
        f"- **契约结构缺陷**：{', '.join(baseline.contract_defects) or '无'}",
    ]
    if context is not None and context.pr_id.strip():
        user_lines.append(f"- **审查对象标识**：{context.pr_id.strip()}")
    if effective_is_draft:
        user_lines.append("- **评审模式**：Draft 早期预审（早期意见，聚焦架构方向与 P0 路线偏差）")
    user_lines.extend(
        [
            "",
            "## 原始任务/PR 契约说明",
            task_spec.strip(),
            "",
        ]
    )
    user_lines.extend(_format_repo_facts_section(repo_facts))
    user_lines.extend(_format_det_blades_section(det_blades))
    user_lines.extend(_format_cases_section(context))
    user_lines.extend(_format_tech_stack_packs_section(effective_repo_root))
    user_lines.append("## 待审查 Diff")
    if truncated:
        user_lines.append(
            f"> 注意：原始 Diff 共 {len(pr_diff)} 字符，已按 `max_diff_chars={effective_max_diff_chars}` 截断；"
            "请结合仓库硬事实按需补读相关源码或调大 `--max-diff-chars`（传 `0` 不截断），切勿在未核查完整变更时盲判通过。"
        )
    body_diff = clipped_diff.rstrip()
    diff_fence = _make_code_fence(body_diff)
    user_lines.extend([f"{diff_fence}diff", body_diff, diff_fence])

    user_prompt = "\n".join(user_lines).strip() + "\n"
    markdown = (
        "# Square 独立审查提示词包\n\n"
        "## System Prompt（审查纪律与输出协议）\n\n"
        f"{system_prompt}\n\n"
        "## User Prompt（任务契约、仓内硬事实、预审结果与 Diff）\n\n"
        f"{user_prompt}"
    )

    return ReviewPromptBundle(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        markdown=markdown,
        active_blades=tuple(config.active_blades),
        truncated_diff=truncated,
        output_mode=output_mode,
    )
