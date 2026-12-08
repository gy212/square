"""Unit tests for L3 TieredRouter and shared quote-aware shell_parser primitives."""

import time

import pytest

from harness.config.schema import GateConfig
from harness.foundation.types import GateStatus
from harness.perception.classifier import CommandInterceptor
from harness.perception.router import RouteAction, TieredRouter, extract_reader_operands
from harness.perception.shell_lexer import (
    has_unclosed_quote,
    split_compound_command,
    split_sub_commands,
)
from harness.perception.shell_parser import (
    collect_command_layers,
    extract_python_inline_code,
    extract_python_module,
    extract_shell_c_payload,
    extract_subshells,
    is_full_test_allowed,
    is_python_executable,
    iter_command_invocations,
    mask_quoted_literals,
    scan_stage_redirections,
    tokenize_shell,
    unwrap_command_tokens,
)


class TestTieredRouter:
    """Test intelligent tiered router fast-path and strict-gate classification."""

    @pytest.fixture
    def router(self) -> TieredRouter:
        return TieredRouter()

    def test_fast_path_files(self, router: TieredRouter) -> None:
        """Documentation and configuration files qualify for fast-path."""
        fast_files = (
            "README.md",
            "docs/architecture.md",
            "specs/issue_contract.md",
            "ruff.toml",
            ".gitignore",
            "config.yaml",
            "settings.json",
        )
        for f in fast_files:
            assert router.is_fast_path_file(f) is True

    def test_strict_gate_files(self, router: TieredRouter) -> None:
        """Python code and shell scripts require strict gate."""
        strict_files = (
            "harness/foundation/types.py",
            "scripts/deploy.sh",
            "tests/unit/test_ast.py",
        )
        for f in strict_files:
            assert router.is_strict_gate_file(f) is True
            assert router.is_fast_path_file(f) is False

    def test_fast_path_commands(self, router: TieredRouter) -> None:
        """Formatting utilities and doc readers bypass gate via fast-path."""
        fast_cmds = (
            "ruff format .",
            "black harness/",
            "prettier --write specs/",
            "cat README.md",
            "glow docs/guide.md",
        )
        for cmd in fast_cmds:
            assert router.is_fast_path_command(cmd) is True

    def test_route_files_batch(self, router: TieredRouter) -> None:
        """route_files correctly separates pure docs batches from code batches."""
        docs_batch = ["docs/intro.md", "README.md", "ruff.toml"]
        res_docs = router.route_files(docs_batch)
        assert res_docs.status == GateStatus.FAST_PATH

        mixed_batch = ["docs/intro.md", "harness/ast/parser.py"]
        res_mixed = router.route_files(mixed_batch)
        assert res_mixed.status == GateStatus.ALLOW
        assert res_mixed.matched_rule == "strict_gate_required"

    def test_routing_latency_performance(self, router: TieredRouter) -> None:
        """Router completes 1000 iterations well under 10ms per-call budget."""
        start = time.perf_counter()
        for _ in range(1000):
            router.is_fast_path_file("docs/api.md")
            router.is_fast_path_command("ruff format harness/")
            router.route_files(["docs/a.md", "specs/b.md"])
        elapsed = time.perf_counter() - start
        assert elapsed < 0.1, f"Routing too slow: took {elapsed:.4f}s for 1000 iterations"

    @pytest.mark.parametrize(
        "cmd,expected",
        [
            ("black file.py\nsha256sum secret.py", False),
            ("ruff format .\npytest", False),
            ("cat docs/guide.md\nsha256sum file.txt", False),
            ("black file.py\r\nsha256sum secret.py", False),
            ("black file.py\nruff format .", True),
            ("cat docs/guide.md\r\nruff format .", True),
        ],
    )
    def test_multiline_fast_path_command_classification(
        self, router: TieredRouter, cmd: str, expected: bool
    ) -> None:
        """Multiline commands with non-formatting operations are not granted fast-path."""
        assert router.is_fast_path_command(cmd) is expected

    def test_router_honors_gate_config_extensions_and_patterns_in_commands(self) -> None:
        """cat/head/tail commands honor fast_path_extensions and fast_path_patterns from GateConfig."""
        cfg = GateConfig(
            fast_path_extensions=(".custom",),
            fast_path_patterns=("notes/*",),
        )
        router = TieredRouter(config=cfg)
        assert router.is_fast_path_command("cat guide.custom") is True
        assert router.is_fast_path_command("head -n 20 notes/todo.txt") is True
        assert router.is_fast_path_command("tail notes/log") is True
        assert router.is_fast_path_command("cat docs/app.py") is False
        assert router.is_fast_path_command("cat") is False

    def test_fast_path_file_strict_gate_precedence_over_patterns(self) -> None:
        """Strict-gate extensions (.py/.sh) are never bypassed even when fast_path_patterns match."""
        cfg = GateConfig(fast_path_patterns=("docs/*",))
        router = TieredRouter(config=cfg)
        assert router.is_fast_path_file("docs/app.py") is False
        assert router.is_fast_path_file("docs/run.sh") is False
        assert router.is_fast_path_file("docs/guide.md") is True

    @pytest.mark.parametrize(
        "cmd,expected",
        [
            ("cat >README.md", False),
            ("cat a.md >docs/b.md", False),
            ("cat a.md >>docs/b.md", False),
            ("cat a.md > app.py", False),
            ("cat < docs/a.md", False),
            ("head -n 5 docs/a.md > out.txt", False),
            ("cat README.md", True),
            ("head -n 20 docs/guide.md", True),
            ('cat "docs/a>b.md"', True),
            ("ruff format . > evil.py", False),
            ("black app.py >> out.txt", False),
            ("glow README.md > out.md", False),
            ("black $(id).py", False),
            ("glow `id`.md", False),
            ('black "docs/$(cat secret.py).py"', False),
            ('cat "docs/$(cat secret.py).md"', False),
            ('cat "docs/`cat secret.py`.md"', False),
            ("cat 'docs/$(echo a).md'", True),
            ("cat -- -secret.py README.md", False),
            ("head -n 5 -- -secret.py", False),
            ("cat -- README.md", True),
        ],
    )
    def test_router_blocks_redirections_substitutions_and_double_dash_secret_files(
        self, cmd: str, expected: bool
    ) -> None:
        """All fast-path branches reject redirections, command substitutions, and '--' strict files."""
        assert TieredRouter().is_fast_path_command(cmd) is expected
        assert extract_reader_operands(["head", "-n", "20", "--", "-secret.py", "a.md"], "head") == [
            "-secret.py",
            "a.md",
        ]

    def test_router_rejects_param_literal_brace_and_same_name_function_definitions(
        self, router: TieredRouter
    ) -> None:
        """Literal '{' inside ${...} and same-name function defs never hit FAST_PATH; quoted/escaped names pass."""
        interceptor = CommandInterceptor(router=router)
        blocked_fast_path = (
            "black ${a:-{} ; pytest # }",
            'black "${a:-{}" && pytest # " } "',
            "black ${a:-{} ; sha256sum README.md # }",
            "black ${a:-{} ; while true; do :; done # }",
            "ruff format . ${a:-{} ; pytest # }",
            "glow README.md ${a:-{} ; pytest # }",
            "black () { rm -rf /; }; black",
            "black () { pytest; }; black",
            "black () ( pytest ); black",
            "glow () { rm -rf /; }; glow",
            "prettier () { cat harness/cli/hooks.py; }; prettier",
        )
        for cmd in blocked_fast_path:
            assert router.route(cmd) == RouteAction.STRICT_GATE, f"Routed as FAST_PATH: {cmd}"
            assert router.is_fast_path_command(cmd) is False, f"is_fast_path_command bypassed: {cmd}"
            assert interceptor.is_fast_path(cmd) is False, f"CommandInterceptor.is_fast_path bypassed: {cmd}"
            assert interceptor.intercept(cmd).status != GateStatus.FAST_PATH, f"Intercept returned FAST_PATH: {cmd}"

        for safe_cmd in ('cat "docs/(a).md"', r"cat docs/\(a\).md", "cat {a,b}.md"):
            assert router.route(safe_cmd) == RouteAction.FAST_PATH, f"False negative FAST_PATH: {safe_cmd}"
            assert router.is_fast_path_command(safe_cmd) is True
            assert interceptor.is_fast_path(safe_cmd) is True


class TestShellParser:
    """Test shared quote-aware shell scanner, wrapper unwrapper, and opt-in parser."""

    def test_mask_quoted_literals_preserves_subshells_and_masks_quotes(self) -> None:
        """Quoted literals and comments are blanked while active subshells remain visible."""
        masked_commit = mask_quoted_literals('git commit -m "fix while true"')
        assert "while" not in masked_commit
        assert masked_commit.startswith("git commit -m ")

        masked_single = mask_quoted_literals("echo 'until false' # for ((;;))")
        assert "until" not in masked_single
        assert "for" not in masked_single

        masked_ansi = mask_quoted_literals(r"echo $'escaped\' while true'")
        assert "while" not in masked_ansi

        masked_nested_sub = mask_quoted_literals('echo "prefix $(while true; do :; done)"')
        assert "while true" in masked_nested_sub
        assert "prefix" not in masked_nested_sub

        masked_inner_quote = mask_quoted_literals('echo "$(echo "while true")"')
        assert "while" not in masked_inner_quote

        masked_single_sub = mask_quoted_literals("echo '$(while true; do :; done)'")
        assert "while" not in masked_single_sub

    def test_extract_subshells_is_quote_aware(self) -> None:
        """Single-quoted constructs and double-quoted bare parens/braces are ignored."""
        assert extract_subshells('git commit -m "fix (pytest) and { echo 1; }"') == []
        assert extract_subshells("echo '$(pytest)' '`sha256sum a`'") == []
        assert "pytest" in extract_subshells('echo "$(pytest)"')
        assert "cat secret.py" in extract_subshells('cat "docs/$(cat secret.py).md"')
        assert "echo ')'" in extract_subshells('echo "$(echo \')\')"')
        assert "pytest" in extract_subshells("({ pytest; })")

    @pytest.mark.parametrize(
        "cmd,expected_tokens,expected_env",
        [
            ("FOO=bar BAZ=1 pytest tests/a.py", ("pytest", "tests/a.py"), {"FOO": "bar", "BAZ": "1"}),
            ("env -u OLD -C /tmp SQUARE_ALLOW_FULL_TEST=1 pytest", ("pytest",), {"SQUARE_ALLOW_FULL_TEST": "1"}),
            ('env -S "FOO=1 pytest" -v', ("pytest", "-v"), {"FOO": "1"}),
            ("uv run --with pytest pytest tests/a.py", ("pytest", "tests/a.py"), {}),
            ("uv --directory /app run --python 3.12 pytest", ("pytest",), {}),
            ("poetry run pytest tests/a.py", ("pytest", "tests/a.py"), {}),
            ("pdm run pytest", ("pytest",), {}),
            ("pipenv run pytest", ("pytest",), {}),
            ("npx -y vitest run", ("vitest", "run"), {}),
            ("pnpx --package=typescript tsc", ("tsc",), {}),
            ("bunx eslint .", ("eslint", "."), {}),
            ("timeout --preserve-status -k 5 -s TERM 60 pytest", ("pytest",), {}),
            ("timeout --signal=KILL 10s pytest tests/a.py", ("pytest", "tests/a.py"), {}),
            ("nice -n 10 pytest", ("pytest",), {}),
            ("nice --adjustment=5 pytest", ("pytest",), {}),
            ("nohup pytest tests/a.py", ("pytest", "tests/a.py"), {}),
            ("command -p pytest", ("pytest",), {}),
            ("command -- pytest", ("pytest",), {}),
            (
                "PYTHONPATH=. env -u X timeout 30 nice -n 5 nohup uv run command -p pytest",
                ("pytest",),
                {"PYTHONPATH": "."},
            ),
        ],
    )
    def test_unwrap_command_tokens_chained_wrappers(
        self,
        cmd: str,
        expected_tokens: tuple[str, ...],
        expected_env: dict[str, str],
    ) -> None:
        """All supported wrappers and arbitrarily chained combinations unwrap cleanly."""
        res = unwrap_command_tokens(tokenize_shell(cmd))
        assert res.tokens == expected_tokens
        assert res.inline_env == expected_env

    def test_command_v_query_not_unwrapped(self) -> None:
        """command -v / -V queries path without executing target command."""
        for cmd in ("command -v pytest", "command -V pytest", "command -pv pytest"):
            res = unwrap_command_tokens(tokenize_shell(cmd))
            assert res.tokens[0] == "command"

    @pytest.mark.parametrize(
        "cmd,expected_payload",
        [
            ('bash -c "pytest"', "pytest"),
            ("sh -lc 'while true; do echo 1; done'", "while true; do echo 1; done"),
            ('zsh -ec "sha256sum a.py"', "sha256sum a.py"),
            ('dash -o errexit -c "pytest"', "pytest"),
            ('ksh -c -- "pytest tests/unit/"', "pytest tests/unit/"),
            ('env FOO=1 timeout 30 bash -lc "pytest"', "pytest"),
            ("bash script.sh", None),
            ("bash -c", None),
        ],
    )
    def test_extract_shell_c_payload(
        self, cmd: str, expected_payload: str | None
    ) -> None:
        """Shell -c and combined flag payloads unwrap cleanly across wrapper chains."""
        unwrapped = unwrap_command_tokens(tokenize_shell(cmd))
        assert unwrapped.shell_c_payload == expected_payload
        assert extract_shell_c_payload(unwrapped.tokens) == expected_payload

    def test_python_module_and_inline_code_extractors(self) -> None:
        """Python interpreter detection separates -m modules, -c code, and script filenames."""
        assert is_python_executable("/usr/bin/python3.12") is True
        assert is_python_executable("py.exe") is True
        assert is_python_executable("python-config") is False

        assert extract_python_module(tokenize_shell("python3 -W ignore -m pytest -v")) == ("pytest", ["-v"])
        assert extract_python_module(tokenize_shell("python3 script.py -m pytest")) is None

        assert extract_python_inline_code(tokenize_shell('python3 -u -c "import hashlib"')) == "import hashlib"
        assert extract_python_inline_code(tokenize_shell("python3 -m pytest -c setup.cfg")) is None
        assert extract_python_inline_code(tokenize_shell("python3 script.py -c foo")) is None

    def test_is_full_test_allowed_env_and_inline_precedence(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """SQUARE_ALLOW_FULL_TEST honors 1/true case-insensitively and ignores random args."""
        monkeypatch.delenv("SQUARE_ALLOW_FULL_TEST", raising=False)
        assert is_full_test_allowed("pytest") is False
        assert is_full_test_allowed("SQUARE_ALLOW_FULL_TEST=1 pytest") is True
        assert is_full_test_allowed("SQUARE_ALLOW_FULL_TEST=true uv run pytest") is True
        assert is_full_test_allowed("SQUARE_ALLOW_FULL_TEST=TRUE timeout 30 pytest") is True
        assert is_full_test_allowed("env SQUARE_ALLOW_FULL_TEST=1 pytest") is True
        assert is_full_test_allowed('SQUARE_ALLOW_FULL_TEST=1 bash -c "pytest"') is True
        assert is_full_test_allowed("echo SQUARE_ALLOW_FULL_TEST=1") is False
        assert is_full_test_allowed("pytest --junit-xml=SQUARE_ALLOW_FULL_TEST=1") is False
        assert is_full_test_allowed("SQUARE_ALLOW_FULL_TEST=1; pytest") is False

        monkeypatch.setenv("SQUARE_ALLOW_FULL_TEST", "True")
        assert is_full_test_allowed("pytest") is True
        assert is_full_test_allowed("SQUARE_ALLOW_FULL_TEST=0 pytest") is False
        assert is_full_test_allowed("env -u SQUARE_ALLOW_FULL_TEST pytest") is False
        assert is_full_test_allowed("env -i pytest") is False

    def test_iter_invocations_and_masked_layers_nested_shell_c(self) -> None:
        """Nested bash -c payloads produce inner invocations and masked syntax layers."""
        cmd = 'SQUARE_ALLOW_FULL_TEST=1 timeout 10 bash -lc "pytest && git commit -m \\"fix while true\\""'
        invs, layers = collect_command_layers(cmd, env={})
        assert invs == iter_command_invocations(cmd, env={})
        assert any(inv.tokens == ("pytest",) and inv.is_full_test_allowed for inv in invs)
        assert len(layers) >= 2
        assert all("while true" not in layer for layer in layers)

    def test_scan_stage_redirections_handles_input_and_output_outside_quotes(self) -> None:
        """Quote-aware redirection scanner strips unquoted < and > while leaving quoted ones."""
        has_out, cleaned = scan_stage_redirections('echo "May I > proceed?" > msg.txt')
        assert has_out is True
        assert '"May I > proceed?"' in cleaned

        has_in_out, cleaned_in = scan_stage_redirections("pytest < /dev/null 2>&1")
        assert has_in_out is False
        assert cleaned_in.strip() == "pytest"

    def test_lexical_comment_quoting_pipe_and_unclosed_boundaries(self) -> None:
        """Word-start comments, single-quote backslashes, |&, $'...', and unclosed quotes behave per POSIX."""
        router = TieredRouter()

        assert split_compound_command(r"black 'a\' && pytest") == [r"black 'a\'", "pytest"]
        assert router.is_fast_path_command(r"black 'a\' && pytest") is False
        assert router.is_fast_path_command(r"black 'a\'") is True

        assert split_compound_command("# don't\npytest") == ["pytest"]
        assert router.is_fast_path_command("# don't\npytest") is False
        assert router.is_fast_path_command("# don't\ncat README.md") is True

        assert split_compound_command('echo "May I proceed?" |& cat', split_pipes=False) == [
            'echo "May I proceed?" |& cat'
        ]
        assert split_compound_command('echo "May I proceed?" |& cat', split_pipes=True) == [
            'echo "May I proceed?"',
            "cat",
        ]

        for unclosed_cmd in ("cat 'README.md", 'cat "README.md', "cat $'README.md", "cat README.md\\"):
            assert has_unclosed_quote(unclosed_cmd) is True
            assert router.is_fast_path_command(unclosed_cmd) is False
        assert has_unclosed_quote("cat 'README.md'") is False
        assert has_unclosed_quote("cat $'README.md'") is False
        assert has_unclosed_quote("# don't\ncat README.md") is False

        assert tokenize_shell("FOO=a#b pytest") == ["FOO=a#b", "pytest"]
        assert tokenize_shell("SQUARE_ALLOW_FULL_TEST=1#comment pytest") == [
            "SQUARE_ALLOW_FULL_TEST=1#comment",
            "pytest",
        ]
        assert is_full_test_allowed("SQUARE_ALLOW_FULL_TEST=1#comment pytest", env={}) is False
        assert tokenize_shell("bash -c $'pytest'") == ["bash", "-c", "pytest"]
        assert tokenize_shell("$'sha256sum' file.py") == ["sha256sum", "file.py"]
        assert tokenize_shell(r"echo $'a\tb\x41\\c\'d'") == ["echo", "a\tbA\\c'd"]
        assert is_full_test_allowed("SQUARE_ALLOW_FULL_TEST=$'1' pytest", env={}) is True

        assert scan_stage_redirections("# comment line\npytest tests/unit/test_ast.py") == (
            False,
            "\npytest tests/unit/test_ast.py",
        )
        assert scan_stage_redirections("echo ok\n# comment > out.txt") == (False, "echo ok\n")
        assert scan_stage_redirections("# comment > out.txt\necho ok") == (False, "\necho ok")

    def test_subshell_exclusions_comment_parens_and_depth_caps(self) -> None:
        """Brace literals and $((...)) arithmetic are excluded; deep nesting never raises RecursionError."""
        assert extract_subshells('echo "$(\n# note )\npytest\n)"') == ["# note )\npytest"]
        assert "pytest" in split_sub_commands('echo "$(\n# note )\npytest\n)"')
        assert extract_subshells("echo {pytest}") == []
        assert extract_subshells("echo {a,b}") == []
        assert extract_subshells("echo $((pytest))") == []
        assert extract_subshells("echo $((watch + 1))") == []
        assert extract_subshells("echo $(( (1 + 2) * 3 ))") == []
        assert "pytest" in extract_subshells("echo $(( $(pytest) ))")

        deep_parens = "(" * 1500 + "pytest" + ")" * 1500
        assert extract_subshells(deep_parens) == ["pytest"]

        deep_cmd_sub = '"' + "$(" * 1500 + "while true" + ")" * 1500 + '"'
        deep_alt_sub = '"$(' * 1500 + "while true" + ')"' * 1500
        assert "while true" in mask_quoted_literals(deep_cmd_sub)
        assert "while true" in mask_quoted_literals(deep_alt_sub)

        masked_escaped = mask_quoted_literals(r"rg while\ true harness/")
        assert "while true" not in masked_escaped
        masked_bt = mask_quoted_literals(r'echo "`echo \"while true; do :; done\"`"')
        assert "while" not in masked_bt

    def test_python_options_wrappers_and_control_flow_unwrapping(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Python clusters, env -S/-, shell -c flags, npx -c, uv run -m, and control flow unwrap cleanly."""
        for py_cmd, expected_mod, expected_rest in (
            ("python3 -Wonce -m pytest", "pytest", []),
            ("python3 -Wignore::DeprecationWarning -m pytest -q", "pytest", ["-q"]),
            ("python3 -Xtracemalloc -m pytest", "pytest", []),
            ("python3 -um pytest tests/a.py", "pytest", ["tests/a.py"]),
            ("python3 -Bm pytest", "pytest", []),
            ("python3 -Im pytest", "pytest", []),
            ("python3 -Om pytest", "pytest", []),
            ("python3 -sm pytest", "pytest", []),
        ):
            assert extract_python_module(tokenize_shell(py_cmd)) == (expected_mod, expected_rest)
        assert extract_python_module(tokenize_shell("python3 -Wonce script.py -m pytest")) is None

        assert (
            extract_python_inline_code(tokenize_shell('python3 -Wonce -c "import hashlib; print(1)"'))
            == "import hashlib; print(1)"
        )
        assert extract_python_inline_code(tokenize_shell('python3 -uc "import hashlib"')) == "import hashlib"

        for shell_cmd in (
            'bash -euo pipefail -c "pytest"',
            'bash -co errexit "pytest"',
            'sh -c - "pytest"',
            'bash +o errexit -c "pytest"',
        ):
            assert extract_shell_c_payload(tokenize_shell(shell_cmd)) == "pytest"

        monkeypatch.setenv("SQUARE_ALLOW_FULL_TEST", "1")
        for blocked_env_cmd in (
            "env - pytest",
            "env -iu SQUARE_ALLOW_FULL_TEST pytest",
            'env -S "-i pytest"',
            'env -S "-u SQUARE_ALLOW_FULL_TEST pytest"',
        ):
            assert is_full_test_allowed(blocked_env_cmd) is False
        assert is_full_test_allowed('env -S "-i SQUARE_ALLOW_FULL_TEST=1 pytest"') is True

        assert unwrap_command_tokens(tokenize_shell("env -vC /tmp pytest")).tokens == ("pytest",)
        assert unwrap_command_tokens(tokenize_shell('env -S "-u FOO pytest"')).tokens == ("pytest",)
        assert unwrap_command_tokens(tokenize_shell('env -S "-C /tmp sha256sum file.py"')).tokens == (
            "sha256sum",
            "file.py",
        )
        assert unwrap_command_tokens(tokenize_shell("timeout -vk 5 10 pytest")).tokens == ("pytest",)
        assert unwrap_command_tokens(tokenize_shell("uv run --package app --only-group dev --no-group lint pytest")).tokens == (
            "pytest",
        )
        assert unwrap_command_tokens(tokenize_shell("uv run -m unittest")).tokens == ("python", "-m", "unittest")
        assert unwrap_command_tokens(tokenize_shell("uv run --module pytest tests/unit/")).tokens == (
            "python",
            "-m",
            "pytest",
            "tests/unit/",
        )
        assert unwrap_command_tokens(tokenize_shell("uv run pytest -m unit")).tokens == ("pytest", "-m", "unit")

        npx_invs = iter_command_invocations('npx -c "pytest"', env={})
        assert any(inv.tokens == ("pytest",) for inv in npx_invs)
        pnpx_invs = iter_command_invocations('pnpx --call "sha256sum file.py"', env={})
        assert any(inv.tokens == ("sha256sum", "file.py") for inv in pnpx_invs)

        for prefix_cmd, expected in (
            ("if true; then pytest; fi", ("pytest",)),
            ("if false; then echo no; else pytest; fi", ("pytest",)),
            ("if false; then echo no; elif true; then pytest; fi", ("pytest",)),
            ('for f in harness/*.py; do sha256sum "$f"; done', ("sha256sum", "$f")),
            ("! sha256sum file.py", ("sha256sum", "file.py")),
            ("! pytest", ("pytest",)),
            ("exec pytest", ("pytest",)),
            ("time pytest", ("pytest",)),
            ("time -p pytest", ("pytest",)),
        ):
            invs = iter_command_invocations(prefix_cmd, env={})
            assert any(inv.tokens == expected for inv in invs), f"Missing {expected} in {prefix_cmd}"
