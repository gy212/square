"""Repository-relative location, URI, PR header, and inline text sanitizer for review reports."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import re

from harness.adjudication.diff_inspector import split_diff_blocks
from harness.foundation.types import BladeResult

_LINE_ANCHOR_PART = r"(?:#L\d+(?:-L?\d+)?|:\d+(?::\d+)?)"
_LOCATION_PATH_RE = re.compile(
    rf"`([\w.\-/]+(?:/[\w.\-/]*|\.[A-Za-z][A-Za-z0-9]{{0,7}})(?:{_LINE_ANCHOR_PART})?)`"
    rf"|(?<![A-Za-z0-9_./\-])([A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)+\.[A-Za-z][A-Za-z0-9]{{0,7}}(?:{_LINE_ANCHOR_PART})?)(?![A-Za-z0-9_./\-])"
)
_PR_NUMBER_RE = re.compile(
    r"^(?:PR\s*[-#]?\s*|#)?([1-9]\d*)(?:(\s+.*))?$", re.IGNORECASE
)
_COLON_LINE_RE = re.compile(r":(\d+)(?::\d+)?$")
_INLINE_ANCHOR_RE = re.compile(r"^(#L\d+(?:-L?\d+)?|:\d+(?::\d+)?)")
_FILE_URI_LINK_RE = re.compile(r"\[([^\]]+)\]\(file://[^)]+\)", re.IGNORECASE)
_FILE_URI_RAW_RE = re.compile(r"file://(?:/+)?([^\s)\]`\"'>,;，。；：！？、）】》”’]+)", re.IGNORECASE)
_FILE_URI_BARE_SCHEME_RE = re.compile(r"file:///*", re.IGNORECASE)
_URI_ANCHOR_RE = re.compile(r"^(.*?)(#L\d+(?:-L?\d+)?|:\d+(?::\d+)?)$")
_HOME_USER_PREFIX_RE = re.compile(r"^(?:[A-Za-z]:/)?(?:home|Users)/[^/]+/(.+)$")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:/(.+)$")
_KNOWN_TOP_DIRS: frozenset[str] = frozenset(
    {"harness", "src", "tests", "test", "docs", "specs", "pkg", "app", "lib", "core", "ui", "cli", "config", "scripts"}
)


def collapse_inline_text(text: str) -> str:
    """Collapse multiline whitespace into a single clean inline Markdown line."""
    return " ".join(text.split())


def _relativize_uri_path(
    raw_path: str,
    *,
    repo_root: str | Path | None = None,
    diff_paths: Sequence[str] = (),
) -> str:
    """Convert an extracted file:// URI path into a clean repo-relative path."""
    cleaned = raw_path.replace("\\", "/")
    if cleaned.lower().startswith("localhost/"):
        cleaned = cleaned[len("localhost/") :]
    anchor = ""
    if (anchor_match := _URI_ANCHOR_RE.match(cleaned)) and anchor_match.group(1):
        cleaned, anchor = anchor_match.group(1), anchor_match.group(2)

    candidate = cleaned.lstrip("/")
    abs_candidate = f"/{candidate}"
    if repo_root is not None:
        raw_root = str(repo_root).replace("\\", "/").rstrip("/")
        resolved_root = str(Path(repo_root).resolve()).replace("\\", "/").rstrip("/")
        for prefix in dict.fromkeys(p for p in (resolved_root, raw_root) if p):
            norm_prefix = prefix.lstrip("/")
            for target in (abs_candidate, candidate):
                if target.startswith(f"{prefix}/"):
                    return f"{target[len(prefix) + 1 :]}{anchor}"
                if norm_prefix and target.startswith(f"{norm_prefix}/"):
                    return f"{target[len(norm_prefix) + 1 :]}{anchor}"

    norm_diffs = sorted(
        {p.strip().replace("\\", "/").lstrip("./") for p in diff_paths if p and p.strip()},
        key=len,
        reverse=True,
    )
    for dp in norm_diffs:
        if candidate == dp or candidate.endswith(f"/{dp}"):
            return f"{dp}{anchor}"
    cwd_prefix = str(Path.cwd().resolve()).replace("\\", "/").rstrip("/")
    if cwd_prefix and abs_candidate.startswith(f"{cwd_prefix}/"):
        return f"{abs_candidate[len(cwd_prefix) + 1 :]}{anchor}"
    if (home_match := _HOME_USER_PREFIX_RE.match(candidate)) and home_match.group(1):
        after_user = home_match.group(1)
        parts = after_user.split("/")
        if len(parts) >= 3 and parts[0] not in _KNOWN_TOP_DIRS and parts[1] in _KNOWN_TOP_DIRS:
            return f"{'/'.join(parts[1:])}{anchor}"
        return f"{after_user}{anchor}"
    if (drive_match := _DRIVE_PREFIX_RE.match(candidate)) and drive_match.group(1):
        return f"{drive_match.group(1)}{anchor}"
    return f"{candidate}{anchor}"


def sanitize_file_uris(
    text: str,
    *,
    repo_root: str | Path | None = None,
    diff_paths: Sequence[str] = (),
) -> str:
    """Replace any local file:// links or bare schemes (case-insensitive) with clean text."""
    no_links = _FILE_URI_LINK_RE.sub(r"`\1`", text)
    no_paths = _FILE_URI_RAW_RE.sub(
        lambda m: _relativize_uri_path(m.group(1), repo_root=repo_root, diff_paths=diff_paths),
        no_links,
    )
    return _FILE_URI_BARE_SCHEME_RE.sub("本地文件协议", no_paths)


def normalize_p2_suggestions(
    p2_suggestions: Sequence[str],
    *,
    repo_root: str | Path | None = None,
    diff_paths: Sequence[str] = (),
) -> tuple[str, ...]:
    """Sanitize file:// URIs, collapse multiline text, and deduplicate non-empty P2 items."""
    return tuple(
        dict.fromkeys(
            cleaned
            for item in p2_suggestions
            if (
                cleaned := collapse_inline_text(
                    sanitize_file_uris(item, repo_root=repo_root, diff_paths=diff_paths)
                )
            )
        )
    )


def resolve_pr_header(review_target: str) -> tuple[str, str]:
    """Resolve H1 title and 审查对象 text from an optional PR identifier."""
    cleaned = collapse_inline_text(review_target)
    if not cleaned:
        return "# PR 审查报告", "本地变更"
    if match := _PR_NUMBER_RE.match(cleaned):
        pr_num = match.group(1)
        extra = (match.group(2) or "").strip()
        target = f"PR #{pr_num} {extra}" if extra else f"PR #{pr_num}"
        return f"# PR #{pr_num} 审查报告", target
    return "# PR 审查报告", cleaned


def _is_path_boundary_char(ch: str, adjacent_path_ch: str) -> bool:
    """Return True when ch acts as a valid delimiter next to adjacent_path_ch."""
    if ch in "_./-" or (ch.isascii() and ch.isalnum()):
        return False
    return not (not adjacent_path_ch.isascii() and ch.isalnum())


def _normalize_location(raw: str) -> str:
    """Normalize :lineno[:col] suffix to #Llineno while preserving #L anchors."""
    return _COLON_LINE_RE.sub(r"#L\1", raw.strip())


def _strip_location_anchor(loc: str) -> str:
    """Return path portion without trailing #L... or :line anchor."""
    match = _URI_ANCHOR_RE.match(loc)
    return match.group(1) if match and match.group(1) else loc


def append_location(extracted: list[str], candidate: str) -> None:
    """Append normalized path location, upgrading bare path entries when line info arrives."""
    norm = _normalize_location(candidate)
    if not norm or norm in extracted:
        return
    base = _strip_location_anchor(norm)
    if base == norm:
        if any(_strip_location_anchor(ext) == base for ext in extracted):
            return
        extracted.append(norm)
        return
    if base in extracted:
        extracted[extracted.index(base)] = norm
        return
    extracted.append(norm)


def _extract_diff_path_locations(text: str, diff_path: str) -> list[str]:
    """Extract all valid boundary mentions of diff_path along with any trailing line anchor."""
    if not diff_path or diff_path not in text:
        return []
    found: list[str] = []
    start, path_len, text_len = 0, len(diff_path), len(text)
    while (idx := text.find(diff_path, start)) != -1:
        left_ok = idx == 0 or _is_path_boundary_char(text[idx - 1], diff_path[0])
        right_idx = idx + path_len
        right_ok = right_idx == text_len or _is_path_boundary_char(text[right_idx], diff_path[-1])
        if left_ok and right_ok:
            anchor_match = _INLINE_ANCHOR_RE.match(text[right_idx:])
            anchor = anchor_match.group(1) if anchor_match else ""
            append_location(found, f"{diff_path}{anchor}")
        start = idx + 1
    return found


def extract_blade_paths(
    blade: BladeResult,
    pr_diff: str,
    *,
    repo_root: str | Path | None = None,
    diff_paths: Sequence[str] = (),
) -> list[str]:
    """Extract concrete repo-relative file paths (preserving line anchors) from diagnostics."""
    diff_files = (
        list(diff_paths)
        if diff_paths
        else list(dict.fromkeys(p for p, _ in split_diff_blocks(pr_diff) if p))
    )
    sorted_diff_files = sorted(diff_files, key=len, reverse=True)
    extracted: list[str] = []
    for text in (blade.fatal_cause or "", *blade.observations):
        clean_text = sanitize_file_uris(text, repo_root=repo_root, diff_paths=diff_files)
        for match in _LOCATION_PATH_RE.finditer(clean_text):
            if backticked := (match.group(1) or "").strip():
                append_location(extracted, backticked)
        for diff_path in sorted_diff_files:
            for loc in _extract_diff_path_locations(clean_text, diff_path):
                append_location(extracted, loc)
        for match in _LOCATION_PATH_RE.finditer(clean_text):
            if bare := (match.group(2) or "").strip():
                append_location(extracted, bare)
    if extracted:
        return extracted
    return [diff_files[0]] if len(diff_files) == 1 else []
