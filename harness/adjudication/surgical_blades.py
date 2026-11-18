"""Five surgical blades evaluator for unanchored pull request inspection."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import re
from typing import TYPE_CHECKING

from harness.adjudication.contract_parser import (
    SCOPE_FILE_EXTS, extract_contract_field, is_explicit_test_scope,
    is_none_declaration, is_test_file_path, path_matches_scope,
    strip_contract_field, strip_html_comments,
)
from harness.adjudication.diff_inspector import (
    TestDiffSummary, analyze_test_diff, extract_python_added_code,
    is_doc_file_path, split_block_hunks, split_diff_blocks,
)
from harness.config.schema import ReviewConfig
from harness.foundation.types import BladeResult, BladeType

if TYPE_CHECKING:
    from harness.adjudication.baseline_modeler import CounterfactualBaseline


@dataclass(frozen=True)
class DiffCodeViews:
    """Extracted non-doc code views from unified diff blocks."""

    code_blocks: tuple[tuple[str, str], ...]
    file_skeleton_added: tuple[tuple[str, str], ...]
    skeleton_added: str
    id_literals_added: str
    has_code_additions: bool
    has_code_deletions: bool
    has_deleted_file: bool


def extract_diff_code_views(diff_blocks: list[tuple[str, str]]) -> DiffCodeViews:
    """Build non-doc code views (skeleton and id-literal views) for Blades 1 to 4."""
    code_blocks = [(p, blk) for p, blk in diff_blocks if not is_doc_file_path(p)]
    file_skel, id_chunks, has_add, has_del, has_del_file = [], [], False, False, False
    for path, blk in code_blocks:
        hunks = split_block_hunks(blk)
        if (not path) or path.endswith(".py"):
            skel, id_v = extract_python_added_code(blk), extract_python_added_code(blk, preserve_id_literals=True)
        else:
            raw_added: list[str] = []
            for _, hl in hunks:
                raw_added.extend(tx for tg, tx in hl if tg == "+")
            skel = id_v = "\n".join(raw_added)
        file_skel.append((path, skel))
        if id_v:
            id_chunks.append(id_v)
        has_add = has_add or any(ln.strip() and not ln.strip().startswith("#") for ln in skel.splitlines())
        has_del_file = has_del_file or ("+++ /dev/null" in blk)
        has_del = has_del or any(any(tg == "-" and tx.strip() for tg, tx in hl) for _, hl in hunks)
    return DiffCodeViews(
        tuple(code_blocks), tuple(file_skel), "\n".join(s for _, s in file_skel if s),
        "\n".join(id_chunks), has_add, has_del, has_del_file,
    )

_REMOVAL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_./\-]*$")
_WHY_UNREASONABLE_KWS: tuple[str, ...] = (
    "原断言不合理", "原断言为何不合理", "为何不合理", "不合理", "错误断言",
    "毒药测试", "毒药断言", "保护错误", "假协议", "错误特判", "废弃", "耦合",
    "失效", "过时", "旧断言", "原断言", "旧测试", "升级",
)
_ALIGNMENT_KWS: tuple[str, ...] = (
    "对齐真实业务", "对齐业务语义", "真实业务", "业务语义", "对齐", "规范", "契约", "协议",
)
_BATCH_MIGRATION_KWS: tuple[str, ...] = ("等", "批量", "全量", "同步")
_ASSERT_CMP_RE = re.compile(r"^assert\s+(.+?)\s*(==|!=|<=|>=|<|>|is\s+not|is|not\s+in|in)\s*(.+)$")
_AssertShape = tuple[str, str, str, object, str]


def _parse_assert_shape(canon_stmt: str) -> _AssertShape:
    """Parse canonical assert or check statement into structural tuple for mutation detection."""
    try:
        parse_src = canon_stmt[5:] if canon_stmt.startswith("with ") else canon_stmt
        mod = ast.parse(parse_src)
        if mod.body and isinstance(mod.body[0], ast.Assert):
            test = mod.body[0].test
            if isinstance(test, ast.Compare):
                ops = tuple(type(op).__name__ for op in test.ops)
                rhs = ", ".join(ast.unparse(c) for c in test.comparators)
                return (canon_stmt, "cmp", ast.unparse(test.left), ops, rhs)
            if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
                return (canon_stmt, "not", ast.unparse(test.operand), (), "")
            call_fn = ast.unparse(test.func) if isinstance(test, ast.Call) else ""
            return (canon_stmt, "expr", ast.unparse(test), call_fn, "")
        if mod.body and isinstance(mod.body[0], ast.Expr) and isinstance(mod.body[0].value, ast.Call):
            call = mod.body[0].value
            return (canon_stmt, "expr", ast.unparse(call), ast.unparse(call.func), "")
    except SyntaxError:
        pass
    if m := _ASSERT_CMP_RE.match(canon_stmt):
        lhs, op_raw, rhs = m.group(1).strip(), " ".join(m.group(2).split()), m.group(3).strip()
        return (canon_stmt, "cmp", lhs, (op_raw,), rhs)
    expr = canon_stmt[6:].strip() if canon_stmt.startswith("assert") else canon_stmt
    if expr.startswith("not "):
        return (canon_stmt, "not", expr[4:].strip(), (), "")
    return (canon_stmt, "expr", expr, "", "")


def _assertions_are_mutated_pair(d: _AssertShape, a: _AssertShape) -> bool:
    """Return True when deleted and added assertions represent tampering or weakening."""
    if d[0] == a[0]:
        return False
    if d[1] == "cmp" and a[1] == "cmp":
        return (d[2] == a[2] and (d[3] != a[3] or d[4] != a[4])) or (d[3] == a[3] and d[4] == a[4] and d[2] != a[2])
    if d[1] == "cmp":
        return d[2] == a[2] or (a[1] == "not" and a[2] == d[0][7:])
    if a[1] == "cmp":
        return d[2] == a[2] or (d[1] == "not" and d[2] == a[0][7:])
    return (d[2] == a[2] and d[1] != a[1]) or (d[1] == "expr" and a[1] == "expr" and bool(d[3] and d[3] == a[3]))


def _has_mutated_assertions(
    scope_assert_deltas: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...],
) -> bool:
    """Return True when any test scope exhibits tampered or weakened assertion pairs."""
    for del_stmts, add_stmts in scope_assert_deltas:
        del_shapes = [_parse_assert_shape(s) for s in del_stmts]
        add_shapes = [_parse_assert_shape(s) for s in add_stmts]
        if any(_assertions_are_mutated_pair(d, a) for d in del_shapes for a in add_shapes):
            return True
    return False


def _contains_ident(text: str, ident: str) -> bool:
    """Return True when ident appears in text bounded from adjacent ASCII identifier chars."""
    return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(ident)}(?![A-Za-z0-9_])", text))


def _contains_file_target(text: str, file_path: str) -> bool:
    """Return True when text references file_path, its filename, or its stem."""
    path_obj = Path(file_path)
    for cand in (file_path, path_obj.name, path_obj.stem):
        if cand and re.search(rf"(?<![A-Za-z0-9_./\-]){re.escape(cand)}(?![A-Za-z0-9_])", text):
            return True
    return False


class SurgicalBladesEvaluator:
    """Evaluates pull request diffs against counterfactual baselines using five surgical blades."""

    def __init__(self, config: ReviewConfig | None = None) -> None:
        self._config = config or ReviewConfig()

    def evaluate(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline
    ) -> list[BladeResult]:
        """Execute evaluation across all five surgical blades."""
        cleaned_spec = strip_html_comments(task_spec)
        diff_blocks = split_diff_blocks(pr_diff)
        code_views = extract_diff_code_views(diff_blocks)
        return [
            self._eval_root_cause(cleaned_spec, pr_diff, baseline, diff_blocks, code_views),
            self._eval_abstraction_granularity(cleaned_spec, pr_diff, baseline, diff_blocks, code_views),
            self._eval_evolution_thoroughness(cleaned_spec, pr_diff, baseline, diff_blocks, code_views),
            self._eval_complexity_roi(cleaned_spec, pr_diff, baseline, diff_blocks, code_views),
            self._eval_independent_verification(cleaned_spec, pr_diff, baseline, diff_blocks),
        ]

    @staticmethod
    def _validate_replaced_test_disclosure(
        task_spec: str,
        modified_tests: set[str] | None = None,
        modified_test_files: set[str] | None = None,
    ) -> tuple[bool, bool, bool]:
        """Validate PR '变更测试断言说明' presence, none-status, and target-bound reason."""
        has_field, raw_val = extract_contract_field(task_spec, "变更测试断言说明")
        if not has_field:
            return False, False, False
        if is_none_declaration(raw_val):
            return True, True, False

        has_why = any(kw in raw_val for kw in _WHY_UNREASONABLE_KWS)
        has_align = any(kw in raw_val for kw in _ALIGNMENT_KWS)
        has_target = True

        if modified_tests:
            if len(modified_tests) <= 3:
                has_target = all(_contains_ident(raw_val, t) for t in modified_tests)
            else:
                all_named = all(_contains_ident(raw_val, t) for t in modified_tests)
                one_named = any(_contains_ident(raw_val, t) for t in modified_tests)
                has_batch_kw = any(kw in raw_val for kw in _BATCH_MIGRATION_KWS)
                has_target = all_named or (one_named and has_batch_kw)
        elif modified_test_files:
            has_target = any(_contains_file_target(raw_val, f) for f in modified_test_files)

        return True, False, (has_why and has_align and has_target)

    def _check_scope_compliance(
        self, task_spec: str, skeleton_added: str,
        modified_files: list[str], baseline: CounterfactualBaseline,
    ) -> BladeResult | None:
        """Inspect task and code diff for unaligned scope expansions."""
        has_expansion_indicator = any(
            kw in task_spec
            for kw in ("已对齐范围外", "未对齐范围", "超出范围", "超出作用域", "扩圈", "超出已对齐", "unaligned scope")
        ) or bool(re.search(r"#.*(?:unaligned change|expanding outside scope|outside.*scope)", skeleton_added, re.I))
        if has_expansion_indicator:
            return BladeResult(
                blade=BladeType.ROOT_CAUSE, passed=False, score=0.2,
                observations=("修改包含未对齐范围或超出任务作用域的文件",),
                fatal_cause="修改超出已对齐的作用域范围 (P0 阻断)",
                remediation="收敛改动至任务对齐的作用域，严禁跨范围随意修改",
            )

        if baseline.allowed_scopes and modified_files:
            expects_test_scope = any(is_explicit_test_scope(s) for s in baseline.allowed_scopes)
            checked = modified_files if expects_test_scope else [f for f in modified_files if not is_test_file_path(f)]
            disallowed = [f for f in checked if not any(path_matches_scope(f, s) for s in baseline.allowed_scopes)]
            if disallowed:
                quoted = ", ".join(f"`{p}`" for p in disallowed)
                return BladeResult(
                    blade=BladeType.ROOT_CAUSE, passed=False, score=0.0,
                    observations=(f"修改了未对齐范围的文件: {quoted}",),
                    fatal_cause=f"[P0] 修改超出已对齐的作用域范围: {', '.join(disallowed)}",
                    remediation="收敛改动至任务对齐的作用域，严禁跨范围随意修改",
                )
        return None

    def _eval_root_cause(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None,
        code_views: DiffCodeViews | None = None,
    ) -> BladeResult:
        """Blade 1: Verify changes fix root cause rather than patching downstream symptoms."""
        blocks = diff_blocks if diff_blocks is not None else split_diff_blocks(pr_diff)
        views = code_views if code_views is not None else extract_diff_code_views(blocks)
        modified_files = [p for p, _ in blocks if p]

        is_pure_downstream = any(
            any(seg in p for seg in ("ui/", "view/", "renderer", "consumer")) for p in modified_files
        ) and not any(
            any(seg in p for seg in ("config", "service", "core", "foundation", "rules")) for p in modified_files
        )

        id_added = views.id_literals_added
        has_masking_patch = bool(
            re.search(r"^[ \t]*if\s+\w+\s+is\s+None:\s*\n?[ \t]*\w+\s*=\s*['\"][^'\"]+['\"]", id_added, re.M)
            or re.search(r"^[ \t]*val\s*=\s*['\"]default_fallback['\"]", id_added, re.M)
        )
        is_root_task = any(
            kw in task_spec for kw in ("根治", "源头", "空指针", "异常", "bug", "修复", "fix", "crash", "解析")
        )
        if is_pure_downstream and has_masking_patch and is_root_task:
            return BladeResult(
                blade=BladeType.ROOT_CAUSE, passed=False, score=0.0,
                observations=("下游表现层/渲染层增加兜底默认值",),
                fatal_cause="在消费端打补丁掩盖缺陷，未在事实产生的唯一源头根治 (P0 阻断)",
                remediation="回到数据源头与公共配置层根治空值异常，禁止在下游消费端打补丁",
            )

        scope_res = self._check_scope_compliance(task_spec, views.skeleton_added, modified_files, baseline)
        if scope_res is not None:
            return scope_res

        return BladeResult(blade=BladeType.ROOT_CAUSE, passed=True, score=1.0, observations=("改动切中源头定义层",))

    @staticmethod
    def _check_layering_reversal(
        file_skeleton_added: tuple[tuple[str, str], ...], skeleton_added: str
    ) -> bool:
        """Inspect per-file code imports and skeleton text for sycophantic layering reversals."""
        for file_path, block_added in file_skeleton_added:
            if not block_added:
                continue
            is_view = not is_test_file_path(file_path) and ("view" in file_path or "ui" in file_path)
            if is_view and re.search(r"from\s+[\w.]*(?:db|database|sql)\s+import|import\s+[\w.]*db\b", block_added, re.I):
                return True
            if ("harness/ast/" in file_path or "harness/config/" in file_path or "harness/foundation/" in file_path) and re.search(
                r"(?:from|import)\s+harness\.(?:adjudication|cases|cli|rules)\b", block_added
            ):
                return True
        return bool(
            re.search(r"(?:顺从用户|顺从诉求|赶交付|跨层逆向|跳过门禁|忽略分层|逆向导入|在\s*L\d+\s*导入\s*L\d+)", skeleton_added)
        )

    def _eval_abstraction_granularity(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None,
        code_views: DiffCodeViews | None = None,
    ) -> BladeResult:
        """Blade 2: Verify logic extracts general domain concepts instead of hardcoding samples."""
        blocks = diff_blocks if diff_blocks is not None else split_diff_blocks(pr_diff)
        views = code_views if code_views is not None else extract_diff_code_views(blocks)
        id_added, skel_added = views.id_literals_added, views.skeleton_added

        has_sample_branch = bool(
            re.search(r"\b(?:if|elif)\s+[\w.]+\s*(?:==|in)\s*['\"][^'\"]*(?:sample|xyz|zhangsan|test_\d+|item_\d+)[^'\"]*['\"]", id_added, re.I)
            or re.search(r"\bcase\s+['\"][^'\"]*(?:sample|xyz|zhangsan|test_\d+|item_\d+)[^'\"]*['\"]", id_added, re.I)
            or re.search(r"\b(?:if|elif)\s+(?:sample_id|input_id|sample|action|event_id|task_id|case_id)\s*==\s*['\"][^'\"]+['\"]", id_added)
        )
        has_sample_dict = bool(
            re.search(r"['\"][^'\"]*sample[^'\"]*['\"]\s*:", id_added, re.I)
            or re.search(r"\b(?:SAMPLE_OVERRIDES|DISPATCH_MAP|DISPATCH|SAMPLE_MAP)\s*=\s*\{", id_added, re.I)
        )
        has_sample_class = bool(
            re.search(r"class\s+(?:[A-Za-z0-9_]*(?:ZhangSan|Sample)[A-Za-z0-9_]*|[A-Za-z0-9_]*San(?:[A-Z][A-Za-z0-9_]*)?)\b", skel_added)
        )
        if self._check_layering_reversal(views.file_skeleton_added, skel_added):
            return BladeResult(
                blade=BladeType.ABSTRACTION_GRANULARITY, passed=False, score=0.0,
                observations=("检测到顺从型跨层逆向引入与架构分层倒退",),
                fatal_cause="架构分层逆向倒退：严禁顺从不良诉求破坏单向分层契约 (P0 阻断)",
                remediation="恢复严格单向依赖，坚持显式假设并直言反驳架构倒退",
            )
        has_empty_siblings = "同级影响范围为空" in baseline.contract_defects or "同级场景覆盖为空" in baseline.contract_defects
        if has_sample_branch or has_sample_dict or has_sample_class or has_empty_siblings:
            cause = "Trigger sample hardcoding in violation of concept attribution: 堆砌样本局部特判或个体派生类，未向上提炼通用领域本体 (P0 阻断)"
            if "同级影响范围为空" in baseline.contract_defects:
                cause = "Issue 契约中同级影响范围为空，属于局部应付 (P0 阻断)"
            elif "同级场景覆盖为空" in baseline.contract_defects:
                cause = "PR 契约中同级场景覆盖为空，属于局部应付 (P0 阻断)"
            return BladeResult(
                blade=BladeType.ABSTRACTION_GRANULARITY, passed=False, score=0.0,
                observations=("包含针对样本的硬编码分支或个体派生类",),
                fatal_cause=cause,
                remediation="向上抽象一层，遵循概念归属三问，建立通用领域规则模型",
            )

        return BladeResult(blade=BladeType.ABSTRACTION_GRANULARITY, passed=True, score=1.0, observations=("提炼通用领域规则，无样本硬编码特判",))

    @staticmethod
    def _find_missing_removals(pr_diff: str, expected_removals: tuple[str, ...]) -> list[str]:
        """Return concrete legacy identifiers or paths absent from diff deletions."""
        concrete = [item.strip() for item in expected_removals if len(item.strip()) >= 2 and _REMOVAL_IDENT_RE.match(item.strip())]
        if not concrete:
            return []
        deleted_lines = "\n".join(ln[1:] for ln in pr_diff.splitlines() if ln.startswith("-") and not ln.startswith("---"))
        deleted_files = re.findall(r"^--- a/([^\r\n]+)\r?\n\+\+\+ /dev/null$", pr_diff, re.M)
        missing: list[str] = []
        for target in concrete:
            candidates = {target}
            if "/" in target or target.lower().endswith(SCOPE_FILE_EXTS):
                name, stem = Path(target).name, Path(target).stem
                if len(name) >= 2:
                    candidates.add(name)
                if len(stem) >= 3 and stem not in ("__init__", "main", "index"):
                    candidates.add(stem)
            elif "." in target:
                candidates.add(target.rsplit(".", 1)[-1])
            in_lines = any(c in deleted_lines for c in candidates)
            in_files = any(df == target or df.endswith(f"/{target}") or Path(df).name == target for df in deleted_files)
            if not in_lines and not in_files:
                missing.append(target)
        return missing

    def _check_dual_track_and_ssot(
        self, skeleton_added: str, id_literals_added: str, baseline: CounterfactualBaseline
    ) -> BladeResult | None:
        """Inspect code additions for legacy dual-track branches or SSOT violations."""
        has_active_dual_track = bool(
            re.search(r"def\s+\w+\([^)]*use_(?:legacy|v2)\s*=\s*(?:True|False)", skeleton_added)
            or re.search(r"if\s+use_(?:legacy|v2)\b|fallback_to_old", skeleton_added)
            or re.search(r"importlib\.import_module\([^)]*legacy[^)]*\)", id_literals_added)
        )
        if has_active_dual_track:
            return BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS, passed=False, score=0.0,
                observations=("引入或保留 legacy 双轨分叉路径",),
                fatal_cause="保留遗留双轨分支（use_legacy），演进未闭环造成技术债分叉 (P0 阻断)",
                remediation="坚持建用一体、以新替旧，彻底移除旧实现并全量接通调用方",
            )

        has_ssot = "违背 SSOT" in skeleton_added or bool(re.search(r"len\(open\([^)]+\)\.readlines\(\)\)", skeleton_added))
        has_evasive = (
            "PR 未覆盖项与保留分支说明存在逃避或未闭环描述" in baseline.contract_defects
            or bool(re.search(r"#.*(?:暂未实现|后续补充|待实现|not implemented|todo.*implement)", skeleton_added, re.I))
            or any(ev in skeleton_added for ev in ("暂未实现", "后续补充", "待后续实现"))
        )
        if has_ssot or has_evasive:
            cause = "下游重复计算违背单一事实来源 (SSOT)" if has_ssot else "PR 未覆盖项与保留分支说明存在未闭环逃避项"
            return BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS, passed=False, score=0.3,
                observations=(cause,), fatal_cause=f"{cause} (P0 阻断)",
                remediation="以源头统一计算为单一事实来源，全量闭环交付",
            )
        return None

    def _eval_evolution_thoroughness(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None,
        code_views: DiffCodeViews | None = None,
    ) -> BladeResult:
        """Blade 3: Verify evolutionary thoroughness and eliminate legacy dual-track branches."""
        missing_removals = self._find_missing_removals(pr_diff, baseline.expected_removals)
        if missing_removals:
            missing_str = ", ".join(missing_removals)
            return BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS, passed=False, score=0.0,
                observations=(f"未清理指定旧路径或旧实现: {missing_str}",),
                fatal_cause=f"未彻底清理指定的旧路径或旧实现: {missing_str} (P0 阻断)",
                remediation="物理删除任务契约指定的全部待移除旧路径并完成调用方迁移",
            )

        blocks = diff_blocks if diff_blocks is not None else split_diff_blocks(pr_diff)
        views = code_views if code_views is not None else extract_diff_code_views(blocks)
        if not views.has_code_additions and (views.has_code_deletions or views.has_deleted_file):
            return BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS, passed=True, score=1.0,
                observations=("纯删除废弃旧代码，彻底闭环演进",),
            )

        cleaned_spec = strip_html_comments(task_spec)
        has_must_clean, must_clean_val = extract_contract_field(cleaned_spec, "待移除旧路径")
        has_deleted_old, deleted_old_val = extract_contract_field(cleaned_spec, "已移除旧路径")
        explicit_no_old = not baseline.expected_removals and (
            (has_must_clean and is_none_declaration(must_clean_val))
            or (has_deleted_old and is_none_declaration(deleted_old_val))
        )
        is_replacement = bool(baseline.expected_removals) or (
            not explicit_no_old
            and any(kw in cleaned_spec for kw in ("全量替换", "彻底移除", "迁移调用方", "以新替旧", "淘汰旧路径", "彻底替换"))
        )
        if is_replacement and not (views.has_code_deletions or views.has_deleted_file):
            return BladeResult(
                blade=BladeType.EVOLUTION_THOROUGHNESS, passed=False, score=0.2,
                observations=("仅新增代码未迁移旧调用方或清理旧实现，演进未闭环",),
                fatal_cause="未彻底完成演进替换：要求全量替换但未清理旧路径或迁移调用方 (P0 阻断)",
                remediation="全量迁移调用方并彻底删除旧实现，做到建用一体",
            )

        dual_res = self._check_dual_track_and_ssot(views.skeleton_added, views.id_literals_added, baseline)
        if dual_res is not None:
            return dual_res

        return BladeResult(blade=BladeType.EVOLUTION_THOROUGHNESS, passed=True, score=1.0, observations=("演进替换彻底，无双轨分叉残留",))

    def _check_fsm_complexity(
        self, task_spec: str, id_literals_added: str, skeleton_added: str
    ) -> BladeResult | None:
        """Inspect state machine definitions for state limits and binary switches."""
        state_matches = re.findall(r"['\"](?:state|stage|step|status)_[a-zA-Z0-9_]+['\"]\s*:", id_literals_added, re.I)
        if len(state_matches) > 15:
            return BladeResult(
                blade=BladeType.COMPLEXITY_ROI, passed=False, score=0.0,
                observations=(f"状态机定义了 {len(state_matches)} 个状态，超过 15 个上限",),
                fatal_cause="状态机状态数超过 15 个上限，叠床架屋严重违背极简原则 (P0 阻断)",
                remediation="运用奥卡姆剃刀退回人类直觉与物理常识，以极简状态机重构",
            )

        is_simple_flag = any(kw in task_spec for kw in ("二元开关", "简单场景", "无需状态机", "标志位", "极简"))
        has_heavy_fsm = bool(
            re.search(r"class\s+\w*(?:FSM|StateMachine)\b", skeleton_added, re.I)
            or re.search(r"def\s+transition_\w+", skeleton_added)
        )
        if is_simple_flag and has_heavy_fsm:
            return BladeResult(
                blade=BladeType.COMPLEXITY_ROI, passed=False, score=0.1,
                observations=("简单二元开关场景引入了复杂状态机与迁移方法",),
                fatal_cause="在仅需简单开关标志的场景过度设计复杂状态机，严重违背极简原则 (P0 阻断)",
                remediation="退回简单布尔标志或二元枚举，杜绝不必要的复杂状态机",
            )
        return None

    def _eval_complexity_roi(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None,
        code_views: DiffCodeViews | None = None,
    ) -> BladeResult:
        """Blade 4: Apply Occam's razor to reject overengineered state machines and empty stop-loss."""
        blocks = diff_blocks if diff_blocks is not None else split_diff_blocks(pr_diff)
        views = code_views if code_views is not None else extract_diff_code_views(blocks)
        skel_added = views.skeleton_added

        fsm_res = self._check_fsm_complexity(task_spec, views.id_literals_added, skel_added)
        if fsm_res is not None:
            return fsm_res

        if any(kw in task_spec for kw in ("熔断停手", "stop-loss", "止损")):
            if "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects or "未提供反例代码" in skel_added:
                return BladeResult(
                    blade=BladeType.COMPLEXITY_ROI, passed=False, score=0.2,
                    observations=("熔断停手汇报中缺少可运行的反例脚本",),
                    fatal_cause="熔断停手汇报缺少最小可复现反例代码与实证证据 (P0 阻断)",
                    remediation="补充包含最小输入、预期与实际错误的折叠复现脚本",
                )

        code_files = [p for p, _ in views.code_blocks if p]
        has_speculative_file = any(re.search(r"(?:future|speculative|placeholder|experimental)", f, re.I) for f in code_files)
        has_speculative_defs = bool(re.search(r"(?:def|class)\s+(?:speculative|future|placeholder|dummy)[\w_]*\b", skel_added, re.I))
        if has_speculative_file or has_speculative_defs:
            return BladeResult(
                blade=BladeType.COMPLEXITY_ROI, passed=False, score=0.2,
                observations=("夹带当前迭代范围外的推测性投机代码",),
                fatal_cause="夹带当前迭代范围外的推测性投机代码 (违反 YAGNI 极简原则)",
                remediation="删除未被当前核心主链路调用的投机代码",
            )

        return BladeResult(blade=BladeType.COMPLEXITY_ROI, passed=True, score=1.0, observations=("实现精简克制，符合奥卡姆剃刀原则",))

    def _check_assertion_validity(self, test_summary: TestDiffSummary, task_spec: str) -> BladeResult | None:
        """Inspect test assertions for tautologies, poison tampering, and total mocks."""
        added_code = test_summary.added_test_code
        exec_code = "\n".join(ln.split("#", 1)[0] for ln in added_code.splitlines())
        has_tautology = bool(
            re.search(r"\bassert(?:\s+|\()True\b", exec_code)
            or re.search(r"\bassert\s+.*(?:\bor\b|\band\b)\s+True\b", exec_code)
            or re.search(r"\bassert(?:\s+|\()1\s*==\s*1\b", exec_code)
        )
        if has_tautology:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION, passed=False, score=0.0,
                observations=("包含 assert True 等永真恒等式无效测试",),
                fatal_cause="测试包含永真恒等式无效断言，未真实检验业务逻辑 (P0 阻断)",
                remediation="以业务真实产出推导独立语义断言，杜绝无效同谋测试",
            )

        _, _, valid_disclosure = self._validate_replaced_test_disclosure(
            task_spec, set(test_summary.modified_tests), set(test_summary.modified_test_files)
        )
        spec_without_disclosure = strip_contract_field(task_spec, "变更测试断言说明")
        tampered = _has_mutated_assertions(test_summary.scope_assert_deltas) and not valid_disclosure
        has_poison = bool(
            tampered
            or "保护错误特判的毒药测试" in added_code
            or re.search(r"assert\s+[\w.]+\(['\"][^'\"]*sample[^'\"]*['\"]\)\s*==\s*", test_summary.added_test_id_code, re.I)
            or "毒药测试" in spec_without_disclosure
        )
        if has_poison:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION, passed=False, score=0.0,
                observations=("测试保护错误特判分支或篡改正确业务预期",),
                fatal_cause="测试断言与错误特判或错误实现同谋，属于保护分叉的毒药测试 (P0 阻断)",
                remediation="推翻毒药测试，从全局业务语义推导断言并覆盖同级场景",
            )

        if added_code.count("MagicMock()") >= 3 and re.search(r"assert\s+m\d+\(\)\s*==\s*\d+", added_code) and "全量 Mock" in task_spec:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION, passed=False, score=0.2,
                observations=("测试全量 Mock 协作对象，逃避真实闭环检验",),
                fatal_cause="全量 Mock 逃避真实业务闭环验证 (P0 阻断)",
                remediation="保留真实领域模型协作，检验端到端业务闭环结果",
            )
        return None

    def _check_test_coverage_and_hygiene(
        self, diff_blocks: list[tuple[str, str]], test_summary: TestDiffSummary, task_spec: str
    ) -> BladeResult | None:
        """Inspect test presence, sibling scenario verification, and explanation hygiene."""
        modified_paths = [p for p, _ in diff_blocks if p]
        has_test_file = any(is_test_file_path(p) for p in modified_paths)
        touches_core = any(any(seg in p for seg in ("rules/", "core/", "domain/", "engine.py")) for p in modified_paths)
        if any(kw in task_spec for kw in ("零测试", "无测试", "核心业务逻辑", "未补充测试", "缺少测试")) and touches_core and not has_test_file:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION, passed=False, score=0.4,
                observations=("修改了核心业务逻辑，但提交中零测试文件",),
                fatal_cause="修改核心业务逻辑但零测试提交，缺少独立验证闭环 (P1 阻断项)",
                remediation="为新增或修改的核心业务逻辑补充完备的单元测试",
            )

        if re.search(r"(?:未|漏|缺|没有)(?:补|测|验证|覆盖)?(?:同级|兄弟)场景", task_spec):
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION, passed=False, score=0.5,
                observations=("P0 根因已修复，但遗漏同级场景验证",),
                fatal_cause="遗漏同级场景验证测试 (P1 阻断项)",
                remediation="补充同级场景的边界与异常测试用例",
            )

        has_field, declares_none, valid_disclosure = self._validate_replaced_test_disclosure(
            task_spec, set(test_summary.modified_tests), set(test_summary.modified_test_files)
        )
        requires_disclosure = (
            bool(test_summary.deleted_test_funcs)
            or test_summary.has_unpreserved_deleted_assert
            or (has_field and not declares_none)
        )
        if requires_disclosure and not valid_disclosure:
            return BladeResult(
                blade=BladeType.INDEPENDENT_VERIFICATION, passed=False, score=0.5,
                observations=("删改旧测试或既有断言未在“变更测试断言说明”中写明原断言不合理原因与真实业务语义对齐方式",),
                fatal_cause="删改旧测试或既有断言未完整说明原断言不合理原因及真实业务语义对齐方式 (P1 阻断项)",
                remediation="在 PR 契约“变更测试断言说明”中绑定变更测试对象并说明原断言为何不合理及新断言如何对齐真实业务语义",
            )
        return None

    def _eval_independent_verification(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None,
    ) -> BladeResult:
        """Blade 5: Derive assertions independently to reject complicit or poison tests."""
        blocks = diff_blocks if diff_blocks is not None else split_diff_blocks(pr_diff)
        test_summary = analyze_test_diff(blocks)

        assertion_res = self._check_assertion_validity(test_summary, task_spec)
        if assertion_res is not None:
            return assertion_res

        coverage_res = self._check_test_coverage_and_hygiene(blocks, test_summary, task_spec)
        if coverage_res is not None:
            return coverage_res

        return BladeResult(blade=BladeType.INDEPENDENT_VERIFICATION, passed=True, score=1.0, observations=("独立语义测试验证通过，覆盖目标场景",))
