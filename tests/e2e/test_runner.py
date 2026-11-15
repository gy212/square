#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E2E 测试套件独立执行器 (tests/e2e/test_runner.py).

核心职责：
1. 依据命令行参数 (--tier 1~4, --all, --feature) 调度分层并分级执行 E2E 测试。
2. 提供完全零外部依赖的 AST 静态测试用例发现与审计器 (--dry-run)。
3. 自动探测、适配并分发至系统或虚拟环境中的 pytest 测试引擎。
4. 提供美观清晰的测试执行汇总、耗时统计与标准进程退出码 (0=成功, 1=失败, 2=参数错误)。
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

E2E_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = E2E_ROOT.parent.parent

TIER_DIRS: Dict[int, Path] = {
    1: E2E_ROOT / "tier1_features",
    2: E2E_ROOT / "tier2_boundaries",
    3: E2E_ROOT / "tier3_combinations",
    4: E2E_ROOT / "tier4_scenarios",
    5: E2E_ROOT / "tier5_adversarial",
}

TIER_DESCRIPTIONS: Dict[int, str] = {
    1: "Tier 1: Category-Partition Feature Coverage (F1~F20, 100 tests)",
    2: "Tier 2: Boundary Value Analysis & Edge Cases (F1~F20, 100 tests)",
    3: "Tier 3: Pairwise Combinatorial Interactions (20 tests)",
    4: "Tier 4: Realistic Workload Scenarios (10 tests)",
    5: "Tier 5: Adversarial Coverage Hardening & Remediation (23 tests)",
}


# ---------------------------------------------------------------------------
# 1. 静态用例发现器 (Zero-Dependency AST Collector)
# ---------------------------------------------------------------------------


@dataclass
class DiscoveredTestCase:
    """静态解析发现的测试用例元数据。"""

    tier: int
    file_path: Path
    test_name: str
    line_number: int
    features: tuple[str, ...] = field(default_factory=tuple)
    feature: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.feature and self.features:
            self.feature = self.features[0]
        elif self.feature and not self.features:
            self.features = (self.feature,)


def canonicalize_feature(feature_str: Optional[str]) -> Optional[str]:
    """将各种格式的特性标识规范化为标准格式 (如 'F01' -> 'F1', '1' -> 'F1', 'f1' -> 'F1')."""
    if not feature_str:
        return None
    clean = feature_str.strip()
    match = re.match(r"^[fF]?(?:eature)?_?([0-9]{1,2})$", clean)
    if match:
        num = int(match.group(1))
        if 1 <= num <= 20:
            return f"F{num}"
    return clean.upper()


TIER4_SCENARIO_FEATURES: Dict[str, Tuple[str, ...]] = {
    "S01": ("F1", "F5", "F13", "F14"),
    "S02": ("F2", "F10", "F16", "F18"),
    "S03": ("F3", "F10", "F16"),
    "S04": ("F4", "F5", "F13"),
    "S05": ("F9", "F16"),
    "S06": ("F6", "F11", "F12"),
    "S07": ("F7", "F16"),
    "S08": ("F8", "F11"),
    "S09": ("F17", "F18"),
    "S10": ("F11", "F14", "F15", "F19", "F20"),
}


def _extract_features_from_name(
    name: str, tier_id: Optional[int] = None
) -> Tuple[str, ...]:
    """从函数名、类名或文件名中提取所有特性标识 (如 F1 ~ F20)，并支持 Tier 4 场景映射。"""
    pattern = r"(?:^|_|[Tt]est)[fF](?:eature)?_?([0-9]{1,2})(?=[_A-Z]|\b|\$)"
    matches = re.findall(pattern, name)
    feats: List[str] = [f"F{int(m)}" for m in matches if 1 <= int(m) <= 20]

    # 支持 Tier 4 场景名称到特性的映射 (e.g. test_t4_s01_... -> S01 -> F1, F5, F13, F14)
    s_match = re.search(r"(?:^|_)[sS](0[1-9]|10)(?:_|$)", name)
    if s_match:
        s_key = f"S{int(s_match.group(1)):02d}"
        if s_key in TIER4_SCENARIO_FEATURES:
            for sf in TIER4_SCENARIO_FEATURES[s_key]:
                if sf not in feats:
                    feats.append(sf)

    return tuple(feats)


def _extract_feature_from_name(name: str) -> Optional[str]:
    """向后兼容辅助函数：从名称中提取首个特性标识。"""
    feats = _extract_features_from_name(name)
    return feats[0] if feats else None


def static_discover_tests(
    tier_ids: Sequence[int], feature_filter: Optional[str] = None
) -> List[DiscoveredTestCase]:
    """通过 AST 静态扫描指定 Tier 目录中的测试用例，不执行代码，零依赖。

    Args:
        tier_ids: 待扫描的 Tier ID 序列 (1, 2, 3, 4)。
        feature_filter: 可选的特性过滤标识 (如 'F11', '11', 'f11')。

    Returns:
        满足条件的测试用例元数据列表。
    """
    discovered: List[DiscoveredTestCase] = []
    normalized_feature = canonicalize_feature(feature_filter)

    for tier_id in tier_ids:
        tier_dir = TIER_DIRS.get(tier_id)
        if not tier_dir or not tier_dir.exists():
            continue

        for py_file in sorted(tier_dir.glob("test_*.py")):
            try:
                content = py_file.read_bytes()
                tree = ast.parse(content, filename=str(py_file))
            except Exception as exc:
                print(f"[WARN] 静态解析文件失败 {py_file.name}: {exc}", file=sys.stderr)
                continue

            file_features = _extract_features_from_name(py_file.stem, tier_id)

            for node in tree.body:
                # 顶层测试函数
                if isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and node.name.startswith("test_"):
                    fn_feats = _extract_features_from_name(node.name, tier_id)
                    feats = fn_feats if fn_feats else file_features
                    discovered.append(
                        DiscoveredTestCase(
                            tier=tier_id,
                            file_path=py_file,
                            test_name=node.name,
                            line_number=node.lineno,
                            features=feats,
                            feature=feats[0] if feats else None,
                        )
                    )

                # 测试类内部的测试方法
                elif isinstance(node, ast.ClassDef) and (
                    node.name.startswith("Test") or node.name.endswith("Test")
                ):
                    for item in node.body:
                        if isinstance(
                            item, (ast.FunctionDef, ast.AsyncFunctionDef)
                        ) and item.name.startswith("test_"):
                            full_name = f"{node.name}::{item.name}"
                            fn_feats = _extract_features_from_name(item.name, tier_id)
                            cls_feats = _extract_features_from_name(node.name, tier_id)
                            feats = fn_feats or cls_feats or file_features
                            discovered.append(
                                DiscoveredTestCase(
                                    tier=tier_id,
                                    file_path=py_file,
                                    test_name=full_name,
                                    line_number=item.lineno,
                                    features=feats,
                                    feature=feats[0] if feats else None,
                                )
                            )

    # 应用特性过滤
    if normalized_feature:
        is_canonical = bool(re.match(r"^F[0-9]{1,2}$", normalized_feature))
        if is_canonical:
            discovered = [t for t in discovered if normalized_feature in t.features]
        else:
            filter_lower = normalized_feature.lower()
            discovered = [
                t
                for t in discovered
                if any(f.lower() == filter_lower for f in t.features)
                or filter_lower in t.test_name.lower()
                or filter_lower in t.file_path.stem.lower()
            ]

    return discovered


# ---------------------------------------------------------------------------
# 2. Pytest 执行环境探测器 (Pytest Execution Dispatcher)
# ---------------------------------------------------------------------------


def locate_pytest_executable(custom_path: Optional[str] = None) -> Optional[str]:
    """探测系统中可用的 pytest 可执行文件或其对应的 Python 解释器。"""
    if custom_path:
        p = Path(custom_path)
        if p.is_file() and os.access(str(p), os.X_OK):
            return str(p)
        print(
            f"[WARN] 指定的 pytest 路径不存在或不可执行: {custom_path}", file=sys.stderr
        )

    # 1. 优先探测当前 Python 环境是否内置 pytest
    try:
        import pytest  # noqa: F401

        return sys.executable
    except ImportError:
        pass

    # 2. 探测常见虚拟环境路径
    candidates = [
        Path("/home/CodeProject/vision/new/.venv/wsl/bin/pytest"),
        Path("/home/CodeProject/vision/new/.venv/bin/pytest"),
        PROJECT_ROOT / ".venv" / "bin" / "pytest",
        Path(sys.prefix) / "bin" / "pytest",
    ]
    for cand in candidates:
        if cand.is_file() and os.access(str(cand), os.X_OK):
            return str(cand)

    # 3. 检查系统 PATH 中的 pytest
    which_pytest = shutil.which("pytest")
    if which_pytest:
        return which_pytest

    return None


# ---------------------------------------------------------------------------
# 3. 测试调度与执行 (Test Execution Dispatcher)
# ---------------------------------------------------------------------------


@dataclass
class TierExecutionResult:
    """单一 Tier 的执行结果记录。"""

    tier: int
    target_dir: Path
    exit_code: int
    duration_seconds: float
    output: str
    passed: bool
    status_label: str


def execute_tier_pytest(
    tier: int,
    pytest_bin: str,
    feature_filter: Optional[str] = None,
    verbose: bool = False,
    fail_fast: bool = False,
    extra_args: Optional[List[str]] = None,
) -> TierExecutionResult:
    """针对单一 Tier 调度执行 pytest。"""
    target_dir = TIER_DIRS.get(tier, E2E_ROOT)
    if not target_dir.exists():
        return TierExecutionResult(
            tier=tier,
            target_dir=target_dir,
            exit_code=0,
            duration_seconds=0.0,
            output=f"分层目录暂未就绪 (规划中): {target_dir}",
            passed=True,
            status_label="PENDING_DIRECTORY",
        )

    # 组装命令行
    if pytest_bin == sys.executable:
        cmd = [sys.executable, "-m", "pytest", str(target_dir)]
    else:
        cmd = [pytest_bin, str(target_dir)]

    if verbose:
        cmd.append("-v")
    else:
        cmd.append("-q")

    if fail_fast:
        cmd.append("-x")

    if feature_filter:
        matching_tests = static_discover_tests([tier], feature_filter=feature_filter)
        if not matching_tests:
            return TierExecutionResult(
                tier=tier,
                target_dir=target_dir,
                exit_code=0,
                duration_seconds=0.0,
                output=f"在 Tier {tier} 中未发现匹配特性 '{feature_filter}' 的测试用例",
                passed=True,
                status_label="NO_TESTS",
            )
        # 精确匹配发现的测试函数名称，杜绝 -k 排除子串导致的漏测与 deselection 问题
        test_names = [t.test_name.split("::")[-1] for t in matching_tests]
        feat_k = " or ".join(test_names)
        cmd.extend(["-k", feat_k])

    if extra_args:
        cmd.extend(extra_args)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT)

    start_time = time.time()
    try:
        proc = subprocess.run(
            cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True, env=env
        )
        duration = time.time() - start_time
        ret = proc.returncode
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    except Exception as exc:
        duration = time.time() - start_time
        ret = 1
        output = f"执行 pytest 过程发生异常: {exc}"

    # pytest 退出码说明:
    # 0: 全部测试通过
    # 1: 存在测试断言失败
    # 5: 目录存在但尚未收集到任何测试用例 (例如空目录)
    is_passed = ret == 0 or ret == 5
    status_label = (
        "PASSED" if ret == 0 else ("NO_TESTS" if ret == 5 else f"FAILED (code {ret})")
    )

    return TierExecutionResult(
        tier=tier,
        target_dir=target_dir,
        exit_code=0 if ret == 5 else ret,
        duration_seconds=duration,
        output=output.strip(),
        passed=is_passed,
        status_label=status_label,
    )


# ---------------------------------------------------------------------------
# 4. 命令行参数解析与校验
# ---------------------------------------------------------------------------


def parse_arguments(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """定义并解析 CLI 命令行参数。"""
    parser = argparse.ArgumentParser(
        prog="test_runner.py",
        description="面向 AI Coding Agent 的 Harness 框架黑盒 E2E 测试套件执行器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""示例用法:
  python tests/e2e/test_runner.py --dry-run
  python tests/e2e/test_runner.py --tier 1
  python tests/e2e/test_runner.py --all
  python tests/e2e/test_runner.py --feature F11 --dry-run
  python tests/e2e/test_runner.py --tier 1,2 -v
""",
    )
    parser.add_argument(
        "--tier",
        type=str,
        default="all",
        help="执行指定分层 (可选 1, 2, 3, 4 或 all，支持逗号分隔如 '1,2')",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="全量执行 Tier 1~4 全部测试套件 (等效于 --tier all)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="纯静态 AST 用例清点模式，零外部依赖，不执行测试代码，退出码恒为 0",
    )
    parser.add_argument(
        "--feature",
        type=str,
        default=None,
        help="仅执行或清点指定特性的测试 (例如 'F11' 或 '11')",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="输出详细的执行日志与用例清单"
    )
    parser.add_argument(
        "-x", "--fail-fast", action="store_true", help="遇到首个失败用例时立即终止执行"
    )
    parser.add_argument(
        "--pytest-path", type=str, default=None, help="显式指定 pytest 可执行文件路径"
    )
    parser.add_argument(
        "--json-summary",
        type=str,
        default=None,
        help="将测试执行结果汇总导出为 JSON 文件",
    )

    args = parser.parse_args(argv)
    return args


def resolve_tier_selection(tier_arg: str, all_flag: bool) -> List[int]:
    """解析并校验用户指定的 Tier 列表。非法输入抛出 ValueError。"""
    if all_flag or tier_arg.strip().lower() == "all":
        return [1, 2, 3, 4]

    selected: List[int] = []
    for part in tier_arg.split(","):
        clean = part.strip()
        if not clean:
            continue
        if not clean.isdigit() or int(clean) not in (1, 2, 3, 4, 5):
            raise ValueError(
                f"非法的 Tier 分层选项: '{clean}'。允许的值为 1, 2, 3, 4, 5 或 'all' (例如 --tier 1 或 --tier 1,2)"
            )
        selected.append(int(clean))

    if not selected:
        return [1, 2, 3, 4]
    return sorted(list(set(selected)))


def print_banner(text: str) -> None:
    """打印结构化横幅。"""
    print(f"\n{'=' * 75}\n  {text}\n{'=' * 75}")


# ---------------------------------------------------------------------------
# 5. 主程序入口 (Main Execution Flow)
# ---------------------------------------------------------------------------


def main(argv: Optional[Sequence[str]] = None) -> int:
    """测试执行器主入口函数。返回标准进程退出码。"""
    try:
        args = parse_arguments(argv)
        tiers = resolve_tier_selection(args.tier, args.all)
    except SystemExit as exc:
        return 2 if exc.code != 0 else 0
    except ValueError as err:
        print(f"[ERROR] 参数解析失败: {err}", file=sys.stderr)
        return 2

    print_banner("Harness Opaque-Box E2E Test Suite Runner")
    print(f"工作目录: {PROJECT_ROOT}")
    print(f"目标分层: {[f'Tier {t}' for t in tiers]}")
    if args.feature:
        print(f"特性过滤: {args.feature}")

    # 1. 纯静态用例发现模式 (--dry-run)
    if args.dry_run:
        print_banner("DRY-RUN 静态用例发现审计报告")
        tests = static_discover_tests(tiers, feature_filter=args.feature)
        counts_by_tier: Dict[int, int] = {t: 0 for t in tiers}
        for item in tests:
            counts_by_tier[item.tier] += 1

        for tier in tiers:
            desc = TIER_DESCRIPTIONS.get(tier, f"Tier {tier}")
            print(f"- {desc}: 发现 {counts_by_tier[tier]} 个测试用例")
            if args.verbose:
                tier_tests = [t for t in tests if t.tier == tier]
                for t in tier_tests:
                    feat_str = f" [{', '.join(t.features)}]" if t.features else ""
                    print(
                        f"    * {t.file_path.name}:{t.line_number} -> {t.test_name}{feat_str}"
                    )

        total_discovered = len(tests)
        print(f"\n总计发现测试用例数: {total_discovered}")
        if not args.feature:
            if total_discovered >= 230:
                print("✔ 发现用例总数达标 (>= 230)")
            else:
                print(
                    f"ℹ 当前已就绪用例数: {total_discovered} / 全套规划目标 230 (后续里程碑将持续补充)"
                )

        return 0

    # 2. 正常测试执行模式
    pytest_bin = locate_pytest_executable(args.pytest_path)
    if not pytest_bin:
        print("[ERROR] 未能在系统中检测到可用的 pytest 运行环境！", file=sys.stderr)
        print(
            "提示：请确认虚拟环境已创建，或通过 --pytest-path 显式指定 pytest 二进制文件。",
            file=sys.stderr,
        )
        return 1

    print(f"测试引擎: {pytest_bin}\n")

    overall_start = time.time()
    tier_results: List[TierExecutionResult] = []
    has_failure = False

    for tier in tiers:
        desc = TIER_DESCRIPTIONS.get(tier, f"Tier {tier}")
        print(f"\n>>> 正在调度执行 {desc} ...")
        res = execute_tier_pytest(
            tier=tier,
            pytest_bin=pytest_bin,
            feature_filter=args.feature,
            verbose=args.verbose,
            fail_fast=args.fail_fast,
        )
        tier_results.append(res)
        print(f"    耗时: {res.duration_seconds:.2f}s | 状态: {res.status_label}")

        if not res.passed:
            has_failure = True
            if args.verbose or not args.fail_fast:
                print(f"    输出摘要:\n{res.output}")
            if args.fail_fast:
                print(">>> 触发 --fail-fast，提前终止后续分层调度。")
                break

    total_duration = time.time() - overall_start

    # 3. 统计汇总与输出
    print_banner("E2E 测试套件执行汇总报告")
    for res in tier_results:
        status_tag = "✔ 成功" if res.passed else "✖ 失败"
        print(
            f"Tier {res.tier}: {status_tag} ({res.status_label}) | 耗时: {res.duration_seconds:.2f}s"
        )
    print(f"\n总执行耗时: {total_duration:.2f}s")

    if args.json_summary:
        summary_data = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "total_duration": total_duration,
            "overall_status": "FAILED" if has_failure else "PASSED",
            "tiers": [
                {
                    "tier": r.tier,
                    "target_dir": str(r.target_dir),
                    "exit_code": r.exit_code,
                    "duration": r.duration_seconds,
                    "status_label": r.status_label,
                    "passed": r.passed,
                }
                for r in tier_results
            ],
        }
        try:
            out_path = Path(args.json_summary)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(summary_data, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            print(f"JSON 报告已保存至: {args.json_summary}")
        except Exception as err:
            print(f"[WARN] 导出 JSON 报告失败: {err}", file=sys.stderr)

    if has_failure:
        print("\n最终结果: 存在失败用例 (Exit Code 1)")
        return 1
    else:
        print("\n最终结果: 全部通过 (Exit Code 0)")
        return 0


if __name__ == "__main__":
    sys.exit(main())
