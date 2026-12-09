"""Read-only target metadata -> private, approval-gated data replacement SQL.

No application startup, data writes, ownership/ACL changes or new objects.
Run only after source freeze and complete source manifest collection.
"""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys
import warnings
import psycopg
from scripts.postgresql_runtime_verify import prepare, DB, HEAD, ROLE


def ident(value):
    return '"'+value.replace('"','""')+'"'


def literal(value):
    return "'"+value.replace("'","''")+"'"


GATE = '''\\set ON_ERROR_STOP on
\\set VERBOSITY sqlstate
\\set SHOW_CONTEXT never
\\if :{?DIDM_RESTORE_APPROVED}
\\else
\\echo Explicit restore approval required
\\quit 3
\\endif
\\if :DIDM_RESTORE_APPROVED
\\else
\\quit 3
\\endif
'''


def render(tables, fks, sequences):
    before = []
    after = []
    for schema, table, constraint, deferrable, deferred in fks:
        prefix = f'ALTER TABLE {ident(schema)}.{ident(table)} ALTER CONSTRAINT {ident(constraint)} '
        before.append(prefix+'DEFERRABLE INITIALLY DEFERRED;')
        after.append(prefix+('DEFERRABLE INITIALLY '+('DEFERRED' if deferred else 'IMMEDIATE') if deferrable else 'NOT DEFERRABLE')+';')
    sql = GATE+'''BEGIN;
DO $guard$ BEGIN
 IF current_database()<>'didm_automation_db' OR current_setting('server_version_num')::int/10000<>18
 THEN RAISE EXCEPTION 'Wrong target'; END IF;
END $guard$;
'''
    sql += '\n'.join(before)+'\n'
    sql += 'TRUNCATE TABLE '+','.join(f'{ident(s)}.{ident(t)}' for s,t in tables)+' CONTINUE IDENTITY;\n'
    sql += '\\ir source.data.sql\nSET CONSTRAINTS ALL IMMEDIATE;\n'
    sql += '\n'.join(after)+'\n\\ir verify-sequences.sql\nCOMMIT;\n'
    restore_sequences = GATE+'''BEGIN;
DO $guard$ BEGIN
 IF current_database()<>'didm_automation_db' OR current_setting('server_version_num')::int/10000<>18
 THEN RAISE EXCEPTION 'Wrong target'; END IF;
END $guard$;
'''
    for schema,name,value,called in sequences:
        restore_sequences += f'SELECT pg_catalog.setval({literal(ident(schema)+"."+ident(name))}::regclass,{int(value)},{str(bool(called)).lower()});\n'
    return sql, restore_sequences+'COMMIT;\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-manifest',required=True,type=Path)
    parser.add_argument('--output-dir',required=True,type=Path)
    parser.add_argument('--ca',required=True)
    args=parser.parse_args()
    try:
        if not sys.stdin.isatty() or args.output_dir.exists():
            raise ValueError('Interactive terminal/new private directory required')
        source=json.loads(args.source_manifest.read_text())
        expected=sorted(source['tables'])
        if source['revision'] != [HEAD] or len(expected)!=60 or any(not n.startswith('public.') for n in expected):
            raise ValueError('Unexpected source scope/revision')
        user=input('Approved existing target restore operator: ').strip()
        if user in {'',ROLE,'didm_automation_owner'}:
            raise ValueError('Separate authorized restore login required')
        with warnings.catch_warnings():
            warnings.simplefilter('error',getpass.GetPassWarning)
            password=getpass.getpass('Target operator password (not echoed): ')
        _, options=prepare('51.161.115.37',password,args.ca)
        with psycopg.connect(host='51.161.115.37',port=5432,dbname=DB,user=user,password=password,**options) as conn:
            conn.read_only=True
            conn.isolation_level=psycopg.IsolationLevel.REPEATABLE_READ
            with conn.cursor() as cur:
                cur.execute("SELECT current_database(),current_user,current_setting('server_version_num')::int")
                db, actual_user, version=cur.fetchone()
                if db!=DB or actual_user!=user or version//10000!=18:
                    raise ValueError('Target identity mismatch')
                cur.execute('SELECT version_num FROM public.alembic_version')
                if cur.fetchall()!=[(HEAD,)]:
                    raise ValueError('Target revision mismatch')
                cur.execute("""SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                  WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','f','v','m') ORDER BY 1,2""")
                tables=cur.fetchall()
                if sorted(s+'.'+t for s,t in tables)!=expected:
                    raise ValueError('Source/target tables differ')
                cur.execute("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                  WHERE n.nspname='public' AND (c.relkind IN ('p','f','v','m') OR c.relispartition OR c.relrowsecurity OR c.relforcerowsecurity)""")
                if cur.fetchone()[0]:
                    raise ValueError('Unsupported partition/view/foreign/RLS scope')
                cur.execute("""SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal""")
                if cur.fetchone()[0]:
                    raise ValueError('User triggers require separate restore review')
                cur.execute('SELECT count(*) FROM pg_largeobject_metadata')
                if cur.fetchone()[0]:
                    raise ValueError('Large objects require separate restore review')
                cur.execute("""SELECT n.nspname,c.relname,k.conname,k.condeferrable,k.condeferred,rn.nspname,k.convalidated
                  FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                  JOIN pg_class r ON r.oid=k.confrelid JOIN pg_namespace rn ON rn.oid=r.relnamespace
                  WHERE k.contype='f' AND (n.nspname='public' OR rn.nspname='public') ORDER BY 1,2,3""")
                raw=cur.fetchall()
                if any(s!='public' or rs!='public' or not valid for s,t,c,d,i,rs,valid in raw):
                    raise ValueError('Unexpected/unvalidated foreign key scope')
                fks=[row[:5] for row in raw]
                cur.execute("SELECT schemaname,sequencename,start_value,min_value,max_value,increment_by,cycle,cache_size FROM pg_sequences WHERE schemaname !~ '^pg_' ORDER BY 1,2")
                sequence_rows=cur.fetchall()
                sequence_names=[row[:2] for row in sequence_rows]
                if any(list(row[2:]) != source['sequences'].get(row[0]+'.'+row[1],{}).get('definition') for row in sequence_rows):
                    raise ValueError('Sequence definition mismatch')
                if sorted(s+'.'+n for s,n in sequence_names)!=sorted(source['sequences']):
                    raise ValueError('Source/target sequence scope differs')
                sequences=[]
                checks=[GATE]
                for schema,name in sequence_names:
                    cur.execute(f'SELECT last_value,is_called FROM {ident(schema)}.{ident(name)}')
                    sequences.append((schema,name,*cur.fetchone()))
                    cur.execute("""SELECT n.nspname,c.relname,a.attname,s.seqincrement,s.seqcycle
                        FROM pg_depend d JOIN pg_class c ON c.oid=d.refobjid
                        JOIN pg_namespace n ON n.oid=c.relnamespace
                        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=d.refobjsubid
                        JOIN pg_sequence s ON s.seqrelid=d.objid
                        WHERE d.classid='pg_class'::regclass AND d.refclassid='pg_class'::regclass
                          AND d.objid=%s::regclass AND d.deptype IN ('a','i')""",(ident(schema)+'.'+ident(name),))
                    dependencies=cur.fetchall()
                    if len(dependencies)!=1 or dependencies[0][0]!='public' or dependencies[0][3]<=0 or dependencies[0][4]:
                        raise ValueError('Unsupported sequence dependency/increment')
                    ts,table,column,increment,_=dependencies[0]
                    checks.append(f'SELECT 1 / CASE WHEN m.maximum IS NULL OR (CASE WHEN s.is_called THEN s.last_value::numeric + {increment} ELSE s.last_value::numeric END)>m.maximum THEN 1 ELSE 0 END AS sequence_safe FROM {ident(schema)}.{ident(name)} s CROSS JOIN (SELECT max({ident(column)}) AS maximum FROM {ident(ts)}.{ident(table)}) m;\n')
            conn.rollback()
        replace,rollback=render(tables,fks,sequences)
        args.output_dir.mkdir(mode=0o700,parents=True)
        for name,content in [('replace-data.sql',replace),('restore-target-sequences.sql',rollback),('verify-sequences.sql',''.join(checks))]:
            fd=os.open(args.output_dir/name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,'w') as f:f.write(content)
        print('Read-only preparation complete. Review FK deferral/restoration and sequence rollback before approval. No mutation executed.')
        return 0
    except Exception as exc:
        print('Preparation failed: '+type(exc).__name__+'; no raw database details emitted.')
        return 1


if __name__=='__main__':
    raise SystemExit(main())
