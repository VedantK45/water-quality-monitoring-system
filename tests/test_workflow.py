"""Run against a separate PostgreSQL database with TEST_DATABASE_URL set."""
import json
import os
import secrets
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.auth import secret
from backend.core import database, invite, migrate
from backend.main import app
from backend.monitor import Sample, acquire
from backend.reports import Assessment, process_one, tick


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.getenv("TEST_DATABASE_URL"):
            raise unittest.SkipTest("Set TEST_DATABASE_URL to an isolated test database.")
        cls.config = patch.dict(os.environ, {"DATABASE_URL": os.environ["TEST_DATABASE_URL"],
                                             "JWT_SECRET": secrets.token_urlsafe(48),
                                             "COOKIE_SECURE": "false"})
        cls.config.start()
        migrate()
        secret()

    @classmethod
    def tearDownClass(cls):
        cls.config.stop()

    def setUp(self):
        self.client = TestClient(app)
        self.email = uuid4().hex + "@example.test"
        self.password = secrets.token_urlsafe(24)
        self.credentials = {"email": self.email, "password": self.password}
        self.sensor_token = secrets.token_urlsafe(32)
        config = patch.dict(os.environ, {"SENSOR_OWNER_EMAIL": self.email, "SENSOR_URL": "",
                                         "SENSOR_INGEST_TOKEN": self.sensor_token})
        config.start()
        self.addCleanup(config.stop)
        code = invite(self.email)
        result = self.client.post("/api/v1/auth/enroll", json={**self.credentials, "invitation": code})
        self.assertEqual(result.status_code, 201)
        self.assertEqual(self.client.post("/api/v1/auth/enroll", json={**self.credentials, "invitation": code}).status_code, 400)
        result = self.client.post("/api/v1/auth/login", json=self.credentials)
        self.header = {"Authorization": "Bearer " + result.json()["token"]}
        with database() as cur:
            cur.execute("SELECT id FROM accounts WHERE email=%s", (self.email,))
            self.owner = cur.fetchone()["id"]

    def tearDown(self):
        with database() as cur:
            for table in ("sessions", "readings", "monitors"):
                cur.execute(f"DELETE FROM {table} WHERE owner=%s", (self.owner,))
            cur.execute("DELETE FROM accounts WHERE id=%s", (self.owner,))
        self.client.close()

    def test_session_and_ownership(self):
        self.assertEqual(self.client.get("/api/v1/dashboard").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/dashboard", headers=self.header).status_code, 200)
        other = uuid4()
        with database() as cur:
            cur.execute("INSERT INTO accounts VALUES (%s,%s,'unused')", (other, uuid4().hex+"@example.test"))
            cur.execute("INSERT INTO monitors(owner) VALUES (%s)", (other,))
            cur.execute("""INSERT INTO readings(id,owner,source,simulated,sample_id,measured_at,tds,turbidity,temperature,status)
                         VALUES (%s,%s,'s',false,'a',now(),1,1,22,'ready') RETURNING id""", (uuid4(), other))
            foreign_id = cur.fetchone()["id"]
        try:
            self.assertEqual(self.client.get(f"/api/v1/reports/{foreign_id}", headers=self.header).status_code,404)
            self.assertEqual(self.client.get(f"/api/v1/reports/{foreign_id}/pdf", headers=self.header).status_code,404)
            self.assertEqual(self.client.get("/api/v1/reports", headers=self.header).json()["total"],0)
        finally:
            with database() as cur:
                for table in ("readings","monitors"):
                    cur.execute(f"DELETE FROM {table} WHERE owner=%s",(other,))
                cur.execute("DELETE FROM accounts WHERE id=%s",(other,))
        fresh = self.client.post("/api/v1/auth/refresh").json()["token"]
        self.assertEqual(self.client.get("/api/v1/dashboard",headers=self.header).status_code,401)
        self.client.post("/api/v1/auth/logout")
        self.assertEqual(self.client.get("/api/v1/dashboard",headers={"Authorization":"Bearer "+fresh}).status_code,401)

    def test_sample_through_report_and_history(self):
        now = datetime.now(UTC)
        sample = Sample(sample_id="abc", measured_at=now, tds=320.5, turbidity=2.4, temperature=24.8)
        pull_config = patch.dict(os.environ, {"SENSOR_URL": "https://sensor.example.test/latest"})
        pull_config.start()
        self.addCleanup(pull_config.stop)
        sensor_request = httpx.Request("GET", "https://sensor.example.test/latest")
        sensor_response = httpx.Response(200, request=sensor_request, content=sample.model_dump_json())
        with patch("backend.monitor.httpx.get", return_value=sensor_response) as sensor:
            self.client.post("/api/v1/refresh",headers=self.header).raise_for_status()
            self.client.post("/api/v1/refresh",headers=self.header).raise_for_status()
        self.assertEqual(sensor.call_count, 2)
        self.assertEqual(sensor.call_args.args, (str(sensor_request.url),))
        dash=self.client.get("/api/v1/dashboard",headers=self.header).json()
        self.assertEqual(len(dash["trend"]),1)
        self.assertAlmostEqual((datetime.fromisoformat(dash["next_fetch"])-now).total_seconds(),3600,delta=5)
        rid=dash["latest"]["id"]
        with patch.dict(os.environ,{"GROQ_API_KEY":""}):
            self.assertTrue(process_one())
        self.assertEqual(self.client.get(f"/api/v1/reports/{rid}",headers=self.header).json()["status"],"failed")
        self.client.post(f"/api/v1/reports/{rid}/retry",headers=self.header).raise_for_status()
        content=Assessment(summary="Water sample for testing.",observations=["Three measurements received."],follow_up="Obtain further samples.")
        answer=httpx.Response(200,request=httpx.Request("POST","https://example.test"),json={"choices":[{"message":{"content":content.model_dump_json()}}]})
        with patch.dict(os.environ,{"GROQ_API_KEY":"test"}), patch("backend.reports.httpx.post",return_value=answer) as provider:
            self.assertTrue(process_one())
        evidence = provider.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertEqual(set(json.loads(evidence)), {"tds", "turbidity", "temperature", "measured_at"})
        history=self.client.get("/api/v1/reports",headers=self.header).json()
        self.assertEqual(history["total"],1)
        self.assertEqual(history["items"][0]["id"],rid)
        self.assertIsNotNone(history["items"][0]["generated_at"])
        pdf = self.client.get(f"/api/v1/reports/{rid}/pdf", headers=self.header)
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.headers["content-type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        older=sample.model_copy(update={"sample_id":"older","measured_at":now-timedelta(hours=2)})
        with database() as cur:
            cur.execute("UPDATE monitors SET next_fetch=now()-interval '1 second' WHERE owner=%s",(self.owner,))
        with patch("backend.monitor.fetch_sensor",return_value=older),patch.dict(os.environ,{"GROQ_API_KEY":""}):
            tick()
        self.assertEqual(self.client.get("/api/v1/dashboard",headers=self.header).json()["latest"]["id"],rid)
        with patch("backend.monitor.fetch_sensor",side_effect=httpx.ConnectError("offline")):
            self.assertEqual(acquire(self.owner),"failed")
        self.assertEqual(self.client.get(f"/api/v1/reports/{rid}",headers=self.header).json()["report"],content.model_dump())

    def test_push_ingestion_and_measurement_date(self):
        url = "/api/v1/sensor/readings"
        sample = {"tds": 100, "turbidity": 1.5, "temperature": 10.8}
        sensor_header = {"Authorization": f"Bearer {self.sensor_token}"}
        self.assertEqual(self.client.post(url, json=sample, headers=self.header).status_code, 401)
        accepted = self.client.post(url, json=sample, headers=sensor_header)
        self.assertEqual(accepted.status_code, 201)
        reading_id = accepted.json()["id"]
        self.assertEqual(self.client.post("/api/v1/refresh", headers=self.header).json()["status"], "stored_only")
        latest = self.client.get("/api/v1/dashboard", headers=self.header).json()["latest"]
        self.assertEqual(latest["id"], reading_id)
        self.assertEqual({key: latest[key] for key in sample}, sample)
        self.assertEqual(latest["status"], "pending")
        self.assertEqual(self.client.get(f"/api/v1/reports/{reading_id}/pdf", headers=self.header).status_code, 409)
        prior = {**sample, "sample_id": "before-midnight", "measured_at": "2025-12-10T18:29:59Z"}
        boundary = {**sample, "sample_id": "at-midnight", "measured_at": "2025-12-10T18:30:00Z"}
        self.client.post(url, json=prior, headers=sensor_header).raise_for_status()
        saved = self.client.post(url, json=boundary, headers=sensor_header)
        self.assertEqual(saved.status_code, 201)
        repeated = self.client.post(url, json=boundary, headers=sensor_header)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["id"], saved.json()["id"])
        results = self.client.get("/api/v1/reports?date=2025-12-11", headers=self.header).json()
        self.assertEqual([row["id"] for row in results["items"]], [saved.json()["id"]])
        self.assertEqual(results["total"], 1)

    def test_validation(self):
        with self.assertRaises(ValidationError):
            Sample(measured_at="2026-12-11T08:00:00",tds=-1,turbidity=0,temperature=20)
        with self.assertRaises(ValidationError):
            Assessment.model_validate({"summary":"missing fields"})

if __name__ == "__main__":
    unittest.main()

