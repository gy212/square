"""Command-line interface entrypoint and subcommand dispatcher."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
import json
import os
from pathlib import Path
import sys
from typing import Any

from harness.cli.bootstrap import init_project
from harness.cli.check_runner import run_baseline, run_check
from harness.cli.contract_runner import run_contract_check
from harness.cli.hooks import evaluate_hook_stdin, parse_hook_stdin
from harness.cli.review_runner import (
    run_case_add,
    run_case_export,
    run_case_list,
    run_review,
)
from harness.config.loader import load_config
from harness.config.schema import HarnessConfig
from harness.foundation.exceptions import (
    CaseRegistryError,
    ConfigurationError,
    HarnessError,
)
from harness.foundation.types import BadMotivationType, GateStatus
from harness.perception.classifier import CommandInterceptor
from harness.perception.router import TieredRouter


def _setup_check_and_baseline(subparsers: Any) -> None:
    """Register check, baseline, and intercept subcommands."""
    check_parser = subparsers.add_parser(
        "check", help="Run static AST architecture rules and ratchet"
    )
    check_parser.add_argument("path", nargs="?", default=".", help="Target file or directory to inspect")
    check_parser.add_argument("--config", dest="config", default=None, help="Path to harness configuration file")
    check_parser.add_argument("--baseline", dest="baseline", default=None, help="Path to ratchet baseline JSON file")
    check_parser.add_argument(
        "--no-baseline",
        dest="no_baseline",
        action="store_true",
        default=False,
        help="Ignore any discovered baseline and enforce zero violations",
    )
    check_parser.add_argument(
        "--update-baseline",
        dest="update_baseline",
        action="store_true",
        default=False,
        help="Rewrite baseline snapshot with current violations",
    )

    baseline_parser = subparsers.add_parser(
        "baseline", help="Generate or verify a ratchet baseline snapshot"
    )
    baseline_parser.add_argument("path", nargs="?", default=".", help="Target directory or file to scan")
    baseline_parser.add_argument("--config", dest="config", default=None, help="Path to harness configuration file")
    baseline_parser.add_argument("--output", "-o", dest="output", default=None, help="Output baseline JSON file path")
    baseline_parser.add_argument(
        "--check",
        dest="check_only",
        action="store_true",
        default=False,
        help="Verify existing baseline without writing",
    )

    intercept_parser = subparsers.add_parser(
        "intercept", help="Dynamic command perception and interception"
    )
    intercept_parser.add_argument("command", help="Command string to inspect")
    intercept_parser.add_argument("--config", dest="config", default=None, help="Path to harness configuration file")


def _setup_review(subparsers: Any) -> None:
    """Register review subcommand."""
    review_parser = subparsers.add_parser("review", help="Unanchored independent adjudication")
    review_parser.add_argument("--task-spec", "--task", dest="task_spec", required=True, help="Task specification text or file")
    review_parser.add_argument("--diff", dest="diff", required=True, help="Git diff text or file")
    review_parser.add_argument("--repo", dest="repo", default=None, help="Repository root for AST repo audit")
    review_parser.add_argument("--no-repo", dest="no_repo", action="store_true", default=False, help="Disable repository AST scanning")
    review_parser.add_argument("--format", dest="output_format", choices=["markdown", "json"], default="markdown", help="Report output format")
    review_parser.add_argument(
        "--emit-prompt",
        dest="emit_prompt",
        action="store_true",
        default=False,
        help="Emit four-state Markdown review prompt bundle for an independent reviewer session",
    )
    review_parser.add_argument(
        "--max-diff-chars",
        dest="max_diff_chars",
        type=int,
        default=None,
        help="Override max diff characters included in prompt bundle (0 disables truncation)",
    )
    review_parser.add_argument(
        "--pr-id",
        dest="pr_id",
        default="",
        help="Pull request identifier (e.g. '42' or '#42') rendered in report title and summary",
    )
    review_parser.add_argument(
        "--llm-provider",
        dest="llm_provider",
        choices=["openai", "anthropic", "gemini"],
        default=None,
        help="Override LLM provider for semantic review",
    )
    review_parser.add_argument("--llm-model", dest="llm_model", default=None, help="Override LLM model name")
    review_parser.add_argument("--llm-base-url", dest="llm_base_url", default=None, help="Override LLM API base URL")
    review_parser.add_argument("--llm-api-key-env", dest="llm_api_key_env", default=None, help="Environment variable name holding LLM API key")
    review_parser.add_argument("--no-llm", dest="no_llm", action="store_true", default=False, help="Force offline deterministic review even if LLM is configured")
    review_parser.add_argument(
        "--use-llm",
        dest="use_llm",
        action="store_true",
        default=False,
        help="Explicitly authorize semantic LLM review when configured by repository config",
    )
    review_parser.add_argument(
        "--draft",
        dest="is_draft",
        action="store_true",
        default=False,
        help="Treat PR as Draft and always emit non-blocking 早期意见 (exit code 0)",
    )
    review_parser.add_argument("--cases-db", dest="cases_db", default=None, help="Override anti-pattern case registry JSONL path")
    review_parser.add_argument("--output", "-o", dest="output", default=None, help="Output report file path")
    review_parser.add_argument("--config", dest="config", default=None, help="Path to harness configuration file")


def _setup_contract_check(subparsers: Any) -> None:
    """Register contract-check subcommand for Issue, PR, and Review document validation."""
    contract_parser = subparsers.add_parser(
        "contract-check",
        help="Validate Issue, PR, or Review Markdown document against Square contracts",
    )
    contract_parser.add_argument(
        "--type",
        dest="contract_type",
        choices=["issue", "pr", "review"],
        required=True,
        help="Contract document type to validate (issue, pr, or review)",
    )
    contract_parser.add_argument(
        "file",
        help="Path to contract Markdown file, or '-' to read from stdin",
    )
    contract_parser.add_argument(
        "--title",
        dest="title",
        default=None,
        help="Explicit Issue/PR title (recommended since compliant bodies omit leading '# ')",
    )
    contract_parser.add_argument(
        "--mode",
        dest="mode",
        choices=["auto", "standard", "lightweight"],
        default="auto",
        help="Contract template mode (auto, standard, or lightweight)",
    )
    contract_parser.add_argument(
        "--diff",
        dest="diff_path",
        default=None,
        help="Path to unified diff file for PR lightweight eligibility check",
    )
    contract_parser.add_argument(
        "--changed-file",
        dest="changed_files",
        action="append",
        default=None,
        help="Changed repository file path for PR lightweight eligibility check (repeatable)",
    )
    contract_parser.add_argument(
        "--draft",
        dest="is_draft",
        action="store_true",
        default=False,
        help="Validate PR contract as an in-progress Draft PR",
    )
    contract_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Validation output format (text or json)",
    )


def _setup_case(subparsers: Any) -> None:
    """Register case subcommands."""
    case_parser = subparsers.add_parser("case", help="Trophy case registry management")
    case_subparsers = case_parser.add_subparsers(dest="case_action", required=True)

    add_parser = case_subparsers.add_parser("add", help="Register an anti-pattern case")
    add_parser.add_argument("--id", dest="case_id", required=True, help="Unique case ID")
    add_parser.add_argument(
        "--motivation",
        "--type",
        dest="motivation",
        choices=[m.value for m in BadMotivationType],
        required=True,
        help="Bad motivation category",
    )
    add_parser.add_argument(
        "--title", dest="title", required=True, help="Descriptive case title"
    )
    add_parser.add_argument(
        "--snippet",
        "--bad",
        "--code",
        dest="snippet",
        required=True,
        help="Flawed code snippet",
    )
    add_parser.add_argument(
        "--guidance",
        "--guided",
        dest="guidance",
        required=True,
        help="Guided standard / rule",
    )
    add_parser.add_argument(
        "--cause",
        "--fatal-cause",
        dest="cause",
        default=None,
        help="Fatal cause analysis",
    )
    add_parser.add_argument("--tags", dest="tags", default="", help="Comma-separated tags")
    add_parser.add_argument(
        "--db", "--db-path", "--storage", dest="db_path", default=None, help="JSONL database path"
    )
    add_parser.add_argument(
        "--config", dest="config", default=None, help="Path to harness configuration file"
    )

    list_parser = case_subparsers.add_parser(
        "list", help="List registered anti-pattern cases"
    )
    list_parser.add_argument(
        "--db", "--db-path", "--storage", dest="db_path", default=None, help="JSONL database path"
    )
    list_parser.add_argument(
        "--format",
        dest="format",
        choices=["json", "text"],
        default="text",
        help="Output format",
    )
    list_parser.add_argument(
        "--motivation", "--type", dest="motivation", default=None, help="Filter by motivation"
    )
    list_parser.add_argument("--filter", dest="filter", default=None, help="Search filter")
    list_parser.add_argument(
        "--config", dest="config", default=None, help="Path to harness configuration file"
    )

    export_parser = case_subparsers.add_parser(
        "export", help="Export registered cases as a few-shot prompt"
    )
    export_parser.add_argument(
        "--db", "--db-path", "--storage", dest="db_path", default=None, help="JSONL database path"
    )
    export_parser.add_argument(
        "--motivation",
        "--type",
        dest="motivation",
        choices=[m.value for m in BadMotivationType],
        default=None,
        help="Filter exported cases by motivation",
    )
    export_parser.add_argument(
        "--limit", dest="limit", type=int, default=None, help="Maximum number of cases to export"
    )
    export_parser.add_argument(
        "--config", dest="config", default=None, help="Path to harness configuration file"
    )


def _setup_init_and_hook(subparsers: Any) -> None:
    """Register init and hook subcommands."""
    init_parser = subparsers.add_parser(
        "init", help="Initialize Square configuration and agent hooks in a project"
    )
    init_parser.add_argument(
        "path", nargs="?", default=".", help="Target project directory"
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Overwrite existing Square configuration and managed hooks",
    )
    init_parser.add_argument(
        "--layers",
        dest="layers",
        default=None,
        help="Comma-separated ordered architectural layers (low to high)",
    )
    init_parser.add_argument(
        "--baseline",
        dest="create_baseline",
        action="store_true",
        default=False,
        help="Generate initial ratchet baseline snapshot during initialization",
    )
    init_parser.add_argument(
        "--python-bin",
        dest="python_bin",
        default=None,
        help="Explicit Python executable path for generated hook commands",
    )
    init_parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        default=False,
        help="Output initialization summary as JSON",
    )

    hook_parser = subparsers.add_parser(
        "hook", help="Evaluate agent hook JSON payload from stdin"
    )
    hook_parser.add_argument(
        "--agent",
        dest="agent",
        choices=["auto", "antigravity", "claude", "codex"],
        default="auto",
        help="Target agent hook protocol",
    )
    hook_parser.add_argument(
        "--config",
        dest="config",
        default=None,
        help="Path to harness configuration file",
    )


def _build_parser() -> argparse.ArgumentParser:
    """Construct argument parser with all required subcommands."""
    parser = argparse.ArgumentParser(
        prog="harness",
        description="Constraint Engineering Harness Framework CLI",
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)
    _setup_check_and_baseline(subparsers)
    _setup_review(subparsers)
    _setup_contract_check(subparsers)
    _setup_case(subparsers)
    _setup_init_and_hook(subparsers)
    return parser


def _handle_intercept(args: argparse.Namespace) -> int:
    """Execute dynamic command perception and interception."""
    if args.config and not Path(args.config).is_file():
        sys.stderr.write(f"Error: Configuration file not found: {args.config}\n")
        return 2

    config = load_config(args.config)
    router = TieredRouter(config.gates)
    interceptor = CommandInterceptor(config.gates, router=router)
    result = interceptor.intercept(args.command)
    if result.status == GateStatus.INTERCEPT_WITH_QUESTION:
        sys.stdout.write(
            f"[{result.status.value.upper()}] 决策质询: {result.question}\n"
        )
        return 10
    if result.status == GateStatus.BLOCK:
        sys.stdout.write(f"[BLOCK] 拦截原因: {result.reason}\n")
        return 10

    sys.stdout.write(f"[{result.status.value.upper()}] Command allowed.\n")
    return 0


def _handle_case(args: argparse.Namespace) -> int:
    """Dispatch anti-pattern case registry subcommands."""
    if args.case_action == "add":
        return run_case_add(
            case_id=args.case_id,
            motivation=args.motivation,
            title=args.title,
            snippet=args.snippet,
            guidance=args.guidance,
            cause=args.cause,
            tags=args.tags,
            db_path=args.db_path,
            config_path=args.config,
        )
    if args.case_action == "list":
        return run_case_list(
            db_path=args.db_path,
            output_format=args.format,
            motivation=args.motivation,
            filter_by=args.filter,
            config_path=args.config,
        )
    if args.case_action == "export":
        return run_case_export(
            db_path=args.db_path,
            motivation=args.motivation,
            limit=args.limit,
            config_path=args.config,
        )
    return 2


def _handle_init(args: argparse.Namespace) -> int:
    """Initialize Square config, agent instructions, and hooks in target directory."""
    parsed_layers = (
        [item.strip() for item in args.layers.split(",") if item.strip()]
        if args.layers is not None
        else None
    )
    summary = init_project(
        Path(args.path),
        force=args.force,
        layers=parsed_layers,
        create_baseline=args.create_baseline,
        python_bin=args.python_bin,
    )
    if args.json_output:
        sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
        return 0

    sys.stdout.write(
        f"Initialized Square in {summary['target_dir']} "
        f"(project: {summary['project_name']})\n"
    )
    layers_text = ", ".join(summary["allowed_layers"])
    sys.stdout.write(f"  allowed_layers: {layers_text}\n")
    if summary.get("baseline_entries") is not None:
        sys.stdout.write(f"  baseline_entries: {summary['baseline_entries']}\n")
    for rel_path, status in summary["files"].items():
        sys.stdout.write(f"  - {rel_path}: {status}\n")
    return 0


def _load_hook_config(
    config_path: str | None,
    payload: Mapping[str, Any],
) -> HarnessConfig:
    """Load HarnessConfig from explicit path or upward ancestor discovery."""
    if config_path:
        return load_config(config_path)

    search_dirs: list[Path] = []
    payload_cwd = payload.get("cwd")
    if isinstance(payload_cwd, str) and payload_cwd.strip():
        search_dirs.append(Path(payload_cwd))

    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, (list, tuple)):
        for wp in workspace_paths:
            if isinstance(wp, str) and wp.strip():
                search_dirs.append(Path(wp))

    search_dirs.append(Path.cwd())
    return load_config(None, search_dirs=search_dirs)


def _handle_hook(args: argparse.Namespace) -> int:
    """Evaluate agent hook JSON payload from stdin and write JSON decision."""
    if args.config and not Path(args.config).is_file():
        sys.stderr.write(f"Error: Configuration file not found: {args.config}\n")
        return 2

    raw_stdin = sys.stdin.read()
    payload = parse_hook_stdin(raw_stdin)
    hook_cfg = _load_hook_config(args.config, payload)
    decision = evaluate_hook_stdin(
        payload,
        agent=args.agent,
        config=hook_cfg.gates,
        case_config=hook_cfg.cases,
        config_path=Path(args.config) if args.config else None,
    )
    sys.stdout.write(json.dumps(decision, ensure_ascii=False) + "\n")
    return 0


def _dispatch_subcommand(args: argparse.Namespace) -> int:
    """Route parsed CLI arguments to the corresponding command runner."""
    if args.subcommand == "check":
        return run_check(
            args.path,
            config_path=args.config,
            baseline_path=args.baseline,
            no_baseline=args.no_baseline,
            update_baseline=args.update_baseline,
        )
    if args.subcommand == "baseline":
        return run_baseline(
            args.path,
            config_path=args.config,
            output_path=args.output,
            check_only=args.check_only,
        )
    if args.subcommand == "intercept":
        return _handle_intercept(args)
    if args.subcommand == "review":
        return run_review(
            task_spec=args.task_spec,
            diff=args.diff,
            repo=args.repo,
            no_repo=args.no_repo,
            output_format=args.output_format,
            emit_prompt=args.emit_prompt,
            llm_provider=args.llm_provider,
            llm_model=args.llm_model,
            llm_base_url=args.llm_base_url,
            llm_api_key_env=args.llm_api_key_env,
            no_llm=args.no_llm,
            use_llm=args.use_llm,
            cases_db=args.cases_db,
            output=args.output,
            config_path=args.config,
            is_draft=args.is_draft,
            max_diff_chars=args.max_diff_chars,
            pr_id=args.pr_id,
        )
    if args.subcommand == "contract-check":
        return run_contract_check(
            contract_type=args.contract_type,
            file_path=args.file,
            title=args.title,
            mode=args.mode,
            output_format=args.output_format,
            diff_path=args.diff_path,
            changed_files=args.changed_files,
            is_draft=args.is_draft,
        )
    if args.subcommand == "case":
        return _handle_case(args)
    if args.subcommand == "init":
        return _handle_init(args)
    if args.subcommand == "hook":
        return _handle_hook(args)
    sys.stderr.write(f"Unknown subcommand: {args.subcommand}\n")
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Run harness CLI entrypoint and handle command execution."""
    parser = _build_parser()
    try:
        args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        code = _dispatch_subcommand(args)
        sys.stdout.flush()
        return code
    except ConfigurationError as err:
        sys.stderr.write(f"Configuration error: {err}\n")
        return 2
    except CaseRegistryError as err:
        sys.stderr.write(f"Case registry error: {err}\n")
        return 1
    except HarnessError as err:
        sys.stderr.write(f"Harness error: {err}\n")
        return 1
    except BrokenPipeError:
        devnull = open(os.devnull, "w")
        sys.stdout = devnull
        return 0


if __name__ == "__main__":
    sys.exit(main())
