"""Small DB-API bridge for local SQLite and hosted PostgreSQL."""

import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from config import DATA_DIR


AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS codes (email TEXT PRIMARY KEY, digest TEXT, issued BIGINT, attempts INTEGER);
CREATE TABLE IF NOT EXISTS mail_budget (issued BIGINT);
CREATE TABLE IF NOT EXISTS profiles (email TEXT PRIMARY KEY, styles TEXT);
CREATE TABLE IF NOT EXISTS profile_names (email TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (digest TEXT PRIMARY KEY, email TEXT, expires BIGINT);
CREATE TABLE IF NOT EXISTS passwords (email TEXT PRIMARY KEY, salt TEXT NOT NULL, digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_attempts (email TEXT PRIMARY KEY, started BIGINT, attempts INTEGER);
CREATE TABLE IF NOT EXISTS snaps (result_id TEXT PRIMARY KEY, email TEXT, created BIGINT);
CREATE TABLE IF NOT EXISTS snap_clothes (result_id TEXT PRIMARY KEY, clothes_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fittings (result_id TEXT PRIMARY KEY, email TEXT, created BIGINT);
CREATE TABLE IF NOT EXISTS snap_ratings (result_id TEXT NOT NULL, user_key TEXT NOT NULL, rating INTEGER NOT NULL, PRIMARY KEY (result_id, user_key));
"""

WARDROBE_SCHEMA = """
CREATE TABLE IF NOT EXISTS clothes (
 id TEXT PRIMARY KEY, public INTEGER NOT NULL, metadata TEXT NOT NULL,
 mime TEXT NOT NULL, image BYTEA NOT NULL
);
CREATE TABLE IF NOT EXISTS clothes_comments (
 id TEXT PRIMARY KEY, item_id TEXT NOT NULL, author TEXT NOT NULL,
 text TEXT NOT NULL, created BIGINT NOT NULL
);
"""

# The existing auth routes use SQLite's convenient INSERT OR REPLACE form.
REPLACE_COLUMNS = {
    'codes': ('email', 'digest', 'issued', 'attempts'),
    'passwords': ('email', 'salt', 'digest'),
    'profile_names': ('email', 'name'),
    'snap_clothes': ('result_id', 'clothes_json'),
    'snap_ratings': ('result_id', 'user_key', 'rating'),
}

# ── PostgreSQL connection pool (reused across requests) ──
_pg_pool = None
_pg_pool_lock = threading.Lock()
_pg_schemas_done = set()


def _get_pool():
    global _pg_pool
    if _pg_pool is not None:
        return _pg_pool
    with _pg_pool_lock:
        if _pg_pool is not None:
            return _pg_pool
        from psycopg_pool import ConnectionPool
        url = os.getenv('DATABASE_URL', '').strip()
        # Supabase's shared transaction pooler cannot retain prepared statements.
        _pg_pool = ConnectionPool(
            url, kwargs={'prepare_threshold': None},
            min_size=1, max_size=5, timeout=10, open=True,
        )
        return _pg_pool


class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, query, params=()):
        query = query.strip()
        replace = re.match(r'INSERT OR REPLACE INTO (\w+) VALUES\s*\(', query, re.I)
        if replace:
            table = replace.group(1).lower()
            columns = REPLACE_COLUMNS[table]
            updates = ', '.join(f'{col} = EXCLUDED.{col}' for col in columns[1:])
            query = re.sub(r'INSERT OR REPLACE INTO (\w+) VALUES',
                           f'INSERT INTO {table} ({", ".join(columns)}) VALUES', query, count=1, flags=re.I)
            query += f' ON CONFLICT ({columns[0]}) DO UPDATE SET {updates}'
        elif re.match(r'INSERT OR IGNORE INTO', query, re.I):
            query = re.sub(r'INSERT OR IGNORE INTO', 'INSERT INTO', query, count=1, flags=re.I)
            query += ' ON CONFLICT DO NOTHING'
        # All queries in this project use bound positional parameters.
        query = query.replace('?', '%s')
        return self.connection.execute(query, params)


@contextmanager
def connect(kind):
    url = os.getenv('DATABASE_URL', '').strip()
    if url:
        pool = _get_pool()
        with pool.connection() as connection:
            # Run schema DDL only once per kind per process lifetime
            if kind not in _pg_schemas_done:
                for statement in (AUTH_SCHEMA if kind == 'auth' else WARDROBE_SCHEMA).split(';'):
                    if statement.strip():
                        connection.execute(statement)
                connection.commit()
                _pg_schemas_done.add(kind)
            yield PostgresConnection(connection)
    else:
        path = Path(os.getenv('AUTH_DB_PATH', str(DATA_DIR / 'auth.sqlite3'))) if kind == 'auth' else DATA_DIR / 'wardrobe.sqlite3'
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        try:
            if kind == 'auth':
                connection.executescript(AUTH_SCHEMA)
                with connection:
                    connection.execute('BEGIN IMMEDIATE')
                    yield connection
            else:
                connection.executescript(WARDROBE_SCHEMA)
                with connection:
                    yield connection
        finally:
            connection.close()
