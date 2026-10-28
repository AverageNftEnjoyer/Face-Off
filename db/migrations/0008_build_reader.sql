-- 0008: a read-only login for the Vercel site build (docs/security/03-supabase-storage.md).
-- The build only reads (datasync pull --build, the context store, the ledger), yet it held the
-- owner's DATABASE_URL, which can rewrite every table, and with it every data file the site
-- publishes. faceoff_build_reader can SELECT and nothing else, on every table of this schema now
-- and on every table a later migration creates (default privileges of the migrating role).
--
-- Created without login and without a password: nothing secret is in git. The owner gives it a
-- login once with `python db/roles.py reader-url --out .env.reader`, which sets a random password
-- and writes the URL to a gitignored file for Vercel's DATABASE_URL. Roles are cluster-wide, so a
-- second schema (a test's scratch schema) reuses it; the grants are per schema.
--
-- A reader cannot apply migrations: a build that finds one pending stops with a clear error
-- (migrate.migrate) and the site keeps its last deployment until the daily refresh's pgsync,
-- which runs as the owner, applies it and redeploys.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'faceoff_build_reader') THEN
        CREATE ROLE faceoff_build_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO faceoff_build_reader', current_schema());
    EXECUTE format('GRANT SELECT ON ALL TABLES IN SCHEMA %I TO faceoff_build_reader', current_schema());
    EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I GRANT SELECT ON TABLES TO faceoff_build_reader',
                   current_schema());
END $$;
