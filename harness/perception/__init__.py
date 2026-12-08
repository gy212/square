"""L3 Dynamic command perception, heuristic questioning, and tiered routing."""

from harness.perception.classifier import CommandClassifier, CommandInterceptor
from harness.perception.questions import QuestionGenerator
from harness.perception.router import TieredRouter
from harness.perception.shell_lexer import (
    extract_subshells,
    has_unclosed_quote,
    mask_quoted_literals,
    scan_stage_redirections,
    split_compound_command,
    split_sub_commands,
    tokenize_shell,
)
from harness.perception.shell_parser import (
    CommandInvocation,
    UnwrappedCommand,
    collect_command_layers,
    extract_python_inline_code,
    extract_python_module,
    extract_shell_c_payload,
    filter_redirections,
    is_full_test_allowed,
    is_python_executable,
    iter_command_invocations,
    normalize_executable_name,
    unwrap_command_tokens,
)

__all__ = [
    "CommandClassifier",
    "CommandInterceptor",
    "CommandInvocation",
    "QuestionGenerator",
    "TieredRouter",
    "UnwrappedCommand",
    "collect_command_layers",
    "extract_python_inline_code",
    "extract_python_module",
    "extract_shell_c_payload",
    "extract_subshells",
    "filter_redirections",
    "has_unclosed_quote",
    "is_full_test_allowed",
    "is_python_executable",
    "iter_command_invocations",
    "mask_quoted_literals",
    "normalize_executable_name",
    "scan_stage_redirections",
    "split_compound_command",
    "split_sub_commands",
    "tokenize_shell",
    "unwrap_command_tokens",
]