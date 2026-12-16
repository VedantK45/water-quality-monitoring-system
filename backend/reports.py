import json
import logging
import os
from zoneinfo import ZoneInfo
from datetime import timedelta
from statistics import mean, stdev
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .core import database

log = logging.getLogger(__name__)

PROMPT_VERSION = "minute-wastewater-v1"
IST = "Asia/Kolkata"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

# Wait after the hour closes so delayed sensor uploads can arrive.
REPORT_GRACE_SECONDS = 30

# Retry and worker recovery settings.
MAX_ATTEMPTS = 3
CLAIM_TIMEOUT_MINUTES = 5

IST_ZONE = ZoneInfo("Asia/Kolkata")


def to_ist(value):
    """Convert database timestamps to Asia/Kolkata."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo("UTC"))

    return value.astimezone(IST_ZONE)


class Assessment(BaseModel):
    """Structured response expected from the wastewater analysis model."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=2500)
    observations: list[str] = Field(min_length=1, max_length=6)
    recommendations: list[str] = Field(min_length=1, max_length=6)
    follow_up: str = Field(min_length=1, max_length=1800)


# ---------------------------------------------------------
# 1. STATISTICAL ANALYSIS
# ---------------------------------------------------------

def calculate_statistics(readings):
    """Calculate statistics from every reading in one hourly window."""

    if not readings:
        raise ValueError("No sensor readings available for analysis.")

    result = {}

    for parameter in ("tds", "turbidity", "temperature"):
        values = [float(reading[parameter]) for reading in readings]

        if not values:
            continue

        result[parameter] = {
            "average": round(mean(values), 2),
            "minimum": round(min(values), 2),
            "maximum": round(max(values), 2),
            "standard_deviation": (
                round(stdev(values), 2) if len(values) > 1 else 0
            ),
        }

    return result


# ---------------------------------------------------------
# 2. GROQ AI ANALYSIS
# ---------------------------------------------------------

def generate_hourly_report(readings, statistics, window_start, window_end):
    """Generate one consolidated AI assessment for a completed one minute window."""

    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GROQ_API_KEY is not configured.")

    # Use a currently configured model from .env. The fallback is the
    # model that was successfully checked during the previous setup.
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
    if not model:
        raise RuntimeError("GROQ_MODEL is empty.")

    process_type = os.getenv(
        "WASTEWATER_PROCESS",
        "Industrial wastewater treatment plant (ETP)",
    ).strip()

    serializable_readings = []
    for reading in readings:
        serializable_readings.append({
            "measured_at": to_ist(reading["measured_at"]).isoformat(),
            "tds": float(reading["tds"]),
            "turbidity": float(reading["turbidity"]),
            "temperature": float(reading["temperature"])
        })

    evidence = {
        "reporting_period": {
        "start": to_ist(window_start).isoformat(),
        "end": to_ist(window_end).isoformat(),
        "timezone": "Asia/Kolkata"
    },
        "wastewater_process": process_type,
        "sample_count": len(readings),
        "statistics": statistics,
        "readings": serializable_readings,
    }

    system_prompt = """
You are a senior wastewater treatment process analyst preparing an
one minute operational report for a plant operator.

WASTEWATER PROCESS:
{{PROCESS_TYPE}}

MEASURED PARAMETERS:
- TDS: mg/L
- Turbidity: NTU
- Temperature: degrees Celsius

PURPOSE:
Interpret the actual one minute wastewater measurements and provide
specific, evidence-based observations and operational actions.
This is an operational monitoring report, not a regulatory compliance
certificate.

1. EXECUTIVE SUMMARY
- Describe the overall behaviour during this reporting minute.
- Include actual averages and meaningful minimum-to-maximum changes.
- State whether parameters increased, decreased, remained stable or
  fluctuated.
- Explain operational significance without overstating certainty.

2. OBSERVATIONS
Provide 3–6 distinct observations specific to the supplied data.
For each observation:
- Identify the measured pattern and quote relevant values.
- Explain its possible relevance to wastewater characteristics or
  treatment performance.
- Clearly distinguish measured evidence from possible explanations.

Consider these interpretations only when supported by the readings:
- Rising TDS may indicate a change in dissolved-solids loading,
  influent composition or a more concentrated wastewater input.
- Rising turbidity may indicate increased suspended-particle loading,
  solids carryover or a change in clarification/filtration performance.
- Falling turbidity does not by itself prove treatment improvement.
- Repeated turbidity fluctuations may warrant checking mixing,
  intermittent inflow, sampling consistency or sensor behaviour.
- Temperature changes may be associated with influent variation,
  industrial discharge or ambient/process conditions.
- Simultaneous changes may indicate a common influent or process event,
  but do not prove its cause.

3. RECOMMENDATIONS
Provide 3–6 practical, prioritised actions directly linked to the
observations. Avoid generic advice.
Examples:
- If TDS rises, compare upstream/inlet readings, review production or
  discharge records, and check equalization conditions if present.
- If turbidity rises, inspect settling/clarification performance,
  possible solids carryover and downstream filtration if installed.
- If readings oscillate, compare with a grab sample, inspect probe
  fouling/calibration, and review mixing or pump cycles.
- If temperature changes, check for intermittent hot wastewater inputs
  and compare with process operating records.

Do not assume that the plant has any particular treatment unit.
Use conditional language where plant configuration is unknown.

4. FOLLOW-UP
Give a concise plan for the next one minute monitoring period. Specify:
- Which parameter or pattern should be watched.
- What change should trigger an operator investigation.
- Which additional measurement, grab sample or plant log could help
  confirm the suspected cause.

STRICT EVIDENCE RULES:
- Use only supplied readings, timestamps and calculated statistics.
- Do not invent operational events, dosing, equipment, treatment
  stages or plant conditions.
- Do not infer COD, BOD, pH, dissolved oxygen, pathogens or parameters
  that have not been measured.
- Do not claim regulatory compliance or drinking-water safety.
- Do not call a value high, low, acceptable or abnormal without a
  supplied plant-specific baseline or applicable reference limit.
- Do not treat low standard deviation as proof of good treatment.
- Do not mistake a repeated synthetic-looking pattern for a real
  process event; describe the pattern and recommend verification.
- If the data cannot establish a cause, say so explicitly.
- Avoid repeating the same recommendation in multiple sections.
- Use concise, professional language suitable for an ETP/STP operator.
- Every point must refer to this reporting period's actual data.
- Never invent numerical alarm thresholds, acceptable ranges,
  trigger values or operational setpoints.
- Only use numerical thresholds when explicitly supplied by the
  plant operator or provided in the evidence.
- When no plant-specific threshold is available, recommend
  monitoring relative changes and comparing against historical
  baselines or approved operating limits.
- Do not describe a reading as exceeding a limit unless that
  limit is explicitly provided.

Return valid JSON with exactly these fields:
{
  "summary": "string",
  "observations": ["string"],
  "recommendations": ["string"],
  "follow_up": "string"
}
""".replace("{{PROCESS_TYPE}}", process_type)

    response = httpx.post(
        GROQ_URL,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        timeout=60,
        json={
            "model": model,
            "temperature": 0.2,
            "max_completion_tokens": 2200,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(evidence)},
            ],
        },
    )

    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        # Keep the API's useful error detail in the worker log/database.
        detail = exc.response.text[:1200]
        raise RuntimeError(
            f"Groq API returned HTTP {exc.response.status_code}: {detail}"
        ) from exc

    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Groq returned an unexpected response format.") from exc

    assessment = Assessment.model_validate_json(content)
    return assessment, model


# ---------------------------------------------------------
# 3. IDENTIFY COMPLETED HOURLY WINDOWS
# ---------------------------------------------------------

def enqueue_completed_hours():
    """
    Find completed clock-hour windows in Asia/Kolkata.

    A report job is inserted once per owner, source and window.
    The 30-second grace period allows delayed readings to arrive.
    """

    grace = f"{REPORT_GRACE_SECONDS} seconds"

    with database() as cur:
        cur.execute(
            """
            SELECT
                owner,
                source,
                date_trunc(
                    'minute',
                    measured_at AT TIME ZONE 'Asia/Kolkata'
                ) AT TIME ZONE 'Asia/Kolkata' AS window_start
            FROM readings
            WHERE simulated = FALSE
            GROUP BY owner, source, window_start
            HAVING
                (
                    date_trunc(
                        'minute',
                        measured_at AT TIME ZONE 'Asia/Kolkata'
                    ) AT TIME ZONE 'Asia/Kolkata'
                    + interval '1 minute'
                ) <= now() - (%s * interval '1 second')
            ORDER BY window_start ASC
            """,
            (REPORT_GRACE_SECONDS,),
        )

        candidates = cur.fetchall()

        for candidate in candidates:
            window_start = candidate["window_start"]
            window_end = window_start + timedelta(minutes=1)

            cur.execute(
                """
                INSERT INTO hourly_reports (
                    id,
                    owner,
                    source,
                    window_start,
                    window_end,
                    status,
                    retry_at
                )
                VALUES (%s, %s, %s, %s, %s, 'pending', now())
                ON CONFLICT (owner, source, window_start,window_end)
                DO NOTHING
                """,
                (
                    uuid4(),
                    candidate["owner"],
                    candidate["source"],
                    window_start,
                    window_end,
                ),
            )

    return len(candidates)


# ---------------------------------------------------------
# 4. CLAIM ONE REPORT JOB
# ---------------------------------------------------------

def claim_report():
    """Atomically claim one pending report or recover an abandoned job."""

    with database() as cur:
        cur.execute(
            """
            UPDATE hourly_reports
            SET
                status = 'failed',
                error = 'Worker stopped after maximum attempts.',
                claimed_at = NULL
            WHERE status = 'generating'
              AND claimed_at < now() - (%s * interval '1 minute')
              AND attempts >= %s
            """,
            (CLAIM_TIMEOUT_MINUTES, MAX_ATTEMPTS),
        )

        cur.execute(
            """
            UPDATE hourly_reports
            SET
                status = 'generating',
                attempts = attempts + 1,
                claimed_at = now(),
                error = NULL
            WHERE id = (
                SELECT id
                FROM hourly_reports
                WHERE (
                    status = 'pending'
                    AND retry_at <= now()
                    AND window_end <= now() - (%s * interval '1 second')
                    AND attempts < %s
                )
                OR (
                    status = 'generating'
                    AND claimed_at < now() - (%s * interval '1 minute')
                    AND attempts < %s
                )
                ORDER BY window_start ASC
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            )
            RETURNING *
            """,
            (
                REPORT_GRACE_SECONDS,
                MAX_ATTEMPTS,
                CLAIM_TIMEOUT_MINUTES,
                MAX_ATTEMPTS,
            ),
        )

        return cur.fetchone()


# ---------------------------------------------------------
# 5. FETCH ALL READINGS FOR THE CLAIMED HOUR
# ---------------------------------------------------------

def fetch_hourly_readings(job):
    """Fetch all real sensor readings in [window_start, window_end)."""

    with database() as cur:
        cur.execute(
            """
            SELECT
                measured_at,
                tds,
                turbidity,
                temperature
            FROM readings
            WHERE owner = %s
              AND source = %s
              AND simulated = FALSE
              AND measured_at >= %s
              AND measured_at < %s
            ORDER BY measured_at ASC
            """,
            (
                job["owner"],
                job["source"],
                job["window_start"],
                job["window_end"],
            ),
        )
        return cur.fetchall()


# ---------------------------------------------------------
# 6. SAVE SUCCESSFUL REPORT
# ---------------------------------------------------------

def save_success(job, assessment, statistics, sample_count, model):
    """Persist the validated AI assessment and completion timestamp."""

    report = {
        **assessment.model_dump(),
        "_prompt_version": PROMPT_VERSION,
    }

    with database() as cur:
        cur.execute(
            """
            UPDATE hourly_reports
            SET
                status = 'ready',
                sample_count = %s,
                statistics = %s,
                report = %s,
                model = %s,
                generated_at = now(),
                claimed_at = NULL,
                error = NULL
            WHERE id = %s
              AND status = 'generating'
            """,
            (
                sample_count,
                Jsonb(statistics),
                Jsonb(report),
                model,
                job["id"],
            ),
        )

        if cur.rowcount != 1:
            raise RuntimeError("Report claim was lost before saving.")


# ---------------------------------------------------------
# 7. HANDLE FAILED REPORTS
# ---------------------------------------------------------

def save_failure(job, exc):
    """Record failure and schedule a retry for transient errors."""

    attempts = job["attempts"]

    transient = (
        isinstance(exc, (httpx.TimeoutException, httpx.NetworkError))
        or (
            isinstance(exc, httpx.HTTPStatusError)
            and (
                exc.response.status_code == 429
                or exc.response.status_code >= 500
            )
        )
    )

    retry = transient and attempts < MAX_ATTEMPTS

    if isinstance(exc, RuntimeError):
        message = str(exc)[:1200]
    elif isinstance(exc, httpx.HTTPStatusError):
        message = (
            f"Groq API returned HTTP {exc.response.status_code}: "
            f"{exc.response.text[:900]}"
        )
    else:
        message = (
            f"Hourly AI report generation failed: {type(exc).__name__}. "
            "Check server logs."
        )

    with database() as cur:
        cur.execute(
            """
            UPDATE hourly_reports
            SET
                status = %s,
                error = %s,
                retry_at = now() + (%s * interval '1 second'),
                claimed_at = NULL
            WHERE id = %s
              AND status = 'generating'
            """,
            (
                "pending" if retry else "failed",
                message,
                5 ** attempts,
                job["id"],
            ),
        )

    log.warning(
        "Hourly report %s failed on attempt %s (%s): %s",
        job["id"],
        attempts,
        type(exc).__name__,
        message,
    )


# ---------------------------------------------------------
# 8. PROCESS ONE HOURLY REPORT
# ---------------------------------------------------------

def process_one_hourly_report():
    """Claim, analyse and save at most one hourly report."""

    job = claim_report()
    if not job:
        return False

    try:
        readings = fetch_hourly_readings(job)

        if not readings:
            raise RuntimeError(
                "No readings found for this reporting period."
            )

        statistics = calculate_statistics(readings)

        assessment, model = generate_hourly_report(
            readings,
            statistics,
            job["window_start"],
            job["window_end"],
        )

        save_success(
            job,
            assessment,
            statistics,
            len(readings),
            model,
        )

        log.info(
            "Hourly report generated: %s | Samples: %s",
            job["id"],
            len(readings),
        )

    except (
        RuntimeError,
        httpx.HTTPError,
        ValidationError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
    ) as exc:
        save_failure(job, exc)

    return True


# ---------------------------------------------------------
# 9. BACKGROUND WORKER ENTRY POINT
# ---------------------------------------------------------

def tick():
    """
    Called by the FastAPI background worker every 2 seconds.

    It enqueues completed hourly windows and processes one report.
    It does not fetch or acquire sensor readings.
    """

    enqueue_completed_hours()
    process_one_hourly_report()
