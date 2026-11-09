#!/usr/bin/env python3
"""llm_provider.py -- which AI provider the notes jobs call, decided in one place.

collectors/notes_fetch.py (web facts) and collectors/notes_summarize.py (match reads and
recaps) both ask choose(env) for the provider and make(...) for its transport. Every
transport has the same call: `llm(unit_key, body) -> Responses-API-shaped dict`
(notes_fetch.parse_response reads it), raises notes_fetch.FetchError on a failed call and
notes_fetch.QuotaError (llm_freetier.QuotaExhausted is one; notes_fetch.is_quota) when the
provider will refuse every further call this run (out of credits, a daily cap, a bad or
blocked key): the job then stops calling, records it and exits 0, and the page keeps its
rule-written text.

FACEOFF_LLM_PROVIDER = groq | openai. Unset or empty: groq (owner, 2026-11-09: OpenAI's
credits are out). openai is used only when named explicitly.

  groq    llm_freetier.GroqLLM(key, timeout), key GROQ_API_KEY, free plan, priced at $0 (the
          spend ledger still gets a row per call); no web search (Groq does not run tools with
          structured output), so notes_fetch defers every team and exits 0. Its free-tier
          limits (LIMITS, from console.groq.com/settings/limits as of 2026-11-09; they change
          without notice): 30 requests/minute, 8,000 tokens/minute, where a request counts its
          prompt plus the max tokens it asks for, so one request over 8,000 is refused outright
          (HTTP 413); 1,000 requests and 200,000 tokens a day (a used-up day is QuotaExhausted).
          notes_summarize therefore asks for at most MAX_OUTPUT tokens (fitted to the prompt,
          see output_tokens), low reasoning, and paces its calls with Pacer.
  openai  notes_fetch.LiveLLM, api.openai.com, key OPENAI_API_KEY, priced from
          notes_fetch.PRICES; has web_search.

llm_freetier is imported only when groq is chosen, so a missing module is one clear error, not
a crash of the OpenAI path. (GitHub Models was considered: it was retired on 2026-07-30.)
Stdlib only.
"""
import importlib
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)

ENV = "FACEOFF_LLM_PROVIDER"
DEFAULT = "groq"
# name -> key variable, web search, free (priced at $0), (module, class) of a free tier
PROVIDERS = {
    "groq": {"key_env": "GROQ_API_KEY", "search": False, "free": True, "cls": ("llm_freetier", "GroqLLM")},
    "openai": {"key_env": "OPENAI_API_KEY", "search": True, "free": False, "cls": None},
}
# per-provider request limits the caller must respect (None: no pacing, the provider's 429s are enough)
LIMITS = {
    "groq": {"tpm": 8000, "rpm": 30, "max_output": 2500, "min_output": 1200, "effort": "low"},
}
CHARS_PER_TOKEN = 3.5      # prompt estimate (JSON-heavy input: ~3.5-4 characters a token); errs high
TPM_MARGIN = 300           # tokens kept free under the per-minute limit (the estimate is not exact)
MAX_WAIT_S = 300           # most a run sleeps for pacing; beyond it calls are deferred to the next run
                           # (each second asleep is an Actions second: docs, actions-minutes budget)


class ProviderError(Exception):
    """An unknown FACEOFF_LLM_PROVIDER, or a provider whose module cannot be loaded."""


def choose(env):
    """The provider name for this run (raises ProviderError for an unknown name)."""
    name = (env.get(ENV) or "").strip().lower() or DEFAULT
    if name not in PROVIDERS:
        raise ProviderError(f"{ENV}={name!r} is not one of {', '.join(PROVIDERS)}")
    return name


def key_env(name):
    return PROVIDERS[name]["key_env"]


def can_search(name):
    """True when the provider offers the web_search tool notes_fetch needs."""
    return PROVIDERS[name]["search"]


def is_free(name):
    """True when its calls cost $0 (the spend ledger still records each one)."""
    return PROVIDERS[name]["free"]


def limits(name):
    return LIMITS.get(name)


def default_model(name):
    """The model id a free-tier transport uses (None for openai: its jobs keep their own defaults)."""
    return getattr(_cls(name), "DEFAULT_MODEL", None) if PROVIDERS[name]["cls"] else None


def _cls(name):
    mod, cls = PROVIDERS[name]["cls"]
    try:
        return getattr(importlib.import_module(mod), cls)
    except (ImportError, AttributeError) as e:
        raise ProviderError(f"provider {name!r} needs collectors/{mod}.py with class {cls} "
                            f"({type(e).__name__}: {e})") from None


def make(name, key, timeout=180):
    """The transport for provider `name`: callable(unit_key, body) -> Responses-shaped dict."""
    if PROVIDERS[name]["cls"] is None:
        import notes_fetch
        return notes_fetch.LiveLLM(key, timeout)
    return _cls(name)(key, timeout)


def prompt_tokens(body):
    """Estimated prompt tokens of a Responses body: instructions, input and the output schema."""
    fmt = ((body.get("text") or {}).get("format") or {}).get("schema")
    chars = len(body.get("instructions") or "") + len(body.get("input") or "") + len(json.dumps(fmt or {}))
    return math.ceil(chars / CHARS_PER_TOKEN)


def output_tokens(name, prompt):
    """The max output tokens to ask for: the provider's MAX_OUTPUT, lowered so prompt + max fits
    the per-minute limit; None when even min_output does not fit (the call would be refused)."""
    lim = LIMITS.get(name)
    if not lim:
        return None
    room = lim["tpm"] - TPM_MARGIN - prompt
    return min(lim["max_output"], room) if room >= lim["min_output"] else None


class Pacer:
    """Keeps a run's requests under a per-minute token and request limit (a 60 s sliding window).
    wait(tokens) sleeps until the request fits and returns True, or returns False at once when
    the wait would take the run past `max_wait` seconds asleep in total (the caller defers)."""

    def __init__(self, tpm, rpm, max_wait=MAX_WAIT_S, clock=time.monotonic, sleep=time.sleep):
        self.tpm, self.rpm, self.max_wait = tpm, rpm, max_wait
        self.clock, self.sleep = clock, sleep
        self.sent = []          # (time, tokens) of the last 60 s
        self.waited = 0.0

    def _need(self, now, tokens):
        """Seconds until a request of `tokens` fits the window."""
        live = [(t, n) for t, n in self.sent if now - t < 60]
        need, used = 0.0, sum(n for _, n in live)
        for i, (t, n) in enumerate(live):
            if used + tokens <= self.tpm and len(live) - i < self.rpm:
                break
            used -= n
            need = t + 60 - now
        return max(0.0, need)

    def wait(self, tokens):
        now = self.clock()
        need = self._need(now, tokens)
        if need > 0:
            if self.waited + need > self.max_wait:
                return False
            self.sleep(need)
            self.waited += need
            now = self.clock()
        self.sent = [(t, n) for t, n in self.sent if now - t < 60] + [(now, tokens)]
        return True
