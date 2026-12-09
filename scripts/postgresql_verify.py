"""Explicit read-only manifest collection and offline comparison. Never invoked by startup.

Collection requires --allow-existing-readonly, DATABASE_URL and a shared
DIDM_VERIFY_HMAC_KEY (>=32 characters) to avoid publishing guessable secret hashes.
It creates no databases/objects. Run only during an approved frozen-source window.
"""
import argparse
import hashlib
import hmac
import json
import os
import time
from pathlib import Path

from sqlalchemy import text


def digest(key, value):
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()


def compare(source, target):
    # User/database names legitimately differ at the two endpoints.
    keys = ("format", "schema", "tables", "sequences", "extensions", "revision", "key_id")
    if source.get("format") != 1 or target.get("format") != 1:
        return ["format"]
    return [key for key in keys if key not in source or key not in target or source[key] != target[key]]


def collect(engine, key, *, expected_database, expected_user, expected_major=18,
            max_rows_per_table=100000):
    if len(key) < 32 or not 1 <= max_rows_per_table <= 100000:
        raise ValueError("Invalid verification resource/key limits")
    deadline = time.monotonic() + 60
    def within_budget():
        if time.monotonic() >= deadline:
            raise TimeoutError("Manifest time budget exceeded")
    manifest = {"format": 1, "key_id": digest(key, "didm-verification-key-id")}
    with engine.connect().execution_options(isolation_level="REPEATABLE READ",
                                             postgresql_readonly=True) as connection:
        with connection.begin():
            connection.execute(text("SET LOCAL statement_timeout = '5s'"))
            connection.execute(text("SET LOCAL lock_timeout = '1s'"))
            connection.execute(text("SET LOCAL idle_in_transaction_session_timeout = '10s'"))
            connection.execute(text("SET LOCAL work_mem = '4MB'"))
            connection.execute(text("SET LOCAL TIME ZONE 'UTC'"))
            connection.execute(text("SET LOCAL DateStyle = 'ISO, YMD'"))
            connection.execute(text("SET LOCAL intervalstyle = 'iso_8601'"))
            connection.execute(text("SET LOCAL bytea_output = 'hex'"))
            connection.execute(text("SET LOCAL extra_float_digits = 3"))
            connection.execute(text("SET LOCAL search_path = pg_catalog, public"))
            identity = connection.execute(text(
                "SELECT current_database(), current_user, current_setting('server_version_num')")).one()
            if (identity[0] != expected_database or identity[1] != expected_user
                    or int(identity[2]) // 10000 != expected_major):
                raise ValueError("Unexpected database identity")
            if int(identity[2]) >= 170000:
                connection.execute(text("SET LOCAL transaction_timeout = '60s'"))
            manifest["identity"] = {"database": identity[0], "user": identity[1], "version": identity[2]}
            manifest["revision"] = sorted(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
            manifest["extensions"] = [list(row) for row in connection.execute(text(
                "SELECT extname, extversion FROM pg_extension ORDER BY extname"))]
            tables = connection.execute(text("""
                SELECT n.nspname, c.relname FROM pg_class c
                JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE c.relkind IN ('r','p') AND NOT c.relispartition
                  AND n.nspname NOT IN ('pg_catalog','information_schema')
                  AND n.nspname NOT LIKE 'pg_toast%' ORDER BY 1,2
            """)).all()
            quote = connection.dialect.identifier_preparer.quote
            manifest["tables"] = {}
            for schema, table in tables:
                within_budget()
                qualified = f"{quote(schema)}.{quote(table)}"
                count, tenants = 0, {}
                hasher = hmac.new(key, digestmod=hashlib.sha256)
                # Sorting full row representations also covers tables without primary keys.
                # Stream, do not write records to disk or include them in output/errors.
                result = connection.execution_options(stream_results=True, yield_per=500).execute(text(
                    f'SELECT to_jsonb(t)::text FROM {qualified} t ORDER BY to_jsonb(t)::text COLLATE "C"'))
                try:
                    for row in result:
                        within_budget()
                        if count >= max_rows_per_table:
                            raise RuntimeError("Manifest row budget exceeded; partial parity evidence refused")
                        value = row[0]
                        encoded = value.encode()
                        hasher.update(len(encoded).to_bytes(8, "big") + encoded)
                        count += 1
                        org = json.loads(value).get("organization_id")
                        if org is not None:
                            tenant = digest(key, str(org))
                            item = tenants.setdefault(tenant, [0, hmac.new(key, digestmod=hashlib.sha256)])
                            item[0] += 1
                            item[1].update(len(encoded).to_bytes(8, "big") + encoded)
                finally:
                    result.close()
                    connection.execution_options(stream_results=False)
                manifest["tables"][f"{schema}.{table}"] = {
                    "count": count, "content_hmac": hasher.hexdigest(),
                    "tenants": {t: {"count": v[0], "content_hmac": v[1].hexdigest()} for t, v in sorted(tenants.items())}}
            schema_queries = {
                "columns": """SELECT table_schema,table_name,column_name,ordinal_position,
                    data_type,udt_schema,udt_name,is_nullable,column_default,is_identity,identity_generation,
                    collation_name FROM information_schema.columns
                    WHERE table_schema NOT IN ('pg_catalog','information_schema') ORDER BY 1,2,4""",
                "constraints": """SELECT n.nspname,c.relname,k.conname,k.contype,k.convalidated,
                    pg_get_constraintdef(k.oid) FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
                    JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND k.contype<>'n' ORDER BY 1,2,3""",
                "indexes": """SELECT schemaname,tablename,indexname,indexdef FROM pg_indexes
                    WHERE schemaname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2,3""",
                "views": """SELECT n.nspname,c.relname,c.relkind,pg_get_viewdef(c.oid)
                    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.relkind IN ('v','m') AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2""",
                "routines": """SELECT n.nspname,p.proname,pg_get_function_identity_arguments(p.oid),
                    pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                    WHERE p.prokind IN ('f','p') AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2,3""",
                "triggers": """SELECT n.nspname,c.relname,t.tgname,pg_get_triggerdef(t.oid)
                    FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
                    JOIN pg_namespace n ON n.oid=c.relnamespace WHERE NOT t.tgisinternal
                    AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2,3""",
                "policies": "SELECT * FROM pg_policies ORDER BY schemaname,tablename,policyname",
                "rls": """SELECT n.nspname,c.relname,c.relrowsecurity,c.relforcerowsecurity
                    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.relkind IN ('r','p') AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2""",
            }
            manifest["schema"] = {}
            for kind, query in schema_queries.items():
                within_budget()
                rows = [list(row) for row in connection.execute(text(query))]
                manifest["schema"][kind] = digest(key, json.dumps(rows, default=str, separators=(",", ":")))
            sequences = connection.execute(text("""SELECT schemaname,sequencename,start_value,
                min_value,max_value,increment_by,cycle,cache_size FROM pg_sequences
                WHERE schemaname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2""")).all()
            manifest["sequences"] = {}
            for schema, name, *definition in sequences:
                within_budget()
                state = connection.execute(text(f'SELECT last_value,is_called FROM {quote(schema)}.{quote(name)}')).one()
                manifest["sequences"][f"{schema}.{name}"] = {"definition": definition, "state": list(state)}
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    get = sub.add_parser("collect")
    get.add_argument("--allow-existing-readonly", action="store_true", required=True)
    get.add_argument("--allow-full-content-scan", action="store_true", required=True,
                     help="Requires separate operator authorization; Phase 3A does not grant it")
    get.add_argument("--output", type=Path, required=True)
    get.add_argument("--expected-database", required=True)
    get.add_argument("--expected-user", required=True)
    get.add_argument("--expected-major", type=int, default=18)
    diff = sub.add_parser("compare")
    diff.add_argument("source", type=Path)
    diff.add_argument("target", type=Path)
    args = parser.parse_args(argv)
    if args.action == "compare":
        differences = compare(json.loads(args.source.read_text()), json.loads(args.target.read_text()))
        print(json.dumps({"matching": not differences, "different_sections": differences}))
        return int(bool(differences))
    raw_key = os.getenv("DIDM_VERIFY_HMAC_KEY", "")
    if len(raw_key) < 32:
        parser.error("DIDM_VERIFY_HMAC_KEY must contain at least 32 characters")
    from app.db import make_engine
    engine = None
    try:
        engine = make_engine(os.getenv("DATABASE_URL", ""), operator=True)
        if engine.dialect.name != "postgresql":
            raise ValueError()
        output = collect(engine, raw_key.encode(), expected_database=args.expected_database,
                         expected_user=args.expected_user, expected_major=args.expected_major)
        # Exclusive creation prevents accidentally replacing another verification manifest.
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as file:
            json.dump(output, file, indent=2, default=str)
    except Exception:
        print("Verification failed; no connection details or records emitted.")
        return 2
    finally:
        if engine is not None:
            engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
