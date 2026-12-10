"""Integration and data-boundary regressions for the extracted dashboards."""
from __future__ import annotations

import base64
import gzip
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import generate_password_hash

from admin_dashboard.app import create_app
from admin_dashboard.collect import atomic_snapshot, collect_traffic, site_files
from admin_dashboard.maintenance import dashboard as maintenance, read_host_snapshot
from admin_dashboard.traffic import _period_bounds, build_snapshot, dashboard, parse_line, read_log_files, read_snapshot


def log_line(path="/", *, when=None, agent="Mozilla/5.0", ip="203.0.113.9", status=200):
    stamp = (when or datetime.now(timezone.utc)).strftime("%d/%b/%Y:%H:%M:%S %z")
    return f'{ip} - - [{stamp}] "GET {path} HTTP/1.1" {status} 100 "https://example.org/search?q=private" "{agent}"\n'


class TrafficTests(unittest.TestCase):
    def test_apache_formats_and_query_privacy(self):
        line = log_line("/?token=secret")
        for record in (line, "jimzpage.com:443 " + line):
            event = parse_line(record)
            self.assertEqual(event["path"], "/")
            self.assertEqual(event["referrer_domain"], "example.org")
            self.assertNotIn("secret", json.dumps(event))

    def test_jimzpage_classification(self):
        cases = [("/", "Mozilla/5.0", 200, "visitor_page"),
                 ("/index.html", "Mozilla/5.0", 200, "visitor_page"),
                 ("/assets/professional/resume.docx", "Mozilla/5.0", 200, "visitor_action"),
                 ("/assets/professional/intro.mp4", "Mozilla/5.0", 206, "static"),
                 ("/admin/traffic", "Mozilla/5.0", 200, "administrator"),
                 ("/", "Googlebot", 200, "known_bot"),
                 ("/.env", "Mozilla/5.0", 404, "likely_automated"),
                 ("/", "JimzPage-Monitor/1.0", 200, "known_bot"),
                 ("/", "Mozilla/5.0", 301, "unclassified"),
                 ("/missing.html", "Mozilla/5.0", 404, "unclassified")]
        for path, agent, status, expected in cases:
            with self.subTest(path=path, agent=agent, status=status):
                self.assertEqual(parse_line(log_line(path, agent=agent, status=status))["classification"], expected)

    def test_visits_separate_bots_and_expire_after_inactivity(self):
        now = datetime.now(timezone.utc)
        events = [parse_line(log_line(when=now - timedelta(minutes=50))),
                  parse_line(log_line("/assets/resume.docx", when=now - timedelta(minutes=49))),
                  parse_line(log_line(when=now - timedelta(minutes=5))),
                  parse_line(log_line(agent="Googlebot", when=now - timedelta(minutes=2)))]
        result = dashboard(build_snapshot(events, 0), 30, now=now)
        self.assertEqual(result["visit_count"], 2)
        self.assertEqual(result["unique_ips"], 1)
        self.assertEqual(result["page_views"], 2)
        self.assertEqual(result["unknown_duration_count"], 1)
        self.assertEqual(result["median_duration_seconds"], 60)
        self.assertEqual(len(result["visit_groups"][0]["older"]), 1)

    def test_date_bounds_cover_dst_and_reject_large_ranges(self):
        from datetime import date
        now = datetime(2026, 11, 1, 18, tzinfo=timezone.utc)
        start, end, _ = _period_bounds(1, now, None, None)
        self.assertEqual((end - start).total_seconds(), 25 * 3600)
        with self.assertRaises(ValueError):
            _period_bounds(1, now, date(2026, 1, 1), date(2026, 2, 1))

    def test_rotated_gzip_and_long_malformed_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "access.log.1.gz"
            with gzip.open(path, "wt") as stream:
                stream.write("x" * 20_000 + "\n" + log_line())
            events, malformed = read_log_files([path])
            self.assertEqual(len(events), 1)
            self.assertEqual(malformed, 1)

    def test_no_logs_are_unavailable_and_size_budget_trims(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(FileNotFoundError):
                collect_traffic(root)
            (root / "access.log").write_text("".join(log_line(ip=f"203.0.113.{i}") for i in range(1, 20)))
            with patch("admin_dashboard.collect.MAX_SNAPSHOT_BYTES", 3000):
                payload = collect_traffic(root)
            self.assertGreater(payload["trimmed_events"], 0)
            self.assertLessEqual(len(json.dumps(payload, separators=(",", ":")).encode()), 3000)

    def test_snapshot_validation_retention_and_staleness(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            now = datetime.now(timezone.utc)
            events = [parse_line(log_line(when=now - timedelta(days=31))), parse_line(log_line(when=now - timedelta(minutes=21)))]
            snapshot = build_snapshot(events, 0, collected_at=now - timedelta(minutes=20))
            path.write_text(json.dumps(snapshot))
            valid = read_snapshot(path)
            self.assertNotEqual(valid.get("status"), "unavailable")
            self.assertEqual(len(valid["events"]), 1)
            self.assertTrue(dashboard(valid, 30)["stale"])
            for invalid in ([], {**snapshot, "site_id": "other-site"},
                            {**snapshot, "collected_at": "nonsense"},
                            {**snapshot, "events": [{**events[1], "occurred_at": []}]}):
                path.write_text(json.dumps(invalid))
                self.assertEqual(read_snapshot(path)["status"], "unavailable")


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = generate_password_hash("test-only-password-1234")

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.auth_file = self.root / "admin.json"
        self.auth_file.write_text(json.dumps({"username": "tester", "password_hash": self.password_hash}))
        self.client = create_app({"TESTING": True, "AUTH_FILE": str(self.auth_file), "SNAPSHOT_DIR": str(self.root)}).test_client()
        self.headers = {"Authorization": "Basic " + base64.b64encode(b"tester:test-only-password-1234").decode()}

    def test_every_dashboard_and_static_file_requires_authentication(self):
        for route in ("/admin/", "/admin/maintenance", "/admin/traffic", "/admin/static/dashboard.css"):
            response = self.client.get(route)
            self.assertEqual(response.status_code, 401)
            self.assertIn("Basic", response.headers["WWW-Authenticate"])
        self.auth_file.unlink()
        self.assertEqual(self.client.get("/admin/", headers=self.headers).status_code, 503)

    def test_authenticated_pages_and_security_headers(self):
        for route in ("/admin/", "/admin/maintenance", "/admin/traffic", "/admin/static/dashboard.css"):
            response = self.client.get(route, headers=self.headers)
            self.assertEqual(response.status_code, 200, response.data[:500])
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")
            response.close()
        self.assertIn(b"Traffic data unavailable", self.client.get("/admin/traffic", headers=self.headers).data)

    def test_invalid_date_range_shows_error_instead_of_crashing(self):
        response = self.client.get("/admin/traffic?start=bad&end=2026-12-10", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Choose valid start", response.data)

    def test_critical_checks_appear_in_attention_summary(self):
        now = datetime.now(timezone.utc).isoformat()
        snapshot = {"schema_version": 1, "site_id": "jimzpage", "host_id": "jimzpage-vps", "collected_at": now,
                    "checks": [{"id": "application.files", "label": "Homepage missing", "status": "critical", "summary": "Restore the homepage"}]}
        atomic_snapshot(self.root / "maintenance.json", snapshot)
        response = self.client.get("/admin/maintenance", headers=self.headers)
        attention = response.data.split(b"Attention summary")[1].split(b"</section>")[0]
        self.assertIn(b"Homepage missing", attention)

    def test_failed_credentials_are_rate_limited(self):
        wrong = {"Authorization": "Basic " + base64.b64encode(b"tester:wrong-password").decode()}
        for _ in range(10):
            self.assertEqual(self.client.get("/admin/", headers=wrong).status_code, 401)
        self.assertEqual(self.client.get("/admin/", headers=wrong).status_code, 429)


class MaintenanceTests(unittest.TestCase):
    def test_wrong_site_host_and_expired_snapshot_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "maintenance.json"
            snapshot = {"schema_version": 1, "site_id": "jimzpage", "host_id": "expected", "collected_at": datetime.now(timezone.utc).isoformat(),
                        "expires_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
                        "checks": [{"id": "application.files", "label": "Site", "status": "healthy", "summary": "Present"}]}
            path.write_text(json.dumps(snapshot))
            self.assertEqual(maintenance(path, "expected")["attention"]["reporting_checks"], 0)
            self.assertEqual(maintenance(path, "expected")["attention"]["snapshot"]["status"], "stale")
            self.assertEqual(read_host_snapshot(path, max_age_seconds=900, expected_host="wrong")[0], [])
            path.write_text(json.dumps({**snapshot, "site_id": "tile-solver"}))
            self.assertEqual(read_host_snapshot(path, max_age_seconds=900)[0], [])

    def test_missing_published_index_is_critical(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(site_files(root)["status"], "critical")
            (root / "index.html").write_text("JimzPage")
            self.assertEqual(site_files(root)["status"], "healthy")


if __name__ == "__main__":
    unittest.main()
