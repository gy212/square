"""Five surgical blades evaluator for unanchored pull request inspection."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import re
from typing import TYPE_CHECKING

from harness.adjudication.contract_parser import (
    SCOPE_FILE_EXTS,
    extract_contract_field,
    is_explicit_test_scope,
    is_none_declaration,
    is_template_placeholder,
    is_test_file_path,
    parse_pr_contract,
    path_matches_scope,
    strip_html_comments,
)
from harness.adjudication.contract_validator import (
    is_lightweight_eligible_paths,
    is_lightweight_pr_document,
)
from harness.adjudication.diff_inspector import (
    analyze_test_diff,
    extract_deleted_files,
    extract_python_added_code,
    extract_renamed_source_files,
    has_constant_tautology,
    is_doc_file_path,
    split_block_hunks,
    split_diff_blocks,
)
from harness.config.schema import ReviewConfig
from harness.foundation.types import BladeResult, BladeType, Violation

if TYPE_CHECKING:
    from harness.adjudication.baseline_modeler import CounterfactualBaseline
    from harness.adjudication.repo_audit import RepoAuditFacts

_REMOVAL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_./\-]*$")
_BATCH_MIGRATION_KWS: tuple[str, ...] = ("等", "批量", "全量", "同步")
_BEFORE_AFTER_STRUCT_RE = re.compile(r"(?:原.+?(?:->|→|=>)\s*现|->|→|=>|[原旧])")
_TEST_TOKEN_STRIP_RE = re.compile(
    r"(?:[A-Za-z0-9_.\-/]+/test[A-Za-z0-9_.\-/]*\.py"
    r"|\b[A-Za-z0-9_]*test[A-Za-z0-9_]*\.py\b"
    r"|\b(?:[A-Z][A-Za-z0-9_]*\.)?test_[A-Za-z0-9_]+\b)"
)
_NON_REASON_CHARS_RE = re.compile(r"[\s`*_~#\[\]()（）【】「」『』<>:：;；,，。、!！?？\-\"'\\/|→=>原现]+")
_ASSERT_CMP_RE = re.compile(r"^assert\s+(.+?)\s*(==|!=|<=|>=|<|>|is\s+not|is|not\s+in|in)\s*(.+)$")
_AssertShape = tuple[str, str, str, object, str]

_BLADE1_MACRO_RULES: frozenset[str] = frozenset({"layering", "import_cycles"})
_BLADE1_RULES: frozenset[str] = _BLADE1_MACRO_RULES | frozenset({"primitives_single_entry", "private_symbols"})
_BLADE2_MACRO_RULES: frozenset[str] = frozenset({"junk_drawer", "mechanical_slicing"})
_BLADE2_RULES: frozenset[str] = _BLADE2_MACRO_RULES | frozenset({"pure_init", "mandatory_docstring"})
_BLADE4_RULES: frozenset[str] = frozenset({"module_budget", "function_budget"})
_MIN_DISCLOSURE_REASON_CHARS = 8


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
    """Build non-doc code views (skeleton and id-literal views) for diff inspection."""
    code_blocks = [(p, blk) for p, blk in diff_blocks if not is_doc_file_path(p)]
    file_skel, id_chunks, has_add, has_del, has_del_file = [], [], False, False, False
    for path, blk in code_blocks:
        hunks = split_block_hunks(blk)
        if (not path) or path.endswith(".py"):
            skel = extract_python_added_code(blk)
            id_v = extract_python_added_code(blk, preserve_id_literals=True)
        else:
            raw_added: list[str] = []
            for _, hl in hunks:
                raw_added.extend(tx for tg, tx in hl if tg == "+")
            skel = id_v = "\n".join(raw_added)
        file_skel.append((path, skel))
        if id_v:
            id_chunks.append(id_v)
        has_add = has_add or any(ln.strip() and not ln.strip().startswith("#") for ln in skel.splitlines())
        has_del_file = has_del_file or bool(extract_deleted_files([(path, blk)]))
        has_del = has_del or any(any(tg == "-" and tx.strip() for tg, tx in hl) for _, hl in hunks)
    return DiffCodeViews(
        tuple(code_blocks), tuple(file_skel), "\n".join(s for _, s in file_skel if s),
        "\n".join(id_chunks), has_add, has_del, has_del_file,
    )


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
        return (canon_stmt, "cmp", m.group(1).strip(), (" ".join(m.group(2).split()),), m.group(3).strip())
    expr = canon_stmt[6:].strip() if canon_stmt.startswith("assert") else canon_stmt
    return (canon_stmt, "not", expr[4:].strip(), (), "") if expr.startswith("not ") else (canon_stmt, "expr", expr, "", "")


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


def _has_mutated_assertions(scope_assert_deltas: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]) -> bool:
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
    """Return True when text references normalized file_path or its filename with extension."""
    norm = file_path.strip().replace("\\", "/").lstrip("./")
    return any(
        cand and re.search(rf"(?<![A-Za-z0-9_./\-]){re.escape(cand)}(?![A-Za-z0-9_])", text)
        for cand in (norm, Path(norm).name)
    )


def _covers_test_func_set(raw_val: str, funcs: set[str] | frozenset[str]) -> bool:
    """Return True when raw_val covers all test functions (or a batch migration when > 3)."""
    if not funcs:
        return False
    if len(funcs) <= 3:
        return all(_contains_ident(raw_val, t) for t in funcs)
    return all(_contains_ident(raw_val, t) for t in funcs) or (
        any(_contains_ident(raw_val, t) for t in funcs) and any(kw in raw_val for kw in _BATCH_MIGRATION_KWS)
    )


def _entry_has_substantive_reason(entry: str, target_tokens: set[str]) -> bool:
    """Return True when a single disclosure entry explains before/after rationale beyond targets."""
    if not entry.strip() or is_template_placeholder(entry) or not _BEFORE_AFTER_STRUCT_RE.search(entry):
        return False
    cleaned = _TEST_TOKEN_STRIP_RE.sub("", entry)
    for tok in sorted(target_tokens, key=len, reverse=True):
        if tok:
            cleaned = cleaned.replace(tok, "")
    return len(_NON_REASON_CHARS_RE.sub("", cleaned)) >= _MIN_DISCLOSURE_REASON_CHARS


def _format_violation_observations(violations: list[Violation]) -> tuple[str, ...]:
    """Format incremental RuleEngine violations into concise location-bound observations."""
    return tuple(f"`{v.path}:{v.lineno}` [{v.rule_name}] {v.message}" for v in violations)


class SurgicalBladesEvaluator:
    """Evaluates pull request diffs against counterfactual baselines using active surgical blades."""

    def __init__(self, config: ReviewConfig | None = None) -> None:
        self._config = config or ReviewConfig()

    def _fail_result(
        self,
        blade: BladeType,
        *,
        is_soft: bool,
        default_level: str,
        observations: tuple[str, ...],
        fatal_cause: str,
        remediation: str,
        is_draft: bool = False,
        is_macro_route: bool = False,
    ) -> BladeResult:
        """Apply strictness, Draft mode, and unanchored-baseline policy to build a BladeResult."""
        strictness = self._config.strictness
        if is_soft and strictness == "lenient":
            return BladeResult(blade=blade, passed=True, score=0.9, observations=observations, severity="NONE")
        level = "P1" if (strictness == "lenient" or (is_soft and (strictness == "normal" or is_draft))) else default_level
        clean_cause = re.sub(r"^\[P[01]\]\s*", "", fatal_cause).strip()
        if level == "P0":
            score = 0.0
        elif strictness == "lenient":
            score = 0.4
        else:
            score = 0.5
        eff_macro = bool(is_macro_route and not is_soft and level == "P0")
        return BladeResult(
            blade=blade, passed=False, score=score, observations=observations,
            fatal_cause=f"[{level}] {clean_cause}", remediation=remediation, severity=level,
            is_macro_route=eff_macro,
        )

    def evaluate(
        self,
        task_spec: str,
        pr_diff: str,
        baseline: CounterfactualBaseline,
        repo_facts: RepoAuditFacts | None = None,
        *,
        is_draft: bool = False,
    ) -> list[BladeResult]:
        """Execute deterministic evaluation across configured active surgical blades."""
        cleaned_spec = strip_html_comments(task_spec)
        diff_blocks = split_diff_blocks(pr_diff)
        code_views = extract_diff_code_views(diff_blocks)
        results: list[BladeResult] = []
        for blade in self._config.active_blades:
            if blade == BladeType.ROOT_CAUSE:
                results.append(self._eval_root_cause(cleaned_spec, pr_diff, baseline, diff_blocks, code_views, repo_facts, is_draft))
            elif blade == BladeType.ABSTRACTION_GRANULARITY:
                results.append(self._eval_abstraction_granularity(cleaned_spec, pr_diff, baseline, diff_blocks, code_views, repo_facts, is_draft))
            elif blade == BladeType.EVOLUTION_THOROUGHNESS:
                results.append(self._eval_evolution_thoroughness(cleaned_spec, pr_diff, baseline, diff_blocks, code_views, repo_facts, is_draft))
            elif blade == BladeType.COMPLEXITY_ROI:
                results.append(self._eval_complexity_roi(cleaned_spec, pr_diff, baseline, diff_blocks, code_views, repo_facts, is_draft))
            elif blade == BladeType.INDEPENDENT_VERIFICATION:
                results.append(self._eval_independent_verification(cleaned_spec, pr_diff, baseline, diff_blocks, repo_facts, is_draft))
        return results

    @staticmethod
    def _validate_replaced_test_disclosure(
        task_spec: str,
        modified_tests: set[str] | None = None,
        modified_test_files: set[str] | None = None,
        modified_file_tests: tuple[tuple[str, frozenset[str]], ...] = (),
    ) -> tuple[bool, bool, bool]:
        """Validate PR '变更测试断言说明' structure, rationale, and full file/function coverage."""
        has_field, raw_val = extract_contract_field(task_spec, "变更测试断言说明")
        if not has_field:
            return False, False, False
        if is_none_declaration(raw_val):
            return True, True, False
        if not raw_val.strip() or is_template_placeholder(raw_val):
            return True, False, False

        mod_tests, mod_files = set(modified_tests or ()), set(modified_test_files or ())
        target_tokens = set(mod_tests)
        for fp in mod_files:
            norm = fp.strip().replace("\\", "/").lstrip("./")
            target_tokens.update({norm, Path(norm).name})

        entries = [re.sub(r"^[-*]\s+", "", ln.strip()).strip() for ln in raw_val.splitlines() if ln.strip()]
        if not entries or not all(_entry_has_substantive_reason(e, target_tokens) for e in entries):
            return True, False, False

        if modified_file_tests:
            has_target = all(
                _contains_file_target(raw_val, fp) or _covers_test_func_set(raw_val, funcs)
                for fp, funcs in modified_file_tests
            )
        elif mod_files and not mod_tests:
            has_target = all(_contains_file_target(raw_val, fp) for fp in mod_files)
        elif mod_tests:
            files_covered = bool(mod_files) and all(_contains_file_target(raw_val, fp) for fp in mod_files)
            has_target = files_covered or _covers_test_func_set(raw_val, mod_tests)
        else:
            has_target = True
        return True, False, has_target

    def _eval_root_cause(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None, code_views: DiffCodeViews | None = None,
        repo_facts: RepoAuditFacts | None = None, is_draft: bool = False,
    ) -> BladeResult:
        """Blade 1: Enforce lightweight-PR boundary, contract scopes, and incremental core rules."""
        blocks = diff_blocks if diff_blocks is not None else split_diff_blocks(pr_diff)
        modified_files = [p for p, _ in blocks if p]

        if modified_files and is_lightweight_pr_document(task_spec) and not is_lightweight_eligible_paths(modified_files):
            bad_files = [f for f in modified_files if not is_lightweight_eligible_paths([f])]
            quoted = ", ".join(f"`{p}`" for p in bad_files)
            return self._fail_result(
                BladeType.ROOT_CAUSE, is_soft=False, default_level="P0", is_draft=is_draft,
                is_macro_route=True,
                observations=(f"业务代码或运行时/规则配置变更使用轻量版 PR 模板逃逸审查: {quoted}",),
                fatal_cause=f"客观 Diff 含生产代码或影响规则/运行时行为的配置（{', '.join(bad_files)}），禁止使用轻量版 PR 模板",
                remediation="改用标准版 PR 契约（含根因修改位置、同级场景覆盖与变更前后行为对照）后重新提交审查",
            )

        if baseline.allowed_scopes and modified_files:
            expects_test_scope = any(is_explicit_test_scope(s) for s in baseline.allowed_scopes)
            checked = modified_files if expects_test_scope else [f for f in modified_files if not is_test_file_path(f)]
            disallowed = [f for f in checked if not any(path_matches_scope(f, s) for s in baseline.allowed_scopes)]
            if disallowed:
                quoted = ", ".join(f"`{p}`" for p in disallowed)
                return self._fail_result(
                    BladeType.ROOT_CAUSE, is_soft=False, default_level="P0", is_draft=is_draft,
                    is_macro_route=True,
                    observations=(f"修改了未对齐范围的文件: {quoted}",),
                    fatal_cause=f"修改超出已对齐的作用域范围: {', '.join(disallowed)}",
                    remediation="收敛改动至任务对齐的作用域，严禁跨范围随意修改",
                )

        if repo_facts is not None:
            blade_viols = [
                v for v in repo_facts.blocking_violations
                if v.rule_name in _BLADE1_RULES or v.rule_name.startswith("fail_fast")
            ]
            if blade_viols:
                macro_viols = [v for v in blade_viols if v.rule_name in _BLADE1_MACRO_RULES]
                first = macro_viols[0] if macro_viols else blade_viols[0]
                return self._fail_result(
                    BladeType.ROOT_CAUSE, is_soft=False, default_level="P0", is_draft=is_draft,
                    is_macro_route=bool(macro_viols),
                    observations=_format_violation_observations(blade_viols),
                    fatal_cause=f"增量架构规则阻断 ({first.rule_name}): `{first.path}:{first.lineno}` {first.message}",
                    remediation="修正分层逆向依赖、循环导入、内部防御糊墙或原语绕行违规",
                )

        obs_msg = (
            "作用域边界与底层分层/原语静态规则检查通过"
            if repo_facts is not None
            else "作用域边界检查通过（未启用仓内扫描，跳过底层分层与原语静态规则检查）"
        )
        return BladeResult(BladeType.ROOT_CAUSE, True, 1.0, (obs_msg,), severity="NONE")

    def _eval_abstraction_granularity(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None, code_views: DiffCodeViews | None = None,
        repo_facts: RepoAuditFacts | None = None, is_draft: bool = False,
    ) -> BladeResult:
        """Blade 2: Enforce cleanliness/structure rules and non-empty sibling contract scope."""
        if repo_facts is not None:
            blade_viols = [v for v in repo_facts.blocking_violations if v.rule_name in _BLADE2_RULES]
            if blade_viols:
                macro_viols = [v for v in blade_viols if v.rule_name in _BLADE2_MACRO_RULES]
                first = macro_viols[0] if macro_viols else blade_viols[0]
                return self._fail_result(
                    BladeType.ABSTRACTION_GRANULARITY, is_soft=False, default_level="P0", is_draft=is_draft,
                    is_macro_route=bool(macro_viols),
                    observations=_format_violation_observations(blade_viols),
                    fatal_cause=f"模块结构与纯洁性违规 ({first.rule_name}): `{first.path}:{first.lineno}` {first.message}",
                    remediation="消除杂物箱模块、保持 __init__.py 纯导出并声明单一职责 docstring",
                )
        soft_obs: list[str] = []
        final_score = 1.0
        if self._config.enforce_unanchored_baseline:
            for defect_key, msg, rem in (
                ("同级影响范围为空", "Issue 契约中同级影响范围为空，属于局部应付", "补全同级影响范围清单，明确横向复用与同步接入范围"),
                ("同级场景覆盖为空", "PR 契约中同级场景覆盖为空，属于局部应付", "补全 PR 同级场景覆盖清单，确认同类入口同步生效"),
            ):
                if defect_key in baseline.contract_defects:
                    soft_res = self._fail_result(
                        BladeType.ABSTRACTION_GRANULARITY, is_soft=True, default_level="P0", is_draft=is_draft,
                        observations=(defect_key,), fatal_cause=msg, remediation=rem,
                    )
                    if not soft_res.passed:
                        return soft_res
                    soft_obs.extend(soft_res.observations)
                    final_score = min(final_score, soft_res.score)
        return BladeResult(BladeType.ABSTRACTION_GRANULARITY, True, final_score, ("模块归属与结构洁净度检查通过", *soft_obs), severity="NONE")

    @staticmethod
    def _find_missing_removals(
        pr_diff: str, expected_removals: tuple[str, ...], diff_blocks: list[tuple[str, str]] | None = None
    ) -> list[str]:
        """Return concrete legacy identifiers or paths absent from diff deletions."""
        concrete = [item.strip() for item in expected_removals if len(item.strip()) >= 2 and _REMOVAL_IDENT_RE.match(item.strip())]
        if not concrete:
            return []
        deleted_lines = "\n".join(ln[1:] for ln in pr_diff.splitlines() if ln.startswith("-") and not ln.startswith("---"))
        blocks = diff_blocks if diff_blocks is not None else split_diff_blocks(pr_diff)
        deleted_files = extract_deleted_files(blocks)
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

    def _eval_evolution_thoroughness(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None, code_views: DiffCodeViews | None = None,
        repo_facts: RepoAuditFacts | None = None, is_draft: bool = False,
    ) -> BladeResult:
        """Blade 3: Verify contract removals, zero cross-file residual references, and closure."""
        blocks = diff_blocks if diff_blocks is not None else split_diff_blocks(pr_diff)
        missing_removals = self._find_missing_removals(pr_diff, baseline.expected_removals, diff_blocks=blocks)
        if missing_removals:
            missing_str = ", ".join(missing_removals)
            return self._fail_result(
                BladeType.EVOLUTION_THOROUGHNESS, is_soft=False, default_level="P0", is_draft=is_draft,
                is_macro_route=True,
                observations=(f"未清理指定旧路径或旧实现: {missing_str}",),
                fatal_cause=f"未彻底清理指定的旧路径或旧实现: {missing_str}",
                remediation="物理删除任务契约指定的全部待移除旧路径并完成调用方迁移",
            )
        if repo_facts is not None and repo_facts.residual_references:
            obs = tuple(f"`{r.rel_path}:{r.lineno}` ({r.kind}) 仍引用已删除目标 `{r.symbol}`" for r in repo_facts.residual_references)
            first = repo_facts.residual_references[0]
            return self._fail_result(
                BladeType.EVOLUTION_THOROUGHNESS, is_soft=False, default_level="P0", is_draft=is_draft,
                observations=obs,
                fatal_cause=f"全仓扫描发现未迁移残留引用: `{first.rel_path}:{first.lineno}` 仍引用 `{first.symbol}`",
                remediation="同步迁移或删除仓库中所有残留调用方与导入语句，确保演进彻底闭环",
            )
        if repo_facts is not None:
            has_removal_target = bool(
                repo_facts.deleted_files or repo_facts.deleted_symbols
                or baseline.expected_removals or extract_renamed_source_files(blocks)
            )
            if has_removal_target and (repo_facts.index_truncated or repo_facts.scan_errors):
                gap_obs: list[str] = []
                if repo_facts.index_truncated:
                    gap_obs.append(f"仓库索引扫描截断: {repo_facts.truncation_reason or '达到扫描上限'}")
                if repo_facts.scan_errors:
                    gap_obs.append(f"仓库存在 {len(repo_facts.scan_errors)} 个文件读取或语法解析失败: " + "; ".join(repo_facts.scan_errors[:5]))
                return self._fail_result(
                    BladeType.EVOLUTION_THOROUGHNESS, is_soft=False, default_level="P1", is_draft=is_draft,
                    observations=tuple(gap_obs), fatal_cause="仓库扫描不完整，无法确认删改目标已全仓引用闭环",
                    remediation="修复无法解析或读取的仓库文件或排除无关大目录后重审，确认无残留引用",
                )
        soft_obs: list[str] = []
        final_score = 1.0
        if self._config.enforce_unanchored_baseline and "PR 未覆盖项与保留分支说明存在逃避或未闭环描述" in baseline.contract_defects:
            soft_res = self._fail_result(
                BladeType.EVOLUTION_THOROUGHNESS, is_soft=True, default_level="P0", is_draft=is_draft,
                observations=("PR 未覆盖项与保留分支说明存在逃避或未闭环描述",),
                fatal_cause="PR 未覆盖项与保留分支说明存在逃避或未闭环描述",
                remediation="完整闭环交付；如为分阶段交付须声明分阶段交付并在未覆盖项中逐项绑定跟踪 Issue（如 #42）",
            )
            if not soft_res.passed:
                return soft_res
            soft_obs.extend(soft_res.observations)
            final_score = min(final_score, soft_res.score)

        pr_meta = parse_pr_contract(task_spec, is_draft=is_draft)
        if pr_meta.is_staged and pr_meta.has_tracking_issue:
            soft_obs.append(f"分阶段交付已绑定跟踪 Issue（{', '.join(pr_meta.tracking_issues)}），演进边界透明")
        views = code_views if code_views is not None else extract_diff_code_views(blocks)
        if not views.has_code_additions and (views.has_code_deletions or views.has_deleted_file):
            return BladeResult(BladeType.EVOLUTION_THOROUGHNESS, True, final_score, ("纯删除废弃旧代码，彻底闭环演进", *soft_obs), severity="NONE")
        return BladeResult(BladeType.EVOLUTION_THOROUGHNESS, True, final_score, ("演进清理与全仓引用闭环检查通过", *soft_obs), severity="NONE")

    def _eval_complexity_roi(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None, code_views: DiffCodeViews | None = None,
        repo_facts: RepoAuditFacts | None = None, is_draft: bool = False,
    ) -> BladeResult:
        """Blade 4: Enforce line-budget / anti-cheat rules and stop-loss counterexample evidence."""
        if repo_facts is not None:
            blade_viols = [v for v in repo_facts.blocking_violations if v.rule_name in _BLADE4_RULES or v.rule_name.startswith("anti_cheat")]
            if blade_viols:
                first = blade_viols[0]
                return self._fail_result(
                    BladeType.COMPLEXITY_ROI, is_soft=False, default_level="P0", is_draft=is_draft,
                    observations=_format_violation_observations(blade_viols),
                    fatal_cause=f"体量预算或反压缩作弊违规 ({first.rule_name}): `{first.path}:{first.lineno}` {first.message}",
                    remediation="拆分超限模块/函数并消除分号拼接、嵌套三元或单行复合语句",
                )
        soft_obs: list[str] = []
        final_score = 1.0
        if self._config.enforce_unanchored_baseline and "熔断停手汇报未提供最小复现反例代码" in baseline.contract_defects:
            soft_res = self._fail_result(
                BladeType.COMPLEXITY_ROI, is_soft=True, default_level="P0", is_draft=is_draft,
                observations=("熔断停手汇报中缺少可运行的反例代码块",),
                fatal_cause="熔断停手汇报缺少最小可复现反例代码与实证证据",
                remediation="补充包含最小输入、预期与实际错误的折叠复现脚本",
            )
            if not soft_res.passed:
                return soft_res
            soft_obs.extend(soft_res.observations)
            final_score = min(final_score, soft_res.score)
        return BladeResult(BladeType.COMPLEXITY_ROI, True, final_score, ("复杂度预算与极简约束检查通过", *soft_obs), severity="NONE")

    def _eval_independent_verification(
        self, task_spec: str, pr_diff: str, baseline: CounterfactualBaseline,
        diff_blocks: list[tuple[str, str]] | None = None, repo_facts: RepoAuditFacts | None = None,
        is_draft: bool = False,
    ) -> BladeResult:
        """Blade 5: Reject tautologies, undisclosed test tampering, and test-contract violations."""
        blocks = diff_blocks if diff_blocks is not None else split_diff_blocks(pr_diff)
        test_summary = analyze_test_diff(blocks)
        if has_constant_tautology(test_summary.added_test_code):
            return self._fail_result(
                BladeType.INDEPENDENT_VERIFICATION, is_soft=False, default_level="P0", is_draft=is_draft,
                observations=("包含 assert True 等永真恒等式无效测试",),
                fatal_cause="测试包含永真恒等式无效断言，未真实检验业务逻辑",
                remediation="以业务真实产出推导独立语义断言，杜绝无效同谋测试",
            )
        has_field, declares_none, valid_disclosure = self._validate_replaced_test_disclosure(
            task_spec, set(test_summary.modified_tests), set(test_summary.modified_test_files), test_summary.modified_file_tests
        )
        if _has_mutated_assertions(test_summary.scope_assert_deltas) and not valid_disclosure:
            return self._fail_result(
                BladeType.INDEPENDENT_VERIFICATION, is_soft=False, default_level="P0", is_draft=is_draft,
                observations=("同作用域测试断言被篡改或弱化，且未提供合规的变更测试断言说明",),
                fatal_cause="测试断言被篡改或弱化且未说明原断言不合理原因与业务对齐方式（疑为同谋毒药测试）",
                remediation="恢复真实业务预期断言，或在“变更测试断言说明”中按 `原 ... -> 现 ...` 绑定测试对象并阐明原因",
            )
        if repo_facts is not None:
            blade_viols = [v for v in repo_facts.blocking_violations if v.rule_name.startswith("test_")]
            if blade_viols:
                first = blade_viols[0]
                return self._fail_result(
                    BladeType.INDEPENDENT_VERIFICATION, is_soft=False, default_level="P0", is_draft=is_draft,
                    observations=_format_violation_observations(blade_viols),
                    fatal_cause=f"测试契约规则阻断 ({first.rule_name}): `{first.path}:{first.lineno}` {first.message}",
                    remediation="消除永真断言、测试配额凑数与跨模块私有符号导入",
                )
        requires_disclosure = bool(test_summary.deleted_test_funcs) or test_summary.has_unpreserved_deleted_assert or (has_field and not declares_none)
        if requires_disclosure and not valid_disclosure:
            return self._fail_result(
                BladeType.INDEPENDENT_VERIFICATION, is_soft=False, default_level="P1", is_draft=is_draft,
                observations=("删改旧测试或既有断言未在“变更测试断言说明”中完整覆及变更测试对象并阐明原因",),
                fatal_cause="删改旧测试或既有断言未完整说明变更原因及覆盖全部变更测试文件或函数",
                remediation="在 PR 契约“变更测试断言说明”中按 `原 ... -> 现 ...` 绑定全部变更测试并阐明原因",
            )
        return BladeResult(BladeType.INDEPENDENT_VERIFICATION, True, 1.0, ("独立语义测试验证通过，无未披露断言篡改或永真式",), severity="NONE")
