"""Unit and adversarial regression tests for L1 configuration subsystem."""

from collections.abc import Callable
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

from harness.config import resolve_config_relative_path, validate_llm_base_url
from harness.config.loader import load_config, load_config_from_str
from harness.config.schema import (
    CaseConfig,
    GateConfig,
    HarnessConfig,
    ReviewConfig,
    RuleConfig,
    validate_config,
)
from harness.foundation.exceptions import ConfigurationError
from harness.foundation.types import BladeType


class TestConfigDefaults:
    """Verify default configuration values across all sub-models."""

    def test_default_harness_and_rules(self) -> None:
        cfg = HarnessConfig()
        assert (cfg.version, cfg.project_name) == ("1.0.0", "default")
        r = cfg.rules
        assert (
            r.max_module_lines,
            r.warn_module_lines,
            r.max_function_lines,
            r.warn_test_module_lines,
            r.ratchet_ceiling,
            r.baseline_path,
        ) == (
            800,
            600,
            100,
            800,
            None,
            ".harness-baseline.json",
        )
        assert (
            r.ban_utils,
            r.ban_defensive_getattr,
            r.ban_silent_swallowing,
            r.ban_compression_cheating,
            r.ban_mechanical_slicing,
            r.pure_init_only,
            r.require_docstring_responsibility,
            r.enforce_private_symbols,
            r.enforce_test_contract,
        ) == (True, True, True, True, True, True, True, True, True)
        assert "foundation" in r.allowed_layers
        assert (
            r.atomic_io_allowed_paths,
            r.subprocess_allowed_paths,
            r.exclude_paths,
        ) == ((), (), ())

    def test_default_gates_review_cases(self) -> None:
        cfg = HarnessConfig()
        g, rev, c = cfg.gates, cfg.review, cfg.cases
        assert (
            g.intercept_hash_checks,
            g.intercept_unscoped_tests,
            g.intercept_repeated_checks,
            ".md" in g.fast_path_extensions,
        ) == (True, True, True, True)
        assert len(rev.active_blades) == 5 and BladeType.ROOT_CAUSE in rev.active_blades
        assert (
            rev.enforce_unanchored_baseline,
            rev.enforce_inverted_pyramid,
            rev.strictness,
            rev.enable_repo_analysis,
            rev.llm_provider,
            rev.llm_model,
            rev.llm_base_url,
            rev.llm_api_key_env,
            rev.llm_timeout_seconds,
            rev.llm_max_tokens,
            rev.max_diff_chars,
        ) == (True, True, "strict", True, None, None, None, None, 60, 4096, 32000)
        assert (c.registry_path, c.max_few_shot_examples) == (
            ".harness/cases.jsonl",
            5,
        )


class TestConfigValidationInvariants:
    """Verify in-memory schema validation boundaries and invariants."""

    def test_valid_config_passes(self) -> None:
        assert validate_config(HarnessConfig()) is None

    @pytest.mark.parametrize(
        ("kwargs", "key"),
        [
            ({"version": ""}, "version"),
            ({"project_name": ""}, "project_name"),
            ({"rules": RuleConfig(max_module_lines=0)}, "rules.max_module_lines"),
            ({"rules": RuleConfig(max_module_lines=-999999)}, "rules.max_module_lines"),
            ({"rules": RuleConfig(max_function_lines=-1)}, "rules.max_function_lines"),
            (
                {"rules": RuleConfig(max_module_lines=500, warn_module_lines=501)},
                "rules.warn_module_lines",
            ),
            ({"rules": RuleConfig(ratchet_ceiling=-1)}, "rules.ratchet_ceiling"),
            (
                {"rules": RuleConfig(ratchet_ceiling=True)},  # type: ignore[arg-type]
                "rules.ratchet_ceiling",
            ),
            ({"rules": RuleConfig(baseline_path="   ")}, "rules.baseline_path"),
            (
                {"rules": RuleConfig(ban_silent_swallowing="yes")},  # type: ignore[arg-type]
                "rules.ban_silent_swallowing",
            ),
            (
                {"rules": RuleConfig(ban_mechanical_slicing=1)},  # type: ignore[arg-type]
                "rules.ban_mechanical_slicing",
            ),
            (
                {"rules": RuleConfig(enforce_private_symbols=0)},  # type: ignore[arg-type]
                "rules.enforce_private_symbols",
            ),
            (
                {"rules": RuleConfig(atomic_io_allowed_paths=("",))},
                "rules.atomic_io_allowed_paths",
            ),
            (
                {"rules": RuleConfig(subprocess_allowed_paths=("  ",))},
                "rules.subprocess_allowed_paths",
            ),
            ({"rules": RuleConfig(exclude_paths=("",))}, "rules.exclude_paths"),
            ({"review": ReviewConfig(strictness="relaxed")}, "review.strictness"),
            (
                {"review": ReviewConfig(enable_repo_analysis="true")},  # type: ignore[arg-type]
                "review.enable_repo_analysis",
            ),
            (
                {"review": ReviewConfig(llm_provider="azure", llm_model="gpt-4")},
                "review.llm_provider",
            ),
            (
                {"review": ReviewConfig(llm_provider="openai", llm_model=None)},
                "review.llm_model",
            ),
            (
                {"review": ReviewConfig(llm_provider="openai", llm_model="   ")},
                "review.llm_model",
            ),
            (
                {"review": ReviewConfig(llm_model="gpt-4o")},
                "review.llm_provider",
            ),
            (
                {"review": ReviewConfig(llm_base_url="https://api.example.com/v1")},
                "review.llm_provider",
            ),
            (
                {"review": ReviewConfig(llm_api_key_env="OPENAI_API_KEY")},
                "review.llm_provider",
            ),
            (
                {"review": ReviewConfig(llm_model="")},
                "review.llm_model",
            ),
            (
                {"review": ReviewConfig(llm_base_url="ftp://example.com")},
                "review.llm_base_url",
            ),
            (
                {"review": ReviewConfig(llm_base_url="https://")},
                "review.llm_base_url",
            ),
            (
                {"review": ReviewConfig(llm_base_url="https://bad host/v1")},
                "review.llm_base_url",
            ),
            (
                {"review": ReviewConfig(llm_api_key_env="1INVALID")},
                "review.llm_api_key_env",
            ),
            (
                {"review": ReviewConfig(llm_api_key_env="BAD-NAME")},
                "review.llm_api_key_env",
            ),
            (
                {"review": ReviewConfig(llm_api_key_env="OPENAI_API_KEY\n")},
                "review.llm_api_key_env",
            ),
            (
                {"review": ReviewConfig(llm_timeout_seconds=0)},
                "review.llm_timeout_seconds",
            ),
            (
                {"review": ReviewConfig(llm_timeout_seconds=True)},  # type: ignore[arg-type]
                "review.llm_timeout_seconds",
            ),
            (
                {"review": ReviewConfig(llm_max_tokens=0)},
                "review.llm_max_tokens",
            ),
            (
                {"review": ReviewConfig(llm_max_tokens=False)},  # type: ignore[arg-type]
                "review.llm_max_tokens",
            ),
            (
                {"review": ReviewConfig(max_diff_chars=-1)},
                "review.max_diff_chars",
            ),
            (
                {"review": ReviewConfig(max_diff_chars=True)},  # type: ignore[arg-type]
                "review.max_diff_chars",
            ),
            (
                {"review": ReviewConfig(max_diff_chars=False)},  # type: ignore[arg-type]
                "review.max_diff_chars",
            ),
            ({"cases": CaseConfig(registry_path="  ")}, "cases.registry_path"),
            (
                {"cases": CaseConfig(max_few_shot_examples=-1)},
                "cases.max_few_shot_examples",
            ),
        ],
    )
    def test_validation_invariants_fail(self, kwargs: dict[str, Any], key: str) -> None:
        with pytest.raises(ConfigurationError) as exc_info:
            validate_config(HarnessConfig(**kwargs))
        assert key in str(exc_info.value.key or exc_info.value)

    def test_warn_module_lines_equals_max_allowed(self) -> None:
        assert (
            validate_config(
                HarnessConfig(rules=RuleConfig(max_module_lines=500, warn_module_lines=500))
            )
            is None
        )

    @pytest.mark.parametrize("ceiling", [None, 0, 5])
    def test_ratchet_ceiling_valid_values(self, ceiling: int | None) -> None:
        assert (
            validate_config(HarnessConfig(rules=RuleConfig(ratchet_ceiling=ceiling)))
            is None
        )

    @pytest.mark.parametrize("limit", [0, 1024, 32000])
    def test_review_max_diff_chars_valid_values(self, limit: int) -> None:
        assert (
            validate_config(HarnessConfig(review=ReviewConfig(max_diff_chars=limit)))
            is None
        )

    @pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
    def test_valid_llm_review_configurations(self, provider: str) -> None:
        cfg = HarnessConfig(
            review=ReviewConfig(
                enable_repo_analysis=False,
                llm_provider=provider,
                llm_model="test-model",
                llm_base_url="https://api.example.com/v1",
                llm_api_key_env="_CUSTOM_API_KEY_1",
                llm_timeout_seconds=1,
                llm_max_tokens=1,
            )
        )
        assert validate_config(cfg) is None

    @pytest.mark.parametrize(
        "url",
        [
            "https://api.example.com/v1",
            "https://generativelanguage.googleapis.com/v1beta?key=demo",
            "http://localhost:8080/v1",
            "http://LOCALHOST:11434",
            "http://127.0.0.1:11434/v1",
            "http://[::1]:8000/v1",
        ],
    )
    def test_validate_llm_base_url_allows_https_and_loopback_http(self, url: str) -> None:
        assert validate_llm_base_url(url) == url

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "   ",
            "http://api.example.com/v1",
            "http://127.0.0.2:8080/v1",
            "http://0.0.0.0:8080/v1",
            "file:///etc/passwd",
            "ftp://example.com",
            "https://",
            "https://:8080/v1",
            "https://user:secret@api.example.com/v1",
            "https://user@api.example.com/v1",
            "https://@api.example.com/v1",
            "https://bad host/v1",
            "https://api.example.com/v1\n",
            "https://api.example.com/v1\x00",
        ],
    )
    def test_validate_llm_base_url_rejects_unsafe_urls(self, url: str) -> None:
        with pytest.raises(ConfigurationError) as exc_info:
            validate_llm_base_url(url, key="custom.llm_base_url")
        assert exc_info.value.key == "custom.llm_base_url"


class TestConfigLoaderSyntaxAdversarial:
    """Verify loader resilience against malformed, truncated, or bizarre inputs."""

    def test_truncated_json_raises_configuration_error(self) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str('{"rules": {"max_module', format_hint="json")

    def test_truncated_yaml_raises_configuration_error(self) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str("rules:\n  max_module_lines: [", format_hint="yaml")

    def test_deeply_nested_json_handled_safely(self) -> None:
        deep_unknown = '{"a": ' * 200 + '{"version": "1.0"}' + "}" * 200
        with pytest.raises(ConfigurationError):
            load_config_from_str(deep_unknown, format_hint="json")

        deep_under_rules = '{"rules": ' + '{"nested": ' * 200 + "1" + "}" * 200 + "}"
        with pytest.raises(ConfigurationError):
            load_config_from_str(deep_under_rules, format_hint="json")

    @pytest.mark.parametrize("payload", ["42", "[1, 2, 3]"])
    def test_json_root_non_dict_raises_configuration_error(self, payload: str) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str(payload, format_hint="json")

    def test_yaml_empty_str_returns_default_config(self) -> None:
        cfg = load_config_from_str("", format_hint="yaml")
        assert isinstance(cfg, HarnessConfig) and cfg.project_name == "default"

    @pytest.mark.parametrize(
        "payload",
        [
            '{"rules": "invalid_string"}',
            '{"rules": 12345}',
            '{"gates": "fast"}',
            '{"review": 42}',
            '{"cases": ["bad"]}',
        ],
    )
    def test_non_dict_subsections_raise_configuration_error(self, payload: str) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str(payload, format_hint="json")

    def test_yaml_null_byte_raises_configuration_error(self) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str("project_name: test\x00extra", format_hint="yaml")

    def test_yaml_alias_bomb_handled_safely(self) -> None:
        valid_aliases = (
            "rules:\n"
            "  atomic_io_allowed_paths: &shared ['pkg/io.py']\n"
            "  subprocess_allowed_paths: *shared\n"
        )
        cfg = load_config_from_str(valid_aliases, format_hint="yaml")
        assert cfg.rules.atomic_io_allowed_paths == ("pkg/io.py",)
        assert cfg.rules.subprocess_allowed_paths == ("pkg/io.py",)

        bomb = (
            "a: &a ['lol','lol','lol','lol','lol','lol','lol','lol','lol']\n"
            "b: &b [*a,*a,*a,*a,*a,*a,*a,*a,*a]\n"
            "c: &c [*b,*b,*b,*b,*b,*b,*b,*b,*b]\n"
            "project_name: bomb\n"
        )
        with pytest.raises(ConfigurationError):
            load_config_from_str(bomb, format_hint="yaml")


class TestConfigLoaderBoundaryAdversarial:
    """Verify loader handling of type mutations, null values, removed keys, and enum conversions."""

    @pytest.mark.parametrize(
        "payload",
        [
            '{"rules": {"max_module_lines": "800"}}',
            '{"rules": {"ratchet_ceiling": "not_int"}}',
            '{"rules": {"ratchet_ceiling": false}}',
            '{"rules": {"atomic_io_allowed_paths": "not_a_list"}}',
            '{"rules": {"subprocess_allowed_paths": [""]}}',
            '{"rules": {"exclude_paths": [123]}}',
            '{"review": {"active_blades": 123}}',
            '{"review": {"llm_provider": "openai"}}',
            '{"review": {"llm_model": "gpt-4o"}}',
            '{"review": {"llm_base_url": "https://api.example.com/v1"}}',
            '{"review": {"llm_api_key_env": "OPENAI_API_KEY"}}',
            '{"review": {"llm_timeout_seconds": "60"}}',
            '{"review": {"max_diff_chars": -1}}',
            '{"review": {"max_diff_chars": false}}',
            '{"review": {"max_diff_chars": "32000"}}',
            '{"review": {"max_diff_chars": null}}',
            '{"version": null}',
            '{"project_name": null}',
        ],
    )
    def test_invalid_types_raise_configuration_error(self, payload: str) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str(payload, format_hint="json")

    @pytest.mark.parametrize(
        "payload",
        [
            '{"gates": {"sensitivity": "high"}}',
            '{"cases": {"auto_sync": true}}',
            '{"custom_anti_patterns": []}',
            '{"rule": {"max_module_lines": 500}}',
        ],
    )
    def test_removed_legacy_fields_raise_configuration_error(self, payload: str) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str(payload, format_hint="json")

    def test_active_blades_unknown_blade_fails(self) -> None:
        with pytest.raises(ConfigurationError) as exc_info:
            load_config_from_str(
                '{"review": {"active_blades": ["foo_blade"]}}', format_hint="json"
            )
        assert exc_info.value.key == "review.active_blades"

    def test_active_blades_empty_allowed(self) -> None:
        cfg = load_config_from_str(
            '{"review": {"active_blades": []}}', format_hint="json"
        )
        assert cfg.review.active_blades == ()

    def test_load_from_json_string_with_new_fields(self) -> None:
        raw = (
            '{"project_name": "custom", '
            '"rules": {"max_module_lines": 500, "warn_module_lines": 400, '
            '"atomic_io_allowed_paths": ["pkg/io.py"], "exclude_paths": ["build/"], '
            '"ratchet_ceiling": 3}, '
            '"review": {"llm_provider": "openai", "llm_model": "gpt-4o", '
            '"llm_base_url": "http://localhost:8080/v1", "llm_api_key_env": "MY_KEY", '
            '"max_diff_chars": 0}}'
        )
        cfg = load_config_from_str(raw, format_hint="json")
        assert cfg.project_name == "custom"
        assert cfg.rules.max_module_lines == 500
        assert cfg.rules.atomic_io_allowed_paths == ("pkg/io.py",)
        assert cfg.rules.exclude_paths == ("build/",)
        assert cfg.rules.ratchet_ceiling == 3
        assert (
            cfg.review.llm_provider,
            cfg.review.llm_model,
            cfg.review.llm_base_url,
            cfg.review.llm_api_key_env,
            cfg.review.max_diff_chars,
        ) == ("openai", "gpt-4o", "http://localhost:8080/v1", "MY_KEY", 0)

    def test_load_from_yaml_string(self) -> None:
        raw = (
            "project_name: pipeline\n"
            "rules:\n"
            "  max_module_lines: 600\n"
            "  ban_silent_swallowing: false\n"
            "  subprocess_allowed_paths:\n"
            "    - cli/\n"
        )
        cfg = load_config_from_str(raw, format_hint="yaml")
        assert cfg.project_name == "pipeline"
        assert cfg.rules.ban_silent_swallowing is False
        assert cfg.rules.subprocess_allowed_paths == ("cli/",)


class TestConfigLoaderFilesystem:
    """Verify file resolution, path traversal, permissions, and symlink cycle safety."""

    def test_load_repo_harness_json(self) -> None:
        repo_cfg = load_config(Path(".harness.json"))
        assert repo_cfg.project_name == "square"
        assert repo_cfg.rules.ratchet_ceiling == 0
        assert repo_cfg.rules.atomic_io_allowed_paths == (
            "harness/foundation/atomic_io.py",
        )
        assert repo_cfg.rules.subprocess_allowed_paths == ("harness/cli/", "tests/")
        assert repo_cfg.cases.registry_path == ".harness/cases.jsonl"
        assert repo_cfg.review.enable_repo_analysis is True
        assert repo_cfg.review.llm_provider is None

    def test_load_from_json_and_yaml_files(self, tmp_path: Path) -> None:
        j = tmp_path / "custom.json"
        j.write_text('{"project_name": "json_app"}', encoding="utf-8")
        assert load_config(j).project_name == "json_app"
        y = tmp_path / "custom.yaml"
        y.write_text("project_name: yaml_app\n", encoding="utf-8")
        assert load_config(y).project_name == "yaml_app"

    @pytest.mark.parametrize(
        "target_builder",
        [
            lambda p: p / "missing.yaml",
            lambda p: p,
            lambda p: p / "../../../../../nonexistent_config.json",
            lambda _: Path("/etc/passwd"),
            lambda p: p / "broken_link.yaml",
        ],
    )
    def test_invalid_paths_raise_configuration_error(
        self, tmp_path: Path, target_builder: Callable[[Path], Path]
    ) -> None:
        target = target_builder(tmp_path)
        if target.name == "broken_link.yaml":
            target.symlink_to(tmp_path / "ghost.yaml")
        with pytest.raises(ConfigurationError):
            load_config(target)

    def test_permission_denied_raises_configuration_error(self, tmp_path: Path) -> None:
        unreadable = tmp_path / "unreadable.json"
        unreadable.write_text('{"project_name": "secret"}')
        unreadable.chmod(0o000)
        try:
            with pytest.raises(ConfigurationError) as exc_info:
                load_config(unreadable)
            assert "permission denied" in str(exc_info.value).lower()
        finally:
            unreadable.chmod(0o644)

    def test_symlink_handling(self, tmp_path: Path) -> None:
        real = tmp_path / "real.yaml"
        real.write_text("project_name: symlinked\n")
        link = tmp_path / "link.yaml"
        link.symlink_to(real)
        assert load_config(link).project_name == "symlinked"

        a, b = tmp_path / "link_a.yaml", tmp_path / "link_b.yaml"
        a.symlink_to(b)
        b.symlink_to(a)
        with pytest.raises(ConfigurationError):
            load_config(a)


class TestConfigDiscoveryAndImmutability:
    """Verify automatic discovery, precedence, and immutable dataclass guarantees."""

    def test_auto_discovery(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        assert load_config(None).project_name == "default"
        (tmp_path / "harness.json").write_text('{"project_name": "from_json"}')
        (tmp_path / ".harness.yaml").write_text("project_name: from_dot_yaml\n")
        assert load_config(None).project_name == "from_dot_yaml"

    def test_immutability_guarantees(self) -> None:
        cfg = HarnessConfig()
        with pytest.raises(FrozenInstanceError):
            cfg.version = "2.0.0"  # type: ignore[misc]
        with pytest.raises(FrozenInstanceError):
            cfg.rules.max_module_lines = 1000  # type: ignore[misc]
        for seq in (
            cfg.rules.allowed_layers,
            cfg.rules.atomic_io_allowed_paths,
            cfg.rules.subprocess_allowed_paths,
            cfg.rules.exclude_paths,
        ):
            assert isinstance(seq, tuple)
        with pytest.raises(AttributeError):
            cfg.rules.allowed_layers.append("bad")  # type: ignore[attr-defined]


class TestResolveConfigRelativePath:
    """Verify SSOT config-relative path resolution across subdirectories and fallbacks."""

    def test_absolute_path_returned_directly(self, tmp_path: Path) -> None:
        abs_target = tmp_path / "abs" / "cases.jsonl"
        cfg_file = tmp_path / "sub" / ".harness.json"
        resolved = resolve_config_relative_path(
            str(abs_target), start_dir=tmp_path, config_path=cfg_file
        )
        assert resolved == abs_target

    def test_explicit_config_path_takes_precedence_over_start_dir(
        self, tmp_path: Path
    ) -> None:
        repo = tmp_path / "repo"
        sub = repo / "pkg" / "nested"
        sub.mkdir(parents=True)
        (repo / ".harness.json").write_text('{"project_name": "root"}', encoding="utf-8")
        custom_dir = tmp_path / "custom"
        custom_dir.mkdir()
        custom_cfg = custom_dir / "custom.json"
        custom_cfg.write_text('{"project_name": "custom"}', encoding="utf-8")

        resolved = resolve_config_relative_path(
            ".harness/cases.jsonl", start_dir=sub, config_path=custom_cfg
        )
        assert resolved == custom_dir / ".harness/cases.jsonl"

    def test_subdirectory_discovers_repo_root_config_file(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        sub = repo / "pkg" / "deep"
        sub.mkdir(parents=True)
        (repo / ".harness.json").write_text('{"project_name": "demo"}', encoding="utf-8")

        resolved = resolve_config_relative_path(".harness/cases.jsonl", start_dir=sub)
        assert resolved == repo / ".harness/cases.jsonl"

    def test_subdirectory_falls_back_to_git_root_when_no_config(
        self, tmp_path: Path
    ) -> None:
        repo = tmp_path / "git_repo"
        sub = repo / "src" / "app"
        sub.mkdir(parents=True)
        (repo / ".git").mkdir()

        resolved = resolve_config_relative_path(".harness/cases.jsonl", start_dir=sub)
        assert resolved == repo / ".harness/cases.jsonl"

    def test_falls_back_to_start_dir_or_cwd_without_config_or_git(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        plain = tmp_path / "plain_dir"
        plain.mkdir()
        assert (
            resolve_config_relative_path(".harness/cases.jsonl", start_dir=plain)
            == plain / ".harness/cases.jsonl"
        )
        monkeypatch.chdir(plain)
        assert (
            resolve_config_relative_path(".harness/cases.jsonl")
            == plain / ".harness/cases.jsonl"
        )

    def test_file_start_dir_resolves_against_parent_directory(
        self, tmp_path: Path
    ) -> None:
        plain = tmp_path / "plain_file_root"
        pkg = plain / "pkg"
        pkg.mkdir(parents=True)
        mod_file = pkg / "mod.py"
        mod_file.write_text("x = 1\n", encoding="utf-8")

        resolved = resolve_config_relative_path(
            ".harness/cases.jsonl", start_dir=mod_file
        )
        assert resolved == pkg / ".harness/cases.jsonl"
        assert mod_file not in resolved.parents
