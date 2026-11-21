"""Session history persistence and workspace mtime tracking for lifecycle hooks."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import os
from pathlib import Path
import shlex
import stat
import time
from typing import Any

from harness.foundation.atomic_io import atomic_read_json, atomic_write_json
from harness.foundation.exceptions import AtomicIOError

SESSION_DIR = Path.home() / ".cache" / "square" / "hook_sessions"
MAX_SESSION_HISTORY = 20

SOURCE_EXTENSIONS: frozenset[str] = frozenset({
    ".py",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".sh",
    ".md",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
    ".cs",
    ".rb",
    ".php",
    ".swift",
    ".sql",
    ".css",
    ".scss",
    ".html",
    ".vue",
    ".svelte",
})

IGNORED_MTIME_DIRS: frozenset[str] = frozenset({
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".venv",
    "venv",
    "env",
    ".env",
    ".agents",
    ".claude",
    "node_modules",
    "dist",
    "build",
    ".tox",
    ".nox",
    ".eggs",
    "target",
    ".next",
    ".nuxt",
    "vendor",
    ".hypothesis",
    "htmlcov",
})

VERIFY_EXECUTABLES: frozenset[str] = frozenset({
    "pytest",
    "py.test",
    "unittest",
    "mypy",
    "flake8",
    "ruff",
    "vitest",
    "jest",
    "mocha",
    "cargo",
    "go",
    "mvn",
    "gradle",
    "npm",
    "pnpm",
    "yarn",
    "tox",
    "nox",
    "pylint",
    "pyright",
    "basedpyright",
})


def is_verification_command(command: str) -> bool:
    """Return True when command executes tests, linters, or static architecture checks."""
    lowered = command.strip().lower()
    if not lowered:
        return False
    for phrase in ("square check", "harness.cli.entrypoint check", "ruff check"):
        if phrase in lowered:
            return True
    try:
        tokens = shlex.split(lowered)
    except ValueError:
        tokens = lowered.split()
    for tok in tokens:
        if Path(tok).name in VERIFY_EXECUTABLES:
            return True
    return False


def _ensure_safe_session_dir(session_dir: Path) -> bool:
    """Ensure session_dir is an owned, non-symlink 0700 directory."""
    parent = session_dir.parent
    if session_dir.is_symlink() or (parent.is_symlink() and parent != Path("/tmp")):
        return False
    try:
        session_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        st = os.lstat(session_dir)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
        return False
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        return False
    if (st.st_mode & 0o077) != 0:
        try:
            os.chmod(session_dir, 0o700)
        except OSError:
            return False
    return True


def _is_safe_session_file(session_path: Path) -> bool:
    """Return True if session_path is absent or an owned regular non-symlink file."""
    if session_path.is_symlink():
        return False
    try:
        st = os.lstat(session_path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
        return False
    return not (hasattr(os, "getuid") and st.st_uid != os.getuid())


def scan_workspace_state(cwd: str) -> dict[str, int]:
    """Snapshot relative paths and mtime_ns of source/config files in cwd."""
    if not cwd or not Path(cwd).is_dir():
        return {}
    root = Path(cwd)
    inventory: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in IGNORED_MTIME_DIRS
            and not d.endswith(".egg-info")
            and not d.startswith(".venv")
        )
        cur_dir = Path(dirpath)
        for filename in sorted(filenames):
            if Path(filename).suffix.lower() not in SOURCE_EXTENSIONS:
                continue
            file_path = cur_dir / filename
            if file_path.is_symlink():
                continue
            try:
                inventory[file_path.relative_to(root).as_posix()] = (
                    file_path.stat().st_mtime_ns
                )
            except OSError:
                continue
    return inventory


def _parse_workspace_files(raw: Any) -> dict[str, int] | None:
    """Parse validated relative-path -> mtime_ns inventory from session payload."""
    if not isinstance(raw, Mapping):
        return None
    return {
        key: val
        for key, val in raw.items()
        if isinstance(key, str) and isinstance(val, int) and not isinstance(val, bool)
    }


def _has_workspace_edits_since(
    cwd: str,
    updated_at: float,
    expected_files: Mapping[str, int] | None = None,
    current_files: Mapping[str, int] | None = None,
) -> bool:
    """Return True if workspace files were added, deleted, or modified since baseline."""
    if not cwd or not Path(cwd).is_dir():
        return False
    observed = (
        dict(current_files) if current_files is not None else scan_workspace_state(cwd)
    )
    if expected_files is not None:
        return observed != dict(expected_files)
    if updated_at <= 0:
        return False
    return any((ns / 1_000_000_000.0) > updated_at for ns in observed.values())


def load_session_state(
    session_id: str,
    cwd: str = "",
    current_files: Mapping[str, int] | None = None,
) -> tuple[list[str], float | None, dict[str, int] | None]:
    """Load validated history and baseline metadata for a hook session."""
    if not session_id or not _ensure_safe_session_dir(SESSION_DIR):
        return [], None, None
    session_path = SESSION_DIR / f"{session_id}.json"
    if not session_path.exists() or not _is_safe_session_file(session_path):
        return [], None, None
    try:
        data = atomic_read_json(session_path)
    except (AtomicIOError, OSError):
        return [], None, None
    if not isinstance(data, dict):
        return [], None, None

    raw_ts = data.get("updated_at")
    session_ts = (
        float(raw_ts)
        if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool)
        else None
    )
    session_files = _parse_workspace_files(data.get("workspace_files"))
    if (session_ts is not None or session_files is not None) and _has_workspace_edits_since(
        cwd, session_ts or 0.0, expected_files=session_files, current_files=current_files
    ):
        save_session_history(session_id, ())
        return [], None, None

    raw_history = data.get("history")
    if not isinstance(raw_history, list):
        return [], None, None
    history = [item for item in raw_history if isinstance(item, str) and item.strip()]
    return (history, session_ts, session_files) if history else ([], None, None)


def load_session_history(session_id: str, cwd: str = "") -> list[str]:
    """Load recent verification command history for a hook session."""
    history, _, _ = load_session_state(session_id, cwd=cwd)
    return history


def save_session_history(
    session_id: str,
    history: Sequence[str],
    *,
    updated_at: float | None = None,
    workspace_files: Mapping[str, int] | None = None,
) -> None:
    """Persist bounded command history and baseline state atomically for a hook session."""
    if not session_id:
        return
    if not _ensure_safe_session_dir(SESSION_DIR):
        raise AtomicIOError(
            "Refusing unsafe hook session directory.",
            target_path=str(SESSION_DIR),
            action="write",
        )
    session_path = SESSION_DIR / f"{session_id}.json"
    if not _is_safe_session_file(session_path):
        raise AtomicIOError(
            "Refusing symlink or unowned hook session file.",
            target_path=str(session_path),
            action="write",
        )
    payload: dict[str, Any] = {
        "history": list(history[-MAX_SESSION_HISTORY:]),
        "updated_at": float(updated_at) if updated_at is not None else time.time(),
    }
    if workspace_files is not None:
        payload["workspace_files"] = dict(workspace_files)
    try:
        atomic_write_json(session_path, payload)
        os.chmod(session_path, 0o600)
    except (AtomicIOError, OSError) as err:
        raise AtomicIOError(
            f"Failed to persist hook session history: {err}",
            target_path=str(session_path),
            action="write",
        ) from err
