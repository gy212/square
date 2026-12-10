"""Idempotent project bootstrapper for Square constraint engineering integration."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
import os
from pathlib import Path
import shlex
import sys
from typing import Any

from harness.config.loader import load_config
from harness.config.schema import CaseConfig, GateConfig, ReviewConfig, RuleConfig
from harness.foundation.atomic_io import atomic_read_json, atomic_read_text, atomic_write_json, atomic_write_text
from harness.foundation.exceptions import ArchitectureViolationError, ConfigurationError
from harness.foundation.markdown_scan import scan_markdown_document, strip_inline_code_spans
from harness.rules.engine import RuleEngine, build_project_context
from harness.rules.ratchet import build_baseline, load_baseline, save_baseline

EXCLUDED_PACKAGE_DIRS: frozenset[str] = frozenset({
    "tests", "test", "testing", "docs", ".git", ".venv", "venv", "env", ".env",
    ".agents", ".claude", "__pycache__", "node_modules", "dist", "build",
    ".tox", ".nox", ".eggs", "site-packages", ".pytest_cache", ".mypy_cache", ".ruff_cache",
})

SQUARE_MARKER_START = "<!-- square:start -->"
SQUARE_MARKER_END = "<!-- square:end -->"
PRE_COMMIT_TAG = "# square-managed"
_WORKFLOW_TITLE_RULE = (
    "标题统一为 `<type>(<scope>): <简体中文描述>`（分阶段 PR 附 `(#<Issue编号>, k/N)`），"
    "冒号后中文描述正文 `<= 35` 字（不含前缀与分阶段后缀）；Commit / PR 的 `<type>` 限 7 类："
    "`feat` / `fix` / `refactor` / `perf` / `docs` / `test` / `chore`（Issue 用 `bug` 替代 `fix`）。"
)


def build_hook_command(subcommand_args: str, *, portable: bool = True, python_bin: str | None = None) -> str:
    """Build a hook command string using portable square CLI or explicit python interpreter."""
    if python_bin is not None:
        stripped = python_bin.strip()
        if not stripped:
            raise ConfigurationError("python_bin cannot be empty", key="python_bin")
        has_sep = os.sep in stripped or "/" in stripped or (os.altsep is not None and os.altsep in stripped)
        resolved_bin = os.path.abspath(stripped) if has_sep else stripped
        return f"{shlex.quote(resolved_bin)} -m harness.cli.entrypoint {subcommand_args}"
    if portable:
        return f"square {subcommand_args}"
    return f"{shlex.quote(os.path.abspath(sys.executable))} -m harness.cli.entrypoint {subcommand_args}"


def _scan_packages_in_dir(scan_root: Path) -> list[str]:
    """Return sorted direct child directory names containing __init__.py."""
    found: list[str] = []
    for entry in sorted(scan_root.iterdir(), key=lambda p: p.name):
        if not entry.is_dir():
            continue
        if entry.name.startswith(".") or entry.name in EXCLUDED_PACKAGE_DIRS or entry.name.endswith(".egg-info"):
            continue
        if (entry / "__init__.py").is_file():
            found.append(entry.name)
    return found


def detect_top_level_packages(target_dir: Path) -> list[str]:
    """Detect top-level Python packages in target_dir and src/ layouts."""
    packages = set(_scan_packages_in_dir(target_dir))
    src_dir = target_dir / "src"
    if src_dir.is_dir() and not (src_dir / "__init__.py").is_file():
        packages.update(_scan_packages_in_dir(src_dir))
    return sorted(packages)


def _dataclass_to_json_dict(obj: Any) -> dict[str, Any]:
    """Convert a config dataclass into a JSON-serializable dict with lists for tuples."""
    out: dict[str, Any] = {}
    for key, val in asdict(obj).items():
        if isinstance(val, tuple):
            out[key] = [item.value if hasattr(item, "value") else item for item in val]
        else:
            out[key] = val
    return out


def _build_default_harness_payload(project_name: str, allowed_layers: list[str], *, is_square_repo: bool = False) -> dict[str, Any]:
    """Construct validated default .harness.json structure for a project."""
    rules_dict = _dataclass_to_json_dict(RuleConfig())
    rules_dict["allowed_layers"] = list(allowed_layers)
    rules_dict["atomic_io_allowed_paths"] = ["harness/foundation/atomic_io.py"] if is_square_repo else []
    rules_dict["subprocess_allowed_paths"] = ["harness/cli/", "tests/"] if is_square_repo else []
    if is_square_repo:
        rules_dict["ratchet_ceiling"] = 0
    return {
        "version": "1.0.0",
        "project_name": project_name,
        "rules": rules_dict,
        "gates": _dataclass_to_json_dict(GateConfig()),
        "review": _dataclass_to_json_dict(ReviewConfig()),
        "cases": _dataclass_to_json_dict(CaseConfig()),
    }


def _write_harness_config(target_dir: Path, project_name: str, allowed_layers: list[str], force: bool, *, is_square_repo: bool) -> str:
    """Create or overwrite .harness.json according to force flag."""
    config_path = target_dir / ".harness.json"
    existed = config_path.exists()
    if existed and not force:
        return "skipped"
    payload = _build_default_harness_payload(project_name, allowed_layers, is_square_repo=is_square_repo)
    atomic_write_json(config_path, payload)
    return "updated" if existed else "created"


def _render_square_markdown_block() -> str:
    """Render the Square guidance markdown block wrapped in idempotent markers."""
    return "\n".join([
        SQUARE_MARKER_START,
        "## Square 约束工程准则",
        "",
        "本仓库已启用 Square 约束工程门禁，所有代码与文档变更须遵守以下核心准则：",
        "",
        "- **`R-COHESION` 静态架构门禁与高内聚**：运行 `square check .`（或 `python3 -m harness.cli.entrypoint check .`）校验单向分层、零循环依赖、非测试模块 `<= 800` 行（`600` 行预警）、函数 `<= 100` 行、模块顶部非空职责说明、纯导出 `__init__.py`、禁跨模块访问 `_` 私有符号；严禁创建 `utils`/`helpers`/`common`/`misc` 杂物箱，严禁分号拼接、嵌套三元或 `part2`/`_impl` 机械切片。",
        "- **`R-ONTOLOGY` / `R-SSOT` 根因修复与破旧立新**：按本体归属定位公共抽象层并覆盖同级场景，严禁按触发样本写 `if` 硬编码或症状兜底；新方案须当场接通同级调用方并清理旧路径，严禁保留无故双轨或 `legacy` 兼容层（跨仓公共契约或已登记跟踪 Issue 的分阶段交付除外）。",
        "- **`R-FIRST-PRINCIPLES` 第一性原理与受阻熔断**：优先最简直观的因果方案、防过度工程；经最小诊断确认核心架构假设不成立，或连续 2 轮修补仍在叠特判导致复杂度失控时停手熔断，交出最小反例与替代方案，常规边界报错自行修复。",
        "- **`R-FAIL-FAST` 外边界校验与内部快速失败**：仅在外部物理边界（用户输入、文件、CLI/Hook stdin）做校验；内部模块间信任契约，严禁 `getattr(self, \"_...\")` 防御糊墙或宽泛 `except` 静默吞异常（非核心旁路须在显式边界捕获并记录原因后降级）。",
        "- **`R-SECURITY` / `R-RELIABILITY` 安全脱敏与运行期可靠性**：外部输入防注入与路径穿越，密钥零入库、报错与降级日志须脱敏，安全校验归主链路禁降级；多步写入须保原子或可回滚、防并发竞态，外部 I/O/句柄/子进程须设超时与显式释放，对外接口与持久化格式明确兼容策略。",
        "- **`R-MIN-VERIFY` 最小单点验证与回答即停**：每次验证前明确待回答问题与最小检查对象，定向跑最小受影响测试（如 `pytest tests/unit/test_target.py -q`），得到确定结论即停；共享基座改动须补跑直接下游回归，严禁盲目全仓扫跑或无意义 `md5sum`/`sha256sum` 校验。",
        "- **`R-TEST` 测试红线与等价类覆盖**：写测求全、跑测求准——覆盖触发/同级/负向等价类、真实外部边界与创建→更新→删除→重入生命周期（外部不可控副作用允许最小 Fake/Stub 隔离）；严禁配额凑数、永真/空壳断言、跨模块导入生产 `_` 私有符号、直读文档做字面断言或按轮次乱建测试脚本。",
        "- **`R-ALIGNMENT` / `R-COMM` 清晰对齐与直白沟通**：需求含糊或架构受阻先对齐，获得明确授权后连续推进至落地不碎步索权；沟通直给结论、用通顺短句与因果连接词、禁生造黑话与价值高帽或谄媚套话；未知边界须明示“已确认事实 + 缺失输入或失效条件”；发现方案倒退时直指后果与替代做法，受阻时先用人话讲清卡点（有分叉给利弊与推荐，纯缺权限/配置直说缺项）。",
        "- **`R-WORKFLOW` Commit / Issue / PR / Review 底线**：",
        f"  - {_WORKFLOW_TITLE_RULE}",
        "  - Issue 与 PR 按变更规模轻重分级（纯文档/配置/测试用轻量版，业务或接口改动用完整根因与对照版）；区分未完成 `Draft` 与阶段闭环交付 `(#N, k/N)`，未覆盖项须绑定后续跟踪 Issue；严禁全英文撰写或堆砌测试数字与免责套话。",
        "  - 代码审查（`square review`）坚持独立基线建模、同级场景覆核与逐变更风险单元代码级证伪。",
        SQUARE_MARKER_END,
    ])


def _render_square_specs_pointer_block() -> str:
    """Render a concise Square gate entry block for repositories with full specs/ contracts."""
    return "\n".join([
        SQUARE_MARKER_START,
        "## Square 约束工程门禁入口",
        "",
        "本仓库已启用 Square 约束工程门禁，完整工程与测试准则以 [specs/engineering_contract.md](specs/engineering_contract.md) 与 [specs/communication_contract.md](specs/communication_contract.md) 为准，此处不重复复述：",
        "",
        "- **提交前门禁**：改动后运行 `square check .`（或 `python3 -m harness.cli.entrypoint check .`）校验静态架构与测试卫生红线。",
        f"- **`R-WORKFLOW` 标题与类型公共约定**：Commit / Issue / PR {_WORKFLOW_TITLE_RULE}执行 Issue / PR / Review 操作前须先完整读取对应按需契约。",
        SQUARE_MARKER_END,
    ])


def _render_claude_pointer_block() -> str:
    """Render a concise Square pointer block for CLAUDE.md delegating to AGENTS.md."""
    return "\n".join([
        SQUARE_MARKER_START,
        "## Square 约束工程准则",
        "",
        "本仓库的完整工程规范、静态架构门禁与协作契约以 [AGENTS.md](AGENTS.md) 为唯一事实来源（SSOT），所有变更均须先遵循 `AGENTS.md` 中的准则与规范索引。",
        SQUARE_MARKER_END,
    ])


def _find_managed_block_span(existing: str, file_path: Path) -> tuple[int, int] | None:
    """Locate standalone Square start/end markers outside fenced code blocks."""
    starts: list[int] = []
    ends: list[tuple[int, int]] = []
    offset = 0

    for raw_with_eol, scanned in zip(existing.splitlines(keepends=True), scan_markdown_document(existing)):
        if not scanned.in_fence:
            stripped = scanned.raw.strip()
            if stripped == SQUARE_MARKER_START:
                starts.append(offset)
            elif stripped == SQUARE_MARKER_END:
                ends.append((offset, offset + len(raw_with_eol.rstrip("\r\n"))))
            else:
                unquoted = strip_inline_code_spans(stripped)
                if SQUARE_MARKER_START in unquoted or SQUARE_MARKER_END in unquoted:
                    raise ConfigurationError(f"Inline Square guidance marker is not on its own line in {file_path}", path=str(file_path))
        offset += len(raw_with_eol)

    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0][0]:
        raise ConfigurationError(f"Malformed or unbalanced Square guidance markers in {file_path}", path=str(file_path))
    return starts[0], ends[0][1]


def _validate_managed_doc_path(
    file_path: Path,
    repo_root: Path,
    *,
    ssot_alias_target: Path | None = None,
    forbidden_alias_target: Path | None = None,
) -> str | None:
    """Enforce symlink and repository boundary checks; return 'unchanged' for valid SSOT alias."""
    resolved_root = repo_root.resolve()
    if file_path.is_symlink():
        try:
            resolved = file_path.resolve(strict=True)
        except (OSError, RuntimeError) as err:
            raise ConfigurationError(f"Broken or cyclic symlink for managed doc: {file_path}", path=str(file_path)) from err
        if not resolved.is_relative_to(resolved_root):
            raise ConfigurationError(f"Refusing symlink escaping repository root: {file_path} -> {resolved}", path=str(file_path))
        if not resolved.is_file():
            raise ConfigurationError(f"Managed doc symlink target is not a file: {file_path} -> {resolved}", path=str(file_path))
        if forbidden_alias_target is not None and resolved == forbidden_alias_target.resolve():
            raise ConfigurationError(f"Refusing reverse symlink from {file_path.name} to {forbidden_alias_target.name}", path=str(file_path))
        if ssot_alias_target is not None and resolved == ssot_alias_target.resolve():
            return "unchanged"
    elif file_path.exists() and not file_path.is_file():
        raise ConfigurationError(f"Managed doc path is not a regular file: {file_path}", path=str(file_path))
    return None


def _inject_markdown_guidance(
    file_path: Path,
    *,
    block: str | None = None,
    repo_root: Path | None = None,
    ssot_alias_target: Path | None = None,
    forbidden_alias_target: Path | None = None,
) -> str:
    """Idempotently inject or update a Square guidance block in a markdown file."""
    boundary_root = repo_root if repo_root is not None else file_path.parent
    alias_status = _validate_managed_doc_path(
        file_path,
        boundary_root,
        ssot_alias_target=ssot_alias_target,
        forbidden_alias_target=forbidden_alias_target,
    )
    if alias_status is not None:
        return alias_status

    rendered = _render_square_markdown_block() if block is None else block
    if not file_path.exists():
        atomic_write_text(file_path, f"{rendered}\n")
        return "created"

    existing = atomic_read_text(file_path)
    span = _find_managed_block_span(existing, file_path)
    if span is not None:
        start_idx, end_idx = span
        updated = f"{existing[:start_idx]}{rendered}{existing[end_idx:]}"
        if not updated.endswith("\n"):
            updated += "\n"
    elif not existing:
        updated = f"{rendered}\n"
    elif existing.endswith("\n\n"):
        updated = f"{existing}{rendered}\n"
    elif existing.endswith("\n"):
        updated = f"{existing}\n{rendered}\n"
    else:
        updated = f"{existing}\n\n{rendered}\n"

    if updated == existing:
        return "unchanged"

    atomic_write_text(file_path, updated)
    return "updated"


def _is_square_repo(root: Path) -> bool:
    """Return True when root is the Square framework repository itself."""
    return (root / "harness" / "foundation").is_dir()


def _has_full_specs(root: Path) -> bool:
    """Return True when root provides the full specs/engineering_contract.md contract."""
    return (root / "specs" / "engineering_contract.md").is_file()


def _merge_antigravity_hooks(
    target_dir: Path, *, portable: bool = True, python_bin: str | None = None
) -> str:
    """Create or merge Square PreToolUse hook into .agents/hooks.json."""
    hooks_path = target_dir / ".agents" / "hooks.json"
    hook_cmd = build_hook_command("hook --agent antigravity", portable=portable, python_bin=python_bin)
    square_entry: dict[str, Any] = {
        "PreToolUse": [{"matcher": "run_command", "hooks": [{"type": "command", "command": hook_cmd}]}]
    }
    if not hooks_path.exists():
        atomic_write_json(hooks_path, {"square": square_entry})
        return "created"
    existing = atomic_read_json(hooks_path)
    if not isinstance(existing, dict):
        raise ConfigurationError(f"Expected JSON object in {hooks_path}", path=str(hooks_path))
    if existing.get("square") == square_entry:
        return "unchanged"
    atomic_write_json(hooks_path, {**existing, "square": square_entry})
    return "updated"


def _is_square_claude_command(command: Any) -> bool:
    """Return True only when command actually invokes Square's Claude Code hook."""
    if not isinstance(command, str) or not command.strip():
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    if not tokens:
        return False

    exe_name = Path(tokens[0]).name
    if exe_name in ("square", "harness"):
        rest = tokens[1:]
    elif len(tokens) >= 3 and tokens[1] == "-m" and tokens[2] == "harness.cli.entrypoint":
        rest = tokens[3:]
    else:
        return False

    if not rest or rest[0] != "hook":
        return False
    args = rest[1:]
    if "--agent=claude" in args:
        return True
    return any(tok == "--agent" and args[idx + 1] == "claude" for idx, tok in enumerate(args[:-1]))


def _has_exact_bash_hook(pre_tool_use: list[Any], target_cmd: str) -> bool:
    """Return True if any Bash PreToolUse entry already contains target_cmd verbatim."""
    for entry in pre_tool_use:
        if isinstance(entry, dict) and entry.get("matcher") == "Bash" and isinstance(entry.get("hooks"), list):
            if any(isinstance(item, dict) and item.get("command") == target_cmd for item in entry["hooks"]):
                return True
    return False


def _upsert_claude_bash_hook(pre_tool_use: list[Any], target_cmd: str) -> tuple[list[Any], bool]:
    """Update existing Square Claude Bash hook command or append a new entry."""
    if _has_exact_bash_hook(pre_tool_use, target_cmd):
        return list(pre_tool_use), False

    updated_list: list[Any] = []
    found_square = False
    changed = False
    for entry in pre_tool_use:
        if not found_square and isinstance(entry, dict) and entry.get("matcher") == "Bash" and isinstance(entry.get("hooks"), list):
            new_hooks: list[Any] = []
            entry_matched = False
            for item in entry["hooks"]:
                if isinstance(item, dict) and _is_square_claude_command(item.get("command")):
                    entry_matched = found_square = True
                    if item.get("command") != target_cmd:
                        changed = True
                        new_hooks.append({**item, "command": target_cmd})
                    else:
                        new_hooks.append(item)
                else:
                    new_hooks.append(item)
            if entry_matched:
                updated_list.append({**entry, "hooks": new_hooks})
                continue
        updated_list.append(entry)

    if not found_square:
        updated_list.append({"matcher": "Bash", "hooks": [{"type": "command", "command": target_cmd}]})
        changed = True
    return updated_list, changed


def _merge_claude_settings(target_dir: Path, *, portable: bool = True, python_bin: str | None = None) -> str:
    """Create or merge Square PreToolUse Bash hook into .claude/settings.json."""
    settings_path = target_dir / ".claude" / "settings.json"
    hook_cmd = build_hook_command("hook --agent claude", portable=portable, python_bin=python_bin)
    bash_entry: dict[str, Any] = {"matcher": "Bash", "hooks": [{"type": "command", "command": hook_cmd}]}
    if not settings_path.exists():
        atomic_write_json(settings_path, {"hooks": {"PreToolUse": [bash_entry]}})
        return "created"

    existing = atomic_read_json(settings_path)
    if not isinstance(existing, dict):
        raise ConfigurationError(f"Expected JSON object in {settings_path}", path=str(settings_path))

    raw_hooks = existing.get("hooks")
    if raw_hooks is not None and not isinstance(raw_hooks, dict):
        raise ConfigurationError(f"'hooks' must be a JSON object in {settings_path}", path=str(settings_path), key="hooks")
    hooks_obj = dict(raw_hooks) if isinstance(raw_hooks, dict) else {}

    raw_pre = hooks_obj.get("PreToolUse")
    if raw_pre is not None and not isinstance(raw_pre, list):
        raise ConfigurationError(f"'hooks.PreToolUse' must be a list in {settings_path}", path=str(settings_path), key="hooks.PreToolUse")
    pre_list = list(raw_pre) if isinstance(raw_pre, list) else []

    next_pre_list, changed = _upsert_claude_bash_hook(pre_list, hook_cmd)
    if not changed:
        return "unchanged"

    hooks_obj["PreToolUse"] = next_pre_list
    atomic_write_json(settings_path, {**existing, "hooks": hooks_obj})
    return "updated"


def _resolve_commondir(git_dir: Path) -> Path:
    """Follow git worktree commondir pointer when present."""
    commondir_file = git_dir / "commondir"
    if not commondir_file.is_file():
        return git_dir
    raw_common = atomic_read_text(commondir_file).strip()
    if not raw_common:
        return git_dir
    common_path = Path(raw_common)
    if common_path.is_absolute():
        return common_path
    return (git_dir / common_path).resolve()


def _resolve_git_context(target_dir: Path) -> tuple[Path, bool] | None:
    """Resolve effective git common dir and whether target_dir is a linked worktree."""
    git_entry = target_dir / ".git"
    if git_entry.is_dir():
        return _resolve_commondir(git_entry), (git_entry / "commondir").is_file()
    if not git_entry.is_file():
        return None

    gitdir_value = ""
    for line in atomic_read_text(git_entry).splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("gitdir:"):
            gitdir_value = stripped.split(":", 1)[1].strip()
            break
    if not gitdir_value:
        return None

    raw_path = Path(gitdir_value)
    git_dir = raw_path if raw_path.is_absolute() else (target_dir / raw_path).resolve()
    if not git_dir.is_dir():
        return None
    effective_dir = _resolve_commondir(git_dir)
    if not effective_dir.is_dir():
        return None
    return effective_dir, (git_dir / "commondir").is_file()


def _has_custom_hooks_path(git_config: Path) -> bool:
    """Return True if git config defines a non-empty core.hooksPath without invoking git."""
    if not git_config.is_file():
        return False
    in_core = False
    custom_configured = False
    for raw_line in atomic_read_text(git_config).splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_core = line[1:-1].strip().lower() == "core"
            continue
        if in_core and "=" in line:
            key, val = line.split("=", 1)
            if key.strip().lower() == "hookspath":
                cleaned = val.split("#", 1)[0].split(";", 1)[0].strip().strip('"').strip("'")
                custom_configured = bool(cleaned)
    return custom_configured


def _install_git_pre_commit(target_dir: Path, force: bool, *, python_bin: str | None = None) -> tuple[str, str] | None:
    """Install executable pre-commit hook running square check when .git exists."""
    git_ctx = _resolve_git_context(target_dir)
    if git_ctx is None:
        return None

    effective_dir, is_linked_worktree = git_ctx
    hook_path = effective_dir / "hooks" / "pre-commit"
    rel_key = hook_path.relative_to(target_dir).as_posix() if hook_path.is_relative_to(target_dir) else str(hook_path)
    if _has_custom_hooks_path(effective_dir / "config"):
        return rel_key, "skipped"

    check_cmd = build_hook_command("check .", portable=False, python_bin=python_bin)
    script = f"#!/usr/bin/env sh\n{PRE_COMMIT_TAG}\nset -e\n{check_cmd}\n"
    if not hook_path.exists():
        atomic_write_text(hook_path, script)
        os.chmod(hook_path, 0o755)
        return rel_key, "created"

    existing = atomic_read_text(hook_path)
    if existing == script:
        os.chmod(hook_path, 0o755)
        return rel_key, "unchanged"
    if not force and (PRE_COMMIT_TAG not in existing or is_linked_worktree):
        return rel_key, "skipped"

    atomic_write_text(hook_path, script)
    os.chmod(hook_path, 0o755)
    return rel_key, "updated"


def _create_initial_baseline(root: Path, force: bool) -> tuple[str, str, int]:
    """Generate and persist initial ratchet baseline snapshot according to config."""
    config = load_config(root / ".harness.json")
    baseline_rel = config.rules.baseline_path
    baseline_path = (root / baseline_rel).resolve()

    if baseline_path.exists() and not force:
        existing = load_baseline(baseline_path)
        return baseline_rel, "skipped", existing.entry_ceiling

    existed = baseline_path.exists()
    ctx = build_project_context(root_path=root, scan_dirs=(".",), rule_config=config.rules)
    if ctx.scan_errors:
        bad_paths = ", ".join(err.path for err in ctx.scan_errors)
        raise ConfigurationError(
            f"Refusing to create baseline while {len(ctx.scan_errors)} scan/parse error(s) exist: {bad_paths}",
            path=str(baseline_path),
        )
    engine = RuleEngine(config=config.rules)
    engine.register_rules(engine.default_rules())
    violations = engine.run(ctx)
    baseline = build_baseline(violations)

    ceiling = config.rules.ratchet_ceiling
    if ceiling is not None and baseline.entry_ceiling > ceiling:
        raise ArchitectureViolationError(
            message=(
                f"Initial baseline entries ({baseline.entry_ceiling}) exceed "
                f"rules.ratchet_ceiling ({ceiling})."
            ),
            rule_name="ratchet",
            violations=tuple(violations),
        )

    save_baseline(baseline_path, baseline)
    return baseline_rel, ("updated" if existed else "created"), baseline.entry_ceiling


def _resolve_initial_layers(root: Path, explicit_layers: Sequence[str] | None) -> list[str]:
    """Determine initial allowed_layers without inventing alphabetical order for external repos."""
    if explicit_layers is not None:
        return [item.strip() for item in explicit_layers if item.strip()]
    if _is_square_repo(root):
        return list(RuleConfig().allowed_layers)
    return []


def init_project(
    target_dir: Path | str,
    force: bool = False,
    layers: Sequence[str] | None = None,
    *,
    create_baseline: bool = False,
    python_bin: str | None = None,
) -> dict[str, Any]:
    """Initialize Square config, agent instructions, and lifecycle hooks idempotently."""
    root = Path(target_dir).resolve()
    if not root.exists():
        raise ConfigurationError(f"Target directory does not exist: {root}", path=str(root))
    if not root.is_dir():
        raise ConfigurationError(f"Target path is not a directory: {root}", path=str(root))
    if python_bin is not None:
        build_hook_command("check .", portable=False, python_bin=python_bin)

    project_name = root.name or "default"
    is_square = _is_square_repo(root)
    detected_packages = detect_top_level_packages(root)
    allowed_layers = _resolve_initial_layers(root, layers)
    agents_block = _render_square_specs_pointer_block() if _has_full_specs(root) else None

    files_status: dict[str, str] = {
        ".harness.json": _write_harness_config(root, project_name, allowed_layers, force, is_square_repo=is_square),
        "AGENTS.md": _inject_markdown_guidance(
            root / "AGENTS.md", block=agents_block, repo_root=root, forbidden_alias_target=root / "CLAUDE.md"
        ),
        "CLAUDE.md": _inject_markdown_guidance(
            root / "CLAUDE.md", block=_render_claude_pointer_block(), repo_root=root, ssot_alias_target=root / "AGENTS.md"
        ),
        ".agents/hooks.json": _merge_antigravity_hooks(root, portable=True, python_bin=python_bin),
        ".claude/settings.json": _merge_claude_settings(root, portable=True, python_bin=python_bin),
    }

    git_result = _install_git_pre_commit(root, force, python_bin=python_bin)
    if git_result is not None:
        files_status[git_result[0]] = git_result[1]

    baseline_entries: int | None = None
    if create_baseline:
        base_rel, base_status, baseline_entries = _create_initial_baseline(root, force)
        files_status[base_rel] = base_status

    return {
        "target_dir": str(root),
        "project_name": project_name,
        "detected_packages": detected_packages,
        "allowed_layers": allowed_layers,
        "baseline_entries": baseline_entries,
        "files": files_status,
    }
