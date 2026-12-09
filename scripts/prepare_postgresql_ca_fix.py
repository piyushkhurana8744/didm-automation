"""Export only the certificate-trust fix on a verified deployed Git revision.

Does not deploy, connect, read dotenv, import app startup or include working-tree
worker/authentication changes. Existing files in the workspace are untouched.
"""
import argparse
import io
from pathlib import Path
import re
import subprocess
import tarfile

ROOT=Path(__file__).resolve().parents[1]


def prepare(revision,output):
    if not re.fullmatch('[0-9a-f]{40}',revision) or output.exists():
        raise ValueError('Full deployed revision and a new directory required')
    archive=subprocess.run(['git','archive','--format=tar',revision],cwd=ROOT,check=True,capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        members=[item for item in source.getmembers() if not any(part.startswith('.env') for part in Path(item.name).parts)]
        output.mkdir(parents=True,mode=0o700)
        source.extractall(output,members=members,filter='data')
    db=output/'app/db.py'
    original=db.read_text()
    needle='    engine = create_engine(url, **kwargs)'
    if original.count(needle)!=1:
        raise ValueError('Database factory differs: rebase this narrow patch on the deployed implementation')
    db.write_text(original.replace(needle,'''    from .postgresql_ca import selfhost_connect_args
    trust = selfhost_connect_args(url)
    if trust:
        kwargs["connect_args"] = {**kwargs.get("connect_args", {}), **trust}
'''+needle))
    (output/'app/postgresql_ca.py').write_text((ROOT/'app/postgresql_ca.py').read_text())
    requirements=output/'requirements.txt'
    text=requirements.read_text()
    text,n=re.subn(r'^psycopg\[binary\].*$', 'psycopg[binary]==3.3.6',text,flags=re.M)
    if n!=1:
        raise ValueError('Review the deployed PostgreSQL driver requirement')
    text=re.sub(r'^certifi[=<>!~].*\n?', '',text,flags=re.M)
    requirements.write_text(text.rstrip()+'\ncertifi==2026.10.23\n')
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision',required=True)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    print(prepare(args.revision,args.output.resolve()))
