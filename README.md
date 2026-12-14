# Square

面向 AI 编程 Agent 的代码与行为约束框架（零必需外部依赖，要求 Python >= 3.10），用于静态架构检查、动态命令拦截、独立代码评审和反模式案例沉淀。

## 核心能力

- **一键初始化与生命周期钩子 (`init` / `hook`)**：一条命令把规则配置、Agent 指令和命令拦截钩子接入现有仓库，在 Agent 执行终端命令前自动拦截低效或风险操作。
- **静态架构检查 (`check`)**：基于 Python AST 与词法解析执行 13 条静态规则（单向分层 L0–L6 含 L1 `config`/`ast` 双向隔离、循环依赖、生产侧跨模块私有符号拦截、原子 IO 与子进程单一入口 `PrimitivesRule`、模块与函数行数预算、反作弊压缩写法、纯导出 `__init__.py`、非空模块首句 docstring 声明、内部 Fail-Fast 与测试契约规则 `TestContractRule`）及存量迁移棘轮（`RatchetEngine`）。
- **动态命令感知与拦截 (`intercept`)**：对运行期命令做分级路由（快速放行或严格门禁），识别无意义重复自检、无范围全量扫跑或哈希校验等低效行为并给出启发式追问。
- **独立代码审查 (`review`)**：基于反锚定独立建模与五维手术刀对任务说明和代码改动做客观评审，支持 `--emit-prompt` 离线导出统一审查提示包、`--draft` 预审模式或按需启用 LLM 语义审查，输出先结论后细节的评审报告。
- **契约文档校验 (`contract-check`)**：校验 Issue、PR 与 Review 契约 Markdown 文档（`--type issue|pr|review`）的标题、必填章节与字段、残留占位符、HTML 注释、`file://` 本地链接、轻量版客观 Diff 路径准入（`--diff` / `--changed-file`）及 Draft 状态一致性（`--draft`）。
- **反模式案例库 (`case`)**：将典型不良动机或坏代码片段沉淀到持久化 JSONL 案例库，支持按动机类型或关键词检索复用。

## 一键安装与项目接入

### 1. 安装 CLI（`square` / `harness`）

核心框架没有任何必需第三方依赖，安装后即可在任意目录使用 `square`（或等价别名 `harness`）：

```bash
# 方式 A：直接从 GitHub 一键安装
pip install git+https://github.com/gy212/square.git

# 方式 B：使用一键安装脚本（自动判断本地仓库或远程拉取，兼容 PEP 668 环境）
curl -fsSL https://raw.githubusercontent.com/gy212/square/main/install.sh | bash

# 方式 C：本地克隆仓库后安装
pip install -e .
# 或运行本地脚本（加 --init 可在安装后直接初始化当前目录）
./install.sh
```

> 如需可选扩展，可按需安装：`pip install ".[yaml]"`（YAML 配置）、`pip install ".[treesitter]"`（Tree-sitter 解析）或 `pip install ".[dev]"`（测试套件）。

### 2. 一键接入已有项目 (`square init`)

在需要接入约束的已有项目根目录下执行：

```bash
square init
```

该命令支持幂等重复执行（可指定目录 `square init <目录>`，支持 `--force` 强制重写托管配置、`--layers low,high` 显式声明分层、`--baseline` 生成初始棘轮基线、`--python-bin <路径>` 绑定指定 Python 解释器、`--json` 输出 JSON 摘要），会自动配置以下 6 项内容：

1. **`.harness.json`**：生成规则配置，`project_name` 默认取目录名；在 Square 自身仓库默认写入 `L0–L6` 层序、`atomic_io_allowed_paths`、`subprocess_allowed_paths` 与 `ratchet_ceiling: 0`；在外部项目默认留空 `allowed_layers: []`（不猜包顺序，可用 `square init --layers low,high` 显式指定从低层到高层的依赖顺序）。
2. **`AGENTS.md`**：创建或保留原有内容，仅在 `<!-- square:start --> ... <!-- square:end -->` 标记区块内写入给 Agent 的统一简体中文约束指引。
3. **`CLAUDE.md`**：在 `<!-- square:start --> ... <!-- square:end -->` 标记区块内写入指向 `AGENTS.md` 的极简托管指针（以 `AGENTS.md` 为唯一事实来源，避免多份规范复制漂移），保留原有非托管内容。
4. **`.agents/hooks.json`**：合并写入 Antigravity 的 `PreToolUse` 钩子（匹配 `run_command`），默认按可移植模式生成 `square hook --agent antigravity`（仅当显式传入 `--python-bin` 时绑定指定解释器路径），保留其他无关钩子配置。
5. **`.claude/settings.json`**：合并写入 Claude Code 的 `PreToolUse` 钩子（匹配 `Bash`），默认按可移植模式生成 `square hook --agent claude`（仅当显式传入 `--python-bin` 时绑定指定解释器路径），保留已有设置与钩子。
6. **`.git/hooks/pre-commit`**：若目录内存在 `.git/`（且未配置自定义 `core.hooksPath`），生成可执行权限的提交前钩子，使用当前或 `--python-bin` 指定的 Python 解释器执行 `check .`（不覆盖非 Square 管理的既有钩子，除非传入 `--force`）。

### 3. `square hook` 工作机制

接入 `.agents/hooks.json` 或 `.claude/settings.json` 后，Agent 每次准备运行终端命令前，宿主工具会通过标准输入（`stdin`）把工具调用事件 JSON 传给 `square hook`：

1. **自动识别客户端**：默认 `--agent auto` 根据输入结构自动识别 Antigravity（含 `toolCall`）、Claude Code（含 `tool_input` 或 `hook_event_name`）或 Codex（也支持显式指定 `--agent` 与 `--config`），并支持从 `cwd` / `workspacePaths` 向上查找 `.git` 边界内的 `.harness.json`。
2. **分级路由与命令拦截**：提取命令文本后依次经过 `TieredRouter` 与 `CommandInterceptor` 评估（带会话标识时支持跨进程重复自检拦截）：
   - **快速放行 / 安全命令**：输出放行 JSON（Antigravity 返回 `{"decision": "ask"}` 将权限确认交还宿主，避免越权跳过弹窗；Claude Code 返回 `{}` 交由宿主自行决定权限；Codex 返回 `{"allow": true, "action": "proceed"}`）。
   - **命中低效或风险模式**（如无范围全量跑 `pytest`、无意义哈希校验、重复自检）：输出拦截 JSON 并附带启发式追问原因（Antigravity 返回 `{"decision": "deny", "reason": "..."}`；Claude Code 返回 `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "..."}}`；Codex 返回含 `action: "block"|"intercept"`、`decision: "block"` 与 `hookSpecificOutput` 的拦截响应）。
3. **安全降级**：遇到空输入或异常 `stdin` 时安全放行并以状态码 `0` 退出，避免阻断宿主工具链。

## 目录结构

```text
square/
├── harness/
│   ├── foundation/     # L0：基础类型、异常体系、原子读写与 Markdown 词法扫描
│   ├── config/         # L1：配置模型、YAML/JSON 加载与校验（与 ast 双向隔离）
│   ├── ast/            # L1：标准 ast 与 Tree-sitter 双引擎解析适配（与 config 双向隔离）
│   ├── rules/          # L2：13 条静态架构与测试契约规则引擎、原语单一入口与棘轮基线
│   ├── perception/     # L3：命令分类、启发式追问与分级路由
│   ├── adjudication/   # L4：反锚定基线建模、五维手术刀评估、契约校验、提示包导出与报告格式化
│   ├── cases/          # L5：反模式案例模型与 JSONL 持久化存储
│   └── cli/            # L6：CLI 入口分发、契约校验执行、项目初始化与 Agent 生命周期钩子
├── specs/              # 源头工程契约（2 常驻 + 1 技术栈样例包 + 3 按需）
│   ├── engineering_contract.md   # 常驻：通用工程与测试契约内核 + 三层防线边界速览
│   ├── communication_contract.md # 常驻：AI Agent 日常平视沟通契约
│   ├── packs/
│   │   └── python_cli.md         # 可插拔技术栈样例包：Python/CLI/AST 边界样例 SSOT
│   ├── issue_contract.md         # 按需：Issue 根因界定与分级上报契约
│   ├── pr_contract.md            # 按需：PR 分级变更说明与实证契约
│   └── review_contract.md        # 按需：初审/复审分治、五项准入标尺与五维手术刀审查契约
├── tests/              # 单元测试、自举架构测试与 E2E 测试套件
├── pyproject.toml      # PEP 621 打包配置与 square / harness 命令入口
├── install.sh          # 一键安装与可选初始化脚本
├── PROJECT.md          # 项目架构、接口契约与规范治理说明
└── pytest.ini          # pytest 配置
```

## 快速开始

安装后可直接使用 `square`（或 `harness`，在仓库内也可通过 `python3 -m harness.cli.entrypoint` 调用）：

```bash
# 1. 一键初始化当前项目（或指定目录）
square init

# 2. 对目标目录执行静态架构检查（存量项目可先用 square baseline 生成棘轮基线）
square check .

# 3. 检测一条待执行命令是否需要拦截或提醒
square intercept "pytest"

# 4. 模拟通过 stdin 调用生命周期钩子
echo '{"tool_input": {"command": "pytest"}}' | square hook --agent claude

# 5. 根据任务描述与 Git Diff 生成独立评审报告
square review --task-spec "<任务描述或文件路径>" --diff "<diff文本或文件路径>"

# 6. 离线导出统一审查提示包（不调用外部 LLM API，供独立审查会话执行）
square review --task-spec "<任务描述或文件路径>" --diff "<diff文本或文件路径>" --emit-prompt

# 7. 录入与查看反模式案例
square case add \
  --id case-001 \
  --motivation wall_plastering \
  --title "滥用 getattr 掩盖属性缺失" \
  --snippet "getattr(self, '_state', None)" \
  --guidance "内部状态应直接访问并 fail-fast"

square case list

# 8. 校验 Issue / PR / Review 契约文档（支持 --type issue|pr|review，PR 支持 --draft / --diff / --changed-file）
#    注：合规 Issue/PR 正文禁止重复 # H1，须通过 --title 传入标题
square contract-check --type pr "pr.md" --title "feat(cli): 简明中文描述" --changed-file README.md
cat "pr.md" | square contract-check --type pr - --title "feat(cli): 简明中文描述"
square contract-check --type pr "pr.md" --title "feat(cli): 简明中文描述" --draft --diff "changes.diff"
square contract-check --type review "review.md"
```

运行测试（日常开发优先定向运行受影响的最小测试集）：

```bash
pytest tests/unit/test_rules.py -q
```
