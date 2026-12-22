#!/usr/bin/env python3
"""Check that a cleaned docking-arm tree differs from its original only in comments, docstrings and documentation.

    python3 verify_cleaning.py ORIGINAL_TREE CLEANED_TREE [--sums ORIGINAL_SHA256SUMS --prefix PREFIX]
                               [--allow PATH,PATH,...] [--details]

Python standard library only; nothing in either tree is imported or executed.

Per file of the two trees:
  SAME            byte-identical
  AST-IDENTICAL   .py: ast.dump() of both parsed modules is equal once docstrings are removed (comments are not in
                  the AST), i.e. the program is unchanged
  COMMENT-ONLY    .sh / .yaml / .yml: equal once comments (# outside quotes) and blank lines are removed
  STRINGS-ONLY    .py: the AST differs, but is equal once every string literal is blanked: only message / label text
                  changed (--details prints each changed literal)
  CODE-CHANGED    anything else in a .py / .sh / .yaml file (--details prints the changed lines)
  DOC-EDITED      documentation / other text files that differ (not checked further)
  RENAMED         declared with --renamed OLD=NEW (the content status follows in brackets)
  DROPPED / ADDED file only in the original / only in the cleaned tree

For model/ and model_b/ (arm 1) the engine's code_version() is recomputed from the files of both trees with the same
algorithm as model/params.py (SHA-256 over sorted relative path + bytes of every *.py / *.yaml, first 12 hex), so the
original value (cited in the paper) and the cleaned value are shown side by side.

--sums FILE: also check every file of ORIGINAL_TREE against FILE ("<sha256>  <PREFIX>/<path>" lines, as in
ORIGINAL_SHA256SUMS); lines whose path does not start with PREFIX/ are ignored. This shows that ORIGINAL_TREE is the
archived original.

Exit status 0 when no file is CODE-CHANGED outside the list given with --allow (comma-separated relative paths), no
file in a model/ or model_b/ or src/model/ folder is worse than AST-IDENTICAL / COMMENT-ONLY, and the sums (if given)
all match.
"""
import argparse
import ast
import difflib
import hashlib
import os
import sys

sys.dont_write_bytecode = True
ENGINE_DIRS = ("model/", "model_b/", "src/model/")


def files(root):
    out = set()
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in ("__pycache__", ".git")]
        for f in fn:
            out.add(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/"))
    return out


def read(p):
    with open(p, "rb") as f:
        return f.read()


def strip_docstrings(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            b = node.body
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) and isinstance(b[0].value.value, str):
                node.body = b[1:]
    return tree


class Blank(ast.NodeTransformer):
    def visit_Constant(self, node):
        return ast.Constant(value="") if isinstance(node.value, str) else node


def strings(tree):
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def strip_hash_comments(text):
    out = []
    for line in text.splitlines():
        q, res, prev = None, [], " "
        for ch in line:
            if q:
                if ch == q:
                    q = None
            elif ch in "'\"":
                q = ch
            elif ch == "#" and (prev.isspace() or not res):
                break
            res.append(ch)
            prev = ch
        s = "".join(res).rstrip()
        if s.strip():
            out.append(s)
    return out


def code_version(root, pkg):
    base = os.path.join(root, pkg)
    if not os.path.isdir(base):
        return None
    h = hashlib.sha256()
    for rel in sorted(r for r in files(base) if r.endswith((".py", ".yaml"))):
        h.update(rel.encode() + b"\0")
        h.update(read(os.path.join(base, rel)) + b"\0")
    return h.hexdigest()[:12]


def classify(a, b, rel):
    if a == b:
        return "SAME", []
    ta, tb = a.decode("utf-8", "replace"), b.decode("utf-8", "replace")
    if rel.endswith(".py"):
        A, B = strip_docstrings(ast.parse(ta)), strip_docstrings(ast.parse(tb))
        if ast.dump(A) == ast.dump(B):
            return "AST-IDENTICAL", []
        if ast.dump(Blank().visit(ast.parse(ast.unparse(A)))) == ast.dump(Blank().visit(ast.parse(ast.unparse(B)))):
            sa, sb = strings(A), strings(B)
            return "STRINGS-ONLY", [f"    - {x!r}\n    + {y!r}" for x, y in zip(sa, sb) if x != y]
        return "CODE-CHANGED", [l for l in difflib.unified_diff(ta.splitlines(), tb.splitlines(), lineterm="", n=0)][2:]
    if rel.endswith((".sh", ".yaml", ".yml")):
        ca, cb = strip_hash_comments(ta), strip_hash_comments(tb)
        if ca == cb:
            return "COMMENT-ONLY", []
        return "CODE-CHANGED", [l for l in difflib.unified_diff(ca, cb, lineterm="", n=0)][2:]
    return "DOC-EDITED", []


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("original")
    ap.add_argument("cleaned")
    ap.add_argument("--sums")
    ap.add_argument("--prefix", default="")
    ap.add_argument("--details", action="store_true",
                    help="print the changed lines / literals (they quote the removed text: for the archived originals)")
    ap.add_argument("--renamed", default="", help="comma-separated OLD=NEW: file OLD of the original is NEW in the cleaned tree")
    ap.add_argument("--allow", default="", help="comma-separated paths whose CODE-CHANGED / STRINGS-ONLY is declared")
    a = ap.parse_args()
    allow = {x for x in a.allow.split(",") if x}
    ren = dict(x.split("=", 1) for x in a.renamed.split(",") if x)
    fo, fc = files(a.original), files(a.cleaned)
    fc_orig = {next((o for o, n in ren.items() if n == r), r) for r in fc}
    counts, bad = {}, []
    lines = []
    for rel in sorted(fo | fc_orig):
        new = ren.get(rel, rel)
        if rel not in fc_orig:
            st, det = "DROPPED", []
        elif rel not in fo:
            st, det = "ADDED", []
        else:
            st, det = classify(read(os.path.join(a.original, rel)), read(os.path.join(a.cleaned, new)), rel)
        engine = rel.startswith(ENGINE_DIRS)
        if st in ("CODE-CHANGED", "STRINGS-ONLY", "ADDED") and (engine or rel not in allow):
            bad.append(f"{st} {rel}" + ("  (engine folder)" if engine else "  (not declared with --allow)"))
        if new != rel:
            st, rel = "RENAMED", f"{rel} -> {new} ({st.lower()})"
        counts[st] = counts.get(st, 0) + 1
        if st != "SAME":
            lines.append(f"{st:14s} {rel}")
            lines += det if a.details else []
    print("\n".join(lines))
    print("summary: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    for pkg in ("model", "model_b"):
        o, c = code_version(a.original, pkg), code_version(a.cleaned, pkg)
        if o:
            print(f"code_version {pkg}/: original {o}  cleaned {c}")
    if a.sums:
        n = ok = 0
        pre = a.prefix.rstrip("/") + "/" if a.prefix else ""
        for ln in open(a.sums, encoding="utf-8"):
            parts = ln.rstrip("\n").split("  ", 1)
            if len(parts) != 2 or len(parts[0]) != 64 or not parts[1].startswith(pre):
                continue
            n += 1
            p = os.path.join(a.original, parts[1][len(pre):])
            if os.path.isfile(p) and hashlib.sha256(read(p)).hexdigest() == parts[0]:
                ok += 1
            else:
                bad.append(f"original sum mismatch: {parts[1]}")
        extra = len(fo) - n
        print(f"original tree vs {os.path.basename(a.sums)} ({pre or 'all'}): {ok}/{n} files match; "
              f"{extra} file(s) of the tree not listed")
        if extra:
            bad.append(f"{extra} file(s) of the original tree not in the sums file")
    for b in bad:
        print("PROBLEM " + b)
    print("result: " + ("OK" if not bad else "FAIL"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
