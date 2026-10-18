#!/usr/bin/env python3
"""
pgconn.py -- the one way into Postgres (Neon): connect(), DBUnavailable, redact().

The URL comes from the environment variable DATABASE_URL, else from a
`DATABASE_URL=` line in the repo-root .env (quotes stripped). Empty = unset.
FACEOFF_PG_SCHEMA (default `public`) picks the schema: it becomes the whole
search_path, and a non-public schema is created when missing (tests use a
throwaway `t_<random>` schema and drop it with drop_schema()).

Every failure to get a working connection (unset URL, driver missing, network,
auth, an SQL error while setting up) raises DBUnavailable; other database
errors are DBError. Neither ever carries the URL or the password: messages go
through redact().

psycopg (3) is imported here and only here, lazily, so every db/ module
imports fine without the driver; callers then get DBUnavailable and fall
back to the JSON files.
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)

ENV_FILE = os.path.join(paths.ROOT, ".env")
DEFAULT_SCHEMA = "public"
_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_PROTECTED = {"public", "information_schema"}


class DBError(Exception):
    """A database operation failed (message already redacted)."""


class DBUnavailable(DBError):
    """No usable database: unset URL, driver missing, network, auth, setup SQL."""


def _env_file_url(path=None):
    path = path or ENV_FILE
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return ""
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        if not sep or key.strip() != "DATABASE_URL":
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        return value.strip()
    return ""


def database_url():
    """The configured URL ('' when unset). Never print or log it."""
    return (os.environ.get("DATABASE_URL") or "").strip() or _env_file_url()


def configured():
    """True when a DATABASE_URL is set (environment or .env)."""
    return bool(database_url())


def schema_name():
    """The schema FACEOFF_PG_SCHEMA selects (default public)."""
    return (os.environ.get("FACEOFF_PG_SCHEMA") or "").strip() or DEFAULT_SCHEMA


MIN_BARE_SECRET = 6   # a configured password shorter than this is masked only in URL / keyword form
_URL_USERINFO_RE = re.compile(r"([a-z][a-z0-9+.-]*://)[^/\s?#]*@", re.I)
_KEYWORD_RE = re.compile(r"(password\s*[=:]\s*)('[^']*'|\"[^\"]*\"|\S+)", re.I)


def redact(text):
    """`text` with database credentials masked: the configured URL as a whole,
    the userinfo of any URL (scheme://user:password@ -> scheme://***@), any
    password=... / password: ... value, and the configured password wherever
    it appears bare (raw and percent-decoded) when it is at least
    MIN_BARE_SECRET characters long. A shorter password is masked only in
    those URL / keyword forms, so ordinary words that happen to contain it
    stay readable."""
    text = str(text)
    url = database_url()
    if url:
        text = text.replace(url, "<DATABASE_URL>")
    text = _URL_USERINFO_RE.sub(r"\1***@", text)
    text = _KEYWORD_RE.sub(r"\1***", text)
    if url:
        from urllib.parse import unquote
        m = re.match(r"^[a-z][a-z0-9+.-]*://[^/\s?#]*?:([^/\s?#]*)@", url, re.I)
        if m:
            for secret in {m.group(1), unquote(m.group(1))}:
                if len(secret) >= MIN_BARE_SECRET:
                    text = text.replace(secret, "***")
    return text


def _driver():
    try:
        import psycopg
    except ImportError:
        raise DBUnavailable("psycopg is not installed (pip install -r requirements.txt)") from None
    return psycopg


def as_db_error(exc):
    """Map any exception to a DBError (DBUnavailable for connection-level
    failures), with the message redacted. DBErrors pass through."""
    if isinstance(exc, DBError):
        return exc
    psycopg = sys.modules.get("psycopg")
    kind = type(exc).__name__
    msg = redact(f"{kind}: {exc}".strip())
    if psycopg is not None and isinstance(exc, (psycopg.OperationalError, psycopg.InterfaceError)):
        return DBUnavailable(msg)
    return DBError(msg)


def _check_schema(name):
    if not _SCHEMA_RE.match(name):
        raise DBError(f"bad schema name {name!r} (lowercase letters, digits, _)")
    return name


def _pooled(url):
    """True for a Neon pooler URL (host label ending in -pooler)."""
    from urllib.parse import urlsplit
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return False
    return host.split(".", 1)[0].endswith("-pooler")


def _unpooled(url):
    """The same URL on the endpoint's direct (unpooled) host."""
    from urllib.parse import urlsplit, urlunsplit
    u = urlsplit(url)
    host = u.hostname or ""
    first, dot, rest = host.partition(".")
    direct = first[:-len("-pooler")] + dot + rest
    netloc = u.netloc
    at = netloc.rfind("@") + 1
    netloc = netloc[:at] + netloc[at:].replace(host, direct, 1)
    return urlunsplit((u.scheme, netloc, u.path, u.query, u.fragment))


def connect(timeout=15, schema=None, retry_wait=3.0):
    """A psycopg.Connection (autocommit off) with search_path = the schema.

    One retry after `retry_wait` seconds (a Neon compute waking up). A
    non-public schema is created when missing. Raises DBUnavailable.

    Neon's pooler (PgBouncer, transaction mode) neither tracks a session
    `SET search_path` (it leaks to other clients on the same backend) nor
    accepts it as a startup option, so a non-public schema connects to the
    endpoint's direct host instead; on the pooler the public schema is only
    checked, never SET."""
    url = database_url()
    if not url:
        raise DBUnavailable("DATABASE_URL is not set")
    psycopg = _driver()
    schema = _check_schema(schema or schema_name())
    pooled = _pooled(url)
    if pooled and schema != DEFAULT_SCHEMA:
        url, pooled = _unpooled(url), False
    last = None
    for attempt in range(2):
        try:
            conn = psycopg.connect(url, connect_timeout=max(1, int(timeout)), autocommit=False,
                                   application_name="faceoff")
            break
        except Exception as e:  # psycopg.Error, or a malformed URL
            last = e
            if attempt == 0 and retry_wait:
                time.sleep(retry_wait)
    else:
        raise DBUnavailable("cannot connect: " + redact(f"{type(last).__name__}: {last}"))
    try:
        from psycopg import sql
        with conn.cursor() as cur:
            if schema != DEFAULT_SCHEMA:
                cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
            if not pooled:
                cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            cur.execute("SELECT current_schema()")
            current = cur.fetchone()[0]
        conn.commit()
        if current != schema:
            raise DBError(f"current schema is {current!r}, expected {schema!r}")
    except Exception as e:
        try:
            conn.close()
        except Exception:
            pass
        raise DBUnavailable("connection setup failed: " + redact(f"{type(e).__name__}: {e}")) from None
    return conn


def drop_schema(name, conn=None):
    """DROP SCHEMA name CASCADE (tests' scratch schemas). Refuses public."""
    name = _check_schema(name)
    if name in _PROTECTED or name.startswith("pg_"):
        raise DBError(f"refusing to drop schema {name!r}")
    own = conn is None
    if own:
        conn = connect(schema=DEFAULT_SCHEMA)
    try:
        from psycopg import sql
        with conn.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))
        conn.commit()
    except Exception as e:
        raise as_db_error(e) from None
    finally:
        if own:
            conn.close()
