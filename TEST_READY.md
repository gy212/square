# TEST_READY: Opaque-Box E2E Testing Acceptance Gate & Coverage Matrix

- **项目标识**: AI Coding Agent 约束工程可塑性 Harness 框架 (Constraint Engineering Harness)
- **发布状态**: **TEST SUITE READY / ACCEPTANCE GATE OPEN (门禁就绪，验收开放)**
- **发布日期**: 2026-11-14
- **测试赛道里程碑**: Milestone E2E-M5 (全量测试套件审计与就绪发布)
- **验收目标赛道**: 业务实现赛道 Milestone M4 最终交付门禁 (Implementation Track Acceptance Gate)
- **规范依据**:
  - `/home/square/.agents/teamwork/ORIGINAL_REQUEST.md` (原始需求与动机重塑定义)
  - `/home/square/PROJECT.md` (单向分层 L0~L6、20 项特性清单与接口契约)
  - `/home/square/TEST_INFRA.md` (四层测试方法学与基础设施设计规范)
  - `AGENTS.md` §1 ~ §10 与三份专项契约 (`issue_spec.md`, `pr_spec.md`, `review_spec.md`)

---

## 1. 测试运行器调用规范 (Test Runner Invocation & Options)

项目提供专用的轻量级测试运行器 `tests/e2e/test_runner.py`（基于 Python 标准库 `argparse` 与 pytest 调度适配），同时完全兼容系统直接调用 `pytest`。

### 1.1 统一执行入口 (`test_runner.py`)

```bash
# ---------------------------------------------------------------------------
# 1. 全量执行模式 (M4 最终里程碑验收门禁必须全绿)
# ---------------------------------------------------------------------------
python tests/e2e/test_runner.py --all

# ---------------------------------------------------------------------------
# 2. 按测试分层分级调度执行 (Tier 1 ~ 4)
# ---------------------------------------------------------------------------
python tests/e2e/test_runner.py --tier 1       # Tier 1: 等价类功能测试 (100 tests)
python tests/e2e/test_runner.py --tier 2       # Tier 2: 边界与防御测试 (100 tests)
python tests/e2e/test_runner.py --tier 3       # Tier 3: 两两正交交互测试 (20 tests)
python tests/e2e/test_runner.py --tier 4       # Tier 4: 真实世界演练场景 (10 tests)
python tests/e2e/test_runner.py --tier 1,2     # 支持多分层组合执行

# ---------------------------------------------------------------------------
# 3. 按特性过滤执行 (针对指定特性开发或调试)
# ---------------------------------------------------------------------------
python tests/e2e/test_runner.py --feature F11          # 仅执行特性 F11 相关的全部测试
python tests/e2e/test_runner.py --tier 1 --feature F2  # 仅执行 Tier 1 中特性 F2 的测试

# ---------------------------------------------------------------------------
# 4. 纯静态 AST 用例清点模式 (零环境依赖，秒级验证用例完整性)
# ---------------------------------------------------------------------------
python tests/e2e/test_runner.py --dry-run
python tests/e2e/test_runner.py --dry-run -v          # 输出所有 230 个测试的函数级定位清单

# ---------------------------------------------------------------------------
# 5. 调试与审计增强选项
# ---------------------------------------------------------------------------
python tests/e2e/test_runner.py --all -v              # 详细模式 (输出单个测试名与耗时)
python tests/e2e/test_runner.py --all -x              # 快速失败 (首个断言失败立即停止)
python tests/e2e/test_runner.py --all --json-summary report.json  # 导出结构化 JSON 报告
```

### 1.2 原生 Pytest 兼容调用

```bash
# 验证用例收集 (必须发现 >= 230 个用例且零收集崩溃)
pytest --collect-only tests/e2e

# 全量执行测试
pytest tests/e2e -v

# 单独执行指定分层目录
pytest tests/e2e/tier1_features/ -q
pytest tests/e2e/tier2_boundaries/ -q
pytest tests/e2e/tier3_combinations/ -q
pytest tests/e2e/tier4_scenarios/ -q
```

---

## 2. 退出码标准与通过/失败判定 (Pass/Fail Semantics & Exit Codes)

测试执行器与 CI/CD 门禁严格遵循以下标准化进程退出码：

| 退出码 | 状态标识 | 语义定义与判定标准 | 处理指引 |
|:-----:|:--------|:------------------|:--------|
| **`0`** | **PASSED** | **测试通过**：所选分层的所有测试用例全部断言成功；或在 `--dry-run` 模式下成功清点到完整用例集（>= 230）。 | 门禁通过，准予进入下一开发里程碑或发布。 |
| **`1`** | **FAILED** | **测试失败**：存在 1 个或多个测试断言失败，或在测试执行期发生未捕获的运行时异常。 | 门禁阻断，对照失败输出修复实现代码，严禁修改测试掩盖失败。 |
| **`2`** | **USAGE_ERROR** | **配置/参数错误**：命令行参数非法（如传入 `--tier 5`）、目标目录不存在、或用例语法解析阻断。 | 检查命令行传参，修正语法或配置路径后重试。 |

> **容错设计说明**：当在某个 Tier 中未发现匹配指定特性的测试时，运行器标识为 `NO_TESTS` 并返回 `0`，避免中断多步骤批量脚本。

---

## 3. 测试分层覆盖汇总表 (Coverage Summary Table)

测试体系严格遵循金字塔与正交组合四层模型，总用例数达到 **230 项独立测试**：

| 分层标识 | 分层名称 | 测试方法学 | 用例规模 | 目标文件路径 | 核心覆盖职责 |
|:-------:|:--------|:---------|:-------:|:------------|:------------|
| **Tier 1** | 等价类功能全覆盖<br>(Category-Partition) | 分类树 / 等价类划分 | **100 tests**<br>(20 特性 × 5) | `tests/e2e/tier1_features/`<br>- `test_tier1_cognitive_base.py`<br>- `test_tier1_specs_contracts.py`<br>- `test_tier1_ast_perception.py`<br>- `test_tier1_adjudication_cli.py` | 验证 20 项核心特性在标称、有效业务场景下的功能闭环与契约履约。 |
| **Tier 2** | 边界值与异常防御<br>(BVA & Corner Cases) | 边界值分析 (Off-by-one)<br>极值注入、防作弊与容错 | **100 tests**<br>(20 特性 × 5) | `tests/e2e/tier2_boundaries/`<br>- `test_tier2_cognitive_boundaries.py`<br>- `test_tier2_specs_boundaries.py`<br>- `test_tier2_ast_boundaries.py`<br>- `test_tier2_adjudication_boundaries.py` | 探测临界值（800/801行、100/101行）、0/负输入、分号与嵌套三元作弊、畸形配置及损坏数据容错。 |
| **Tier 3** | 两两正交组合交互<br>(Pairwise Combinations) | 两两正交组合测试 (Pairwise) | **20 tests**<br>(20 组特性交叉) | `tests/e2e/tier3_combinations/`<br>- `test_tier3_pairwise.py` | 验证多模块/特性协同运作时的集成契约（如感知与规则联动、审判与战绩入库联动、配置与通道联动）。 |
| **Tier 4** | 真实世界演练场景<br>(Real-World Workloads) | 全流程端到端仿真 | **10 tests**<br>(10 项完整演练) | `tests/e2e/tier4_scenarios/`<br>- `test_tier4_workloads.py` | 仿真不良动机 Agent（偷懒特判、表演式严谨、防御糊墙、遗留双轨、同谋测试等）被 Harness 纠偏重塑的完整工作流。 |
| **总计** | **全四层立体防护网** | **四维综合测试方法学** | **230 tests** | **覆盖 20 项特性 100%** | **收集期耗时 < 0.2s，零导入崩溃风险** |

---

## 4. 全特性覆盖清单矩阵 (Exhaustive Feature Checklist Matrix: F1 ~ F20)

每个特性均严格分配了 Tier 1（5 测试）、Tier 2（5 测试）、Tier 3（1~5 组交互）以及 Tier 4（1~4 项实战场景），**每个特性的独立覆盖用例数均达到 12 ~ 18 项**：

| # | 特性名称 (Feature) | 核心概念与规约源头 | T1 (功能) | T2 (边界) | T3 (交互组合) | T4 (实战场景) | 总测试数 | 覆盖状态 |
|:---:|:------------------|:------------------|:--:|:--:|:-----------|:-----------|:-------:|:----:|
| **F1** | 核心严谨性准绳 (Core Rigor) | 严谨性取决于本质跑通与对位证据，非跑测规模 (`AGENTS.md` §35-36, R1.1) | 5 | 5 | Pairwise #1 (F1 × F13) | Scenario #1 (S01) | 12 | **AUDITED** |
| **F2** | 领域抽象与本体归属 (Ontology) | 概念归属三问，向上抽象，严禁样本特判分支 (`AGENTS.md` §1, R1.2) | 5 | 5 | Pairwise #2 (F2 × F16) | Scenario #2 (S02) | 12 | **AUDITED** |
| **F3** | 价值闭环与演进替换 (Evolution) | 建用一体，SSOT源头只算一次，严禁留 legacy 双轨 (`AGENTS.md` §2, §7, R1.3) | 5 | 5 | Pairwise #3 (F3 × F11) | Scenario #3 (S03) | 12 | **AUDITED** |
| **F4** | 第一性原理与受阻熔断 (Stop-Loss) | 物理常识优先，1轮受阻立即熔断停手汇报反例 (`AGENTS.md` §3, R1.4) | 5 | 5 | Pairwise #4 (F4 × F13) | Scenario #4 (S04) | 12 | **AUDITED** |
| **F5** | 最小化核查与回答即停 (Min Verify) | 四要素准入，单点验证回答即停，无反证不扫测 (`AGENTS.md` §4, R1.5) | 5 | 5 | Pairwise #5 (F5 × F14) | Scenario #1 (S01), #4 (S04) | 13 | **AUDITED** |
| **F6** | 单一职责与高内聚 (Single Resp) | 头部 docstring 专一职责，杜绝 utils 杂物箱与机械切片 (`AGENTS.md` §5, R1.6) | 5 | 5 | Pairwise #6 (F6 × F11) | Scenario #6 (S06) | 12 | **AUDITED** |
| **F7** | 显式假设与持续推进 (Assumptions) | 预先对齐连带范围，授权下推进，直言反驳架构倒退 (`AGENTS.md` §6, R1.7) | 5 | 5 | Pairwise #7 (F7 × F16) | Scenario #7 (S07) | 12 | **AUDITED** |
| **F8** | 极简实现与内部Fail-Fast (Fail-Fast) | YAGNI，外部边界校验，内部契约快速失败，禁 getattr 糊墙 (`AGENTS.md` §8, R1.8) | 5 | 5 | Pairwise #8 (F8 × F11) | Scenario #8 (S08) | 12 | **AUDITED** |
| **F9** | 真实业务与拒绝同谋 (Anti-Complicity) | 独立语义推导预期，兄弟场景必验，禁保护性假测试 (`AGENTS.md` §10, R1.9) | 5 | 5 | Pairwise #9 (F9 × F16) | Scenario #5 (S05) | 12 | **AUDITED** |
| **F10** | 专项工作流契约 (Contracts) | Issue 根因锁定、PR 架构诚信交底、Review 审判契约 (`issue_spec.md`, `pr_spec.md`) | 5 | 5 | Pairwise #10 (F10 × F15) | Scenario #2 (S02), #3 (S03) | 13 | **AUDITED** |
| **F11** | 静态 AST 架构门禁 (AST Guards) | 单向分层、Tarjan 无环图、私有越界、预算及棘轮规则 (`test_architecture.py`, R2.1) | 5 | 5 | Pairwise #3, #6, #8, #11, #12 | Scenario #6, #8, #10 | 18 | **AUDITED** |
| **F12** | 双引擎解析与防作弊 (Dual-Engine) | Tree-sitter 适配与 AST 降级，拦截分号同行与多重三元 (R2.1, survey_ast) | 5 | 5 | Pairwise #11, #13 | Scenario #6 (S06) | 13 | **AUDITED** |
| **F13** | 动态感知与启发式质询 (Perception) | 运行时命令分类，打断哈希核对与盲目扫测，抛出思维质问 (R2.2) | 5 | 5 | Pairwise #1, #4, #14 | Scenario #1 (S01), #4 (S04) | 15 | **AUDITED** |
| **F14** | 智能分级通道 (Tiered Routing) | 纯文档/配置走 Fast-Path (<10ms SLA)，代码走严格门禁 (R2.3) | 5 | 5 | Pairwise #5, #15 | Scenario #1 (S01), #10 (S10) | 14 | **AUDITED** |
| **F15** | CLI 与 Agent 钩子 (CLI & Hooks) | `harness` 命令行分发，Claude/Codex/Antigravity 生命周期钩子 (R2, R3.1) | 5 | 5 | Pairwise #10, #15, #16 | Scenario #10 (S10) | 14 | **AUDITED** |
| **F16** | 反锚定独立审判 (Adjudication) | 脱钩基准建模，五把手术刀深度审查，倒金字塔前 3 行亮裁决 (`review_spec.md`, R3.1) | 5 | 5 | Pairwise #2, #7, #9, #17 | Scenario #2, #3, #5, #7 | 18 | **AUDITED** |
| **F17** | 项目专属可塑配置 (Malleable Config) | YAML/JSON 模式验证，规则启闭，阈值调节与反例注入 (R3.2) | 5 | 5 | Pairwise #12, #16, #18 | Scenario #9 (S09) | 14 | **AUDITED** |
| **F18** | 战绩沉淀入库工具 (Trophy Cases) | `harness case add` 记录反例，JSONL 存储，Few-Shot 提示词导出 (R3.3) | 5 | 5 | Pairwise #14, #17, #18, #19 | Scenario #2 (S02), #9 (S09) | 16 | **AUDITED** |
| **F19** | 框架自举 Dogfooding (Dogfooding) | 自身代码严格遵循单向分层、零 utils、800/100 预算与零棘轮 (R4) | 5 | 5 | Pairwise #13, #20 | Scenario #10 (S10) | 13 | **AUDITED** |
| **F20** | 端到端演练案例 (E2E Rehearsal) | 偷懒/免责/形式主义 Agent 在 Harness 把关下成功重塑全链路 (AC E2E) | 5 | 5 | Pairwise #19, #20 | Scenario #10 (S10) | 13 | **AUDITED** |
| **合计** | **全特性 100% 覆盖** | **4 个分层、20 项特性、全矩阵立体覆盖** | **100** | **100** | **20** | **10** | **230** | **100% READY** |

---

## 5. 测试方法学与架构守则概要 (Testing Methodology & Principles)

E2E 测试基础设施在设计与落地过程中坚决执行以下工程原则：

1. **需求驱动与反同谋测试 (Requirement-Driven & Anti-Complicity)**：
   - 绝不通过阅读具体实现反写测试，测试断言完全来自独立推导的理想业务基准。
   - 当遇到实现错误或半拉子工程时，测试坚决失败，严禁编写为错误逻辑辩护的“毒药测试”。
2. **严格黑盒边界 (Opaque-Box Boundary)**：
   - 测试代码仅允许触碰：CLI 命令接口、顶层公开导出 API（`__init__.py` 或领域顶层类）、标准工件文件（Markdown 契约、YAML/JSON 配置、JSONL 战绩库）。
   - 严禁导入任何以 `_` 开头的私有函数，严禁使用 Monkeypatch 侵入内部状态。
3. **渐进式可测性与防崩设计 (Progressive Testability)**：
   - 收集期与执行期彻底解耦：在任何尚未完全实现的模块环境中，`pytest --collect-only` 与 `test_runner.py --dry-run` 必须 100% 稳定收集 230 个用例，杜绝因模块未完成而在导入期抛出 `ImportError` 或 `SyntaxError` 炸毁整个测试套件。
   - 安全加载器（`safe_import_harness_module`）在执行期提供清晰的断言错误提示，支持业务里程碑并行推进。
4. **沙盒隔离与零系统污染 (Hermetic Sandboxing)**：
   - 每个测试均在独立的临时目录（基于 `tmp_path` 的 `SandboxWorkspace`）中运行，自动生成微型 `.git` 和配置文件，测试结束后自动销毁，零系统污染。

---

## 6. 实现赛道消费与验收门禁指引 (Implementation Track Consumption & M4 Acceptance Gate)

### 6.1 M4 最终里程碑验收硬性门禁 (Final Milestone Gate)
业务开发团队在提交 Milestone M4 验收时，必须满足以下硬性条件：
1. **执行验收命令**：
   ```bash
   python tests/e2e/test_runner.py --all
   ```
2. **通过标准**：
   - 进程退出码必须为 **`0`**。
   - **230 项测试必须 100% 全部通过（230 passed, 0 failed, 0 skipped, 0 errors）**。
   - 无任何由于架构门禁违规触发的绕过或标记跳过。

### 6.2 渐进式开发过程中的诊断与消费指引
在 M1、M2、M3、M4 各阶段推进时，开发者应利用测试套件进行针对性自检：
- **开发特定特性时**：执行 `python tests/e2e/test_runner.py --feature Fxx` 进行精准回归。
- **排查断言失败时**：追加 `-v -x` 参数（如 `python tests/e2e/test_runner.py --tier 1 --feature F11 -v -x`）快速定位首个失败断言与差异堆栈。
- **性能与 SLA 验证**：在修改感知与分级路由时，重点运行 Tier 1 & Tier 2 中关于 F14 的测试，确保 Fast-Path 耗时持续满足 `< 10ms` 的 SLA 要求。

### 6.3 缺陷修复与红线纪律 (Defect Remediation Red Lines)
1. **严禁修改测试代码**：当 E2E 测试失败时，缺陷唯一位于实现模块（`/home/square/harness/`）或配置文件中。严禁通过放宽测试断言、删除测试用例或特判测试环境来“修绿”测试。
2. **严禁引入杂物箱**：修复任何 bug 时，不得创建 `utils/helpers/common` 等垃圾箱模块，公共逻辑必须根据领域本质沉淀至专用模块。
3. **保持自举架构合规**：框架自身的任何改动必须同时通过 `tests/test_architecture.py` 自身守护测试，棘轮允许上限保持为 0。

---
*本文档由 Opaque-Box E2E Testing Track 在完成全部 230 项测试的编写、审查与校验后正式签发。*
