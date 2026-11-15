"""Crash-safe atomic file storage operations with fsync durability."""

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from harness.foundation.exceptions import AtomicIOError


def atomic_write_text(
    path: Path | str,
    content: str,
    encoding: str = "utf-8",
    make_parents: bool = True,
) -> None:
    """Atomically write text content to a file with durability guarantees."""
    target_path = Path(path).resolve()
    if make_parents and not target_path.parent.exists():
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            raise AtomicIOError(
                f"Failed to create parent directory: {target_path.parent}",
                target_path=str(target_path),
                action="mkdir",
                details={"error": str(err)},
            ) from err

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding=encoding,
            dir=target_path.parent,
            prefix=f".{target_path.name}.tmp_",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(content)
            temp_file.flush()
            os.fsync(temp_file.fileno())

        os.replace(temp_path, target_path)
        temp_path = None
    except OSError as err:
        raise AtomicIOError(
            f"Atomic write failed for {target_path}: {err}",
            target_path=str(target_path),
            action="write",
            details={"error": str(err)},
        ) from err
    finally:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


def atomic_read_text(
    path: Path | str,
    encoding: str = "utf-8",
) -> str:
    """Read full text content from a file safely."""
    target_path = Path(path)
    if not target_path.exists():
        raise FileNotFoundError(f"File not found: {target_path}")

    try:
        return target_path.read_text(encoding=encoding)
    except (OSError, UnicodeDecodeError) as err:
        raise AtomicIOError(
            f"Failed to read file {target_path}: {err}",
            target_path=str(target_path),
            action="read",
            details={"error": str(err)},
        ) from err


def atomic_write_json(
    path: Path | str,
    data: Any,
    indent: int = 2,
    encoding: str = "utf-8",
    make_parents: bool = True,
) -> None:
    """Serialize data to JSON and atomically write to disk."""
    try:
        serialized = json.dumps(data, indent=indent, ensure_ascii=False)
    except (TypeError, ValueError) as err:
        raise AtomicIOError(
            f"Failed to serialize JSON for {path}: {err}",
            target_path=str(path),
            action="serialize",
            details={"error": str(err)},
        ) from err

    atomic_write_text(
        path=path,
        content=serialized,
        encoding=encoding,
        make_parents=make_parents,
    )


def atomic_read_json(
    path: Path | str,
    encoding: str = "utf-8",
) -> Any:
    """Read and parse JSON from a file."""
    content = atomic_read_text(path=path, encoding=encoding)
    try:
        return json.loads(content)
    except json.JSONDecodeError as err:
        raise AtomicIOError(
            f"Failed to decode JSON from {path}: {err}",
            target_path=str(path),
            action="deserialize",
            details={"error": str(err)},
        ) from err
