"""Idempotent project bootstrapper for Square constraint engineering integration."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from harness.cli.hook_installer import (
    PRE_COMMIT_TAG,
    build_hook_command,
    install_git_pre_commit,
    merge_antigravity_hooks,
    merge_claude_settings,
)
from harness.config.loader import load_config
from harness.config.schema import CaseConfig, GateConfig, ReviewConfig, RuleConfig
from harness.foundation.atomic_io import atomic_read_text, atomic_write_json, atomic_write_text
from harness.foundation.exceptions import ArchitectureViolationError, ConfigurationError
from harness.foundation.markdown_scan import scan_markdown_document, strip_inline_code_spans
from harness.rules.engine import RuleEngine, build_project_context
from harness.rules.ratchet import build_baseline, load_baseline, save_baseline

__all__ = [
    "EXCLUDED_PACKAGE_DIRS",
    "PRE_COMMIT_TAG",
    "SQUARE_MARKER_END",
    "SQUARE_MARKER_START",
    "build_hook_command",
    "detect_top_level_packages",
    "init_project",
]

EXCLUDED_PACKAGE_DIRS: frozenset[str] = frozenset({
    "tests", "test", "testing", "docs", ".git", ".venv", "venv", "env", ".env",
    ".agents", ".claude", "__pycache__", "node_modules", "dist", "build",
    ".tox", ".nox", ".eggs", "site-packages", ".pytest_cache", ".mypy_cache", ".ruff_cache",
})

SQUARE_MARKER_START = "<!-- square:start -->"
SQUARE_MARKER_END = "<!-- square:end -->"
_RESIDENT_SPEC_FILES: tuple[str, ...] = (
    "specs/engineering_contract.md",
    "specs/communication_contract.md",
)
_WORKFLOW_TITLE_RULE = (
    "标题统一为 `<type>(<scope>): <简体中文描述>`（分阶段 PR 附 `(#<Issue编号>, k/N)`），"
    "冒号后中文描述正文 `<= 35` 字（不含前缀与分阶段后缀）；Commit / PR 的 `<type>` 限 7 类："
    "`feat` / `fix` / `refactor` / `perf` / `docs` / `test` / `chore`（Issue 用 `bug` 替代 `fix`）。"
)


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
    rules_dict["atomic_io_allowed_paths"] = (
        ["harness/foundation/atomic_io.py"] if is_square_repo else []
    )
    rules_dict["subprocess_allowed_paths"] = (
        ["harness/cli/", "tests/"] if is_square_repo else []
    )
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
        "- **`R-ALIGNMENT` / `R-COMM` 清晰对齐与平视沟通**：需求含糊或架构受阻先对齐，获得明确授权后连续推进至落地不碎步索权；沟通直给结论、能一句话说清绝不写成论文模板、用通顺短句与因果连接词、禁现拼黑话、空洞拍马与长篇检讨戏（允许带依据的共鸣与半句干脆认错）；禁模糊免责与软性叠甲，盲区须实写“已验事实 + 具体未覆盖边界”；发现方案缺陷时锚定条件直指后果与替代做法，受阻时先用人话讲清卡点（有分叉给利弊与推荐，纯缺权限/配置直说缺项，触发熔断必附最小反例）。",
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

    for raw_with_eol, scanned in zip(
        existing.splitlines(keepends=True), scan_markdown_document(existing)
    ):
        if not scanned.in_fence:
            stripped = scanned.raw.strip()
            if stripped == SQUARE_MARKER_START:
                starts.append(offset)
            elif stripped == SQUARE_MARKER_END:
                ends.append((offset, offset + len(raw_with_eol.rstrip("\r\n"))))
            else:
                unquoted = strip_inline_code_spans(stripped)
                if SQUARE_MARKER_START in unquoted or SQUARE_MARKER_END in unquoted:
                    raise ConfigurationError(
                        f"Inline Square guidance marker is not on its own line in {file_path}",
                        path=str(file_path),
                    )
        offset += len(raw_with_eol)

    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0][0]:
        raise ConfigurationError(
            f"Malformed or unbalanced Square guidance markers in {file_path}",
            path=str(file_path),
        )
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
            raise ConfigurationError(
                f"Broken or cyclic symlink for managed doc: {file_path}",
                path=str(file_path),
            ) from err
        if not resolved.is_relative_to(resolved_root):
            raise ConfigurationError(
                f"Refusing symlink escaping repository root: {file_path} -> {resolved}",
                path=str(file_path),
            )
        if not resolved.is_file():
            raise ConfigurationError(
                f"Managed doc symlink target is not a file: {file_path} -> {resolved}",
                path=str(file_path),
            )
        if forbidden_alias_target is not None and resolved == forbidden_alias_target.resolve():
            raise ConfigurationError(
                f"Refusing reverse symlink from {file_path.name} to {forbidden_alias_target.name}",
                path=str(file_path),
            )
        if ssot_alias_target is not None and resolved == ssot_alias_target.resolve():
            return "unchanged"
    elif file_path.exists() and not file_path.is_file():
        raise ConfigurationError(
            f"Managed doc path is not a regular file: {file_path}",
            path=str(file_path),
        )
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


def _is_valid_resident_spec(resolved_root: Path, rel_path: str) -> bool:
    """Return True when rel_path is a non-empty UTF-8 regular file inside resolved_root."""
    try:
        candidate = resolved_root / rel_path
        if not candidate.is_file():
            return False
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(resolved_root) or not resolved.is_file():
            return False
        return bool(resolved.read_text(encoding="utf-8").strip())
    except (OSError, RuntimeError, UnicodeDecodeError):
        return False


def _has_full_specs(root: Path) -> bool:
    """Return True when root provides both non-empty resident specs/ contracts inside repo root."""
    try:
        resolved_root = root.resolve()
    except (OSError, RuntimeError):
        return False
    return all(_is_valid_resident_spec(resolved_root, rel) for rel in _RESIDENT_SPEC_FILES)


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
    root: Path, explicit_layers: Sequence[str] | None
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
    agents_block = _render_square_specs_pointer_block() if _has_full_specs(root) else None

    files_status: dict[str, str] = {
        ".harness.json": _write_harness_config(
            root, project_name, allowed_layers, force, is_square_repo=is_square
        ),
        "AGENTS.md": _inject_markdown_guidance(
            root / "AGENTS.md",
            block=agents_block,
            repo_root=root,
            forbidden_alias_target=root / "CLAUDE.md",
        ),
        "CLAUDE.md": _inject_markdown_guidance(
            root / "CLAUDE.md",
            block=_render_claude_pointer_block(),
            repo_root=root,
            ssot_alias_target=root / "AGENTS.md",
        ),
        ".agents/hooks.json": merge_antigravity_hooks(root, portable=True, python_bin=python_bin),
        ".claude/settings.json": merge_claude_settings(root, portable=True, python_bin=python_bin),
    }

    git_result = install_git_pre_commit(root, force, python_bin=python_bin)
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
