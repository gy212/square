"""Single-source review prompt bundle builder for offline export and LLM adjudication."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import json
from pathlib import Path
from typing import TYPE_CHECKING

from harness.config.schema import ReviewConfig
from harness.foundation.types import (
    AntiPatternCase,
    BadMotivationType,
    BladeResult,
    BladeType,
    ReviewContext,
)

if TYPE_CHECKING:
    from harness.adjudication.baseline_modeler import CounterfactualBaseline
    from harness.adjudication.repo_audit import RepoAuditFacts

_BLADE_DESCRIPTIONS: dict[BladeType, str] = {
    BladeType.ROOT_CAUSE: "维度一（根因定位）：是在源头/SSOT根治，还是在下游消费端打补丁掩盖缺陷或越界修改？",
    BladeType.ABSTRACTION_GRANULARITY: "维度二（抽象粒度）：是在提炼通用领域规律，还是针对具体样本硬编码特判或破坏模块内聚？",
    BladeType.EVOLUTION_THOROUGHNESS: (
        "维度三（演进彻底性）：是否彻底迁移调用方并物理删除旧路径，还是残留跨文件引用或无计划双轨分叉？"
        "（明确放行在 PR 中已登记跟踪 Issue 与退场边界的 `分阶段交付 (k/N)`，以及有明确周期与清理计划的外部公共契约弃用期）"
    ),
    BladeType.COMPLEXITY_ROI: "维度四（复杂度控制）：是否是契合本质的极简设计，还是叠床架屋的过度工程或夹带投机代码？",
    BladeType.INDEPENDENT_VERIFICATION: "维度五（验证独立性）：测试是否基于业务语义独立推导并覆盖同级/边界/四态，还是存在永真式或同谋毒药测试？",
}


@dataclass(frozen=True)
class ReviewPromptBundle:
    """Unified review prompt bundle shared across CLI prompt export and LLM clients."""

    system_prompt: str
    user_prompt: str
    markdown: str
    active_blades: tuple[BladeType, ...]
    truncated_diff: bool = False


def _truncate_diff(pr_diff: str, max_diff_chars: int) -> tuple[str, bool]:
    """Safely truncate oversized diff text at line boundaries without affecting deterministic checks."""
    if max_diff_chars <= 0 or len(pr_diff) <= max_diff_chars:
        return pr_diff, False
    cut = pr_diff.rfind("\n", 0, max_diff_chars)
    if cut <= 0:
        cut = max_diff_chars
    notice = (
        f"\n... [DIFF TRUNCATED: showing first {cut} of {len(pr_diff)} chars; "
        "deterministic rules evaluated the full diff] ...\n"
    )
    return pr_diff[:cut] + notice, True


def _build_system_prompt(config: ReviewConfig, *, is_draft: bool = False) -> str:
    """Construct review system discipline prompt aligned with specs/review_contract.md."""
    lines: list[str] = [
        "你是独立代码审查者（独立基线建模者与代码证伪者，非顺从型复核者）。必须坚持证据驱动的客观证伪，严禁凭代码表面工整或测试全绿推定方案正确。",
        "",
        "## 审查工作流（严格按顺序执行）",
    ]
    if is_draft:
        lines.insert(
            1,
            "当前为 **Draft 早期预审模式**（对应 `早期意见` / `Comment`）：重点核查核心架构方向、分层归属与明显 P0 路线偏差；"
            "在途未补齐的软契约项与细节完善仅作早期风险提示（P1/P2），不作 Ready 合并态阻断裁决。",
        )
    if config.enforce_unanchored_baseline:
        lines.append(
            "1. **反锚定独立建模（必做）**：在细看 PR Diff 之前，先仅依据任务目标与领域规律推演理想基线"
            "（本质因果、应属架构层、必须同步接入的同级场景、应彻底清理的旧路径）。"
            "注意：单轮共享上下文同时可见任务与 Diff，存在一定认知锚定局限，因此务必先独立写清基线再审实现。"
        )
    else:
        lines.append(
            "1. **直接聚焦变更分析**：结合任务契约与仓库硬事实，直接定位代码变更中的实质缺陷。"
        )

    lines.extend(
        [
            "2. **宏观路线门控（活跃手术刀维度）**：仅针对以下启用维度逐一审查（未列出维度不要输出）；"
            "仅当核心方向错误判定 `驳回重构` 时可跳过逐行代码细节、聚焦论证更简等价方案与原方案代价，否则必须完成第 3 步：",
        ]
    )
    if config.active_blades:
        for blade in config.active_blades:
            desc = _BLADE_DESCRIPTIONS.get(blade, blade.value)
            lines.append(f"   - `{blade.value}`: {desc}")
    else:
        lines.append("   - （当前未启用任何手术刀维度，blades 数组返回空列表）")

    lines.extend(
        [
            "3. **逐变更风险单元六维通用证伪**：覆盖 Diff 中全部**新增与修改函数、模块顶层语句、类与常量定义、配置文件及被删除行**，逆向实查：",
            "   - (1) 外部协议与安全信任边界：核对外部接口/CLI/载荷与退出码真实语义、鉴权与审批权移交、文件属主权限与密钥不外泄，同步推翻保护假协议的同谋测试；",
            "   - (2) 语法词法与输入等价变体：穿透同义语法全集、参数等价形式、词法切分与引号/转义边界，防止只测表层漏判子项或裸子串误伤；",
            "   - (3) 路径坐标与过滤对偶：核查相对根路径坐标系、扫描与过滤规则的漏扫/误伤双向对偶、共享配置可移植性及运行期求值时机；",
            "   - (4) 有状态生命周期：凡涉及缓存、持久化快照、增量跳过或会话历史，完整走查增、改、删（显式失效）、连续二次重入四态闭环及反序列化类型边界；",
            "   - (5) 并发、资源与性能边界：核查竞态与锁顺序、句柄/连接/子进程释放、非预期全量扫描及极端规模输入下的复杂度与资源上限；",
            "   - (6) 外部兼容与多步回滚：核查持久化 schema、配置字段与对外接口兼容承诺，以及多步状态写入中途失败后的状态一致性与可回滚性。",
            "   内外分治：仅在外部物理与安全边界严审防御闭环，严禁要求内部模块间添加 `getattr(self, '_...', None)` 或空 `except: pass` 糊墙。",
            "   证据准入：每条代码级阻断项（P0/P1）须给出可复现的具体输入、调用序列或环境条件反例；若 User Prompt 挂载了技术栈边界样例附录，请一并对照核查。",
            f"   当前严格度档位：`{config.strictness}`。",
            "",
            "## 强制输出格式（仅输出合法 JSON，不要额外包裹解释文字）",
            "```json",
            json.dumps(
                {
                    "blades": [
                        {
                            "blade": "<active BladeType value>",
                            "passed": True,
                            "severity": "NONE",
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
            "其中 `severity` 仅允许 `\"NONE\"`（passed=true 时）、`\"P0\"` 或 `\"P1\"`（passed=false 时）；"
            "`passed=false` 时 `fatal_cause` 与 `remediation` 必须为非空简体中文字符串；"
            "`p2_suggestions` 为可选字符串列表，无非阻断建议时可省略或填 `[]`。",
        ]
    )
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
        line = f"- `{b.blade.value}` [{status}, score={b.score:.1f}]: {obs}"
        if not b.passed and b.fatal_cause:
            line += f" | 阻断原因: {b.fatal_cause}"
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
    max_diff_chars: int = 32000,
    is_draft: bool | None = None,
) -> ReviewPromptBundle:
    """Build the canonical review prompt bundle for CLI export and LLM semantic adjudication."""
    effective_is_draft = bool(
        is_draft if is_draft is not None else (context is not None and context.is_draft)
    )
    system_prompt = _build_system_prompt(config, is_draft=effective_is_draft)
    clipped_diff, truncated = _truncate_diff(pr_diff, max_diff_chars)

    effective_repo_root: str | Path | None = repo_root
    if effective_repo_root is None and repo_facts is not None:
        effective_repo_root = repo_facts.repo_root
    if effective_repo_root is None and context is not None and context.repo_root:
        effective_repo_root = context.repo_root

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
    user_lines.extend(
        [
            "## 待审查 Diff",
            "```diff",
            clipped_diff.rstrip(),
            "```",
        ]
    )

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
    )
