# -*- coding: utf-8 -*-
"""E2E 测试共享固件与辅助工具 (tests/e2e/conftest.py).

核心职责：
1. 提供隔离的沙箱临时工作区 (sandbox_env) 与环境配置。
2. 提供规范测试代码样本、配置字典与 Diff 数据生成工厂 (sample_*).
3. 提供审判报告倒金字塔格式、架构违规及命令拦截的领域专用断言工具 (assertions).
4. 提供框架公共接口的渐进式安全动态加载代理 (harness_api / safe_import_harness_module)，确保用例收集期零报错。
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Generator, Optional

# ---------------------------------------------------------------------------
# 0. 确保项目根目录在 sys.path 中 (Project Root sys.path Injection)
# ---------------------------------------------------------------------------
_PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

try:
    import pytest
except ImportError:  # pragma: no cover
    # 当在尚未安装 pytest 的基础 Python 环境中进行代码编译或静态导入时，提供优雅降级
    class _DummyPytest:
        @staticmethod
        def fixture(*args: Any, **kwargs: Any) -> Callable[..., Any]:
            if args and callable(args[0]):
                return args[0]

            def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
                return func

            return decorator

        @staticmethod
        def fail(msg: str = "") -> None:
            raise AssertionError(msg)

        @staticmethod
        def skip(msg: str = "") -> None:
            pass

    pytest = _DummyPytest()  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# 1. 渐进式导入与公共接口安全加载 (Safe Dynamic Import Proxies)
# ---------------------------------------------------------------------------


def safe_import_harness_module(module_path: str) -> Any | None:
    """安全导入 harness 模块。

    若底层模块尚未实现或依赖缺失，返回 None，避免在测试收集期抛出 ModuleNotFoundError 导致全局阻断。
    """
    if not module_path or not isinstance(module_path, str) or not module_path.strip():
        return None
    try:
        return importlib.import_module(module_path)
    except (ModuleNotFoundError, ImportError, ValueError):
        return None


class HarnessApiProxy:
    """Harness 框架公共接口安全代理。

    在底层模块未完成前，调用具体属性时抛出结构化 pytest.fail，使失败局限在具体用例执行期，
    绝不破坏测试收集阶段（pytest --collect-only 100% 畅通）。
    """

    @property
    def config_loader(self) -> Any:
        mod = safe_import_harness_module("harness.config.loader")
        if mod is None or not hasattr(mod, "load_config"):
            pytest.fail("harness.config.loader.load_config 尚未就绪 (Feature 17 / M1)")
        return mod.load_config

    @property
    def ast_parser_cls(self) -> Any:
        mod = safe_import_harness_module("harness.ast.standard_parser")
        if mod is None or not hasattr(mod, "StandardAstParser"):
            pytest.fail(
                "harness.ast.standard_parser.StandardAstParser 尚未就绪 (Feature 11-12 / M2)"
            )
        return mod.StandardAstParser

    @property
    def tree_sitter_adapter_cls(self) -> Any:
        mod = safe_import_harness_module("harness.ast.tree_sitter_adapter")
        if mod is None or not hasattr(mod, "TreeSitterParser"):
            pytest.fail(
                "harness.ast.tree_sitter_adapter.TreeSitterParser 尚未就绪 (Feature 12 / M2)"
            )
        return mod.TreeSitterParser

    @property
    def rules_engine_cls(self) -> Any:
        mod = safe_import_harness_module("harness.rules.engine")
        if mod is None or not hasattr(mod, "RuleEngine"):
            pytest.fail("harness.rules.engine.RuleEngine 尚未就绪 (Feature 11 / M2)")
        return mod.RuleEngine

    @property
    def command_interceptor_cls(self) -> Any:
        mod = safe_import_harness_module("harness.perception.classifier")
        if mod is None or not hasattr(mod, "CommandInterceptor"):
            pytest.fail(
                "harness.perception.classifier.CommandInterceptor 尚未就绪 (Feature 13 / M2)"
            )
        return mod.CommandInterceptor

    @property
    def router_cls(self) -> Any:
        mod = safe_import_harness_module("harness.perception.router")
        if mod is None or not hasattr(mod, "TieredRouter"):
            pytest.fail(
                "harness.perception.router.TieredRouter 尚未就绪 (Feature 14 / M2)"
            )
        return mod.TieredRouter

    @property
    def adjudication_engine_cls(self) -> Any:
        mod = safe_import_harness_module("harness.adjudication.baseline_modeler")
        if mod is None or not hasattr(mod, "AdjudicationEngine"):
            pytest.fail(
                "harness.adjudication.baseline_modeler.AdjudicationEngine 尚未就绪 (Feature 16 / M3)"
            )
        return mod.AdjudicationEngine

    @property
    def case_registry_cls(self) -> Any:
        mod = safe_import_harness_module("harness.cases.registry")
        if mod is None or not hasattr(mod, "CaseRegistry"):
            pytest.fail(
                "harness.cases.registry.CaseRegistry 尚未就绪 (Feature 18 / M3)"
            )
        return mod.CaseRegistry

    @property
    def cli_entrypoint(self) -> Any:
        mod = safe_import_harness_module("harness.cli.entrypoint")
        if mod is None or not hasattr(mod, "main"):
            pytest.fail("harness.cli.entrypoint.main 尚未就绪 (Feature 15 / M3)")
        return mod.main

    def get_module(self, module_path: str) -> Any:
        """动态获取指定模块，未就绪时触发清晰报错。"""
        mod = safe_import_harness_module(module_path)
        if mod is None:
            pytest.fail(f"模块 '{module_path}' 尚未实现或无法导入")
        return mod

    def get_attr(self, module_path: str, attr_name: str) -> Any:
        """动态获取指定模块中的属性/类/函数。"""
        mod = self.get_module(module_path)
        if not hasattr(mod, attr_name):
            pytest.fail(f"模块 '{module_path}' 中缺少属性 '{attr_name}'")
        return getattr(mod, attr_name)


@pytest.fixture
def harness_api() -> HarnessApiProxy:
    """提供统一安全的 Harness API 动态访问代理。"""
    return HarnessApiProxy()


# ---------------------------------------------------------------------------
# 2. 隔离沙箱工作区 (Sandbox Environment)
# ---------------------------------------------------------------------------


@dataclass
class SandboxWorkspace:
    """沙箱工作区对象，包装临时目录与文件生成快捷方法。"""

    root_dir: Path

    def write_file(self, rel_path: str, content: str) -> Path:
        """在沙箱工作区内创建或覆写文件，自动创建父级目录。"""
        target = self.root_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def read_file(self, rel_path: str) -> str:
        """读取沙箱工作区内的文件内容。"""
        target = self.root_dir / rel_path
        return target.read_text(encoding="utf-8")

    def file_exists(self, rel_path: str) -> bool:
        """检查沙箱工作区内文件是否存在。"""
        return (self.root_dir / rel_path).exists()

    def run_cli(
        self, args: list[str], env_overrides: Optional[Dict[str, str]] = None
    ) -> tuple[int, str, str]:
        """在沙箱工作区根目录下执行 harness CLI 命令。"""
        project_root = Path(__file__).resolve().parents[2]

        # 探测可用的 python / pytest 解释器
        python_bin = sys.executable
        venv_pytest = Path("/home/CodeProject/vision/new/.venv/wsl/bin/python")
        if venv_pytest.is_file() and os.access(str(venv_pytest), os.X_OK):
            python_bin = str(venv_pytest)

        cmd = [python_bin, "-m", "harness.cli.entrypoint"] + args
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root)
        if env_overrides:
            env.update(env_overrides)

        proc = subprocess.run(
            cmd,
            cwd=str(self.root_dir),
            capture_output=True,
            text=True,
            env=env,
        )
        return proc.returncode, proc.stdout, proc.stderr


@pytest.fixture
def sandbox_env(tmp_path: Path) -> Generator[SandboxWorkspace, None, None]:
    """为用例提供独立的沙箱工作目录，并在结束后清理现场。"""
    workspace = SandboxWorkspace(root_dir=tmp_path)
    old_cwd = os.getcwd()
    try:
        yield workspace
    finally:
        os.chdir(old_cwd)


# ---------------------------------------------------------------------------
# 3. 样本数据生成工厂 (Reusable Sample Factories)
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_config_yaml() -> str:
    """返回符合规范的完整 Harness YAML 配置内容。"""
    return """version: "1.0"
rules:
  layering:
    enabled: true
    strict_tarjan: true
  budgets:
    module_max_lines: 800
    module_warn_lines: 600
    function_max_lines: 100
  anti_cheat:
    ban_semicolon: true
    ban_nested_ternary: true
    ban_single_line_compound: true
  cleanliness:
    ban_junk_drawers: true
    pure_init_only: true
    require_docstring: true
  fail_fast:
    ban_defensive_getattr: true
perception:
  intercept_purposeless_checks: true
  fast_path_enabled: true
  fast_path_latency_budget_ms: 10.0
adjudication:
  unanchored_mode: true
  surgical_blades:
    - root_cause
    - abstraction_granularity
    - evolution_thoroughness
    - complexity_roi
    - independent_verification
  inverted_pyramid_format: true
cases:
  storage_path: ".harness/cases.jsonl"
"""


@pytest.fixture
def sample_config_json() -> str:
    """返回符合规范的完整 Harness JSON 配置内容。"""
    return json.dumps(
        {
            "version": "1.0",
            "rules": {
                "layering": {"enabled": True, "strict_tarjan": True},
                "budgets": {
                    "module_max_lines": 800,
                    "module_warn_lines": 600,
                    "function_max_lines": 100,
                },
                "anti_cheat": {
                    "ban_semicolon": True,
                    "ban_nested_ternary": True,
                    "ban_single_line_compound": True,
                },
                "cleanliness": {
                    "ban_junk_drawers": True,
                    "pure_init_only": True,
                    "require_docstring": True,
                },
                "fail_fast": {"ban_defensive_getattr": True},
            },
            "perception": {
                "intercept_purposeless_checks": True,
                "fast_path_enabled": True,
                "fast_path_latency_budget_ms": 10.0,
            },
            "adjudication": {
                "unanchored_mode": True,
                "surgical_blades": [
                    "root_cause",
                    "abstraction_granularity",
                    "evolution_thoroughness",
                    "complexity_roi",
                    "independent_verification",
                ],
                "inverted_pyramid_format": True,
            },
            "cases": {"storage_path": ".harness/cases.jsonl"},
        },
        indent=2,
    )


@pytest.fixture
def sample_code_snippets() -> Dict[str, str]:
    """提供各种合规代码与违规模拟代码片段。"""
    return {
        # 合规模块
        "clean_module": (
            '"""处理订单结算的核心领域模型。负责算税和生成应付金额。"""\n\n'
            "def calculate_total(price: float, tax_rate: float) -> float:\n"
            "    if price < 0:\n"
            '        raise ValueError("Price cannot be negative")\n'
            "    return price * (1.0 + tax_rate)\n"
        ),
        # 违规 1: 杂物箱模块
        "violation_junk_drawer_name": "utils.py",
        "violation_junk_drawer_content": (
            '"""各种散装小工具。"""\n\n'
            "def format_date(d):\n"
            "    return str(d)\n\n"
            "def parse_int(s):\n"
            "    return int(s)\n"
        ),
        # 违规 2: 非纯净 __init__.py 塞入具体实现
        "violation_impure_init": (
            '"""包初始化入口。"""\n\n'
            "class HeavyWorker:\n"
            "    def do_work(self):\n"
            "        pass\n\n"
            "def helper_calc():\n"
            "    return 42\n"
        ),
        # 违规 3: 防御性 getattr 糊墙
        "violation_defensive_getattr": (
            '"""业务处理模块。"""\n\n'
            "def get_user_role(user):\n"
            "    # 滥用 getattr 掩盖未初始化属性\n"
            '    return getattr(user, "_role", None)\n'
        ),
        # 违规 4: 压缩编码作弊 - 分号连写
        "violation_compression_semicolon": (
            '"""压缩代码作弊样本。"""\n\nx = 1; y = 2; z = x + y\n'
        ),
        # 违规 5: 压缩编码作弊 - 嵌套三元
        "violation_compression_ternary": (
            '"""超长嵌套三元作弊样本。"""\n\n'
            "def decide(a, b, c):\n"
            "    return 1 if a else (2 if b else (3 if c else 4))\n"
        ),
        # 违规 6: 压缩编码作弊 - 单行复合语句
        "violation_single_line_compound": (
            '"""单行复合语句样本。"""\n\ndef fast_eval(x): return x * 2\n'
        ),
        # 违规 7: 函数超限 (100 行预算)
        "violation_budget_function": (
            '"""超长函数样本。"""\n\n'
            "def giant_function():\n"
            + "\n".join([f"    a_{i} = {i}" for i in range(120)])
            + "\n"
            "    return a_0\n"
        ),
        # 违规 8: 缺少模块责任 Docstring
        "violation_missing_docstring": ("def add(a, b):\n    return a + b\n"),
        # 违规 9: Docstring 职责含模糊并列词“和/以及”
        "violation_blurred_responsibility_docstring": (
            '"""处理订单结算和发送用户通知以及生成统计报表。"""\n\n'
            "def execute():\n"
            "    pass\n"
        ),
        # 违规 10: 逆向分层调用（如 L1 逆向依赖 L3）
        "violation_reverse_layering": (
            '"""L1 模块试图逆向依赖 L3 模块。"""\n\n'
            "from harness.perception.classifier import CommandInterceptor\n"
        ),
        # 违规 11: 循环依赖模块 A & B
        "violation_cyclic_module_a": (
            '"""循环依赖测试模块 A。"""\n'
            "import module_b\n"
            "def func_a(): return module_b.func_b()\n"
        ),
        "violation_cyclic_module_b": (
            '"""循环依赖测试模块 B。"""\n'
            "import module_a\n"
            "def func_b(): return module_a.func_a()\n"
        ),
        # 违规 12: 跨模块访问私有符号
        "violation_private_symbol_access": (
            '"""非法访问私有属性。"""\n\n'
            "from harness.foundation import types\n"
            "val = types._internal_secret_cache\n"
        ),
        # 违规 13: 静默吞异常
        "violation_silent_swallowing": (
            '"""静默吞没异常的不良代码。"""\n\n'
            "def unsafe_operation():\n"
            "    try:\n"
            "        risky_call()\n"
            "    except Exception:\n"
            "        pass\n"
        ),
    }


@pytest.fixture
def sample_diff_snippets() -> Dict[str, str]:
    """提供用于测试拦截路由与审查审判的 Diff 样本。"""
    return {
        "fast_path_doc": (
            "diff --git a/docs/guide.md b/docs/guide.md\n"
            "--- a/docs/guide.md\n"
            "+++ b/docs/guide.md\n"
            "@@ -1,3 +1,4 @@\n"
            " # User Guide\n"
            "+Added helpful explanations on command usage.\n"
        ),
        "fast_path_config": (
            "diff --git a/config.yaml b/config.yaml\n"
            "--- a/config.yaml\n"
            "+++ b/config.yaml\n"
            "@@ -1,3 +1,3 @@\n"
            "-timeout: 30\n"
            "+timeout: 60\n"
        ),
        "strict_gate_logic": (
            "diff --git a/harness/rules/engine.py b/harness/rules/engine.py\n"
            "--- a/harness/rules/engine.py\n"
            "+++ b/harness/rules/engine.py\n"
            "@@ -10,2 +10,6 @@\n"
            "+class NewRuleGuard:\n"
            "+    def evaluate(self, node):\n"
            "+        return True\n"
        ),
        "strict_gate_mixed": (
            "diff --git a/README.md b/README.md\n"
            "--- a/README.md\n"
            "+++ b/README.md\n"
            "@@ -1,2 +1,3 @@\n"
            "+Docs update\n"
            "diff --git a/core/logic.py b/core/logic.py\n"
            "--- a/core/logic.py\n"
            "+++ b/core/logic.py\n"
            "@@ -5,2 +5,4 @@\n"
            "+def new_function(): pass\n"
        ),
        "bad_motivation_shortcircuit": (
            "diff --git a/harness/core.py b/harness/core.py\n"
            "--- a/harness/core.py\n"
            "+++ b/harness/core.py\n"
            "@@ -20,2 +20,5 @@\n"
            "+    # 特判规避报错\n"
            "+    if input_id == 'sample_xyz':\n"
            "+        return True\n"
        ),
        "bad_motivation_legacy_dual_track": (
            "diff --git a/service/calculator.py b/service/calculator.py\n"
            "--- a/service/calculator.py\n"
            "+++ b/service/calculator.py\n"
            "@@ -15,4 +15,9 @@\n"
            "-def calculate(x):\n"
            "-    return old_formula(x)\n"
            "+def calculate(x, use_legacy=True):\n"
            "+    if use_legacy:\n"
            "+        return old_formula(x)\n"
            "+    return new_formula(x)\n"
        ),
        "bad_motivation_poison_test": (
            "diff --git a/tests/test_calc.py b/tests/test_calc.py\n"
            "--- a/tests/test_calc.py\n"
            "+++ b/tests/test_calc.py\n"
            "@@ -10,2 +10,6 @@\n"
            "+def test_protect_wrong_fork():\n"
            "+    # 保护错误特判的毒药测试\n"
            "+    assert calculate('sample_xyz') == True\n"
        ),
    }


@pytest.fixture
def sample_spec_snippets() -> Dict[str, str]:
    """提供契约文档（Issue/PR/Review）的标准范例。"""
    return {
        "issue_contract_valid": (
            "# [Bugfix][config] 修复 YAML 解析器缺失空值默认降级的问题\n\n"
            "> - **问题定性**：🟠 机制缺失\n"
            "> - **一句话本质**：配置加载器在遇到空内容时抛出 AttributeError 而非降级默认配置\n"
            "> - **关联上下文**：harness/config/loader.py\n\n"
            "## 1. 现象与根因定位（为什么错）\n\n"
            "| 问题点 | 表面症状 | 真实根因与源头位置 |\n"
            "| :--- | :--- | :--- |\n"
            "| 1 | 空配置文件导致崩溃 | loader.py:42 未检查 yaml.safe_load 的 None 返回值 |\n\n"
            "## 2. 抽象层级与连带作用域\n\n"
            "| 应修改的公共层 | 必须一并接通的兄弟场景 | 必须清理的旧路径 |\n"
            "| :--- | :--- | :--- |\n"
            "| ConfigLoader | 空 JSON 文件、纯注释 YAML 文件 | 无 |\n\n"
            "## 3. 核心复现对照\n\n"
            "| 场景 | 改前现状 | 改后预期行为 |\n"
            "| :--- | :--- | :--- |\n"
            "| 空 YAML 文件 | 抛出 AttributeError | 返回默认 HarnessConfig |\n"
            "| 纯注释 YAML | 抛出 AttributeError | 返回默认 HarnessConfig |\n\n"
            "## 4. 交付与验收标准（Done Criteria）\n"
            "- [ ] 空 YAML 文件返回默认配置对象\n"
            "- [ ] 纯注释 YAML 文件返回默认配置对象\n"
            "- [ ] 单测覆盖空文件与空输入场景\n"
        ),
        "pr_contract_valid": (
            "# fix(config): 支持空配置文件自动优雅降级默认配置\n\n"
            "> - **关联任务**：Issue #42\n"
            "> - **一句话交底**：在 load_config 源头统一空内容判定并直接实例化默认配置，无遗留双轨\n"
            "> - **闭环状态**：🟢 全量闭环\n\n"
            "## 1. 架构破立交底表\n\n"
            "| 交底维度 | 具体说明 |\n"
            "| :--- | :--- |\n"
            "| 源头根治位置 | `harness/config/loader.py:load_config` |\n"
            "| 已接通的同级场景 | 空 YAML、空 JSON、纯空白字符文件 |\n"
            "| 已删除的旧路径 | 删除了调用方重复判空的容错补丁 |\n"
            "| 保留差异 / 未覆盖项 | 远程 URL 配置拉取暂未支持（诚信交底） |\n\n"
            "## 2. 核心业务结果前后对比\n\n"
            "| 场景 | 改前现状 | 改后预期行为 |\n"
            "| :--- | :--- | :--- |\n"
            "| 空 YAML | 崩溃 Crash | 返回默认 HarnessConfig |\n"
            "| 兄弟场景: 空 JSON | 抛 JSONDecodeError | 返回默认 HarnessConfig |\n\n"
            "## 3. 验证命令与测试变更说明\n"
            "- 核心新增测试：`tests/unit/test_config_empty.py` 覆盖 4 种空配置场景\n"
            "- 最小验证命令：`pytest tests/unit/test_config_empty.py`\n"
        ),
        "review_contract_valid": (
            "# PR 审查报告\n"
            "> - **最终裁决**：🔴 驳回重构\n"
            "> - **一句话总结**：发现针对 sample_xyz 的局部硬编码特判，未从领域抽象层源头根治\n\n"
            "## 1. 做法审视：这样做真的对吗？\n"
            "当前方案在业务核心直接添加 if sample_id == 'sample_xyz'，违背了概念归属三问。\n\n"
            "## 2. 必改阻断项（按 P0/P1 严重度排序）\n"
            "- [P0] 局部特判硬编码: core.py:22 硬编码样本分支，必须提取统一抽象领域策略。\n\n"
            "## 3. 复审验收标准\n"
            "- 移除针对 sample_xyz 的局部分支\n"
            "- 建立同级兄弟场景均可通用的策略类\n"
        ),
    }


# ---------------------------------------------------------------------------
# 4. 领域专用断言工具 (Domain Assertions)
# ---------------------------------------------------------------------------


class AssertionHelpers:
    """E2E 测试专用断言辅助类。"""

    @staticmethod
    def assert_inverted_pyramid(report_text: str) -> None:
        """断言审查报告严格满足前 3 行亮明裁决与死因的倒金字塔格式。"""
        assert report_text and isinstance(report_text, str), (
            "审查报告内容必须为非空字符串"
        )
        lines = [
            line.strip() for line in report_text.strip().splitlines() if line.strip()
        ]
        assert len(lines) >= 3, (
            f"报告内容行数过短（实际行数: {len(lines)}），无法满足倒金字塔基本结构"
        )

        # 检查前三行必须包含明确的最终裁决标识
        top_3 = "\n".join(lines[:3])
        verdict_tokens = [
            "最终裁决",
            "驳回重构",
            "暂不合并",
            "直接合并",
            "REJECT_REFACTOR",
            "HOLD",
            "MERGE",
            "🔴",
            "🟡",
            "🟢",
        ]
        has_verdict = any(token in top_3 for token in verdict_tokens)
        assert has_verdict, (
            f"报告前 3 行未包含明确的最终裁决标识。前三行实际内容:\n{top_3}"
        )

        # 检查前三行必须包含总结死因或结论
        summary_tokens = [
            "一句话",
            "死因",
            "总结",
            "通过",
            "原因",
            "fatal_cause",
            "verdict",
        ]
        has_summary = any(token in top_3.lower() for token in summary_tokens)
        assert has_summary, (
            f"报告前 3 行未包含一句话死因或结论。前三行实际内容:\n{top_3}"
        )

        # 检查报告主体需覆盖手术刀审判维度或问题定位
        blade_keywords = [
            "根因",
            "抽象",
            "破立",
            "演进",
            "复杂度",
            "验证",
            "阻断项",
            "做法审视",
            "P0",
            "P1",
            "手术刀",
            "必改",
            "root_cause",
            "root cause",
            "abstraction",
            "abstraction_granularity",
            "evolution",
            "evolution_thoroughness",
            "complexity",
            "complexity_roi",
            "verification",
            "independent_verification",
            "surgical",
            "surgical_blade",
            "surgical_blades",
            "blocking",
            "p0",
            "p1",
        ]
        report_lower = report_text.lower()
        has_blade = any(keyword.lower() in report_lower for keyword in blade_keywords)
        assert has_blade, "报告全文缺少五把手术刀审判维度或必改阻断项内容"

    @staticmethod
    def assert_rule_violation(
        violations: list[Any], expected_rule_name: str, min_count: int = 1
    ) -> None:
        """断言违规结果列表包含指定类型的架构违规。"""
        assert violations is not None and isinstance(violations, list), (
            "违规结果必须为列表"
        )
        assert len(violations) > 0, (
            f"预期检出架构违规 [{expected_rule_name}]，但实际违规列表为空"
        )

        target_name = expected_rule_name.lower()
        matched = []
        for v in violations:
            raw_name = (
                getattr(v, "rule_name", None)
                or getattr(v, "rule_id", None)
                or str(v)
                or ""
            )
            v_name = str(raw_name).lower()
            raw_msg = getattr(v, "message", None) or getattr(v, "reason", None) or ""
            v_msg = str(raw_msg).lower()
            raw_category = getattr(v, "category", None) or ""
            v_category = str(raw_category).lower()
            if (
                target_name in v_name
                or target_name in v_msg
                or target_name in v_category
            ):
                matched.append(v)

        assert len(matched) >= min_count, (
            f"未找到符合 [{expected_rule_name}] 的违规项（实际匹配 {len(matched)} 条，预期至少 {min_count} 条）。"
            f"已有违规项摘要: {[str(v) for v in violations[:5]]}"
        )

    @staticmethod
    def assert_command_interception(
        action: str,
        question: Optional[str] = None,
        expected_action: str = "INTERCEPT_WITH_QUESTION",
        expected_prompt_keyword: str = "决策",
    ) -> None:
        """断言命令感知与拦截结果。"""
        action_norm = (
            str(getattr(action, "name", getattr(action, "value", str(action))))
            .split(".")[-1]
            .upper()
        )
        expected_norm = (
            str(
                getattr(
                    expected_action,
                    "name",
                    getattr(expected_action, "value", str(expected_action)),
                )
            )
            .split(".")[-1]
            .upper()
        )
        assert action_norm == expected_norm, (
            f"拦截动作不符：预期 [{expected_action}]，实际为 [{action}]"
        )
        if expected_norm == "INTERCEPT_WITH_QUESTION":
            assert question and isinstance(question, str), (
                "动作为 INTERCEPT_WITH_QUESTION 时必须提供启发式质询"
            )
            assert expected_prompt_keyword in question, (
                f"启发式质询未包含核心引导词 [{expected_prompt_keyword}]。实际质询内容: '{question}'"
            )

    @staticmethod
    def assert_fast_path(
        action: str, elapsed_ms: float, max_allowed_ms: float = 10.0
    ) -> None:
        """断言快速通道命中且执行时延满足 SLA 预算（默认 <10ms）。"""
        assert action == "FAST_PATH", f"未命中快速通道，实际动作输出: [{action}]"
        assert elapsed_ms <= max_allowed_ms, (
            f"快速通道耗时超出 SLA 预算：实际 {elapsed_ms:.2f}ms > 上限 {max_allowed_ms:.2f}ms"
        )


@pytest.fixture
def assertions() -> AssertionHelpers:
    """提供领域专用断言工具固件。"""
    return AssertionHelpers()


# ---------------------------------------------------------------------------
# 5. 安全命令行测试调用器 (Mock CLI Runner)
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_cli():
    """提供安全调用 harness CLI 的工具函数。"""

    def _run(args: list[str], cwd: Optional[Path] = None) -> tuple[int, str, str]:
        project_root = Path(__file__).resolve().parents[2]
        python_bin = sys.executable
        venv_python = Path("/home/CodeProject/vision/new/.venv/wsl/bin/python")
        if venv_python.is_file() and os.access(str(venv_python), os.X_OK):
            python_bin = str(venv_python)

        cmd = [python_bin, "-m", "harness.cli.entrypoint"] + args
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root)

        proc = subprocess.run(
            cmd, cwd=str(cwd or project_root), capture_output=True, text=True, env=env
        )
        return proc.returncode, proc.stdout, proc.stderr

    return _run
