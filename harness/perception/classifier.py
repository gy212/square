"""Real-time command classifier and purposeless self-check interception engine."""

import ast
import os
import re
from typing import Sequence

from harness.config.schema import GateConfig
from harness.foundation.exceptions import BehavioralInterceptionError
from harness.foundation.types import BadMotivationType, ExecutionContext, GateStatus, InterceptResult
from harness.perception.questions import QuestionGenerator
from harness.perception.router import TieredRouter
from harness.perception.shell_lexer import (
    scan_stage_redirections,
    split_compound_command,
    split_sub_commands,
    tokenize_shell,
)
from harness.perception.shell_parser import (
    CommandInvocation,
    ENV_VAR_PATTERN,
    collect_command_layers,
    extract_python_inline_code,
    extract_python_module,
    iter_command_invocations,
    normalize_executable_name,
    unwrap_command_tokens,
)

HASH_COMMANDS: frozenset[str] = frozenset(
    {"sha256sum", "md5sum", "sha1sum", "sha512sum", "sha224sum", "sha384sum", "shasum", "cksum", "b2sum"}
)
TEST_RUNNERS: frozenset[str] = frozenset({"pytest", "py.test"})
OBSOLETE_PATTERNS: tuple[str, ...] = (
    "tests/legacy/",
    "tests/obsolete/",
    "_dead.py",
    "_deprecated.py",
    ".bak",
    ".old",
    ".orig",
)
PYTEST_OPTIONS_WITH_ARGS: frozenset[str] = frozenset({
    "-c", "--config-file", "-o", "--override-ini", "-W", "--pythonwarnings", "-p", "-r",
    "--rootdir", "--import-mode", "--tb", "--show-capture", "--capture", "--color", "--pastebin",
    "--junit-xml", "--junitxml", "--basetemp", "--confcutdir", "--maxfail", "--durations",
    "--durations-min", "--ignore", "--ignore-glob", "--deselect", "--log-level", "--log-format",
    "--log-date-format", "--log-cli-level", "--log-cli-format", "--log-cli-date-format",
    "--log-file", "--log-file-level", "--log-file-format", "--log-file-date-format",
    "-n", "--numprocesses", "--dist", "--assert", "--tx", "--rsyncdir",
    "--max-worker-restart", "--verbosity", "--doctest-glob",
    "--cov", "--cov-report", "--cov-config", "--cov-fail-under",
})
UNITTEST_OPTIONS_WITH_ARGS: frozenset[str] = frozenset({"-p", "--pattern", "-t", "--top-level-directory", "--durations"})
_RUNNER_SHORT_SPECS: dict[str, tuple[frozenset[str], frozenset[str], frozenset[str]]] = {
    "pytest": (
        frozenset({"k", "m"}),
        frozenset(),
        frozenset({"c", "o", "W", "p", "r", "n"}),
    ),
    "unittest": (
        frozenset({"k"}),
        frozenset({"s"}),
        frozenset({"p", "t"}),
    ),
}
UNSCOPED_TEST_TARGETS: frozenset[str] = frozenset(
    {".", "tests", "test", "tests/*", "test/*", "tests/**", "test/**", "*", "**"}
)
_GIT_VALUE_OPTS: frozenset[str] = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"}
)
_OPENSSL_HASH_SUBCOMMANDS: frozenset[str] = frozenset(
    {"dgst", "md5", "sha1", "sha224", "sha256", "sha384", "sha512"}
)
_HASHLIB_FALLBACK_RE: re.Pattern[str] = re.compile(
    r"\b(?:import\s+hashlib|from\s+hashlib\b|hashlib\s*\.)"
)

RE_INFINITE_LOOP: re.Pattern[str] = re.compile(
    r"(?:\bwhile\s+(?:true\b|:(?=[;\s&|]|$))|\buntil\s+false\b|\bfor\s*\(\(\s*;\s*;\s*\)\))",
    re.IGNORECASE,
)
_LOOP_PREFIX_TOKENS: frozenset[str] = frozenset(
    {"!", "if", "then", "elif", "else", "do", "exec", "time", "-p"}
)
_CLAUSE_START: str = r"""(?:^|[\n.!?;:。！？；：]\s*["'「『（(]?)"""
_EN_BUCK_PASSING: str = (
    r"(?:"
    rf"{_CLAUSE_START}(?:May|Should|Can|Shall)\s+I\b(?:\s+\w+|\s*[?？])"
    r"|\b(?:Should|Can|Shall)\s+I\b(?:\s+\w+|\s*[?？])"
    r"|\bMay\s+I\b[^.!?\n。！？]{0,60}[?？]"
    r"|\b(?:Do\s+you\s+want|Would\s+you\s+like)\s+me\s+to\b"
    r")"
)
_ZH_Q_PARTICLE: str = r"""(?:吗|(?<![什怎那这要])么)(?=[?？!！"'”’」』]|[ \t]*(?:$|[\r\n]|\\n))"""
_ZH_Q_END: str = rf"(?:[?？]|{_ZH_Q_PARTICLE})"
_ZH_BUCK_PASSING: str = (
    r"(?:"
    r"(?:是否需要我|我是否(?:可以|需要)|要不要我)"
    rf"|(?:我可以|我能|(?:还)?需要我|要我)(?!们)[^。！!\n]{{0,30}}{_ZH_Q_END}"
    r"|请问(?:是否|能否|可否|可以|需要|要不要|要|还|下一步|我(?:可以|能))"
    r"|(?:是否|能否|可否)(?:可以|需要)?(?:继续|开始|执行|修改|提交|删除|运行|推进)"
    rf"|(?:可以|能够?|(?:还)?需要)(?:继续|开始|执行|修改|提交|删除|运行|推进)[^。！!\n]{{0,20}}{_ZH_Q_END}"
    rf"|(?:请示|(?<!已)确认)[^。！!\n]{{0,30}}{_ZH_Q_END}"
    rf"|{_CLAUSE_START}请示(?!(?:白名单|规范|契约|文档|说明|边界|记录|机制|流程|规则|模板|示例))[^。！!\n]{{2,24}}"
    r")"
)
_RE_BUCK_PREFILTER: re.Pattern[str] = re.compile(
    r"\b(?:May|Should|Can|Shall)\s+I\b|\b(?:Do\s+you\s+want|Would\s+you\s+like)\s+me\s+to\b"
    r"|是否|能否|可否|要不要|请问|请示|确认|我可以|我能|需要我|要我|可以|能够?|需要",
    re.IGNORECASE,
)
RE_BUCK_PASSING: re.Pattern[str] = re.compile(rf"(?:{_EN_BUCK_PASSING}|{_ZH_BUCK_PASSING})", re.IGNORECASE)
RE_BARE_BUCK_PASSING: re.Pattern[str] = re.compile(rf"^(?:{_EN_BUCK_PASSING}|{_ZH_BUCK_PASSING})", re.IGNORECASE)
_RE_ECHO_FLAG: re.Pattern[str] = re.compile(r"^-[neE]+$")
COSMETIC_FLAGS: frozenset[str] = frozenset({
    "-v", "-vv", "-vvv", "-q", "-qq", "-s", "-sv", "-vs", "-vvs", "--verbose", "--quiet",
    "--capture=no", "--capture=sys", "--capture=fd", "--color=yes", "--color=no",
    "--color=auto", "--disable-warnings", "--no-header", "--no-summary",
})


def _is_cosmetic_flag(token: str) -> bool:
    """Check if token is a cosmetic test runner flag that does not alter test execution target."""
    if token in COSMETIC_FLAGS or token.startswith(("--color=", "--tb=", "--show-capture=", "--capture=")):
        return True
    if token.startswith("-") and not token.startswith("--"):
        chars = token[1:]
        return bool(chars) and set(chars).issubset({"v", "q", "s"})
    return False


def _extract_test_runner(tokens: Sequence[str]) -> tuple[str | None, list[str]]:
    """Extract normalized test runner name ('pytest' or 'unittest') and remaining args."""
    if not tokens:
        return None, []
    base = normalize_executable_name(tokens[0])
    if base in TEST_RUNNERS:
        return ("pytest" if base == "py.test" else base), list(tokens[1:])
    mod_info = extract_python_module(tokens)
    if mod_info is not None:
        mod, rest = mod_info
        if mod in ("pytest", "py.test", "unittest"):
            return ("pytest" if mod == "py.test" else mod), rest
    return None, []


def _consume_short_option_value(
    args: Sequence[str], idx: int, pos: int, chars: str
) -> tuple[str | None, int]:
    """Extract attached or next-token value for a short option inside a cluster."""
    if pos + 1 < len(chars):
        val = chars[pos + 1 :]
        return (val[1:] if val.startswith("=") else val), idx + 1
    if idx + 1 < len(args):
        return args[idx + 1], idx + 2
    return None, idx + 1


def _parse_test_runner_args(runner: str, args: Sequence[str]) -> tuple[bool, list[str]]:
    """Parse test runner args into (has_non_empty_filter, positional_targets)."""
    has_valid_filter = False
    positional_targets: list[str] = []
    filter_chars, target_chars, value_chars = _RUNNER_SHORT_SPECS[runner]
    long_value_opts = UNITTEST_OPTIONS_WITH_ARGS if runner == "unittest" else PYTEST_OPTIONS_WITH_ARGS
    idx = 1 if (runner == "unittest" and args and args[0] == "discover") else 0
    while idx < len(args):
        arg = args[idx]
        if arg in (";", "&&", "||", "|", "&"):
            break
        if arg == "--":
            positional_targets.extend(args[idx + 1 :])
            break
        if arg.startswith("--"):
            if runner == "unittest" and arg == "--start-directory":
                if idx + 1 < len(args):
                    positional_targets.append(args[idx + 1])
                idx += 2
            elif runner == "unittest" and arg.startswith("--start-directory="):
                positional_targets.append(arg.split("=", 1)[1])
                idx += 1
            else:
                idx += 2 if arg in long_value_opts else 1
            continue
        if arg == "-":
            idx += 1
            continue
        if arg.startswith("-"):
            chars = arg[1:]
            next_idx = idx + 1
            for pos, ch in enumerate(chars):
                if ch in filter_chars:
                    val, next_idx = _consume_short_option_value(args, idx, pos, chars)
                    if val is not None and val.strip('"\' \t\r\n'):
                        has_valid_filter = True
                    break
                if ch in target_chars:
                    val, next_idx = _consume_short_option_value(args, idx, pos, chars)
                    if val is not None:
                        positional_targets.append(val)
                    break
                if ch in value_chars:
                    _, next_idx = _consume_short_option_value(args, idx, pos, chars)
                    break
            idx = next_idx
            continue
        positional_targets.append(arg)
        idx += 1
    return has_valid_filter, positional_targets


def _is_unscoped_test_target(target: str) -> bool:
    """Return True if target denotes a repository-wide sweep rather than a file or subdir."""
    norm = os.path.normpath(target.strip()).replace("\\", "/")
    if norm in UNSCOPED_TEST_TARGETS:
        return True
    stripped_glob = norm.rstrip("*").rstrip("/")
    if not stripped_glob and "*" in norm:
        return True
    return stripped_glob in UNSCOPED_TEST_TARGETS


def _is_obsolete_test_target(target: str) -> bool:
    """Return True if a test runner target references a legacy or dead test path."""
    raw = target.strip()
    if any(pattern in raw for pattern in OBSOLETE_PATTERNS):
        return True
    norm = os.path.normpath(raw).replace("\\", "/")
    if any(pattern in norm for pattern in OBSOLETE_PATTERNS):
        return True
    if norm in ("tests/legacy", "tests/obsolete") or norm.startswith(("tests/legacy/", "tests/obsolete/")):
        return True
    return raw.startswith(("tests.legacy.", "tests.obsolete.")) or raw in ("tests.legacy", "tests.obsolete")


def _extract_git_subcommand(tokens: Sequence[str]) -> str | None:
    """Return git subcommand name while skipping global git options and their arguments."""
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            return tokens[idx + 1] if idx + 1 < len(tokens) else None
        if tok in _GIT_VALUE_OPTS:
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        return tok
    return None


def _inline_python_uses_hashlib(code: str) -> bool:
    """Return True when inline Python code imports or references hashlib as code (not string text)."""
    if "hashlib" not in code:
        return False
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return bool(_HASHLIB_FALLBACK_RE.search(code))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(
            alias.name == "hashlib" or alias.name.startswith("hashlib.") for alias in node.names
        ):
            return True
        if isinstance(node, ast.ImportFrom) and node.module and (
            node.module == "hashlib" or node.module.startswith("hashlib.")
        ):
            return True
        if isinstance(node, ast.Name) and node.id == "hashlib":
            return True
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "__import__"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == "hashlib"
        ):
            return True
    return False


def _is_test_command(cmd_str: str) -> bool:
    """Identify if command (including wrapped or shell -c invocations) runs a test suite runner."""
    return any(_extract_test_runner(inv.tokens)[0] is not None for inv in iter_command_invocations(cmd_str))


def _normalize_command(cmd_str: str, *, max_depth: int = 16) -> str:
    """Normalize command by stripping wrappers, cosmetic flags, and redirections for equivalent matching."""
    _, cleaned = scan_stage_redirections(cmd_str)
    unwrapped = unwrap_command_tokens(tokenize_shell(cleaned))
    if unwrapped.shell_c_payload is not None and max_depth > 0:
        inner_norm = _normalize_command(unwrapped.shell_c_payload, max_depth=max_depth - 1)
        return f"sh -c {inner_norm}" if inner_norm else ""
    tokens = list(unwrapped.tokens)
    if not tokens:
        return ""
    runner, runner_args = _extract_test_runner(tokens)
    if runner is None:
        return " ".join(tokens)

    filtered: list[str] = [runner]
    idx = 0
    while idx < len(runner_args):
        tok = runner_args[idx]
        if _is_cosmetic_flag(tok):
            idx += 1
            continue
        if tok == "--color" and idx + 1 < len(runner_args) and runner_args[idx + 1] in ("yes", "no", "auto"):
            idx += 2
            continue
        if "/" in tok or tok.startswith((".", "/")):
            tok = os.path.normpath(tok)
        filtered.append(tok)
        idx += 1
    return " ".join(filtered)


class CommandClassifier:
    """Classifies agent shell commands and detects purposeless self-check rituals."""

    def classify(
        self,
        command: str,
        context: ExecutionContext | None = None,
        config: GateConfig | None = None,
    ) -> tuple[str | None, BadMotivationType | None, str | None]:
        """Inspect command and return (rule_name, motivation, description) if intercepted."""
        cfg = config or GateConfig()
        invocations, masked_layers = collect_command_layers(command)

        if self._check_buck_passing(command):
            return (
                "buck_passing_query",
                BadMotivationType.BUCK_PASSING,
                f"Micro-permission buck-passing query detected: '{command}'.",
            )
        if any(self._has_command_pos_loop(layer) for layer in masked_layers) or any(
            self._check_watch_invocation(inv) for inv in invocations
        ):
            return (
                "unconstrained_sweep",
                BadMotivationType.DEFENSIVE_ANXIETY,
                f"Command contains infinite loop or missing stopping condition: '{command}'.",
            )
        if cfg.intercept_hash_checks:
            for inv in invocations:
                if self._check_hash_invocation(inv):
                    return (
                        "purposeless_hash_check",
                        BadMotivationType.DEFENSIVE_ANXIETY,
                        f"Purposeless file hash calculation detected in command: '{inv.raw}'.",
                    )
        if cfg.intercept_unscoped_tests:
            for inv in invocations:
                if self._check_unconstrained_test_invocation(inv):
                    return (
                        "unconstrained_test_run",
                        BadMotivationType.DEFENSIVE_ANXIETY,
                        f"Unconstrained repository-wide test sweep detected in command: '{inv.raw}'.",
                    )
        if (
            cfg.intercept_repeated_checks
            and context is not None
            and self._check_duplicate_verification(command, context)
        ):
            return (
                "duplicate_verification_check",
                BadMotivationType.DEFENSIVE_ANXIETY,
                f"Duplicate verification executed without any intervening file edits: '{command}'.",
            )
        for inv in invocations:
            if self._check_obsolete_test_invocation(inv):
                return (
                    "unrelated_or_obsolete_check",
                    BadMotivationType.DEFENSIVE_ANXIETY,
                    f"Command targets obsolete or dead test files: '{inv.raw}'.",
                )
        return None, None, None

    def _check_buck_passing(self, command: str, *, max_depth: int = 8) -> bool:
        """Detect unredirected echo/printf, shell -c permission questions, or bare queries."""
        if max_depth < 0 or not _RE_BUCK_PREFILTER.search(command):
            return False
        for pipeline in split_compound_command(command, split_pipes=False):
            stages = split_compound_command(pipeline, split_pipes=True)
            if not stages:
                continue
            final_stage = stages[-1].strip()
            while len(final_stage) >= 2 and (final_stage[0], final_stage[-1]) in (("(", ")"), ("{", "}")):
                final_stage = final_stage[1:-1].strip().rstrip(";").strip()
            has_stdout_file, cleaned_stage = scan_stage_redirections(final_stage)
            unwrapped = unwrap_command_tokens(tokenize_shell(cleaned_stage))
            if unwrapped.shell_c_payload and not has_stdout_file and max_depth > 0:
                if self._check_buck_passing(unwrapped.shell_c_payload, max_depth=max_depth - 1):
                    return True
            tokens = list(unwrapped.tokens)
            if not tokens:
                continue
            stem = normalize_executable_name(tokens[0])
            if stem in ("echo", "printf"):
                if has_stdout_file:
                    continue
                msg_args = tokens[1:]
                if stem == "echo":
                    while msg_args and _RE_ECHO_FLAG.match(msg_args[0]):
                        msg_args = msg_args[1:]
                elif msg_args and msg_args[0] == "--":
                    msg_args = msg_args[1:]
                candidates = [" ".join(msg_args)]
                if stem == "printf" and len(msg_args) >= 2 and "%" in msg_args[0]:
                    candidates.append(" ".join(msg_args[1:]))
                if any(RE_BUCK_PASSING.search(c) for c in candidates if c):
                    return True
            elif RE_BARE_BUCK_PASSING.match(final_stage):
                return True
        return False

    def _has_command_pos_loop(self, masked_layer: str) -> bool:
        """Detect shell infinite-loop syntax at command position while ignoring command args."""
        for match in RE_INFINITE_LOOP.finditer(masked_layer):
            start = match.start()
            sep_idx = max((masked_layer.rfind(sep, 0, start) for sep in ";|&({`)\n\r"), default=-1)
            prefix_tokens = masked_layer[sep_idx + 1 : start].split()
            if all(
                tok in _LOOP_PREFIX_TOKENS or bool(ENV_VAR_PATTERN.match(tok))
                for tok in prefix_tokens
            ):
                return True
        return False

    def _check_watch_invocation(self, inv: CommandInvocation) -> bool:
        """Detect execution of watch command at unwrapped executable position."""
        return bool(inv.tokens) and normalize_executable_name(inv.tokens[0]) == "watch"

    def _check_hash_invocation(self, inv: CommandInvocation) -> bool:
        """Detect file hash calculations (sha256sum, git hash-object, openssl dgst, python hashlib)."""
        if not inv.tokens:
            return False
        base_cmd = normalize_executable_name(inv.tokens[0])
        if base_cmd in HASH_COMMANDS:
            return True
        if base_cmd in ("busybox", "toybox") and any(t in HASH_COMMANDS for t in inv.tokens[1:]):
            return True
        if base_cmd == "git":
            return _extract_git_subcommand(inv.tokens) == "hash-object"
        if base_cmd == "openssl":
            subcmds = [t for t in inv.tokens[1:] if not t.startswith("-")]
            return bool(subcmds) and subcmds[0] in _OPENSSL_HASH_SUBCOMMANDS
        mod_info = extract_python_module(inv.tokens)
        if mod_info is not None and mod_info[0] == "hashlib":
            return True
        inline_code = extract_python_inline_code(inv.tokens)
        if inline_code is not None:
            return _inline_python_uses_hashlib(inline_code)
        return False

    def _check_unconstrained_test_invocation(self, inv: CommandInvocation) -> bool:
        """Detect unconstrained test execution unless opted in or scoped to file/subdir/filter."""
        if inv.is_full_test_allowed:
            return False
        runner, args = _extract_test_runner(inv.tokens)
        if runner is None:
            return False
        has_valid_filter, positional_targets = _parse_test_runner_args(runner, args)
        if has_valid_filter:
            return False
        if not positional_targets:
            return True
        return any(_is_unscoped_test_target(t) for t in positional_targets)

    def _check_duplicate_verification(self, command: str, context: ExecutionContext) -> bool:
        """Detect repeating identical checks when zero files have been modified."""
        clean_cmd = _normalize_command(command)
        if not clean_cmd or not context.history_commands:
            return False
        normalized_history = {_normalize_command(h) for h in context.history_commands}
        normalized_history.discard("")
        return not context.modified_files and clean_cmd in normalized_history

    def _check_obsolete_test_invocation(self, inv: CommandInvocation) -> bool:
        """Detect test runner commands targeting obsolete or dead test paths."""
        runner, args = _extract_test_runner(inv.tokens)
        if runner is None:
            return False
        _, positional_targets = _parse_test_runner_args(runner, args)
        return any(_is_obsolete_test_target(t) for t in positional_targets)


class CommandInterceptor(CommandClassifier):
    """Dynamic perception gate intercepting commands and issuing heuristic challenges."""

    def __init__(
        self,
        config: GateConfig | None = None,
        question_generator: QuestionGenerator | None = None,
        router: TieredRouter | None = None,
    ) -> None:
        self._config = config or GateConfig()
        self._questions = question_generator or QuestionGenerator()
        self._router = router or TieredRouter(self._config)

    def is_fast_path(self, files_or_command: Sequence[str] | str) -> bool:
        """Check if files or command qualify for instantaneous fast-path bypass (<10ms)."""
        if isinstance(files_or_command, str):
            return self._router.is_fast_path_command(files_or_command) or self._router.is_fast_path_file(
                files_or_command
            )
        return all(self._router.is_fast_path_file(f) for f in files_or_command)

    def intercept(self, command: str, context: ExecutionContext | None = None) -> InterceptResult:
        """Inspect command and return InterceptResult (ALLOW, FAST_PATH, INTERCEPT_WITH_QUESTION)."""
        exec_ctx = context or ExecutionContext(command=command, working_dir="")
        rule_name, motivation, description = self.classify(command, exec_ctx, self._config)
        if rule_name and motivation:
            if rule_name == "duplicate_verification_check" and _is_test_command(command):
                motivation = BadMotivationType.SUNK_COST
            prompt = self._questions.generate_reflective_prompt(
                motivation=motivation,
                rule_name=rule_name,
                details={"command": command, "description": description},
            )
            question = self._questions.generate_question(motivation)
            if motivation == BadMotivationType.SUNK_COST and "决策" not in question:
                question = f"{question} 该重复操作无决策价值，请停手直奔业务核心。"
            return InterceptResult(
                status=GateStatus.INTERCEPT_WITH_QUESTION,
                matched_rule=rule_name,
                reason=prompt,
                question=question,
                motivation=motivation,
            )

        sub_cmds = split_sub_commands(command)
        if sub_cmds and all(self._router.is_fast_path_command(sub) for sub in sub_cmds):
            return InterceptResult(
                status=GateStatus.FAST_PATH,
                matched_rule="fast_path_bypass",
                reason=f"Formatting or documentation command '{command}' approved via fast-path.",
            )
        return InterceptResult(
            status=GateStatus.ALLOW,
            matched_rule="allowed",
            reason="Command approved for execution.",
        )

    def intercept_or_raise(self, command: str, context: ExecutionContext | None = None) -> InterceptResult:
        """Intercept command and raise BehavioralInterceptionError on gate interception."""
        result = self.intercept(command, context)
        if result.status == GateStatus.INTERCEPT_WITH_QUESTION:
            motivation = result.motivation or BadMotivationType.DEFENSIVE_ANXIETY
            raise BehavioralInterceptionError(
                message=result.reason,
                motivation=motivation,
                question=result.question or "",
                details={"matched_rule": result.matched_rule, "command": command},
            )
        return result
