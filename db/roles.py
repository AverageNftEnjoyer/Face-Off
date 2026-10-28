#!/usr/bin/env python3
"""
roles.py -- give a restricted database role its login, without the password
ever being printed (docs/security/03-supabase-storage.md, 06-open-database.md).

ROLES:
  reader  faceoff_build_reader (migration 0008): SELECT only. The Vercel build,
          ci.yml and validate.yml (Vercel DATABASE_URL, GitHub DATABASE_URL_READ).
  writer  faceoff_writer (migration 0010): reads and changes data, no CREATE /
          DROP / ALTER / TRUNCATE, the ledger only through its insert-only role.
          The refresh workflows (GitHub DATABASE_URL).
  The owner (neondb_owner) applies migrations only (GitHub DATABASE_URL_ADMIN on
  the migrate steps, and the local .env).

  python db/roles.py url ROLE --out .env.ROLE
      Sets a new random password on the role, turns its login on, and writes
      `DATABASE_URL=<its URL>` to the out file (gitignored: .env.*). The URL keeps
      the owner URL's host, database and options. Copy the value where ROLES says,
      then delete the file. Run again to rotate: the old password stops working
      at once, so update every place that holds it.
  python db/roles.py check ROLE --env .env.ROLE
      Connects with the URL from that file: it must be that role and read
      data_files; the reader must be refused an INSERT, the writer an INSERT
      into the ledger and a CREATE TABLE (everything rolled back). Exit 0 only
      when all hold.
  python db/roles.py off ROLE
      Turns the role's login off (the password stays unusable).

Runs as the owner (DATABASE_URL / .env). Nothing secret is printed or logged;
errors go through pgconn.redact().
"""
import argparse
import os
import secrets
import sys
from urllib.parse import quote, urlsplit, urlunsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402  (puts every code folder on sys.path)
import pgconn  # noqa: E402

ROLES = {"reader": ("faceoff_build_reader", "0008"), "writer": ("faceoff_writer", "0010")}


def role_url(owner_url, role, password):
    """The owner's URL with the role's name and password."""
    u = urlsplit(owner_url)
    host = u.hostname + (f":{u.port}" if u.port else "")
    return urlunsplit((u.scheme, f"{role}:{quote(password, safe='')}@{host}", u.path, u.query, ""))


def _set(role, migration, login, password=None):
    conn = pgconn.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
            if not cur.fetchone():
                raise pgconn.DBError(f"role {role} does not exist: apply migration {migration} first "
                                     "(python db/migrate.py)")
            if login:
                # token_urlsafe is [A-Za-z0-9_-] only, so it is safe inside the quotes
                cur.execute(f"ALTER ROLE {role} LOGIN PASSWORD '{password}'")
            else:
                cur.execute(f"ALTER ROLE {role} NOLOGIN")
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise pgconn.as_db_error(e) from None
    finally:
        conn.close()


def _refused(conn, sql):
    """True when sql fails with a permission error (rolled back either way); raises on any other error."""
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.rollback()
        return False
    except Exception as e:
        conn.rollback()
        msg = str(e)
        if "permission denied" in msg or "must be owner" in msg:
            return True
        raise pgconn.DBError(f"unexpected error: {pgconn.redact(msg)}") from None


def check(kind, env_file):
    """(ok, message): the URL in env_file is the role, reads, and is refused what it must be."""
    role = ROLES[kind][0]
    url = ""
    with open(env_file, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("DATABASE_URL="):
                url = line.split("=", 1)[1].strip()
    if not url:
        return False, f"no DATABASE_URL line in {env_file}"
    os.environ["DATABASE_URL"] = url
    conn = pgconn.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_user, count(*) FROM data_files")
            user, n = cur.fetchone()
        conn.rollback()
        if user != role:
            return False, f"the URL logs in as {user}, not {role}"
        if kind == "reader":
            must_refuse = [("INSERT into data_files", "INSERT INTO data_files (path) VALUES ('__check__')")]
        else:
            must_refuse = [("INSERT into the ledger directly", "INSERT INTO prediction_ledger DEFAULT VALUES"),
                           ("CREATE TABLE", "CREATE TABLE __check__ (a int)"),
                           ("DROP TABLE", "DROP TABLE series"),
                           ("disabling the ledger's triggers", "ALTER TABLE prediction_ledger DISABLE TRIGGER ALL")]
        for label, sql in must_refuse:
            if not _refused(conn, sql):
                return False, f"{user} was allowed {label}"
        refused = ", ".join(label for label, _ in must_refuse)
        return True, f"{user}: reads data_files ({n} files); refused: {refused}"
    finally:
        conn.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("url", help="new password + login for a role; its URL to a file")
    p.add_argument("role", choices=sorted(ROLES))
    p.add_argument("--out", required=True, help="file to write (must be gitignored, e.g. .env.reader)")
    c = sub.add_parser("check", help="prove a role's URL can do only what it should")
    c.add_argument("role", choices=sorted(ROLES))
    c.add_argument("--env", required=True, help="the file `url` wrote")
    o = sub.add_parser("off", help="turn a role's login off")
    o.add_argument("role", choices=sorted(ROLES))
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in ("reader-url", "reader-check", "reader-off"):   # the first names (0008's comment)
        argv = [argv[0].split("-")[1], "reader"] + argv[1:]
    a = ap.parse_args(argv)
    role, migration = ROLES[a.role]
    try:
        if a.cmd == "check":
            ok, msg = check(a.role, a.env)
            print(("OK  " if ok else "FAIL  ") + msg)
            return 0 if ok else 1
        if a.cmd == "off":
            _set(role, migration, False)
            print(f"{role}: login off")
            return 0
        if not os.path.basename(a.out).startswith(".env"):
            print("--out must be a .env* file (gitignored), so the URL cannot be committed")
            return 2
        password = secrets.token_urlsafe(32)
        _set(role, migration, True, password)
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(f"DATABASE_URL={role_url(pgconn.database_url(), role, password)}\n")
        print(f"{role}: new password set, login on; URL written to {a.out} (not shown). "
              "Copy it where `python db/roles.py --help` says, then delete the file.")
        return 0
    except pgconn.DBError as e:
        print(f"roles: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
