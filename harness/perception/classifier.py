"""Real-time command classifier and purposeless self-check interception engine."""

import os
from pathlib import Path
import re
import shlex
from typing import Sequence

from harness.config.schema import GateConfig
from harness.foundation.exceptions import BehavioralInterceptionError
from harness.foundation.types import BadMotivationType, ExecutionContext, GateStatus, InterceptResult
from harness.perception.questions import QuestionGenerator
from harness.perception.router import TieredRouter

HASH_COMMANDS: frozenset[str] = frozenset({"sha256sum", "md5sum", "sha1sum", "sha512sum", "sha224sum", "sha384sum", "shasum", "cksum", "b2sum"})
TEST_RUNNERS: frozenset[str] = frozenset({"pytest", "py.test"})
OBSOLETE_PATTERNS: tuple[str, ...] = ("tests/legacy/", "tests/obsolete/", "_dead.py", "_deprecated.py", ".bak", ".old", ".orig")
ENV_VAR_PATTERN: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
PYTEST_OPTIONS_WITH_ARGS: frozenset[str] = frozenset({
    "-c", "--config-file", "-o", "--override-ini", "-W", "--pythonwarnings", "-p", "-r",
    "--rootdir", "--import-mode", "--tb", "--show-capture", "--capture", "--color", "--pastebin",
    "--junit-xml", "--junitxml", "--basetemp", "--confcutdir", "--maxfail", "--durations",
    "--durations-min", "--ignore", "--ignore-glob", "--deselect", "--log-level", "--log-format",
    "--log-date-format", "--log-cli-level", "--log-cli-format", "--log-cli-date-format",
    "--log-file", "--log-file-level", "--log-file-format", "--log-file-date-format", "-n", "--cov",
})
UNSCOPED_TEST_TARGETS: frozenset[str] = frozenset({".", "tests", "test", "discover", "tests/*", "test/*"})

RE_SELF_CONTAINED_REDIR: re.Pattern[str] = re.compile(r"^[0-9]*(?:>&|<&)[0-9\-]+$")
RE_STANDALONE_REDIR: re.Pattern[str] = re.compile(r"^(?:[0-9]*(?:>>|>&|>\||>|<<<|<<|<>|<)|&>>|&>)$")
RE_ATTACHED_REDIR: re.Pattern[str] = re.compile(r"^(?:[0-9]*(?:>>|>&|>\||>|<<<|<<|<>|<&|<)|&>>|&>)\S+")
RE_INFINITE_LOOP: re.Pattern[str] = re.compile(r"(?:\bwhile\s+(?:true\b|:(?=[;\s]|$))|\buntil\s+false\b|\bfor\s*\(\(\s*;\s*;\s*\)\))", re.IGNORECASE)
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
_RE_FD_DUP_TARGET: re.Pattern[str] = re.compile(r"^(?:[0-9]+-?|-)$")
_RE_ECHO_FLAG: re.Pattern[str] = re.compile(r"^-[neE]+$")
COSMETIC_FLAGS: frozenset[str] = frozenset({
    "-v", "-vv", "-vvv", "-q", "-qq", "-s", "-sv", "-vs", "-vvs", "--verbose", "--quiet",
    "--capture=no", "--capture=sys", "--capture=fd", "--color=yes", "--color=no",
    "--color=auto", "--disable-warnings", "--no-header", "--no-summary",
})


def _advance_quote(text: str, pos: int, quote: str) -> tuple[int, str] | None:
    """Advance past one quoted or backslash-escaped unit; return None for unquoted char."""
    ch = text[pos]
    if quote:
        if quote == '"' and ch == "\\" and pos + 1 < len(text):
            return pos + 2, quote
        return pos + 1, ("" if ch == quote else quote)
    if ch == "\\" and pos + 1 < len(text):
        return pos + 2, ""
    if ch in ("'", '"'):
        return pos + 1, ch
    return None


def _consume_redir_word(stage: str, pos: int) -> tuple[int, str, bool]:
    """Consume one shell operand from pos; return (end_pos, raw_word, had_quotes)."""
    n, k = len(stage), pos
    while k < n and stage[k] in " \t":
        k += 1
    if k >= n or stage[k] in ";&|#\r\n)<" or (stage[k] == ">" and stage[k : k + 2] != ">("):
        return k, "", False
    start, quote, had_quotes = k, "", False
    while k < n:
        if not quote and (
            stage[k] in " \t;&|#\r\n)<"
            or (stage[k] == ">" and not (k == start and stage[k : k + 2] == ">("))
        ):
            break
        step = _advance_quote(stage, k, quote)
        if step is not None:
            had_quotes = True
            k, quote = step
            continue
        k += 1
    return k, stage[start:k], had_quotes


def _scan_stage_redirections(stage: str) -> tuple[bool, str]:
    """Scan raw stage outside quotes for stdout file redirections and strip unquoted redirs."""
    n, i, quote, has_stdout_file = len(stage), 0, "", False
    out: list[str] = []
    while i < n:
        step = _advance_quote(stage, i, quote)
        if step is not None:
            next_i, quote = step
            out.append(stage[i:next_i])
            i = next_i
            continue
        ch = stage[i]
        if ch == "#" and (i == 0 or stage[i - 1] in " \t"):
            break
        if ch == "&" and stage[i : i + 2] == "&>":
            op_end = i + 3 if stage[i : i + 3] == "&>>" else i + 2
            end_pos, word, _ = _consume_redir_word(stage, op_end)
            if word:
                has_stdout_file = True
                out.append(" ")
                i = end_pos
                continue
        if ch == ">" and stage[i : i + 2] != ">(":
            fd_start = i
            while fd_start > 0 and stage[fd_start - 1].isdigit():
                fd_start -= 1
            fd_ok = fd_start < i and (fd_start == 0 or stage[fd_start - 1] in " \t;&|()")
            fd_str = stage[fd_start:i] if fd_ok else ""
            is_amp = stage[i : i + 2] == ">&"
            op_end = i + 2 if stage[i : i + 2] in (">&", ">>", ">|") else i + 1
            end_pos, word, had_quotes = _consume_redir_word(stage, op_end)
            if word:
                if fd_str:
                    del out[-len(fd_str) :]
                is_fd_dup = is_amp and not had_quotes and bool(_RE_FD_DUP_TARGET.match(word))
                if not is_fd_dup and fd_str in ("", "1") and (not is_amp or not fd_str):
                    has_stdout_file = True
                out.append(" ")
                i = end_pos
                continue
        out.append(ch)
        i += 1
    return has_stdout_file, "".join(out)


def _filter_redirections(args: list[str]) -> list[str]:
    """Filter out shell redirection operators and their target file operands."""
    filtered: list[str] = []
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if RE_STANDALONE_REDIR.match(arg):
            idx += 2
            continue
        if RE_SELF_CONTAINED_REDIR.match(arg) or RE_ATTACHED_REDIR.match(arg):
            idx += 1
            continue
        filtered.append(arg)
        idx += 1
    return filtered


def _extract_balanced(
    text: str, open_chars: tuple[str, ...], close_char: str, *, require_boundary_for: str = ""
) -> list[str]:
    """Extract contents of balanced delimiters such as $(...), <(...), (...), or {...}."""
    open_char = open_chars[-1][-1]
    if open_char not in text:
        return []
    results: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        pos = text.find(open_char, i)
        if pos == -1:
            break
        if require_boundary_for == open_char and pos > 0 and text[pos - 1] not in " \t;&|\r\n":
            i = pos + 1
            continue
        start = pos + 1
        depth = 1
        j = start
        while j < n and depth > 0:
            if text[j] == close_char:
                depth -= 1
                if depth == 0:
                    break
            elif text[j] == open_char:
                depth += 1
            j += 1
        if depth == 0:
            inner = text[start:j].strip()
            if open_char == "{":
                inner = inner.rstrip(";").strip()
            if inner:
                results.append(inner)
                results.extend(_extract_subshells(inner))
            i = j + 1
            continue
        i = pos + 1
    return results


def _extract_backticks(text: str) -> list[str]:
    """Extract backtick expressions including nested and escaped backticks."""
    if "`" not in text:
        return []
    results: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        pos = text.find("`", i)
        if pos == -1:
            break
        if pos > 0 and text[pos - 1] == "\\":
            i = pos + 1
            continue
        start = pos + 1
        j = start
        while j < n:
            end_pos = text.find("`", j)
            if end_pos == -1:
                j = n
                break
            if text[end_pos - 1] != "\\":
                j = end_pos
                break
            j = end_pos + 1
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
        i = pos + 1
    return results


def _extract_subshells(cmd_str: str) -> list[str]:
    """Extract command expressions from subshells $(...), <(...), >(...), (...), {...}, and backticks."""
    raw = (
        _extract_balanced(cmd_str, ("$(", "<(", ">(", "("), ")")
        + _extract_balanced(cmd_str, ("{",), "}", require_boundary_for="{")
        + _extract_backticks(cmd_str)
    )
    seen: set[str] = set()
    deduped: list[str] = []
    target = cmd_str.strip()
    for item in raw:
        if item not in seen and item != target:
            seen.add(item)
            deduped.append(item)
    return deduped


def _split_sub_commands(cmd_str: str) -> list[str]:
    """Split compound shell commands on pipe, conditional, and background operators."""
    parts = TieredRouter.split_compound_command(cmd_str)
    subshells: list[str] = _extract_subshells(cmd_str)
    for part in parts:
        subshells.extend(_extract_subshells(part))
    expanded: list[str] = []
    for sub in subshells:
        expanded.extend(TieredRouter.split_compound_command(sub))
    seen: set[str] = set()
    result: list[str] = []
    for item in parts + subshells + expanded:
        if item not in seen:
            seen.add(item)
            result.append(item)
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
            idx += 2 if tokens[idx] in ("-u", "--unset") and idx + 1 < len(tokens) else 1
    while idx < len(tokens) and ENV_VAR_PATTERN.match(tokens[idx]):
        idx += 1
    return tokens[idx:]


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
        return m_idx + 1 < len(tokens) and tokens[m_idx + 1] in (
            "pytest", "unittest", "py.test",
        )
    return False


def _normalize_command(cmd_str: str) -> str:
    """Normalize command by stripping cosmetic flags and redirections for equivalent matching."""
    tokens = _filter_redirections(_strip_leading_env(_tokenize(cmd_str)))
    if not tokens:
        return ""
    if not _is_test_command(cmd_str):
        return " ".join(tokens)

    base = Path(tokens[0]).name
    if (base == "py" or base.startswith("python")) and "-m" in tokens:
        m_idx = tokens.index("-m")
        if m_idx + 1 < len(tokens) and tokens[m_idx + 1] in (
            "pytest", "unittest", "py.test",
        ):
            tokens = [tokens[m_idx + 1]] + tokens[m_idx + 2 :]

    filtered: list[str] = []
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if _is_cosmetic_flag(tok):
            idx += 1
            continue
        if tok == "--color" and idx + 1 < len(tokens) and tokens[idx + 1] in ("yes", "no", "auto"):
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

        if self._check_buck_passing(command):
            return ("buck_passing_query", BadMotivationType.BUCK_PASSING, f"Micro-permission buck-passing query detected: '{command}'.")
        if not is_search_tool and (RE_INFINITE_LOOP.search(command) or any(self._check_watch_command(sub) for sub in sub_cmds)):
            return ("unconstrained_sweep", BadMotivationType.DEFENSIVE_ANXIETY, f"Command contains infinite loop or missing stopping condition: '{command}'.")
        if cfg.intercept_hash_checks:
            for sub in sub_cmds:
                if self._check_hash_ritual(sub):
                    return ("purposeless_hash_check", BadMotivationType.DEFENSIVE_ANXIETY, f"Purposeless file hash calculation detected in command: '{sub}'.")
        if cfg.intercept_unscoped_tests:
            for sub in sub_cmds:
                if self._check_unconstrained_test(sub):
                    return ("unconstrained_test_run", BadMotivationType.DEFENSIVE_ANXIETY, f"Unconstrained repository-wide test sweep detected in command: '{sub}'.")
        if cfg.intercept_repeated_checks and context is not None and self._check_duplicate_verification(command, context):
            return ("duplicate_verification_check", BadMotivationType.DEFENSIVE_ANXIETY, f"Duplicate verification executed without any intervening file edits: '{command}'.")
        for sub in sub_cmds:
            if self._check_obsolete_test(sub):
                return ("unrelated_or_obsolete_check", BadMotivationType.DEFENSIVE_ANXIETY, f"Command targets obsolete or dead test files: '{sub}'.")
        return None, None, None

    def _check_buck_passing(self, command: str) -> bool:
        """Detect unredirected echo/printf permission questions or bare natural-language queries."""
        if not _RE_BUCK_PREFILTER.search(command):
            return False
        for pipeline in TieredRouter.split_compound_command(command, split_pipes=False):
            stages = TieredRouter.split_compound_command(pipeline, split_pipes=True)
            if not stages:
                continue
            final_stage = stages[-1].strip()
            while len(final_stage) >= 2 and (final_stage[0], final_stage[-1]) in (("(", ")"), ("{", "}")):
                final_stage = final_stage[1:-1].strip().rstrip(";").strip()
            has_stdout_file, cleaned_stage = _scan_stage_redirections(final_stage)
            tokens = _strip_leading_env(_tokenize(cleaned_stage))
            if not tokens:
                continue
            base = Path(tokens[0]).name.lower()
            stem = base[:-4] if base.endswith(".exe") else base
            if stem in ("echo", "printf"):
                if has_stdout_file:
                    continue
                msg_args = _filter_redirections(tokens[1:])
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

    def _check_watch_command(self, cmd_str: str) -> bool:
        """Detect execution of watch command at executable position."""
        for sub in _extract_subshells(cmd_str):
            if self._check_watch_command(sub):
                return True
        tokens = _strip_leading_env(_tokenize(cmd_str))
        return bool(tokens) and Path(tokens[0]).name == "watch"

    def _check_hash_ritual(self, cmd_str: str) -> bool:
        """Detect file hash calculations (e.g. sha256sum, md5sum, git hash-object)."""
        for sub in _extract_subshells(cmd_str):
            if self._check_hash_ritual(sub):
                return True
        tokens = _strip_leading_env(_tokenize(cmd_str))
        if not tokens:
            return False
        base_cmd = Path(tokens[0]).name
        if base_cmd in HASH_COMMANDS:
            return True
        if base_cmd in ("busybox", "toybox") and any(t in HASH_COMMANDS for t in tokens[1:]):
            return True
        if base_cmd == "git":
            subcmds = [t for t in tokens[1:] if not t.startswith("-")]
            if subcmds and subcmds[0] == "hash-object":
                return True
        if base_cmd == "openssl":
            subcmds = [t for t in tokens[1:] if not t.startswith("-")]
            if subcmds and subcmds[0] in ("dgst", "md5", "sha1", "sha224", "sha256", "sha384", "sha512"):
                return True
        return "hashlib" in cmd_str

    def _check_unconstrained_test(self, cmd_str: str) -> bool:
        """Detect unconstrained test execution without specific test file targeting."""
        for sub in _extract_subshells(cmd_str):
            if self._check_unconstrained_test(sub):
                return True
        tokens = _strip_leading_env(_tokenize(cmd_str))
        if not tokens:
            return False
        args: list[str] = []
        is_test_runner = False
        base_cmd = Path(tokens[0]).name
        if base_cmd in TEST_RUNNERS:
            is_test_runner, args = True, tokens[1:]
        elif (base_cmd == "py" or base_cmd.startswith("python")) and "-m" in tokens:
            m_idx = tokens.index("-m")
            if m_idx + 1 < len(tokens) and tokens[m_idx + 1] in ("pytest", "unittest", "py.test"):
                is_test_runner, args = True, tokens[m_idx + 2 :]
        if not is_test_runner:
            return False

        filtered_args = _filter_redirections(args)
        has_k_or_m, positional_targets, idx = False, [], 0
        while idx < len(filtered_args):
            arg = filtered_args[idx]
            if arg in (";", "&&", "||", "|", "&"):
                break
            if arg in ("-k", "-m"):
                has_k_or_m, idx = True, idx + 2
                continue
            if arg.startswith(("-k=", "-m=")):
                has_k_or_m, idx = True, idx + 1
                continue
            if arg in PYTEST_OPTIONS_WITH_ARGS:
                idx += 2
                continue
            if arg.startswith("-"):
                idx += 1
                continue
            positional_targets.append(arg)
            idx += 1
        if has_k_or_m:
            return False
        if not positional_targets:
            return True
        return all(os.path.normpath(t) in UNSCOPED_TEST_TARGETS for t in positional_targets)

    def _check_duplicate_verification(self, command: str, context: ExecutionContext) -> bool:
        """Detect repeating identical checks when zero files have been modified."""
        clean_cmd = _normalize_command(command)
        if not clean_cmd or not context.history_commands:
            return False
        normalized_history = {_normalize_command(h) for h in context.history_commands}
        normalized_history.discard("")
        return not context.modified_files and clean_cmd in normalized_history

    def _check_obsolete_test(self, cmd_str: str) -> bool:
        """Detect attempts to run tests in obsolete or dead test directories."""
        tokens = _strip_leading_env(_tokenize(cmd_str))
        return any(pattern in tok for tok in tokens for pattern in OBSOLETE_PATTERNS)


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
            return self._router.is_fast_path_command(files_or_command) or self._router.is_fast_path_file(files_or_command)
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

        sub_cmds = _split_sub_commands(command)
        if sub_cmds and all(self._router.is_fast_path_command(sub) for sub in sub_cmds):
            return InterceptResult(
                status=GateStatus.FAST_PATH,
                matched_rule="fast_path_bypass",
                reason=f"Formatting or documentation command '{command}' approved via fast-path.",
            )
        return InterceptResult(status=GateStatus.ALLOW, matched_rule="allowed", reason="Command approved for execution.")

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
