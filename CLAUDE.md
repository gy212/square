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
