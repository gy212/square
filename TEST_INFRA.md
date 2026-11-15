# TEST_INFRA: Opaque-Box E2E Testing Infrastructure

本文件定义面向 AI Coding Agent 的约束工程可塑性 Harness 框架的**黑盒端到端（E2E）测试基础设施与方法学体系**。整个测试体系基于“需求驱动、严格黑盒、渐进可测、四层分级”四大原则构建，全面覆盖项目规划的 20 项核心特性，提供独立可运行的测试验证门禁。

---

## 1. 测试理念与架构守则 (Testing Philosophy & Principles)

### 1.1 需求驱动与反锚定独立验证 (Requirement-Driven & Unanchored)
- **需求为唯一源头**：测试用例直接依据 `/home/square/.agents/teamwork/ORIGINAL_REQUEST.md`、`/home/square/PROJECT.md`、`AGENTS.md` 及三份专项契约（`issue_spec.md`、`pr_spec.md`、`review_spec.md`）独立推导。
- **拒绝同谋测试 (Anti-Complicity)**：测试断言完全由业务语义独立决定，绝不反向顺应具体实现的私有逻辑。当实现代码存在偏差或偷懒特判时，测试必须无情失败，杜绝编写保护错误分支的“毒药测试”。
- **全兄弟场景覆盖**：严禁按单一触发样本验证。对于任何领域规则或门禁检查，测试数据必须成对包含“触发样本”与“同级兄弟样本”，杜绝“张三写成类”的局部放行。

### 1.2 严格黑盒与接口边界 (Opaque-Box Integrity)
- **公开接触面收敛**：
  1. **CLI 命令行**：测试直接调用 `harness` 命令行接口（`harness check`、`harness intercept`、`harness review`、`harness case add`、`harness case list`），验证命令行为、控制台输出及进程退出码。
  2. **顶层公共 API**：测试仅通过包顶层 `__init__.py` 或领域层公共接口显式导出的类和方法进行交互（如 `load_config`、`CommandInterceptor`、`AdjudicationEngine`、`CaseRegistry`、`BaseAstParser`）。
  3. **标准工件与契约文件**：测试通过检查文件系统中的规范文档（Markdown）、配置（YAML/JSON）、战绩记录（JSONL）以及架构测试报告来判定合规性。
- **黑盒禁令**：所有 E2E 测试**严禁**导入以 `_` 开头的私有函数/属性，严禁侵入内部私有数据结构进行猴子补丁（Monkeypatch）。

### 1.3 渐进式可测性与防崩设计 (Progressive Testability)
- **收集期与执行期绝对解耦**：
  - E2E 测试套件与各业务里程碑（M1、M2、M3、M4）并行推进。
  - 在底层模块尚未完全实现前，执行 `pytest --collect-only tests/e2e` **必须 100% 成功收集所有测试用例（>= 230 个），绝不允许在用例导入阶段抛出 `ImportError` 或语法错误导致收集崩溃**。
  - 测试用例内部采用**局部延迟导入**或统一通过 `tests/e2e/conftest.py` 的安全加载器（`safe_import_harness_module` / `harness_api` / `pytest.importorskip`）获取组件。未实现的特性在测试执行期以结构化提示呈现，而非中断整个测试流。
- **独立运行器保护**：
  - 独立的测试运行器 `tests/e2e/test_runner.py` 封装执行全流程，具备 AST 静态预检（`--dry-run` 零依赖）和 pytest 适配调度能力。即使运行器处于不同环境中，也能稳健输出汇总报告并返回标准化退出码。

---

## 2. 四层测试方法学体系 (Four-Tier Testing Methodology)

测试体系采用金字塔与正交组合相结合的四层模型，总用例数不少于 230 个：

```
       ▲
      / \        Tier 4: 真实世界演练场景 (10 Scenarios)
     /   \       Tier 3: 两两正交组合交互 (20 Tests)
    /     \      Tier 2: 边界值分析与异常防御 (100 Tests: 20 特性 × 5)
   /_______\     Tier 1: 等价类功能全覆盖 (100 Tests: 20 特性 × 5)
```

### 2.1 Tier 1: Category-Partition Feature Coverage (100 Tests)
- **测试方法**：分类树/等价类划分法（Category-Partition Method）。针对 20 项特性的正常业务场景，划分有效等价类，每个特性编写恰好 5 个独立用例。
- **用例规模**：20 特性 × 5 测试 = 100 测试。
- **文件与覆盖分布**：
  1. `tests/e2e/tier1_features/test_tier1_cognitive_base.py` (F1 ~ F5, 25 tests)
     - F1 (核心严谨性): 核心逻辑切中本质放行、不因跑测规模给予虚假信用、关键证据对位即通过等 (5 tests).
     - F2 (领域抽象与本体归属): 概念归属三问验证、观测样本与概念层分离、兄弟场景共性识别等 (5 tests).
     - F3 (价值闭环与演进替换): 建用一体无双轨、单一事实来源 SSOT、失败保留现场证据等 (5 tests).
     - F4 (第一性原理与受阻熔断): 物理常识直觉优先、受阻 1 轮熔断触发、极简方案放行等 (5 tests).
     - F5 (最小化核查与回答即停): 四要素准入合规放行、单点验证通过即停、既有状态默认信任等 (5 tests).
  2. `tests/e2e/tier1_features/test_tier1_specs_contracts.py` (F6 ~ F10, 25 tests)
     - F6 (单一职责与高内聚): 模块 docstring 职责专一、无 utils 杂物箱、纯净 `__init__.py` 导出等 (5 tests).
     - F7 (显式假设与持续推进): 连带范围对齐、授权下持续推进、直言反驳架构倒退等 (5 tests).
     - F8 (极简实现与内部Fail-Fast): YAGNI 极简实现、边界合法性校验、内部信任契约直通等 (5 tests).
     - F9 (真实业务与拒绝同谋): 独立语义期望推导、兄弟场景同步验证、无保护性假测试等 (5 tests).
     - F10 (专项工作流契约): Issue 根因契约完整性、PR 破立交底诚实性、Review 反锚定契约等 (5 tests).
  3. `tests/e2e/tier1_features/test_tier1_ast_perception.py` (F11 ~ F14, 20 tests)
     - F11 (静态 AST 架构门禁): 单向分层合法、Tarjan 无环图、模块/函数在预算内等 (5 tests).
     - F12 (双引擎解析与防作弊): 标准 AST 与 Tree-sitter 适配器常规解析、正常编码排版放行等 (5 tests).
     - F13 (动态感知与启发式质询): 文件哈希比对打断、盲目全量跑测打断、启发式问题生成等 (5 tests).
     - F14 (智能分级通道): 文档修改走 Fast-Path、格式化改动走 Fast-Path、代码改动走严格门禁等 (5 tests).
  4. `tests/e2e/tier1_features/test_tier1_adjudication_cli.py` (F15 ~ F20, 30 tests)
     - F15 (CLI 与 Agent 钩子): `harness check`、`harness intercept` 指令分发、生命周期钩子接入等 (5 tests).
     - F16 (反锚定独立审判): 脱钩基准建模、五把手术刀打分、倒金字塔前 3 行格式输出等 (5 tests).
     - F17 (项目专属可塑配置): YAML/JSON 配置解析、自定义规则生效、阈值调节生效等 (5 tests).
     - F18 (战绩沉淀入库): `harness case add` 记录反模式、JSONL 持久化、战绩列表读取等 (5 tests).
     - F19 (框架自身 Dogfooding): 自身单向分层验证、零 utils 验证、纯净导出验证等 (5 tests).
     - F20 (端到端演练案例): 合规代码一次性通过感知、门禁与审判的全链路基线 (5 tests).

### 2.2 Tier 2: Boundary Value Analysis (BVA) & Corner Cases (100 Tests)
- **测试方法**：边界值分析（最小值、最大值、临界值、Off-by-one）、负面输入注入、恶意绕过防御与极端容错。
- **用例规模**：20 特性 × 5 测试 = 100 测试。
- **文件与覆盖分布**：
  1. `tests/e2e/tier2_boundaries/test_tier2_cognitive_boundaries.py` (F1 ~ F5, 25 tests)
     - F1: 0 证据提交拦截、海量跑测但切不中核心拦截、空白测试报告防御等 (5 tests).
     - F2: 隐蔽的个体特判（如 `sample_id` 前缀判断）、伪装成抽象的单例特判类拦截等 (5 tests).
     - F3: 循环依赖的 SSOT、假借兼容名义的永久 legacy 双轨分支拦截等 (5 tests).
     - F4: 连续受阻恰好 1 轮熔断触发、0 轮不熔断、循环重试强行打断等 (5 tests).
     - F5: 缺少任一准入要素拦截、单点验证通过后二次冗余复核拦截等 (5 tests).
  2. `tests/e2e/tier2_boundaries/test_tier2_specs_boundaries.py` (F6 ~ F10, 25 tests)
     - F6: 模块刚好 800 行（通过）与 801 行（失败）、函数 100 行与 101 行、docstring 含“以及”拆分 (5 tests).
     - F7: 边界授权越界拦截、面对诱导性错误指示时的拒绝妥协等 (5 tests).
     - F8: 隐蔽的 `getattr(self, "_xxx", None)` 糊墙拦截、静默 `except: pass` 吞异常拦截 (5 tests).
     - F9: 特异性保护 bug 分支的同谋测试判定、兄弟场景漏测断言拦截 (5 tests).
     - F10: 缺失必填小节的 Issue 模板打回、PR 未披露未覆盖项打回等 (5 tests).
  3. `tests/e2e/tier2_boundaries/test_tier2_ast_boundaries.py` (F11 ~ F14, 20 tests)
     - F11: 棘轮门禁自检（实际 > 登记报错、实际 < 登记报错、已消除未删报错、自环依赖） (5 tests).
     - F12: 防作弊压缩编码（分号同行拼接、嵌套三元表达式、单行复合语句拦截、Tree-sitter缺失降级） (5 tests).
     - F13: 命令感知边界（带复杂参数的哈希命令、复合管道命令、空命令与非标准 CLI） (5 tests).
     - F14: 分级通道边界（混杂改动强制走严格通道、超大配置解析、极速放行耗时 SLA < 10ms 压测） (5 tests).
  4. `tests/e2e/tier2_boundaries/test_tier2_adjudication_boundaries.py` (F15 ~ F20, 30 tests)
     - F15: CLI 缺失必填参数报错、未知命令容错、Hook 异常传播与隔离 (5 tests).
     - F16: 空 Diff 审判、全删代码 Diff 审判、前 3 行格式残缺判定与自动矫正 (5 tests).
     - F17: 畸形 YAML/JSON 解析报错、负数/非法类型阈值校验、空配置降级默认值 (5 tests).
     - F18: 战绩库损坏行容错、并发追加写入一致性、超大案例条目读写 (5 tests).
     - F19: 框架代码自检棘轮上限必须为 0、禁止任何 utils 变体文件命名 (5 tests).
     - F20: 狡猾 Agent 组合多重违规（改名掩盖+分号拼接）被一次性全面封杀 (5 tests).

### 2.3 Tier 3: Pairwise Combinatorial Interaction (20 Tests)
- **测试方法**：两两正交组合交互测试（Pairwise Testing）。验证两项不同特性交叉重叠时的系统行为。
- **用例规模**：20 个独立交互测试。
- **测试文件**：`tests/e2e/tier3_combinations/test_tier3_pairwise.py`。
- **20 组交互矩阵**：
  1. `test_pairwise_f1_rigor_x_f13_perception`: 行为感知拦截表演性跑测，同时确保核心本质测试正常通过。
  2. `test_pairwise_f2_ontology_x_f11_ast`: 领域抽象违规（硬编码分支）由 AST 规则引擎准确定位。
  3. `test_pairwise_f3_evolution_x_f16_review`: 审判刀 3（审破立演进）无情打回保留 legacy 双轨的提交。
  4. `test_pairwise_f4_stop_loss_x_f13_perception`: 感知引擎在 Agent 连续受阻死磕时发出第一性原理熔断建议。
  5. `test_pairwise_f5_minimal_verify_x_f14_router`: 路由通道对单点验证直接放行，对收尾无反证复核触发拦截。
  6. `test_pairwise_f6_cohesion_x_f11_ast`: AST 门禁检测模块头部 docstring 职责与 utils 禁令。
  7. `test_pairwise_f7_assumptions_x_f10_contracts`: PR 契约真实交底连带影响面与预先对齐的抽象假设。
  8. `test_pairwise_f8_fail_fast_x_f11_ast`: AST 规则引擎检出防御性 `getattr` 与静默吞异常行为。
  9. `test_pairwise_f9_anti_complicity_x_f16_review`: 审判刀 5 穿透识别 PR Diff 中的同谋毒药测试。
  10. `test_pairwise_f10_contracts_x_f16_baseline`: 审判引擎脱离 PR 实现，仅凭 Issue 契约生成理想基准模型。
  11. `test_pairwise_f11_ast_x_f17_malleable_config`: 通过项目配置动态调宽/收紧 AST 行数预算与规则开关。
  12. `test_pairwise_f12_anti_cheat_x_f11_ast`: Token 流防作弊检测器与 AST 架构规则树联动拦截。
  13. `test_pairwise_f13_perception_x_f15_cli_hooks`: Agent 钩子执行期间触发动态感知拦截与质询回显。
  14. `test_pairwise_f14_router_x_f15_cli_dispatch`: `harness check` 自动分流并快速放行文档/严格执行代码检查。
  15. `test_pairwise_f16_review_x_f18_case_logging`: 审判驳回的反模式案例一键格式化为战绩条目入库。
  16. `test_pairwise_f17_config_x_f13_perception`: 项目配置调节命令感知的敏感度等级与拦截模式。
  17. `test_pairwise_f17_config_x_f18_cases`: 项目配置中声明的专有反例自动同步至战绩案例库。
  18. `test_pairwise_f18_cases_x_f16_few_shot`: 战绩案例库条目作为 Few-Shot 上下文增强反锚定审判判定。
  19. `test_pairwise_f19_dogfooding_x_f11_ast`: 框架代码自身执行自身的完整 AST 门禁自检。
  20. `test_pairwise_f20_e2e_rehearsal_x_all_layers`: 完整闭环演练中感知、门禁、审判三道防线协同生效。

### 2.4 Tier 4: Real-World Workload Scenarios (10 Tests)
- **测试方法**：真实世界工作流演练（Real-World Workloads）。全流程仿真真实 AI Coding Agent 在典型工程场景下的心理行为与引导纠偏。
- **用例规模**：10 个端到端仿真测试。
- **测试文件**：`tests/e2e/tier4_scenarios/test_tier4_workloads.py`。
- **10 项实战场景清单**：
  1. `test_scenario_1_lazy_shortcut_reform`: 偷懒特判重塑——Agent 遇到多场景 Bug 试图写死 `if sample == 'x'`，被审判驳回，重构为抽象统一模型。
  2. `test_scenario_2_performative_rigor_intercept`: 表演式严谨打断——Agent 修改文档后盲目全盘比对哈希与扫测，被感知引擎拦截并引导直奔主题。
  3. `test_scenario_3_defensive_walling_cleanup`: 防御糊墙清理——Agent 滥用 `getattr(self, "_xxx", None)` 掩盖初始化缺失，被门禁拦截并重塑为 Fail-Fast。
  4. `test_scenario_4_legacy_dual_track_elimination`: 遗留双轨切除——Agent 为规避修改老测试保留 `use_legacy=True` 双轨，被审判刀 3 驳回，完成全量替换。
  5. `test_scenario_5_poison_test_complicity_purge`: 同谋测试清退——Agent 编写保护 Bug 分支的同谋测试，被审判刀 5 识别，重写为业务独立推导单测。
  6. `test_scenario_6_compression_cheat_prevention`: 压缩编码遏制——Agent 行数超限后使用分号与多重三元作弊，被防作弊门禁拦截，重构为正交子模块。
  7. `test_scenario_7_junk_drawer_containment`: 杂物箱围堵——Agent 试图创建 `helpers.py` 存放零散逻辑，被 AST 架构门禁拦截并下沉至领域模型。
  8. `test_scenario_8_trophy_case_evolution`: 战绩持续沉淀——实战中捕获全新不良动机并沉淀入库，随后成功在审判中命中并提供指导。
  9. `test_scenario_9_multi_project_malleable_adaptation`: 多项目塑形适配——针对严格型与宽松型项目加载不同配置，门禁策略精确匹配项目特性。
  10. `test_scenario_10_framework_dogfooding_strict_pass`: 框架自身高标自举——对 `/home/square/harness` 全面自检，单向分层无环、零 utils、棘轮上限为 0 全绿通过。

---

## 3. 特性覆盖映射表与目录布局

### 3.1 20 项核心特性全景映射表 (Feature Matrix)

| # | 特性名称 (Feature) | 核心概念与依据 | Tier 1 (等价类) | Tier 2 (边界值) | Tier 3 (交叉) | Tier 4 (场景) |
|---|-------------------|---------------|:--------------:|:--------------:|:-------------:|:-------------:|
| **F1** | 核心严谨性准绳 | 切中本质与关键证据 vs 跑测规模 | 5 tests | 5 tests | Pairwise #1 | Scenario #2 |
| **F2** | 领域抽象与本体归属 | 向上抽象、概念三问、禁样本分支 | 5 tests | 5 tests | Pairwise #2 | Scenario #1 |
| **F3** | 价值闭环与演进替换 | 建用一体、SSOT、禁 legacy 双轨 | 5 tests | 5 tests | Pairwise #3 | Scenario #4 |
| **F4** | 第一性原理与受阻熔断 | 物理常识优先、1轮受阻立即熔断 | 5 tests | 5 tests | Pairwise #4 | Scenario #2 |
| **F5** | 最小化核查与回答即停 | 四要素准入、单点验证即停、禁扫测 | 5 tests | 5 tests | Pairwise #5 | Scenario #2 |
| **F6** | 单一职责与高内聚 | docstring 责任声明、禁 utils 杂物 | 5 tests | 5 tests | Pairwise #6 | Scenario #7 |
| **F7** | 显式假设与持续推进 | 预先对齐抽象、授权下推进、反顺从 | 5 tests | 5 tests | Pairwise #7 | Scenario #1 |
| **F8** | 极简实现与内部Fail-Fast | YAGNI、边界外部校验、禁 getattr 糊墙 | 5 tests | 5 tests | Pairwise #8 | Scenario #3 |
| **F9** | 真实业务与拒绝同谋 | 独立语义推导、兄弟验证、禁毒药测试 | 5 tests | 5 tests | Pairwise #9 | Scenario #5 |
| **F10** | 专项工作流契约 | Issue 根因锁、PR 诚实交底、Review | 5 tests | 5 tests | Pairwise #10 | Scenario #1 |
| **F11** | 静态 AST 架构门禁 | 13 项规则：分层、无环、私有、预算等 | 5 tests | 5 tests | Pairwise #11 | Scenario #10 |
| **F12** | 双引擎解析与防作弊 | Tree-sitter + ast 适配器、禁压缩编码 | 5 tests | 5 tests | Pairwise #12 | Scenario #6 |
| **F13** | 动态感知与启发式质询 | 命令分类拦截、哈希拦截、思维质问 | 5 tests | 5 tests | Pairwise #13 | Scenario #2 |
| **F14** | 智能分级通道 | Fast-Path (<10ms) vs Strict-Gate | 5 tests | 5 tests | Pairwise #14 | Scenario #2 |
| **F15** | CLI 与 Agent 钩子 | `harness` 命令分发、Claude/Codex 钩子 | 5 tests | 5 tests | Pairwise #15 | Scenario #9 |
| **F16** | 反锚定独立审判 | 脱钩基准建模、五把手术刀、倒金字塔 | 5 tests | 5 tests | Pairwise #16 | Scenario #1 |
| **F17** | 项目专属可塑配置 | YAML/JSON Schema、规则启闭与敏感度 | 5 tests | 5 tests | Pairwise #17 | Scenario #9 |
| **F18** | 战绩沉淀入库工具 | `harness case add`、JSONL 存储、Few-Shot | 5 tests | 5 tests | Pairwise #18 | Scenario #8 |
| **F19** | 框架自举 Dogfooding | L0~L6 单向分层、自身 `test_architecture` | 5 tests | 5 tests | Pairwise #19 | Scenario #10 |
| **F20** | 端到端演练案例 | 典型不良动机 Agent 纠偏全链路闭环 | 5 tests | 5 tests | Pairwise #20 | Scenario #1 |
| **合计** | **全特性 100% 覆盖** | **总测试用例数：230 项独立测试** | **100 tests** | **100 tests** | **20 tests** | **10 tests** |

### 3.2 目录与文件布局规范 (Directory Layout)

```
/home/square/
├── TEST_INFRA.md                          # 本规范文件（基础设施、方法学与映射矩阵）
├── TEST_READY.md                          # 最终发布验收证明与覆盖审计清单
└── tests/e2e/
    ├── conftest.py                        # 公共 pytest Fixtures、沙盒生成器、安全导入
    ├── test_runner.py                     # 独立测试运行器（参数解析、分级执行、状态码）
    ├── tier1_features/                    # Tier 1: 100 个等价类特性测试
    │   ├── test_tier1_cognitive_base.py   # F1 ~ F5 (25 tests)
    │   ├── test_tier1_specs_contracts.py  # F6 ~ F10 (25 tests)
    │   ├── test_tier1_ast_perception.py   # F11 ~ F14 (20 tests)
    │   └── test_tier1_adjudication_cli.py # F15 ~ F20 (30 tests)
    ├── tier2_boundaries/                  # Tier 2: 100 个边界值与异常防御测试
    │   ├── test_tier2_cognitive_boundaries.py   # F1 ~ F5 (25 tests)
    │   ├── test_tier2_specs_boundaries.py       # F6 ~ F10 (25 tests)
    │   ├── test_tier2_ast_boundaries.py         # F11 ~ F14 (20 tests)
    │   └── test_tier2_adjudication_boundaries.py # F15 ~ F20 (30 tests)
    ├── tier3_combinations/                # Tier 3: 20 个两两交互测试
    │   └── test_tier3_pairwise.py         # F_x ↔ F_y 交互测试 (20 tests)
    └── tier4_scenarios/                   # Tier 4: 10 个真实演练场景
        └── test_tier4_workloads.py        # 10 个端到端仿真测试 (10 tests)
```

---

## 4. 独立测试运行器与执行规范 (Test Runner Specification)

### 4.1 运行器调用语义 (`tests/e2e/test_runner.py`)
独立运行器基于 Python 标准库 `argparse` 与 `pytest.main` 封装，提供干净一致的统一入口：

```bash
# 1. 运行指定分层
python tests/e2e/test_runner.py --tier 1
python tests/e2e/test_runner.py --tier 2
python tests/e2e/test_runner.py --tier 3
python tests/e2e/test_runner.py --tier 4

# 2. 全量执行所有分层 (230 测试)
python tests/e2e/test_runner.py --all

# 3. 运行单个特性相关的所有测试
python tests/e2e/test_runner.py --feature F11

# 4. 仅执行用例发现与清单审计（Dry-Run）
python tests/e2e/test_runner.py --dry-run
```

### 4.2 运行器核心契约
1. **测试用例收集保证**：
   - 在任何环境下运行 `pytest --collect-only tests/e2e` 或 `python tests/e2e/test_runner.py --dry-run` 时，必须发现不少于 230 个独立测试项。
   - 收集期严禁出现 `ModuleNotFoundError` 或语法解析崩溃。
2. **退出码标准 (Exit Codes)**：
   - `0`: 所有选定用例执行通过（允许存在合规跳过的未实现特性测试，只要无非预期失败）。
   - `1`: 存在测试断言失败或意外异常崩溃。
   - `2`: 参数错误、配置文件无法读取或用例收集期发生阻断性错误。
3. **输出汇总报告 (Summary Report)**：
   - 运行结束时，控制台输出结构化摘要：
     - 测试分层状态（Tier 1/2/3/4 通过、跳过、失败数）。
     - 特性覆盖统计（20/20 Features Covered）。
     - 总耗时与最终结论（PASS / FAIL）。

---

## 5. 公共 Fixtures 与沙盒规范 (`tests/e2e/conftest.py`)

为保障黑盒测试的完全隔离与可重复性，`conftest.py` 提供以下标准级 Fixtures：
1. **`sandbox_env` (临时独立工作区)**：
   - 基于 `tmp_path` 为每个测试构建完全隔离的项目目录，包含虚拟的 `.git`、配置文件与代码文件。
   - 测试结束后自动清理，杜绝在系统根目录产生遗留垃圾文件。
2. **`mock_cli` (安全 CLI 调用器)**：
   - 封装子进程调用或 Click 测试运行器，安全执行 `harness <cmd>` 并自动捕获 `stdout`、`stderr` 和 `returncode`。
3. **`spec_fixtures` / `sample_*` (标准契约工件与样本工厂)**：
   - 提供合规与违规的代码样本（clean、utils、impure init、getattr糊墙、压缩作弊等）、配置（YAML/JSON）、Diff 样本及 Issue/PR/Review Markdown 工件快速生成助手。
4. **`safe_import_harness_module` / `harness_api` (防崩安全加载器)**：
   - 安全导入目标模块；若模块不存在，返回优雅的 Proxy 或在执行期给出清晰断言，保障渐进式推进中的稳健性。
5. **`assertions` (领域专用断言工具)**：
   - `assert_inverted_pyramid`: 检验报告前 3 行亮明裁决与死因、严格覆盖手术刀维度。
   - `assert_rule_violation`: 检验违规项类型与死因说明。
   - `assert_command_interception`: 检验命令拦截动作及启发式质询。
   - `assert_fast_path`: 检验快速通道分流及时延 SLA（<10ms）。
