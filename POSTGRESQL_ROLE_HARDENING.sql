-- REVIEW TEMPLATE ONLY: NOT EXECUTED OR POSTGRESQL-VALIDATED.
-- Run psql with ON_ERROR_STOP, as an authorized operator, against ONLY the existing
-- didm_automation_db after backup, full write freeze, catalog preflight and approval.
-- Requires PostgreSQL 18. No REASSIGN OWNED, globals dump or unrelated DB changes.
-- Remove BEGIN/ROLLBACK only through the operator-reviewed execution procedure.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
DO $$
BEGIN
  IF current_database() <> 'didm_automation_db' THEN
    RAISE EXCEPTION 'Wrong database';
  END IF;
  IF current_user = 'didm_automation_user' THEN
    RAISE EXCEPTION 'Use a separately authorized operator';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='didm_automation_user') THEN
    RAISE EXCEPTION 'Missing existing runtime role';
  END IF;
  IF EXISTS (SELECT FROM pg_namespace WHERE nspname NOT IN ('public','information_schema')
      AND nspname !~ '^pg_') THEN
    RAISE EXCEPTION 'Unexpected schemas: review and scope explicitly before proceeding';
  END IF;
  IF EXISTS (SELECT FROM pg_extension WHERE extname <> 'plpgsql') THEN
    RAISE EXCEPTION 'Extension ownership/privileges need explicit operator review';
  END IF;
  IF EXISTS (SELECT FROM pg_database WHERE datname <> 'didm_automation_db'
      AND datdba=(SELECT oid FROM pg_roles WHERE rolname='didm_automation_user')) THEN
    RAISE EXCEPTION 'Runtime owns another database; outside authorized scope';
  END IF;
  IF EXISTS (SELECT FROM pg_shdepend WHERE refclassid='pg_authid'::regclass
      AND refobjid=(SELECT oid FROM pg_roles WHERE rolname='didm_automation_user')
      AND dbid NOT IN (0,(SELECT oid FROM pg_database WHERE datname=current_database()))) THEN
    RAISE EXCEPTION 'Cross-database dependencies require operator review';
  END IF;
  IF EXISTS (SELECT FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
      WHERE n.nspname='public' AND t.typrelid=0 AND t.typtype NOT IN ('e','d')
      AND t.typelem=0) THEN
    RAISE EXCEPTION 'Unexpected standalone types require owner/grant review';
  END IF;
  IF EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public' AND c.relkind='c') THEN
    RAISE EXCEPTION 'Standalone composite types require explicit ownership review';
  END IF;
  IF EXISTS (SELECT FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles
      WHERE rolname='didm_automation_user')) THEN
    RAISE EXCEPTION 'Runtime memberships require review; do not inherit owner privileges';
  END IF;
  IF EXISTS (SELECT FROM pg_roles WHERE rolname='didm_automation_owner') THEN
    RAISE EXCEPTION 'Existing owner role requires separate identity/membership review';
  END IF;
END $$;
-- A database-specific NOLOGIN role is a cluster object; explicit operator approval required.
CREATE ROLE didm_automation_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOREPLICATION NOBYPASSRLS;
ALTER ROLE didm_automation_user NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOREPLICATION NOBYPASSRLS NOINHERIT;
-- Do not change connection limits or passwords here.
ALTER DATABASE didm_automation_db OWNER TO didm_automation_owner;
REVOKE ALL ON DATABASE didm_automation_db FROM PUBLIC;
REVOKE ALL ON DATABASE didm_automation_db FROM didm_automation_user;
GRANT CONNECT ON DATABASE didm_automation_db TO didm_automation_user;
ALTER SCHEMA public OWNER TO didm_automation_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM didm_automation_user;
GRANT USAGE ON SCHEMA public TO didm_automation_user;
DO $$
DECLARE r record;
BEGIN
  -- Tables first: owned sequences must retain the same owner as their parent.
  FOR r IN SELECT c.relname,c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
      AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_class'::regclass
                      AND d.objid=c.oid AND d.deptype='e') LOOP
    EXECUTE format('ALTER %s public.%I OWNER TO didm_automation_owner',
      CASE r.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW'
        WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'TABLE' END,r.relname);
  END LOOP;
  FOR r IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public' AND c.relkind='S'
      AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_class'::regclass
                      AND d.objid=c.oid AND d.deptype='e') LOOP
    EXECUTE format('ALTER SEQUENCE public.%I OWNER TO didm_automation_owner',r.relname);
  END LOOP;
  FOR r IN SELECT p.oid,p.proname,p.prokind,pg_get_function_identity_arguments(p.oid) AS args
      FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
      WHERE n.nspname='public' AND p.prokind IN ('f','p')
      AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_proc'::regclass
                      AND d.objid=p.oid AND d.deptype='e') LOOP
    EXECUTE format('ALTER %s public.%I(%s) OWNER TO didm_automation_owner',
      CASE r.prokind WHEN 'p' THEN 'PROCEDURE' ELSE 'FUNCTION' END,r.proname,r.args);
  END LOOP;
  FOR r IN SELECT t.typname,t.typtype FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
      WHERE n.nspname='public' AND t.typtype IN ('e','d')
      AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.classid='pg_type'::regclass
                      AND d.objid=t.oid AND d.deptype='e') LOOP
    EXECUTE format('ALTER %s public.%I OWNER TO didm_automation_owner',
      CASE r.typtype WHEN 'd' THEN 'DOMAIN' ELSE 'TYPE' END,r.typname);
  END LOOP;
END $$;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, didm_automation_user;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, didm_automation_user;
REVOKE ALL ON ALL ROUTINES IN SCHEMA public FROM PUBLIC, didm_automation_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO didm_automation_user;
-- Runtime reads the revision but must not be able to stamp migrations.
REVOKE INSERT, UPDATE, DELETE ON TABLE public.alembic_version FROM didm_automation_user;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO didm_automation_user;
-- Intentionally no blanket routine EXECUTE: operator must allowlist reviewed
-- application/trigger routines and review SECURITY DEFINER/search_path/RLS behavior.
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner IN SCHEMA public
  REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner IN SCHEMA public
  GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO didm_automation_user;
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner IN SCHEMA public
  REVOKE ALL ON SEQUENCES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner IN SCHEMA public
  GRANT USAGE,SELECT ON SEQUENCES TO didm_automation_user;
-- Routine PUBLIC defaults must be revoked globally for this OWNER role: a schema
-- revoke cannot undo the initial global default EXECUTE. Does not affect other owners.
ALTER DEFAULT PRIVILEGES FOR ROLE didm_automation_owner REVOKE EXECUTE ON ROUTINES FROM PUBLIC;
-- Pre-existing default ACLs from other creator roles require explicit catalog review.
-- Operator migration login and SET ROLE grants are intentionally NOT invented here.
-- Runtime must never receive membership (direct or indirect) in the owner role.
-- REVIEW/DRY-RUN DEFAULT: always roll back. An approved execution copy may COMMIT
-- only after routine allowlist, ACL inventory and checks in the companion plan.
ROLLBACK;
