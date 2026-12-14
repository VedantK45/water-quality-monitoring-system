import os
import secrets
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .core import database, digest


class Sample(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    tds: float = Field(ge=0, strict=True)
    turbidity: float = Field(ge=0, strict=True)
    temperature: float = Field(strict=True)
    sample_id: str | None = Field(None, min_length=1, max_length=160)
    measured_at: AwareDatetime | None = None


def sensor_owner():
    return os.getenv("SENSOR_OWNER_EMAIL", "").strip().lower()


def sensor_url():
    return os.getenv("SENSOR_URL", "").strip()


def ingest_enabled():
    return bool(sensor_owner() and os.getenv("SENSOR_INGEST_TOKEN", "").strip())


def valid_sensor_token(token):
    return secrets.compare_digest(digest(token), digest(os.environ["SENSOR_INGEST_TOKEN"].strip()))


def fetch_sensor(url):
    token = os.getenv("SENSOR_BEARER_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = httpx.get(url, headers=headers, timeout=8)
    response.raise_for_status()
    return Sample.model_validate_json(response.content)


def store_sample(cur, owner, source, sample):
    reading_id = uuid4()
    measured_at = sample.measured_at or datetime.now(UTC)
    sample_id = sample.sample_id
    if sample_id is None:
        sample_id = sample.measured_at.astimezone(UTC).isoformat() if sample.measured_at else str(reading_id)
    cur.execute("""INSERT INTO readings(id,owner,source,simulated,sample_id,measured_at,tds,turbidity,temperature)
                   VALUES (%s,%s,%s,false,%s,%s,%s,%s,%s)
                   ON CONFLICT(owner,source,sample_id) DO NOTHING RETURNING id,measured_at""",
                (reading_id, owner, source, sample_id, measured_at, sample.tds, sample.turbidity, sample.temperature))
    row = cur.fetchone()
    if row:
        return {**row, "status": "stored"}
    cur.execute("SELECT id,measured_at FROM readings WHERE owner=%s AND source=%s AND sample_id=%s",
                (owner, source, sample_id))
    return {**cur.fetchone(), "status": "duplicate"}


def ingest(sample):
    with database() as cur:
        cur.execute("SELECT id FROM accounts WHERE email=%s", (sensor_owner(),))
        account = cur.fetchone()
        if account:
            return store_sample(cur, account["id"], digest("sensor-push"), sample)
    return None


def acquire(owner, scheduled=False):
    url = sensor_url()
    if not url or not sensor_owner():
        return "stored_only"
    with database() as cur:
        cur.execute("""SELECT m.next_fetch<=now() AS due FROM monitors m JOIN accounts a ON a.id=m.owner
                       WHERE m.owner=%s AND a.email=%s FOR UPDATE OF m SKIP LOCKED""",
                    (owner, sensor_owner()))
        monitor = cur.fetchone()
        if monitor is None:
            cur.execute("SELECT 1 FROM accounts WHERE id=%s AND email=%s", (owner, sensor_owner()))
            return "busy" if cur.fetchone() else "stored_only"
        if scheduled and not monitor["due"]:
            return "busy"
        try:
            sample = fetch_sensor(url)
        except (httpx.HTTPError, ValueError):
            cur.execute("""UPDATE monitors SET fetch_error='Sensor unavailable or invalid response.',
                        next_fetch=clock_timestamp()+interval '1 hour' WHERE owner=%s""", (owner,))
            return "failed"
        store_sample(cur, owner, digest(url), sample)
        cur.execute("UPDATE monitors SET fetch_error=NULL,next_fetch=clock_timestamp()+interval '1 hour' WHERE owner=%s",
                    (owner,))
    return "ok"


def due_owner():
    if not sensor_url() or not sensor_owner():
        return None
    with database() as cur:
        cur.execute("""UPDATE monitors m SET next_fetch=now(),fetch_error=NULL
                       FROM accounts a WHERE a.id=m.owner AND a.email=%s AND m.next_fetch IS NULL""",
                    (sensor_owner(),))
        cur.execute("""SELECT m.owner FROM monitors m JOIN accounts a ON a.id=m.owner
                       WHERE a.email=%s AND m.next_fetch<=now()""", (sensor_owner(),))
        row = cur.fetchone()
        return row["owner"] if row else None
