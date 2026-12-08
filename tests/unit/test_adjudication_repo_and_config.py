"""Unit tests for repository-grounded adjudication, anti-false-positive, and ReviewConfig knobs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.adjudication.baseline_modeler import AdjudicationEngine
from harness.config.schema import ReviewConfig, RuleConfig
from harness.foundation.types import BladeType, ReviewContext, Verdict


def _write_file(root: Path, rel_path: str, content: str) -> Path:
    """Create a file under root with parent directories."""
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


class TestRepositoryGroundedAdjudication:
    """Verify cross-file residual references and incremental RuleEngine checks in real repos."""

    def test_residual_reference_in_untouched_file_blocks_then_clears(
        self, tmp_path: Path
    ) -> None:
        _write_file(tmp_path, "pkg/__init__.py", "")
        _write_file(
            tmp_path,
            "pkg/billing.py",
            '"""Billing core module."""\n\n\ndef compute_total(x: int) -> int:\n    return x * 2\n',
        )
        _write_file(
            tmp_path,
            "pkg/api.py",
            '"""API caller module."""\n\nfrom pkg.billing import old_tax\n\n\ndef handle(x: int) -> int:\n    return old_tax(x)\n',
        )

        incomplete_diff = (
            "diff --git a/pkg/billing.py b/pkg/billing.py\n"
            "--- a/pkg/billing.py\n"
            "+++ b/pkg/billing.py\n"
            "@@ -1,5 +1,4 @@\n"
            "-def old_tax(x: int) -> int:\n"
            "-    return x\n"
            " def compute_total(x: int) -> int:\n"
            "     return x * 2\n"
        )
        task_spec = (
            "## 摘要\n\n移除旧计税函数。\n\n"
            "- **同级影响范围**：计税入口、API 调用方\n"
            "- **待移除旧路径**：`pkg.billing.old_tax`\n"
        )
        engine = AdjudicationEngine(
            ReviewConfig(strictness="strict"),
            rule_config=RuleConfig(allowed_layers=()),
        )
        blocked = engine.adjudicate(task_spec, incomplete_diff, repo_root=tmp_path)
        assert blocked.verdict == Verdict.REJECT_REFACTOR
        assert "pkg/api.py:3" in blocked.fatal_cause
        assert "old_tax" in blocked.fatal_cause

        payload = json.loads(blocked.structured_payload_json)
        assert len(payload["repo_facts"]["residual_references"]) >= 1
        assert "pkg/api.py" in [
            c["rel_path"] for c in payload["repo_facts"]["module_callers"]
        ]

        # Complete migration touching pkg/api.py removes residual reference -> MERGE
        _write_file(
            tmp_path,
            "pkg/api.py",
            '"""API caller module."""\n\nfrom pkg.billing import compute_total\n\n\ndef handle(x: int) -> int:\n    return compute_total(x)\n',
        )
        complete_diff = (
            incomplete_diff
            + "diff --git a/pkg/api.py b/pkg/api.py\n"
            "--- a/pkg/api.py\n"
            "+++ b/pkg/api.py\n"
            "@@ -1,6 +1,6 @@\n"
            "-from pkg.billing import old_tax\n"
            "+from pkg.billing import compute_total\n"
            " def handle(x: int) -> int:\n"
            "-    return old_tax(x)\n"
            "+    return compute_total(x)\n"
        )
        cleared = engine.adjudicate(task_spec, complete_diff, repo_root=tmp_path)
        assert cleared.verdict == Verdict.MERGE

    def test_deleted_file_residual_import_blocks_blade3(self, tmp_path: Path) -> None:
        _write_file(tmp_path, "app/__init__.py", "")
        _write_file(
            tmp_path,
            "app/consumer.py",
            '"""App consumer."""\n\nimport app.legacy_mod\n',
        )
        diff = (
            "diff --git a/app/legacy_mod.py b/app/legacy_mod.py\n"
            "deleted file mode 100644\n"
            "--- a/app/legacy_mod.py\n"
            "+++ /dev/null\n"
            "@@ -1,2 +0,0 @@\n"
            "-def legacy_fn():\n"
            "-    return 1\n"
        )
        engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
        report = engine.adjudicate("删除废弃模块", diff, repo_root=tmp_path)
        assert report.verdict == Verdict.REJECT_REFACTOR
        assert "app/consumer.py:3" in report.fatal_cause

    def test_incremental_rule_engine_ignores_untouched_legacy_debt(
        self, tmp_path: Path
    ) -> None:
        _write_file(tmp_path, "pkg/__init__.py", "")
        # Untouched legacy file has silent swallowing & missing docstring
        _write_file(
            tmp_path,
            "pkg/untouched_legacy.py",
            "def bad():\n    try:\n        return 1\n    except Exception:\n        pass\n",
        )
        # Clean diff-touched file
        _write_file(
            tmp_path,
            "pkg/clean_new.py",
            '"""Clean domain handler."""\n\n\ndef ok() -> int:\n    return 1\n',
        )
        clean_diff = (
            "diff --git a/pkg/clean_new.py b/pkg/clean_new.py\n"
            "--- a/pkg/clean_new.py\n"
            "+++ b/pkg/clean_new.py\n"
            "@@ -1,4 +1,5 @@\n"
            "+def ok() -> int:\n"
            "+    return 1\n"
        )
        engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
        clean_report = engine.adjudicate("新增领域处理器", clean_diff, repo_root=tmp_path)
        assert clean_report.verdict == Verdict.MERGE

        # Now diff touches a file with silent exception swallowing -> blocked incrementally
        _write_file(
            tmp_path,
            "pkg/new_bad.py",
            '"""Bad handler."""\n\n\ndef fail() -> None:\n    try:\n        pass\n    except Exception:\n        pass\n',
        )
        bad_diff = (
            "diff --git a/pkg/new_bad.py b/pkg/new_bad.py\n"
            "--- a/pkg/new_bad.py\n"
            "+++ b/pkg/new_bad.py\n"
            "@@ -1,5 +1,8 @@\n"
            "+def fail() -> None:\n"
            "+    try:\n"
            "+        pass\n"
            "+    except Exception:\n"
            "+        pass\n"
        )
        bad_report = engine.adjudicate("新增失败处理器", bad_diff, repo_root=tmp_path)
        assert bad_report.verdict == Verdict.REJECT_REFACTOR
        assert "pkg/new_bad.py" in bad_report.fatal_cause
        assert "pkg/untouched_legacy.py" not in bad_report.markdown_output

    def test_repo_grounded_blade2_junk_drawer_and_blade4_anti_cheat_reject(
        self, tmp_path: Path
    ) -> None:
        """Repo-grounded adjudication catches junk-drawer in Blade 2 and semicolon chaining in Blade 4."""
        _write_file(tmp_path, "harness/domain/utils.py", '"""Misc."""\n\ndef handle(item):\n    return item\n')
        utils_diff = (
            "diff --git a/harness/domain/utils.py b/harness/domain/utils.py\n"
            "new file mode 100644\n--- /dev/null\n+++ b/harness/domain/utils.py\n"
            '@@ -0,0 +1,4 @@\n+"""Misc."""\n+def handle(item):\n+    return item\n'
        )
        engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
        rep2 = engine.adjudicate("# Support dynamic types", utils_diff, repo_root=tmp_path)
        blades2 = {b.blade: b.passed for b in rep2.blade_evaluations}
        assert blades2[BladeType.ABSTRACTION_GRANULARITY] is False
        assert rep2.verdict == Verdict.REJECT_REFACTOR

        _write_file(tmp_path, "harness/domain/workflow.py", '"""Workflow."""\n\ndef run():\n    a = 1; b = 2\n    return a + b\n')
        cheat_diff = (
            "diff --git a/harness/domain/workflow.py b/harness/domain/workflow.py\n"
            "new file mode 100644\n--- /dev/null\n+++ b/harness/domain/workflow.py\n"
            '@@ -0,0 +1,4 @@\n+"""Workflow."""\n+def run():\n+    a = 1; b = 2\n+    return a + b\n'
        )
        rep4 = engine.adjudicate("# Implement core workflow", cheat_diff, repo_root=tmp_path)
        blades4 = {b.blade: b.passed for b in rep4.blade_evaluations}
        assert blades4[BladeType.COMPLEXITY_ROI] is False
        assert rep4.verdict == Verdict.REJECT_REFACTOR


class TestNegativeEquivalenceNoFalsePositives:
    """Legitimate identifiers and patterns must not trigger legacy sample-word false alarms."""

    def test_legitimate_domain_patterns_pass_without_false_positives(self) -> None:
        diff = (
            "diff --git a/ui/view.py b/ui/view.py\n"
            "--- a/ui/view.py\n"
            "+++ b/ui/view.py\n"
            "@@ -1,3 +1,12 @@\n"
            "+class SampleRateConfig:\n"
            "+    DISPATCH = {'create': 'ok'}\n"
            "+    def render(self, action: str, val: str | None) -> str:\n"
            "+        if val is None:\n"
            "+            val = 'default_fallback'\n"
            "+        if action == 'create':\n"
            "+            return val\n"
            "+        return 'other'\n"
        )
        report = AdjudicationEngine().adjudicate("支持采样率视图配置", diff)
        assert report.verdict == Verdict.MERGE


class TestResidualRefPrecisionInRepo:
    """Ensure deleted methods or same-named methods on unrelated objects do not false-positive."""

    def test_unrelated_object_method_call_not_flagged_as_residual_reference(
        self, tmp_path: Path
    ) -> None:
        _write_file(tmp_path, "pkg/__init__.py", "")
        _write_file(
            tmp_path,
            "pkg/core.py",
            '"""Core service module."""\n\n\nclass ActiveService:\n    pass\n',
        )
        _write_file(
            tmp_path,
            "pkg/caller.py",
            '"""Caller module."""\n\nfrom pkg.core import ActiveService\n\n\ndef work(fp) -> None:\n    fp.close()\n',
        )
        diff = (
            "diff --git a/pkg/core.py b/pkg/core.py\n"
            "--- a/pkg/core.py\n"
            "+++ b/pkg/core.py\n"
            "@@ -1,7 +1,4 @@\n"
            " class ActiveService:\n"
            "     pass\n"
            "-class OldConn:\n"
            "-    def close(self):\n"
            "-        pass\n"
            "-def close():\n"
            "-    pass\n"
        )
        engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
        report = engine.adjudicate("清理废弃连接器", diff, repo_root=tmp_path)
        assert report.verdict == Verdict.MERGE


class TestReviewConfigRuntimeSemantics:
    """Verify every ReviewConfig knob genuinely alters adjudication behavior."""

    def test_active_blades_filters_executed_blades(self) -> None:
        cfg = ReviewConfig(active_blades=(BladeType.ROOT_CAUSE,))
        diff = (
            "diff --git a/tests/test_x.py b/tests/test_x.py\n"
            "--- a/tests/test_x.py\n"
            "+++ b/tests/test_x.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+def test_tau():\n"
            "+    assert True\n"
        )
        report = AdjudicationEngine(cfg).adjudicate("仅检查根因维度", diff)
        assert [b.blade for b in report.blade_evaluations] == [BladeType.ROOT_CAUSE]
        assert report.verdict == Verdict.MERGE

        empty_cfg = ReviewConfig(active_blades=())
        empty_report = AdjudicationEngine(empty_cfg).adjudicate("跳过维度", diff)
        assert empty_report.blade_evaluations == ()
        assert empty_report.verdict == Verdict.MERGE

    def test_enforce_unanchored_baseline_and_strictness_levels(self) -> None:
        soft_defect_spec = (
            "## 摘要\n\n修复配置解析。\n\n"
            "- **目标公共层**：`harness/config/loader.py`\n"
            "- **同级影响范围**：无\n"
            "- **待移除旧路径**：无\n"
        )
        valid_diff = (
            "diff --git a/harness/config/loader.py b/harness/config/loader.py\n"
            "--- a/harness/config/loader.py\n"
            "+++ b/harness/config/loader.py\n"
            "@@ -1,2 +1,3 @@\n"
            "+# fix\n"
        )

        # strict: soft defect -> REJECT_REFACTOR
        strict_rep = AdjudicationEngine(ReviewConfig(strictness="strict")).adjudicate(
            soft_defect_spec, valid_diff
        )
        assert strict_rep.verdict == Verdict.REJECT_REFACTOR

        # normal: soft defect downgraded to P1 -> HOLD
        normal_rep = AdjudicationEngine(ReviewConfig(strictness="normal")).adjudicate(
            soft_defect_spec, valid_diff
        )
        assert normal_rep.verdict == Verdict.HOLD
        assert "[P1-1]" in normal_rep.markdown_output

        # lenient: soft defect recorded only -> MERGE
        lenient_soft_rep = AdjudicationEngine(
            ReviewConfig(strictness="lenient")
        ).adjudicate(soft_defect_spec, valid_diff)
        assert lenient_soft_rep.verdict == Verdict.MERGE

        # enforce_unanchored_baseline=False skips soft contract penalty even in strict
        no_baseline_rep = AdjudicationEngine(
            ReviewConfig(strictness="strict", enforce_unanchored_baseline=False)
        ).adjudicate(soft_defect_spec, valid_diff)
        assert no_baseline_rep.verdict == Verdict.MERGE

        # lenient caps hard P0 failure at HOLD (never REJECT_REFACTOR)
        hard_p0_diff = (
            "diff --git a/harness/cli/entrypoint.py b/harness/cli/entrypoint.py\n"
            "+# out of scope\n"
        )
        lenient_hard_rep = AdjudicationEngine(
            ReviewConfig(strictness="lenient")
        ).adjudicate(soft_defect_spec, hard_p0_diff)
        assert lenient_hard_rep.verdict == Verdict.HOLD

    def test_enforce_inverted_pyramid_false_renders_linear_bottom_verdict(self) -> None:
        cfg = ReviewConfig(enforce_inverted_pyramid=False)
        diff = "diff --git a/core/a.py b/core/a.py\n+x = 1\n"
        report = AdjudicationEngine(cfg).adjudicate("线性诊断输出验证", diff)
        lines = [ln.strip() for ln in report.markdown_output.splitlines() if ln.strip()]
        assert lines[0] == "# PR 诊断报告（线性展开模式）"
        assert lines[-2].startswith("- **评审结论**：")
        assert lines[-1].startswith("- **核心结论**：")

    def test_enable_repo_analysis_false_skips_repo_scan(self, tmp_path: Path) -> None:
        _write_file(tmp_path, "pkg/__init__.py", "")
        _write_file(tmp_path, "pkg/caller.py", "from pkg.deleted import old_fn\n")
        diff = (
            "diff --git a/pkg/deleted.py b/pkg/deleted.py\n"
            "deleted file mode 100644\n"
            "--- a/pkg/deleted.py\n"
            "+++ /dev/null\n"
            "-def old_fn(): pass\n"
        )
        cfg = ReviewConfig(enable_repo_analysis=False)
        ctx = ReviewContext(pr_id="1", task_spec="删除模块", pr_diff=diff, repo_root=str(tmp_path))
        report = AdjudicationEngine(cfg).adjudicate("删除模块", diff, context=ctx)
        assert report.verdict == Verdict.MERGE
        payload = json.loads(report.structured_payload_json)
        assert payload["repo_facts"] is None

    def test_prompt_bundle_mounts_tech_stack_packs_dynamically_and_omits_when_absent(
        self, tmp_path: Path
    ) -> None:
        # Repo WITH specs/packs/python_cli.md mounts it dynamically as SSOT appendix
        repo_with_pack = tmp_path / "with_pack"
        _write_file(repo_with_pack, "pkg/__init__.py", "")
        _write_file(repo_with_pack, "pkg/mod.py", '"""Mod."""\n\nX = 1\n')
        _write_file(
            repo_with_pack,
            "specs/packs/python_cli.md",
            "# Python / CLI 样例包\n\n- UNIQUE_PACK_SENTINEL_CHECK\n",
        )
        diff = "diff --git a/pkg/mod.py b/pkg/mod.py\n+X = 1\n"
        engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
        rep_with = engine.adjudicate("核查样例包挂载", diff, repo_root=repo_with_pack)
        assert "## 技术栈边界样例附录（SSOT 动态挂载）" in rep_with.prompt_bundle_markdown
        assert "specs/packs/python_cli.md" in rep_with.prompt_bundle_markdown
        assert "UNIQUE_PACK_SENTINEL_CHECK" in rep_with.prompt_bundle_markdown

        # External repo WITHOUT specs/packs/ gracefully omits appendix without error
        repo_without_pack = tmp_path / "without_pack"
        _write_file(repo_without_pack, "pkg/__init__.py", "")
        _write_file(repo_without_pack, "pkg/mod.py", '"""Mod."""\n\nX = 1\n')
        rep_without = engine.adjudicate("外部仓库无样例包", diff, repo_root=repo_without_pack)
        assert rep_without.verdict == Verdict.MERGE
        assert "## 技术栈边界样例附录（SSOT 动态挂载）" not in rep_without.prompt_bundle_markdown

    def test_non_blocking_warning_propagates_to_p2_suggestions_on_merge(
        self, tmp_path: Path
    ) -> None:
        _write_file(tmp_path, "pkg/__init__.py", "")
        body = '"""Large but legal module."""\n\n' + "".join(f"X_{i} = {i}\n" for i in range(620))
        _write_file(tmp_path, "pkg/big.py", body)
        diff = "diff --git a/pkg/big.py b/pkg/big.py\n+X_0 = 0\n"
        engine = AdjudicationEngine(rule_config=RuleConfig(allowed_layers=()))
        report = engine.adjudicate("新增数据表常量", diff, repo_root=tmp_path)
        assert report.verdict == Verdict.MERGE
        assert any("module_budget" in item for item in report.p2_suggestions)
        assert "## 附：非阻断建议（P2）" in report.markdown_output
        payload = json.loads(report.structured_payload_json)
        assert any("module_budget" in item for item in payload["p2_suggestions"])

    def test_engine_blocks_lightweight_pr_escape_and_validates_path_level_test_disclosure(self) -> None:
        engine = AdjudicationEngine()
        light_pr = (
            "## 摘要\n\n调整说明与配置。\n\n- **关联事项**：无\n\n"
            "## 1. 变更清单\n\n- `harness/rules/engine.py`：更新\n- **已移除旧资产**：无\n\n"
            "## 2. 验证方式\n\n```bash\nsquare check .\n```\n"
        )
        # P0-3: Lightweight PR with production .py or .harness.json diff -> REJECT_REFACTOR; docs-only -> MERGE
        biz_diff = "diff --git a/harness/rules/engine.py b/harness/rules/engine.py\n+X = 1\n"
        cfg_diff = "diff --git a/.harness.json b/.harness.json\n+\"warn_module_lines\": 900\n"
        doc_diff = "diff --git a/README.md b/README.md\n+# updated docs\n"
        assert engine.adjudicate(light_pr, biz_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(light_pr, cfg_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(light_pr, doc_diff).verdict == Verdict.MERGE

        # P0-4: Path-level `原 \`tests/...\`` disclosure without hardcoded old keywords passes;
        # missing second test file or missing rationale is accurately blocked
        two_file_test_diff = (
            "diff --git a/tests/unit/test_alpha.py b/tests/unit/test_alpha.py\n"
            "@@ -1,2 +1,2 @@\n def test_one():\n-    assert run(1) == 1\n+    assert run(1) == 2\n"
            "diff --git a/tests/unit/test_beta.py b/tests/unit/test_beta.py\n"
            "@@ -1,2 +1,2 @@\n def test_two():\n-    assert run(2) == 3\n+    assert run(2) == 4\n"
        )
        path_level_ok = (
            "## 3. 测试与验证说明\n\n"
            "- **变更测试断言说明**：\n"
            "  - 原 `tests/unit/test_alpha.py` -> 现 `tests/unit/test_alpha.py`：修复旧版章节编号跳号断层，改为连续编号校验。\n"
            "  - 原 `tests/unit/test_beta.py` -> 现 `tests/unit/test_beta.py`：同步更新接口返回字段预期以匹配新契约。\n"
        )
        missing_second_file = (
            "## 3. 测试与验证说明\n\n"
            "- **变更测试断言说明**：原 `tests/unit/test_alpha.py` -> 现 `tests/unit/test_alpha.py`：修复旧版章节编号跳号断层，改为连续编号校验。\n"
        )
        missing_reason = (
            "## 3. 测试与验证说明\n\n"
            "- **变更测试断言说明**：\n"
            "  - 原 `tests/unit/test_alpha.py` -> 现 `tests/unit/test_alpha.py`\n"
            "  - 原 `tests/unit/test_beta.py` -> 现 `tests/unit/test_beta.py`\n"
        )
        assert engine.adjudicate(path_level_ok, two_file_test_diff).verdict == Verdict.MERGE
        assert engine.adjudicate(missing_second_file, two_file_test_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(missing_reason, two_file_test_diff).verdict == Verdict.REJECT_REFACTOR

        # Module-level assertion change (modified_tests empty, modified_test_files non-empty)
        mod_level_diff = (
            "diff --git a/tests/unit/test_mod_a.py b/tests/unit/test_mod_a.py\n"
            "@@ -1 +1 @@\n-assert VALUE == 1\n+assert VALUE == 2\n"
            "diff --git a/tests/unit/test_mod_b.py b/tests/unit/test_mod_b.py\n"
            "@@ -1 +1 @@\n-assert OTHER == 1\n+assert OTHER == 2\n"
        )
        mod_partial = "- **变更测试断言说明**：原 `tests/unit/test_mod_a.py` -> 现 `tests/unit/test_mod_a.py`：更新模块常量预期以匹配真实计算。\n"
        mod_full = (
            "- **变更测试断言说明**：\n"
            "  - 原 `tests/unit/test_mod_a.py` -> 现 `tests/unit/test_mod_a.py`：更新模块常量预期以匹配真实计算。\n"
            "  - 原 `tests/unit/test_mod_b.py` -> 现 `tests/unit/test_mod_b.py`：同步更新模块常量预期以匹配真实计算。\n"
        )
        assert engine.adjudicate(mod_partial, mod_level_diff).verdict == Verdict.REJECT_REFACTOR
        assert engine.adjudicate(mod_full, mod_level_diff).verdict == Verdict.MERGE
