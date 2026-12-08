"""Session history persistence, file locking, and workspace mtime tracking for lifecycle hooks."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
import logging
import os
from pathlib import Path
import stat
import threading
import time
from typing import Any

from harness.foundation.atomic_io import atomic_read_json, atomic_write_json
from harness.foundation.exceptions import AtomicIOError
from harness.perception.shell_parser import (
    CommandInvocation,
    extract_python_module,
    is_python_executable,
    iter_command_invocations,
    normalize_executable_name,
)

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

_logger = logging.getLogger(__name__)


def _resolve_default_session_dir() -> Path | None:
    """Resolve default hook session directory under HOME, returning None when unavailable."""
    try:
        return Path.home() / ".cache" / "square" / "hook_sessions"
    except RuntimeError as err:
        _logger.debug("Home directory unavailable for hook sessions: %s", err)
        return None


_DEFAULT_SESSION_DIR: Path | None = _resolve_default_session_dir()
SESSION_DIR: Path | None = _DEFAULT_SESSION_DIR
MAX_SESSION_HISTORY = 20

SOURCE_EXTENSIONS: frozenset[str] = frozenset({
    ".py",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".sh",
    ".md",
    ".txt",
    ".ini",
    ".cfg",
    ".env",
    ".xml",
    ".csv",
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

_DIRECT_VERIFY_COMMANDS: frozenset[str] = frozenset({
    "pytest",
    "py.test",
    "unittest",
    "mypy",
    "flake8",
    "vitest",
    "jest",
    "mocha",
    "tox",
    "nox",
    "pylint",
    "pyright",
    "basedpyright",
    "eslint",
})

_SUBCOMMAND_VERIFY_COMMANDS: dict[str, frozenset[str]] = {
    "square": frozenset({"check"}),
    "harness": frozenset({"check"}),
    "ruff": frozenset({"check"}),
    "go": frozenset({"test", "vet"}),
    "cargo": frozenset({"test", "check", "clippy"}),
    "npm": frozenset({"test", "lint"}),
    "pnpm": frozenset({"test", "lint"}),
    "yarn": frozenset({"test", "lint"}),
    "mvn": frozenset({"test", "verify", "check"}),
    "mvnw": frozenset({"test", "verify", "check"}),
    "gradle": frozenset({"test", "verify", "check"}),
    "gradlew": frozenset({"test", "verify", "check"}),
}

_VALUE_OPTIONS_BY_CMD: dict[str, frozenset[str]] = {
    "square": frozenset({"-c", "--config"}),
    "harness": frozenset({"-c", "--config"}),
    "ruff": frozenset({"-c", "--config"}),
    "cargo": frozenset({"--manifest-path", "--target", "--color"}),
    "npm": frozenset({"-c", "--prefix"}),
    "pnpm": frozenset({"-c", "--dir", "--filter"}),
    "yarn": frozenset({"--cwd"}),
    "mvn": frozenset({"-f", "--file", "-s", "--settings"}),
    "mvnw": frozenset({"-f", "--file", "-s", "--settings"}),
    "gradle": frozenset({"-p", "--project-dir", "-b", "--build-file", "-c", "--settings-file"}),
    "gradlew": frozenset({"-p", "--project-dir", "-b", "--build-file", "-c", "--settings-file"}),
}

VERIFY_EXECUTABLES: frozenset[str] = _DIRECT_VERIFY_COMMANDS | frozenset(_SUBCOMMAND_VERIFY_COMMANDS)


class _SessionLockState:
    """Per-lock-path reentrant lock and nesting depth tracker."""

    def __init__(self) -> None:
        self.rlock = threading.RLock()
        self.depth = 0


_LOCK_REGISTRY_GUARD = threading.Lock()
_SESSION_LOCKS: dict[Path, _SessionLockState] = {}


def _get_session_dir() -> Path | None:
    """Return active session directory, honoring monkeypatches and dynamic HOME."""
    if SESSION_DIR != _DEFAULT_SESSION_DIR:
        return SESSION_DIR
    return _resolve_default_session_dir()


def _is_valid_session_id(session_id: str) -> bool:
    """Return True when session_id is a non-empty single path component."""
    return bool(
        session_id
        and "/" not in session_id
        and "\\" not in session_id
        and session_id not in (".", "..")
    )


def _get_lock_state(lock_path: Path) -> _SessionLockState:
    """Return or create the per-process reentrant lock entry for lock_path."""
    with _LOCK_REGISTRY_GUARD:
        entry = _SESSION_LOCKS.get(lock_path)
        if entry is None:
            entry = _SessionLockState()
            _SESSION_LOCKS[lock_path] = entry
        return entry


@contextmanager
def _acquire_os_lock(session_dir: Path, lock_path: Path) -> Iterator[None]:
    """Acquire cross-process flock/msvcrt lock on lock_path, failing open on lock IO errors."""
    if (
        (fcntl is None and msvcrt is None)
        or not _ensure_safe_session_dir(session_dir)
        or not _is_safe_session_file(lock_path)
    ):
        yield
        return
    fd: int | None = None
    lock_file: Any = None
    try:
        flags = (
            os.O_RDWR
            | os.O_CREAT
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        fd = os.open(lock_path, flags, 0o600)
        lock_file = os.fdopen(fd, "r+b")
        fd = None
    except OSError as err:
        if fd is not None:
            try:
                os.close(fd)
            except OSError as close_err:
                _logger.debug("Ignoring lock fd close error for %s: %s", lock_path, close_err)
        _logger.debug("Lock file unavailable for %s, failing open: %s", lock_path, err)
        yield
        return

    with lock_file:
        try:
            if fcntl is not None:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            else:
                if lock_file.seek(0, 2) == 0:
                    lock_file.write(b"\0")
                    lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
        except OSError as err:
            _logger.debug("Cross-process lock failed for %s, failing open: %s", lock_path, err)
            yield
            return
        try:
            yield
        finally:
            try:
                if fcntl is not None:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                else:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError as err:
                _logger.debug("Cross-process unlock error for %s: %s", lock_path, err)


@contextmanager
def session_lock(session_id: str) -> Iterator[None]:
    """Acquire reentrant thread and cross-process lock for session_id, failing open on IO errors."""
    if not _is_valid_session_id(session_id):
        yield
        return
    session_dir = _get_session_dir()
    if session_dir is None:
        yield
        return
    lock_path = session_dir / f"{session_id}.json.lock"
    state = _get_lock_state(lock_path)
    with state.rlock:
        if state.depth > 0:
            state.depth += 1
            try:
                yield
            finally:
                state.depth -= 1
            return
        state.depth = 1
        try:
            with _acquire_os_lock(session_dir, lock_path):
                yield
        finally:
            state.depth = 0


def _extract_first_subcommand(args: Sequence[str], value_opts: frozenset[str]) -> tuple[str | None, list[str]]:
    """Return the first non-option subcommand token and the remaining tokens."""
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--":
            break
        if tok in value_opts:
            idx += 2
            continue
        if tok.startswith("-") or tok.startswith("+"):
            idx += 1
            continue
        return tok.lower(), list(args[idx + 1 :])
    return None, []


def _resolve_verify_tokens(tokens: Sequence[str]) -> list[str]:
    """Resolve unwrapped command tokens (including python -m modules) for verification checks."""
    if not tokens:
        return []
    if is_python_executable(tokens[0]):
        mod_info = extract_python_module(tokens)
        if mod_info is None:
            return []
        mod, rest = mod_info
        if mod == "harness.cli.entrypoint":
            return ["square", *rest]
        return [mod, *rest] if mod in VERIFY_EXECUTABLES else []
    return list(tokens)


def _is_verification_invocation(inv: CommandInvocation) -> bool:
    """Return True if a single unwrapped CommandInvocation executes a verification tool."""
    cmd_tokens = _resolve_verify_tokens(inv.tokens)
    if not cmd_tokens:
        return False
    head = normalize_executable_name(cmd_tokens[0])
    if head in _DIRECT_VERIFY_COMMANDS:
        return True
    allowed_subs = _SUBCOMMAND_VERIFY_COMMANDS.get(head)
    if allowed_subs is None:
        return False
    sub, rest = _extract_first_subcommand(
        cmd_tokens[1:], _VALUE_OPTIONS_BY_CMD.get(head, frozenset())
    )
    if sub is None:
        return False
    if head in ("npm", "pnpm", "yarn") and sub == "run":
        script_name, _ = _extract_first_subcommand(rest, frozenset())
        return script_name in allowed_subs
    return sub in allowed_subs


def is_verification_command(command: str) -> bool:
    """Return True when command executes tests, linters, or static architecture checks."""
    if not isinstance(command, str) or not command.strip():
        return False
    return any(_is_verification_invocation(inv) for inv in iter_command_invocations(command))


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
            ext = Path(filename).suffix.lower()
            if ext not in SOURCE_EXTENSIONS and not (
                ".env" in SOURCE_EXTENSIONS and filename.lower() == ".env"
            ):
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
    if not _is_valid_session_id(session_id):
        return [], None, None
    session_dir = _get_session_dir()
    if session_dir is None:
        return [], None, None
    with session_lock(session_id):
        if not _ensure_safe_session_dir(session_dir):
            return [], None, None
        session_path = session_dir / f"{session_id}.json"
        if not session_path.exists() or not _is_safe_session_file(session_path):
            return [], None, None
        try:
            data = atomic_read_json(session_path)
        except (AtomicIOError, OSError):
            return [], None, None
        if not isinstance(data, dict):
            return [], None, None

        raw_history = data.get("history")
        if not isinstance(raw_history, list):
            return [], None, None
        history = [item for item in raw_history if isinstance(item, str) and item.strip()]
        if not history:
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
            try:
                save_session_history(session_id, ())
            except (AtomicIOError, OSError) as err:
                _logger.debug(
                    "Failed to reset invalidated hook session %s: %s", session_id, err
                )
            return [], None, None

        return history, session_ts, session_files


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
    if not _is_valid_session_id(session_id):
        raise AtomicIOError(
            "Refusing invalid hook session identifier.",
            target_path=str(session_id),
            action="write",
        )
    session_dir = _get_session_dir()
    if session_dir is None:
        raise AtomicIOError(
            "Hook session directory is unavailable without a home directory.",
            target_path="~/.cache/square/hook_sessions",
            action="write",
        )
    with session_lock(session_id):
        if not _ensure_safe_session_dir(session_dir):
            raise AtomicIOError(
                "Refusing unsafe hook session directory.",
                target_path=str(session_dir),
                action="write",
            )
        session_path = session_dir / f"{session_id}.json"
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
