import hashlib
import os
import secrets
from contextlib import contextmanager
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=True)


@contextmanager
def database():
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=5) as connection:
        with connection.cursor() as cursor:
            yield cursor


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def migrate():
    with database() as cur:
        cur.execute((ROOT / "backend/schema.sql").read_text())
        cur.execute("""CREATE TABLE IF NOT EXISTS invitations (
            digest text PRIMARY KEY, email text NOT NULL, expires_at timestamptz NOT NULL)""")


def invite(email):
    token = secrets.token_urlsafe(32)
    with database() as cur:
        cur.execute("INSERT INTO invitations VALUES (%s,%s,now()+interval '24 hours')",
                    (digest(token), email.strip().lower()))
    return token

