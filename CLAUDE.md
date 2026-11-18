# Square 仓库 Claude Code 协作引导

本仓库完整工程铁律与六份源头契约的分级读取规范以 [AGENTS.md](AGENTS.md) 为单一事实来源：

- **常驻遵循契约**（需求分析、日常沟通、编码修改与测试验证时遵循）：[specs/cognitive_scaffolding.md](specs/cognitive_scaffolding.md)、[specs/test_contract.md](specs/test_contract.md)、[specs/communication_contract.md](specs/communication_contract.md)
- **按需读取契约**（**仅在进入对应环节时按需读取，日常编码与问答严禁预读**）：[specs/issue_contract.md](specs/issue_contract.md)（Issue 编写/分析）、[specs/pr_contract.md](specs/pr_contract.md)（PR 描述编写/更新）、[specs/review_contract.md](specs/review_contract.md)（独立代码审查）

<!-- square:start -->
## Square 约束工程准则（Square Constraint Engineering Rules）

Square is active in this repository. Follow these mandatory rules for all changes:

- **Static Architecture Gate（静态架构门禁）**: Run `square check .` (or `python3 -m harness.cli.entrypoint check .`) to verify unidirectional layering, no circular imports, module `<= 800` lines, function `<= 100` lines, module docstrings, and pure `__init__.py` exports.
- **Root-Cause Fixes（源头根治与破旧立新）**: Fix issues at the root cause; never add symptom-masking fallbacks, sample-specific hardcoded branches, or legacy dual-track compatibility shims.
- **No Junk Drawers（禁止杂物箱）**: Do not create `utils`, `helpers`, `common`, or `misc` modules; keep logic inside domain-specific modules.
- **Fail-Fast Contracts（内部快速失败）**: Never use defensive `getattr(self, "_...")` walling or silent exception swallowing (`except: pass`).
- **Targeted Tests（最小单点验证）**: Run targeted tests on minimal affected files (e.g. `pytest tests/unit/test_target.py -q`) instead of blind full-repo `pytest` sweeps or purposeless hash checks (`md5sum`/`sha256sum`).
- **Test Contract（软件测试与等价类契约）**: 编写测试须覆盖触发/同级/负向等价类、真实边界与创建→更新→删除→重入四态闭环；严禁条数配额凑数、永真/空壳断言、跨模块导入生产 `_` 私有符号、直读文档做字面断言或按轮次乱建测试脚本；终端仅定向跑最小受影响测试文件。
- **PR / Issue / Review 契约（强制简体中文与规范结构）**:
  - Commit/PR 标题必须使用 `<type>(<scope>): <简体中文简明动宾短语>`（35 字以内），严禁全英文撰写 PR。
  - PR 正文必须完整包含四大强制章节：`## 摘要`、`## 1. 架构变更与清理`（根因修改位置 / 同级场景覆盖 / 已移除旧路径 / 未覆盖项与保留分支）、`## 2. 变更前后行为对照`（触发场景、同级场景与边界场景变更前 vs 变更后）、`## 3. 测试与验证说明`（含变更测试断言说明）；严禁堆砌测试计数与免责套话。
  - Issue 与代码审查（`square review`）须坚持源头根治、同级场景全量覆盖、反锚定独立建模与逐函数代码级证伪。
- **Communication Contract（人机协作与日常沟通契约）**: 公认术语直用，无共识逻辑拆为动宾短句并保留因果连接词，严禁生造复合黑话；对齐与排障阶段先给核心结论、每次聚焦一件事（最多追问 1 个关键问题），执行或补充阶段一次给足步骤与依据；用“已确认事实 + 具体缺失输入或失效条件”替代空泛免责套话（“不是 A 而是 B”仅用于纠正真实误区）；全文禁贴价值高帽、禁元谄媚与卑微检讨戏，有坑直指后果与改法；受阻提问先用人话讲清卡点，存在分叉时给出可行备选利弊与默认推荐，纯缺权限或配置时直说缺项与卡点。
<!-- square:end -->
