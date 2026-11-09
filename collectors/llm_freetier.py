#!/usr/bin/env python3
"""llm_freetier.py -- Groq's free plan as an LLM transport with notes_fetch.LiveLLM's interface.

    llm = GroqLLM(key, timeout=180)
    resp = llm(unit_key, body)             # body: an OpenAI Responses-API request body
    data, usage = notes_fetch.parse_response(resp)

GroqLLM takes the same Responses-API body notes_fetch / notes_summarize build (model,
instructions, input, max_output_tokens, store, optional reasoning, and text.format =
{"type": "json_schema", "name", "schema", "strict": true}), translates it to Groq's
OpenAI-compatible chat completions, and returns a dict shaped like a Responses-API response:
`status` ("completed" / "incomplete" / "failed"), `incomplete_details`, `usage` (input_tokens,
output_tokens), and `output` (one "message" holding an "output_text" or a "refusal"). The body's
`model` is OpenAI's and is ignored: Groq uses its own model (default below, or the env override).

Key (never in the URL, never logged; every error text goes through _redact):
  GROQ_API_KEY    Groq: sign up at https://console.groq.com, then API Keys -> Create (no card,
                  free plan). Sent as Authorization: Bearer.

Model (env override; a model id must match _MODEL_ID):
  FACEOFF_GROQ_MODEL    default openai/gpt-oss-120b (strict json_schema, reasoning_effort).
                        A model not in GROQ_SCHEMA_MODELS gets json_object mode instead: the schema
                        is written into the system prompt and the answer is checked against it here.

Free-plan limits, as documented on 2026-11-09. THEY CHANGE without notice; the account's own
page is the record (https://console.groq.com/settings/limits):
  openai/gpt-oss-120b and openai/gpt-oss-20b: 30 requests/minute, 1,000 requests/day,
  8,000 tokens/minute, 200,000 tokens/day. The 8k tokens/minute counts the prompt plus the
  requested max tokens, so one large call can be refused (HTTP 413) outright.

Errors: HTTP 429 and 5xx are retried with notes_fetch.LLM_BACKOFF, honouring Retry-After, capped
at notes_fetch.MAX_RETRY_AFTER; network errors are retried the same way. A daily quota (or a 429
asking to wait longer than MAX_RETRY_AFTER) raises QuotaExhausted (a notes_fetch.QuotaError, so a
FetchError) at once: the caller stops calling for the run. A refused key (401 / 403) raises
QuotaExhausted too, since every further call would fail the same way. 400 / 401 / 403 / 404 / 413
are never retried, except that a 400 naming an optional knob (reasoning_effort, or a json_schema
response_format) is asked again once without it, as LiveLLM does.

What the Responses body loses in translation: `store`, `max_tool_calls`; a `web_search` tool is
refused (FetchError): Groq does not run tools together with structured output, and a fact fetch
without search would invent. reasoning.effort -> reasoning_effort (gpt-oss: low / medium / high;
others: not sent).

Imports notes_fetch for FetchError, redact, the backoff constants and the User-Agent. When
notes_fetch runs as a script, import this module only after notes_fetch has defined those (e.g.
inside main()): this module then uses that same __main__ module, so `except FetchError` there
also catches QuotaExhausted.

All HTTP goes through collectors/netsafe.py to one fixed host (docs/security/14-ssrf.md).
Stdlib only.
"""
import json
import os
import re
import sys
import time
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402,F401  (puts every code folder on sys.path)
import netsafe  # noqa: E402


def _notes_fetch():
    """notes_fetch as the caller sees it: the running script itself when notes_fetch is __main__
    (a second import would make a second FetchError class that its `except` does not catch)."""
    main = sys.modules.get("__main__")
    if os.path.basename(getattr(main, "__file__", "") or "") == "notes_fetch.py":
        if not hasattr(main, "FetchError"):
            raise ImportError("import llm_freetier after notes_fetch defines FetchError (e.g. inside main())")
        return main
    import notes_fetch
    return notes_fetch


_nf = _notes_fetch()
FetchError = _nf.FetchError


class QuotaExhausted(getattr(_nf, "QuotaError", FetchError)):
    """Groq will refuse every further call this run: its daily quota is used up, or the key is
    refused (401 / 403). A notes_fetch.QuotaError (itself a FetchError) where notes_fetch defines one."""


GROQ_HOST = "api.groq.com"
GROQ_URL = "https://" + GROQ_HOST + "/openai/v1/chat/completions"
GROQ_DEFAULT_MODEL = "openai/gpt-oss-120b"
# Groq models that take response_format json_schema with strict: true (console.groq.com/docs/structured-outputs)
GROQ_SCHEMA_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b")

# $0 on the free tier (input, output per 1M tokens), so the spend ledger records nothing. True only
# while the key's project / account has no billing attached (see the docstring).
PRICES = {GROQ_DEFAULT_MODEL: (0.0, 0.0), "openai/gpt-oss-20b": (0.0, 0.0), "qwen/qwen3.8-27b": (0.0, 0.0)}

API_MAX_BYTES = _nf.API_MAX_BYTES
RETRY_CODES = (429, 500, 502, 503, 504)
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/\-]{0,79}$")
_KEYLIKE = re.compile(r"gsk_[A-Za-z0-9]{12,}")


def _redact(text, key=None):
    """notes_fetch.redact, plus anything shaped like a Groq key."""
    return _KEYLIKE.sub("[redacted]", _nf.redact(text, key))


def _model(env, default):
    m = (os.environ.get(env) or default).strip()
    if not _MODEL_ID.match(m) or ".." in m:
        raise FetchError(f"{env}: not a model id: {m[:40]!r}")
    return m


def _wants_search(body):
    return any((t or {}).get("type", "").startswith("web_search") for t in body.get("tools") or [])


def _fmt(body):
    return ((body.get("text") or {}).get("format") or {})


def _input_text(inp):
    """Responses `input`: a string, or a list of messages whose content is a string or text parts."""
    if isinstance(inp, str):
        return inp
    out = []
    for m in inp or []:
        c = m.get("content") if isinstance(m, dict) else m
        if isinstance(c, list):
            c = "".join(p.get("text") or "" for p in c if isinstance(p, dict))
        out.append(str(c or ""))
    return "\n\n".join(out)


def _response(text=None, refusal=None, status="completed", reason=None, inp=0, out=0, searches=0, model=None):
    """A Responses-API-shaped dict that notes_fetch.parse_response reads."""
    content = [{"type": "refusal", "refusal": refusal}] if refusal else [{"type": "output_text", "text": text or ""}]
    r = {"object": "response", "model": model, "status": status,
         "usage": {"input_tokens": int(inp or 0), "output_tokens": int(out or 0)},
         "output": [{"type": "web_search_call", "status": "completed"} for _ in range(int(searches or 0))]
         + [{"type": "message", "role": "assistant", "content": content}]}
    if reason:
        r["incomplete_details"] = {"reason": reason}
    return r


# ---- a light JSON Schema check (Groq's json_object mode does not enforce one) --------------
def schema_problems(value, schema, root=None, where="$", depth=0):
    """First few ways `value` breaks `schema` (type, enum, required, additionalProperties: false,
    items, properties, anyOf, local $ref); [] when it fits."""
    root = schema if root is None else root
    if depth > 40:
        return []
    s = schema or {}
    if isinstance(s.get("$ref"), str):
        m = re.match(r"^#/(\$defs|definitions)/([^/]+)$", s["$ref"])
        s = ((root.get(m.group(1)) or {}).get(m.group(2)) or {}) if m else {}
    alts = s.get("anyOf") or s.get("oneOf")
    if alts:
        if any(not schema_problems(value, a, root, where, depth + 1) for a in alts):
            return []
        return [f"{where}: matches no allowed form"]
    t = s.get("type")
    types = t if isinstance(t, list) else ([t] if t else [])
    ok = {"null": value is None, "boolean": isinstance(value, bool), "string": isinstance(value, str),
          "integer": isinstance(value, int) and not isinstance(value, bool),
          "number": isinstance(value, (int, float)) and not isinstance(value, bool),
          "array": isinstance(value, list), "object": isinstance(value, dict)}
    if types and not any(ok.get(x) for x in types):
        return [f"{where}: expected {'/'.join(types)}"]
    if "enum" in s and value not in s["enum"]:
        return [f"{where}: {str(value)[:30]!r} not allowed"]
    out = []
    if isinstance(value, dict):
        props = s.get("properties") or {}
        out += [f"{where}.{k}: missing" for k in s.get("required") or [] if k not in value]
        if s.get("additionalProperties") is False:
            out += [f"{where}.{k}: not in the schema" for k in value if k not in props]
        for k, v in value.items():
            if k in props:
                out += schema_problems(v, props[k], root, f"{where}.{k}", depth + 1)
    elif isinstance(value, list) and "items" in s:
        for i, v in enumerate(value):
            out += schema_problems(v, s["items"], root, f"{where}[{i}]", depth + 1)
            if len(out) > 5:
                break
    return out[:6]


# ---- transport -------------------------------------------------------------
class _FreeTierLLM:
    NAME = HOST = ENV_MODEL = DEFAULT_MODEL = None

    def __init__(self, key, timeout=180):
        self.key, self.timeout = key, timeout
        self.model = _model(self.ENV_MODEL, self.DEFAULT_MODEL)

    # subclasses: _url(), _headers(), _request(body) -> (payload, fallbacks), _convert(resp, ctx),
    # _daily(err, msg) -> bool, _wait(e, err) -> seconds or None, _fallback(payload, msg, used) -> payload or None

    def __call__(self, unit_key, body):
        payload, ctx = self._request(body)
        return self._convert(self._send(payload, ctx), ctx)

    def _fail(self, text, cls=None):
        return (cls or FetchError)(_redact(f"{self.NAME} {text}", self.key))

    def _send(self, payload, ctx):
        used = set()
        backoffs = iter(list(_nf.LLM_BACKOFF) + [None])
        while True:
            data = json.dumps(payload).encode("utf-8")
            try:
                # one fixed host, no redirect to another: the key never leaves the provider (docs/security/14)
                with netsafe.open(self._url(), {self.HOST}, headers=self._headers(), data=data, method="POST",
                                  timeout=self.timeout, max_bytes=API_MAX_BYTES) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                err = {}
                try:
                    err = json.loads(e.read(64 * 1024).decode("utf-8"))
                    err = err.get("error") or {} if isinstance(err, dict) else {}
                except Exception:
                    err = {}
                msg = str(err.get("message") or "")
                if e.code == 429 and self._daily(err, msg):
                    raise self._fail(f"quota exhausted (HTTP 429): {msg[:200]}", QuotaExhausted)
                if e.code in (401, 403):
                    raise self._fail(f"key refused (HTTP {e.code}): {msg[:200]}", QuotaExhausted)
                if e.code == 400:
                    nxt = self._fallback(payload, msg, used, ctx)
                    if nxt is not None:       # the model does not take this optional knob: ask again without it
                        payload = nxt
                        continue
                backoff = next(backoffs)
                if e.code not in RETRY_CODES or backoff is None:
                    raise self._fail(f"HTTP {e.code}: {msg[:200]}")
                wait = self._wait(e, err)
                if e.code == 429 and wait is not None and wait > _nf.MAX_RETRY_AFTER:
                    raise self._fail(f"quota exhausted (HTTP 429, retry in {int(wait)} s): {msg[:160]}", QuotaExhausted)
                time.sleep(min(_nf.MAX_RETRY_AFTER, max(backoff, wait or 0)))
            except netsafe.NetRefused as e:
                raise self._fail(f"refused: {e}")
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                backoff = next(backoffs)
                if backoff is None:
                    raise self._fail(f"unreachable: {e}")
                time.sleep(backoff)
            except ValueError as e:          # the body was not JSON
                raise self._fail(f"answer is not JSON: {e}")


    @staticmethod
    def _retry_after(e):
        try:
            return float((e.headers or {}).get("Retry-After") or "")
        except (TypeError, ValueError):
            return None


class GroqLLM(_FreeTierLLM):
    """Groq's OpenAI-compatible chat completions, free plan."""
    NAME, HOST, ENV_MODEL, DEFAULT_MODEL = "Groq", GROQ_HOST, "FACEOFF_GROQ_MODEL", GROQ_DEFAULT_MODEL

    def _url(self):
        return GROQ_URL

    def _headers(self):
        return {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json", "User-Agent": _nf.UA}

    def _request(self, body):
        if _wants_search(body):
            raise FetchError("Groq: web_search is not supported with structured output")
        f = _fmt(body)
        ctx = {"system": body.get("instructions") or "", "schema": f.get("schema") if f.get("type") == "json_schema" else None,
               "json": f.get("type") in ("json_schema", "json_object"), "object_mode": False}
        p = {"model": self.model, "messages": [], "stream": False}
        if body.get("max_output_tokens"):
            p["max_completion_tokens"] = int(body["max_output_tokens"])
        effort = ((body.get("reasoning") or {}).get("effort") or "").lower()
        if effort and self.model.startswith("openai/gpt-oss"):
            p["reasoning_effort"] = {"minimal": "low", "none": "low"}.get(effort, effort)
        if ctx["schema"] is not None and self.model in GROQ_SCHEMA_MODELS:
            p["response_format"] = {"type": "json_schema", "json_schema": {
                "name": f.get("name") or "answer", "schema": ctx["schema"], "strict": bool(f.get("strict", True))}}
        elif ctx["json"]:
            self._object_mode(p, ctx)
        p["messages"] = self._messages(ctx, _input_text(body.get("input")))
        return p, ctx

    @staticmethod
    def _messages(ctx, user):
        system = ctx["system"]
        if ctx["object_mode"] and ctx["schema"] is not None:
            system += ("\n\nAnswer with one JSON object only, matching this JSON Schema exactly "
                       "(every listed property present, null where it does not apply):\n"
                       + json.dumps(ctx["schema"], separators=(",", ":")))
        elif ctx["object_mode"]:
            system += "\n\nAnswer with one JSON object only."
        ctx["user"] = user
        return ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]

    @staticmethod
    def _object_mode(p, ctx):
        ctx["object_mode"] = True
        p["response_format"] = {"type": "json_object"}

    def _fallback(self, payload, msg, used, ctx):
        low = msg.lower()
        if "json_validate_failed" in low or "failed to validate json" in low or "failed_generation" in low:
            return None                     # the model's own output broke the schema: a FetchError, not retried
        p = json.loads(json.dumps(payload))
        if "reasoning_effort" in low and "reasoning_effort" in p and "reasoning" not in used:
            used.add("reasoning")
            p.pop("reasoning_effort")
            return p
        if (("json_schema" in low or "response_format" in low) and "schema" not in used
                and (p.get("response_format") or {}).get("type") == "json_schema"):
            used.add("schema")              # this model has no json_schema mode: json_object + the schema in the prompt
            self._object_mode(p, ctx)
            p["messages"] = self._messages(ctx, ctx.get("user", ""))
            return p
        return None

    def _daily(self, err, msg):
        low = msg.lower()
        return "per day" in low or "(rpd)" in low or "(tpd)" in low

    def _wait(self, e, err):
        return self._retry_after(e)

    def _convert(self, resp, ctx):
        u = resp.get("usage") or {}
        kw = {"inp": u.get("prompt_tokens"), "out": u.get("completion_tokens"), "model": resp.get("model") or self.model}
        choices = resp.get("choices") or []
        if not choices:
            return _response(text="", status="failed", reason="no choice returned", **kw)
        c = choices[0]
        m = c.get("message") or {}
        if m.get("refusal"):
            return _response(refusal=str(m["refusal"]), **kw)
        why = c.get("finish_reason") or "stop"
        text = m.get("content") or ""
        if why == "content_filter":
            return _response(refusal="blocked by the provider (content_filter)", **kw)
        if why == "length":
            return _response(text=text, status="incomplete", reason="max_output_tokens", **kw)
        if why != "stop":
            return _response(text=text, status="failed", reason=str(why), **kw)
        if ctx.get("object_mode") and ctx.get("schema") is not None:
            try:
                bad = schema_problems(json.loads(text), ctx["schema"])
            except ValueError:
                bad = None                  # parse_response reports the non-JSON answer itself
            if bad:
                return _response(text=text, status="failed", reason="answer does not fit the schema: " + "; ".join(bad), **kw)
        return _response(text=text, **kw)
