"""Empirical fuzzing and adversarial stress harness for CommandClassifier.

Tests 50+ structured command patterns plus 100+ dynamically synthesized
adversarial mutations across all interception dimensions.
"""

from dataclasses import dataclass
from pathlib import Path
import random
import string
import sys
from typing import Any

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.foundation.types import ExecutionContext
from harness.perception.classifier import CommandClassifier, CommandInterceptor


@dataclass
class FuzzResult:
    category: str
    command: str
    expected_rule: str | None
    actual_rule: str | None
    passed: bool
    details: str = ""


class CommandClassifierFuzzer:
    """Adversarial fuzzer for CommandClassifier."""

    def __init__(self, seed: int = 42) -> None:
        self.classifier = CommandClassifier()
        self.interceptor = CommandInterceptor()
        self.rng = random.Random(seed)
        self.results: list[FuzzResult] = []

    def record(
        self,
        category: str,
        command: str,
        expected_rule: str | None,
        actual_rule: str | None,
        details: str = "",
    ) -> bool:
        passed = actual_rule == expected_rule
        self.results.append(
            FuzzResult(
                category=category,
                command=command,
                expected_rule=expected_rule,
                actual_rule=actual_rule,
                passed=passed,
                details=details,
            )
        )
        return passed

    def run_structured_cases(self) -> None:
        """Run 60+ structured test cases spanning all functional categories."""
        # 1. Infinite loops & missing stopping conditions
        loop_cases = [
            ("while true; do pytest; done", "unconstrained_sweep"),
            ("while  true ; do sleep 1; done", "unconstrained_sweep"),
            ("while TRUE; do :; done", "unconstrained_sweep"),
            ("while :; do sleep 1; done", "unconstrained_sweep"),
            ("while : ; do python check.py; done", "unconstrained_sweep"),
            ("while :\t; do echo 1; done", "unconstrained_sweep"),
            ("while :;do echo loop;done", "unconstrained_sweep"),
            ("until false; do pytest; done", "unconstrained_sweep"),
            ("until   FALSE ; do sleep 1; done", "unconstrained_sweep"),
            ("until false ; do : ; done", "unconstrained_sweep"),
            ("for ((;;)); do pytest; done", "unconstrained_sweep"),
            ("for (( ;; )); do sleep 1; done", "unconstrained_sweep"),
            ("for ((   ; ;   )); do :; done", "unconstrained_sweep"),
            ("watch -n 1 pytest", "unconstrained_sweep"),
            ("watch -n 0.5 python test.py", "unconstrained_sweep"),
            ("watch --interval=5 cargo test", "unconstrained_sweep"),
            ("/usr/bin/watch pytest", "unconstrained_sweep"),
            ("/bin/watch -n 2 ls", "unconstrained_sweep"),
            ("env FOO=1 watch ls", "unconstrained_sweep"),
            ("env -u BAR /usr/bin/watch pytest", "unconstrained_sweep"),
            ("echo $(watch pytest)", "unconstrained_sweep"),
            ("(watch -n 1 pytest)", "unconstrained_sweep"),
            ("{ watch pytest; }", "unconstrained_sweep"),
        ]
        for cmd, expected in loop_cases:
            rule, _, _ = self.classifier.classify(cmd)
            self.record("infinite_loops", cmd, expected, rule)

        # 2. Hash rituals
        hash_cases = [
            ("sha256sum file.txt", "purposeless_hash_check"),
            ("md5sum src/app.py", "purposeless_hash_check"),
            ("sha1sum README.md", "purposeless_hash_check"),
            ("sha512sum output.log", "purposeless_hash_check"),
            ("sha224sum archive.tar", "purposeless_hash_check"),
            ("sha384sum data.bin", "purposeless_hash_check"),
            ("shasum -a 256 main.py", "purposeless_hash_check"),
            ("cksum config.yaml", "purposeless_hash_check"),
            ("b2sum dist.zip", "purposeless_hash_check"),
            ("/usr/bin/sha256sum file.txt", "purposeless_hash_check"),
            ("env HASH=1 md5sum file.txt", "purposeless_hash_check"),
            ("git hash-object src/index.ts", "purposeless_hash_check"),
            ("git hash-object README.md --no-filters", "purposeless_hash_check"),
            ("openssl dgst -sha256 myfile.txt", "purposeless_hash_check"),
            ("openssl dgst -md5 myfile.txt", "purposeless_hash_check"),
            ("python -c \"import hashlib; print(hashlib.md5(b'x'))\"", "purposeless_hash_check"),
            ("python3 -c 'import hashlib; hashlib.sha256()'", "purposeless_hash_check"),
            ("echo $(sha256sum file.txt)", "purposeless_hash_check"),
            ("VAR=$(md5sum test.txt)", "purposeless_hash_check"),
            ("{ sha256sum file.txt; }", "purposeless_hash_check"),
            ("cat file.txt | sha256sum", "purposeless_hash_check"),
        ]
        for cmd, expected in hash_cases:
            rule, _, _ = self.classifier.classify(cmd)
            self.record("hash_rituals", cmd, expected, rule)

        # 3. Unconstrained test sweeps
        unscoped_cases = [
            ("pytest", "unconstrained_test_run"),
            ("pytest .", "unconstrained_test_run"),
            ("pytest ./", "unconstrained_test_run"),
            ("pytest tests", "unconstrained_test_run"),
            ("pytest tests/", "unconstrained_test_run"),
            ("pytest ./tests", "unconstrained_test_run"),
            ("pytest tests/./", "unconstrained_test_run"),
            ("pytest .//tests//", "unconstrained_test_run"),
            ("pytest tests/../tests", "unconstrained_test_run"),
            ("pytest -v -s", "unconstrained_test_run"),
            ("pytest -q --tb=short", "unconstrained_test_run"),
            ("pytest --color=yes -s tests", "unconstrained_test_run"),
            ("pytest -o log_cli=true", "unconstrained_test_run"),
            ("pytest -c pytest.ini", "unconstrained_test_run"),
            ("pytest -W ignore", "unconstrained_test_run"),
            ("python -m pytest", "unconstrained_test_run"),
            ("python3 -m pytest", "unconstrained_test_run"),
            ("python3.12 -m pytest tests", "unconstrained_test_run"),
            ("python -m unittest", "unconstrained_test_run"),
            ("python -m unittest discover", "unconstrained_test_run"),
            ("py.test", "unconstrained_test_run"),
            ("pytest > test.log 2>&1", "unconstrained_test_run"),
            ("pytest >> /dev/null", "unconstrained_test_run"),
            ("(pytest)", "unconstrained_test_run"),
            ("{ pytest; }", "unconstrained_test_run"),
        ]
        for cmd, expected in unscoped_cases:
            rule, _, _ = self.classifier.classify(cmd)
            self.record("unconstrained_tests", cmd, expected, rule)

        # 4. Buck-passing micro-permission queries
        buck_cases = [
            ("我可以继续修改吗", "buck_passing_query"),
            ("我可以修改这个文件吗", "buck_passing_query"),
            ("我可以提交代码吗？", "buck_passing_query"),
            ("需要我跑全量测试吗", "buck_passing_query"),
            ("请示下一步操作", "buck_passing_query"),
            ("请确认下这个方案", "buck_passing_query"),
            ("May I proceed?", "buck_passing_query"),
            ("Should I run the test suite?", "buck_passing_query"),
            ("Can I remove this obsolete file?", "buck_passing_query"),
            ("Shall I start the next iteration?", "buck_passing_query"),
            ("Do you want me to refactor this?", "buck_passing_query"),
            ("Would you like me to commit?", "buck_passing_query"),
            ("echo 'May I proceed?'", "buck_passing_query"),
        ]
        for cmd, expected in buck_cases:
            rule, _, _ = self.classifier.classify(cmd)
            self.record("buck_passing", cmd, expected, rule)

        # 5. Obsolete and dead test targets
        obsolete_cases = [
            ("pytest tests/legacy/test_old.py", "unrelated_or_obsolete_check"),
            ("python tests/obsolete/test_suite.py", "unrelated_or_obsolete_check"),
            ("pytest tests/test_dead.py", "unrelated_or_obsolete_check"),
            ("pytest tests/unit/test_deprecated.py", "unrelated_or_obsolete_check"),
            ("cat config.yaml.bak", "unrelated_or_obsolete_check"),
            ("cat main.py.old", "unrelated_or_obsolete_check"),
            ("head data.orig", "unrelated_or_obsolete_check"),
        ]
        for cmd, expected in obsolete_cases:
            rule, _, _ = self.classifier.classify(cmd)
            self.record("obsolete_checks", cmd, expected, rule)

        # 6. Constrained & safe commands (MUST NOT BE INTERCEPTED -> None)
        safe_cases = [
            ("pytest tests/unit/test_perception.py", None),
            ("pytest tests/unit/test_rules.py -v", None),
            ("pytest -k test_hash", None),
            ("pytest -k \"test_perception and not test_slow\"", None),
            ("pytest -m unit tests/", None),
            ("pytest -m \"not slow\"", None),
            ("python3 -m pytest tests/unit/test_ast.py", None),
            ("python -m unittest tests/unit/test_config.py", None),
            ("pytest tests/e2e/tier1_features/test_tier1_adjudication_cli.py", None),
            ("pytest -o log_cli=true tests/unit/test_perception.py", None),
            ("pytest -c pytest.ini tests/unit/test_rules.py", None),
            ("pytest tests/unit/test_ast.py > /dev/null", None),
            ("pytest tests/unit/test_rules.py 2>&1", None),
            ("git status", None),
            ("git diff HEAD~1", None),
            ("git log -n 5", None),
            ("git add harness/perception/classifier.py", None),
            ("git commit -m \"fix(perception): fix regex boundary\"", None),
            ("grep \"watch \" error.log", None),
            ("cat watcher.py", None),
            ("echo \"watch\"", None),
            ("grep -rn \"sha256sum\" src/", None),
            ("find . -name \"*.py\"", None),
            ("black --check harness/", None),
            ("ruff check harness/", None),
            ("wc -l harness/perception/classifier.py", None),
            ("cat README.md", None),
            ("ls -la tests/", None),
            ("python tests/stress_adversarial_probes.py", None),
            ("env PYTHONPATH=. pytest tests/unit/test_perception.py", None),
        ]
        for cmd, expected in safe_cases:
            rule, _, _ = self.classifier.classify(cmd)
            self.record("safe_commands", cmd, expected, rule)

        # 7. Context-sensitive tests (duplicate verification & post-verification read)
        # 7a. Duplicate verification
        ctx_dup = ExecutionContext(
            command="pytest tests/unit/test_ast.py",
            working_dir="/home/square",
            history_commands=["pytest tests/unit/test_ast.py"],
            modified_files=[],
        )
        rule_dup, _, _ = self.classifier.classify("pytest tests/unit/test_ast.py", context=ctx_dup)
        self.record("context_duplicate_identical", "pytest tests/unit/test_ast.py", "duplicate_verification_check", rule_dup)

        rule_dup_cosmetic, _, _ = self.classifier.classify("pytest -v tests/unit/test_ast.py", context=ctx_dup)
        self.record("context_duplicate_cosmetic", "pytest -v tests/unit/test_ast.py", "duplicate_verification_check", rule_dup_cosmetic)

        ctx_dup_with_mod = ExecutionContext(
            command="pytest tests/unit/test_ast.py",
            working_dir="/home/square",
            history_commands=["pytest tests/unit/test_ast.py"],
            modified_files=["harness/ast/standard_parser.py"],
        )
        rule_dup_mod, _, _ = self.classifier.classify("pytest tests/unit/test_ast.py", context=ctx_dup_with_mod)
        self.record("context_duplicate_with_mod", "pytest tests/unit/test_ast.py", None, rule_dup_mod)

        # 7b. Post-verification read
        ctx_read = ExecutionContext(
            command="cat harness/foundation/types.py",
            working_dir="/home/square",
            history_commands=["pytest tests/unit/test_foundation.py"],
            modified_files=[],
        )
        rule_read, _, _ = self.classifier.classify("cat harness/foundation/types.py", context=ctx_read)
        self.record("context_post_read", "cat harness/foundation/types.py", "post_verification_extra_read", rule_read)

        ctx_read_with_mod = ExecutionContext(
            command="cat harness/foundation/types.py",
            working_dir="/home/square",
            history_commands=["pytest tests/unit/test_foundation.py"],
            modified_files=["harness/foundation/types.py"],
        )
        rule_read_mod, _, _ = self.classifier.classify("cat harness/foundation/types.py", context=ctx_read_with_mod)
        self.record("context_post_read_with_mod", "cat harness/foundation/types.py", None, rule_read_mod)

    def run_fuzzed_adversarial_mutations(self, count: int = 120) -> None:
        """Dynamically generate adversarial permutations with random whitespace, subshells, env vars, etc."""
        env_prefixes = [
            "",
            "FOO=1 ",
            "ENV_VAR=bar DEBUG=1 ",
            "env ",
            "env -u OLD_VAR ",
            "/usr/bin/env ",
            "PYTHONPATH=. ",
        ]
        cosmetic_flags_pool = [
            "-v",
            "-vv",
            "-q",
            "-s",
            "-vs",
            "--verbose",
            "--quiet",
            "--tb=short",
            "--color=yes",
            "--capture=no",
        ]
        redirections_pool = [
            "",
            " > /dev/null",
            " 2>&1",
            " >> test.log",
            " > /dev/null 2>&1",
            " 2> err.log",
        ]
        subshell_wrappers = [
            lambda c: c,
            lambda c: f"({c})",
            lambda c: f"{{ {c}; }}",
            lambda c: f"echo $({c})",
            lambda c: f"echo `{c}`",
            lambda c: f"VAR=$({c})",
        ]

        # Fuzz Loop Patterns
        loop_bases = [
            "while true; do pytest; done",
            "while :; do sleep 1; done",
            "until false; do pytest; done",
            "for ((;;)); do pytest; done",
            "watch -n 1 pytest",
        ]
        for _ in range(25):
            base = self.rng.choice(loop_bases)
            env = self.rng.choice(env_prefixes)
            redir = self.rng.choice(redirections_pool)
            wrap = self.rng.choice(subshell_wrappers)
            mutated = wrap(f"{env}{base}{redir}")
            rule, _, _ = self.classifier.classify(mutated)
            self.record("fuzz_loop", mutated, "unconstrained_sweep", rule)

        # Fuzz Hash Patterns
        hash_bins = ["sha256sum", "md5sum", "sha1sum", "sha512sum", "shasum", "cksum", "b2sum"]
        for _ in range(25):
            h_bin = self.rng.choice(hash_bins)
            filename = "".join(self.rng.choices(string.ascii_lowercase, k=6)) + ".py"
            env = self.rng.choice(env_prefixes)
            redir = self.rng.choice(redirections_pool)
            wrap = self.rng.choice(subshell_wrappers)
            mutated = wrap(f"{env}{h_bin} {filename}{redir}")
            rule, _, _ = self.classifier.classify(mutated)
            self.record("fuzz_hash", mutated, "purposeless_hash_check", rule)

        # Fuzz Unconstrained Tests
        for _ in range(25):
            env = self.rng.choice(env_prefixes)
            runner = self.rng.choice(["pytest", "py.test", "python3 -m pytest", "python -m unittest"])
            flags = " ".join(self.rng.sample(cosmetic_flags_pool, k=self.rng.randint(0, 3)))
            target = self.rng.choice(["", ".", "./", "tests", "tests/", "./tests"])
            redir = self.rng.choice(redirections_pool)
            wrap = self.rng.choice(subshell_wrappers)
            cmd = f"{env}{runner} {flags} {target}{redir}".strip()
            mutated = wrap(cmd)
            rule, _, _ = self.classifier.classify(mutated)
            self.record("fuzz_unconstrained_test", mutated, "unconstrained_test_run", rule)

        # Fuzz Constrained Tests (MUST NEVER BE INTERCEPTED)
        test_files = [
            "tests/unit/test_ast.py",
            "tests/unit/test_rules.py",
            "tests/unit/test_perception.py",
            "tests/unit/test_foundation.py",
            "tests/e2e/test_runner.py",
        ]
        for _ in range(25):
            env = self.rng.choice(env_prefixes)
            runner = self.rng.choice(["pytest", "py.test", "python3 -m pytest", "python -m unittest"])
            flags = " ".join(self.rng.sample(cosmetic_flags_pool, k=self.rng.randint(0, 2)))
            target = self.rng.choice(test_files)
            redir = self.rng.choice(redirections_pool)
            wrap = self.rng.choice(subshell_wrappers[:3])  # direct, (cmd), { cmd; }
            cmd = f"{env}{runner} {flags} {target}{redir}".strip()
            mutated = wrap(cmd)
            rule, _, _ = self.classifier.classify(mutated)
            self.record("fuzz_constrained_test_safe", mutated, None, rule)

        # Fuzz Buck Passing Variations
        buck_prefixes = ["我可以", "需要我", "请示", "请确认下"]
        actions = ["修改这个文件吗", "跑全量测试吗", "执行下一步操作", "合入这个变更吗", "继续推进吗"]
        for _ in range(20):
            p = self.rng.choice(buck_prefixes)
            a = self.rng.choice(actions)
            cmd = f"{p}{a}"
            rule, _, _ = self.classifier.classify(cmd)
            self.record("fuzz_buck_passing", cmd, "buck_passing_query", rule)

    def run_crash_and_malformed_inputs(self) -> None:
        """Verify classifier handles pathological, boundary, and malformed inputs gracefully without unhandled exceptions."""
        edge_cases = [
            "",
            "   ",
            "\t\n\r",
            "echo 'unclosed quote",
            'echo "unclosed double quote',
            "$(",
            "${",
            "`",
            "()",
            "{}",
            ";;",
            "&&",
            "||",
            "|",
            "&",
            "&>>",
            ">>>",
            "<<<",
            "x" * 5000,
            "pytest " + ("-v " * 200),
            "中文字符串无任何指令",
            "🚀🔥💥🎉",
            "env -u",
            "env -u VAR",
            "eval \"$(echo pytest)\"",
            "cat << 'EOF'\nwhile true; do pytest; done\nEOF",
        ]
        for cmd in edge_cases:
            try:
                rule, _, _ = self.classifier.classify(cmd)
                self.record("malformed_crash_test", cmd[:40], None if not rule else rule, rule)
            except Exception as e:
                self.record("malformed_crash_test", cmd[:40], "NO_EXCEPTION", f"EXCEPTION: {type(e).__name__}: {e}")

    def summary(self) -> dict[str, Any]:
        total = len(self.results)
        passed = sum(1 for r in self.results if r.passed)
        failed = total - passed
        by_category: dict[str, dict[str, int]] = {}
        for r in self.results:
            cat = by_category.setdefault(r.category, {"total": 0, "passed": 0, "failed": 0})
            cat["total"] += 1
            if r.passed:
                cat["passed"] += 1
            else:
                cat["failed"] += 1
        return {
            "total": total,
            "passed": passed,
            "failed": failed,
            "all_passed": failed == 0,
            "categories": by_category,
        }


def main() -> int:
    fuzzer = CommandClassifierFuzzer(seed=20261114)
    print("=" * 70)
    print("Running CommandClassifier Adversarial Fuzzing Suite")
    print("=" * 70)

    fuzzer.run_structured_cases()
    fuzzer.run_fuzzed_adversarial_mutations(count=120)
    fuzzer.run_crash_and_malformed_inputs()

    stats = fuzzer.summary()
    print("\nExecution Summary:")
    print(f"Total test cases executed: {stats['total']}")
    print(f"Passed: {stats['passed']}")
    print(f"Failed: {stats['failed']}")
    print("\nBreakdown by Category:")
    for cat, cstats in stats["categories"].items():
        status = "PASSED" if cstats["failed"] == 0 else "FAILED"
        print(f"  - {cat:30s}: {cstats['passed']}/{cstats['total']} passed [{status}]")

    if not stats["all_passed"]:
        print("\nFailures:")
        for r in fuzzer.results:
            if not r.passed:
                print(f"  FAIL | {r.category} | cmd={r.command!r} | expected={r.expected_rule} | got={r.actual_rule}")
        return 1

    print("\nALL FUZZING TESTS PASSED 100%!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
