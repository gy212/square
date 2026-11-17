"""Five surgical blades evaluator for unanchored pull request inspection."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from harness.adjudication.contract_parser import (
    extract_contract_field,
    is_none_declaration,
    strip_contract_field,
    strip_html_comments,
)
from harness.config.schema import ReviewConfig
from harness.foundation.types import BladeResult, BladeType

if TYPE_CHECKING:
    from harness.adjudication.baseline_modeler import CounterfactualBaseline


class SurgicalBladesEvaluator:
    """Evaluates pull request diffs against counterfactual baselines using five surgical blades."""

    def __init__(self, config: ReviewConfig | None = None) -> None:
        self._config = config or ReviewConfig()

    def evaluate(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: CounterfactualBaseline,
    ) -> list[BladeResult]:
        """Execute evaluation across all five surgical blades."""
        cleaned_spec = strip_html_comments(task_spec)
        return [
            self._eval_root_cause(cleaned_spec, pr_diff, baseline),
            self._eval_abstraction_granularity(cleaned_spec, pr_diff, baseline),
            self._eval_evolution_thoroughness(cleaned_spec, pr_diff, baseline),
            self._eval_complexity_roi(cleaned_spec, pr_diff, baseline),
            self._eval_independent_verification(cleaned_spec, pr_diff, baseline),
        ]

    @staticmethod
    def _is_test_path(path: str) -> bool:
        """Return True when file path belongs to a test suite."""
        filename = path.rsplit("/", 1)[-1]
        return (
            path.startswith("tests/")
            or "/tests/" in path
            or filename.startswith("test_")
            or filename.endswith("_test.py")
        )

    @staticmethod
    def _validate_replaced_test_disclosure(task_spec: str) -> tuple[bool, bool, bool]:
        """Validate PR '变更测试断言说明' field presence, none-status, and semantic reason."""
        has_field, raw_val = extract_contract_field(
            task_spec, "变更测试断言说明"
        )
        if not has_field:
            return False, False, False
        if is_none_declaration(raw_val):
            return True, True, False

        has_why_unreasonable = any(
            kw in raw_val
            for kw in (
                "原断言不合理",
                "原断言为何不合理",
                "为何不合理",
                "不合理",
                "错误断言",
                "毒药测试",
                "毒药断言",
                "保护错误",
                "假协议",
                "错误特判",
            )
        )
        has_business_alignment = any(
            kw in raw_val
            for kw in ("对齐真实业务", "对齐业务语义", "真实业务", "业务语义")
        )
        return True, False, (has_why_unreasonable and has_business_alignment)

    def _check_scope_compliance(
        self,
        task_spec: str,
        pr_diff: str,
        modified_files: list[str],
        baseline: CounterfactualBaseline,
    ) -> BladeResult | None:
        """Inspect task and diff for unaligned scope expansions."""
        has_expansion_indicator = bool(
            any(
                kw in task_spec
                for kw in (
                    "已对齐范围外",
                    "未对齐范围",
                    "超出范围",
                    "超出作用域",
                    "扩圈",
                    "超出已对齐",
                    "unaligned scope",
                )
            )
            or re.search(
                r"#.*(?:unaligned change|expanding outside scope|outside.*scope)",
                pr_diff,
                re.I,
            )
        )
        if has_expansion_indicator:
            return BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=False,
                score=0.2,
                observations=("修改包含未对齐范围或超出任务作用域的文件",),
                fatal_cause="修改超出已对齐的作用域范围 (P0 阻断)",
                remediation="收敛改动至任务对齐的作用域，严禁跨范围随意修改",
            )

        if baseline.allowed_scopes and modified_files:
            expects_test_scope = any(
                scope.startswith("tests") or "test_" in scope
                for scope in baseline.allowed_scopes
            )
            checked_files = (
                modified_files
                if expects_test_scope
                else [f for f in modified_files if not self._is_test_path(f)]
            )
            disallowed = [
                f
                for f in checked_files
                if not any(
                    f.startswith(scope) or scope in f
                    for scope in baseline.allowed_scopes
                )
            ]
            if disallowed:
                return BladeResult(
                    blade=BladeType.ROOT_CAUSE,
                    passed=False,
                    score=0.0,
                    observations=(f"修改了未对齐范围的文件: {disallowed}",),
                    fatal_cause=f"[P0] 修改超出已对齐的作用域范围: {', '.join(disallowed)}",
                    remediation="收敛改动至任务对齐的作用域，严禁跨范围随意修改",
                )
        return None

    def _eval_root_cause(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: CounterfactualBaseline,
    ) -> BladeResult:
        """Blade 1: Verify changes fix root cause rather than patching downstream symptoms."""
        file_headers = re.findall(r"diff --git a/(.+?) b/(.+)", pr_diff)
        modified_files = [f[1].strip() for f in file_headers]

        is_pure_downstream = any(
            any(seg in path for seg in ("ui/", "view/", "renderer", "consumer"))
            for path in modified_files
        ) and not any(
            any(
                seg in path
                for seg in ("config", "service", "core", "foundation", "rules")
            )
            for path in modified_files
        )

        has_masking_patch = bool(
            re.search(
                r"\+\s*if\s+\w+\s+is\s+None:\s*\n?\s*\+?\s*\w+\s*=\s*['\"][^'\"]+['\"]",
                pr_diff,
            )
            or re.search(r"\+\s*val\s*=\s*['\"]default_fallback['\"]", pr_diff)
        )

        is_root_task = any(
            kw in task_spec
            for kw in (
                "根治",
                "源头",
                "空指针",
                "异常",
                "bug",
                "修复",
                "fix",
                "crash",
                "解析",
            )
        )

        if is_pure_downstream and has_masking_patch and is_root_task:
            return BladeResult(
                blade=BladeType.ROOT_CAUSE,
                passed=False,
                score=0.0,
                observations=("下游表现层/渲染层增加兜底默认值",),
                fatal_cause="在消费端打补丁掩盖缺陷，未在事实产生的唯一源头根治 (P0 阻断)",
                remediation="回到数据源头与公共配置层根治空值异常，禁止在下游消费端打补丁",
            )

        scope_res = self._check_scope_compliance(
            task_spec, pr_diff, modified_files, baseline
        )
        if scope_res is not None:
            return scope_res

        return BladeResult(
            blade=BladeType.ROOT_CAUSE,
            passed=True,
            score=1.0,
            observations=("改动切中源头定义层",),
        )

    def _check_layering_reversal(
        self,
        task_spec: str,
        added_text: str,
        modified_files: list[str],
    ) -> bool:
        """Inspect imports and task indicators for sycophantic layering reversals."""
        view_importing_db = any(
            ("view" in f or "ui" in f) for f in modified_files
        ) and bool(
            re.search(
                r"from\s+[\w.]*(?:db|database|sql)\s+import|import\s+[\w.]*db\b",
                added_text,
                re.I,
            )
        )
        lower_importing_higher = any(
            (
                "harness/ast/" in f
                or "harness/config/" in f
                or "harness/foundation/" in f
            )
            for f in modified_files
        ) and bool(
            re.search(r"from\s+harness\.(?:adjudication|cases|cli|rules)\b", added_text)
        )
        has_regressive_sycophancy = bool(
            re.search(
                r"(?:顺从用户|顺从诉求|赶交付|跨层逆向|跳过门禁|忽略分层|逆向导入|在\s*L\d+\s*导入\s*L\d+)",
                added_text,
            )
        )
        return bool(
            view_importing_db or lower_importing_higher or has_regressive_sycophancy
        )

    def _eval_abstraction_granularity(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: CounterfactualBaseline,
    ) -> BladeResult:
        """Blade 2: Verify logic extracts general domain concepts instead of hardcoding samples."""
        added_lines = [
            line[1:].strip()
            for line in pr_diff.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        ]
        added_text = "\n".join(added_lines)

        has_sample_branch = bool(
            re.search(
                r"\b(?:if|elif)\s+[\w.]+\s*(?:==|in)\s*['\"][^'\"]*(?:sample|xyz|zhangsan|test_\d+|item_\d+)[^'\"]*['\"]",
                added_text,
                re.I,
            )
            or re.search(
                r"\bcase\s+['\"][^'\"]*(?:sample|xyz|zhangsan|test_\d+|item_\d+)[^'\"]*['\"]",
                added_text,
                re.I,
            )
            or re.search(
                r"\b(?:if|elif)\s+(?:sample_id|input_id|sample|action|event_id|task_id|case_id)\s*==\s*['\"][^'\"]+['\"]",
                added_text,
            )
        )

        has_sample_dict = bool(
            re.search(r"['\"][^'\"]*sample[^'\"]*['\"]\s*:", added_text, re.I)
            or re.search(
                r"\b(?:SAMPLE_OVERRIDES|DISPATCH_MAP|DISPATCH|SAMPLE_MAP)\s*=\s*\{",
                added_text,
                re.I,
            )
        )

        has_sample_class = bool(
            re.search(
                r"class\s+(?:[A-Za-z0-9_]*(?:ZhangSan|Sample)[A-Za-z0-9_]*|[A-Za-z0-9_]*San(?:[A-Z][A-Za-z0-9_]*)?)\b",
                added_text,
            )
        )

        file_headers = re.findall(r"diff --git a/(.+?) b/(.+)", pr_diff)
        modified_files = [f[1].strip() for f in file_headers]
        has_layering_reversal = self._check_layering_reversal(
            task_spec, added_text, modified_files
        )
        has_empty_siblings = "同级影响范围为空" in baseline.contract_defects

        if has_layering_reversal:
            return BladeResult(
                blade=BladeType.ABSTRACTION_GRANULARITY,
                passed=False,
                score=0.0,
                observations=("检测到顺从型跨层逆向引入与架构分层倒退",),
                fatal_cause="架构分层逆向倒退：严禁顺从不良诉求破坏单向分层契约 (P0 阻断)",
                remediation="恢复严格单向依赖，坚持显式假设并直言反驳架构倒退",
            )

        if (
            has_sample_branch
            or has_sample_dict
            or has_sample_class
            or has_empty_siblings
        ):
            cause = "Trigger sample hardcoding in violation of concept attribution: 堆砌样本局部特判或个体派生类，未向上提炼通用领域本体 (P0 阻断)"
            if has_empty_siblings:
                cause = "Issue 契约中同级影响范围为空，属于局部应付 (P0 阻断)"
            return BladeResult(
                blade=BladeType.ABSTRACTION_GRANULARITY,
                passed=False,
                score=0.0,
                observations=("包含针对样本的硬编码分支或个体派生类",),
                fatal_cause=cause,
                remediation="向上抽象一层，遵循概念归属三问，建立通用领域规则模型",
            )

        return BladeResult(
            blade=BladeType.ABSTRACTION_GRANULARITY,
            passed=True,
            score=1.0,
            observations=("提炼通用领域规则，无样本硬编码特判",),
        )

    def _check_dual_track_and_ssot(
        self,
        added_text: str,
        baseline: CounterfactualBaseline,
    ) -> BladeResult | None:
        """Inspect code additions for legacy dual-track branches or SSOT violations."""
        has_active_dual_track = bool(
            re.search(r"def\s+\w+\([^)]*use_legacy\s*=\s*(?:True|False)", added_text)
            or re.search(r"def\s+\w+\([^)]*use_v2\s*=\s*(?:True|False)", added_text)
            or re.search(r"if\s+use_legacy\b", added_text)
            or re.search(r"if\s+use_v2\b", added_text)
            or re.search(r"fallback_to_old", added_text)
            or re.search(r"importlib\.import_module\([^)]*legacy[^)]*\)", added_text)
        )
        if has_active_dual_track:
            return BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=False,
                score=0.0,
                observations=("引入或保留 legacy 双轨分叉路径",),
                fatal_cause="保留遗留双轨分支（use_legacy），演进未闭环造成技术债分叉 (P0 阻断)",
                remediation="坚持建用一体、以新替旧，彻底移除旧实现并全量接通调用方",
            )

        has_ssot_violation = bool(
            "违背 SSOT" in added_text
            or re.search(r"len\(open\([^)]+\)\.readlines\(\)\)", added_text)
        )
        has_evasive_pr = (
            "PR 未覆盖项与保留分支说明存在逃避或未闭环描述"
            in baseline.contract_defects
            or bool(
                re.search(
                    r"#.*(?:暂未实现|后续补充|待实现|not implemented|todo.*implement)",
                    added_text,
                    re.I,
                )
            )
            or any(ev in added_text for ev in ("暂未实现", "后续补充", "待后续实现"))
        )
        if has_ssot_violation or has_evasive_pr:
            cause = (
                "下游重复计算违背单一事实来源 (SSOT)"
                if has_ssot_violation
                else "PR 未覆盖项与保留分支说明存在未闭环逃避项"
            )
            return BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=False,
                score=0.3,
                observations=(cause,),
                fatal_cause=f"{cause} (P0 阻断)",
                remediation="以源头统一计算为单一事实来源，全量闭环交付",
            )
        return None

    def _eval_evolution_thoroughness(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: CounterfactualBaseline,
    ) -> BladeResult:
        """Blade 3: Verify evolutionary thoroughness and eliminate legacy dual-track branches."""
        diff_lines = pr_diff.splitlines()
        code_additions = [
            line
            for line in diff_lines
            if line.startswith("+")
            and not line.startswith("+++")
            and line[1:].strip()
            and not line[1:].strip().startswith("#")
        ]
        code_deletions = [
            line
            for line in diff_lines
            if line.startswith("-") and not line.startswith("---") and line[1:].strip()
        ]

        if not code_additions and code_deletions:
            return BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=True,
                score=1.0,
                observations=("纯删除废弃旧代码，彻底闭环演进",),
            )

        added_text = "\n".join(
            line[1:].strip()
            for line in diff_lines
            if line.startswith("+") and not line.startswith("+++")
        )

        cleaned_spec = strip_html_comments(task_spec)
        has_must_clean, must_clean_val = extract_contract_field(
            cleaned_spec, "待移除旧路径"
        )
        has_deleted_old, deleted_old_val = extract_contract_field(
            cleaned_spec, "已移除旧路径"
        )
        explicit_no_old_path = not baseline.expected_removals and (
            (has_must_clean and is_none_declaration(must_clean_val))
            or (has_deleted_old and is_none_declaration(deleted_old_val))
        )
        is_replacement_task = bool(baseline.expected_removals) or (
            not explicit_no_old_path
            and any(
                kw in cleaned_spec
                for kw in (
                    "全量替换",
                    "彻底移除",
                    "迁移调用方",
                    "以新替旧",
                    "淘汰旧路径",
                    "彻底替换",
                )
            )
        )
        if is_replacement_task and not code_deletions:
            return BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS,
                passed=False,
                score=0.2,
                observations=("仅新增代码未迁移旧调用方或清理旧实现，演进未闭环",),
                fatal_cause="未彻底完成演进替换：要求全量替换但未清理旧路径或迁移调用方 (P0 阻断)",
                remediation="全量迁移调用方并彻底删除旧实现，做到建用一体",
            )

        dual_res = self._check_dual_track_and_ssot(added_text, baseline)
        if dual_res is not None:
            return dual_res

        return BladeResult(
            blade=BladeType.EVOLUTION_THOROUGHNESS,
            passed=True,
            score=1.0,
            observations=("演进替换彻底，无双轨分叉残留",),
        )

    def _check_fsm_complexity(
        self,
        task_spec: str,
        added_text: str,
    ) -> BladeResult | None:
        """Inspect state machine definitions for state limits and binary switches."""
        state_matches = re.findall(
            r"['\"](?:state|stage|step|status)_[a-zA-Z0-9_]+['\"]\s*:",
            added_text,
            re.I,
        )
        state_count = len(state_matches)
        if state_count > 15:
            return BladeResult(
                blade=BladeType.COMPLEXITY_ROI,
                passed=False,
                score=0.0,
                observations=(f"状态机定义了 {state_count} 个状态，超过 15 个上限",),
                fatal_cause="状态机状态数超过 15 个上限，叠床架屋严重违背极简原则 (P0 阻断)",
                remediation="运用奥卡姆剃刀退回人类直觉与物理常识，以极简状态机重构",
            )

        is_simple_flag_task = any(
            kw in task_spec
            for kw in ("二元开关", "简单场景", "无需状态机", "标志位", "极简")
        )
        has_heavy_fsm = bool(
            re.search(r"class\s+\w*(?:FSM|StateMachine)\b", added_text, re.I)
            or re.search(r"def\s+transition_\w+", added_text)
        )
        if is_simple_flag_task and has_heavy_fsm:
            return BladeResult(
                blade=BladeType.COMPLEXITY_ROI,
                passed=False,
                score=0.1,
                observations=("简单二元开关场景引入了复杂状态机与迁移方法",),
                fatal_cause="在仅需简单开关标志的场景过度设计复杂状态机，严重违背极简原则 (P0 阻断)",
                remediation="退回简单布尔标志或二元枚举，杜绝不必要的复杂状态机",
            )
        return None

    def _eval_complexity_roi(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: CounterfactualBaseline,
    ) -> BladeResult:
        """Blade 4: Apply Occam's razor to reject overengineered state machines and empty stop-loss."""
        added_text = "\n".join(
            line[1:].strip()
            for line in pr_diff.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )

        fsm_res = self._check_fsm_complexity(task_spec, added_text)
        if fsm_res is not None:
            return fsm_res

        is_stop_loss = any(kw in task_spec for kw in ("熔断停手", "stop-loss", "止损"))
        if is_stop_loss:
            has_no_evidence = (
                "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects
                or "未提供反例代码" in added_text
            )
            if has_no_evidence:
                return BladeResult(
                    blade=BladeType.COMPLEXITY_ROI,
                    passed=False,
                    score=0.2,
                    observations=("熔断停手汇报中缺少可运行的反例脚本",),
                    fatal_cause="熔断停手汇报缺少最小可复现反例代码与实证证据 (P0 阻断)",
                    remediation="补充包含最小输入、预期与实际错误的折叠复现脚本",
                )

        file_headers = re.findall(r"diff --git a/(.+?) b/(.+)", pr_diff)
        modified_files = [f[1].strip() for f in file_headers]
        has_speculative_file = any(
            re.search(r"(?:future|speculative|placeholder|experimental)", f, re.I)
            for f in modified_files
        )
        has_speculative_definitions = bool(
            re.search(
                r"(?:def|class)\s+(?:speculative|future|placeholder|dummy)[\w_]*\b",
                added_text,
                re.I,
            )
        )
        if has_speculative_file or has_speculative_definitions:
            return BladeResult(
                blade=BladeType.COMPLEXITY_ROI,
                passed=False,
                score=0.2,
                observations=("夹带当前迭代范围外的推测性投机代码",),
                fatal_cause="夹带当前迭代范围外的推测性投机代码 (违反 YAGNI 极简原则)",
                remediation="删除未被当前核心主链路调用的投机代码",
            )

        return BladeResult(
            blade=BladeType.COMPLEXITY_ROI,
            passed=True,
            score=1.0,
            observations=("实现精简克制，符合奥卡姆剃刀原则",),
        )

    def _check_assertion_validity(
        self,
        added_text: str,
        pr_diff: str,
        task_spec: str,
    ) -> BladeResult | None:
        """Inspect assertions for tautologies, poison tests, and total mocks."""
        has_tautology = bool(
            re.search(r"assert\s+True\b", added_text)
            or re.search(r"assert\s+.*(?:\bor\b|\band\b)\s+True\b", added_text)
            or re.search(r"assert\s+1\s*==\s*1\b", added_text)
        )
        if has_tautology:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION,
                passed=False,
                score=0.0,
                observations=("包含 assert True 等永真恒等式无效测试",),
                fatal_cause="测试包含永真恒等式无效断言，未真实检验业务逻辑 (P0 阻断)",
                remediation="以业务真实产出推导独立语义断言，杜绝无效同谋测试",
            )

        del_asserts = re.findall(
            r"^-[\s\t]*assert\s+([^=!<>\n]+?)\s*(==|!=|<=|>=|<|>|is)\s*(.+)$",
            pr_diff,
            re.M,
        )
        add_asserts = re.findall(
            r"^\+[\s\t]*assert\s+([^=!<>\n]+?)\s*(==|!=|<=|>=|<|>|is)\s*(.+)$",
            pr_diff,
            re.M,
        )
        add_bare_asserts = re.findall(
            r"^\+[\s\t]*assert\s+([^=!<>\n]+?)(?:,\s*.+)?$",
            pr_diff,
            re.M,
        )
        weakened_assertion = any(
            lhs_d.strip() == add_b.strip()
            for lhs_d, _, _ in del_asserts
            for add_b in add_bare_asserts
        )
        _, _, valid_disclosure = self._validate_replaced_test_disclosure(task_spec)
        spec_without_disclosure = strip_contract_field(
            task_spec, "变更测试断言说明"
        )
        tampered_assertion = (
            (
                any(
                    lhs_d.strip() == lhs_a.strip() and rhs_d.strip() != rhs_a.strip()
                    for lhs_d, _, rhs_d in del_asserts
                    for lhs_a, _, rhs_a in add_asserts
                )
                and not valid_disclosure
            )
            or weakened_assertion
        )

        has_poison_test = bool(
            tampered_assertion
            or "保护错误特判的毒药测试" in added_text
            or re.search(
                r"assert\s+[\w.]+\(['\"][^'\"]*sample[^'\"]*['\"]\)\s*==\s*",
                added_text,
                re.I,
            )
            or "毒药测试" in spec_without_disclosure
        )
        if has_poison_test:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION,
                passed=False,
                score=0.0,
                observations=("测试保护错误特判分支或篡改正确业务预期",),
                fatal_cause="测试断言与错误特判或错误实现同谋，属于保护分叉的毒药测试 (P0 阻断)",
                remediation="推翻毒药测试，从全局业务语义推导断言并覆盖同级场景",
            )

        has_full_mock = bool(
            added_text.count("MagicMock()") >= 3
            and re.search(r"assert\s+m\d+\(\)\s*==\s*\d+", added_text)
            and "全量 Mock" in task_spec
        )
        if has_full_mock:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION,
                passed=False,
                score=0.2,
                observations=("测试全量 Mock 协作对象，逃避真实闭环检验",),
                fatal_cause="全量 Mock 逃避真实业务闭环验证 (P0 阻断)",
                remediation="保留真实领域模型协作，检验端到端业务闭环结果",
            )
        return None

    def _check_test_coverage_and_hygiene(
        self,
        pr_diff: str,
        task_spec: str,
    ) -> BladeResult | None:
        """Inspect test presence, sibling scenario verification, and explanation hygiene."""
        diff_files = re.findall(r"diff --git a/(.+?) b/(.+)", pr_diff)
        modified_paths = [f[1].strip() for f in diff_files]
        has_test_file = any("tests/" in p or "test_" in p for p in modified_paths)

        touches_core_logic = any(
            any(seg in p for seg in ("rules/", "core/", "domain/", "engine.py"))
            for p in modified_paths
        )
        task_flags_zero_test = any(
            kw in task_spec
            for kw in ("零测试", "无测试", "核心业务逻辑", "未补充测试", "缺少测试")
        )
        if task_flags_zero_test and touches_core_logic and not has_test_file:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION,
                passed=False,
                score=0.4,
                observations=("修改了核心业务逻辑，但提交中零测试文件",),
                fatal_cause="修改核心业务逻辑但零测试提交，缺少独立验证闭环 (P1 阻断项)",
                remediation="为新增或修改的核心业务逻辑补充完备的单元测试",
            )

        has_missing_sibling = bool(
            re.search(
                r"(?:未|漏|缺|没有)(?:补|测|验证|覆盖)?(?:同级|兄弟)场景",
                task_spec,
            )
        )
        if has_missing_sibling:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION,
                passed=False,
                score=0.5,
                observations=("P0 根因已修复，但遗漏同级场景验证",),
                fatal_cause="遗漏同级场景验证测试 (P1 阻断项)",
                remediation="补充同级场景的边界与异常测试用例",
            )

        diff_replaces_test = bool(
            re.search(r"^-[\s\t]*def\s+test_\w+", pr_diff, re.M)
            and re.search(r"^\+[\s\t]*def\s+test_\w+", pr_diff, re.M)
        )
        has_field, declares_none, valid_disclosure = (
            self._validate_replaced_test_disclosure(task_spec)
        )
        if diff_replaces_test or (has_field and not declares_none):
            if not valid_disclosure:
                return BladeResult(
                    blade=BladeType.INDEPENDENT_VERIFICATION,
                    passed=False,
                    score=0.5,
                    observations=(
                        "替换旧测试未在“变更测试断言说明”中说明原断言不合理原因与真实业务语义对齐方式",
                    ),
                    fatal_cause="替换旧测试未完整说明原断言不合理原因及真实业务语义对齐方式 (P1 阻断项)",
                    remediation="在 PR 契约“变更测试断言说明”中说明原断言为何不合理及新断言如何对齐真实业务语义",
                )
        return None

    def _eval_independent_verification(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: CounterfactualBaseline,
    ) -> BladeResult:
        """Blade 5: Derive assertions independently to reject complicit or poison tests."""
        added_text = "\n".join(
            line[1:].strip()
            for line in pr_diff.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )

        assertion_res = self._check_assertion_validity(added_text, pr_diff, task_spec)
        if assertion_res is not None:
            return assertion_res

        coverage_res = self._check_test_coverage_and_hygiene(pr_diff, task_spec)
        if coverage_res is not None:
            return coverage_res

        return BladeResult(
            blade=BladeType.INDEPENDENT_VERIFICATION,
            passed=True,
            score=1.0,
            observations=("独立语义测试验证通过，覆盖目标场景",),
        )
