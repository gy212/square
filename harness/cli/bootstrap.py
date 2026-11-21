"""Idempotent project bootstrapper for Square constraint engineering integration."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
import os
from pathlib import Path
import re
import shlex
import sys
from typing import Any

from harness.config.loader import load_config
from harness.config.schema import CaseConfig, GateConfig, ReviewConfig, RuleConfig
from harness.foundation.atomic_io import (
    atomic_read_json, atomic_read_text, atomic_write_json, atomic_write_text,
)
from harness.foundation.exceptions import ArchitectureViolationError, ConfigurationError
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


def build_hook_command(
    subcommand_args: str, *, portable: bool = True, python_bin: str | None = None
) -> str:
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
        if (
            entry.name.startswith(".")
            or entry.name in EXCLUDED_PACKAGE_DIRS
            or entry.name.endswith(".egg-info")
        ):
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


def _build_default_harness_payload(
    project_name: str, allowed_layers: list[str], *, is_square_repo: bool = False
) -> dict[str, Any]:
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


def _write_harness_config(
    target_dir: Path,
    project_name: str,
    allowed_layers: list[str],
    force: bool,
    *,
    is_square_repo: bool,
) -> str:
    """Create or overwrite .harness.json according to force flag."""
    config_path = target_dir / ".harness.json"
    existed = config_path.exists()
    if existed and not force:
        return "skipped"

    payload = _build_default_harness_payload(
        project_name, allowed_layers, is_square_repo=is_square_repo
    )
    atomic_write_json(config_path, payload)
    return "updated" if existed else "created"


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
        if (
            not found_square
            and isinstance(entry, dict)
            and entry.get("matcher") == "Bash"
            and isinstance(entry.get("hooks"), list)
        ):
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


def _merge_claude_settings(
    target_dir: Path, *, portable: bool = True, python_bin: str | None = None
) -> str:
    """Create or merge Square PreToolUse Bash hook into .claude/settings.json."""
    settings_path = target_dir / ".claude" / "settings.json"
    hook_cmd = build_hook_command("hook --agent claude", portable=portable, python_bin=python_bin)
    bash_entry: dict[str, Any] = {
        "matcher": "Bash",
        "hooks": [{"type": "command", "command": hook_cmd}],
    }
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


def _install_git_pre_commit(
    target_dir: Path,
    force: bool,
    *,
    python_bin: str | None = None,
) -> tuple[str, str] | None:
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

    files_status: dict[str, str] = {
        ".harness.json": _write_harness_config(
            root, project_name, allowed_layers, force, is_square_repo=is_square
        ),
        "AGENTS.md": _inject_markdown_guidance(root / "AGENTS.md"),
        "CLAUDE.md": _inject_markdown_guidance(root / "CLAUDE.md"),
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
