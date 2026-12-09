"""Migration-only connection factory; no worker, claim, migration or provider imports."""
import os
from pathlib import Path
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg import pq
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool
from app.postgresql_ca import selfhost_connect_args


def make_engine(raw, *, readonly_probe=False):
    url = make_url(raw)
    if url.drivername == 'sqlite':
        if os.getenv('VERCEL_ENV') in {'production','preview'}:
            raise ValueError('Production database required')
        return create_engine(url, connect_args={'check_same_thread': False})
    if url.drivername in {'postgres', 'postgresql'}:
        url = url.set(drivername='postgresql+psycopg')
    if (url.drivername != 'postgresql+psycopg' or not all((url.host,url.database,url.username,url.password))
            or any(k.startswith('PG') for k in os.environ)):
        raise ValueError('Invalid explicit PostgreSQL configuration')
    if url.host != '51.161.115.37' and not url.host.lower().endswith('.neon.tech'):
        raise ValueError('Unapproved database host')
    if any(os.getenv(k) for k in ('SSL_CERT_FILE','SSL_CERT_DIR','OPENSSL_CONF')):
        raise ValueError('Implicit trust override prohibited')
    if url.host == '51.161.115.37' and (url.port or 5432) != 5432:
        raise ValueError('Unexpected target port')
    if url.host == '51.161.115.37' and (url.database != 'didm_automation_db' or url.username != 'didm_automation_user'):
        raise ValueError('Unexpected target identity')
    args = dict(url.query)
    allowed = {'sslmode','sslrootcert','channel_binding','require_auth','gssencmode','connect_timeout','application_name'}
    if set(args) - allowed or any(not isinstance(v,str) for v in args.values()):
        raise ValueError('Unsupported connection parameters')
    for key, expected in {'sslmode':'verify-full', 'channel_binding':'require',
                          'require_auth':'scram-sha-256','gssencmode':'disable'}.items():
        if args.get(key, expected) != expected:
            raise ValueError('Mandatory verified TLS/SCRAM policy')
        args[key] = expected
    root = os.getenv('DB_SSL_ROOT_CERT') or args.get('sslrootcert','system')
    args.update(selfhost_connect_args(url, root=root))
    root = args.get('sslrootcert', root)
    if root != 'system':
        path = Path(root)
        if not path.is_absolute():
            path = Path(__file__).resolve().parents[1] / path
        if not path.is_file():
            raise ValueError('Approved CA file unavailable in runtime')
        root = str(path)
    elif pq.version() < 170000:
        raise ValueError('System trust requires supported libpq')
    args['sslrootcert'] = root
    timeout = int(os.getenv('DB_CONNECT_TIMEOUT', args.get('connect_timeout','5')))
    size = int(os.getenv('DB_POOL_SIZE','2'))
    overflow = int(os.getenv('DB_MAX_OVERFLOW','0'))
    pool_timeout = int(os.getenv('DB_POOL_TIMEOUT','5'))
    if not (1 <= timeout <= 10 and 1 <= size <= 12 and overflow == 0 and 1 <= pool_timeout <= 10):
        raise ValueError('Unbounded connection configuration prohibited')
    args['connect_timeout'] = str(timeout)
    args.setdefault('application_name','didm-vercel-db-cutover')
    conninfo_to_dict('', **args)
    if readonly_probe:
        args.update(connect_timeout='10')
        attempts = 0
        def creator():
            nonlocal attempts
            attempts += 1
            if attempts > 1:
                raise RuntimeError('Second connection prohibited')
            return psycopg.connect(host=url.host,port=url.port or 5432,dbname=url.database,
                                   user=url.username,password=url.password,**args)
        engine = create_engine('postgresql+psycopg://',creator=creator,poolclass=NullPool,
                               pool_pre_ping=False,hide_parameters=True)

        @event.listens_for(engine, 'begin')
        def readonly_transaction(connection):
            # Poolers may reject startup options. Set policy before the first
            # application statement, within each transaction instead.
            connection.exec_driver_sql('SET TRANSACTION READ ONLY')
            for setting, value in (
                ('statement_timeout', '5000'), ('lock_timeout', '1000'),
                ('idle_in_transaction_session_timeout', '10000'),
                ('transaction_timeout', '30000'), ('search_path', 'pg_catalog'),
            ):
                connection.exec_driver_sql(f"SET LOCAL {setting} TO '{value}'")

        return engine
    return create_engine(url.set(query={}), connect_args=args, pool_size=size,
        max_overflow=0,pool_timeout=pool_timeout,pool_recycle=1800,pool_pre_ping=True,hide_parameters=True)
