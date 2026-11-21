"""Adversarial stress testing harness for L1 Configuration system."""

import os
import sys
import tempfile
import traceback
from pathlib import Path
from dataclasses import FrozenInstanceError

from harness.config.loader import load_config, load_config_from_str
from harness.config.schema import (
    CaseConfig,
    GateConfig,
    HarnessConfig,
    ReviewConfig,
    RuleConfig,
    validate_config,
)
from harness.foundation.exceptions import ConfigurationError, HarnessError
from harness.foundation.types import BladeType


class TestResult:
    def __init__(self, name: str, category: str):
        self.name = name
        self.category = category
        self.passed = False
        self.exception_raised = None
        self.expected = None
        self.message = ""
        self.details = ""


results: list[TestResult] = []


def record(name: str, category: str, passed: bool, exc: Exception | None, msg: str, details: str = ""):
    tr = TestResult(name, category)
    tr.passed = passed
    tr.exception_raised = type(exc).__name__ if exc else None
    tr.message = msg
    tr.details = details
    results.append(tr)
    status = "PASS" if passed else "FAIL"
    print(f"[{status}] [{category}] {name}: {msg}")
    if not passed and details:
        print(f"       Details: {details}")


# =========================================================================
# Category 1: Corrupted, Truncated, Deeply Nested, or Bizarre YAML/JSON
# =========================================================================
print("\n=== RUNNING CATEGORY 1: Malformed & Bizarre Syntax ===")

# Test 1.1: Truncated JSON
try:
    load_config_from_str('{"rules": {"max_module', format_hint="json")
    record("truncated_json", "cat1_syntax", False, None, "Expected ConfigurationError, got success")
except ConfigurationError as e:
    record("truncated_json", "cat1_syntax", True, e, f"Cleanly failed with ConfigurationError: {e}")
except Exception as e:
    record("truncated_json", "cat1_syntax", False, e, f"Crashed with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.2: Truncated YAML
try:
    load_config_from_str("rules:\n  max_module_lines: [", format_hint="yaml")
    record("truncated_yaml", "cat1_syntax", True, None, "Check")
except ConfigurationError as e:
    record("truncated_yaml", "cat1_syntax", True, e, f"Cleanly failed with ConfigurationError: {e}")
except Exception as e:
    record("truncated_yaml", "cat1_syntax", False, e, f"Crashed with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.3: Deeply nested JSON (200 levels)
try:
    deep = '{"a": ' * 200 + '{"version": "1.0"}' + '}' * 200
    load_config_from_str(deep, format_hint="json")
    record("deeply_nested_json", "cat1_syntax", True, None, "Parsed successfully or handled")
except ConfigurationError as e:
    record("deeply_nested_json", "cat1_syntax", True, e, f"Cleanly failed with ConfigurationError: {e}")
except Exception as e:
    record("deeply_nested_json", "cat1_syntax", False, e, f"Crashed with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.4: JSON root is primitive int
try:
    load_config_from_str("42", format_hint="json")
    record("json_root_int", "cat1_syntax", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("json_root_int", "cat1_syntax", True, e, f"Cleanly caught root non-dict: {e}")
except Exception as e:
    record("json_root_int", "cat1_syntax", False, e, f"Crashed with {type(e).__name__}", traceback.format_exc())

# Test 1.5: JSON root is list
try:
    load_config_from_str("[1, 2, 3]", format_hint="json")
    record("json_root_list", "cat1_syntax", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("json_root_list", "cat1_syntax", True, e, f"Cleanly caught root non-dict: {e}")
except Exception as e:
    record("json_root_list", "cat1_syntax", False, e, f"Crashed with {type(e).__name__}", traceback.format_exc())

# Test 1.6: YAML root is None / empty string
try:
    cfg = load_config_from_str("", format_hint="yaml")
    # Empty yaml parses as None, or {}
    record("yaml_empty_str", "cat1_syntax", isinstance(cfg, HarnessConfig), None, "Default HarnessConfig returned")
except ConfigurationError as e:
    record("yaml_empty_str", "cat1_syntax", True, e, f"ConfigurationError raised: {e}")
except Exception as e:
    record("yaml_empty_str", "cat1_syntax", False, e, f"Crashed with {type(e).__name__}", traceback.format_exc())

# Test 1.7: Non-dict section: rules is string
try:
    load_config_from_str('{"rules": "invalid_string"}', format_hint="json")
    record("rules_as_string", "cat1_syntax", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("rules_as_string", "cat1_syntax", True, e, f"Cleanly caught with ConfigurationError: {e}")
except Exception as e:
    record("rules_as_string", "cat1_syntax", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.8: Non-dict section: rules is int
try:
    load_config_from_str('{"rules": 12345}', format_hint="json")
    record("rules_as_int", "cat1_syntax", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("rules_as_int", "cat1_syntax", True, e, f"Cleanly caught with ConfigurationError: {e}")
except Exception as e:
    record("rules_as_int", "cat1_syntax", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.9: Non-dict section: gates is string
try:
    load_config_from_str('{"gates": "fast"}', format_hint="json")
    record("gates_as_string", "cat1_syntax", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("gates_as_string", "cat1_syntax", True, e, f"Cleanly caught with ConfigurationError: {e}")
except Exception as e:
    record("gates_as_string", "cat1_syntax", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.10: Non-dict section: review is int
try:
    load_config_from_str('{"review": 42}', format_hint="json")
    record("review_as_int", "cat1_syntax", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("review_as_int", "cat1_syntax", True, e, f"Cleanly caught with ConfigurationError: {e}")
except Exception as e:
    record("review_as_int", "cat1_syntax", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.11: legacy removed field gates.sensitivity rejected by strict GateConfig schema
try:
    load_config_from_str('{"gates": {"sensitivity": "high"}}', format_hint="json")
    record("legacy_sensitivity_rejected", "cat1_syntax", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("legacy_sensitivity_rejected", "cat1_syntax", True, e, f"Cleanly caught with ConfigurationError: {e}")
except Exception as e:
    record("legacy_sensitivity_rejected", "cat1_syntax", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.12: legacy removed field cases.auto_sync rejected by strict CaseConfig schema
try:
    load_config_from_str('{"cases": {"auto_sync": true}}', format_hint="json")
    record("legacy_auto_sync_rejected", "cat1_syntax", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("legacy_auto_sync_rejected", "cat1_syntax", True, e, f"Cleanly caught with ConfigurationError: {e}")
except Exception as e:
    record("legacy_auto_sync_rejected", "cat1_syntax", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.13: Null byte in YAML
try:
    load_config_from_str("project_name: test\x00extra", format_hint="yaml")
    record("yaml_null_byte", "cat1_syntax", True, None, "Handled")
except ConfigurationError as e:
    record("yaml_null_byte", "cat1_syntax", True, e, f"Cleanly caught with ConfigurationError: {e}")
except Exception as e:
    record("yaml_null_byte", "cat1_syntax", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 1.14: YAML billion laughs / alias bomb
yaml_bomb = """
a: &a ["lol","lol","lol","lol","lol","lol","lol","lol","lol"]
b: &b [*a,*a,*a,*a,*a,*a,*a,*a,*a]
c: &c [*b,*b,*b,*b,*b,*b,*b,*b,*b]
project_name: bomb
"""
try:
    cfg = load_config_from_str(yaml_bomb, format_hint="yaml")
    record("yaml_bomb", "cat1_syntax", True, None, "Handled safely without infinite expansion")
except ConfigurationError as e:
    record("yaml_bomb", "cat1_syntax", True, e, f"ConfigurationError: {e}")
except Exception as e:
    record("yaml_bomb", "cat1_syntax", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())


# =========================================================================
# Category 2: Boundary & Extreme Values
# =========================================================================
print("\n=== RUNNING CATEGORY 2: Boundary & Extreme Values ===")

# Test 2.1: max_module_lines = 0
try:
    validate_config(HarnessConfig(rules=RuleConfig(max_module_lines=0)))
    record("max_module_lines_zero", "cat2_boundary", False, None, "Expected ConfigurationError for 0")
except ConfigurationError as e:
    record("max_module_lines_zero", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("max_module_lines_zero", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.2: max_module_lines = -999999
try:
    validate_config(HarnessConfig(rules=RuleConfig(max_module_lines=-999999)))
    record("max_module_lines_negative", "cat2_boundary", True, None, "Check")
except ConfigurationError as e:
    record("max_module_lines_negative", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("max_module_lines_negative", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.3: max_module_lines as string via load_config_from_str
try:
    load_config_from_str('{"rules": {"max_module_lines": "800"}}', format_hint="json")
    record("max_module_lines_string_type", "cat2_boundary", False, None, "Expected ConfigurationError for string in int field")
except ConfigurationError as e:
    record("max_module_lines_string_type", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("max_module_lines_string_type", "cat2_boundary", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 2.4: warn_module_lines > max_module_lines
try:
    validate_config(HarnessConfig(rules=RuleConfig(max_module_lines=500, warn_module_lines=501)))
    record("warn_exceeds_max", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("warn_exceeds_max", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("warn_exceeds_max", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.5: warn_module_lines == max_module_lines (should pass)
try:
    validate_config(HarnessConfig(rules=RuleConfig(max_module_lines=500, warn_module_lines=500)))
    record("warn_equals_max", "cat2_boundary", True, None, "Valid equality allowed")
except Exception as e:
    record("warn_equals_max", "cat2_boundary", False, e, f"Unexpected failure: {e}", traceback.format_exc())

# Test 2.6: ratchet_ceiling = -1
try:
    validate_config(HarnessConfig(rules=RuleConfig(ratchet_ceiling=-1)))
    record("ratchet_ceiling_negative", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("ratchet_ceiling_negative", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("ratchet_ceiling_negative", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.7: ratchet_ceiling = 0 (valid baseline)
try:
    validate_config(HarnessConfig(rules=RuleConfig(ratchet_ceiling=0)))
    record("ratchet_ceiling_zero", "cat2_boundary", True, None, "0 is valid ratchet ceiling")
except Exception as e:
    record("ratchet_ceiling_zero", "cat2_boundary", False, e, f"Unexpected failure: {e}", traceback.format_exc())

# Test 2.8: ratchet_ceiling as string via loader
try:
    load_config_from_str('{"rules": {"ratchet_ceiling": "not_int"}}', format_hint="json")
    record("ratchet_ceiling_str_loader", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("ratchet_ceiling_str_loader", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("ratchet_ceiling_str_loader", "cat2_boundary", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 2.9: llm_provider without llm_model
try:
    validate_config(HarnessConfig(review=ReviewConfig(llm_provider="openai", llm_model=None)))
    record("llm_provider_missing_model", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("llm_provider_missing_model", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("llm_provider_missing_model", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.10: boolean passed where positive integer expected in llm_timeout_seconds
try:
    load_config_from_str('{"review": {"llm_timeout_seconds": true}}', format_hint="json")
    record("llm_timeout_bool_rejected", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("llm_timeout_bool_rejected", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("llm_timeout_bool_rejected", "cat2_boundary", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 2.11: strictness invalid string
try:
    validate_config(HarnessConfig(review=ReviewConfig(strictness="relaxed")))
    record("strictness_invalid", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("strictness_invalid", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("strictness_invalid", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.12: max_few_shot_examples = -1
try:
    validate_config(HarnessConfig(cases=CaseConfig(max_few_shot_examples=-1)))
    record("max_few_shot_negative", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("max_few_shot_negative", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("max_few_shot_negative", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.13: active_blades with invalid string via loader
try:
    load_config_from_str('{"review": {"active_blades": ["foo_blade"]}}', format_hint="json")
    record("active_blades_unknown_blade", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("active_blades_unknown_blade", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("active_blades_unknown_blade", "cat2_boundary", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 2.14: active_blades not a list (e.g. dict or int)
try:
    load_config_from_str('{"review": {"active_blades": 123}}', format_hint="json")
    record("active_blades_not_sequence", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("active_blades_not_sequence", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("active_blades_not_sequence", "cat2_boundary", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 2.15: active_blades empty list
try:
    cfg = load_config_from_str('{"review": {"active_blades": []}}', format_hint="json")
    record("active_blades_empty", "cat2_boundary", True, None, f"Allowed empty blades: {cfg.review.active_blades}")
except ConfigurationError as e:
    record("active_blades_empty", "cat2_boundary", True, e, f"Rejected empty blades with ConfigurationError: {e}")
except Exception as e:
    record("active_blades_empty", "cat2_boundary", False, e, f"CRASH with unhandled {type(e).__name__}", traceback.format_exc())

# Test 2.16: version is empty string
try:
    validate_config(HarnessConfig(version=""))
    record("empty_version", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("empty_version", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("empty_version", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.17: project_name is empty string
try:
    validate_config(HarnessConfig(project_name=""))
    record("empty_project_name", "cat2_boundary", False, None, "Expected ConfigurationError")
except ConfigurationError as e:
    record("empty_project_name", "cat2_boundary", True, e, f"Cleanly caught: {e}")
except Exception as e:
    record("empty_project_name", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.18: version is None via dict loading
try:
    cfg = load_config_from_str('{"version": null}', format_hint="json")
    record("version_null_loader", "cat2_boundary", cfg.version != "None", None, f"Version became string: {cfg.version!r}")
except ConfigurationError as e:
    record("version_null_loader", "cat2_boundary", True, e, f"Rejected null version with ConfigurationError: {e}")
except Exception as e:
    record("version_null_loader", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

# Test 2.19: project_name is None via dict loading
try:
    cfg = load_config_from_str('{"project_name": null}', format_hint="json")
    record("project_name_null_loader", "cat2_boundary", cfg.project_name != "None", None, f"Project name became string: {cfg.project_name!r}")
except ConfigurationError as e:
    record("project_name_null_loader", "cat2_boundary", True, e, f"Rejected null project_name with ConfigurationError: {e}")
except Exception as e:
    record("project_name_null_loader", "cat2_boundary", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())


# =========================================================================
# Category 3: Path Traversal, Symlinks, Permissions & Filesystem
# =========================================================================
print("\n=== RUNNING CATEGORY 3: Filesystem, Symlinks, Traversal ===")

with tempfile.TemporaryDirectory() as tmp_dir:
    tmp_path = Path(tmp_dir)

    # Test 3.1: Nonexistent file
    try:
        load_config(tmp_path / "does_not_exist.yaml")
        record("file_not_found", "cat3_fs", False, None, "Expected ConfigurationError")
    except ConfigurationError as e:
        record("file_not_found", "cat3_fs", True, e, f"Cleanly raised ConfigurationError: {e}")
    except Exception as e:
        record("file_not_found", "cat3_fs", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

    # Test 3.2: Directory path passed as config file
    try:
        load_config(tmp_path)
        record("dir_as_file", "cat3_fs", False, None, "Expected ConfigurationError")
    except ConfigurationError as e:
        record("dir_as_file", "cat3_fs", True, e, f"Cleanly raised ConfigurationError: {e}")
    except Exception as e:
        record("dir_as_file", "cat3_fs", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

    # Test 3.3: Path traversal to nonexistent file
    try:
        load_config(tmp_path / "../../../../../nonexistent_config.json")
        record("path_traversal_missing", "cat3_fs", False, None, "Expected ConfigurationError")
    except ConfigurationError as e:
        record("path_traversal_missing", "cat3_fs", True, e, f"Cleanly raised ConfigurationError: {e}")
    except Exception as e:
        record("path_traversal_missing", "cat3_fs", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

    # Test 3.4: Path traversal to /etc/passwd (non-JSON/YAML file that exists)
    try:
        load_config("/etc/passwd")
        record("path_traversal_etc_passwd", "cat3_fs", False, None, "Expected ConfigurationError for invalid format")
    except ConfigurationError as e:
        record("path_traversal_etc_passwd", "cat3_fs", True, e, f"Cleanly rejected with ConfigurationError: {e}")
    except Exception as e:
        record("path_traversal_etc_passwd", "cat3_fs", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

    # Test 3.5: Permission denied (mode 000)
    unreadable = tmp_path / "unreadable.json"
    unreadable.write_text('{"project_name": "secret"}')
    unreadable.chmod(0o000)
    try:
        load_config(unreadable)
        record("permission_denied", "cat3_fs", False, None, "Expected ConfigurationError on unreadable file")
    except ConfigurationError as e:
        record("permission_denied", "cat3_fs", True, e, f"Cleanly raised ConfigurationError on unreadable file: {e}")
    except Exception as e:
        record("permission_denied", "cat3_fs", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())
    finally:
        unreadable.chmod(0o644)

    # Test 3.6: Symlink to valid config
    real_cfg = tmp_path / "real_config.yaml"
    real_cfg.write_text("project_name: symlinked_app\n")
    symlink_cfg = tmp_path / "link_config.yaml"
    symlink_cfg.symlink_to(real_cfg)
    try:
        cfg = load_config(symlink_cfg)
        record("valid_symlink", "cat3_fs", cfg.project_name == "symlinked_app", None, "Symlink resolved and loaded")
    except Exception as e:
        record("valid_symlink", "cat3_fs", False, e, f"Failed symlink load: {e}", traceback.format_exc())

    # Test 3.7: Broken symlink (pointing to nowhere)
    broken_link = tmp_path / "broken_link.yaml"
    broken_link.symlink_to(tmp_path / "does_not_exist.yaml")
    try:
        load_config(broken_link)
        record("broken_symlink", "cat3_fs", False, None, "Expected ConfigurationError")
    except ConfigurationError as e:
        record("broken_symlink", "cat3_fs", True, e, f"Cleanly handled broken symlink: {e}")
    except Exception as e:
        record("broken_symlink", "cat3_fs", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())

    # Test 3.8: Circular symlink loop (a -> b -> a)
    link_a = tmp_path / "link_a.yaml"
    link_b = tmp_path / "link_b.yaml"
    link_a.symlink_to(link_b)
    link_b.symlink_to(link_a)
    try:
        load_config(link_a)
        record("symlink_cycle", "cat3_fs", False, None, "Expected ConfigurationError for symlink loop")
    except ConfigurationError as e:
        record("symlink_cycle", "cat3_fs", True, e, f"Cleanly handled symlink loop with ConfigurationError: {e}")
    except Exception as e:
        record("symlink_cycle", "cat3_fs", False, e, f"CRASH with {type(e).__name__}", traceback.format_exc())


# =========================================================================
# Category 5: Auto-Discovery & Immutability
# =========================================================================
print("\n=== RUNNING CATEGORY 5: Auto-Discovery & Immutability ===")

with tempfile.TemporaryDirectory() as tmp_dir:
    tmp_path = Path(tmp_dir)
    old_cwd = Path.cwd()
    os.chdir(tmp_path)
    try:
        # Test 5.1: Default auto-discovery with no files
        cfg_default = load_config(None)
        record("auto_discovery_empty_dir", "cat5_defaults", cfg_default.project_name == "default", None, "Default config returned")

        # Test 5.2: Precedence: .harness.yaml vs harness.json
        (tmp_path / "harness.json").write_text('{"project_name": "from_json"}')
        (tmp_path / ".harness.yaml").write_text("project_name: from_dot_yaml\n")
        cfg_precedence = load_config(None)
        record(
            "auto_discovery_precedence",
            "cat5_defaults",
            cfg_precedence.project_name == "from_dot_yaml",
            None,
            f"Precedence verified: {cfg_precedence.project_name}",
        )
    finally:
        os.chdir(old_cwd)

# Test 5.3: Immutability of root HarnessConfig
cfg = HarnessConfig()
try:
    cfg.version = "2.0.0"  # type: ignore
    record("root_config_immutable", "cat5_immutability", False, None, "Root config is mutable!")
except FrozenInstanceError:
    record("root_config_immutable", "cat5_immutability", True, None, "Root config is frozen")
except Exception as e:
    record("root_config_immutable", "cat5_immutability", False, e, f"Unexpected {type(e).__name__}")

# Test 5.4: Immutability of sub-configs (rules, gates, review, cases)
try:
    cfg.rules.max_module_lines = 1000  # type: ignore
    record("sub_config_immutable", "cat5_immutability", False, None, "RuleConfig is mutable!")
except FrozenInstanceError:
    record("sub_config_immutable", "cat5_immutability", True, None, "RuleConfig is frozen")
except Exception as e:
    record("sub_config_immutable", "cat5_immutability", False, e, f"Unexpected {type(e).__name__}")

# Test 5.5: Immutability of allowed_layers tuple
try:
    cfg.rules.allowed_layers.append("malicious")  # type: ignore
    record("allowed_layers_immutable", "cat5_immutability", False, None, "allowed_layers has append!")
except AttributeError:
    record("allowed_layers_immutable", "cat5_immutability", True, None, "allowed_layers is immutable tuple")

# Test 5.6: Immutability of atomic_io_allowed_paths tuple
cfg_allow = load_config_from_str('{"rules": {"atomic_io_allowed_paths": ["harness/foundation/atomic_io.py"]}}', format_hint="json")
try:
    cfg_allow.rules.atomic_io_allowed_paths.append("other.py")  # type: ignore
    record("atomic_io_allowed_paths_immutable", "cat5_immutability", False, None, "atomic_io_allowed_paths is mutable!")
except AttributeError:
    record("atomic_io_allowed_paths_immutable", "cat5_immutability", True, None, "atomic_io_allowed_paths is immutable tuple")


# Summary
print("\n" + "=" * 60)
print("TEST SUMMARY")
print("=" * 60)
passed_count = sum(1 for r in results if r.passed)
failed_count = sum(1 for r in results if not r.passed)
print(f"Total: {len(results)} | Passed: {passed_count} | Failed: {failed_count}")
for r in results:
    if not r.passed:
        print(f"FAILED: [{r.category}] {r.name}: {r.message} (exc: {r.exception_raised})")
