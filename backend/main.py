import logging
from contextlib import asynccontextmanager
#from datetime import date
from threading import Event, Thread
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles

from .auth import bearer, identity, router, secret
from .core import ROOT, database, migrate
from .monitor import (
    Sample,
    ingest,
    ingest_enabled,
    sensor_owner,
    sensor_url,
    valid_sensor_token,
)
from .report_pdf import render_hourly_pdf
from .reports import tick

report_status = """CASE WHEN status='ready' AND NOT COALESCE(report ? '_prompt_version', false)
                         THEN 'legacy' ELSE status END"""
fields = f"""id,sample_id,measured_at,tds,turbidity,temperature,{report_status} AS status,generated_at,
             CASE WHEN report ? '_prompt_version' THEN report - '_prompt_version' END AS report,model,error"""

def worker(stop):
    while not stop.is_set():
        try:
            tick()
        except Exception:
            logging.getLogger(__name__).exception("Background cycle failed")
        stop.wait(2)


@asynccontextmanager
async def lifespan(app):
    secret()
    migrate()
    stop = Event()
    thread = Thread(target=worker, args=(stop,), daemon=True)
    thread.start()
    yield
    stop.set()
    thread.join(timeout=2)


app = FastAPI(title="Current · Water Quality Monitor", lifespan=lifespan)
app.include_router(router)


@app.post("/api/v1/sensor/readings", status_code=201)
def sensor_reading(sample: Sample, response: Response, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if not ingest_enabled():
        raise HTTPException(503, "Sensor ingestion is not configured.")
    if not credentials or not valid_sensor_token(credentials.credentials):
        raise HTTPException(401, "Invalid sensor credential.", headers={"WWW-Authenticate": "Bearer"})
    result = ingest(sample)
    if result is None:
        raise HTTPException(503, "The sensor owner has not activated their account.")
    if result["status"] == "duplicate":
        response.status_code = 200
    return result


@app.get("/api/v1/dashboard")
def dashboard(owner: UUID = Depends(identity)):
    with database() as cur:
        cur.execute("""SELECT m.next_fetch,m.fetch_error,a.email FROM monitors m
                       JOIN accounts a ON a.id=m.owner WHERE m.owner=%s""", (owner,))
        state = cur.fetchone()
        pull_enabled = bool(sensor_url() and state["email"] == sensor_owner())
        cur.execute(f"""SELECT {fields} FROM readings WHERE owner=%s AND NOT simulated
                       ORDER BY measured_at DESC,id DESC LIMIT 1""", (owner,))
        latest = cur.fetchone()
        cur.execute("""SELECT measured_at,tds,turbidity,temperature FROM readings
                    WHERE owner=%s AND NOT simulated AND source=(SELECT source FROM readings WHERE id=%s)
                    ORDER BY measured_at DESC,id DESC LIMIT 24""", (owner, latest["id"] if latest else None))
        return {"next_fetch": state["next_fetch"] if pull_enabled else None,
                "fetch_error": state["fetch_error"] if pull_enabled else None,
                "pull_enabled": pull_enabled, "latest": latest, "trend": list(reversed(cur.fetchall()))}


@app.post("/api/v1/refresh")
def manual_refresh(owner: UUID = Depends(identity)):
    return dashboard(owner)


@app.get("/api/v1/hourly-reports")
def hourly_report_history(
    page: int = Query(1, ge=1),
    owner: UUID = Depends(identity)
):
    page_size = 10

    with database() as cur:
        cur.execute("""
            SELECT COUNT(*) AS total
            FROM hourly_reports
            WHERE owner = %s
        """, (owner,))
        total = cur.fetchone()["total"]

        cur.execute("""
            SELECT
                id,
                source,
                window_start,
                window_end,
                sample_count,
                status,
                generated_at,
                error
            FROM hourly_reports
            WHERE owner = %s
            ORDER BY window_start DESC
            LIMIT %s OFFSET %s
        """, (owner, page_size, (page - 1) * page_size))

        items = cur.fetchall()

    return {
        "total": total,
        "page": page,
        "items": items
    }


@app.get("/api/v1/hourly-reports/{report_id}")
def hourly_report_detail(
    report_id: UUID,
    owner: UUID = Depends(identity)
):
    with database() as cur:
        cur.execute("""
            SELECT
                id,
                source,
                window_start,
                window_end,
                sample_count,
                statistics,
                CASE
                    WHEN report ? '_prompt_version'
                    THEN report - '_prompt_version'
                    ELSE report
                END AS report,
                status,
                model,
                generated_at,
                error
            FROM hourly_reports
            WHERE id = %s AND owner = %s
        """, (report_id, owner))

        result = cur.fetchone()

    if not result:
        raise HTTPException(404, "Hourly report unavailable.")

    return result



@app.get(
    "/api/v1/hourly-reports/{report_id}/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}}
)
def hourly_report_pdf(
    report_id: UUID,
    owner: UUID = Depends(identity)
):
    report = hourly_report_detail(report_id, owner)

    if report["status"] != "ready":
        raise HTTPException(409, "Hourly report is not ready.")

    pdf = render_hourly_pdf(report)

    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition":
                f'attachment; filename="hourly-report-{report_id}.pdf"',
            "Cache-Control": "private, no-store"
        }
    )


@app.post("/api/v1/hourly-reports/{report_id}/retry")
def retry_hourly_report(
    report_id: UUID,
    owner: UUID = Depends(identity)
):
    with database() as cur:
        cur.execute("""
            UPDATE hourly_reports
            SET
                status = 'pending',
                retry_at = now(),
                attempts = 0,
                error = NULL,
                claimed_at = NULL
            WHERE id = %s
              AND owner = %s
              AND status = 'failed'
            RETURNING id
        """, (report_id, owner))

        if not cur.fetchone():
            raise HTTPException(
                409,
                "No failed hourly report available to retry."
            )

    return {"status": "pending"}


dist = ROOT / "frontend/dist"
if (dist / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/")
    @app.get("/login")
    @app.get("/dashboard")
    @app.get("/history")
    def interface():
        return FileResponse(dist / "index.html")

