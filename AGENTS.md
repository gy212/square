# Square 仓库开发与审查强制准则（AGENTS.md）

本文件是 Square 仓库的单一事实来源（SSOT），所有变更须自持（Dogfooding）遵守以下规范索引、本仓专属架构约束与下方托管门禁准则。

## 一、规范文档索引

- **强制必读契约**（开展任何需求分析、沟通、编码或写测前，必须先完整读取并常驻遵循）：
  - 工程与测试核心契约：[specs/engineering_contract.md](specs/engineering_contract.md)
  - AI Agent 日常沟通契约：[specs/communication_contract.md](specs/communication_contract.md)
- **可插拔技术栈样例包**（排查 Python / CLI / AST 静态分析边界时查阅）：
  - Python / CLI / 静态分析边界样例包：[specs/packs/python_cli.md](specs/packs/python_cli.md)
- **按需必读契约**（日常编码与问答严禁预读；执行 Issue、PR、Review 等操作前**必须先完整读取对应契约，未读严禁执行对应操作**）：
  - Issue 编写与分诊：[specs/issue_contract.md](specs/issue_contract.md)
  - PR 描述与变更验证：[specs/pr_contract.md](specs/pr_contract.md)
  - 独立代码审查（初审/复审、五项准入标尺与五维手术刀）：[specs/review_contract.md](specs/review_contract.md)

## 二、本仓专属架构约束

- **L0–L6 单向分层**：`harness/` 严格遵循 `L0 foundation -> L1 config/ast -> L2 rules -> L3 perception -> L4 adjudication -> L5 cases -> L6 cli`，严禁逆向依赖与循环导入；且 L1 中 `harness.config` 与 `harness.ast` 须保持双向隔离，互不依赖。
- **底层原语单入口**：原子文件替换统一经由 `harness/foundation/atomic_io.py`（`atomic_io_allowed_paths` 唯一白名单）；`subprocess` 调用仅允许出现在 `harness/cli/` 与 `tests/`（对应 `.harness.json` 的 `subprocess_allowed_paths`）。

<!-- square:start -->
## Square 约束工程门禁入口

本仓库已启用 Square 约束工程门禁，完整工程与测试准则以 [specs/engineering_contract.md](specs/engineering_contract.md) 与 [specs/communication_contract.md](specs/communication_contract.md) 为准，此处不重复复述：

- **提交前门禁**：改动后运行 `square check .`（或 `python3 -m harness.cli.entrypoint check .`）校验静态架构与测试卫生红线。
- **`R-WORKFLOW` 标题与类型公共约定**：Commit / Issue / PR 标题统一为 `<type>(<scope>): <简体中文描述>`（分阶段 PR 附 `(#<Issue编号>, k/N)`），冒号后中文描述正文 `<= 35` 字（不含前缀与分阶段后缀）；Commit / PR 的 `<type>` 限 7 类：`feat` / `fix` / `refactor` / `perf` / `docs` / `test` / `chore`（Issue 用 `bug` 替代 `fix`）。执行 Issue / PR / Review 操作前须先完整读取对应按需契约。
<!-- square:end -->
