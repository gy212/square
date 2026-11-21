"""Directory, test-module, and exclude-path classification rules for project scanning."""

from __future__ import annotations

import ast
from collections.abc import Sequence
import fnmatch

TEST_DIR_NAMES: frozenset[str] = frozenset(
    {"tests", "test", "testing", "unit_tests", "integration_tests"}
)

IGNORED_SCAN_DIRS: frozenset[str] = frozenset(
    {
        "__pycache__",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        ".env",
        "virtualenv",
        ".virtualenv",
        ".tox",
        ".nox",
        ".eggs",
        "site-packages",
        ".agents",
        ".claude",
        "node_modules",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
        "target",
        ".next",
        ".nuxt",
        "htmlcov",
        "vendor",
        "third_party",
        "migrations",
    }
)

_TEST_IMPORT_ROOTS: frozenset[str] = frozenset({"pytest", "_pytest", "unittest"})
_TEST_CASE_BASES: frozenset[str] = frozenset({"TestCase", "IsolatedAsyncioTestCase"})


def is_ignored_dir_name(name: str) -> bool:
    """Return True when a directory name belongs to built-in environment or build ignores."""
    return (
        name in IGNORED_SCAN_DIRS
        or name.endswith(".egg-info")
        or name.startswith(".venv")
    )


def is_test_filename(name: str) -> bool:
    """Return True when filename matches pytest test or conftest naming conventions."""
    return (
        name == "conftest.py"
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def has_test_definitions(tree: ast.AST) -> bool:
    """Return True when AST defines test functions, TestCase subclasses, or test imports."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".", 1)[0] in _TEST_IMPORT_ROOTS:
                    return True
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".", 1)[0] in _TEST_IMPORT_ROOTS:
                return True

    for stmt in getattr(tree, "body", ()):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if stmt.name.startswith("test_"):
                return True
        elif isinstance(stmt, ast.ClassDef):
            for base in stmt.bases:
                base_name = (
                    base.id
                    if isinstance(base, ast.Name)
                    else getattr(base, "attr", "")
                )
                if base_name in _TEST_CASE_BASES:
                    return True
            for member in stmt.body:
                if isinstance(
                    member, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and member.name.startswith("test_"):
                    return True
    return False


def is_test_module(rel_parts: Sequence[str], tree: ast.AST) -> bool:
    """Return True when a module resides in a test dir, is conftest.py, or defines tests."""
    if not rel_parts:
        return False
    if any(part in TEST_DIR_NAMES for part in rel_parts[:-1]):
        return True
    filename = rel_parts[-1]
    if filename == "conftest.py":
        return True
    if is_test_filename(filename):
        return has_test_definitions(tree)
    return False


def is_excluded_path(
    rel_posix: str,
    exclude_paths: Sequence[str],
    *,
    is_dir: bool = False,
) -> bool:
    """Return True when a project-relative POSIX path matches exclude_paths patterns."""
    norm = rel_posix.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    norm = norm.strip("/")
    if not exclude_paths or not norm or norm == ".":
        return False

    parts = norm.split("/")
    dir_parts = parts if is_dir else parts[:-1]

    for raw_pat in exclude_paths:
        pat = raw_pat.replace("\\", "/").strip()
        while pat.startswith("./"):
            pat = pat[2:]
        dir_only = pat.endswith("/")
        clean = pat.strip("/")
        if not clean:
            continue
        if dir_only:
            if "/" not in clean:
                if any(fnmatch.fnmatch(seg, clean) for seg in dir_parts):
                    return True
            elif any(
                fnmatch.fnmatch("/".join(dir_parts[: idx + 1]), clean)
                for idx in range(len(dir_parts))
            ):
                return True
        else:
            if (
                norm == clean
                or norm.startswith(f"{clean}/")
                or fnmatch.fnmatch(norm, clean)
            ):
                return True
            if "/" not in clean and any(fnmatch.fnmatch(seg, clean) for seg in parts):
                return True
    return False
