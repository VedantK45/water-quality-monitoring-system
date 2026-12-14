# Water monitoring application

The simplified release runs React, FastAPI and PostgreSQL on Windows. [README.md](../README.md) contains setup and hardware configuration. The earlier design documents record the original proposal.

## Reading acquisition

- Hardware can POST readings to `/api/v1/sensor/readings` with its bearer credential. The configured sensor owner must have an activated account. In this mode the device controls the hourly cadence.
- FastAPI can alternatively GET readings from `SENSOR_URL`. PostgreSQL stores the next fetch time. The background worker handles overdue fetches and continues when the browser is closed. Manual Refresh fetches immediately in this mode and reloads stored data in push mode.
- Both modes accept TDS in mg/L, turbidity in NTU and temperature in Celsius. The minimum payload is `{"tds":100,"turbidity":1.5,"temperature":10.8}`. Optional `sample_id` or timezone-aware `measured_at` enables replay detection. Otherwise the backend records the receipt time.
- PostgreSQL stores the measurement and pending report state together. The dashboard selects the most recent real measurement by measurement time. A missed fetch preserves the previous reading and its timestamp. Past simulator rows are excluded from current application views.

## Login, reports and history

- Invite-only users sign in with JWTs. The application verifies session and owner before serving readings, history or PDFs.
- A worker sends the stored measurements to Groq, saves the response with its prompt version and records the generation time. The dashboard polls until the corresponding report is available. **Show AI analysis** opens an owner-checked PDF rendered from the saved assessment.
- `GET /api/v1/reports?date=YYYY-MM-DD&page=1` filters by measurement date in Asia/Kolkata. Omitting the date shows all real readings. History is paginated in descending measurement order and includes pending and failed assessments. Existing real readings remain available without exposing older report prose.
- The active OpenAPI contract is available at `/docs`. `GET /api/v1/reports/{id}` returns the reading and its assessment, and `GET /api/v1/reports/{id}/pdf` serves the PDF.

## Verification

| Change | Command or check | Result |
|---|---|---|
| Three-parameter acquisition and legacy schema compatibility | Load the original schema and run `python -m unittest discover -s tests -v` against isolated PostgreSQL. | Four tests passed, including owner access, hourly scheduling, replay handling and the IST date boundary. |
| PDF and date-filtered history | Run `npm run build` and `node tests/workflow.mjs` in frontend, with Chrome and a test-only Groq response. Render one generated PDF with `pdftoppm`. | Build and Chrome workflow passed. The rendered PDF showed all three readings, both timestamps and the saved assessment. |

Live hardware and a live Groq response remain unverified.
