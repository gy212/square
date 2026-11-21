"""Safe configuration file loader for project customization."""

import json
from pathlib import Path
from typing import Any, Sequence

from harness.config.schema import (
    CaseConfig,
    GateConfig,
    HarnessConfig,
    ReviewConfig,
    RuleConfig,
    validate_config,
)
from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import BladeType

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]

_DEFAULT_CONFIG_FILENAMES: tuple[str, ...] = (
    ".harness.yaml",
    ".harness.yml",
    "harness.yaml",
    "harness.yml",
    ".harness.json",
    "harness.json",
)
_ALLOWED_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    {"version", "project_name", "rules", "gates", "review", "cases"}
)


def _convert_blades(blades_input: Any, path_str: str) -> tuple[BladeType, ...]:
    """Convert input blade representations into validated BladeType tuples."""
    if not isinstance(blades_input, (list, tuple)):
        raise ConfigurationError(
            f"active_blades must be a list or tuple, got {type(blades_input).__name__}",
            path=path_str,
            key="review.active_blades",
        )
    converted: list[BladeType] = []
    for item in blades_input:
        if isinstance(item, BladeType):
            converted.append(item)
        elif isinstance(item, str):
            try:
                converted.append(BladeType(item))
            except ValueError as err:
                raise ConfigurationError(
                    f"Unknown blade type: {item}",
                    path=path_str,
                    key="review.active_blades",
                    details={"error": str(err)},
                ) from err
        else:
            raise ConfigurationError(
                f"Blade item must be str or BladeType, got {type(item).__name__}",
                path=path_str,
                key="review.active_blades",
            )
    return tuple(converted)


def _convert_str_sequence(
    raw_val: Any,
    field_name: str,
    path_str: str,
) -> tuple[str, ...]:
    """Validate and convert an input sequence into a tuple of non-empty strings."""
    if not isinstance(raw_val, (list, tuple)):
        raise ConfigurationError(
            f"{field_name} must be a list or tuple of strings, got {type(raw_val).__name__}",
            path=path_str,
            key=field_name,
        )
    result: list[str] = []
    for idx, item in enumerate(raw_val):
        if not isinstance(item, str) or not item.strip():
            raise ConfigurationError(
                f"Each item in {field_name} must be a non-empty string, got {item!r} at index {idx}",
                path=path_str,
                key=field_name,
            )
        result.append(item)
    return tuple(result)


def _extract_sub_dict(
    data: dict[str, Any],
    key: str,
    path_str: str,
) -> dict[str, Any]:
    """Extract a dictionary sub-section, validating that it is a mapping."""
    val = data.get(key)
    if val is None:
        return {}
    if not isinstance(val, dict):
        raise ConfigurationError(
            f"'{key}' section must be a dictionary/mapping, got {type(val).__name__}",
            path=path_str,
            key=key,
        )
    return dict(val)


def _parse_identity(data: dict[str, Any], path_str: str) -> tuple[str, str]:
    """Validate and extract version and project_name strings."""
    version = "1.0.0"
    if "version" in data:
        raw_version = data["version"]
        if raw_version is None:
            raise ConfigurationError(
                "version cannot be null", path=path_str, key="version"
            )
        if not isinstance(raw_version, (str, int, float)):
            raise ConfigurationError(
                f"version must be a string, got {type(raw_version).__name__}",
                path=path_str,
                key="version",
            )
        version = str(raw_version)

    project_name = "default"
    if "project_name" in data:
        raw_project_name = data["project_name"]
        if raw_project_name is None:
            raise ConfigurationError(
                "project_name cannot be null", path=path_str, key="project_name"
            )
        if not isinstance(raw_project_name, str):
            raise ConfigurationError(
                f"project_name must be a string, got {type(raw_project_name).__name__}",
                path=path_str,
                key="project_name",
            )
        project_name = raw_project_name

    return version, project_name


def _detect_circular_references(
    obj: Any,
    visited: set[int] | None = None,
    path_str: str = "",
) -> None:
    """Detect circular references in nested dictionaries/lists to prevent infinite loops."""
    if not isinstance(obj, (dict, list, tuple)):
        return
    if visited is None:
        visited = set()
    obj_id = id(obj)
    if obj_id in visited:
        raise ConfigurationError(
            "Circular YAML anchor reference detected in configuration.",
            path=path_str,
        )
    current_visited = visited | {obj_id}
    if isinstance(obj, dict):
        for val in obj.values():
            _detect_circular_references(val, current_visited, path_str)
    else:
        for item in obj:
            _detect_circular_references(item, current_visited, path_str)


def _build_config_from_dict(data: dict[str, Any], path_str: str) -> HarnessConfig:
    """Build and validate HarnessConfig from a raw dictionary."""
    if not isinstance(data, dict):
        raise ConfigurationError(
            f"Configuration root must be a mapping/dict, got {type(data).__name__}",
            path=path_str,
        )

    _detect_circular_references(data, path_str=path_str)

    unknown_keys = sorted(str(k) for k in data if k not in _ALLOWED_TOP_LEVEL_KEYS)
    if unknown_keys:
        raise ConfigurationError(
            f"Unknown top-level configuration key(s): {', '.join(unknown_keys)}",
            path=path_str,
            key=unknown_keys[0],
        )

    version, project_name = _parse_identity(data, path_str)

    rules_dict = _extract_sub_dict(data, "rules", path_str)
    for seq_key in (
        "allowed_layers",
        "atomic_io_allowed_paths",
        "subprocess_allowed_paths",
        "exclude_paths",
    ):
        if seq_key in rules_dict:
            rules_dict[seq_key] = _convert_str_sequence(
                rules_dict[seq_key], f"rules.{seq_key}", path_str
            )

    gates_dict = _extract_sub_dict(data, "gates", path_str)
    for seq_key in (
        "fast_path_extensions",
        "fast_path_patterns",
        "strict_gate_extensions",
    ):
        if seq_key in gates_dict:
            gates_dict[seq_key] = _convert_str_sequence(
                gates_dict[seq_key], f"gates.{seq_key}", path_str
            )

    review_dict = _extract_sub_dict(data, "review", path_str)
    if "active_blades" in review_dict:
        review_dict["active_blades"] = _convert_blades(
            review_dict["active_blades"], path_str
        )

    cases_dict = _extract_sub_dict(data, "cases", path_str)

    try:
        config = HarnessConfig(
            version=version,
            project_name=project_name,
            rules=RuleConfig(**rules_dict),
            gates=GateConfig(**gates_dict),
            review=ReviewConfig(**review_dict),
            cases=CaseConfig(**cases_dict),
        )
    except (TypeError, ValueError) as err:
        raise ConfigurationError(
            f"Malformed configuration fields: {err}",
            path=path_str,
            details={"error": str(err)},
        ) from err

    try:
        validate_config(config)
    except ConfigurationError:
        raise
    except (TypeError, ValueError) as err:
        raise ConfigurationError(
            f"Configuration validation failed: {err}",
            path=path_str,
            details={"error": str(err)},
        ) from err

    return config


def load_config_from_str(content: str, format_hint: str = "json") -> HarnessConfig:
    """Parse and validate configuration directly from a string."""
    fmt = format_hint.lower()
    if fmt in ("json",):
        try:
            data = json.loads(content)
        except json.JSONDecodeError as err:
            raise ConfigurationError(
                f"JSON parse error: {err}",
                details={"error": str(err)},
            ) from err
    elif fmt in ("yaml", "yml"):
        if yaml is None:
            try:
                data = json.loads(content)
            except json.JSONDecodeError as err:
                raise ConfigurationError(
                    "YAML support requires PyYAML package",
                    details={"error": str(err)},
                ) from err
        else:
            try:
                data = yaml.safe_load(content)
                if data is None:
                    data = {}
            except yaml.YAMLError as err:
                raise ConfigurationError(
                    f"YAML parse error: {err}",
                    details={"error": str(err)},
                ) from err
    else:
        raise ConfigurationError(f"Unsupported format hint: {format_hint}")

    return _build_config_from_dict(data, path_str="<string>")


def _iter_ancestor_dirs(start_dir: Path) -> list[Path]:
    """Return start_dir and ancestor directories up to the .git repository boundary or root."""
    resolved = start_dir.resolve()
    if resolved.is_file():
        resolved = resolved.parent
    dirs: list[Path] = []
    for candidate in (resolved, *resolved.parents):
        dirs.append(candidate)
        if (candidate / ".git").exists():
            break
    return dirs


def discover_config_file(
    start_dirs: Sequence[Path | str] | Path | str | None = None,
) -> Path | None:
    """Search candidate directories and their ancestors up to repo root for a config file."""
    if start_dirs is None:
        raw_dirs: list[Path | str] = [Path.cwd()]
    elif isinstance(start_dirs, (str, Path)):
        raw_dirs = [start_dirs]
    else:
        raw_dirs = list(start_dirs)

    seen: set[Path] = set()
    for raw in raw_dirs:
        base = Path(raw)
        if not base.exists():
            continue
        for directory in _iter_ancestor_dirs(base):
            if directory in seen:
                continue
            seen.add(directory)
            for filename in _DEFAULT_CONFIG_FILENAMES:
                candidate = directory / filename
                if candidate.is_file():
                    return candidate
    return None


def resolve_config_relative_path(
    raw_path: str,
    *,
    start_dir: Path | None = None,
    config_path: Path | None = None,
) -> Path:
    """Resolve a config-relative path against explicit config, discovered config, or repo root."""
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate

    base_start = Path(start_dir) if start_dir is not None else Path.cwd()
    if config_path is not None:
        base_dir = Path(config_path).resolve().parent
    else:
        discovered = discover_config_file(base_start)
        if discovered is not None:
            base_dir = discovered.resolve().parent
        else:
            ancestors = _iter_ancestor_dirs(base_start)
            git_root = next(
                (directory for directory in ancestors if (directory / ".git").exists()),
                None,
            )
            base_dir = git_root if git_root is not None else ancestors[0]

    return base_dir / candidate


def load_config(
    path: str | Path | None = None,
    search_dirs: Sequence[Path | str] | Path | str | None = None,
) -> HarnessConfig:
    """Load, parse, and validate Harness configuration from disk or defaults."""
    if path is None:
        discovered = discover_config_file(search_dirs)
        if discovered is not None:
            return load_config(discovered)
        return HarnessConfig()

    try:
        target_path = Path(path).resolve()
        if not target_path.exists() or not target_path.is_file():
            raise ConfigurationError(
                f"Configuration file not found: {target_path}",
                path=str(target_path),
            )
    except ConfigurationError:
        raise
    except (OSError, RuntimeError) as err:
        raise ConfigurationError(
            f"Cannot resolve configuration path {path}: {err}",
            path=str(path),
            details={"error": str(err)},
        ) from err

    try:
        raw_text = target_path.read_text(encoding="utf-8")
    except OSError as err:
        raise ConfigurationError(
            f"Failed to read configuration file {target_path}: {err}",
            path=str(target_path),
            details={"error": str(err)},
        ) from err

    suffix = target_path.suffix.lower()
    if suffix in (".yaml", ".yml"):
        if yaml is None:
            try:
                data = json.loads(raw_text)
            except json.JSONDecodeError as err:
                raise ConfigurationError(
                    "PyYAML is required to parse YAML configuration files",
                    path=str(target_path),
                    details={"error": str(err)},
                ) from err
        else:
            try:
                data = yaml.safe_load(raw_text)
                if data is None:
                    data = {}
            except yaml.YAMLError as err:
                raise ConfigurationError(
                    f"YAML parsing error in {target_path}: {err}",
                    path=str(target_path),
                    details={"error": str(err)},
                ) from err
    else:
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as err:
            raise ConfigurationError(
                f"JSON parsing error in {target_path}: {err}",
                path=str(target_path),
                details={"error": str(err)},
            ) from err

    return _build_config_from_dict(data, path_str=str(target_path))
