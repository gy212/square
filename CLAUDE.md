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
<!-- square:end -->
