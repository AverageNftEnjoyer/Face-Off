#!/usr/bin/env python3
"""
secret_scan.py -- no credential leaves this machine in a commit, and none is
published on the site (docs/security/02-git-folder.md).

PATTERNS are the shapes of the credentials this project has or may get:
a Postgres URL with a password, a Neon password (npg_), OpenAI / Anthropic
keys, GitHub tokens, AWS keys, private keys, Discord webhooks, Vercel deploy
hooks. A secret's value is never printed: a hit names the file, the line and
the kind.

Modes:
  python checks/secret_scan.py             every tracked file (ci.yml)
  python checks/secret_scan.py --hook      the pre-push hook: every line added
                                           by the commits being pushed (stdin is
                                           git's pre-push ref list), so a secret
                                           committed and then deleted is caught too
  scan_tree(dir) / env_values()            used by checks/public_files.py on the
                                           built site

FIXTURES are the fake credentials the tests use on purpose (tests/test_db_schema.py);
a new one goes there with its file. Stdlib only.
"""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

# (kind, literal(s) every match contains, pattern): the literal is a fast pre-filter, so a
# pattern only runs on text that could match it
PATTERNS = [
    ("postgres URL with password", "postgres", re.compile(r"postgres(?:ql)?://[^\s:/@'\"]+:[^\s@'\"]+@[^\s'\"]+")),
    ("Neon password", "npg_", re.compile(r"(?<![A-Za-z0-9])npg_[A-Za-z0-9]{10,}")),
    ("OpenAI / Anthropic key", "sk-", re.compile(r"(?<![A-Za-z0-9])sk-(?:proj-|ant-|svcacct-)?[A-Za-z0-9_-]{32,}")),
    ("GitHub token", ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"), re.compile(r"(?<![A-Za-z0-9])(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("AWS access key", "AKIA", re.compile(r"(?<![A-Z0-9])AKIA[0-9A-Z]{16}(?![A-Z0-9])")),
    ("private key", "PRIVATE KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Discord webhook", "/api/webhooks/", re.compile(r"discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]{20,}")),
    ("Vercel deploy hook", "integrations/deploy", re.compile(r"api\.vercel\.com/v1/integrations/deploy/[A-Za-z0-9_]+/[A-Za-z0-9]{6,}")),
]
FIXTURES = {   # fake credentials the tests use on purpose (tests/test_db_schema.py)
    "postgresql://u:p@127.0.0.1:1/x",
    "postgresql://user:hunter2@ep-x-pooler.example.com/db?sslmode=require",
    "postgres://a:b@c/d",
    "npg_Zq9xK2secret",
    "postgresql://neondb_owner:{pw}@ep-cool-1-pooler.c-2.aws.neon.tech/neondb?sslmode=require",
    "postgresql://u:s3cr%40t!pw@h.example.com/db",
}
# environment variables that hold real secrets: their literal values must never appear
SECRET_ENV = ("DATABASE_URL", "DATABASE_URL_READ", "DATABASE_URL_ADMIN", "OPENAI_API_KEY",
              "ANTHROPIC_API_KEY", "GROQ_API_KEY", "ODDSPAPI_KEY", "FACEOFF_BETA_KEYS", "VERCEL_DEPLOY_HOOK", "VERCEL_TOKEN", "GITHUB_TOKEN", "GH_TOKEN", "DISCORD_WEBHOOK_URL")
BINARY = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".avif", ".woff", ".woff2", ".ttf", ".pdf", ".db")


def scan_text(text):
    """[(kind, line number)] for every non-fixture credential in text."""
    hits = []
    for kind, lit, rx in PATTERNS:
        if not any(x in text for x in ((lit,) if isinstance(lit, str) else lit)):
            continue
        for m in rx.finditer(text):
            if m.group(0) not in FIXTURES:
                hits.append((kind, text.count("\n", 0, m.start()) + 1))
    return hits


def env_values():
    """[(name, value)] of secret env vars set here, plus a Postgres URL's password alone."""
    out = []
    for name in SECRET_ENV:
        v = os.environ.get(name, "")
        if len(v) < 12:
            continue
        out.append((name, v))
        m = re.match(r"postgres(?:ql)?://[^:/@]+:([^@]+)@", v)
        if m and len(m.group(1)) >= 8:
            out.append((name + " password", m.group(1)))
    return out


def _read(path):
    if path.lower().endswith(BINARY):
        return None
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return None
    if b"\0" in raw[:8192]:
        return None
    return raw.decode("utf-8", "replace")


def scan_files(files, root, values=()):
    """Problems in these files (paths relative to root); secret values never printed."""
    out = []
    for rel in files:
        text = _read(os.path.join(root, rel))
        if text is None:
            continue
        for kind, line in scan_text(text):
            out.append(f"{rel}:{line}: looks like a {kind}")
        for name, v in values:
            if v in text:
                out.append(f"{rel}: contains the value of {name}")
    return out


def scan_tree(root, values=()):
    files = [os.path.relpath(os.path.join(d, f), root).replace("\\", "/")
             for d, _, fs in os.walk(root) for f in fs]
    return scan_files(sorted(files), root, values)


def _git(*args):
    return subprocess.run(["git", *args], cwd=paths.ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=True).stdout


def scan_tracked():
    return scan_files(_git("ls-files").splitlines(), paths.ROOT, env_values())


def scan_push(ref_lines):
    """Every line added by the commits a push sends (git's pre-push stdin)."""
    zero = "0" * 40
    out = []
    for ln in ref_lines:
        parts = ln.split()
        if len(parts) != 4 or parts[1] == zero:            # a branch delete sends nothing
            continue
        local, remote = parts[1], parts[3]
        rng = [local, "--not", "--remotes"] if remote == zero else [f"{remote}..{local}"]
        log = _git("log", "-p", "--no-color", "--format=commit %h", *rng)
        commit, fname = "?", "?"
        for line in log.splitlines():
            if line.startswith("commit "):
                commit = line[7:]
            elif line.startswith("+++ "):
                fname = line[6:] if line.startswith("+++ b/") else line[4:]
            elif line.startswith("+") and not fname.lower().endswith(BINARY):
                for kind, _ in scan_text(line[1:]):
                    out.append(f"commit {commit} {fname}: adds a {kind}")
                for name, v in env_values():
                    if v in line:
                        out.append(f"commit {commit} {fname}: adds the value of {name}")
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    bad = scan_push(sys.stdin.read().splitlines()) if "--hook" in argv else scan_tracked()
    if bad:
        print("secret_scan: possible credentials (values not shown):")
        for b in bad:
            print("  " + b)
        print("  remove them (and rotate any real one); a test fixture goes in FIXTURES")
        return 1
    print("secret_scan: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
