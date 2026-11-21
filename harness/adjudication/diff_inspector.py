"""Linear-time unified diff block parser with Python literal stripping."""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass
import operator
import re
import textwrap

from harness.adjudication.contract_parser import is_test_file_path

_HEADER_PREFIXES = (
    "diff --git ", "index ", "new file mode ", "deleted file mode ", "old mode ", "new mode ",
    "similarity index ", "dissimilarity index ", "rename from ", "rename to ",
    "copy from ", "copy to ", "Binary files ", "GIT binary patch", "--- ", "+++ ",
)
_F_PREFIXES = frozenset({"f", "rf", "fr"})
_C_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\", '"': '"'}
_ID_LITERAL_RE = re.compile(r"^[A-Za-z0-9_.\-/]{1,64}$")
_HUNK_TEST_RE = re.compile(r"^@@[^@]*@@\s*(?:async\s+)?def\s+(test_\w+)\b")
_HUNK_CLASS_RE = re.compile(r"^@@[^@]*@@\s*class\s+(\w+)\b")
_CLASS_DEF_RE = re.compile(r"^([ \t]*)class\s+(\w+)\b")
_DEF_TEST_RE = re.compile(r"^([ \t]*)(?:async\s+)?def\s+(test_\w+)\b")
_DEF_OR_CLASS_RE = re.compile(r"^([ \t]*)(?:(?:async\s+)?def|class)\s+\w+\b")
_DEF_OR_CLASS_NAME_RE = re.compile(r"^(?:(?:async\s+)?def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_TOP_IMPORT_FROM_RE = re.compile(r"^from\s+(?:\.+[A-Za-z0-9_.]*|[A-Za-z0-9_.]+)\s+import\b")
_METHOD_SELF_RE = re.compile(r"^[ \t]*(?:async\s+)?def\s+\w+\s*\(\s*(?:self|cls)\b")
_VERIFY_STMT_RE = re.compile(
    r"^[ \t]*(?:assert(?:\s|\(|$)"
    r"|(?:async\s+)?with\b[^\n#]*\b(?:raises|warns|assertRaises\w*|assertWarns\w*)\s*\("
    r"|(?:(?:[\w.]+\.)?(?:raises|warns)|self\.assert\w+|assert_\w+)\s*\()"
)


@dataclass(frozen=True)
class TestDiffSummary:
    """Structured analysis of test-file modifications and assertion deltas."""
    modified_tests: frozenset[str]
    deleted_test_funcs: frozenset[str]
    modified_test_files: frozenset[str]
    has_unpreserved_deleted_assert: bool
    scope_assert_deltas: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]
    added_test_code: str
    added_test_id_code: str
    modified_file_tests: tuple[tuple[str, frozenset[str]], ...] = ()


def is_doc_file_path(path: str) -> bool:
    """Return True when file path targets Markdown or reStructuredText documentation."""
    return path.strip().lower().endswith((".md", ".rst"))


def _unescape_git_path(raw: str) -> str:
    """Decode git C-quoted path tokens including octal UTF-8 escape sequences."""
    def _repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if len(tok) >= 4 and "0" <= tok[1] <= "7":
            return bytes(int(p, 8) for p in tok.split("\\")[1:] if p).decode("utf-8", "replace")
        return _C_ESCAPES.get(tok[1], tok[1])
    return re.sub(r"(?:\\[0-7]{3})+|\\.", _repl, raw)


def _decode_git_diff_path(raw: str) -> str:
    """Decode an optionally C-quoted git diff path token."""
    cleaned = raw.strip()
    if len(cleaned) >= 2 and cleaned.startswith('"') and cleaned.endswith('"'):
        return _unescape_git_path(cleaned[1:-1])
    return cleaned


def _parse_c_quoted_prefix(text: str) -> tuple[str, str] | None:
    """Parse a leading C-quoted string token and return (decoded, remainder)."""
    if not text.startswith('"'):
        return None
    idx = 1
    total = len(text)
    while idx < total:
        ch = text[idx]
        if ch == "\\":
            idx += 2
            continue
        if ch == '"':
            return _unescape_git_path(text[1:idx]), text[idx + 1 :]
        idx += 1
    return None


def parse_diff_header_paths(line: str) -> tuple[str, str] | None:
    """Parse (a_path, b_path) from a diff --git header supporting quotes, spaces, and Unicode."""
    if not line.startswith("diff --git ") or not (rest := line[11:].strip()):
        return None
    if rest.startswith('"'):
        parsed_a = _parse_c_quoted_prefix(rest)
        if parsed_a is None:
            return None
        a_raw, rem = parsed_a[0], parsed_a[1].lstrip()
        if not rem:
            return None
        parsed_b = _parse_c_quoted_prefix(rem) if rem.startswith('"') else None
        b_raw = parsed_b[0] if parsed_b is not None else rem
        return a_raw.removeprefix("a/"), b_raw.removeprefix("b/")
    if '"' in rest:
        quote_idx = rest.find(' "')
        if quote_idx != -1:
            a_raw = rest[:quote_idx].strip()
            rem = rest[quote_idx + 1 :].lstrip()
            parsed_b = _parse_c_quoted_prefix(rem)
            b_raw = parsed_b[0] if parsed_b is not None else _decode_git_diff_path(rem)
            return a_raw.removeprefix("a/"), b_raw.removeprefix("b/")
    if " b/" in rest and rest.startswith("a/"):
        pos, first = 0, None
        while (idx := rest.find(" b/", pos)) != -1:
            a_c, b_c = rest[2:idx], rest[idx + 3 :]
            if a_c == b_c:
                return a_c, b_c
            first, pos = first or (a_c, b_c), idx + 1
        return first
    parts = rest.split(None, 1)
    return (parts[0].removeprefix("a/"), parts[1].removeprefix("b/")) if len(parts) == 2 else None


def split_diff_blocks(pr_diff: str) -> list[tuple[str, str]]:
    """Split unified diff text in linear time into per-file (b_path, block_text) tuples."""
    blocks, cur_path, cur_lines, seen = [], "", [], False
    for raw_line in pr_diff.splitlines(keepends=True):
        if raw_line.startswith("diff --git "):
            if seen:
                blocks.append((cur_path, "".join(cur_lines)))
            seen = True
            parsed = parse_diff_header_paths(raw_line.rstrip("\r\n"))
            cur_path, cur_lines = (parsed[1].strip() if parsed else ""), [raw_line]
        elif seen:
            cur_lines.append(raw_line)
    return blocks + [(cur_path, "".join(cur_lines))] if seen else [("", pr_diff)]


def split_block_hunks(block_text: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Split a file diff block into (hunk_header, [(tag, line_text), ...]) hunks."""
    hunks, cur_header, cur_lines, in_hunk = [], "", [], False
    for raw_line in block_text.splitlines():
        if raw_line.startswith("@@"):
            if in_hunk and cur_lines:
                hunks.append((cur_header, cur_lines))
            cur_header, cur_lines, in_hunk = raw_line, [], True
        elif not in_hunk and (any(raw_line.startswith(p) for p in _HEADER_PREFIXES) or not raw_line.startswith(("+", "-", " "))):
            continue
        elif raw_line.startswith(("+", "-", " ")):
            in_hunk = True
            cur_lines.append((raw_line[0], raw_line[1:]))
        elif in_hunk and not raw_line:
            cur_lines.append((" ", ""))
    if cur_lines:
        hunks.append((cur_header, cur_lines))
    return hunks


def _find_unescaped(text: str, start: int, token: str) -> int:
    """Find next unescaped occurrence of token starting at index start."""
    idx, total = start, len(text)
    while idx < total:
        if text[idx] == "\\":
            idx += 2
        elif text.startswith(token, idx):
            return idx
        else:
            idx += 1
    return -1


def _scan_fstring_end(text: str, quote_idx: int) -> tuple[int, bool]:
    """Scan a single-line f-string literal; return (end_idx_or_-1, eol_cont)."""
    qch, idx, total, depth, inner_q = text[quote_idx], quote_idx + 1, len(text), 0, None
    while idx < total:
        ch = text[idx]
        if ch == "\\":
            if inner_q is None and depth == 0 and idx + 1 >= total:
                return -1, True
            idx += 2
            continue
        if inner_q is not None:
            inner_q = None if ch == inner_q else inner_q
        elif depth > 0:
            inner_q = ch if ch in ("'", '"') else inner_q
            if ch in "{}":
                depth += 1 if ch == "{" else -1
        elif ch == "{" and idx + 1 < total and text[idx + 1] == "{":
            idx += 2
            continue
        elif ch == "{":
            depth = 1
        elif ch == qch:
            return idx, False
        idx += 1
    return -1, False


def _scan_python_line(text: str, ml_quote: str | None, sq_cont: str | None, preserve_ids: bool) -> tuple[str, int | None, str | None, str | None, int | None]:
    """Strip string literals on one line while preserving code, comments, and multiline state."""
    if ml_quote is None and sq_cont is None and "'" not in text and '"' not in text and "#" not in text:
        return text, None, None, None, None
    out, comment_col, opened_ml_col, idx, total = [], None, None, 0, len(text)
    if cont := (ml_quote or sq_cont):
        if (end := _find_unescaped(text, 0, cont)) == -1:
            keep_sq = sq_cont is not None and (len(text) - len(text.rstrip("\\"))) % 2 == 1
            return "", None, ml_quote, (sq_cont if keep_sq else None), None
        ml_quote, sq_cont, idx = None, None, end + len(cont)
    while idx < total:
        ch = text[idx]
        if ch == "#":
            comment_col = idx
            out.append(text[idx:])
            break
        if ch in ("'", '"'):
            is_f = any((st := idx - w) >= 0 and text[st:idx].lower() in _F_PREFIXES and (st == 0 or not (text[st - 1].isalnum() or text[st - 1] == "_")) for w in (2, 1))
            if text.startswith(ch * 3, idx):
                q3, end = ch * 3, _find_unescaped(text, idx + 3, ch * 3)
                out.append('""')
                if end == -1:
                    ml_quote, opened_ml_col = q3, idx
                    break
                idx = end + 3
                continue
            end, eol = _scan_fstring_end(text, idx) if is_f else (_find_unescaped(text, idx + 1, ch), False)
            if end == -1:
                eol = eol or (not is_f and (len(text) - len(text.rstrip("\\"))) % 2 == 1)
                out.append('""')
                sq_cont = ch if eol else sq_cont
                break
            keep = preserve_ids and (not is_f) and bool(_ID_LITERAL_RE.fullmatch(text[idx + 1 : end]))
            out.append(text[idx : end + 1] if keep else '""')
            idx = end + 1
            continue
        out.append(ch)
        idx += 1
    return "".join(out), comment_col, ml_quote, sq_cont, opened_ml_col


def scan_python_image(lines: list[tuple[str, str]], preserve_ids: bool) -> list[tuple[str, str, str]]:
    """Scan a hunk image in one pass returning (tag, stripped, code_no_comment)."""
    last_ml = {q: max((i for i, (_, t) in enumerate(lines) if q in t), default=-1) for q in ('"""', "'''")}
    results, ml_quote, sq_cont = [], None, None
    for line_idx, (tag, text) in enumerate(lines):
        stripped, comment_col, next_ml, sq_cont, ml_col = _scan_python_line(text, ml_quote, sq_cont, preserve_ids)
        if ml_col is not None and tag == " " and last_ml.get(next_ml or "", -1) <= line_idx:
            before, after = text[:ml_col].strip(), text[ml_col + 3 :].strip()
            if (not after or after.startswith((",", ")", "]", "}", "#"))) and (not before or not any(c in before for c in "=([{:,")):
                next_ml = None
        ml_quote = next_ml
        results.append((tag, stripped, text if comment_col is None else text[:comment_col]))
    return results


def extract_python_added_code(block_text: str, *, preserve_id_literals: bool = False) -> str:
    """Extract added Python lines from a diff block with string literals stripped."""
    added = []
    for _, hlines in split_block_hunks(block_text):
        post_s = scan_python_image([(t, ln) for t, ln in hlines if t in (" ", "+")], preserve_id_literals)
        added.extend(stripped for tag, stripped, _ in post_s if tag == "+")
    return "\n".join(added)


def _canonicalize_assert(raw_stmt: str) -> str:
    """Normalize an assert, raises/warns context, or check call via AST unparse."""
    cleaned = textwrap.dedent(raw_stmt).strip()
    try:
        if cleaned.startswith(("with ", "async with ")):
            header = cleaned if cleaned.endswith(":") else f"{cleaned}:"
            mod = ast.parse(f"{header}\n    pass")
            if mod.body and isinstance(mod.body[0], (ast.With, ast.AsyncWith)):
                items = [ast.unparse(it.context_expr) for it in mod.body[0].items]
                chk = [s for s in items if re.search(r"\b(?:raises|warns|assertRaises\w*|assertWarns\w*)\s*\(", s)]
                return f"with {', '.join(chk or items)}"
        mod = ast.parse(cleaned)
        if mod.body and isinstance(mod.body[0], ast.Assert):
            return f"assert {ast.unparse(mod.body[0].test)}"
        if mod.body and isinstance(mod.body[0], ast.Expr) and isinstance(mod.body[0].value, ast.Call):
            return ast.unparse(mod.body[0].value)
    except SyntaxError:
        pass
    return " ".join(cleaned.split())


def _collect_image_assertions(
    file_path: str, hunk_header: str, scanned: list[tuple[str, str, str]],
    target_tag: str, assert_map: dict[tuple[str, str, str], list[str]], deleted_funcs: set[str],
) -> None:
    """Collect real target_tag verification checks grouped by (file_path, class_name, test_name)."""
    hunk_m, cls_m = _HUNK_TEST_RE.match(hunk_header), _HUNK_CLASS_RE.match(hunk_header)
    cur_class, cls_indent = (cls_m.group(1) if cls_m else ""), None
    cur_test, test_indent, min_body = (hunk_m.group(1) if hunk_m else None), None, None
    idx, total = 0, len(scanned)
    while idx < total:
        tag, stripped, code_raw = scanned[idx]
        if (s_clean := stripped.strip()) and not s_clean.startswith("#"):
            indent = len(stripped) - len(stripped.lstrip(" \t"))
            if cls_indent is not None and indent <= cls_indent and not s_clean.startswith("@"):
                cur_class, cls_indent = "", None
            if cm := _CLASS_DEF_RE.match(stripped):
                eff = max(0, min_body - 4) if (test_indent is None and min_body is not None) else (test_indent or 0)
                if cur_test is not None and indent <= eff:
                    cur_test, test_indent, min_body = None, None, None
                if cur_test is None:
                    cur_class, cls_indent = cm.group(2), len(cm.group(1))
            elif tm := _DEF_TEST_RE.match(stripped):
                if indent == 0:
                    cur_class, cls_indent = "", None
                cur_test, test_indent, min_body = tm.group(2), len(tm.group(1)), None
                if target_tag == "-" and tag == "-":
                    deleted_funcs.add(cur_test)
            elif _DEF_OR_CLASS_RE.match(stripped):
                if indent == 0:
                    cur_class, cls_indent = "", None
                eff = max(0, min_body - 4) if (test_indent is None and min_body is not None) else (test_indent or 0)
                if cur_test is not None and (indent <= eff or (test_indent is None and min_body is None and indent > 0 and bool(_METHOD_SELF_RE.match(stripped)))):
                    cur_test, test_indent, min_body = None, None, None
            else:
                if cur_test is not None and test_indent is None and (min_body is None or indent < min_body):
                    min_body = indent
                if _VERIFY_STMT_RE.match(stripped):
                    has_tag, parts, depth, nt, ns, nc = (tag == target_tag), [], 0, tag, stripped, code_raw
                    while True:
                        has_tag, cp = has_tag or (nt == target_tag), ns.split("#", 1)[0]
                        parts.append(nc)
                        depth += sum(cp.count(c) for c in "([{") - sum(cp.count(c) for c in ")]}")
                        if (depth <= 0 and not nc.rstrip().endswith("\\")) or idx + 1 >= total:
                            break
                        idx += 1
                        nt, ns, nc = scanned[idx]
                    if has_tag:
                        assert_map.setdefault((file_path, cur_class, cur_test or "__module__"), []).append(_canonicalize_assert("\n".join(parts)))
        idx += 1


def analyze_test_diff(diff_blocks: list[tuple[str, str]]) -> TestDiffSummary:
    """Analyze Python test blocks for assertion deletions, scope tracking, and tautologies."""
    test_blocks = [(p, b) for p, b in diff_blocks if (not p) or (p.endswith(".py") and is_test_file_path(p))]
    del_map: dict[tuple[str, str, str], list[str]] = {}
    add_map: dict[tuple[str, str, str], list[str]] = {}
    del_funcs, mod_files, add_skel, add_id = set(), set(), [], []
    file_tests_map: dict[str, set[str]] = {}
    for path, blk in test_blocks:
        blk_del: set[str] = set()
        for hdr, hlines in split_block_hunks(blk):
            post_lines = [(t, ln) for t, ln in hlines if t in (" ", "+")]
            _collect_image_assertions(path, hdr, scan_python_image([(t, ln) for t, ln in hlines if t in (" ", "-")], False), "-", del_map, blk_del)
            post_s = scan_python_image(post_lines, False)
            add_skel.extend(st for tg, st, _ in post_s if tg == "+")
            add_id.extend(st for tg, st, _ in scan_python_image(post_lines, True) if tg == "+")
            _collect_image_assertions(path, hdr, post_s, "+", add_map, set())
        if blk_del:
            del_funcs.update(blk_del)
            if path:
                mod_files.add(path)
                file_tests_map.setdefault(path, set()).update(blk_del)
    mod_tests, has_unpres, deltas = set(del_funcs), False, []
    for (fp, cname, sname), d_list in del_map.items():
        dc, ac = Counter(d_list), Counter(a_list := add_map.get((fp, cname, sname), []))
        if not (unpres := dc - ac):
            continue
        has_unpres = True
        if sname != "__module__":
            mod_tests.add(sname)
        if fp:
            mod_files.add(fp)
            target_set = file_tests_map.setdefault(fp, set())
            if sname != "__module__":
                target_set.add(sname)
        if novel := ac - dc:
            deltas.append((tuple(d for d in d_list if unpres[d] > 0), tuple(a for a in a_list if novel[a] > 0)))
    file_tests = tuple((fp, frozenset(ts)) for fp, ts in sorted(file_tests_map.items()))
    return TestDiffSummary(frozenset(mod_tests), frozenset(del_funcs), frozenset(mod_files), has_unpres, tuple(deltas), "\n".join(add_skel), "\n".join(add_id), file_tests)


def extract_deleted_files(diff_blocks: list[tuple[str, str]]) -> tuple[str, ...]:
    """Extract relative paths of files physically deleted in the diff."""
    deleted: list[str] = []
    for b_path, blk in diff_blocks:
        lines = blk.splitlines()
        is_deleted = any(
            ln == "+++ /dev/null" or ln.startswith("deleted file mode ")
            for ln in lines
        )
        if not is_deleted:
            continue
        target = b_path
        for ln in lines:
            if ln.startswith("diff --git "):
                parsed = parse_diff_header_paths(ln)
                if parsed and parsed[0]:
                    target = parsed[0]
                    break
            elif ln.startswith("--- "):
                decoded = _decode_git_diff_path(ln[4:])
                if decoded != "/dev/null":
                    target = decoded.removeprefix("a/")
                    break
        if target and target not in deleted:
            deleted.append(target)
    return tuple(deleted)


def extract_renamed_source_files(diff_blocks: list[tuple[str, str]]) -> tuple[str, ...]:
    """Extract original relative paths of Python files moved/renamed in the diff."""
    renamed: list[str] = []
    for b_path, blk in diff_blocks:
        for ln in blk.splitlines():
            if ln.startswith("rename from "):
                old_path = _decode_git_diff_path(ln[12:])
                if old_path and old_path != b_path and old_path not in renamed:
                    renamed.append(old_path)
    return tuple(renamed)


def _extract_top_level_import_bindings(
    scanned: list[tuple[str, str, str]], target_tag: str
) -> list[str]:
    """Extract top-level 'from ... import' bound names whose lines carry target_tag."""
    bound: list[str] = []
    idx, total = 0, len(scanned)
    while idx < total:
        tag, stripped, code_raw = scanned[idx]
        if stripped == stripped.lstrip(" \t") and _TOP_IMPORT_FROM_RE.match(stripped):
            stmt_lines: list[tuple[str, str]] = []
            depth = 0
            while True:
                nt, ns, nc = scanned[idx]
                stmt_lines.append((nt, nc))
                no_comment = ns.split("#", 1)[0]
                depth += sum(no_comment.count(c) for c in "([{") - sum(
                    no_comment.count(c) for c in ")]}"
                )
                if (depth <= 0 and not nc.rstrip().endswith("\\")) or idx + 1 >= total:
                    break
                idx += 1
            if any(t == target_tag for t, _ in stmt_lines):
                src = "\n".join(line for _, line in stmt_lines)
                try:
                    mod = ast.parse(src)
                except SyntaxError:
                    mod = None
                if mod and mod.body and isinstance(mod.body[0], ast.ImportFrom):
                    imp = mod.body[0]
                    if imp.module != "__future__":
                        for alias in imp.names:
                            if alias.name == "*":
                                continue
                            name = alias.asname or alias.name
                            if name.startswith("__") and name.endswith("__"):
                                continue
                            line_idx = (alias.lineno or 1) - 1
                            in_target = (
                                stmt_lines[line_idx][0] == target_tag
                                if 0 <= line_idx < len(stmt_lines)
                                else True
                            )
                            if in_target:
                                bound.append(name)
        idx += 1
    return bound


def extract_deleted_python_symbols(
    diff_blocks: list[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    """Extract (file_path, symbol) pairs for removed defs, classes, or top-level imports."""
    results: list[tuple[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for path, blk in diff_blocks:
        if not path or not path.endswith(".py"):
            continue
        deleted_order: list[str] = []
        added_names: set[str] = set()
        for _, hlines in split_block_hunks(blk):
            pre_s = scan_python_image([(t, ln) for t, ln in hlines if t in (" ", "-")], False)
            post_s = scan_python_image([(t, ln) for t, ln in hlines if t in (" ", "+")], False)
            for tag, stripped, _ in pre_s:
                if tag == "-" and (m := _DEF_OR_CLASS_NAME_RE.match(stripped)):
                    name = m.group(1)
                    if not (name.startswith("__") and name.endswith("__")):
                        deleted_order.append(name)
            deleted_order.extend(_extract_top_level_import_bindings(pre_s, "-"))
            for tag, stripped, _ in post_s:
                if tag == "+" and (m := _DEF_OR_CLASS_NAME_RE.match(stripped)):
                    added_names.add(m.group(1))
            added_names.update(_extract_top_level_import_bindings(post_s, "+"))
        for name in deleted_order:
            if name not in added_names and (path, name) not in seen_pairs:
                seen_pairs.add((path, name))
                results.append((path, name))
    return tuple(results)


_CONST_SENTINEL = object()
_CMP_OPS: dict[type[ast.cmpop], object] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}


def _eval_non_str_const(expr: ast.AST) -> object:
    """Evaluate primitive non-string constant AST expressions for tautology checks."""
    if isinstance(expr, ast.Constant) and not isinstance(expr.value, str):
        return expr.value
    if (
        isinstance(expr, ast.UnaryOp)
        and isinstance(expr.op, (ast.USub, ast.UAdd))
        and isinstance(expr.operand, ast.Constant)
        and isinstance(expr.operand.value, (int, float))
        and not isinstance(expr.operand.value, bool)
    ):
        val = expr.operand.value
        return -val if isinstance(expr.op, ast.USub) else +val
    return _CONST_SENTINEL


def _const_truth(node: ast.AST) -> bool | None:
    """Return True/False if node has constant truth value, or None if runtime-dependent."""
    if isinstance(node, ast.Constant):
        return None if isinstance(node.value, str) else bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = _const_truth(node.operand)
        return None if inner is None else (not inner)
    if isinstance(node, ast.Compare):
        cur = _eval_non_str_const(node.left)
        if cur is _CONST_SENTINEL:
            return None
        for op, comp in zip(node.ops, node.comparators):
            nxt, fn = _eval_non_str_const(comp), _CMP_OPS.get(type(op))
            if nxt is _CONST_SENTINEL or fn is None:
                return None
            try:
                if not fn(cur, nxt):  # type: ignore[operator]
                    return False
            except TypeError:
                return None
            cur = nxt
        return True
    if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.Or, ast.And)):
        vals = [_const_truth(v) for v in node.values]
        target = isinstance(node.op, ast.Or)
        if any(v is target for v in vals):
            return target
        return (not target) if all(v is (not target) for v in vals) else None
    return None


def has_constant_tautology(added_test_code: str) -> bool:
    """Detect constant-truth assert tautologies via AST without false-positiving 'and True'."""
    if not added_test_code.strip():
        return False
    try:
        mod = ast.parse(textwrap.dedent(added_test_code))
        if any(isinstance(n, ast.Assert) and _const_truth(n.test) is True for n in ast.walk(mod)):
            return True
    except SyntaxError:
        pass
    lines = added_test_code.splitlines()
    idx, total = 0, len(lines)
    while idx < total:
        if re.match(r"^assert(?:\s|\(|$)", lines[idx].lstrip(" \t")):
            chunk, depth = [], 0
            while idx < total:
                ln = lines[idx]
                chunk.append(ln)
                code = ln.split("#", 1)[0]
                depth += sum(code.count(c) for c in "([{") - sum(code.count(c) for c in ")]}")
                if (depth <= 0 and not code.rstrip().endswith("\\")) or idx + 1 >= total:
                    break
                idx += 1
            try:
                stmt_mod = ast.parse(textwrap.dedent("\n".join(chunk)).strip())
                if stmt_mod.body and isinstance(stmt_mod.body[0], ast.Assert) and _const_truth(stmt_mod.body[0].test) is True:
                    return True
            except SyntaxError:
                pass
        idx += 1
    return False
