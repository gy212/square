# Square

面向 AI 编程 Agent 的代码与行为约束框架，用于静态架构检查、动态命令拦截、独立代码评审和反模式案例沉淀。

## 核心能力

- **静态架构检查 (`check`)**：基于 Python AST 与词法解析检查单向分层（L0–L6）、循环依赖、模块与函数行数预算、反作弊压缩写法、纯导出 `__init__.py`、防御性 `getattr` 滥用及棘轮基线。
- **动态命令感知与拦截 (`intercept`)**：对运行期命令做分级路由（快速放行或严格门禁），识别无意义重复自检或全量扫跑等低效行为并给出启发式追问。
- **独立代码审查 (`review`)**：基于反事实基线建模与五项核心评估维度对任务说明和代码改动做无锚定评审，输出先结论后细节的评审报告。
- **反模式案例库 (`case`)**：将典型坏动机或坏代码片断沉淀到持久化 JSONL 案例库，支持按动机类型或关键词检索复用。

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
│   └── cli/            # L6：CLI 入口分发与 Agent 生命周期钩子
├── specs/              # 认知约束与 Issue/PR/Review 契约模板
├── tests/              # 单元测试、自举架构测试与 E2E 测试套件
├── PROJECT.md          # 项目架构与模块边界说明
└── pytest.ini          # pytest 配置
```

## 快速开始

在项目根目录下可直接通过模块入口调用 CLI：

```bash
# 1. 对目标目录执行静态架构检查
python3 -m harness.cli.entrypoint check .

# 2. 检测一条待执行命令是否需要拦截或提醒
python3 -m harness.cli.entrypoint intercept "pytest"

# 3. 根据任务描述与 Git Diff 生成独立评审报告
python3 -m harness.cli.entrypoint review --task-spec "<任务描述或文件路径>" --diff "<diff文本或文件路径>"

# 4. 录入与查看反模式案例
python3 -m harness.cli.entrypoint case add \
  --id case-001 \
  --motivation wall_plastering \
  --title "滥用 getattr 掩盖属性缺失" \
  --snippet "getattr(self, '_state', None)" \
  --guidance "内部状态应直接访问并 fail-fast"

python3 -m harness.cli.entrypoint case list
```

运行测试套件：

```bash
pytest
```
