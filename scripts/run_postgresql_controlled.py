"""Prompt-only operator input for manifests, pending probes, and Vercel URL stdin.

Never reads repository dotenv. No providers or application startup. No retries.
"""
import argparse
import getpass
import json
import os
from pathlib import Path
import subprocess
import sys
import warnings
from sqlalchemy import URL


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['url','manifest','probes'])
    parser.add_argument('--host',default='51.161.115.37')
    parser.add_argument('--database',default='didm_automation_db')
    parser.add_argument('--user',default='didm_automation_user')
    parser.add_argument('--ca',default='system')
    parser.add_argument('--major',type=int,default=18)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--hmac-key-file',type=Path)
    args=parser.parse_args()
    with warnings.catch_warnings():
        warnings.simplefilter('error',getpass.GetPassWarning)
        password=getpass.getpass('Database password (not echoed): ')
    if not password:
        raise ValueError('Password required')
    query=dict(sslmode='verify-full',sslrootcert=args.ca,channel_binding='require',
               require_auth='scram-sha-256',gssencmode='disable',connect_timeout='5')
    url=URL.create('postgresql+psycopg',host=args.host,port=5432,database=args.database,
                   username=args.user,password=password,query=query)
    if args.action=='url':
        if sys.stdout.isatty():
            raise ValueError('URL output permitted only through a protected pipe, never a terminal')
        sys.stdout.write(url.render_as_string(hide_password=False))
        return 0
    env=dict(os.environ,DIDM_LOAD_DOTENV='false')
    env.pop('TEST_POSTGRES_URL',None)
    if args.action=='manifest':
        if args.output is None or args.hmac_key_file is None or args.output.exists():
            raise ValueError('New output and protected shared HMAC key required')
        from scripts.postgresql_verify import collect
        from scripts.vercel_migration.db_connection import make_engine
        fd=os.open(args.output,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        engine=None
        try:
            engine=make_engine(url)
            result=collect(engine,args.hmac_key_file.read_text().strip().encode(),
                expected_database=args.database,expected_user=args.user,expected_major=args.major)
            with os.fdopen(fd,'w') as file:
                fd=None
                json.dump(result,file,indent=2,default=str)
                file.write('\n')
            return 0
        finally:
            if fd is not None:
                os.close(fd)
            if engine is not None:
                engine.dispose()
    else:
        if args.host!='51.161.115.37' or args.user!='didm_automation_user' or args.database!='didm_automation_db' or args.ca=='system':
            raise ValueError('Probe scope/explicit approved CA required')
        env.update(DIDM_VERIFY_HOST=args.host,DIDM_VERIFY_PASSWORD=password,
                   DIDM_VERIFY_CA_BUNDLE=args.ca,DIDM_PHASE3C_READONLY_PROBES_APPROVED='true')
        command=[sys.executable,'-m','pytest','tests/test_postgresql_phase3c_live.py','-q','--tb=no']
    return subprocess.run(command,env=env).returncode


if __name__=='__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        print('Controlled operation failed: '+type(exc).__name__,file=sys.stderr)
        raise SystemExit(1)
