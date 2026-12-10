"""Idempotent installer and command builder for Antigravity, Claude Code, and Git hooks."""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import sys
from typing import Any

from harness.foundation.atomic_io import (
    atomic_read_json,
    atomic_read_text,
    atomic_write_json,
    atomic_write_text,
)
from harness.foundation.exceptions import ConfigurationError

PRE_COMMIT_TAG = "# square-managed"


def build_hook_command(
    subcommand_args: str, *, portable: bool = True, python_bin: str | None = None
) -> str:
    """Build a hook command string using portable square CLI or explicit python interpreter."""
    if python_bin is not None:
        stripped = python_bin.strip()
        if not stripped:
            raise ConfigurationError("python_bin cannot be empty", key="python_bin")
        has_sep = (
            os.sep in stripped
            or "/" in stripped
            or (os.altsep is not None and os.altsep in stripped)
        )
        resolved_bin = os.path.abspath(stripped) if has_sep else stripped
        return f"{shlex.quote(resolved_bin)} -m harness.cli.entrypoint {subcommand_args}"
    if portable:
        return f"square {subcommand_args}"
    return f"{shlex.quote(os.path.abspath(sys.executable))} -m harness.cli.entrypoint {subcommand_args}"


def merge_antigravity_hooks(
    target_dir: Path, *, portable: bool = True, python_bin: str | None = None
) -> str:
    """Create or merge Square PreToolUse hook into .agents/hooks.json."""
    hooks_path = target_dir / ".agents" / "hooks.json"
    hook_cmd = build_hook_command(
        "hook --agent antigravity", portable=portable, python_bin=python_bin
    )
    square_entry: dict[str, Any] = {
        "PreToolUse": [
            {
                "matcher": "run_command",
                "hooks": [{"type": "command", "command": hook_cmd}],
            }
        ]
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
    return any(
        tok == "--agent" and args[idx + 1] == "claude"
        for idx, tok in enumerate(args[:-1])
    )


def _has_exact_bash_hook(pre_tool_use: list[Any], target_cmd: str) -> bool:
    """Return True if any Bash PreToolUse entry already contains target_cmd verbatim."""
    for entry in pre_tool_use:
        if (
            isinstance(entry, dict)
            and entry.get("matcher") == "Bash"
            and isinstance(entry.get("hooks"), list)
        ):
            if any(
                isinstance(item, dict) and item.get("command") == target_cmd
                for item in entry["hooks"]
            ):
                return True
    return False


def _upsert_claude_bash_hook(
    pre_tool_use: list[Any], target_cmd: str
) -> tuple[list[Any], bool]:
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
        updated_list.append(
            {"matcher": "Bash", "hooks": [{"type": "command", "command": target_cmd}]}
        )
        changed = True
    return updated_list, changed


def merge_claude_settings(
    target_dir: Path, *, portable: bool = True, python_bin: str | None = None
) -> str:
    """Create or merge Square PreToolUse Bash hook into .claude/settings.json."""
    settings_path = target_dir / ".claude" / "settings.json"
    hook_cmd = build_hook_command(
        "hook --agent claude", portable=portable, python_bin=python_bin
    )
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
            f"Expected JSON object in {settings_path}", path=str(settings_path)
        )

    raw_hooks = existing.get("hooks")
    if raw_hooks is not None and not isinstance(raw_hooks, dict):
        raise ConfigurationError(
            f"'hooks' must be a JSON object in {settings_path}",
            path=str(settings_path),
            key="hooks",
        )
    hooks_obj = dict(raw_hooks) if isinstance(raw_hooks, dict) else {}

    raw_pre = hooks_obj.get("PreToolUse")
    if raw_pre is not None and not isinstance(raw_pre, list):
        raise ConfigurationError(
            f"'hooks.PreToolUse' must be a list in {settings_path}",
            path=str(settings_path),
            key="hooks.PreToolUse",
        )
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


def install_git_pre_commit(
    target_dir: Path, force: bool, *, python_bin: str | None = None
) -> tuple[str, str] | None:
    """Install executable pre-commit hook running square check when .git exists."""
    git_ctx = _resolve_git_context(target_dir)
    if git_ctx is None:
        return None

    effective_dir, is_linked_worktree = git_ctx
    hook_path = effective_dir / "hooks" / "pre-commit"
    rel_key = (
        hook_path.relative_to(target_dir).as_posix()
        if hook_path.is_relative_to(target_dir)
        else str(hook_path)
    )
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
