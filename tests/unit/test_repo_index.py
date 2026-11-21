"""Unit tests for L1 repository AST symbol index and cross-file reference discovery."""

from __future__ import annotations

import os
from pathlib import Path

from harness.ast import RepoSymbolIndex, build_repo_symbol_index


def _write_py(root: Path, rel_path: str, code: str) -> Path:
    """Create a Python file under root with parent directories."""
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(code, encoding="utf-8")
    return target


class TestRepoSymbolIndex:
    """Verify cross-file references, siblings, callers, ignores, and safety bounds."""

    def test_find_references_absolute_relative_alias_and_attributes(
        self, tmp_path: Path
    ) -> None:
        _write_py(tmp_path, "pkg/__init__.py", "")
        _write_py(
            tmp_path,
            "pkg/old.py",
            "CONST = 1\ndef old_fn():\n    return CONST\n",
        )
        _write_py(
            tmp_path,
            "pkg/rel_caller.py",
            "from .old import old_fn as legacy_alias\n\ndef use():\n    return legacy_alias()\n",
        )
        _write_py(
            tmp_path,
            "app/abs_caller.py",
            "import pkg.old as m\nfrom pkg import old\n\nX = m.CONST\nY = old.old_fn()\n",
        )
        _write_py(
            tmp_path,
            "app/unrelated.py",
            "def old_fn():\n    return 99\n\nZ = old_fn()\n",
        )

        index: RepoSymbolIndex = build_repo_symbol_index(tmp_path)

        fn_refs = index.find_references("pkg.old.old_fn", exclude_paths={"pkg/old.py"})
        fn_paths = {(r.rel_path, r.kind) for r in fn_refs}
        assert ("pkg/rel_caller.py", "import_from") in fn_paths
        assert ("pkg/rel_caller.py", "call") in fn_paths
        assert ("app/abs_caller.py", "call") in fn_paths
        assert all(r.rel_path != "app/unrelated.py" for r in fn_refs)

        file_refs = index.find_references("pkg/old.py", exclude_paths={"pkg/old.py"})
        caller_files = {r.rel_path for r in file_refs}
        assert caller_files == {"pkg/rel_caller.py", "app/abs_caller.py"}

        const_refs = index.find_references("pkg.old.CONST", exclude_paths={"pkg/old.py"})
        assert any(
            r.rel_path == "app/abs_caller.py" and r.kind == "attribute"
            for r in const_refs
        )

    def test_find_references_does_not_false_positive_on_unrelated_method_same_name(
        self, tmp_path: Path
    ) -> None:
        _write_py(tmp_path, "pkg/__init__.py", "")
        _write_py(tmp_path, "pkg/core.py", "class ActiveService:\n    pass\n")
        _write_py(
            tmp_path,
            "pkg/caller.py",
            "from pkg.core import ActiveService\n\ndef work(fp):\n    return fp.close()\n",
        )
        index = build_repo_symbol_index(tmp_path)
        assert index.find_references("pkg.core.close", exclude_paths={"pkg/core.py"}) == []

    def test_find_references_bare_identifier_catches_residual_definition(
        self, tmp_path: Path
    ) -> None:
        _write_py(tmp_path, "a.py", "def legacy_parse_branch():\n    return 1\n")
        _write_py(tmp_path, "b.py", "from a import legacy_parse_branch\n")

        index = build_repo_symbol_index(tmp_path)
        refs = index.find_references("legacy_parse_branch")
        assert any(r.rel_path == "a.py" and r.kind == "definition" for r in refs)
        assert any(r.rel_path == "b.py" and r.kind == "import_from" for r in refs)

    def test_find_sibling_modules_and_module_callers(self, tmp_path: Path) -> None:
        _write_py(tmp_path, "pkg/__init__.py", "")
        _write_py(tmp_path, "pkg/alpha.py", "def run():\n    return 1\n")
        _write_py(tmp_path, "pkg/beta.py", "def run():\n    return 2\n")
        _write_py(tmp_path, "pkg/test_alpha.py", "def test_run():\n    assert True\n")
        _write_py(tmp_path, "cli/entry.py", "from pkg.alpha import run\n")
        _write_py(tmp_path, "tests/test_entry.py", "from pkg import alpha\n")

        index = build_repo_symbol_index(tmp_path)

        siblings = index.find_sibling_modules("pkg/alpha.py")
        assert siblings == ["pkg/beta.py"]
        siblings_with_tests = index.find_sibling_modules("pkg/alpha.py", include_tests=True)
        assert siblings_with_tests == ["pkg/beta.py", "pkg/test_alpha.py"]

        callers = index.find_module_callers("pkg/alpha.py")
        assert [(c.rel_path, c.lineno) for c in callers] == [
            ("cli/entry.py", 1),
            ("tests/test_entry.py", 1),
        ]
        prod_callers = index.find_module_callers(
            "pkg/alpha.py", exclude_paths={"cli/entry.py"}, include_tests=False
        )
        assert prod_callers == []

    def test_exclude_paths_ignored_dirs_and_syntax_error_tolerance(
        self, tmp_path: Path
    ) -> None:
        _write_py(tmp_path, "core/good.py", "from core.target import fn\n")
        _write_py(tmp_path, "core/bad_syntax.py", "def broken(:\n    pass\n")
        _write_py(tmp_path, "vendor/lib.py", "from core.target import fn\n")
        _write_py(tmp_path, ".venv/site.py", "from core.target import fn\n")
        _write_py(tmp_path, "ignored_dir/skip.py", "from core.target import fn\n")

        index = build_repo_symbol_index(tmp_path, exclude_paths=("ignored_dir/",))
        assert "core/good.py" in index.modules
        assert "core/bad_syntax.py" not in index.modules
        assert "vendor/lib.py" not in index.modules
        assert ".venv/site.py" not in index.modules
        assert "ignored_dir/skip.py" not in index.modules

        refs = index.find_references("core.target.fn")
        assert [r.rel_path for r in refs] == ["core/good.py"]

    def test_symlinks_are_not_followed_and_src_layout_supported(
        self, tmp_path: Path
    ) -> None:
        outside = tmp_path / "outside.py"
        outside.write_text("from pkg import secret\n", encoding="utf-8")

        repo = tmp_path / "repo"
        _write_py(repo, "src/pkg/__init__.py", "")
        _write_py(repo, "src/pkg/caller.py", "from pkg.deleted import helper\n")
        os.symlink(outside, repo / "linked.py")

        index = build_repo_symbol_index(repo)
        assert "linked.py" not in index.modules
        assert index.modules["src/pkg/caller.py"].module_name == "pkg.caller"
        hits = index.find_references("pkg.deleted.helper")
        assert [h.rel_path for h in hits] == ["src/pkg/caller.py"]

    def test_lexical_scope_aliases_do_not_leak_or_bypass_shadowing(
        self, tmp_path: Path
    ) -> None:
        _write_py(tmp_path, "pkg/__init__.py", "")
        _write_py(tmp_path, "pkg/old.py", "def target():\n    return 1\n")
        _write_py(
            tmp_path,
            "app/scoped.py",
            (
                "def func_a():\n"
                "    from pkg.old import target as local_alias\n"
                "    return local_alias()\n\n"
                "def func_b(local_alias):\n"
                "    return local_alias()\n\n"
                "def func_c():\n"
                "    return local_alias()\n"
            ),
        )
        _write_py(
            tmp_path,
            "app/shadow_mod.py",
            (
                "from pkg.old import target as helper\n\n"
                "def shadowed_param(helper):\n"
                "    return helper()\n\n"
                "def shadowed_assign():\n"
                "    helper = lambda: 0\n"
                "    return helper()\n\n"
                "def real_use():\n"
                "    return helper()\n"
            ),
        )

        index = build_repo_symbol_index(tmp_path)
        assert index.modules["app/scoped.py"].alias_map == ()
        refs = index.find_references("pkg.old.target", exclude_paths={"pkg/old.py"})
        scoped_lines = {r.lineno for r in refs if r.rel_path == "app/scoped.py"}
        assert scoped_lines == {2, 3}

        shadow_lines = {r.lineno for r in refs if r.rel_path == "app/shadow_mod.py"}
        assert shadow_lines == {1, 11}

    def test_top_level_bindings_truncation_scan_errors_and_src_siblings(
        self, tmp_path: Path
    ) -> None:
        _write_py(tmp_path, "src/pkg/deleted.py", "def f():\n    return 1\n")
        _write_py(
            tmp_path,
            "src/pkg/sibling.py",
            "from pkg.other import reexported\nLOCAL = 1\n\ndef kept():\n    return LOCAL\n",
        )
        _write_py(tmp_path, "src/pkg/ab_test.py", "def run_ab():\n    return 1\n")
        _write_py(tmp_path, "src/pkg/broken.py", "def broken(:\n    pass\n")
        (tmp_path / "src/pkg/bad_utf8.py").write_bytes(b"\xff\xfe\x00\x00")
        _write_py(tmp_path, "gen_model.py", "X = 1\n")
        _write_py(tmp_path, "gen_out/skip.py", "Y = 2\n")

        index = build_repo_symbol_index(tmp_path, exclude_paths=("gen*/",))
        assert index.truncated is False
        assert len(index.scan_errors) == 2
        assert any("broken.py" in e for e in index.scan_errors)
        assert any("bad_utf8.py" in e for e in index.scan_errors)

        sib_entry = index.modules["src/pkg/sibling.py"]
        assert sib_entry.top_level_bindings == frozenset({"reexported", "LOCAL", "kept"})
        assert index.modules["src/pkg/ab_test.py"].is_test is False
        assert "gen_model.py" in index.modules
        assert "gen_out/skip.py" not in index.modules

        os.remove(tmp_path / "src/pkg/deleted.py")
        index_after_del = build_repo_symbol_index(tmp_path)
        siblings = index_after_del.find_sibling_modules("src/pkg/deleted.py")
        assert siblings == ["src/pkg/ab_test.py", "src/pkg/sibling.py"]

        truncated_idx = build_repo_symbol_index(tmp_path, max_files=1)
        assert truncated_idx.truncated is True
        assert "max_files" in truncated_idx.truncation_reason

    def test_bottom_imports_and_mutually_exclusive_branch_aliases(
        self, tmp_path: Path
    ) -> None:
        _write_py(tmp_path, "pkg/__init__.py", "")
        _write_py(tmp_path, "pkg/legacy.py", "def removed():\n    return 1\n")
        _write_py(tmp_path, "pkg/current.py", "def ok():\n    return 2\n")
        _write_py(
            tmp_path,
            "app/branch_alias.py",
            (
                "import pkg.legacy as api\n\n"
                "flag = True\n"
                "if flag:\n"
                "    import pkg.current as api\n"
                "    api.ok()\n"
                "else:\n"
                "    api.removed()\n"
            ),
        )
        _write_py(
            tmp_path,
            "app/bottom_import.py",
            (
                "def caller():\n"
                "    return api.removed()\n\n"
                "def shadowed(api):\n"
                "    return api.removed()\n\n"
                "import pkg.legacy as api\n"
            ),
        )
        _write_py(
            tmp_path,
            "app/try_alias.py",
            (
                "try:\n"
                "    import pkg.current as mod\n"
                "    mod.ok()\n"
                "except ImportError:\n"
                "    import pkg.legacy as mod\n"
                "    mod.removed()\n"
            ),
        )

        index = build_repo_symbol_index(tmp_path)

        leg_refs = index.find_references(
            "pkg.legacy.removed", exclude_paths={"pkg/legacy.py"}
        )
        assert {(r.rel_path, r.lineno, r.kind) for r in leg_refs} == {
            ("app/branch_alias.py", 8, "call"),
            ("app/bottom_import.py", 2, "call"),
            ("app/try_alias.py", 6, "call"),
        }

        cur_ok = index.find_references(
            "pkg.current.ok", exclude_paths={"pkg/current.py"}
        )
        assert {(r.rel_path, r.lineno, r.kind) for r in cur_ok} == {
            ("app/branch_alias.py", 6, "call"),
            ("app/try_alias.py", 3, "call"),
        }
        assert (
            index.find_references(
                "pkg.current.removed", exclude_paths={"pkg/current.py"}
            )
            == []
        )

    def test_class_body_attributes_and_imports_do_not_leak_to_methods_or_later_defs(
        self, tmp_path: Path
    ) -> None:
        _write_py(tmp_path, "pkg/__init__.py", "")
        _write_py(tmp_path, "pkg/legacy.py", "def removed():\n    return 1\n")
        _write_py(tmp_path, "pkg/current.py", "def cur():\n    return 2\n")
        _write_py(
            tmp_path,
            "pkg/class_attr_leak.py",
            (
                "import pkg.legacy as api\n"
                "class C:\n"
                "    api = 123\n"
                "    def m(self):\n"
                "        return api.removed()\n"
                "class D:\n"
                "    import pkg.current as api\n"
                "    x = api.cur()\n"
                "    def m(self):\n"
                "        return api.removed()\n"
                "def later():\n"
                "    return api.removed()\n"
            ),
        )
        index = build_repo_symbol_index(tmp_path)
        leg_refs = index.find_references(
            "pkg.legacy.removed", exclude_paths={"pkg/legacy.py"}
        )
        assert {(r.rel_path, r.lineno, r.kind) for r in leg_refs} == {
            ("pkg/class_attr_leak.py", 5, "call"),
            ("pkg/class_attr_leak.py", 10, "call"),
            ("pkg/class_attr_leak.py", 12, "call"),
        }
        cur_refs = index.find_references(
            "pkg.current.cur", exclude_paths={"pkg/current.py"}
        )
        assert {(r.rel_path, r.lineno, r.kind) for r in cur_refs} == {
            ("pkg/class_attr_leak.py", 8, "call"),
        }
