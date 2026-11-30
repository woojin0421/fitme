import os
import psycopg
from contextlib import contextmanager

DATABASE_URL = os.getenv('DATABASE_URL')

@contextmanager
def get_db():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not set.")
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
