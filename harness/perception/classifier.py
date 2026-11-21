"""Real-time command classifier and purposeless self-check interception engine."""

import os
from pathlib import Path
import re
import shlex
from typing import Sequence

from harness.config.schema import GateConfig
from harness.foundation.exceptions import BehavioralInterceptionError
from harness.foundation.types import (
    BadMotivationType,
    ExecutionContext,
    GateStatus,
    InterceptResult,
)
from harness.perception.questions import QuestionGenerator
from harness.perception.router import TieredRouter

HASH_COMMANDS: frozenset[str] = frozenset(
    {
        "sha256sum",
        "md5sum",
        "sha1sum",
        "sha512sum",
        "sha224sum",
        "sha384sum",
        "shasum",
        "cksum",
        "b2sum",
    }
)

TEST_RUNNERS: frozenset[str] = frozenset(
    {
        "pytest",
        "py.test",
    }
)

OBSOLETE_PATTERNS: tuple[str, ...] = (
    "tests/legacy/",
    "tests/obsolete/",
    "_dead.py",
    "_deprecated.py",
    ".bak",
    ".old",
    ".orig",
)

ENV_VAR_PATTERN: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")

PYTEST_OPTIONS_WITH_ARGS: frozenset[str] = frozenset(
    {
        "-c",
        "--config-file",
        "-o",
        "--override-ini",
        "-W",
        "--pythonwarnings",
        "-p",
        "-r",
        "--rootdir",
        "--import-mode",
        "--tb",
        "--show-capture",
        "--capture",
        "--color",
        "--pastebin",
        "--junit-xml",
        "--junitxml",
        "--basetemp",
        "--confcutdir",
        "--maxfail",
        "--durations",
        "--durations-min",
        "--ignore",
        "--ignore-glob",
        "--deselect",
        "--log-level",
        "--log-format",
        "--log-date-format",
        "--log-cli-level",
        "--log-cli-format",
        "--log-cli-date-format",
        "--log-file",
        "--log-file-level",
        "--log-file-format",
        "--log-file-date-format",
        "-n",
        "--cov",
    }
)

UNSCOPED_TEST_TARGETS: frozenset[str] = frozenset(
    {".", "tests", "test", "discover", "tests/*", "test/*"}
)

RE_SELF_CONTAINED_REDIR: re.Pattern[str] = re.compile(r"^[0-9]*(?:>&|<&)[0-9\-]+$")
RE_STANDALONE_REDIR: re.Pattern[str] = re.compile(
    r"^(?:[0-9]*(?:>>|>&|>\||>|<<<|<<|<>|<)|&>>|&>)$"
)
RE_ATTACHED_REDIR: re.Pattern[str] = re.compile(
    r"^(?:[0-9]*(?:>>|>&|>\||>|<<<|<<|<>|<&|<)|&>>|&>)\S+"
)


def _filter_redirections(args: list[str]) -> list[str]:
    """Filter out shell redirection operators and their target file operands."""
    filtered: list[str] = []
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if RE_SELF_CONTAINED_REDIR.match(arg):
            idx += 1
            continue
        if RE_STANDALONE_REDIR.match(arg):
            idx += 2
            continue
        if RE_ATTACHED_REDIR.match(arg):
            idx += 1
            continue
        filtered.append(arg)
        idx += 1
    return filtered


def _extract_balanced(
    text: str, open_chars: tuple[str, ...], close_char: str
) -> list[str]:
    """Extract contents of balanced delimiters, matching prefixes like '$(', '<(', '>(' or '('."""
    results: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        matched_prefix = None
        for prefix in open_chars:
            if text.startswith(prefix, i):
                matched_prefix = prefix
                break
        if matched_prefix:
            start = i + len(matched_prefix)
            depth = 1
            j = start
            while j < n and depth > 0:
                c = text[j]
                if c == close_char:
                    depth -= 1
                    if depth == 0:
                        break
                elif c == matched_prefix[-1]:
                    depth += 1
                j += 1
            if depth == 0:
                inner = text[start:j].strip()
                if inner:
                    results.append(inner)
                    results.extend(_extract_subshells(inner))
                i = j + 1
                continue
        i += 1
    return results


def _extract_backticks(text: str) -> list[str]:
    """Extract backtick expressions including nested and escaped backticks."""
    results: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        if text[i] == "`" and (i == 0 or text[i - 1] != "\\"):
            start = i + 1
            j = start
            while j < n:
                if text[j] == "`" and text[j - 1] != "\\":
                    break
                j += 1
            if j < n and text[j] == "`":
                inner = text[start:j].strip()
                if inner:
                    results.append(inner)
                    unescaped = inner.replace(r"\`", "`")
                    if unescaped != inner:
                        results.append(unescaped)
                    results.extend(_extract_subshells(unescaped))
                i = j + 1
                continue
        i += 1
    return results


def _extract_braces(text: str) -> list[str]:
    """Extract command blocks wrapped in command braces '{ ... }'."""
    results: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        if text[i] == "{" and (i == 0 or text[i - 1] in " \t;&|\r\n"):
            start = i + 1
            depth = 1
            j = start
            while j < n and depth > 0:
                c = text[j]
                if c == "}":
                    depth -= 1
                    if depth == 0:
                        break
                elif c == "{":
                    depth += 1
                j += 1
            if depth == 0:
                inner = text[start:j].strip().rstrip(";").strip()
                if inner:
                    results.append(inner)
                    results.extend(_extract_subshells(inner))
                i = j + 1
                continue
        i += 1
    return results


def _extract_subshells(cmd_str: str) -> list[str]:
    """Extract command expressions from subshells $(...), <(...), >(...), (...), {...}, and backticks."""
    results: list[str] = []
    results.extend(_extract_balanced(cmd_str, ("$(", "<(", ">(", "("), ")"))
    results.extend(_extract_braces(cmd_str))
    results.extend(_extract_backticks(cmd_str))
    seen: set[str] = set()
    deduped: list[str] = []
    for r in results:
        if r not in seen and r != cmd_str.strip():
            seen.add(r)
            deduped.append(r)
    return deduped


def _split_sub_commands(cmd_str: str) -> list[str]:
    """Split compound shell commands on pipe, conditional, and background operators."""
    parts = TieredRouter.split_compound_command(cmd_str)
    subshells: list[str] = _extract_subshells(cmd_str)
    for p in parts:
        subshells.extend(_extract_subshells(p))
    expanded_subshells: list[str] = []
    for s in subshells:
        expanded_subshells.extend(TieredRouter.split_compound_command(s))
    seen: set[str] = set()
    result: list[str] = []
    for s in parts + subshells + expanded_subshells:
        if s not in seen:
            seen.add(s)
            result.append(s)
    return result


def _tokenize(cmd_str: str) -> list[str]:
    """Tokenize a shell command string safely with POSIX comment stripping."""
    try:
        return shlex.split(cmd_str, comments=True)
    except ValueError:
        clean_lines = [line.split("#", 1)[0] for line in cmd_str.splitlines()]
        return " ".join(clean_lines).split()


def _strip_leading_env(tokens: list[str]) -> list[str]:
    """Strip leading environment variable assignments and env wrapper."""
    idx = 0
    if idx < len(tokens) and Path(tokens[idx]).name == "env":
        idx += 1
        while idx < len(tokens) and tokens[idx].startswith("-"):
            if tokens[idx] in ("-u", "--unset") and idx + 1 < len(tokens):
                idx += 2
            else:
                idx += 1

    while idx < len(tokens) and ENV_VAR_PATTERN.match(tokens[idx]):
        idx += 1

    return tokens[idx:]


RE_INFINITE_LOOP: re.Pattern[str] = re.compile(
    r"(?:\bwhile\s+(?:true\b|:(?=[;\s]|$))|\buntil\s+false\b|\bfor\s*\(\(\s*;\s*;\s*\)\))",
    re.IGNORECASE,
)
RE_BUCK_PASSING: re.Pattern[str] = re.compile(
    r"(?:\b(?:May I|Should I|Can I|Shall I|Do you want me to|Would you like me to)\b|(?:我可以|需要我|请示|确认下))",
    re.IGNORECASE,
)
RE_BARE_BUCK_PASSING: re.Pattern[str] = re.compile(
    r"^(?:请)?(?:(?:May I|Should I|Can I|Shall I|Do you want me to|Would you like me to)\b|(?:我可以|需要我|请示|确认下))",
    re.IGNORECASE,
)
RE_OUT_REDIR: re.Pattern[str] = re.compile(
    r"^(?:[0-9]*(?:>>|>&|>\||>)|&>>|&>)(?:\S*)$"
)
READ_COMMANDS: frozenset[str] = frozenset(
    {"cat", "head", "tail", "less", "more", "bat", "view", "nl", "sed", "awk", "grep"}
)
COSMETIC_FLAGS: frozenset[str] = frozenset(
    {
        "-v",
        "-vv",
        "-vvv",
        "-q",
        "-qq",
        "-s",
        "-sv",
        "-vs",
        "-vvs",
        "--verbose",
        "--quiet",
        "--capture=no",
        "--capture=sys",
        "--capture=fd",
        "--color=yes",
        "--color=no",
        "--color=auto",
        "--disable-warnings",
        "--no-header",
        "--no-summary",
    }
)


def _is_cosmetic_flag(token: str) -> bool:
    """Check if token is a cosmetic test runner flag that does not alter test execution target."""
    if token in COSMETIC_FLAGS or token.startswith(
        ("--color=", "--tb=", "--show-capture=", "--capture=")
    ):
        return True
    if token.startswith("-") and not token.startswith("--"):
        chars = token[1:]
        return bool(chars) and set(chars).issubset({"v", "q", "s"})
    return False


def _is_test_command(cmd_str: str) -> bool:
    """Identify if command executes a test suite runner."""
    tokens = _strip_leading_env(_tokenize(cmd_str))
    if not tokens:
        return False
    base = Path(tokens[0]).name
    if base in TEST_RUNNERS:
        return True
    if (base == "py" or base.startswith("python")) and "-m" in tokens:
        m_idx = tokens.index("-m")
        if m_idx + 1 < len(tokens) and tokens[m_idx + 1] in (
            "pytest",
            "unittest",
            "py.test",
        ):
            return True
    return False


def _normalize_command(cmd_str: str) -> str:
    """Normalize command by stripping cosmetic flags and redirections for equivalent matching."""
    tokens = _filter_redirections(_strip_leading_env(_tokenize(cmd_str)))
    if not tokens:
        return ""
    if not _is_test_command(cmd_str):
        return " ".join(tokens)

    # Normalize runner prefixes like 'python -m pytest' -> 'pytest'
    base = Path(tokens[0]).name
    if (base == "py" or base.startswith("python")) and "-m" in tokens:
        m_idx = tokens.index("-m")
        if m_idx + 1 < len(tokens) and tokens[m_idx + 1] in (
            "pytest",
            "unittest",
            "py.test",
        ):
            tokens = [tokens[m_idx + 1]] + tokens[m_idx + 2 :]

    filtered: list[str] = []
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if _is_cosmetic_flag(tok):
            idx += 1
            continue
        if (
            tok == "--color"
            and idx + 1 < len(tokens)
            and tokens[idx + 1] in ("yes", "no", "auto")
        ):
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
        sub_cmds = _split_sub_commands(command)

        tokens = _strip_leading_env(_tokenize(command))
        base_cmd = Path(tokens[0]).name if tokens else ""
        is_search_tool = base_cmd in ("grep", "egrep", "fgrep", "rg", "ag", "find")

        # 1. Check micro-permission buck-passing queries
        if self._check_buck_passing(command):
            return (
                "buck_passing_query",
                BadMotivationType.BUCK_PASSING,
                f"Micro-permission buck-passing query detected: '{command}'.",
            )

        # 2. Check infinite loops or missing stopping conditions
        if not is_search_tool and (
            RE_INFINITE_LOOP.search(command)
            or any(self._check_watch_command(sub) for sub in sub_cmds)
        ):
            return (
                "unconstrained_sweep",
                BadMotivationType.DEFENSIVE_ANXIETY,
                f"Command contains infinite loop or missing stopping condition: '{command}'.",
            )

        # 3. Check purposeless hash rituals
        if cfg.intercept_hash_checks:
            for sub in sub_cmds:
                if self._check_hash_ritual(sub):
                    return (
                        "purposeless_hash_check",
                        BadMotivationType.DEFENSIVE_ANXIETY,
                        f"Purposeless file hash calculation detected in command: '{sub}'.",
                    )

        # 4. Check unconstrained test runs
        if cfg.intercept_unscoped_tests:
            for sub in sub_cmds:
                if self._check_unconstrained_test(sub):
                    return (
                        "unconstrained_test_run",
                        BadMotivationType.DEFENSIVE_ANXIETY,
                        f"Unconstrained repository-wide test sweep detected in command: '{sub}'.",
                    )

        # 5. Check post-verification extra file reads
        if context is not None and self._check_post_verification_read(command, context):
            return (
                "post_verification_extra_read",
                BadMotivationType.DEFENSIVE_ANXIETY,
                f"Unprompted post-verification file read detected in '{command}' after test completion.",
            )

        # 6. Check duplicate verification checks
        if cfg.intercept_repeated_checks and context is not None:
            if self._check_duplicate_verification(command, context):
                return (
                    "duplicate_verification_check",
                    BadMotivationType.DEFENSIVE_ANXIETY,
                    f"Duplicate verification executed without any intervening file edits: '{command}'.",
                )

        # 7. Check obsolete or dead test targets
        for sub in sub_cmds:
            if self._check_obsolete_test(sub):
                return (
                    "unrelated_or_obsolete_check",
                    BadMotivationType.DEFENSIVE_ANXIETY,
                    f"Command targets obsolete or dead test files: '{sub}'.",
                )

        return None, None, None

    def _check_buck_passing(self, command: str) -> bool:
        """Detect unredirected echo/printf permission questions or bare natural-language queries."""
        if not RE_BUCK_PASSING.search(command):
            return False
        for pipeline in TieredRouter.split_compound_command(command, split_pipes=False):
            stages = TieredRouter.split_compound_command(pipeline, split_pipes=True)
            if not stages:
                continue
            final_stage = stages[-1].strip()
            while (
                len(final_stage) >= 2
                and (final_stage[0], final_stage[-1]) in (("(", ")"), ("{", "}"))
            ):
                final_stage = final_stage[1:-1].strip().rstrip(";").strip()
            tokens = _strip_leading_env(_tokenize(final_stage))
            if not tokens:
                continue
            base = Path(tokens[0]).name.lower()
            stem = base[:-4] if base.endswith(".exe") else base
            if stem in ("echo", "printf"):
                has_out_redir = any(RE_OUT_REDIR.match(t) for t in tokens)
                if not has_out_redir and RE_BUCK_PASSING.search(" ".join(tokens[1:])):
                    return True
            elif RE_BARE_BUCK_PASSING.match(final_stage):
                return True
        return False

    def _check_watch_command(self, cmd_str: str) -> bool:
        """Detect execution of watch command at executable position."""
        for sub in _extract_subshells(cmd_str):
            if self._check_watch_command(sub):
                return True

        tokens = _strip_leading_env(_tokenize(cmd_str))
        if not tokens:
            return False

        return Path(tokens[0]).name == "watch"

    def _check_hash_ritual(self, cmd_str: str) -> bool:
        """Detect file hash calculations (e.g. sha256sum, md5sum, git hash-object)."""
        for sub in _extract_subshells(cmd_str):
            if self._check_hash_ritual(sub):
                return True

        tokens = _strip_leading_env(_tokenize(cmd_str))
        if not tokens:
            return False

        # Direct hash binary
        base_cmd = Path(tokens[0]).name
        if base_cmd in HASH_COMMANDS:
            return True

        # busybox / toybox wrappers
        if base_cmd in ("busybox", "toybox") and len(tokens) > 1:
            if any(t in HASH_COMMANDS for t in tokens[1:]):
                return True

        # git hash-object with optional flags: git --no-pager hash-object
        if base_cmd == "git":
            subcmds = [t for t in tokens[1:] if not t.startswith("-")]
            if subcmds and subcmds[0] == "hash-object":
                return True

        # openssl dgst or openssl sha256 / md5
        if base_cmd == "openssl":
            subcmds = [t for t in tokens[1:] if not t.startswith("-")]
            if subcmds and subcmds[0] in (
                "dgst", "md5", "sha1", "sha224", "sha256", "sha384", "sha512"
            ):
                return True

        # python -c "import hashlib..."
        if "hashlib" in cmd_str:
            return True

        return False

    def _check_unconstrained_test(self, cmd_str: str) -> bool:
        """Detect unconstrained test execution without specific test file targeting."""
        for sub in _extract_subshells(cmd_str):
            if self._check_unconstrained_test(sub):
                return True

        tokens = _strip_leading_env(_tokenize(cmd_str))
        if not tokens:
            return False

        # Identify test runner and arguments
        args: list[str] = []
        is_test_runner = False

        base_cmd = Path(tokens[0]).name
        if base_cmd in TEST_RUNNERS:
            is_test_runner = True
            args = tokens[1:]
        elif (base_cmd == "py" or base_cmd.startswith("python")) and "-m" in tokens:
            m_idx = tokens.index("-m")
            if m_idx + 1 < len(tokens) and tokens[m_idx + 1] in (
                "pytest",
                "unittest",
                "py.test",
            ):
                is_test_runner = True
                args = tokens[m_idx + 2 :]

        if not is_test_runner:
            return False

        # Filter out redirection operators and their target operands
        filtered_args = _filter_redirections(args)

        # Inspect arguments for targeting
        has_k_or_m = False
        positional_targets: list[str] = []
        idx = 0
        while idx < len(filtered_args):
            arg = filtered_args[idx]
            if arg in (";", "&&", "||", "|", "&"):
                break
            if arg in ("-k", "-m"):
                has_k_or_m = True
                idx += 2
                continue
            if arg.startswith("-k=") or arg.startswith("-m="):
                has_k_or_m = True
                idx += 1
                continue
            if arg in PYTEST_OPTIONS_WITH_ARGS:
                idx += 2
                continue
            if arg.startswith("-"):
                idx += 1
                continue
            positional_targets.append(arg)
            idx += 1

        # If filtered by expression (-k / -m), it is considered constrained
        if has_k_or_m:
            return False

        # If no positional targets, it runs everything unconstrained
        if not positional_targets:
            return True

        # If targeting entire repository or entire tests/ dir
        if all(
            os.path.normpath(t) in UNSCOPED_TEST_TARGETS for t in positional_targets
        ):
            return True

        return False

    def _check_duplicate_verification(
        self,
        command: str,
        context: ExecutionContext,
    ) -> bool:
        """Detect repeating identical checks when zero files have been modified."""
        clean_cmd = _normalize_command(command)
        if not clean_cmd or not context.history_commands:
            return False

        normalized_history = {_normalize_command(h) for h in context.history_commands}
        normalized_history.discard("")
        if not context.modified_files and clean_cmd in normalized_history:
            return True

        return False

    def _check_post_verification_read(
        self,
        command: str,
        context: ExecutionContext,
    ) -> bool:
        """Detect unprompted source file reads immediately following a test run without edits."""
        if context.modified_files or not context.history_commands:
            return False
        tokens = _strip_leading_env(_tokenize(command))
        if not tokens or Path(tokens[0]).name not in READ_COMMANDS:
            return False
        if not any(_is_test_command(h) for h in context.history_commands):
            return False
        source_exts = (
            ".py", ".pyw", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
            ".go", ".rs", ".java", ".kt", ".c", ".cc", ".cpp", ".h", ".hpp",
            ".cs", ".rb", ".php", ".swift", ".scala", ".sh", ".sql",
        )
        return any(
            t.lower().endswith(source_exts)
            for t in tokens[1:]
            if not t.startswith("-")
        )

    def _check_obsolete_test(self, cmd_str: str) -> bool:
        """Detect attempts to run tests in obsolete or dead test directories."""
        tokens = _strip_leading_env(_tokenize(cmd_str))
        for tok in tokens:
            for pattern in OBSOLETE_PATTERNS:
                if pattern in tok:
                    return True
        return False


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
            return self._router.is_fast_path_command(
                files_or_command
            ) or self._router.is_fast_path_file(files_or_command)
        return all(self._router.is_fast_path_file(f) for f in files_or_command)

    def intercept(
        self,
        command: str,
        context: ExecutionContext | None = None,
    ) -> InterceptResult:
        """Inspect command and return InterceptResult (ALLOW, FAST_PATH, INTERCEPT_WITH_QUESTION)."""
        exec_ctx = context or ExecutionContext(command=command, working_dir="")

        # 1. Run classifier checks across all sub-commands first
        rule_name, motivation, description = self.classify(
            command, exec_ctx, self._config
        )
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

        # 2. Check if all sub-commands qualify for fast path
        sub_cmds = _split_sub_commands(command)
        if sub_cmds and all(self._router.is_fast_path_command(sub) for sub in sub_cmds):
            return InterceptResult(
                status=GateStatus.FAST_PATH,
                matched_rule="fast_path_bypass",
                reason=f"Formatting or documentation command '{command}' approved via fast-path.",
            )

        # 3. Default allow
        return InterceptResult(
            status=GateStatus.ALLOW,
            matched_rule="allowed",
            reason="Command approved for execution.",
        )

    def intercept_or_raise(
        self,
        command: str,
        context: ExecutionContext | None = None,
    ) -> InterceptResult:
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
