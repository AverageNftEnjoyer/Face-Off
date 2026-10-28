-- 0010: a writer login for the refresh workflows (docs/security/06-open-database.md).
-- Every workflow held the owner's URL: it can drop tables, disable the ledger's triggers (and so
-- rewrite the published track record), create roles and bypass RLS. faceoff_writer can read and
-- change data, and nothing else:
--   * SELECT, INSERT, UPDATE, DELETE on every table of this schema, now and later (default
--     privileges of the migrating role), except prediction_ledger and schema_migrations;
--   * prediction_ledger only through faceoff_ledger_writer (migration 0002: SELECT, INSERT), which
--     ledger_store switches to with SET LOCAL ROLE; the triggers refuse UPDATE / DELETE / TRUNCATE
--     for every role, and only the owner could disable them;
--   * schema_migrations: SELECT (migrate.migrate reads it; a pending migration stops with a clear
--     error, because the writer has no CREATE: the migrate step runs as the owner);
--   * sequences: USAGE, SELECT (serial ids);
--   * no CREATE, no DROP, no ALTER, no TRUNCATE, no role management. Temp tables (pgsync's COPY
--     staging) come from the database's default TEMP privilege.
-- Created without login and without a password; `python db/roles.py url writer --out .env.writer`
-- gives it one. The owner is made a member (as 0002 does for the ledger writer) so a check can
-- SET ROLE to it. Roles are cluster-wide, so a second schema reuses it; grants are per schema.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'faceoff_writer') THEN
        CREATE ROLE faceoff_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    EXECUTE format('GRANT faceoff_writer TO %I', current_user);
    EXECUTE 'GRANT faceoff_ledger_writer TO faceoff_writer';
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO faceoff_writer', current_schema());
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA %I TO faceoff_writer',
                   current_schema());
    EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA %I TO faceoff_writer', current_schema());
    EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES '
                   'TO faceoff_writer', current_schema());
    EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I GRANT USAGE, SELECT ON SEQUENCES TO faceoff_writer',
                   current_schema());
END $$;
REVOKE INSERT, UPDATE, DELETE ON prediction_ledger, schema_migrations FROM faceoff_writer;
