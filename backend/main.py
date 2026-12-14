import logging
from contextlib import asynccontextmanager
from datetime import date
from threading import Event, Thread
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles

from .auth import bearer, identity, router, secret
from .core import ROOT, database, migrate
from .monitor import Sample, acquire, ingest, ingest_enabled, sensor_owner, sensor_url, valid_sensor_token
from .report_pdf import render_pdf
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
    result = acquire(owner)
    if result == "failed":
        raise HTTPException(502, "The sensor could not provide a valid sample.")
    return {"status": result}


@app.get("/api/v1/reports")
def history(page: int = Query(1, ge=1),
            measured_on: date | None = Query(None, alias="date", description="Measurement date in Asia/Kolkata"),
            owner: UUID = Depends(identity)):
    criteria = "owner=%s AND NOT simulated"
    filters = (owner,)
    if measured_on is not None:
        criteria += """ AND measured_at >= (%s::timestamp AT TIME ZONE 'Asia/Kolkata')
                         AND measured_at < ((%s::date + 1)::timestamp AT TIME ZONE 'Asia/Kolkata')"""
        filters += (measured_on, measured_on)
    with database() as cur:
        cur.execute(f"SELECT count(*) AS total FROM readings WHERE {criteria}", filters)
        total = cur.fetchone()["total"]
        cur.execute(f"""SELECT id,measured_at,generated_at,sample_id,{report_status} AS status FROM readings
                        WHERE {criteria} ORDER BY measured_at DESC,id DESC LIMIT 10 OFFSET %s""",
                    (*filters, (page - 1) * 10))
        return {"total": total, "items": cur.fetchall()}


@app.get("/api/v1/reports/{report_id}")
def detail(report_id: UUID, owner: UUID = Depends(identity)):
    with database() as cur:
        cur.execute(f"SELECT {fields} FROM readings WHERE id=%s AND owner=%s AND NOT simulated", (report_id, owner))
        result = cur.fetchone()
        if not result:
            raise HTTPException(404, "Report unavailable.")
        return result


@app.get("/api/v1/reports/{report_id}/pdf", response_class=Response,
         responses={200: {"content": {"application/pdf": {}}}})
def report_pdf(report_id: UUID, owner: UUID = Depends(identity)):
    reading = detail(report_id, owner)
    if reading["status"] != "ready" or not reading["report"]:
        raise HTTPException(409, "PDF analysis is unavailable for this reading.")
    return Response(render_pdf(reading), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="water-assessment-{report_id}.pdf"',
                             "Cache-Control": "private, no-store"})


@app.post("/api/v1/reports/{report_id}/retry")
def retry(report_id: UUID, owner: UUID = Depends(identity)):
    with database() as cur:
        cur.execute("""UPDATE readings SET status='pending',retry_at=now(),attempts=0,error=NULL
                    WHERE id=%s AND owner=%s AND NOT simulated AND status='failed' RETURNING id""", (report_id, owner))
        if not cur.fetchone():
            raise HTTPException(409, "No failed report to retry.")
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

