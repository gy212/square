"""CLI execution orchestrator for repository-grounded review and trophy case commands."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sys

from harness.adjudication.baseline_modeler import AdjudicationEngine
from harness.adjudication.diff_inspector import split_diff_blocks
from harness.cases.models import case_to_dict
from harness.cases.registry import CaseRegistry
from harness.config.loader import load_config, resolve_config_relative_path
from harness.config.schema import HarnessConfig, ReviewConfig, validate_config
from harness.foundation.atomic_io import atomic_write_text
from harness.foundation.exceptions import (
    AdjudicationError,
    AtomicIOError,
    CaseRegistryError,
    ConfigurationError,
)
from harness.foundation.types import (
    AdjudicationReport,
    AntiPatternCase,
    BadMotivationType,
    ReviewContext,
    Verdict,
)


def _safe_is_file(path: Path) -> bool:
    """Return True when path is an existing file without raising on overly long strings."""
    try:
        return path.is_file()
    except OSError:
        return False


def _load_task_content(task_spec: str) -> str:
    """Load task specification text from file path or inline string."""
    if "\n" not in task_spec and len(task_spec) < 4096:
        candidate = Path(task_spec)
        if _safe_is_file(candidate):
            return candidate.read_text(encoding="utf-8")
    return task_spec


def _load_diff_content(diff: str) -> tuple[str, Path | None] | int:
    """Load diff text from path or inline string, returning exit code 2 on missing file."""
    diff_raw = diff.strip()
    is_single_line = "\n" not in diff_raw and len(diff) < 4096
    looks_like_path = is_single_line and (
        "/" in diff_raw
        or "\\" in diff_raw
        or diff_raw.endswith((".diff", ".patch", ".txt"))
    )
    if looks_like_path:
        diff_path = Path(diff)
        if not _safe_is_file(diff_path):
            sys.stderr.write(f"Error: Diff file '{diff}' does not exist.\n")
            return 2
        return diff_path.read_text(encoding="utf-8"), diff_path.resolve()

    if is_single_line:
        diff_path = Path(diff)
        if _safe_is_file(diff_path):
            return diff_path.read_text(encoding="utf-8"), diff_path.resolve()

    return diff, None


def _find_repo_ancestor(start_dir: Path) -> Path | None:
    """Walk upward from start_dir for the nearest .git or .harness.json root."""
    resolved = start_dir.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / ".git").exists() or (candidate / ".harness.json").is_file():
            return candidate
    return None


def _auto_detect_repo_root(diff_content: str, diff_file_path: Path | None) -> Path | None:
    """Enable repo scanning only when diff file or at least one diff path belongs to cwd repo."""
    candidate = _find_repo_ancestor(Path.cwd())
    if candidate is None:
        return None
    if diff_file_path is not None and diff_file_path.is_relative_to(candidate):
        return candidate

    for rel_path, _ in split_diff_blocks(diff_content):
        if not rel_path or rel_path == "/dev/null":
            continue
        raw_p = Path(rel_path)
        if raw_p.is_absolute():
            continue
        resolved = (candidate / raw_p).resolve()
        if resolved.is_relative_to(candidate) and resolved.exists():
            return candidate
    return None


def _apply_review_overrides(
    config: HarnessConfig,
    *,
    llm_provider: str | None,
    llm_model: str | None,
    llm_base_url: str | None,
    llm_api_key_env: str | None,
) -> HarnessConfig:
    """Apply CLI LLM overrides to ReviewConfig and validate invariants."""
    updates: dict[str, str] = {}
    if llm_provider is not None:
        updates["llm_provider"] = llm_provider
    if llm_model is not None:
        updates["llm_model"] = llm_model
    if llm_base_url is not None:
        updates["llm_base_url"] = llm_base_url
    if llm_api_key_env is not None:
        updates["llm_api_key_env"] = llm_api_key_env

    if not updates:
        return config

    next_review: ReviewConfig = replace(config.review, **updates)
    next_config = replace(config, review=next_review)
    validate_config(next_config)
    return next_config


def _load_injected_cases(
    config: HarnessConfig,
    *,
    cases_db: str | None,
    base_dir: Path,
    config_path: str | Path | None = None,
) -> tuple[tuple[AntiPatternCase, ...], str]:
    """Load top N cases and few-shot prompt from registry when configured and present."""
    if cases_db:
        db_path = Path(cases_db).resolve()
    else:
        explicit_cfg = Path(config_path) if config_path is not None else None
        db_path = resolve_config_relative_path(
            config.cases.registry_path,
            start_dir=base_dir,
            config_path=explicit_cfg,
        ).resolve()
    limit = config.cases.max_few_shot_examples
    if limit <= 0 or not db_path.is_file():
        return (), ""

    registry = CaseRegistry(db_path, config=config.cases)
    loaded = tuple(registry.list_cases()[:limit])
    prompt = registry.export_few_shot_prompt(limit=limit) if loaded else ""
    return loaded, prompt


def _resolve_review_inputs(
    *,
    task_spec: str,
    diff: str,
    repo: str | None,
    no_repo: bool,
    no_llm: bool,
    use_llm: bool,
    llm_provider: str | None,
    llm_model: str | None,
    llm_base_url: str | None,
    llm_api_key_env: str | None,
    cases_db: str | None,
    config_path: str | Path | None,
) -> tuple[str, str, Path | None] | int:
    """Validate review arguments and load task specification, diff, and repository root."""
    if config_path is not None and not _safe_is_file(Path(config_path)):
        sys.stderr.write(f"Error: Configuration file not found: {config_path}\n")
        return 2
    if cases_db is not None and (not cases_db.strip() or not _safe_is_file(Path(cases_db))):
        sys.stderr.write(f"Error: Cases database file not found: {cases_db}\n")
        return 2
    if repo is not None and no_repo:
        sys.stderr.write("Error: --repo and --no-repo cannot be used together.\n")
        return 2
    if no_llm and use_llm:
        sys.stderr.write("Error: --no-llm and --use-llm cannot be used together.\n")
        return 2
    if no_llm and any(
        val is not None
        for val in (llm_provider, llm_model, llm_base_url, llm_api_key_env)
    ):
        sys.stderr.write("Error: --no-llm cannot be combined with --llm-* flags.\n")
        return 2

    explicit_repo: Path | None = None
    if repo is not None:
        raw_repo = Path(repo)
        if not raw_repo.exists() or not raw_repo.is_dir():
            sys.stderr.write(f"Error: Repository directory does not exist: {repo}\n")
            return 2
        explicit_repo = raw_repo.resolve()

    task_content = _load_task_content(task_spec)
    if not task_content or not task_content.strip():
        sys.stderr.write("Error: Task specification cannot be empty.\n")
        return 2

    diff_loaded = _load_diff_content(diff)
    if isinstance(diff_loaded, int):
        return diff_loaded
    diff_content, diff_file_path = diff_loaded
    if not diff_content or not diff_content.strip():
        sys.stderr.write("Error: Diff content cannot be empty (0 lines).\n")
        return 2

    if no_repo:
        effective_repo_root = None
    elif explicit_repo is not None:
        effective_repo_root = explicit_repo
    else:
        effective_repo_root = _auto_detect_repo_root(diff_content, diff_file_path)

    return task_content, diff_content, effective_repo_root


def _resolve_engine_use_llm(
    *,
    emit_prompt: bool,
    no_llm: bool,
    use_llm: bool,
    llm_authorized: bool,
    configured_provider: str | None,
) -> bool | None:
    """Determine effective LLM activation flag honoring explicit authorization boundary."""
    if emit_prompt or no_llm:
        return False
    if not llm_authorized:
        if configured_provider is not None:
            sys.stderr.write(
                "Security notice: Skipping automatic LLM review from discovered "
                "repository config; pass --use-llm or --config to enable.\n"
            )
        return False
    return True if use_llm else None


def _render_review_report(report: AdjudicationReport, output_format: str) -> str:
    """Render report in JSON or Markdown while preserving p2_suggestions passthrough."""
    if output_format == "json":
        raw_json = report.structured_payload_json
        if not raw_json:
            return json.dumps(
                {
                    "verdict": report.verdict.value,
                    "fatal_cause": report.fatal_cause,
                    "p2_suggestions": list(report.p2_suggestions),
                },
                indent=2,
                ensure_ascii=False,
            )
        if not report.p2_suggestions:
            return raw_json
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            return raw_json
        if isinstance(payload, dict) and not payload.get("p2_suggestions"):
            payload["p2_suggestions"] = list(report.p2_suggestions)
            return json.dumps(payload, indent=2, ensure_ascii=False)
        return raw_json

    rendered = report.markdown_output
    if (
        report.verdict == Verdict.MERGE
        and report.p2_suggestions
        and "非阻断建议" not in rendered
    ):
        items = "\n".join(f"- {item}" for item in report.p2_suggestions)
        rendered = f"{rendered.rstrip()}\n\n## 附：非阻断建议（P2）\n\n{items}\n"
    return rendered


def _execute_and_render_review(
    *,
    task_content: str,
    diff_content: str,
    effective_repo_root: Path | None,
    effective_config: HarnessConfig,
    cases_db: str | None,
    config_path: str | Path | None,
    emit_prompt: bool,
    no_llm: bool,
    use_llm: bool,
    llm_authorized: bool,
    discovered_llm_provider: str | None,
    output_format: str,
    output: str | None,
    is_draft: bool = False,
) -> int:
    """Run adjudication engine with injected cases, emit report, and write output file."""
    base_dir = effective_repo_root or Path.cwd()
    try:
        injected_cases, few_shot_prompt = _load_injected_cases(
            effective_config,
            cases_db=cases_db,
            base_dir=base_dir,
            config_path=config_path,
        )
        context = ReviewContext(
            task_spec=task_content,
            pr_diff=diff_content,
            repo_root=str(effective_repo_root) if effective_repo_root is not None else None,
            injected_cases=injected_cases,
            few_shot_prompt=few_shot_prompt,
            is_draft=is_draft,
        )
        engine = AdjudicationEngine(effective_config)
        use_llm_flag = _resolve_engine_use_llm(
            emit_prompt=emit_prompt,
            no_llm=no_llm,
            use_llm=use_llm,
            llm_authorized=llm_authorized,
            configured_provider=discovered_llm_provider,
        )
        report = engine.adjudicate(
            task_spec=task_content,
            pr_diff=diff_content,
            context=context,
            repo_root=effective_repo_root,
            use_llm=use_llm_flag,
        )
    except CaseRegistryError as err:
        sys.stderr.write(f"Case registry error: {err}\n")
        return 1
    except AdjudicationError as err:
        sys.stderr.write(f"Adjudication error: {err}\n")
        return 1

    if emit_prompt:
        if output_format == "json":
            rendered = json.dumps(
                {
                    "mode": "prompt_bundle",
                    "prompt_bundle_markdown": report.prompt_bundle_markdown,
                    "repo_root": str(effective_repo_root)
                    if effective_repo_root is not None
                    else None,
                    "injected_cases_count": len(injected_cases),
                },
                indent=2,
                ensure_ascii=False,
            )
        else:
            rendered = report.prompt_bundle_markdown
    else:
        rendered = _render_review_report(report, output_format)

    sys.stdout.write(rendered if rendered.endswith("\n") else rendered + "\n")
    if output:
        try:
            atomic_write_text(Path(output).resolve(), rendered)
        except AtomicIOError as err:
            sys.stderr.write(f"Output write error: {err}\n")
            return 1

    if emit_prompt:
        return 0
    return 0 if report.verdict in (Verdict.MERGE, Verdict.COMMENT) else 1


def run_review(
    *,
    task_spec: str,
    diff: str,
    repo: str | None = None,
    no_repo: bool = False,
    output_format: str = "markdown",
    emit_prompt: bool = False,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    llm_base_url: str | None = None,
    llm_api_key_env: str | None = None,
    no_llm: bool = False,
    use_llm: bool = False,
    cases_db: str | None = None,
    output: str | None = None,
    config_path: str | Path | None = None,
    is_draft: bool = False,
) -> int:
    """Execute repository-grounded review, prompt export, and case injection."""
    resolved = _resolve_review_inputs(
        task_spec=task_spec,
        diff=diff,
        repo=repo,
        no_repo=no_repo,
        no_llm=no_llm,
        use_llm=use_llm,
        llm_provider=llm_provider,
        llm_model=llm_model,
        llm_base_url=llm_base_url,
        llm_api_key_env=llm_api_key_env,
        cases_db=cases_db,
        config_path=config_path,
    )
    if isinstance(resolved, int):
        return resolved
    task_content, diff_content, effective_repo_root = resolved

    search_dirs = (
        [effective_repo_root]
        if effective_repo_root is not None
        else [Path.cwd()]
    )
    try:
        config = load_config(config_path, search_dirs=search_dirs)
        discovered_llm_provider = config.review.llm_provider
        if config_path is None and not use_llm:
            # Strip untrusted discovered LLM endpoints/credentials before applying CLI overrides.
            config = replace(
                config,
                review=replace(
                    config.review,
                    llm_provider=None,
                    llm_model=None,
                    llm_base_url=None,
                    llm_api_key_env=None,
                ),
            )
        effective_config = _apply_review_overrides(
            config,
            llm_provider=llm_provider,
            llm_model=llm_model,
            llm_base_url=llm_base_url,
            llm_api_key_env=llm_api_key_env,
        )
    except ConfigurationError as err:
        sys.stderr.write(f"Configuration error: {err}\n")
        return 2

    llm_authorized = (
        config_path is not None
        or llm_provider is not None
        or use_llm
    )
    return _execute_and_render_review(
        task_content=task_content,
        diff_content=diff_content,
        effective_repo_root=effective_repo_root,
        effective_config=effective_config,
        cases_db=cases_db,
        config_path=config_path,
        emit_prompt=emit_prompt,
        no_llm=no_llm,
        use_llm=use_llm,
        llm_authorized=llm_authorized,
        discovered_llm_provider=discovered_llm_provider,
        output_format=output_format,
        output=output,
        is_draft=is_draft,
    )


def _open_case_registry(
    *,
    db_path: str | Path | None,
    config_path: str | Path | None,
) -> tuple[CaseRegistry, HarnessConfig] | int:
    """Validate config path and instantiate CaseRegistry alongside loaded config."""
    if config_path is not None and not Path(config_path).is_file():
        sys.stderr.write(f"Error: Configuration file not found: {config_path}\n")
        return 2
    try:
        config = load_config(config_path)
    except ConfigurationError as err:
        sys.stderr.write(f"Configuration error: {err}\n")
        return 2
    if db_path:
        effective_db: str | Path = db_path
    else:
        explicit_cfg = Path(config_path) if config_path is not None else None
        effective_db = resolve_config_relative_path(
            config.cases.registry_path,
            start_dir=Path.cwd(),
            config_path=explicit_cfg,
        )
    return CaseRegistry(effective_db, config=config.cases), config


def run_case_add(
    *,
    case_id: str,
    motivation: str,
    title: str,
    snippet: str,
    guidance: str,
    cause: str | None = None,
    tags: str = "",
    db_path: str | Path | None = None,
    config_path: str | Path | None = None,
) -> int:
    """Register a new anti-pattern case into the JSONL trophy case registry."""
    opened = _open_case_registry(db_path=db_path, config_path=config_path)
    if isinstance(opened, int):
        return opened
    registry, _ = opened

    valid_mot_vals = {m.value for m in BadMotivationType}
    if motivation not in valid_mot_vals:
        valid_list = ", ".join(sorted(valid_mot_vals))
        sys.stderr.write(
            f"Error: Invalid motivation '{motivation}'. Must be one of: {valid_list}\n"
        )
        return 2

    case = AntiPatternCase(
        case_id=case_id,
        motivation=BadMotivationType(motivation),
        title=title,
        bad_code_or_behavior=snippet,
        guided_code_or_rule=guidance,
        fatal_cause_analysis=cause or f"Anti-pattern violation under {motivation}",
        tags=tuple(t.strip() for t in tags.split(",") if t.strip()),
    )
    try:
        registry.add_case(case)
    except CaseRegistryError as err:
        sys.stderr.write(f"Failed to add case: {err}\n")
        return 1

    sys.stdout.write(
        f"Successfully added case '{case.case_id}' to {registry.storage_path}.\n"
    )
    return 0


def run_case_list(
    *,
    db_path: str | Path | None = None,
    output_format: str = "text",
    motivation: str | None = None,
    filter_by: str | None = None,
    config_path: str | Path | None = None,
) -> int:
    """List registered anti-pattern cases in text or JSON format."""
    opened = _open_case_registry(db_path=db_path, config_path=config_path)
    if isinstance(opened, int):
        return opened
    registry, _ = opened

    try:
        cases = registry.list_cases(motivation=motivation, filter_by=filter_by)
    except CaseRegistryError as err:
        sys.stderr.write(f"Case registry error: {err}\n")
        return 1

    if output_format == "json":
        sys.stdout.write(
            json.dumps([case_to_dict(c) for c in cases], indent=2, ensure_ascii=False)
            + "\n"
        )
    else:
        for c in cases:
            sys.stdout.write(f"[{c.case_id}] {c.title} ({c.motivation.value})\n")
    return 0


def run_case_export(
    *,
    db_path: str | Path | None = None,
    motivation: str | None = None,
    limit: int | None = None,
    config_path: str | Path | None = None,
) -> int:
    """Export registered cases as a Markdown few-shot cognitive guidance prompt."""
    opened = _open_case_registry(db_path=db_path, config_path=config_path)
    if isinstance(opened, int):
        return opened
    registry, config = opened

    if motivation is not None and motivation not in {m.value for m in BadMotivationType}:
        sys.stderr.write(f"Error: Invalid motivation '{motivation}'.\n")
        return 2
    if limit is not None and limit < 0:
        sys.stderr.write("Error: --limit must be >= 0.\n")
        return 2

    effective_limit = config.cases.max_few_shot_examples if limit is None else limit
    try:
        prompt = registry.export_few_shot_prompt(
            motivation=motivation, limit=effective_limit
        )
    except CaseRegistryError as err:
        sys.stderr.write(f"Case registry error: {err}\n")
        return 1

    if prompt:
        sys.stdout.write(prompt if prompt.endswith("\n") else prompt + "\n")
    return 0
