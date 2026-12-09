"""Private one-request read-only probe. Never imports the business application."""
import hmac
import importlib.metadata
import os
import threading
import time
import platform
from pathlib import Path
import certifi
from psycopg import pq
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from .db_connection import make_engine

app = FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
_used = False
_lock = threading.Lock()


@app.post('/__pg_probe')
def probe(request: Request):
    global _used
    token = os.getenv('DIDM_PROBE_TOKEN','')
    supplied = request.headers.get('authorization','').removeprefix('Bearer ')
    if len(token) < 32 or not hmac.compare_digest(token,supplied):
        return JSONResponse({'status':'denied'},status_code=403)
    with _lock:
        if _used:
            return JSONResponse({'status':'already attempted in this process'},status_code=409)
        _used = True
    engine = None
    stage = "configuration"
    try:
        from sqlalchemy.engine import make_url
        raw = os.environ['DIDM_PROBE_DATABASE_URL']  # NEVER production DATABASE_URL
        url = make_url(raw)
        if url.host != '51.161.115.37' or url.database != 'didm_automation_db' or url.username != 'didm_automation_user':
            raise ValueError('Unexpected endpoint')
        start = time.monotonic()
        engine = make_engine(raw,readonly_probe=True)
        stage = "connection"
        with engine.connect() as connection:
            row = connection.execute(text("""SELECT current_database() AS db,current_user AS role,
              current_setting('server_version_num')::int AS version,
              current_setting('transaction_read_only') AS readonly""")).mappings().one()
            if (row['db'] != 'didm_automation_db' or row['role'] != 'didm_automation_user'
                    or row['version']//10000 != 18 or row['readonly'] != 'on'):
                raise ValueError('Identity/read-only mismatch')
            tls = dict(connection.execute(text('SELECT ssl,version,cipher,bits FROM pg_stat_ssl WHERE pid=pg_backend_pid()')).mappings().one())
            raw_connection = connection.connection.driver_connection
            if not tls['ssl'] or not raw_connection.pgconn.ssl_in_use:
                raise ValueError('TLS required')
            revision = connection.execute(text('SELECT version_num FROM public.alembic_version')).scalars().all()
            if revision != [os.environ['DIDM_PROBE_EXPECTED_HEAD']]:
                raise ValueError('Unexpected schema revision')
            # get_parameters() omits compiled defaults (including disabled GSS).
            parameters = {item.keyword.decode(): item.val.decode()
                          for item in raw_connection.pgconn.info
                          if item.keyword in {b'sslrootcert', b'sslmode', b'channel_binding', b'require_auth', b'gssencmode'}
                          and item.val is not None}
            certifi_bundle_used = parameters.get('sslrootcert') == certifi.where()
            security = {key: parameters.get(key) for key in ('sslmode','channel_binding','require_auth','gssencmode')}
            if security != {'sslmode':'verify-full','channel_binding':'require','require_auth':'scram-sha-256','gssencmode':'disable'}:
                raise ValueError('Mandatory connection policy not confirmed')
            connection.rollback()
        engine.dispose()
        engine = None
        return {'status':'passed','identity':dict(row),'tls':tls,'revision':revision,
            'elapsed_ms':round((time.monotonic()-start)*1000,3),'attempts':1,
            'psycopg':importlib.metadata.version('psycopg'),'sqlalchemy':importlib.metadata.version('SQLAlchemy'),
            'python':platform.python_version(),'libpq':pq.version(),
            'certifi':importlib.metadata.version('certifi'),'certifi_bundle_available':Path(certifi.where()).is_file(),
            'certifi_bundle_used':certifi_bundle_used,'security':security,
            'deployed_commit':os.getenv('VERCEL_GIT_COMMIT_SHA','unknown'),
            'closed':raw_connection.closed}
    except Exception as exc:
        # Never return DSNs, SQL, raw errors or records.
        return JSONResponse({'status':'failed','stage':stage,'error_type':type(exc).__name__,'retry':False},status_code=503)
    finally:
        if engine is not None:
            engine.dispose()
