"""Isolated browser-test fixture. Run as python -m tests.browser_server."""
import os
from unittest.mock import patch
import uvicorn

from backend.reports import Assessment


def fixture(reading):
    return Assessment(summary="Water sample for browser verification.",
                      observations=[f"TDS measurement: {reading['tds']} mg/L."],
                      follow_up="Compare with the next sample."), "browser-test-fixture"


if __name__ == "__main__":
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
    os.environ["SENSOR_URL"] = ""
    os.environ["SENSOR_OWNER_EMAIL"] = os.environ["TEST_SENSOR_OWNER_EMAIL"]
    os.environ["SENSOR_INGEST_TOKEN"] = os.environ["TEST_SENSOR_INGEST_TOKEN"]
    with patch("backend.reports.generate", fixture):
        uvicorn.run("backend.main:app", host="127.0.0.1", port=8012)

