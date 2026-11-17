"""Command-line interface entrypoint and subcommand dispatcher."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
import json
import os
from pathlib import Path
import sys
from typing import Any

from harness.adjudication.baseline_modeler import AdjudicationEngine
from harness.cases.models import case_to_dict
from harness.cases.registry import CaseRegistry
from harness.cli.bootstrap import init_project
from harness.cli.hooks import evaluate_hook_stdin, parse_hook_stdin
from harness.config.loader import load_config
from harness.config.schema import GateConfig
from harness.foundation.exceptions import (
    CaseRegistryError,
    ConfigurationError,
    HarnessError,
)
from harness.foundation.types import (
    AntiPatternCase,
    BadMotivationType,
    GateStatus,
    Severity,
    Verdict,
)
from harness.perception.classifier import CommandInterceptor
from harness.perception.router import TieredRouter
from harness.rules.budget_rule import FunctionBudgetRule, ModuleBudgetRule
from harness.rules.cleanliness_rule import CleanlinessRule, DocstringRule, PureInitRule
from harness.rules.engine import RuleEngine, build_project_context
from harness.rules.fail_fast_rule import FailFastRule
from harness.rules.layering_rule import (
    CycleDetectionRule,
    LayeringRule,
    PrimitivesRule,
    PrivateSymbolRule,
)
from harness.rules.test_contract_rule import TestContractRule


def _setup_check_and_intercept(subparsers: Any) -> None:
    """Register check and intercept subcommands."""
    check_parser = subparsers.add_parser(
        "check", help="Run static AST architecture rules and ratchet"
    )
    check_parser.add_argument(
        "path", nargs="?", default=".", help="Target directory to inspect"
    )
    check_parser.add_argument(
        "--config",
        dest="config",
        default=None,
        help="Path to harness configuration file",
    )

    intercept_parser = subparsers.add_parser(
        "intercept", help="Dynamic command perception and interception"
    )
    intercept_parser.add_argument("command", help="Command string to inspect")
    intercept_parser.add_argument(
        "--config",
        dest="config",
        default=None,
        help="Path to harness configuration file",
    )


def _setup_review(subparsers: Any) -> None:
    """Register review subcommand."""
    review_parser = subparsers.add_parser(
        "review", help="Unanchored independent adjudication"
    )
    review_parser.add_argument(
        "--task-spec",
        "--task",
        dest="task_spec",
        required=True,
        help="Task specification text or file",
    )
    review_parser.add_argument(
        "--diff", dest="diff", required=True, help="Git diff text or file"
    )
    review_parser.add_argument(
        "--output", "-o", dest="output", default=None, help="Output report file path"
    )
    review_parser.add_argument(
        "--config",
        dest="config",
        default=None,
        help="Path to harness configuration file",
    )


def _setup_case(subparsers: Any) -> None:
    """Register case subcommands."""
    case_parser = subparsers.add_parser("case", help="Trophy case registry management")
    case_subparsers = case_parser.add_subparsers(dest="case_action", required=True)

    add_parser = case_subparsers.add_parser("add", help="Register an anti-pattern case")
    add_parser.add_argument(
        "--id", dest="case_id", required=True, help="Unique case ID"
    )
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
    add_parser.add_argument(
        "--tags", dest="tags", default="", help="Comma-separated tags"
    )
    add_parser.add_argument(
        "--db",
        "--db-path",
        "--storage",
        dest="db_path",
        default=None,
        help="JSONL database path",
    )
    add_parser.add_argument(
        "--config",
        dest="config",
        default=None,
        help="Path to harness configuration file",
    )

    list_parser = case_subparsers.add_parser(
        "list", help="List registered anti-pattern cases"
    )
    list_parser.add_argument(
        "--db",
        "--db-path",
        "--storage",
        dest="db_path",
        default=None,
        help="JSONL database path",
    )
    list_parser.add_argument(
        "--format",
        dest="format",
        choices=["json", "text"],
        default="text",
        help="Output format",
    )
    list_parser.add_argument(
        "--motivation",
        "--type",
        dest="motivation",
        default=None,
        help="Filter by motivation",
    )
    list_parser.add_argument(
        "--filter", dest="filter", default=None, help="Search filter"
    )
    list_parser.add_argument(
        "--config",
        dest="config",
        default=None,
        help="Path to harness configuration file",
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
    _setup_check_and_intercept(subparsers)
    _setup_review(subparsers)
    _setup_case(subparsers)
    _setup_init_and_hook(subparsers)
    return parser


def _handle_check(args: argparse.Namespace) -> int:
    """Execute architecture rule check on target directory."""
    if args.config and not Path(args.config).is_file():
        sys.stderr.write(f"Error: Configuration file not found: {args.config}\n")
        return 2

    target_path = Path(args.path).resolve()
    config = load_config(args.config, search_dirs=[target_path, Path.cwd()])

    ctx = build_project_context(
        root_path=target_path, scan_dirs=(".",), rule_config=config.rules
    )
    engine = RuleEngine(config=config.rules)
    engine.register_rules(
        [
            LayeringRule(),
            CycleDetectionRule(),
            PrivateSymbolRule(),
            PrimitivesRule(),
            ModuleBudgetRule(),
            FunctionBudgetRule(),
            CleanlinessRule(),
            PureInitRule(),
            DocstringRule(),
            FailFastRule(),
        ]
    )
    if config.rules.enforce_test_contract:
        engine.register_rule(TestContractRule())
    violations = engine.run(ctx)
    blocking = [
        v for v in violations if v.severity in (Severity.ERROR, Severity.FATAL)
    ]
    warnings = [
        v for v in violations if v.severity not in (Severity.ERROR, Severity.FATAL)
    ]

    if blocking:
        sys.stdout.write(
            f"Architecture check failed: {len(blocking)} blocking violation(s) detected.\n"
        )
        for v in violations:
            sys.stdout.write(
                f"  - [{v.severity.value.upper()}][{v.rule_name}] {v.path}:{v.lineno} {v.message}\n"
            )
        return 1

    if warnings:
        sys.stdout.write(f"Architecture check warnings ({len(warnings)}):\n")
        for w in warnings:
            sys.stdout.write(
                f"  - [{w.severity.value.upper()}][{w.rule_name}] {w.path}:{w.lineno} {w.message}\n"
            )
        sys.stdout.write(
            f"[PASS] 0 blocking architecture violations found in {target_path}.\n"
        )
        return 0

    sys.stdout.write(f"[PASS] 0 architecture violations found in {target_path}.\n")
    return 0


def _handle_intercept(args: argparse.Namespace) -> int:
    """Execute dynamic command perception and interception."""
    if args.config and not Path(args.config).is_file():
        sys.stderr.write(f"Error: Configuration file not found: {args.config}\n")
        return 2

    config = load_config(args.config)
    router = TieredRouter(config.gates)
    if router.is_fast_path_command(args.command):
        sys.stdout.write(f"[FAST_PATH] Command allowed via fast-path: {args.command}\n")
        return 0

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


def _handle_review(args: argparse.Namespace) -> int:
    """Execute unanchored independent adjudication."""
    if args.config and not Path(args.config).is_file():
        sys.stderr.write(f"Error: Configuration file not found: {args.config}\n")
        return 2

    task_path = Path(args.task_spec)
    task_content = (
        task_path.read_text(encoding="utf-8") if task_path.is_file() else args.task_spec
    )

    if not task_content or not task_content.strip():
        sys.stderr.write("Error: Task specification cannot be empty.\n")
        return 2

    diff_raw = args.diff.strip()
    diff_path = Path(args.diff)
    if ("\n" not in diff_raw) and (
        "/" in diff_raw
        or "\\" in diff_raw
        or diff_raw.endswith((".diff", ".patch", ".txt"))
    ):
        if not diff_path.is_file():
            sys.stderr.write(f"Error: Diff file '{args.diff}' does not exist.\n")
            return 2
        diff_content = diff_path.read_text(encoding="utf-8")
    else:
        diff_content = (
            diff_path.read_text(encoding="utf-8")
            if diff_path.is_file()
            else args.diff
        )

    if not diff_content or not diff_content.strip():
        sys.stderr.write("Error: Diff content cannot be empty (0 lines).\n")
        return 2

    config = load_config(args.config)
    engine = AdjudicationEngine(config.review)
    report = engine.adjudicate(task_spec=task_content, pr_diff=diff_content)

    sys.stdout.write(report.markdown_output + "\n")
    if args.output:
        out_path = Path(args.output).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report.markdown_output, encoding="utf-8")

    return 0 if report.verdict == Verdict.MERGE else 1


def _handle_case(args: argparse.Namespace) -> int:
    """Execute anti-pattern case registry actions."""
    if args.config and not Path(args.config).is_file():
        sys.stderr.write(f"Error: Configuration file not found: {args.config}\n")
        return 2

    config = load_config(args.config)
    db_path = args.db_path or config.cases.registry_path
    registry = CaseRegistry(db_path)

    if args.case_action == "add":
        cause = args.cause or f"Anti-pattern violation under {args.motivation}"
        tags = tuple(t.strip() for t in args.tags.split(",") if t.strip())
        valid_mot_vals = {m.value for m in BadMotivationType}
        if args.motivation not in valid_mot_vals:
            valid_list = ", ".join(sorted(valid_mot_vals))
            sys.stderr.write(
                f"Error: Invalid motivation '{args.motivation}'. Must be one of: {valid_list}\n"
            )
            return 2
        mot_val = BadMotivationType(args.motivation)
        case = AntiPatternCase(
            case_id=args.case_id,
            motivation=mot_val,
            title=args.title,
            bad_code_or_behavior=args.snippet,
            guided_code_or_rule=args.guidance,
            fatal_cause_analysis=cause,
            tags=tags,
        )
        try:
            registry.add_case(case)
            sys.stdout.write(
                f"Successfully added case '{case.case_id}' to {registry.storage_path}.\n"
            )
            return 0
        except HarnessError as err:
            sys.stderr.write(f"Failed to add case: {err}\n")
            return 1

    if args.case_action == "list":
        cases = registry.list_cases(motivation=args.motivation, filter_by=args.filter)
        if args.format == "json":
            sys.stdout.write(
                json.dumps(
                    [case_to_dict(c) for c in cases], indent=2, ensure_ascii=False
                )
                + "\n"
            )
        else:
            for c in cases:
                sys.stdout.write(f"[{c.case_id}] {c.title} ({c.motivation.value})\n")
        return 0

    return 2


def _handle_init(args: argparse.Namespace) -> int:
    """Initialize Square config, agent instructions, and hooks in target directory."""
    parsed_layers = (
        [item.strip() for item in args.layers.split(",") if item.strip()]
        if args.layers is not None
        else None
    )
    summary = init_project(
        Path(args.path), force=args.force, layers=parsed_layers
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
    for rel_path, status in summary["files"].items():
        sys.stdout.write(f"  - {rel_path}: {status}\n")
    return 0


def _load_hook_gate_config(
    config_path: str | None,
    payload: Mapping[str, Any],
) -> GateConfig:
    """Load GateConfig from explicit path or upward ancestor discovery."""
    if config_path:
        return load_config(config_path).gates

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
    return load_config(None, search_dirs=search_dirs).gates


def _handle_hook(args: argparse.Namespace) -> int:
    """Evaluate agent hook JSON payload from stdin and write JSON decision."""
    if args.config and not Path(args.config).is_file():
        sys.stderr.write(f"Error: Configuration file not found: {args.config}\n")
        return 2

    raw_stdin = sys.stdin.read()
    payload = parse_hook_stdin(raw_stdin)
    gate_config = _load_hook_gate_config(args.config, payload)
    decision = evaluate_hook_stdin(payload, agent=args.agent, config=gate_config)
    sys.stdout.write(json.dumps(decision, ensure_ascii=False) + "\n")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run harness CLI entrypoint and handle command execution."""
    parser = _build_parser()
    try:
        args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        if args.subcommand == "check":
            code = _handle_check(args)
        elif args.subcommand == "intercept":
            code = _handle_intercept(args)
        elif args.subcommand == "review":
            code = _handle_review(args)
        elif args.subcommand == "case":
            code = _handle_case(args)
        elif args.subcommand == "init":
            code = _handle_init(args)
        elif args.subcommand == "hook":
            code = _handle_hook(args)
        else:
            sys.stderr.write(f"Unknown subcommand: {args.subcommand}\n")
            code = 2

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
