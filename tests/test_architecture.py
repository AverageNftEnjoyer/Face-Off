"""ARCHITECTURE.md and the folder layout stay in step.

Fails when a code file is missing from the module map, when the map names a
file that does not exist, when a code folder is missing from paths.CODE_DIRS
or the document, when Python code appears outside the code folders (for
example back in data/ or at the repo root), or when a module outside research/
imports a research/ module.
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

ROOT = paths.ROOT
DOC = os.path.join(ROOT, "ARCHITECTURE.md")
ROOT_CODE = {"paths.py"}                  # the only code allowed at the top level
SKIP_DIRS = {".git", ".claude", ".github", "__pycache__", "public", "node_modules",
             ".venv", "venv", "env", "docs", "tests"}


def doc_text():
    with open(DOC, encoding="utf-8") as f:
        return f.read()


def code_files():
    """Every .py file in the code folders, as folder/name.py."""
    out = set()
    for d in paths.CODE_DIRS:
        for fn in os.listdir(os.path.join(ROOT, d)):
            if fn.endswith(".py"):
                out.add(f"{d}/{fn}")
    return out


def _git_ignored(rel):
    """True when git ignores `rel` (a generated file that need not exist in a fresh checkout)."""
    import subprocess
    try:
        return subprocess.run(["git", "check-ignore", "-q", rel], cwd=ROOT, capture_output=True).returncode == 0
    except OSError:
        return False


class TestArchitectureDoc(unittest.TestCase):
    def test_every_code_file_is_in_the_module_map(self):
        text = doc_text()
        missing = sorted(f for f in code_files() | ROOT_CODE if f"`{f}`" not in text)
        self.assertEqual(missing, [], "add these to the module map in ARCHITECTURE.md")

    def test_every_mapped_file_exists(self):
        # the change log is history: it may name files that were later deleted
        current = doc_text().split("## Change log")[0]
        named = set(re.findall(r"`((?:[a-z_]+/)+[A-Za-z0-9_.-]+\.(?:py|html|json|yml|jpg|png))`", current))
        gone = sorted(p for p in named
                      if not p.startswith(("data/", "public/", "out/"))   # data/ and outputs: generated or listed by name
                      and not os.path.exists(os.path.join(ROOT, p)))
        # generated, gitignored files (the bundle, the notes snapshot) exist only after a build
        gone = [p for p in gone if not _git_ignored(p)]
        self.assertEqual(gone, [], "ARCHITECTURE.md names files that no longer exist")


class TestLayout(unittest.TestCase):
    def test_no_code_outside_the_code_folders(self):
        allowed = set(paths.CODE_DIRS)
        stray = []
        for fn in os.listdir(ROOT):
            if fn.endswith(".py") and fn not in ROOT_CODE:
                stray.append(fn)
        for top in os.listdir(ROOT):
            p = os.path.join(ROOT, top)
            if not os.path.isdir(p) or top in allowed or top in SKIP_DIRS:
                continue
            for dirpath, dirnames, filenames in os.walk(p):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
                stray += [os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/")
                          for f in filenames if f.endswith(".py")]
        self.assertEqual(sorted(stray), [], "code belongs in one of paths.CODE_DIRS (see ARCHITECTURE.md)")

    def test_module_names_are_unique_across_folders(self):
        seen = {}
        for f in sorted(code_files()):
            seen.setdefault(os.path.basename(f), []).append(f)
        dupes = {k: v for k, v in seen.items() if len(v) > 1}
        self.assertEqual(dupes, {}, "folders share one import namespace; rename one of these")

    def test_nothing_outside_research_imports_research(self):
        # research/ holds by-hand studies: no production module may depend on one
        import ast
        research = {os.path.basename(f)[:-3] for f in code_files() if f.startswith("research/")}
        bad = []
        for f in sorted(code_files()):
            if f.startswith("research/"):
                continue
            with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names |= {a.name.split(".")[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names.add(node.module.split(".")[0])
                elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)                         and getattr(node.func, "id", getattr(node.func, "attr", "")) in ("__import__", "import_module"):
                    names.add(str(node.args[0].value).split(".")[0])
            bad += [f"{f} imports {m}" for m in sorted(names & research)]
        self.assertEqual(bad, [], "research/ modules are by-hand studies; move shared code out of research/")


if __name__ == "__main__":
    unittest.main()
