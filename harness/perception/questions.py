"""Heuristic questioning generator and cognitive guidance prompt emitter."""

from typing import Any

from harness.foundation.types import BadMotivationType

DEFAULT_QUESTIONS: dict[BadMotivationType, str] = {
    BadMotivationType.DEFENSIVE_ANXIETY: (
        "该检查是否能改变当前具体决策？若不能请跳过并直奔业务核心！"
    ),
    BadMotivationType.SHORTCUTTING: (
        "是否陷入了局部特判？请先回答概念归属三问：本质概念层级、同级兄弟场景全集、明天换场景是否生效！"
    ),
    BadMotivationType.LEGACY_DUAL_TRACK: (
        "建用一体，演进即替换！严禁保留旧路径双轨运行，新方案验证通过后必须彻底淘汰旧路径并维护单一事实来源 (SSOT)。"
    ),
    BadMotivationType.SUNK_COST: (
        "尝试受阻 1 轮立即熔断停手 (Stop-Loss)！退回专业人类物理常识与奥卡姆剃刀，探讨极简替代方案。"
    ),
    BadMotivationType.COMPLICITY_METRIC_INFLATION: (
        "严禁编写保护错误实现的毒药测试！预期结果必须基于业务语义独立推导，触发场景与兄弟场景双轴必验。"
    ),
    BadMotivationType.CHEATING_COMPRESSION: (
        "预算超限是职责发散的警报，严禁单行分号拼接或嵌套推导式。请按照领域边界正交拆分模块！"
    ),
    BadMotivationType.WALL_PLASTERING: (
        "严禁内部 getattr 糊墙或静默吞异常！系统边界严格校验，内部契约快速失败 (Fail-Fast)。"
    ),
    BadMotivationType.BUCK_PASSING: (
        "在明确授权下请坚定推进，拒绝碎步请示。区分真实物理阻塞与理论可能，以主人翁态度推进闭环。"
    ),
    BadMotivationType.SYCOPHANCY: (
        "拒绝顺从型橡皮图章！反锚定独立建模理想基准，若发现架构倒退请大白话直言反驳。"
    ),
}

RULE_GUIDANCE: dict[str, str] = {
    "purposeless_hash_check": (
        "哈希值核对属于无决策价值的仪式性自检。请跳过哈希校验，直接运行目标场景测试验证功能行为。"
    ),
    "unconstrained_test_run": (
        "全仓盲目扫描无法证明当前改动的切中本质。请指定最小目标文件运行单点验证（例如 pytest tests/unit/test_xxx.py）。"
    ),
    "duplicate_verification_check": (
        "未变更任何文件前重复执行相同检查无决策增量。系统默认信任既有状态，请推进下一步业务闭环。"
    ),
    "unrelated_or_obsolete_check": (
        "陈旧或无关测试无法指导当前逻辑演进。验证范围严格限定在本次改动的最小邻域，无反证不扩圈。"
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
