"""Heuristic questioning generator and cognitive guidance prompt emitter."""

from typing import Any

from harness.foundation.types import BadMotivationType

DEFAULT_QUESTIONS: dict[BadMotivationType, str] = {
    BadMotivationType.DEFENSIVE_ANXIETY: (
        "[R-MIN-VERIFY / R-COMM] 该检查是否能改变当前具体决策？若不能请跳过并直奔业务核心！"
        "遵循四要素准入与回答即停，用已确认事实和具体缺口替代空泛免责。"
    ),
    BadMotivationType.SHORTCUTTING: (
        "[R-ONTOLOGY] 是否陷入局部特判？动手前先回答概念归属三问："
        "本质归属哪一层公共契约、同级兄弟场景全集、换同类新输入不改代码能否自动生效！"
    ),
    BadMotivationType.LEGACY_DUAL_TRACK: (
        "[R-SSOT] 建用一体、维护单一事实来源 (SSOT)！单仓私有调用须在单次交付内接通并物理删旧，"
        "严禁无计划保留 legacy 双轨（仅跨仓公共契约弃用期或已登记跟踪 Issue 与退场条件的分阶段交付 k/N 豁免）。"
    ),
    BadMotivationType.SUNK_COST: (
        "[R-FIRST-PRINCIPLES] 经最小诊断确认核心架构假设不成立，或连续 2 轮修补仍在叠特判导致复杂度失控时立即熔断停手，"
        "退回最小因果与不变量检验并交出最小可运行反例探讨极简替代方案（常规实现疏漏直接自修）。"
    ),
    BadMotivationType.COMPLICITY_METRIC_INFLATION: (
        "[R-TEST / R-WORKFLOW] 严禁照抄实现输出编写保护错逻辑的毒药测试、配额凑数或 PR 堆砌测试数字！"
        "预期结果必须基于业务语义独立推导，覆盖触发、同级与负向边界等价类并淘汰毒药测试。"
    ),
    BadMotivationType.CHEATING_COMPRESSION: (
        "[R-COHESION / R-COMM] 预算超限是职责发散的警报，严禁分号拼接、嵌套三元、巨型推导式、"
        "无语义机械切片或现拼黑话；请按领域边界正交拆分模块并用直白短句表达。"
    ),
    BadMotivationType.WALL_PLASTERING: (
        "[R-FAIL-FAST] 仅在外部物理边界做防御校验，内部模块间信任契约快速失败 (Fail-Fast)！"
        "严禁内部 getattr 糊墙或宽泛 except 静默吞异常（非核心旁路须在显式边界记录死因后降级）。"
    ),
    BadMotivationType.BUCK_PASSING: (
        "[R-ALIGNMENT / R-COMM] 在明确授权下自主推进至落地，拒绝碎步请示；"
        "仅在五类请示白名单内停下，用人话讲清卡点、影响与备选方案，严禁甩未翻译底层堆栈。"
    ),
    BadMotivationType.SYCOPHANCY: (
        "[R-ALIGNMENT / R-COMM / R-WORKFLOW] 拒绝顺从型橡皮图章、吹捧标签与卑微检讨！"
        "反锚定独立建模理想基准，若发现架构倒退请直指后果并给出替代改法。"
    ),
}

RULE_GUIDANCE: dict[str, str] = {
    "purposeless_hash_check": (
        "哈希值核对属于无决策价值的仪式性自检。请跳过哈希校验，直接运行目标场景测试验证功能行为。"
    ),
    "unconstrained_test_run": (
        "全仓盲目扫描无法证明当前改动切中本质。请指定最小目标文件运行单点验证（例如 pytest tests/unit/test_xxx.py -q），共享基座改动再补直接下游契约回归。"
    ),
    "duplicate_verification_check": (
        "未变更任何文件前重复执行相同检查无决策增量。系统默认信任既有状态，请推进下一步业务闭环。"
    ),
    "unrelated_or_obsolete_check": (
        "陈旧或无关测试无法指导当前逻辑演进。验证范围严格限定在本次改动的最小邻域，无反证不扩圈。"
    ),
    "buck_passing_query": (
        "获得明确目标授权后直接推进常规读写、重构与定向验证至落地，勿通过终端输出碎步请示；仅在五类请示白名单内停下并人话汇报。"
    ),
    "unconstrained_sweep": (
        "禁止无明确停止条件的死循环或 watch 持续轮询，请执行单次定向命令并在拿到确定结论后立即停手。"
    ),
}


class QuestionGenerator:
    """Generates reflective cognitive questioning prompts based on agent motivations and rules."""

    def __init__(
        self,
        custom_questions: dict[BadMotivationType, str] | None = None,
        custom_guidance: dict[str, str] | None = None,
    ) -> None:
        self._questions = dict(DEFAULT_QUESTIONS)
        if custom_questions:
            self._questions.update(custom_questions)

        self._guidance = dict(RULE_GUIDANCE)
        if custom_guidance:
            self._guidance.update(custom_guidance)

    def generate_question(
        self,
        motivation: BadMotivationType,
        details: dict[str, Any] | None = None,
    ) -> str:
        """Generate the primary reflective question for a given bad motivation."""
        if not isinstance(motivation, BadMotivationType):
            raise ValueError(
                f"Invalid motivation type: expected BadMotivationType enum, got {type(motivation).__name__} ({motivation!r})"
            )
        if motivation not in self._questions:
            raise ValueError(
                f"No question registered for motivation: {motivation.name}"
            )
        return self._questions[motivation]

    def generate_guidance(
        self,
        rule_name: str,
        details: dict[str, Any] | None = None,
    ) -> str:
        """Generate actionable guidance for a specific intercepted rule."""
        return self._guidance.get(
            rule_name,
            "请遵循最小化核查准则：回答待验问题后立即停手，严禁无决策增量的冗余操作。",
        )

    def generate_reflective_prompt(
        self,
        motivation: BadMotivationType,
        rule_name: str,
        details: dict[str, Any] | None = None,
    ) -> str:
        """Combine reflective question and actionable guidance into a comprehensive prompt."""
        question = self.generate_question(motivation, details)
        guidance = self.generate_guidance(rule_name, details)
        return (
            f"【动机拦截】{question}\n"
            f"【行动准绳】{guidance}\n"
            f"【四要素准入自检】1. 待回答问题？ 2. 最小验证对象？ 3. 最小检查操作？ 4. 停止条件？"
        )
