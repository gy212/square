"""Idempotent project bootstrapper for Square constraint engineering integration."""

from __future__ import annotations

from collections.abc import Sequence
import os
from pathlib import Path
import re
import shlex
import sys
from typing import Any

from harness.config.schema import CaseConfig, GateConfig, ReviewConfig, RuleConfig
from harness.foundation.atomic_io import (
    atomic_read_json,
    atomic_read_text,
    atomic_write_json,
    atomic_write_text,
)
from harness.foundation.exceptions import ConfigurationError

EXCLUDED_PACKAGE_DIRS: frozenset[str] = frozenset(
    {"tests", "docs", ".git", ".venv", ".agents", ".claude", "__pycache__"}
)

SQUARE_MARKER_START = "<!-- square:start -->"
SQUARE_MARKER_END = "<!-- square:end -->"


def build_hook_command(subcommand_args: str, *, portable: bool = False) -> str:
    """Build a hook command string bound to the active Python interpreter or portable python3."""
    if portable:
        return f"python3 -m harness.cli.entrypoint {subcommand_args}"
    python_bin = shlex.quote(os.path.abspath(sys.executable))
    return f"{python_bin} -m harness.cli.entrypoint {subcommand_args}"


PRE_COMMIT_TAG = "# square-managed"


def detect_top_level_packages(target_dir: Path) -> list[str]:
    """Detect top-level Python packages containing __init__.py in target_dir."""
    packages: list[str] = []
    for entry in sorted(target_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_dir():
            continue
        if entry.name.startswith(".") or entry.name in EXCLUDED_PACKAGE_DIRS:
            continue
        if (entry / "__init__.py").is_file():
            packages.append(entry.name)
    return packages


def _build_default_harness_payload(
    project_name: str,
    allowed_layers: list[str],
) -> dict[str, Any]:
    """Construct validated default .harness.json structure for a project."""
    rules = RuleConfig()
    gates = GateConfig()
    review = ReviewConfig()
    cases = CaseConfig()
    return {
        "version": "1.0.0",
        "project_name": project_name,
        "rules": {
            "max_module_lines": rules.max_module_lines,
            "warn_module_lines": rules.warn_module_lines,
            "max_function_lines": rules.max_function_lines,
            "ban_utils": rules.ban_utils,
            "ban_defensive_getattr": rules.ban_defensive_getattr,
            "ban_compression_cheating": rules.ban_compression_cheating,
            "pure_init_only": rules.pure_init_only,
            "require_docstring_responsibility": rules.require_docstring_responsibility,
            "enforce_test_contract": rules.enforce_test_contract,
            "warn_test_module_lines": rules.warn_test_module_lines,
            "ratchet_ceiling": rules.ratchet_ceiling,
            "allowed_layers": list(allowed_layers),
        },
        "gates": {
            "fast_path_extensions": list(gates.fast_path_extensions),
            "fast_path_patterns": list(gates.fast_path_patterns),
            "strict_gate_extensions": list(gates.strict_gate_extensions),
            "intercept_hash_checks": gates.intercept_hash_checks,
            "intercept_unscoped_tests": gates.intercept_unscoped_tests,
            "intercept_repeated_checks": gates.intercept_repeated_checks,
            "sensitivity": gates.sensitivity,
        },
        "review": {
            "enforce_unanchored_baseline": review.enforce_unanchored_baseline,
            "enforce_inverted_pyramid": review.enforce_inverted_pyramid,
            "active_blades": [blade.value for blade in review.active_blades],
            "strictness": review.strictness,
        },
        "cases": {
            "registry_path": cases.registry_path,
            "auto_sync": cases.auto_sync,
            "max_few_shot_examples": cases.max_few_shot_examples,
        },
    }


def _write_harness_config(
    target_dir: Path,
    project_name: str,
    allowed_layers: list[str],
    force: bool,
) -> str:
    """Create or overwrite .harness.json according to force flag."""
    config_path = target_dir / ".harness.json"
    existed = config_path.exists()
    if existed and not force:
        return "skipped"

    payload = _build_default_harness_payload(project_name, allowed_layers)
    atomic_write_json(config_path, payload)
    if existed:
        return "updated"
    return "created"


def _render_square_markdown_block() -> str:
    """Render the Square guidance markdown block wrapped in idempotent markers."""
    lines = [
        SQUARE_MARKER_START,
        "## Square 约束工程准则（Square Constraint Engineering Rules）",
        "",
        "Square is active in this repository. Follow these mandatory rules for all changes:",
        "",
        "- **Static Architecture Gate（静态架构门禁）**: Run `square check .` (or `python3 -m harness.cli.entrypoint check .`) to verify unidirectional layering, no circular imports, module `<= 800` lines, function `<= 100` lines, module docstrings, and pure `__init__.py` exports.",
        "- **Root-Cause Fixes（源头根治与破旧立新）**: Fix issues at the root cause; never add symptom-masking fallbacks, sample-specific hardcoded branches, or legacy dual-track compatibility shims.",
        "- **No Junk Drawers（禁止杂物箱）**: Do not create `utils`, `helpers`, `common`, or `misc` modules; keep logic inside domain-specific modules.",
        "- **Fail-Fast Contracts（内部快速失败）**: Never use defensive `getattr(self, \"_...\")` walling or silent exception swallowing (`except: pass`).",
        "- **Targeted Tests（最小单点验证）**: Run targeted tests on minimal affected files (e.g. `pytest tests/unit/test_target.py -q`) instead of blind full-repo `pytest` sweeps or purposeless hash checks (`md5sum`/`sha256sum`).",
        "- **Test Contract（软件测试与等价类契约）**: 编写测试须覆盖触发/同级/负向等价类、真实边界与创建→更新→删除→重入四态闭环；严禁条数配额凑数、永真/空壳断言、跨模块导入生产 `_` 私有符号、直读文档做字面断言或按轮次乱建测试脚本；终端仅定向跑最小受影响测试文件。",
        "- **PR / Issue / Review 契约（强制简体中文与规范结构）**:",
        "  - Commit/PR 标题必须使用 `<type>(<scope>): <简体中文简明动宾短语>`（35 字以内），严禁全英文撰写 PR。",
        "  - PR 正文必须完整包含四大强制章节：`## 摘要`、`## 1. 架构变更与清理`（根因修改位置 / 同级场景覆盖 / 已移除旧路径 / 未覆盖项与保留分支）、`## 2. 变更前后行为对照`（触发场景、同级场景与边界场景变更前 vs 变更后）、`## 3. 测试与验证说明`（含变更测试断言说明）；严禁堆砌测试计数与免责套话。",
        "  - Issue 与代码审查（`square review`）须坚持源头根治、同级场景全量覆盖、反锚定独立建模与逐函数代码级证伪。",
        "- **Communication Contract（人机协作与日常沟通契约）**: 公认术语直用，无共识逻辑拆为动宾短句并保留因果连接词，严禁生造复合黑话；对齐与排障阶段先给核心结论、每次聚焦一件事（最多追问 1 个关键问题），执行或补充阶段一次给足步骤与依据；用“已确认事实 + 具体缺失输入或失效条件”替代空泛免责套话（“不是 A 而是 B”仅用于纠正真实误区）；全文禁贴价值高帽、禁元谄媚与卑微检讨戏，有坑直指后果与改法；受阻提问先用人话讲清卡点，存在分叉时给出可行备选利弊与默认推荐，纯缺权限或配置时直说缺项与卡点。",
        SQUARE_MARKER_END,
    ]
    return "\n".join(lines)


_INLINE_CODE_RE = re.compile(r"`+[^`]*`+")


def _find_managed_block_span(existing: str, file_path: Path) -> tuple[int, int] | None:
    """Locate standalone Square start/end markers outside fenced code blocks."""
    starts: list[int] = []
    ends: list[tuple[int, int]] = []
    fence_char = ""
    fence_len = 0
    offset = 0

    for line in existing.splitlines(keepends=True):
        stripped = line.strip()
        line_body_len = len(line.rstrip("\r\n"))
        if fence_char:
            if (
                stripped.startswith(fence_char * fence_len)
                and not stripped.lstrip(fence_char).strip()
            ):
                fence_char = ""
                fence_len = 0
            offset += len(line)
            continue

        if stripped.startswith(("```", "~~~")):
            ch = stripped[0]
            run = len(stripped) - len(stripped.lstrip(ch))
            if ch != "`" or "`" not in stripped[run:]:
                fence_char = ch
                fence_len = run
                offset += len(line)
                continue

        if stripped == SQUARE_MARKER_START:
            starts.append(offset)
        elif stripped == SQUARE_MARKER_END:
            ends.append((offset, offset + line_body_len))
        else:
            unquoted = _INLINE_CODE_RE.sub("", stripped)
            if SQUARE_MARKER_START in unquoted or SQUARE_MARKER_END in unquoted:
                raise ConfigurationError(
                    f"Inline Square guidance marker is not on its own line in {file_path}",
                    path=str(file_path),
                )
        offset += len(line)

    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0][0]:
        raise ConfigurationError(
            f"Malformed or unbalanced Square guidance markers in {file_path}",
            path=str(file_path),
        )
    return starts[0], ends[0][1]


def _inject_markdown_guidance(file_path: Path) -> str:
    """Idempotently inject or update the Square guidance block in a markdown file."""
    block = _render_square_markdown_block()
    if not file_path.exists():
        atomic_write_text(file_path, f"{block}\n")
        return "created"

    existing = atomic_read_text(file_path)
    span = _find_managed_block_span(existing, file_path)
    if span is not None:
        start_idx, end_idx = span
        updated = f"{existing[:start_idx]}{block}{existing[end_idx:]}"
        if not updated.endswith("\n"):
            updated += "\n"
    elif not existing:
        updated = f"{block}\n"
    elif existing.endswith("\n\n"):
        updated = f"{existing}{block}\n"
    elif existing.endswith("\n"):
        updated = f"{existing}\n{block}\n"
    else:
        updated = f"{existing}\n\n{block}\n"

    if updated == existing:
        return "unchanged"

    atomic_write_text(file_path, updated)
    return "updated"


def _is_square_repo(root: Path) -> bool:
    """Return True when root is the Square framework repository itself."""
    return (root / "harness" / "foundation").is_dir()


def _merge_antigravity_hooks(target_dir: Path, *, portable: bool = False) -> str:
    """Create or merge Square PreToolUse hook into .agents/hooks.json."""
    hooks_path = target_dir / ".agents" / "hooks.json"
    hook_cmd = build_hook_command("hook --agent antigravity", portable=portable)
    square_entry: dict[str, Any] = {
        "PreToolUse": [
            {
                "matcher": "run_command",
                "hooks": [
                    {
                        "type": "command",
                        "command": hook_cmd,
                    }
                ],
            }
        ]
    }

    if not hooks_path.exists():
        atomic_write_json(hooks_path, {"square": square_entry})
        return "created"

    existing = atomic_read_json(hooks_path)
    if not isinstance(existing, dict):
        raise ConfigurationError(
            f"Expected JSON object in {hooks_path}",
            path=str(hooks_path),
        )

    if existing.get("square") == square_entry:
        return "unchanged"

    merged = dict(existing)
    merged["square"] = square_entry
    atomic_write_json(hooks_path, merged)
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
    elif (
        (exe_name.startswith("python") or exe_name == "py")
        and len(tokens) >= 3
        and tokens[1] == "-m"
        and tokens[2] == "harness.cli.entrypoint"
    ):
        rest = tokens[3:]
    else:
        return False

    if not rest or rest[0] != "hook":
        return False
    args = rest[1:]
    if "--agent=claude" in args:
        return True
    for idx, tok in enumerate(args[:-1]):
        if tok == "--agent" and args[idx + 1] == "claude":
            return True
    return False


def _upsert_claude_bash_hook(
    pre_tool_use: list[Any], target_cmd: str
) -> tuple[list[Any], bool]:
    """Update existing Square Claude Bash hook command or append a new entry."""
    updated_list: list[Any] = []
    found_square = False
    changed = False

    for entry in pre_tool_use:
        if (
            not found_square
            and isinstance(entry, dict)
            and entry.get("matcher") == "Bash"
            and isinstance(entry.get("hooks"), list)
        ):
            new_hooks: list[Any] = []
            entry_matched = False
            for item in entry["hooks"]:
                if isinstance(item, dict) and _is_square_claude_command(
                    item.get("command")
                ):
                    entry_matched = True
                    found_square = True
                    if item.get("command") != target_cmd:
                        changed = True
                        new_item = dict(item)
                        new_item["command"] = target_cmd
                        new_hooks.append(new_item)
                    else:
                        new_hooks.append(item)
                else:
                    new_hooks.append(item)
            if entry_matched:
                new_entry = dict(entry)
                new_entry["hooks"] = new_hooks
                updated_list.append(new_entry)
                continue
        updated_list.append(entry)

    if not found_square:
        updated_list.append(
            {
                "matcher": "Bash",
                "hooks": [{"type": "command", "command": target_cmd}],
            }
        )
        changed = True

    return updated_list, changed


def _merge_claude_settings(target_dir: Path, *, portable: bool = False) -> str:
    """Create or merge Square PreToolUse Bash hook into .claude/settings.json."""
    settings_path = target_dir / ".claude" / "settings.json"
    hook_cmd = build_hook_command("hook --agent claude", portable=portable)
    bash_entry: dict[str, Any] = {
        "matcher": "Bash",
        "hooks": [{"type": "command", "command": hook_cmd}],
    }

    if not settings_path.exists():
        atomic_write_json(settings_path, {"hooks": {"PreToolUse": [bash_entry]}})
        return "created"

    existing = atomic_read_json(settings_path)
    if not isinstance(existing, dict):
        raise ConfigurationError(
            f"Expected JSON object in {settings_path}",
            path=str(settings_path),
        )

    merged = dict(existing)
    raw_hooks = merged.get("hooks")
    if raw_hooks is None:
        hooks_obj: dict[str, Any] = {}
    elif isinstance(raw_hooks, dict):
        hooks_obj = dict(raw_hooks)
    else:
        raise ConfigurationError(
            f"'hooks' must be a JSON object in {settings_path}",
            path=str(settings_path),
            key="hooks",
        )

    raw_pre = hooks_obj.get("PreToolUse")
    if raw_pre is None:
        pre_list: list[Any] = []
    elif isinstance(raw_pre, list):
        pre_list = list(raw_pre)
    else:
        raise ConfigurationError(
            f"'hooks.PreToolUse' must be a list in {settings_path}",
            path=str(settings_path),
            key="hooks.PreToolUse",
        )

    next_pre_list, changed = _upsert_claude_bash_hook(pre_list, hook_cmd)
    if not changed:
        return "unchanged"

    hooks_obj["PreToolUse"] = next_pre_list
    merged["hooks"] = hooks_obj
    atomic_write_json(settings_path, merged)
    return "updated"


def _install_git_pre_commit(target_dir: Path, force: bool) -> str | None:
    """Install executable .git/hooks/pre-commit running square check when .git exists."""
    git_dir = target_dir / ".git"
    if not git_dir.is_dir():
        return None

    hook_path = git_dir / "hooks" / "pre-commit"
    check_cmd = build_hook_command("check .")
    script = f"#!/usr/bin/env sh\n{PRE_COMMIT_TAG}\nset -e\n{check_cmd}\n"

    if not hook_path.exists():
        atomic_write_text(hook_path, script)
        os.chmod(hook_path, 0o755)
        return "created"

    existing = atomic_read_text(hook_path)
    if not force and PRE_COMMIT_TAG not in existing:
        return "skipped"

    if existing == script:
        os.chmod(hook_path, 0o755)
        return "unchanged"

    atomic_write_text(hook_path, script)
    os.chmod(hook_path, 0o755)
    return "updated"


def _resolve_initial_layers(
    root: Path,
    explicit_layers: Sequence[str] | None,
) -> list[str]:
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
) -> dict[str, Any]:
    """Initialize Square config, agent instructions, and lifecycle hooks idempotently."""
    root = Path(target_dir).resolve()
    if not root.exists():
        raise ConfigurationError(
            f"Target directory does not exist: {root}",
            path=str(root),
        )
    if not root.is_dir():
        raise ConfigurationError(
            f"Target path is not a directory: {root}",
            path=str(root),
        )

    project_name = root.name or "default"
    detected_packages = detect_top_level_packages(root)
    allowed_layers = _resolve_initial_layers(root, layers)
    portable_hooks = _is_square_repo(root)

    files_status: dict[str, str] = {
        ".harness.json": _write_harness_config(root, project_name, allowed_layers, force),
        "AGENTS.md": _inject_markdown_guidance(root / "AGENTS.md"),
        "CLAUDE.md": _inject_markdown_guidance(root / "CLAUDE.md"),
        ".agents/hooks.json": _merge_antigravity_hooks(root, portable=portable_hooks),
        ".claude/settings.json": _merge_claude_settings(root, portable=portable_hooks),
    }

    git_status = _install_git_pre_commit(root, force)
    if git_status is not None:
        files_status[".git/hooks/pre-commit"] = git_status

    return {
        "target_dir": str(root),
        "project_name": project_name,
        "detected_packages": detected_packages,
        "allowed_layers": allowed_layers,
        "files": files_status,
    }
