import json
import logging
import os

import httpx
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .core import database
from .monitor import acquire, due_owner

log = logging.getLogger(__name__)
PROMPT_VERSION = "three-parameter-v1"


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=1, max_length=2500)
    observations: list[str] = Field(min_length=1, max_length=6)
    follow_up: str = Field(min_length=1, max_length=1800)


def generate(row):
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Add GROQ_API_KEY to the server environment, restart, then retry.")
    model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    evidence = {k: row[k] for k in ("tds", "turbidity", "temperature")}
    evidence["measured_at"] = row["measured_at"].isoformat()
    response = httpx.post("https://api.groq.com/openai/v1/chat/completions",
                          headers={"Authorization": "Bearer " + key}, timeout=30,
                          json={"model": model, "temperature": 0.2, "max_tokens": 850,
                                "response_format": {"type": "json_object"},
                                "messages": [{"role": "system", "content":
                                    "Interpret this single water sensor sample. TDS uses mg/L, turbidity NTU, temperature Celsius. "
                                    "Return JSON with summary (string), observations (array of short strings), follow_up (string). "
                                    "No reference limits are configured. Do not infer trends, compliance, a score or drinking safety. "
                                    "Discuss only the supplied parameters. Do not invent facts."},
                                    {"role": "user", "content": json.dumps(evidence)}]})
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    return Assessment.model_validate_json(content), model


def process_one():
    # The row lock is released automatically on rollback or worker disconnect.
    with database() as cur:
        cur.execute("""SELECT id,attempts,measured_at,tds,turbidity,temperature FROM readings
                    WHERE NOT simulated AND status='pending' AND retry_at<=now()
                    ORDER BY retry_at,id LIMIT 1 FOR UPDATE SKIP LOCKED""")
        row = cur.fetchone()
        if not row:
            return False
        attempts = row["attempts"] + 1
        try:
            assessment, model = generate(row)
        except (RuntimeError, httpx.HTTPError, ValidationError, ValueError, KeyError, IndexError, TypeError) as exc:
            transient = isinstance(exc, httpx.RequestError) or (
                isinstance(exc, httpx.HTTPStatusError) and (exc.response.status_code == 429 or exc.response.status_code >= 500))
            retry = transient and attempts < 3
            message = str(exc) if type(exc) is RuntimeError else "Groq could not complete the report. Check the server configuration and retry."
            cur.execute("""UPDATE readings SET status=%s, error=%s, attempts=%s,
                        retry_at=clock_timestamp()+ %s * interval '1 second' WHERE id=%s""",
                        ("pending" if retry else "failed", message, attempts, 5 ** attempts, row["id"]))
            log.warning("Report attempt %s failed for %s (%s)", attempts, row["id"], type(exc).__name__)
        else:
            report = {**assessment.model_dump(), "_prompt_version": PROMPT_VERSION}
            cur.execute("""UPDATE readings SET status='ready', report=%s, generated_at=clock_timestamp(), model=%s,
                        attempts=%s,error=NULL WHERE id=%s""",
                        (Jsonb(report), model, attempts, row["id"]))
    return True


def tick():
    owner = due_owner()
    if owner:
        acquire(owner, scheduled=True)
    process_one()

