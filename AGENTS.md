# Square 仓库开发与审查强制准则（AGENTS.md）

本文件是 AI Coding Agent 在本仓库开展需求分析、编码修改、测试验证、提交 PR 与独立审查时的**强制行为准绳**。任何修改必须自持（Dogfooding）遵守本框架的全部架构与认知规范。

## 一、强制规范文档索引

动手前与交付前必须严格遵循以下四份源头契约：

- 认知脚手架与九大不良动机防范：[specs/cognitive_scaffolding.md](specs/cognitive_scaffolding.md)
- Issue 编写与根因锁定契约：[specs/issue_contract.md](specs/issue_contract.md)
- PR 描述与架构破立交底契约：[specs/pr_contract.md](specs/pr_contract.md)
- 独立代码审查与五把手术刀契约：[specs/review_contract.md](specs/review_contract.md)

## 二、十大核心工程铁律

1. **本体归属与禁止样本特判（§1）**：动手前先问“本质属于哪一层、同级兄弟场景有哪些、换新输入能否无需改代码自动生效”。严禁按触发样本写 `if` 硬编码或把个体写成类。
2. **建用一体与破旧立新（§2 / §7）**：新公共抽象必须当场接通所有同级调用方并彻底删除旧路径；严禁保留 `legacy` 双轨妥协，坚持单一事实来源（SSOT）。
3. **第一性原理与一轮熔断（§3）**：优先极简直观的因果方案；第 1 轮受阻或复杂度失控时立即停手止损，交出最小反例探讨替代解。
4. **最小验证与回答即停（§4）**：每次检查前明确“待回答问题 / 最小对象 / 最小检查 / 停止条件”；单点验证得到确定结论即停，严禁无范围全量扫跑、重复自检或无意义文件哈希校验。
5. **高内聚与架构硬预算（§5 / §9）**：
   - `harness/` 遵循 L0–L6 严格单向分层（`foundation -> config/ast -> rules -> perception -> adjudication -> cases -> cli`），且 L1 `ast` 与 `config` 互不依赖，严禁循环导入。
   - 非测试模块 `<= 800` 行（`600` 行预警）、函数 `<= 100` 行；模块顶部第一句话声明唯一职责；严禁 `utils`/`helpers`/`common`/`misc` 杂物箱；`__init__.py` 仅做纯导出。
   - 严禁分号拼接单行多语句、嵌套三元表达式或无语义机械切片。
6. **显式对齐与反对盲从（§6）**：任务含糊先对齐抽象层级与影响范围；获得明确任务授权后一气呵成推进至落地，不碎步索权；发现方案导致架构倒退时用大白话直言指出。
7. **外部校验与内部快速失败（§8）**：仅在外部物理边界（用户输入、文件、CLI/Hook stdin）做防御校验；内部模块间信任类型契约，严禁 `getattr(self, "_...")` 糊墙与空 `except: pass` 静默吞异常。原子文件读写统一经由 `harness.foundation.atomic_io`。
8. **真实闭环与防同谋测试（§10）**：测试预期由业务语义独立推导，严禁编写保护错误特判的毒药测试；触发场景与兄弟场景必须同时验证。
9. **核心严谨性唯一标准（§35–§36）**：严谨性只看“是否切中本质、是否真实跑通、证据是否对位”，不以检查次数、无关全量测试数量或免责话术衡量。
10. **Commit / PR / Review 契约**：Commit 与 PR 标题统一用简体中文动宾短语（`<type>(<scope>): <35字以内结论>`）；PR 正文必须完整包含 `specs/pr_contract.md` 的四大强制小节，严禁全英文 PR、测试数字注水与防御性套话。

<!-- square:start -->
## Square 约束工程准则（Square Constraint Engineering Rules）

Square is active in this repository. Follow these mandatory rules for all changes:

- **Static Architecture Gate（静态架构门禁）**: Run `square check .` (or `python3 -m harness.cli.entrypoint check .`) to verify unidirectional layering, no circular imports, module `<= 800` lines, function `<= 100` lines, module docstrings, and pure `__init__.py` exports.
- **Root-Cause Fixes（源头根治与破旧立新）**: Fix issues at the root cause; never add symptom-masking fallbacks, sample-specific hardcoded branches, or legacy dual-track compatibility shims.
- **No Junk Drawers（禁止杂物箱）**: Do not create `utils`, `helpers`, `common`, or `misc` modules; keep logic inside domain-specific modules.
- **Fail-Fast Contracts（内部快速失败）**: Never use defensive `getattr(self, "_...")` walling or silent exception swallowing (`except: pass`).
- **Targeted Tests（最小单点验证）**: Run targeted tests on minimal affected files (e.g. `pytest tests/unit/test_target.py -q`) instead of blind full-repo `pytest` sweeps or purposeless hash checks (`md5sum`/`sha256sum`).
- **PR / Issue / Review 契约（强制简体中文与破立交底）**:
  - Commit/PR 标题必须使用 `<type>(<scope>): <简体中文简洁动宾短语>`（35 字以内），严禁全英文撰写 PR。
  - PR 正文必须完整包含四大强制小节：`## 核心摘要`、`## 1. 架构破立交底表`（源头根治位置 / 已接通的同级场景 / 已删除的旧路径 / 保留差异或未覆盖项）、`## 2. 核心业务结果前后对比`（触发场景与兄弟场景改前 vs 改后）、`## 3. 验证命令与测试变更说明`；严禁罗列测试通过数充门面或堆砌防御性免责套话。
  - Issue 与代码审查（`square review`）须坚持源头根治、同级兄弟场景全量接通及反锚定独立建模。
<!-- square:end -->
