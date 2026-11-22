# Square 仓库开发与审查强制准则（AGENTS.md）

本文件是 Square 仓库的单一事实来源（SSOT），所有变更须自持（Dogfooding）遵守以下规范索引、本仓专属架构约束与下方托管门禁准则。

## 一、规范文档索引

- **强制必读契约**（开展任何需求分析、沟通、编码或写测前，必须先完整读取并常驻遵循）：
  - 工程与测试核心契约：[specs/engineering_contract.md](specs/engineering_contract.md)
  - 人机协作与沟通契约：[specs/communication_contract.md](specs/communication_contract.md)
- **可插拔技术栈样例包**（排查 Python / CLI / AST 静态分析边界时查阅）：
  - Python / CLI / 静态分析边界样例包：[specs/packs/python_cli.md](specs/packs/python_cli.md)
- **按需必读契约**（日常编码与问答严禁预读；执行 Issue、PR、Review 等操作前**必须先完整读取对应契约，未读严禁执行对应操作**）：
  - Issue 编写与分诊：[specs/issue_contract.md](specs/issue_contract.md)
  - PR 描述与变更验证：[specs/pr_contract.md](specs/pr_contract.md)
  - 独立代码审查与五维手术刀：[specs/review_contract.md](specs/review_contract.md)

## 二、本仓专属架构约束

- **L0–L6 单向分层**：`harness/` 严格遵循 `L0 foundation -> L1 config/ast -> L2 rules -> L3 perception -> L4 adjudication -> L5 cases -> L6 cli`，严禁逆向依赖与循环导入；且 L1 中 `harness.config` 与 `harness.ast` 须保持双向隔离，互不依赖。
- **底层原语单入口**：原子文件读写统一经由 `harness/foundation/atomic_io.py`（`atomic_io_allowed_paths` 唯一白名单）；`subprocess` 调用仅允许出现在 `harness/cli/` 与 `tests/`（对应 `.harness.json` 的 `subprocess_allowed_paths`）。

<!-- square:start -->
## Square 约束工程准则

本仓库已启用 Square 约束工程门禁，所有代码与文档变更须遵守以下核心准则：

- **`R-COHESION` 静态架构门禁与高内聚**：运行 `square check .`（或 `python3 -m harness.cli.entrypoint check .`）校验单向分层、零循环依赖、非测试模块 `<= 800` 行（`600` 行预警）、函数 `<= 100` 行、模块顶部非空职责说明、纯导出 `__init__.py`、禁跨模块访问 `_` 私有符号；严禁创建 `utils`/`helpers`/`common`/`misc` 杂物箱，严禁分号拼接、嵌套三元或 `part2`/`_impl` 机械切片。
- **`R-ONTOLOGY` / `R-SSOT` 根因修复与破旧立新**：按本体归属定位公共抽象层并覆盖同级场景，严禁按触发样本写 `if` 硬编码或症状兜底；新方案须当场接通同级调用方并清理旧路径，严禁保留无故双轨或 `legacy` 兼容层（跨仓公共契约或已登记跟踪 Issue 的分阶段交付除外）。
- **`R-FIRST-PRINCIPLES` 第一性原理与受阻熔断**：优先最简直观的因果方案；仅当核心架构假设被证伪或修补导致复杂度失控时停手熔断，交出最小反例与替代方案，常规边界报错自行修复。
- **`R-FAIL-FAST` 外边界校验与内部快速失败**：仅在外部物理边界（用户输入、文件、CLI/Hook stdin）做校验；内部模块间信任契约，严禁 `getattr(self, "_...")` 防御糊墙或 `except: pass` 静默吞异常（非核心旁路须在显式边界捕获并记录原因后降级）。
- **`R-MIN-VERIFY` 最小单点验证与回答即停**：每次验证前明确待回答问题与最小检查对象，定向跑最小受影响测试（如 `pytest tests/unit/test_target.py -q`），得到确定结论即停；共享基座改动须补跑直接下游回归，严禁盲目全仓扫跑或无意义 `md5sum`/`sha256sum` 校验。
- **`R-TEST` 测试红线与等价类覆盖**：写测求全、跑测求准——覆盖触发/同级/负向等价类、真实外部边界与创建→更新→删除→重入生命周期（外部不可控副作用允许最小 Fake/Stub 隔离）；严禁配额凑数、永真/空壳断言、跨模块导入生产 `_` 私有符号、直读文档做字面断言或按轮次乱建测试脚本。
- **`R-ALIGNMENT` / `R-COMM` 清晰对齐与直白沟通**：需求含糊或架构受阻先对齐，获得明确授权后连续推进至落地不碎步索权；沟通直给结论、用通顺短句与因果连接词、禁生造黑话与价值高帽或谄媚套话；未知边界须明示“已确认事实 + 缺失输入或失效条件”；发现方案倒退时直指后果与替代做法，受阻时先用人话讲清卡点（有分叉给利弊与推荐，纯缺权限/配置直说缺项）。
- **`R-WORKFLOW` Commit / Issue / PR / Review 底线**：
  - 标题统一为 `<type>(<scope>): <简体中文描述>`（分阶段 PR 附 `(#<Issue编号>, k/N)`），冒号后中文描述正文 `<= 35` 字（不含前缀与分阶段后缀）；Commit / PR 的 `<type>` 限 7 类：`feat` / `fix` / `refactor` / `perf` / `docs` / `test` / `chore`（Issue 用 `bug` 替代 `fix`）。
  - Issue 与 PR 按变更规模轻重分级（纯文档/配置/测试用轻量版，业务或接口改动用完整根因与对照版）；区分未完成 `Draft` 与阶段闭环交付 `(#N, k/N)`，未覆盖项须绑定后续跟踪 Issue；严禁全英文撰写或堆砌测试数字与免责套话。
  - 代码审查（`square review`）坚持独立基线建模、同级场景覆核与逐变更风险单元代码级证伪。
<!-- square:end -->
