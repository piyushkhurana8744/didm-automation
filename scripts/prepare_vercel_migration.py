"""Export a clean migration-only candidate from an explicitly identified Git revision.

Writes only local files. Does not deploy, read dotenv, connect or start the app.
The deployed revision must be independently verified before selecting --revision.
"""
import argparse
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
SERVER = '''"""Existing Vercel entrypoint with migration-only maintenance/probe switches."""
import os
os.environ["DIDM_LOAD_DOTENV"] = "false"
if os.getenv("DIDM_PG_PROBE_ONLY") == "true":
    from .db_probe import app
elif os.getenv("DIDM_MAINTENANCE") == "true" or os.getenv("VERCEL_ENV") == "preview":
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    app = FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    @app.middleware("http")
    async def maintenance(request, call_next):
        return JSONResponse({"status":"maintenance"},status_code=503,headers={"Retry-After":"60"})
else:
    if not os.getenv("DATABASE_URL"):
        raise ValueError("Explicit production DATABASE_URL required")
    from .config import Settings
    from .main import create_app
    settings = Settings()
    settings.migrate_on_start = False
    app = create_app(settings,start_scheduler=os.getenv("DIDM_DISABLE_AUTOMATION") != "true")
'''


def prepare(revision, output):
    if not re.fullmatch('[0-9a-f]{40}',revision) or output.exists():
        raise ValueError('Full verified revision and new output directory required')
    archive = subprocess.run(['git','archive','--format=tar',revision],cwd=ROOT,check=True,capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        members = [m for m in tar.getmembers() if not any(p.startswith('.env') for p in Path(m.name).parts)]
        output.mkdir(parents=True,mode=0o700)
        tar.extractall(output,members=members,filter='data')
    db = output/'app/db.py'
    code = db.read_text()
    start = code.index('def make_engine(url: str):')
    end = code.index('\n\ndef init_db(',start)
    db.write_text(code[:start]+'def make_engine(url: str):\n    from .migration_db import make_engine as factory\n    return factory(url)\n'+code[end:])
    (output/'app/server.py').write_text(SERVER)
    (output/'app/migration_db.py').write_text((ROOT/'scripts/vercel_migration/db_connection.py').read_text().replace('from app.postgresql_ca import selfhost_connect_args','from .postgresql_ca import selfhost_connect_args'))
    (output/'app/postgresql_ca.py').write_text((ROOT/'app/postgresql_ca.py').read_text())
    probe = (ROOT/'scripts/vercel_migration/probe.py').read_text().replace('from .db_connection import make_engine','from .migration_db import make_engine')
    (output/'app/db_probe.py').write_text(probe)
    requirements = output/'requirements.txt'
    original = requirements.read_text()
    patched, n = re.subn(r'^psycopg\[binary\].*$', 'psycopg[binary]==3.3.6',original,flags=re.M)
    if n != 1:
        raise ValueError('Driver requirement differs; manually rebase the candidate')
    patched=re.sub(r'^certifi[=<>!~].*\n?', '', patched, flags=re.M)
    requirements.write_text(patched.rstrip()+'\ncertifi==2026.10.23\n')
    cfg = output/'vercel.json'
    config = json.loads(cfg.read_text())
    config['rewrites'].insert(0,{'source':'/__pg_probe','destination':{'service':'app'}})
    cfg.write_text(json.dumps(config,indent=2)+'\n')
    (output/'MIGRATION_BASE_REVISION').write_text(revision+'\n')
    return output


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    print(prepare(args.revision,args.output.resolve()))
