"""Unit and adversarial regression tests for L1 configuration subsystem."""

from collections.abc import Callable
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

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
            r.ratchet_ceiling,
        ) == (
            800,
            600,
            100,
            0,
        )
        assert (r.ban_utils, r.ban_defensive_getattr, r.ban_compression_cheating) == (
            True,
            True,
            True,
        )
        assert "foundation" in r.allowed_layers and r.pure_init_only is True

    def test_default_gates_review_cases(self) -> None:
        cfg = HarnessConfig()
        g, rev, c = cfg.gates, cfg.review, cfg.cases
        assert (
            g.sensitivity,
            g.intercept_hash_checks,
            ".md" in g.fast_path_extensions,
        ) == (
            "high",
            True,
            True,
        )
        assert len(rev.active_blades) == 5 and BladeType.ROOT_CAUSE in rev.active_blades
        assert (c.registry_path, c.max_few_shot_examples) == (
            "cases/case_registry.jsonl",
            5,
        )
        assert cfg.custom_anti_patterns == ()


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
            ({"gates": GateConfig(sensitivity="EXTREME")}, "gates.sensitivity"),
            ({"review": ReviewConfig(strictness="relaxed")}, "review.strictness"),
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

    def test_ratchet_ceiling_zero_allowed(self) -> None:
        assert validate_config(HarnessConfig(rules=RuleConfig(ratchet_ceiling=0))) is None


class TestConfigLoaderSyntaxAdversarial:
    """Verify loader resilience against malformed, truncated, or bizarre inputs."""

    def test_truncated_json_raises_configuration_error(self) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str('{"rules": {"max_module', format_hint="json")

    def test_truncated_yaml_raises_configuration_error(self) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str("rules:\n  max_module_lines: [", format_hint="yaml")

    def test_deeply_nested_json_handled_safely(self) -> None:
        deep = '{"a": ' * 200 + '{"version": "1.0"}' + "}" * 200
        assert isinstance(load_config_from_str(deep, format_hint="json"), HarnessConfig)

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
            '{"custom_anti_patterns": ["not_a_dict"]}',
            '{"custom_anti_patterns": [123]}',
        ],
    )
    def test_non_dict_subsections_raise_configuration_error(self, payload: str) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str(payload, format_hint="json")

    def test_yaml_null_byte_raises_configuration_error(self) -> None:
        with pytest.raises(ConfigurationError):
            load_config_from_str("project_name: test\x00extra", format_hint="yaml")

    def test_yaml_alias_bomb_handled_safely(self) -> None:
        bomb = (
            "a: &a ['lol','lol','lol','lol','lol','lol','lol','lol','lol']\n"
            "b: &b [*a,*a,*a,*a,*a,*a,*a,*a,*a]\n"
            "c: &c [*b,*b,*b,*b,*b,*b,*b,*b,*b]\nproject_name: bomb\n"
        )
        assert load_config_from_str(bomb, format_hint="yaml").project_name == "bomb"


class TestConfigLoaderBoundaryAdversarial:
    """Verify loader handling of type mutations, null values, and enum conversions."""

    @pytest.mark.parametrize(
        "payload",
        [
            '{"rules": {"max_module_lines": "800"}}',
            '{"rules": {"ratchet_ceiling": "not_int"}}',
            '{"gates": {"sensitivity": 1}}',
            '{"review": {"active_blades": 123}}',
            '{"version": null}',
            '{"project_name": null}',
        ],
    )
    def test_invalid_types_raise_configuration_error(self, payload: str) -> None:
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

    def test_load_from_json_string(self) -> None:
        raw = '{"project_name": "custom", "rules": {"max_module_lines": 500, "warn_module_lines": 400}}'
        cfg = load_config_from_str(raw, format_hint="json")
        assert cfg.project_name == "custom" and cfg.rules.max_module_lines == 500

    def test_load_from_yaml_string(self) -> None:
        raw = "project_name: pipeline\nrules:\n  max_module_lines: 600\ncustom_anti_patterns:\n  - name: p1\n"
        cfg = load_config_from_str(raw, format_hint="yaml")
        assert cfg.project_name == "pipeline" and len(cfg.custom_anti_patterns) == 1


class TestConfigLoaderFilesystem:
    """Verify file resolution, path traversal, permissions, and symlink cycle safety."""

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
        assert isinstance(cfg.rules.allowed_layers, tuple)
        with pytest.raises(AttributeError):
            cfg.rules.allowed_layers.append("bad")  # type: ignore[attr-defined]

    def test_custom_anti_patterns_deep_immutability(self) -> None:
        cfg = load_config_from_str(
            '{"custom_anti_patterns": [{"name": "anti1", "pattern": "def foo"}]}',
            format_hint="json",
        )
        with pytest.raises((TypeError, AttributeError)):
            cfg.custom_anti_patterns[0]["name"] = "mutated"  # type: ignore[index]
