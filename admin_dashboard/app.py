"""Authenticated, read-only dashboards. Apache terminates HTTPS in production."""
from __future__ import annotations

import hmac
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, render_template, request
from werkzeug.security import check_password_hash, generate_password_hash

from .country import DEFAULT_DATABASE, lookup_countries
from .maintenance import dashboard as maintenance_dashboard
from .traffic import EASTERN, dashboard as traffic_dashboard, read_snapshot


def create_app(config=None):
    app = Flask(__name__, static_url_path="/admin/static")
    app.config.update(
        AUTH_FILE=os.getenv("JIMZPAGE_AUTH_FILE", "/etc/jimzpage-dashboard/admin.json"),
        SNAPSHOT_DIR=os.getenv("JIMZPAGE_SNAPSHOT_DIR", "/var/lib/jimzpage-dashboard"),
        HOST_ID=os.getenv("JIMZPAGE_HOST_ID", "jimzpage-vps"),
        COUNTRY_DB=os.getenv("JIMZPAGE_COUNTRY_DB", DEFAULT_DATABASE),
        MAX_CONTENT_LENGTH=4096,
    )
    if config:
        app.config.update(config)
    # One worker, thread-safe global limiter. Never trust client-supplied forwarding headers.
    failures = []
    lock = threading.Lock()
    dummy_hash = generate_password_hash("unused-account-timing-placeholder")

    @app.before_request
    def authenticate():
        import json
        with lock:
            now = time.monotonic()
            failures[:] = [stamp for stamp in failures if now - stamp < 60]
            if len(failures) >= 10:
                return Response("Too many failed sign-ins. Retry in one minute.\n", 429, {"Retry-After": "60"})
        try:
            path = Path(app.config["AUTH_FILE"])
            if path.stat().st_size > 8192:
                raise ValueError("oversized authentication file")
            account = json.loads(path.read_text(encoding="utf-8"))
            username, password_hash = account["username"], account["password_hash"]
            if not isinstance(username, str) or not username or not isinstance(password_hash, str) or not password_hash.startswith("scrypt:"):
                raise ValueError("invalid account")
        except (OSError, ValueError, KeyError, TypeError):
            return Response("Administrator account is not configured.\n", 503)
        credentials = request.authorization
        valid = False
        if credentials and credentials.type == "basic":
            name_matches = hmac.compare_digest((credentials.username or "").encode(), username.encode())
            valid_password = check_password_hash(password_hash if name_matches else dummy_hash, credentials.password or "")
            valid = name_matches and valid_password
        if not valid:
            if credentials:
                with lock:
                    failures.append(time.monotonic())
            return Response("Administrator sign-in required.\n", 401, {"WWW-Authenticate": 'Basic realm="JimzPage administration", charset="UTF-8"'})

    @app.after_request
    def secure_response(response):
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        return response

    @app.template_filter("traffic_timestamp")
    def timestamp(value):
        if not isinstance(value, str):
            return "Unavailable"
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(EASTERN).strftime("%b %d, %Y %I:%M:%S %p ET")
        except (TypeError, AttributeError, ValueError):
            return "Unavailable"

    @app.template_filter("duration")
    def duration(value):
        if value is None:
            return "Unknown"
        seconds = max(0, int(value))
        return f"{seconds // 60}m {seconds % 60}s"

    @app.get("/admin/")
    def admin_menu():
        return render_template("menu.html")

    @app.get("/admin/maintenance")
    def admin_maintenance():
        result = maintenance_dashboard(Path(app.config["SNAPSHOT_DIR"]) / "maintenance.json", app.config["HOST_ID"])
        return render_template("maintenance.html", dashboard=result)

    @app.get("/admin/traffic")
    def admin_visitor_traffic():
        snapshot = read_snapshot(Path(app.config["SNAPSHOT_DIR"]) / "traffic.json")
        error = None
        start = end = None
        try:
            days = int(request.args.get("days", "1"))
            if request.args.get("start") or request.args.get("end"):
                start = datetime.strptime(request.args["start"], "%Y-%m-%d").date()
                end = datetime.strptime(request.args["end"], "%Y-%m-%d").date()
            result = traffic_dashboard(snapshot, days, start_date=start, end_date=end)
        except (KeyError, ValueError):
            error = "Choose valid start and end dates spanning no more than 30 days."
            result = traffic_dashboard(snapshot, 1)
        result["countries"], result["countries_available"] = lookup_countries(
            {group["ip"] for group in result["visit_groups"]}, app.config["COUNTRY_DB"])
        return render_template("traffic.html", traffic=result, range_error=error)

    return app
