#!/usr/bin/env python3
"""llm_common.py -- what every AI call of the notes shares: the error types, the answer parser,
key redaction, the spend ledger and the run log.

Used by collectors/notes_summarize.py (match reads and recaps), collectors/llm_provider.py (which
provider) and collectors/llm_freetier.py (Groq's transport). Every transport has the same call:
`llm(unit_key, body) -> Responses-API-shaped dict`, which parse_response reads; it raises
FetchError on a failed call and QuotaError when the provider will refuse every further call this
run (a daily cap, a bad or blocked key): the job then stops calling, records it and exits 0, and
the page keeps its rule-written text.

(These helpers lived in collectors/notes_fetch.py, the web-facts fetcher, until it was retired on
2026-11-11: the AI provider is Groq only and Groq has no web search.)
Stdlib only.
"""
import json
import os
import re
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

API_MAX_BYTES = 4 * 1024 * 1024   # one response; ~6,000 output tokens is tens of KB
UA = ("Faceoff-CS2-insights/0.3 (non-commercial fan analytics; "
      "https://github.com/AverageNftEnjoyer/Face-Off; python-urllib; low volume)")
LLM_BACKOFF = [5, 20, 60]         # seconds between retries of a 429 / 5xx / network error
MAX_RETRY_AFTER = 120             # longest Retry-After honoured; a longer one is a quota stop


class FetchError(Exception):
    """A call failed: FetchError(message, usage dict)."""


class QuotaError(FetchError):
    """The provider will refuse every further call this run: a free tier's daily cap, or a key
    refused (401 / 403). Never retried; the job stops calling, records it and exits 0 (the page
    keeps its rule-written text). A rate-limit 429 is not this: it keeps its backoff."""


def is_quota(e):
    """True for an error that stops the run's calls."""
    return isinstance(e, QuotaError)


def strict(props):
    """A strict json_schema object: every property required, no others."""
    return {"type": "object", "additionalProperties": False, "properties": props, "required": list(props)}


def parse_response(resp):
    """Responses-API-shaped object -> (parsed JSON, usage dict). FetchError(msg, usage) when the
    run did not complete, refused, or answered with something that is not JSON."""
    usage = resp.get("usage") or {}
    u = {"input_tokens": int(usage.get("input_tokens") or 0),
         "output_tokens": int(usage.get("output_tokens") or 0)}
    if resp.get("error"):
        raise FetchError(f"api error: {resp['error']}", u)
    if resp.get("status") not in (None, "completed"):
        why = (resp.get("incomplete_details") or {}).get("reason")
        raise FetchError(f"response {resp.get('status')}" + (f" ({why})" if why else ""), u)
    text, refusal = "", None
    for o in resp.get("output") or []:
        if o.get("type") != "message":
            continue
        for c in o.get("content") or []:
            if c.get("type") == "output_text":
                text += c.get("text") or ""
            elif c.get("type") == "refusal":
                refusal = c.get("refusal") or "refused"
    if refusal and not text:
        raise FetchError(f"model refused: {refusal[:120]}", u)
    try:
        return json.loads(text), u
    except ValueError:
        raise FetchError(f"output is not JSON (prose?): {text.strip()[:80]!r}", u)


# key shapes an error text might quote: sk-... (OpenAI / Anthropic style), Groq gsk_..., Google AIza...
_KEYLIKE = re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9*_.\-]{4,}")
_KEYLIKE_FREE = re.compile(r"\bgsk_[A-Za-z0-9*_\-]{4,}|\bAIza[A-Za-z0-9*_\-]{8,}")


def redact(text, key=None):
    """Scrub the API key, and anything shaped like an API key, from text bound for the log line,
    stdout or a GitHub issue: the log is published."""
    text = str(text)
    if key:
        text = text.replace(key, "[redacted]")
    return _KEYLIKE_FREE.sub("[redacted]", _KEYLIKE.sub("sk-[redacted]", text))


def say_stop(job, line, env):
    """The one clear line of a quota stop (a ::warning:: annotation in GitHub Actions too)."""
    print(f"{job}: STOP {line}", file=sys.stderr)
    if env.get("GITHUB_ACTIONS") == "true":
        print(f"::warning::{job}: {line}")


class SpendLedger:
    """Each live call as one insert-only `llm_spend` row (migration 0011), written as the call
    returns (docs/security/08-sms-pumping.md, 11-race-condition.md). On only when the run's env has
    DATABASE_URL (a workflow) and the run is live; otherwise (a local run, the tests) the JSONL log
    is the only record. A live run in GitHub Actions without it is refused before any call
    (`missing`). A database error stops further calls (the caller checks record()'s result)."""

    def __init__(self, scope, mode, run_at, model, env):
        self.scope, self.mode, self.run_at, self.model = scope, mode, run_at, model
        self.workflow_run = env.get("GITHUB_RUN_ID")
        self.on = bool(env.get("DATABASE_URL")) and mode == "live"
        self.conn, self.error = None, None
        self._lock = threading.Lock()

    @staticmethod
    def missing(env, mode):
        """The refusal when a live run in GitHub Actions has no DATABASE_URL, else None: a
        workflow records every AI call in Neon and never falls back to the JSONL log alone."""
        if mode == "live" and env.get("GITHUB_ACTIONS") == "true" and not env.get("DATABASE_URL"):
            return ("DATABASE_URL is not set: a live run in GitHub Actions records each AI call "
                    "in Neon (llm_spend) and never falls back to the JSONL log; no calls made")
        return None

    def record(self, usage, usd):
        """False when the row could not be written (the caller stops calling)."""
        if not self.on:
            return True
        try:
            with self._lock:
                import queries
                if self.conn is None:
                    import pgconn
                    self.conn = pgconn.connect()
                queries.llm_spend_insert(self.scope, self.mode, self.run_at, self.model, usage, usd,
                                         self.workflow_run, conn=self.conn)
                self.conn.commit()
            return True
        except Exception as e:      # DBError / DBUnavailable / driver missing
            self.error = f"spend ledger: {type(e).__name__}: {e}"
            return False

    def close(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass


# The run log (notes_summarize's notes_summary_log.jsonl) grows by a few lines a day (~1 KB a
# day); a log keeps this month and the LOG_KEEP_MONTHS - 1 before it and never holds more.
LOG_KEEP_MONTHS = 3


def append_log(log_path, line, month, keep=LOG_KEEP_MONTHS):
    """Append one JSON line to a run log, first dropping the lines of runs before the
    last `keep` calendar months (by run_at; unreadable lines go too). Lines are appended
    in run order, so the file is rewritten only when its first line is that old: about
    once a month; every other run is a plain append."""
    y, m = int(month[:4]), int(month[5:7])
    i = y * 12 + m - 1 - (keep - 1)
    oldest = f"{i // 12:04d}-{i % 12 + 1:02d}"

    def kept(ln):
        try:
            r = json.loads(ln)
            return isinstance(r, dict) and str(r.get("run_at", ""))[:7] >= oldest
        except ValueError:
            return False

    first = None
    if os.path.exists(log_path):
        with open(log_path, encoding="utf-8") as f:
            first = next((ln for ln in f if ln.strip()), None)
    if first is not None and not kept(first):
        with open(log_path, encoding="utf-8") as f:
            keep_lines = [ln.rstrip("\n") + "\n" for ln in f if ln.strip() and kept(ln)]
        write(log_path, "".join(keep_lines) + line + "\n")
        return
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    with open(log_path, "a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")


def load_aliases():
    """data/team_aliases.json's {team: [short names]} ({} when missing)."""
    try:
        with open(os.path.join(paths.DATA, "team_aliases.json"), encoding="utf-8") as f:
            return json.load(f).get("aliases") or {}
    except (OSError, ValueError):
        return {}


def dumps(obj):
    return json.dumps(obj, sort_keys=True, indent=1, ensure_ascii=False) + "\n"


def write(path, text):
    """Write `text` atomically (a temp file, then a rename)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def read_json(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)
