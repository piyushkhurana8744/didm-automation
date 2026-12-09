"""Phase 3A single-attempt, catalog-only verification. No application startup/import.

Default is OFFLINE. --execute requires --confirm-target and credentials ONLY from
DIDM_VERIFY_HOST/DIDM_VERIFY_PASSWORD or --interactive secret prompts. DATABASE_URL
and repository dotenv are never read. Output contains no DSN/password/raw records.
"""
import argparse
import getpass
import importlib.metadata
import ipaddress
import json
import os
import platform
import ssl
import sys
import warnings
import time
from pathlib import Path

import psycopg
import certifi
from psycopg import pq
from sqlalchemy import URL, create_engine, text
from sqlalchemy.pool import NullPool

from app.db_runtime import DatabaseConfigurationError, category, connection_policy

DB = "didm_automation_db"
ROLE = "didm_automation_user"
HEAD = "0015_outbound_history"
LIMIT = 2000

CATALOGS = {
    "database": """SELECT d.datname, pg_get_userbyid(d.datdba) AS owner,
        has_database_privilege(current_user,d.oid,'CREATE') AS can_create_schema,
        has_database_privilege(current_user,d.oid,'TEMP') AS can_create_temp,
        pg_has_role(current_user,d.datdba,'USAGE') AS effective_owner
        FROM pg_database d WHERE d.datname=current_database()""",
    "role": """SELECT rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,
        rolcanlogin,rolreplication,rolbypassrls,rolconnlimit
        FROM pg_roles WHERE rolname=current_user""",
    "memberships": """SELECT rolname,
        pg_has_role(current_user,oid,'USAGE') AS inherited,
        pg_has_role(current_user,oid,'SET') AS can_set_role
        FROM pg_roles WHERE rolname<>current_user AND pg_has_role(current_user,oid,'MEMBER')
        ORDER BY rolname""",
    "schemas": """SELECT n.nspname,pg_get_userbyid(n.nspowner) AS owner,
        has_schema_privilege(current_user,n.oid,'USAGE') AS can_use,
        has_schema_privilege(current_user,n.oid,'CREATE') AS can_create,
        pg_has_role(current_user,n.nspowner,'USAGE') AS effective_owner
        FROM pg_namespace n WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema'
        ORDER BY n.nspname""",
    "tables": """SELECT n.nspname,c.relname,c.relkind,pg_get_userbyid(c.relowner) AS owner,
        c.relrowsecurity,c.relforcerowsecurity,
        pg_has_role(current_user,c.relowner,'USAGE') AS effective_owner,
        has_table_privilege(current_user,c.oid,'SELECT') AS can_select,
        has_table_privilege(current_user,c.oid,'INSERT') AS can_insert,
        has_table_privilege(current_user,c.oid,'UPDATE') AS can_update,
        has_table_privilege(current_user,c.oid,'DELETE') AS can_delete,
        has_table_privilege(current_user,c.oid,'TRUNCATE') AS can_truncate,
        has_table_privilege(current_user,c.oid,'TRIGGER') AS can_trigger,
        has_table_privilege(current_user,c.oid,'REFERENCES') AS can_reference
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE c.relkind IN ('r','p','v','m','f') AND n.nspname !~ '^pg_'
        AND n.nspname<>'information_schema' ORDER BY n.nspname,c.relname""",
    "columns": """SELECT n.nspname,c.relname,a.attname,a.attnum,
        format_type(a.atttypid,a.atttypmod) AS data_type,a.attnotnull,a.atthasdef,
        a.attidentity,a.attgenerated FROM pg_attribute a
        JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE a.attnum>0 AND NOT a.attisdropped AND c.relkind IN ('r','p','v','m','f')
        AND n.nspname !~ '^pg_' AND n.nspname<>'information_schema' ORDER BY 1,2,4""",
    "constraints": """SELECT n.nspname,c.relname,k.conname,k.contype,k.convalidated,
        k.condeferrable,k.condeferred,k.conkey,k.confkey
        FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' ORDER BY 1,2,3""",
    "extensions": "SELECT extname,extversion,pg_get_userbyid(extowner) AS owner FROM pg_extension ORDER BY extname",
    "sequences": """SELECT n.nspname,c.relname,pg_get_userbyid(c.relowner) AS owner,
        has_sequence_privilege(current_user,c.oid,'USAGE') AS can_use,
        has_sequence_privilege(current_user,c.oid,'SELECT') AS can_select,
        has_sequence_privilege(current_user,c.oid,'UPDATE') AS can_set_value
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE c.relkind='S' AND n.nspname !~ '^pg_' ORDER BY 1,2""",
    "routines": """SELECT n.nspname,p.proname,p.prokind,
        pg_get_function_identity_arguments(p.oid) AS identity_arguments,
        pg_get_userbyid(p.proowner) AS owner,p.prosecdef,
        has_function_privilege(current_user,p.oid,'EXECUTE') AS can_execute
        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' ORDER BY 1,2,4""",
    "triggers": """SELECT n.nspname,c.relname,t.tgname,t.tgenabled,
        p.proname AS function_name,p.prosecdef
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_proc p ON p.oid=t.tgfoid
        WHERE NOT t.tgisinternal AND n.nspname !~ '^pg_' ORDER BY 1,2,3""",
    "default_grants": """SELECT pg_get_userbyid(d.defaclrole) AS creator,
        COALESCE(n.nspname,'GLOBAL') AS scope,d.defaclobjtype,d.defaclacl::text AS grants
        FROM pg_default_acl d LEFT JOIN pg_namespace n ON n.oid=d.defaclnamespace ORDER BY 1,2,3""",
    "other_database_connect": """SELECT d.datname,d.datallowconn,
        has_database_privilege(current_user,d.oid,'CONNECT') AS effective_connect,
        EXISTS (SELECT FROM aclexplode(COALESCE(d.datacl,acldefault('d',d.datdba))) a
                WHERE a.grantee=0 AND a.privilege_type='CONNECT') AS public_connect
        FROM pg_database d WHERE d.datname<>current_database() ORDER BY d.datname""",
    "planned_owner": """SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,rolbypassrls
        FROM pg_roles WHERE rolname='didm_automation_owner'""",
    "types": """SELECT n.nspname,t.typname,t.typtype,pg_get_userbyid(t.typowner) AS owner,
        t.typrelid FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND t.typelem=0
        ORDER BY 1,2""",
    "policies": """SELECT schemaname,tablename,policyname,permissive,roles,cmd
        FROM pg_policies ORDER BY schemaname,tablename,policyname""",
    "sequence_dependencies": """SELECT n.nspname,s.relname AS sequence_name,
        tn.nspname AS table_schema,t.relname AS table_name,d.refobjsubid AS column_number,d.deptype
        FROM pg_class s JOIN pg_namespace n ON n.oid=s.relnamespace
        JOIN pg_depend d ON d.classid='pg_class'::regclass AND d.objid=s.oid AND d.deptype IN ('a','i')
        JOIN pg_class t ON t.oid=d.refobjid JOIN pg_namespace tn ON tn.oid=t.relnamespace
        WHERE s.relkind='S' AND n.nspname !~ '^pg_' ORDER BY 1,2""",
    "role_dependencies": """SELECT COALESCE(d.datname,'shared') AS database_scope,s.deptype,count(*) AS dependency_count
        FROM pg_shdepend s LEFT JOIN pg_database d ON d.oid=s.dbid
        WHERE s.refclassid='pg_authid'::regclass AND s.refobjid=(SELECT oid FROM pg_roles WHERE rolname=current_user)
        GROUP BY 1,2 ORDER BY 1,2""",
    "capacity": """SELECT current_setting('max_connections')::integer AS max_connections,
        current_setting('superuser_reserved_connections')::integer AS superuser_reserved,
        current_setting('reserved_connections')::integer AS reserved,
        (SELECT count(*) FROM pg_stat_activity) AS observed_activity_processes,
        (SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend') AS observed_client_connections,
        (SELECT count(*) FROM pg_stat_activity WHERE usename=current_user
            AND backend_type='client backend') AS observed_role_client_connections""",
}


def offline_evidence():
    paths = ssl.get_default_verify_paths()
    return {"classification": "PASS — OFFLINE ONLY", "python": platform.python_version(),
            "sqlalchemy": importlib.metadata.version("SQLAlchemy"), "psycopg": psycopg.__version__,
            "libpq": pq.version(), "libpq_implementation": pq.__impl__,
            "openssl_python": ssl.OPENSSL_VERSION,
            "python_default_ca_file_available": bool(paths.cafile and Path(paths.cafile).is_file()),
            "python_default_ca_directory_available": bool(paths.capath and Path(paths.capath).is_dir()),
            "ca_limitation": "Python trust discovery does not prove bundled libpq/OpenSSL trust availability.",
            "runtime": "NOT EXECUTED", "content_scan": "NOT EXECUTED"}


def prepare(host, password, ca=None):
    if any(key.startswith("PG") for key in os.environ):
        raise DatabaseConfigurationError("Unexpected PG* environment variables; remove them before verification.")
    if any(os.getenv(k) for k in ("SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF")):
        raise DatabaseConfigurationError("Unexpected implicit OpenSSL trust overrides.")
    ip = ipaddress.IPv4Address(host)
    if not ip.is_global:
        raise DatabaseConfigurationError("Operator must confirm a public IPv4 endpoint.")
    allowed_ca = {ca} if ca else {"system", "certifi", certifi.where()}
    if os.getenv("DB_SSL_ROOT_CERT") and os.getenv("DB_SSL_ROOT_CERT") not in allowed_ca:
        raise DatabaseConfigurationError("Conflicting CA configuration; use only the operator-approved bundle.")
    if not password:
        raise DatabaseConfigurationError("Securely supplied password is required.")
    # Explicit fields, no DATABASE_URL fallback; target restrictions stricter than transitional Neon policy.
    url = URL.create("postgresql+psycopg", username=ROLE, password=password,
                     host=str(ip), port=5432, database=DB,
                     query={"sslmode": "verify-full", "channel_binding": "require", "gssencmode": "disable",
                            "sslrootcert": ca or "system"})
    parsed, options = connection_policy(url, env="production")
    # Verification-only bound; production PoolConfig retains its five-second default.
    options["connect_timeout"] = "10"
    options["application_name"] = "didm-phase3a-readonly-verification"
    # Fixed startup options enforce limits even during SQLAlchemy dialect initialization.
    options["options"] = ("-c default_transaction_read_only=on -c statement_timeout=5000 "
                          "-c lock_timeout=1000 -c idle_in_transaction_session_timeout=10000 "
                          "-c transaction_timeout=60000 -c work_mem=4MB -c search_path=pg_catalog")
    options["require_auth"] = "scram-sha-256"
    from psycopg.conninfo import conninfo_to_dict
    conninfo_to_dict("", **options)
    return parsed, options


def inspect_connection(connection, raw, host, *, clock=time.monotonic, total_seconds=60):
    deadline = clock() + total_seconds
    def query(sql):
        if clock() >= deadline:
            raise TimeoutError("Verification deadline reached")
        # Only fixed SELECT catalog/read-only statements below, with bounded output size.
        rows = connection.execute(text(sql)).mappings().fetchmany(LIMIT + 1)
        if len(rows) > LIMIT:
            raise RuntimeError("Catalog result limit exceeded; incomplete evidence refused")
        return [dict(row) for row in rows]
    started = clock()
    identity = query("""SELECT current_database() AS database,current_user AS role,
        current_setting('server_version_num')::integer AS server_version_num,
        current_setting('server_version') AS server_version,
        current_setting('transaction_read_only') AS transaction_read_only,
        current_setting('transaction_isolation') AS transaction_isolation,
        inet_server_addr()::text AS server_address,inet_server_port() AS server_port""")[0]
    if (identity["database"] != DB or identity["role"] != ROLE or identity["server_version_num"] // 10000 != 18
            or identity["transaction_read_only"] != "on" or identity["transaction_isolation"] != "repeatable read"):
        raise RuntimeError("Database identity/read-only compatibility check failed")
    identity_latency = (clock() - started) * 1000
    tls = query("SELECT ssl,version,cipher,bits FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
    if not raw.pgconn.ssl_in_use or not tls or not tls[0]["ssl"]:
        raise RuntimeError("Verified direct TLS evidence required")
    # pg_stat_ssl describes the server leg; client ssl_in_use independently confirms its own leg.
    evidence = {"classification": "PASS — ACTUAL RUNTIME EVIDENCE", "identity": identity,
                "operator_confirmed_endpoint": {"ipv4": host, "port": 5432},
                "tls": {**tls[0], "client_ssl_in_use": True,
                        "verification_mode": "verify-full", "channel_binding_required_connection_succeeded": True},
                "identity_query_latency_ms": round(identity_latency, 3), "catalogs": {}}
    exists = query("SELECT to_regclass('public.alembic_version') IS NOT NULL AS present")[0]["present"]
    evidence["alembic_revision"] = query('SELECT version_num FROM public.alembic_version LIMIT 2') if exists else []
    evidence["expected_revision_matches"] = evidence["alembic_revision"] == [{"version_num": HEAD}]
    for name, sql in CATALOGS.items():
        evidence["catalogs"][name] = query(sql + f" LIMIT {LIMIT + 1}")
    database = evidence["catalogs"]["database"][0]
    role = evidence["catalogs"]["role"][0]
    evidence["security_gaps"] = {
        "runtime_database_owner": database["effective_owner"],
        "runtime_can_create_schema": database["can_create_schema"],
        "runtime_owns_application_objects": any(r["effective_owner"] for r in evidence["catalogs"]["tables"]),
        "role_limit_matches_15": role["rolconnlimit"] == 15,
        "server_limit_matches_100": evidence["catalogs"]["capacity"][0]["max_connections"] == 100,
        "unrelated_database_connect": any(r["effective_connect"] for r in evidence["catalogs"]["other_database_connect"]),
    }
    observed = "PASS — ACTUAL RUNTIME EVIDENCE"
    evidence["checks"] = {"identity": observed, "verified_tls_required_channel_binding": observed,
        "read_only_transaction": observed, "catalog_inspection": observed,
        "alembic_head": observed if evidence["expected_revision_matches"] else "FAILED",
        "role_limit": observed if role["rolconnlimit"] == 15 else "FAILED",
        "server_limit": observed if evidence["security_gaps"]["server_limit_matches_100"] else "FAILED",
        "restricted_runtime_flags": "FAILED" if any(role[k] for k in
            ("rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication", "rolbypassrls")) else observed,
        "runtime_ownership_removed": "FAILED" if (database["effective_owner"] or
            evidence["security_gaps"]["runtime_owns_application_objects"]) else observed,
        "runtime_schema_creation_denied": "FAILED" if (database["can_create_schema"] or
            any(row["can_create"] for row in evidence["catalogs"]["schemas"])) else observed,
        "owner_role_assumption_denied": "FAILED" if any(r["rolname"] == "didm_automation_owner"
            and r["can_set_role"] for r in evidence["catalogs"]["memberships"]) else observed,
        "cross_database_connect_denied": "FAILED" if evidence["security_gaps"]["unrelated_database_connect"] else observed,
        "backup_retention": "NOT EXECUTED", "content_scan": "NOT EXECUTED",
        "source_target_parity": "NOT EXECUTED", "architecture_capacity": "BLOCKED"}
    return evidence


def verify(host, password, ca=None):
    parsed, options = prepare(host, password, ca)
    attempts, raw_holder, connection_ms = 0, [], []
    def creator():
        nonlocal attempts
        attempts += 1
        if attempts > 1:
            raise RuntimeError("Second connection attempt prohibited")
        started = time.monotonic()
        raw = psycopg.connect(host=parsed.host, port=5432, user=ROLE, password=parsed.password,
                              dbname=DB, **options)
        raw_holder.append(raw)
        raw.read_only = True
        raw.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        connection_ms.append(round((time.monotonic() - started) * 1000, 3))
        return raw
    engine = create_engine("postgresql+psycopg://", creator=creator, poolclass=NullPool,
                           hide_parameters=True, pool_pre_ping=False)
    result = None
    try:
        with engine.connect() as connection:
            with connection.begin():
                result = inspect_connection(connection, raw_holder[0], host)
                result["tls"]["trust_configuration"] = ("certifi public CA bundle" if options["sslrootcert"] == certifi.where()
                    else "system" if options["sslrootcert"] == "system"
                    else "operator-approved explicit CA bundle")
                result["connection_establishment_latency_ms"] = connection_ms[0]
                result["connection_attempts"] = attempts
    finally:
        try:
            engine.dispose()
        finally:
            # Also close a connection if setup failed before SQLAlchemy adopted it.
            for raw in raw_holder:
                raw.close()
    result["cleanup"] = {"engine_disposed": True, "all_client_connections_closed": all(raw.closed for raw in raw_holder)}
    result["checks"]["connection_cleanup"] = ("PASS — ACTUAL RUNTIME EVIDENCE"
        if result["cleanup"]["all_client_connections_closed"] else "FAILED")
    return result


def main(argv=None):
    os.environ["DIDM_LOAD_DOTENV"] = "false"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-target", action="store_true")
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.output and (args.output.exists() or args.output.is_symlink() or not args.output.parent.is_dir()):
        print('{"classification":"FAILED","reason":"Choose a new evidence path in an existing private directory; no connection attempted."}')
        return 1
    evidence = {"offline": offline_evidence()}
    code = 0
    if args.execute:
        try:
            if not args.confirm_target:
                raise DatabaseConfigurationError("Operator target confirmation required.")
            host = os.getenv("DIDM_VERIFY_HOST", "")
            password = os.getenv("DIDM_VERIFY_PASSWORD", "")
            if args.interactive and (not host or not password):
                if not sys.stdin.isatty():
                    raise DatabaseConfigurationError("Secret prompts require an interactive terminal.")
                host = host or input("Operator-confirmed public IPv4: ").strip()
                with warnings.catch_warnings():
                    warnings.simplefilter("error", getpass.GetPassWarning)
                    password = password or getpass.getpass("DIDM runtime password (not echoed): ")
            if not host or not password:
                evidence["runtime"] = {"classification": "BLOCKED", "reason": "Operator-confirmed endpoint and secure credentials unavailable."}
                code = 2
            else:
                evidence["runtime"] = verify(host, password, os.getenv("DIDM_VERIFY_CA_BUNDLE"))
                if "FAILED" in evidence["runtime"]["checks"].values():
                    code = 1
        except Exception as exc:
            # Never render arbitrary exception messages, DSNs, SQL parameters or tracebacks.
            evidence["runtime"] = {"classification": "FAILED", "category": category(exc),
                                    "error_type": type(exc).__name__, "retry": "NOT EXECUTED"}
            code = 1
    else:
        evidence["runtime"] = {"classification": "NOT EXECUTED", "reason": "Offline mode; no database connection attempted."}
    encoded = json.dumps(evidence, indent=2, default=str)
    if args.output:
        try:
            fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w") as file:
                file.write(encoded + "\n")
        except OSError:
            print('{"classification":"FAILED","reason":"Evidence file not created; existing files are never replaced."}')
            return 1
    else:
        print(encoded)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
