# Current · Water Quality Monitoring System

An invite-only React and TypeScript application with FastAPI, PostgreSQL and Groq. The dashboard tracks real TDS, turbidity and temperature readings. It displays the latest measurement time and its Groq assessment, with **Show AI analysis** opening a PDF. Report History filters by measurement date in Asia/Kolkata.

## Local Windows setup

Install Python 3.11 or newer, Node.js 22.12 or newer, and native PostgreSQL. From the project directory, create a dedicated PostgreSQL database and login. For example, in SQL Shell (psql) as a database administrator:

```sql
CREATE ROLE current_app LOGIN;
\password current_app
CREATE DATABASE current_monitor OWNER current_app;
```

Copy `.env.example` to `.env`. Set DATABASE_URL to your database connection string, for example `postgresql://current_app:URL_ENCODED_PASSWORD@127.0.0.1:5432/current_monitor`. Generate a JWT secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Put it in JWT_SECRET. Set GROQ_API_KEY to your own Groq API key, and GROQ_MODEL to a chat model available to your account that supports JSON output. Keep this file private.

```powershell
.\start.ps1
```

The script installs dependencies in a project virtual environment, builds React, initializes the schema and serves the app at **http://127.0.0.1:8000**. Start it from a normal PowerShell window and leave it running. In a second PowerShell window in this directory, issue an invitation for your email:

```powershell
.\.venv\Scripts\python.exe -m backend.cli invite operator@example.com
```

Open the app, choose **Have an invitation? Activate account**, enter that email, the invitation code and a password of at least 12 characters. Each invitation can be redeemed once within 24 hours. For subsequent starts with dependencies already installed, run `.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`.

## Sensor and report workflow

Set `SENSOR_OWNER_EMAIL` to the activated account that owns the hardware. Choose the mode that matches how the hardware communicates.

- **Hardware sends readings.** Leave `SENSOR_URL` blank and set `SENSOR_INGEST_TOKEN` to a strong random secret shared with the device. Configure the device to send an HTTP POST to `/api/v1/sensor/readings` every hour with `Authorization: Bearer <sensor-token>` and `Content-Type: application/json`. **Manual refresh** reloads the latest stored reading. When the sensor is on another machine, use an application address reachable by the device and send the credential over HTTPS.
- **Hardware serves readings.** Set `SENSOR_URL` to its HTTP GET endpoint and set `SENSOR_BEARER_TOKEN` if the device requires bearer authentication. FastAPI makes the first request when the owner is available, then repeats it hourly while running. **Manual refresh** fetches immediately and restarts the hour. If the sensor request fails, the dashboard keeps the last reading and its original timestamp.

Both modes use this JSON body, with TDS in mg/L, turbidity in NTU and temperature in degrees Celsius.

```json
{"tds":100,"turbidity":1.5,"temperature":10.8}
```

FastAPI timestamps the three-field payload in UTC when received. The sensor may also supply a stable `sample_id` or a timezone-aware `measured_at` so retries and repeated GET responses reuse the existing reading. The POST returns 201 for a newly stored reading or 200 for a recognized replay, with the reading ID and measurement time. Restart FastAPI after changing configuration.

Once a real sample is stored, the report worker sends its three measurements to Groq. The dashboard checks for new readings and report completion every four seconds. Without a working Groq key, readings still appear and a failed assessment offers **Retry report**. An open PDF uses the saved assessment for that reading. History shows both the measurement and generation timestamps and includes readings whose reports are pending or unavailable.

Startup upgrades the existing schema in place. The legacy measurement column becomes optional on upgraded databases so new measurements can omit it while historical values are preserved. Previously stored simulator readings and legacy AI prose are kept in PostgreSQL. The live dashboard and history show real readings, and current PDFs use only three-parameter assessments.

## Development and verification

For hot reload, run the API at port 8000 and use `npm run dev` in frontend. Vite proxies API requests to FastAPI. API documentation is at `/docs`. The backend reads its environment from the project root. PostgreSQL timestamps retain absolute measurement and generation instants.

Use a **dedicated empty test database**. Tests run the worker against pending items and change schedules in this database.

```powershell
$env:TEST_DATABASE_URL = 'postgresql://current_app:URL_ENCODED_PASSWORD@127.0.0.1:5432/current_test'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests cover invitations, session rotation and logout, ownership checks, sensor authentication, replayed samples, scheduling, late data, local-date filtering, provider failure and retry, structured report validation and authorized PDF retrieval. The test provider response is mocked. The normal application calls Groq directly. Numerical quality scoring is deferred.

Local defaults bind to loopback. For hosted use, configure TLS, COOKIE_SECURE=true, sign-in rate limiting at the reverse proxy, database backups and service supervision. Use the same origin for the frontend and API.


### Browser workflow test

Build the frontend first. Set `TEST_DATABASE_URL` to a dedicated test database, `TEST_SENSOR_OWNER_EMAIL` to a new test account address and `TEST_SENSOR_INGEST_TOKEN` to a test sensor secret in both terminals. Set `JWT_SECRET` and `COOKIE_SECURE=false` for the local browser server. Run `python -m tests.browser_server` from the project root. From frontend, run `node tests/workflow.mjs` with the project Python on PATH or set `TEST_PYTHON` to its path. The test uses Chrome (or `CHROME_PATH`), posts to the authenticated endpoint and uses a test-only Groq fixture. It checks enrollment, manual refresh, the PDF viewer, date-filtered history, session restoration, logout and mobile sign-in. Stop the test server when finished.
