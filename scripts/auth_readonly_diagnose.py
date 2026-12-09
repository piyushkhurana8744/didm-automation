"""Private read-only authentication diagnostics. No dotenv/application startup.

verify: stdout is only MATCH / NO MATCH; compare: EQUAL / DIFFERENT.
inspect: nonsecret flags/counts only. config: current-shell metadata only. Failures emit no verdict, exit 2 and a
sanitized error class on stderr. No login POST, audit/session writes or retries.
"""
import argparse
from contextlib import contextmanager
import getpass
import hmac
import json
import os
from pathlib import Path
import sys
import warnings

import psycopg
from psycopg import pq
from psycopg.rows import dict_row
from app.saas import passwords

HOST='51.161.115.37'
DB='didm_automation_db'
USER='didm_automation_user'
MAX_USERS=2000


class DiagnosticFailure(Exception):
    pass


def normalize_email(value):
    # Identical to the actual login handler; never normalize the password.
    return (value or '').strip().lower()


def secret(prompt):
    with warnings.catch_warnings():
        warnings.simplefilter('error',getpass.GetPassWarning)
        return getpass.getpass(prompt)


@contextmanager
def readonly(host, database, user, password, ca, *, target):
    if any(k.startswith('PG') for k in os.environ) or any(os.getenv(k) for k in ('SSL_CERT_FILE','SSL_CERT_DIR','OPENSSL_CONF')):
        raise DiagnosticFailure('Implicit overrides prohibited')
    if not password or (ca!='system' and not Path(ca).is_file()) or (ca=='system' and pq.version()<170000):
        raise DiagnosticFailure('Approved credentials/trust unavailable')
    if target:
        if (host,database,user)!=(HOST,DB,USER):
            raise DiagnosticFailure('Unexpected target')
    elif not host.lower().endswith('.neon.tech') or '-pooler.' in host.lower():
        raise DiagnosticFailure('Explicit direct Neon endpoint required')
    with psycopg.connect(host=host,port=5432,dbname=database,user=user,password=password,
            sslmode='verify-full',sslrootcert=ca,channel_binding='require',
            require_auth='scram-sha-256',gssencmode='disable',connect_timeout=10,
            application_name='didm-auth-readonly-diagnostic',row_factory=dict_row,
            options='-c default_transaction_read_only=on -c statement_timeout=5000 -c lock_timeout=1000 -c idle_in_transaction_session_timeout=10000 -c work_mem=4MB -c search_path=pg_catalog') as connection:
        connection.read_only=True
        connection.isolation_level=psycopg.IsolationLevel.REPEATABLE_READ
        with connection.cursor() as cur:
            cur.execute("""SELECT current_database() AS db,current_user AS role,
                current_setting('server_version_num')::int AS version,
                current_setting('transaction_read_only') AS readonly,inet_server_port() AS port""")
            identity=cur.fetchone()
            if (identity['db']!=database or identity['role']!=user or identity['readonly']!='on'
                    or identity['port']!=5432 or (target and identity['version']//10000!=18)
                    or not connection.pgconn.ssl_in_use):
                raise DiagnosticFailure('Identity/TLS/read-only mismatch')
            yield cur
        connection.rollback()


def read_user(cur,email):
    cur.execute('SELECT id,email,password_hash,status,is_platform_admin FROM public.users WHERE email=%s LIMIT 2',(email,))
    rows=cur.fetchall()
    if len(rows)>1:
        raise DiagnosticFailure('Ambiguous exact account lookup')
    return rows[0] if rows else None


def verify_account(row,password):
    # Call the very function used by /api/v1/auth/login, without changing its
    # parameters, weakening scrypt or allowing status/membership to hide a match.
    return passwords.verify_password(password,row['password_hash'] if row else None)


def equal_hashes(source,target):
    if not source or not target or not source['password_hash'] or not target['password_hash']:
        raise DiagnosticFailure('Comparison incomplete')
    return hmac.compare_digest(source['password_hash'].encode(),target['password_hash'].encode())


def hash_parseable(stored):
    try:
        algo,n,r,p,salt,digest=stored.split('$')
        return (algo=='scrypt' and int(n)>1 and int(r)>0 and int(p)>0
                and bool(bytes.fromhex(salt)) and len(bytes.fromhex(digest))==32)
    except (AttributeError,TypeError,ValueError):
        return False


def crypto_self_test():
    # Synthetic in-memory control only; never hashes/changes a user's password
    # record, signing key or other persisted authentication material.
    try:
        control='private diagnostic synthetic control'
        stored=passwords.hash_password(control)
        return {'crypto_control_passed':passwords.verify_password(control,stored)
                and not passwords.verify_password(control+'wrong',stored)}
    except Exception as exc:
        return {'crypto_control_passed':False,'crypto_error_type':type(exc).__name__}


def inspect_account(cur,email):
    row=read_user(cur,email)
    cur.execute('SELECT email FROM public.users LIMIT %s',(MAX_USERS+1,))
    emails=cur.fetchall()
    if len(emails)>MAX_USERS:
        raise DiagnosticFailure('User inventory bound exceeded')
    result={'scope':'this read-only diagnostic connection; not deployed-runtime proof',
        'target_identity_tls_readonly_confirmed':True,'users':len(emails),
        'exact_email_found':row is not None,
        'normalized_email_candidates':sum(normalize_email(r['email'])==email for r in emails),
        'user_active':row['status']=='active' if row else None,
        'hash_parseable':hash_parseable(row['password_hash']) if row else None,
        **crypto_self_test()}
    if row:
        cur.execute("""SELECT count(*) AS memberships,
            count(*) FILTER(WHERE m.status='active') AS active_memberships,
            count(*) FILTER(WHERE m.status='active' AND o.status='active') AS usable_memberships
            FROM public.memberships m LEFT JOIN public.organizations o ON o.id=m.organization_id
            WHERE m.user_id=%s""",(row['id'],))
        result.update(cur.fetchone())
    return result


def config_metadata():
    from sqlalchemy.engine import make_url
    raw=os.getenv('DATABASE_URL','')
    result={'scope':'current shell only; not proof of the already running app or Vercel deployment',
            'database_url_exported':bool(raw),
            'repository_dotenv_disabled':os.getenv('DIDM_LOAD_DOTENV','true').lower() in {'false','0','no','off'}}
    if raw:
        try:
            url=make_url(raw)
            result['postgresql_backend']=url.drivername in {'postgres','postgresql','postgresql+psycopg'}
            result['expected_target_configured']=(result['postgresql_backend'] and
                url.host==HOST and (url.port or 5432)==5432 and url.database==DB and url.username==USER)
        except Exception:
            result['configuration_parseable']=False
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['verify','compare','inspect','config'])
    parser.add_argument('--ca')
    parser.add_argument('--source-host')
    parser.add_argument('--source-database')
    parser.add_argument('--source-user')
    parser.add_argument('--source-ca')
    args=parser.parse_args(argv)
    if args.action=='config':
        print(json.dumps(config_metadata(),sort_keys=True))
        return 0
    if not args.ca:
        raise DiagnosticFailure('Explicit approved CA required')
    if not sys.stdin.isatty():
        raise DiagnosticFailure('Interactive terminal required')
    email=normalize_email(secret('Login email (not echoed): '))
    if not email:
        raise DiagnosticFailure('Login email required')
    if args.action=='compare':
        if not all((args.source_host,args.source_database,args.source_user)):
            raise DiagnosticFailure('Explicit source identity required')
        source_password=secret('Neon database password (not echoed): ')
        with readonly(args.source_host,args.source_database,args.source_user,source_password,
                      args.source_ca or args.ca,target=False) as cur:
            source=read_user(cur,email)
        target_password=secret('Target database password (not echoed): ')
        with readonly(HOST,DB,USER,target_password,args.ca,target=True) as cur:
            target=read_user(cur,email)
        print('EQUAL' if equal_hashes(source,target) else 'DIFFERENT')
        return 0
    target_password=secret('Target database password (not echoed): ')
    with readonly(HOST,DB,USER,target_password,args.ca,target=True) as cur:
        if args.action=='verify':
            row=read_user(cur,email)
            # Close/rollback before asking for a login password; no idle database
            # transaction waits for operator input or password computation.
        else:
            result=inspect_account(cur,email)
    if args.action=='verify':
        login_password=secret('App login password (not echoed): ')
        print('MATCH' if verify_account(row,login_password) else 'NO MATCH')
    else:
        print(json.dumps(result,sort_keys=True))
    return 0


if __name__=='__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        print('READ_ONLY_DIAGNOSTIC_FAILED: '+type(exc).__name__,file=sys.stderr)
        raise SystemExit(2)
