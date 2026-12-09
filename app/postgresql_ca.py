"""Explicit, portable CA trust for self-hosted PostgreSQL. No connections/startup."""
import os
from pathlib import Path

import certifi
from sqlalchemy.engine import make_url


def selfhost_connect_args(raw, *, root=None):
    url = make_url(raw)
    # Leave existing Neon transport handling and SQLite completely unchanged.
    if url.get_backend_name() not in {'postgres', 'postgresql'} or not url.host or url.host.lower().endswith('.neon.tech'):
        return {}
    required = {'sslmode': 'verify-full', 'channel_binding': 'require',
                'require_auth': 'scram-sha-256', 'gssencmode': 'disable'}
    if any(url.query.get(key, value) != value for key, value in required.items()):
        raise ValueError('Verified TLS, channel binding and SCRAM are mandatory')
    selected = root if root is not None else (os.getenv('DB_SSL_ROOT_CERT') or url.query.get('sslrootcert'))
    # Translate system/automatic trust into an explicit installed CA file. Keep
    # deliberately supplied private/custom CA files; never fall back on failure.
    if not selected or selected in {'system', 'certifi'}:
        selected = certifi.where()
    if not isinstance(selected, str) or not Path(selected).is_file():
        raise ValueError('Configured PostgreSQL CA bundle is unavailable')
    timeout = int(os.getenv('DB_CONNECT_TIMEOUT') or url.query.get('connect_timeout', '5'))
    if not 1 <= timeout <= 60:
        raise ValueError('Invalid PostgreSQL connection timeout')
    return {**required, 'sslrootcert': selected, 'connect_timeout': str(timeout)}
