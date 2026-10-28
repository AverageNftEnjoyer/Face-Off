-- 0009: take back what Neon's Data API was given (docs/security/06-open-database.md).
-- Enabling the Data API (PostgREST) on this project granted its role `authenticated` SELECT,
-- INSERT, UPDATE and DELETE on every table, USAGE on the schema, and the same on every future
-- table, sequence and function through default privileges; no table has Row-Level Security. No
-- code uses the Data API. It was dormant (no token provider configured), but one setting away from
-- giving whoever could get a token full read and write. The Data API itself is turned off in the
-- Neon console; this migration removes the grants it left, so re-enabling it later gives nothing
-- until grants are made on purpose (SELECT on chosen views, with RLS).
--
-- Guarded: roles are cluster-wide, and a test's scratch schema or another project may not have
-- them. The default privileges revoked are the migrating role's (the owner's) in this schema.
DO $$
DECLARE
    r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['authenticated', 'anonymous'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM %I', current_schema(), r);
            EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA %I FROM %I', current_schema(), r);
            EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA %I FROM %I', current_schema(), r);
            EXECUTE format('REVOKE USAGE ON SCHEMA %I FROM %I', current_schema(), r);
            EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I REVOKE ALL ON TABLES FROM %I',
                           current_user, current_schema(), r);
            EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I REVOKE ALL ON SEQUENCES FROM %I',
                           current_user, current_schema(), r);
            EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA %I REVOKE ALL ON FUNCTIONS FROM %I',
                           current_user, current_schema(), r);
        END IF;
    END LOOP;
END $$;
