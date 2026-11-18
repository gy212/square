# Square

面向 AI 编程 Agent 的代码与行为约束框架（零必需外部依赖，要求 Python >= 3.10），用于静态架构检查、动态命令拦截、独立代码评审和反模式案例沉淀。

## 核心能力

- **一键初始化与生命周期钩子 (`init` / `hook`)**：一条命令把规则配置、Agent 指令和命令拦截钩子接入现有仓库，在 Agent 执行终端命令前自动拦截低效或风险操作。
- **静态架构检查 (`check`)**：基于 Python AST 与词法解析检查单向分层（L0–L6）、循环依赖、模块与函数行数预算、反作弊压缩写法、纯导出 `__init__.py`、防御性 `getattr` 滥用及棘轮基线。
- **动态命令感知与拦截 (`intercept`)**：对运行期命令做分级路由（快速放行或严格门禁），识别无意义重复自检、无范围全量扫跑或哈希校验等低效行为并给出启发式追问。
- **独立代码审查 (`review`)**：基于反事实基线建模与五项核心评估维度对任务说明和代码改动做无锚定评审，输出先结论后细节的评审报告。
- **反模式案例库 (`case`)**：将典型坏动机或坏代码片断沉淀到持久化 JSONL 案例库，支持按动机类型或关键词检索复用。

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

该命令支持幂等重复执行（可指定目录 `square init <目录>`，传入 `--force` 强制重写托管配置，传入 `--json` 输出 JSON 摘要），会自动配置以下 6 项内容：

1. **`.harness.json`**：生成规则配置，`project_name` 默认取目录名；在 Square 自身仓库默认写入 `L0–L6` 层序，在外部项目默认留空 `allowed_layers: []`（不猜包顺序，可用 `square init --layers low,high` 显式指定从低层到高层的包依赖顺序，支持循环依赖与逆向分层拦截）。
2. **`AGENTS.md`**：创建或保留原有内容，仅在 `<!-- square:start --> ... <!-- square:end -->` 标记区块内写入给 Agent 的架构检查、根因修复、精准测试和清晰沟通指引。
3. **`CLAUDE.md`**：同上，以标记区块方式为 Claude Code 注入约束指引，不破坏你原有的文档内容。
4. **`.agents/hooks.json`**：合并写入 Antigravity 的 `PreToolUse` 钩子（匹配 `run_command`），绑定安装环境的 Python 解释器绝对路径执行 `hook --agent antigravity`，保留其他无关钩子配置。
5. **`.claude/settings.json`**：合并写入 Claude Code 的 `PreToolUse` 钩子（匹配 `Bash`），绑定安装环境的 Python 解释器绝对路径执行 `hook --agent claude`，保留已有设置与钩子。
6. **`.git/hooks/pre-commit`**：若目录内存在 `.git/`，生成可执行权限的提交前钩子，使用安装环境的 Python 解释器执行 `check .`（不覆盖非 Square 管理的既有钩子，除非传入 `--force`）。

### 3. `square hook` 工作机制

接入 `.agents/hooks.json` 或 `.claude/settings.json` 后，Agent 每次准备运行终端命令前，宿主工具会通过标准输入（`stdin`）把工具调用事件 JSON 传给 `square hook`：

1. **自动识别客户端**：默认 `--agent auto` 根据输入结构自动识别 Antigravity（含 `toolCall`）、Claude Code（含 `tool_input` 或 `hook_event_name`）或 Codex（也支持显式指定 `--agent` 与 `--config`），并支持从 `cwd` / `workspacePaths` 向上查找 `.git` 边界内的 `.harness.json`。
2. **分级路由与命令拦截**：提取命令文本后依次经过 `TieredRouter` 与 `CommandInterceptor` 评估（带会话标识时支持跨进程重复自检拦截）：
   - **快速放行 / 安全命令**：输出放行 JSON（Antigravity 返回 `{"decision": "allow"}`，Claude Code 返回 `{}` 交由宿主自行决定权限，Codex 返回 `{"allow": true, "action": "proceed"}`）。
   - **命中低效或风险模式**（如无范围全量跑 `pytest`、无意义哈希校验、重复自检）：输出拦截 JSON 并附带启发式追问 `reason`（Antigravity 返回 `{"decision": "deny", "reason": "..."}`，Claude Code 返回 `{"decision": "block", "reason": "..."}`，Codex 返回包含 `decision: "block"` 与 `hookSpecificOutput` 的拦截响应）。
3. **安全降级**：遇到空输入或异常 `stdin` 时安全放行并以状态码 `0` 退出，避免阻断宿主工具链。

## 目录结构

```text
square/
├── harness/
│   ├── foundation/     # L0：基础类型、异常体系与原子读写
│   ├── config/         # L0/L1：配置模型、YAML/JSON 加载与校验
│   ├── ast/            # L1：标准 ast 与 Tree-sitter 双引擎解析适配
│   ├── rules/          # L2：静态架构规则引擎、反作弊规则与棘轮基线
│   ├── perception/     # L3：命令分类、启发式追问与分级路由
│   ├── adjudication/   # L4：反事实基线建模、五维评估与报告格式化
│   ├── cases/          # L5：反模式案例模型与 JSONL 持久化存储
│   └── cli/            # L6：CLI 入口分发、项目初始化与 Agent 生命周期钩子
├── specs/              # 认知脚手架与 Issue/PR/Review/Test/Communication 契约规范
├── tests/              # 单元测试、自举架构测试与 E2E 测试套件
├── pyproject.toml      # PEP 621 打包配置与 square / harness 命令入口
├── install.sh          # 一键安装与可选初始化脚本
├── PROJECT.md          # 项目架构与模块边界说明
└── pytest.ini          # pytest 配置
```

## 快速开始

安装后可直接使用 `square`（或 `harness`，在仓库内也可通过 `python3 -m harness.cli.entrypoint` 调用）：

```bash
# 1. 一键初始化当前项目（或指定目录）
square init

# 2. 对目标目录执行静态架构检查
square check .

# 3. 检测一条待执行命令是否需要拦截或提醒
square intercept "pytest"

# 4. 模拟通过 stdin 调用生命周期钩子
echo '{"tool_input": {"command": "pytest"}}' | square hook --agent claude

# 5. 根据任务描述与 Git Diff 生成独立评审报告
square review --task-spec "<任务描述或文件路径>" --diff "<diff文本或文件路径>"

# 6. 录入与查看反模式案例
square case add \
  --id case-001 \
  --motivation wall_plastering \
  --title "滥用 getattr 掩盖属性缺失" \
  --snippet "getattr(self, '_state', None)" \
  --guidance "内部状态应直接访问并 fail-fast"

square case list
```

运行测试套件：

```bash
pytest
```
