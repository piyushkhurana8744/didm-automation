"""One-attempt, interactive, read-only Phase 3B metadata collection. No dotenv.

No password hashes, routine bodies, application rows, DSNs or raw exceptions emitted.
Requires an explicitly approved existing operator login with catalog/HBA visibility.
"""
import argparse
import getpass
import json
import os
import sys
import time
import warnings
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from scripts.postgresql_runtime_verify import DB, ROLE, CATALOGS, prepare

QUERIES = {
    **CATALOGS,
    "database_acl": "SELECT oid,datname,datdba,datacl::text FROM pg_database WHERE datname=current_database()",
    "schema_acl": "SELECT oid,nspname,nspowner,nspacl::text FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname<>'information_schema'",
    "relation_acl": "SELECT c.oid,c.relname,c.relkind,c.relowner,c.relacl::text,c.relrowsecurity,c.relforcerowsecurity,c.relispartition FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' ORDER BY c.oid",
    "column_acl": "SELECT a.attrelid,a.attnum,a.attname,a.attacl::text FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND a.attnum>0 AND NOT a.attisdropped ORDER BY 1,2",
    "routine_acl": "SELECT p.oid,p.proname,p.prokind,p.proowner,p.proacl::text,p.prosecdef,pg_get_function_identity_arguments(p.oid) AS args FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'",
    "type_acl": "SELECT t.oid,t.typname,t.typtype,t.typrelid,t.typelem,t.typowner,t.typacl::text FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='public'",
    "raw_default_acl": "SELECT oid,defaclrole,defaclnamespace,defaclobjtype,defaclacl::text FROM pg_default_acl ORDER BY oid",
    "role_names": "SELECT oid,rolname FROM pg_roles ORDER BY oid",
    "role_memberships": "SELECT roleid,member,grantor,admin_option,inherit_option,set_option FROM pg_auth_members ORDER BY roleid,member,grantor",
    "dependencies": "SELECT classid,objid,objsubid,refclassid,refobjid,refobjsubid,deptype FROM pg_depend ORDER BY classid,objid,objsubid,refclassid,refobjid,refobjsubid,deptype",
    "shared_dependencies": "SELECT dbid,classid,objid,objsubid,refclassid,refobjid,deptype FROM pg_shdepend WHERE refobjid IN (SELECT oid FROM pg_roles WHERE rolname IN ('didm_automation_user','didm_automation_owner')) AND refclassid='pg_authid'::regclass ORDER BY dbid,classid,objid",
    "indexes": "SELECT i.* FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' ORDER BY i.indexrelid",
    "constraints_raw": "SELECT k.oid,k.conrelid,k.conname,k.contype,k.conindid,k.confrelid,k.conkey,k.confkey,k.convalidated,k.condeferrable,k.condeferred FROM pg_constraint k JOIN pg_namespace n ON n.oid=k.connamespace WHERE n.nspname='public' ORDER BY k.oid",
    "hba": "SELECT rule_number,file_name,line_number,type,database,user_name,address,netmask,auth_method, ARRAY(SELECT o FROM unnest(options) o WHERE split_part(o,'=',1) IN ('clientcert','clientname','map')) AS nonsecret_options, options IS NOT NULL AND EXISTS(SELECT FROM unnest(options) o WHERE split_part(o,'=',1) NOT IN ('clientcert','clientname','map')) AS additional_options_withheld, error IS NOT NULL AS parse_error FROM pg_hba_file_rules ORDER BY rule_number",
    "settings": "SELECT name,setting,pending_restart FROM pg_settings WHERE name IN ('ssl','max_connections','superuser_reserved_connections','reserved_connections','shared_buffers','work_mem','max_worker_processes','max_parallel_workers','max_parallel_workers_per_gather','password_encryption') ORDER BY name",
    "reload_time": "SELECT pg_conf_load_time() AS config_load_time,clock_timestamp() AS observed_at",
}
# Runtime-oriented catalogs above describe the collecting operator when they use current_user.
# These extra projections explicitly describe the actual runtime login.
QUERIES['runtime_flags'] = "SELECT oid,rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls,rolconnlimit FROM pg_roles WHERE rolname='didm_automation_user'"
QUERIES['runtime_admission_acl'] = "SELECT datname,datallowconn,has_database_privilege('didm_automation_user',oid,'CONNECT') AS runtime_connect FROM pg_database ORDER BY datname"


def collect(host, operator, password, ca):
    if operator in {ROLE, 'didm_automation_owner'} or not operator.strip():
        raise ValueError('Separate approved login required')
    _, options = prepare(host, password, ca)
    deadline = time.monotonic() + 90
    result = {'scope': 'PRIVILEGED METADATA ONLY', 'operator': operator, 'catalogs': {}}
    with psycopg.connect(host=host, port=5432, dbname=DB, user=operator,
                         password=password, row_factory=dict_row, **options) as conn:
        conn.read_only = True
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        with conn.cursor() as cur:
            cur.execute("SELECT current_database() AS db,current_user AS role,current_setting('server_version_num')::int AS version,current_setting('transaction_read_only') AS ro")
            identity = cur.fetchone()
            if identity['db'] != DB or identity['role'] != operator or identity['version']//10000 != 18 or identity['ro'] != 'on' or not conn.pgconn.ssl_in_use:
                raise ValueError('Identity/TLS mismatch')
            result['identity'] = identity
            for name, query in QUERIES.items():
                if time.monotonic() >= deadline:
                    raise TimeoutError()
                cur.execute(query + ' LIMIT 20001')
                rows = cur.fetchmany(20001)
                if len(rows) > 20000:
                    raise ValueError('Incomplete catalog evidence')
                result['catalogs'][name] = rows
        conn.rollback()
    result['cleanup'] = 'connection closed; read-only transaction rolled back'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    fd = None
    try:
        if not sys.stdin.isatty():
            raise ValueError('Interactive terminal required')
        # Reserve exclusive private output BEFORE opening a database connection.
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        host = input('Confirmed PostgreSQL IPv4: ').strip()
        operator = input('Explicitly approved existing operator login: ').strip()
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            password = getpass.getpass('Operator password (not echoed): ')
        result = collect(host, operator, password, os.getenv('DIDM_VERIFY_CA_BUNDLE'))
        with os.fdopen(fd, 'w') as file:
            fd = None
            json.dump(result, file, indent=2, default=str)
            file.write('\n')
        print('Protected metadata collection complete; no mutations executed.')
        return 0
    except Exception as exc:
        if fd is not None:
            os.close(fd)
        print(json.dumps({'status': 'FAILED; partial/empty file is not evidence', 'error_type': type(exc).__name__, 'retry': 'NOT EXECUTED'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
