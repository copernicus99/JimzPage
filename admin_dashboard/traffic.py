"""JimzPage Apache traffic reporting, adapted from Tile_Solver_Thingy.

See SOURCE.md for provenance. No raw logs are read by the web application.
"""

from __future__ import annotations

import gzip
import ipaddress
import json
import re
import statistics
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

SCHEMA_VERSION = 1
MAX_SNAPSHOT_BYTES = 8_000_000
MAX_EVENTS = 50_000
VISIT_GAP = timedelta(minutes=30)
EASTERN = ZoneInfo("America/New_York")

# Apache "combined"; optional leading vhost:port also accepts cPanel combinedvhost.
LOG_PATTERN = re.compile(
    r'^(?:\S+:\d+ )?(?P<ip>\S+) \S+ \S+ \[(?P<time>[^]]+)] "(?P<method>[A-Z]+) (?P<target>\S+) [^"]+" '
    r'(?P<status>\d{3}) \S+ "(?P<referrer>[^"]*)" "(?P<agent>[^"]*)"$'
)
ADMIN_PREFIXES = ("/admin",)
BOT_MARKERS = ("bot", "crawler", "spider", "slurp", "curl/", "wget/", "python-requests", "uptime", "monitor")
SCAN_MARKERS = ("/.env", "/wp-", "/php", "/.git", "/v1/", "/cgi-bin/")


def _normalize_path(target: str) -> str:
    # Discard queries/fragments before retention. No solver identifiers exist here.
    try:
        return (urlsplit(target).path or "/")[:300]
    except ValueError:
        return "/"


def _referrer_domain(value: str) -> str:
    try:
        return (urlsplit(value).hostname or "Direct / unavailable")[:253].lower() if value != "-" else "Direct / unavailable"
    except ValueError:
        return "Direct / unavailable"


def _classification(method: str, path: str, status: int, agent: str) -> str:
    lowered = path.lower()
    if path == "/admin" or path.startswith("/admin/"):
        return "administrator"
    if any(marker in agent.lower() for marker in BOT_MARKERS):
        return "known_bot"
    if any(marker in lowered for marker in SCAN_MARKERS) or status == 400:
        return "likely_automated"
    if method == "GET" and status in {200, 206, 304}:
        if lowered.endswith((".pdf", ".docx", ".doc")):
            return "visitor_action"
        if path in {"/", "/index.html"} or lowered.endswith(".html"):
            return "visitor_page"
    if lowered.startswith(("/assets/", "/static/")) or lowered.endswith((".css", ".js", ".svg", ".ico", ".webp", ".png", ".jpg", ".mp4")):
        return "static"
    return "unclassified"


def parse_line(line: str) -> dict[str, Any] | None:
    match = LOG_PATTERN.match(line.rstrip("\n"))
    if not match:
        return None
    values = match.groupdict()
    try:
        ipaddress.ip_address(values["ip"])
        occurred = datetime.strptime(values["time"], "%d/%b/%Y:%H:%M:%S %z").astimezone(timezone.utc)
        status = int(values["status"])
    except (ValueError, TypeError):
        return None
    path = _normalize_path(values["target"])
    classification = _classification(values["method"], path, status, values["agent"])
    return {
        "ip": values["ip"], "occurred_at": occurred.isoformat().replace("+00:00", "Z"),
        "method": values["method"], "path": path, "status": status,
        "referrer_domain": _referrer_domain(values["referrer"]),
        "user_agent": values["agent"][:300], "classification": classification,
    }


def merge_events(*groups: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge overlapping logs as multisets, preserving repeated requests in a file.

    A log copied into an archive or written to two destinations must not count
    twice. Take the greatest observed multiplicity of each sanitized record.
    """
    fields = ("ip", "occurred_at", "method", "path", "status", "referrer_domain", "user_agent", "classification")
    counts = Counter()
    for group in groups:
        counts |= Counter(tuple(event[field] for field in fields) for event in group)
    ordered = sorted(counts, key=lambda key: key[1], reverse=True)
    result = []
    for key in ordered:
        result.extend(dict(zip(fields, key)) for _ in range(min(counts[key], MAX_EVENTS - len(result))))
        if len(result) >= MAX_EVENTS:
            break
    return sorted(result, key=lambda event: event["occurred_at"])


def read_log_files(paths: Iterable[Path], *, now: datetime | None = None, retention_days: int = 30) -> tuple[list[dict[str, Any]], int]:
    """Bound decoded input as well as retained records, including gzip expansion."""
    from collections import deque
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=retention_days)
    events = []
    seen_files = set()
    malformed = 0
    remaining = 128_000_000
    for path in paths:
        stat = path.stat()
        identity = (stat.st_dev, stat.st_ino)
        if identity in seen_files:
            continue
        seen_files.add(identity)
        file_events = deque(maxlen=MAX_EVENTS)
        opener = gzip.open if path.suffix == ".gz" else open
        try:
            with opener(path, "rt", encoding="utf-8", errors="replace") as stream:
                while remaining > 0:
                    line = stream.readline(min(16_384, remaining))
                    if not line:
                        break
                    remaining -= len(line)
                    if not line.endswith("\n"):
                        malformed += 1
                        # Discard a truncated record and bound the rest of its scan.
                        while line and not line.endswith("\n") and remaining > 0:
                            line = stream.readline(min(16_384, remaining))
                            remaining -= len(line)
                        continue
                    event = parse_line(line)
                    if event is None:
                        malformed += 1
                        continue
                    occurred = datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00"))
                    if cutoff <= occurred <= (now or datetime.now(timezone.utc)):
                        file_events.append(event)
        except (OSError, EOFError):
            malformed += 1
        if remaining <= 0:
            raise ValueError("traffic input exceeds 128 MB decoded limit")
        events = merge_events(events, file_events)
    return sorted(events, key=lambda item: item["occurred_at"]), malformed


def _build_visits(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    eligible = [event for event in events if event["classification"] in {"visitor_page", "visitor_action", "background"}]
    active: dict[tuple[str, str], dict[str, Any]] = {}
    visits: list[dict[str, Any]] = []
    for event in eligible:
        key = event["ip"], event["user_agent"]
        occurred = datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00"))
        visit = active.get(key)
        last = datetime.fromisoformat(visit["last_seen"].replace("Z", "+00:00")) if visit else None
        meaningful = event["classification"] != "background"
        if visit is None or last is None or occurred - last > VISIT_GAP:
            if not meaningful:
                continue
            visit = {
                "ip": event["ip"], "first_seen": event["occurred_at"], "last_seen": event["occurred_at"],
                "referrer_domain": event["referrer_domain"], "paths": [], "actions": [],
                "request_count": 0, "meaningful_count": 0, "includes_background": False,
            }
            visits.append(visit)
            active[key] = visit
        visit["last_seen"] = event["occurred_at"]
        visit["request_count"] += 1
        if event["classification"] == "visitor_page":
            visit["meaningful_count"] += 1
            if not visit["paths"] or visit["paths"][-1] != event["path"]:
                visit["paths"].append(event["path"])
        elif event["classification"] == "visitor_action":
            visit["meaningful_count"] += 1
            visit["actions"].append(f'{event["method"]} {event["path"]}')
        else:
            visit["includes_background"] = True
    for visit in visits:
        first = datetime.fromisoformat(visit["first_seen"].replace("Z", "+00:00"))
        last = datetime.fromisoformat(visit["last_seen"].replace("Z", "+00:00"))
        visit["duration_seconds"] = int((last - first).total_seconds()) if last > first else None
        visit["paths"] = visit["paths"][:25]
        visit["actions"] = visit["actions"][:25]
    return visits


def build_snapshot(events: list[dict[str, Any]], malformed: int, *, collected_at: datetime | None = None) -> dict[str, Any]:
    collected = collected_at or datetime.now(timezone.utc)
    return {
        "schema_version": SCHEMA_VERSION,
        "collected_at": collected.isoformat().replace("+00:00", "Z"),
        "site_id": "jimzpage",
        "retention_days": 30,
        "event_count": len(events),
        "malformed_count": malformed,
        "classifications": dict(Counter(event["classification"] for event in events)),
        "events": events,
        "visits": _build_visits(events),
    }


def read_snapshot(path: Path) -> dict[str, Any]:
    try:
        if path.stat().st_size > MAX_SNAPSHOT_BYTES:
            raise ValueError("snapshot exceeds size limit")
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("site_id") != "jimzpage" or payload.get("schema_version") != SCHEMA_VERSION or not isinstance(payload.get("events"), list) or not isinstance(payload.get("visits"), list):
            raise ValueError("invalid snapshot schema")
        if len(payload["events"]) > MAX_EVENTS or len(payload["visits"]) > MAX_EVENTS:
            raise ValueError("snapshot item limit exceeded")
        event_fields = {"ip", "occurred_at", "method", "path", "status", "referrer_domain", "user_agent", "classification"}
        visit_fields = {"ip", "first_seen", "last_seen", "referrer_domain", "paths", "actions", "request_count", "duration_seconds"}
        if any(not isinstance(item, dict) or not event_fields <= item.keys() for item in payload["events"]):
            raise ValueError("invalid snapshot event")
        if any(not isinstance(item, dict) or not visit_fields <= item.keys() for item in payload["visits"]):
            raise ValueError("invalid snapshot visit")
        collected = datetime.fromisoformat(payload["collected_at"].replace("Z", "+00:00"))
        current = datetime.now(timezone.utc)
        if collected.tzinfo is None or collected > current + timedelta(minutes=5):
            raise ValueError("invalid collection time")
        for event in payload["events"]:
            if any(not isinstance(event[field], str) for field in event_fields - {"status"}):
                raise ValueError("invalid event field type")
            if any(len(event[field]) > 300 for field in event_fields - {"status"}):
                raise ValueError("event field exceeds limit")
            ipaddress.ip_address(event["ip"])
            stamp = datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00"))
            if stamp.tzinfo is None or stamp > collected + timedelta(minutes=5):
                raise ValueError("invalid event time")
            if not isinstance(event["status"], int) or not 100 <= event["status"] <= 599:
                raise ValueError("invalid event status")
        # Rebuild trusted visit structures, dropping detail that has aged out even
        # when a failed collector leaves an old snapshot on disk.
        cutoff = current - timedelta(days=30)
        payload["events"] = sorted((event for event in payload["events"] if datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00")) >= cutoff), key=lambda item: item["occurred_at"])
        payload["visits"] = _build_visits(payload["events"])
        return payload
    except (OSError, ValueError, TypeError, KeyError, AttributeError, json.JSONDecodeError):
        return {"status": "unavailable", "collected_at": None, "events": [], "visits": [], "classifications": {}, "malformed_count": 0}


def _visit_classification(visit: dict[str, Any], ip_visit_count: int) -> str:
    """Estimate intent from behavior without pretending user-agent strings are proof."""
    paths = visit.get("paths", [])
    if visit.get("actions") or any(path != "/" for path in paths):
        return "likely_human"
    if visit.get("referrer_domain") != "Direct / unavailable":
        return "likely_human"
    return "unclassified"


def _ip_classifications(visits: list[dict[str, Any]]) -> dict[str, str]:
    """Assign one classification to each IP using all of its retained visits."""
    visits_by_ip: dict[str, list[dict[str, Any]]] = {}
    for visit in visits:
        visits_by_ip.setdefault(visit["ip"], []).append(visit)

    classifications: dict[str, str] = {}
    for ip, ip_visits in visits_by_ip.items():
        visit_count = len(ip_visits)
        individual = [_visit_classification(visit, visit_count) for visit in ip_visits]
        if "likely_human" in individual:
            classifications[ip] = "likely_human"
        elif "likely_bot" in individual:
            classifications[ip] = "likely_bot"
        else:
            classifications[ip] = "unclassified"
    return classifications


def _period_bounds(
    days: int,
    current: datetime,
    start_date: date | None,
    end_date: date | None,
) -> tuple[datetime, datetime, str]:
    local_now = current.astimezone(EASTERN)
    today = local_now.date()
    if start_date is not None and end_date is not None:
        if start_date > end_date or (end_date - start_date).days >= 30:
            raise ValueError("date range must be between 1 and 30 inclusive days")
        start = datetime.combine(start_date, time.min, EASTERN)
        end = datetime.combine(end_date + timedelta(days=1), time.min, EASTERN)
        return start.astimezone(timezone.utc), end.astimezone(timezone.utc), "custom"
    days = days if days in {1, 2, 7, 30} else 1
    if days == 1:
        start_date = today
        period = "today"
    elif days == 2:
        start_date = today - timedelta(days=1)
        period = "yesterday"
    else:
        start_date = today - timedelta(days=days - 1)
        period = f"last_{days}_days"
    start = datetime.combine(start_date, time.min, EASTERN)
    end = datetime.combine(today + (timedelta(days=1) if days != 2 else timedelta()), time.min, EASTERN)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc), period


def dashboard(
    snapshot: dict[str, Any],
    days: int = 1,
    *,
    now: datetime | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    period_start, period_end, period = _period_bounds(days, current, start_date, end_date)
    in_period = lambda value: period_start <= datetime.fromisoformat(value.replace("Z", "+00:00")) < period_end
    events = [item for item in snapshot.get("events", []) if in_period(item["occurred_at"])]
    all_visits = snapshot.get("visits", [])
    visits = [item for item in all_visits if in_period(item["first_seen"])]
    unique_ips = len({item["ip"] for item in visits})
    durations = sorted(item["duration_seconds"] for item in visits if item.get("duration_seconds") is not None)
    average = round(sum(durations) / len(durations)) if durations else None
    median = round(statistics.median(durations)) if durations else None
    page_counts = Counter(item["path"] for item in events if item["classification"] == "visitor_page")
    page_ips: dict[str, set[str]] = {}
    for item in events:
        if item["classification"] == "visitor_page":
            page_ips.setdefault(item["path"], set()).add(item["ip"])
    referrers = Counter(item["referrer_domain"] for item in visits)
    classifications = Counter(item["classification"] for item in events)
    visits.sort(key=lambda item: item["first_seen"], reverse=True)
    ip_classifications = _ip_classifications(all_visits)
    grouped_visits: list[dict[str, Any]] = []
    groups: dict[str, dict[str, Any]] = {}
    for item in visits[:100]:
        rendered = dict(item)
        rendered["classification"] = ip_classifications[item["ip"]]
        group = groups.get(item["ip"])
        if group is None:
            group = {"ip": item["ip"], "latest": rendered, "older": []}
            groups[item["ip"]] = group
            grouped_visits.append(group)
        else:
            group["older"].append(rendered)
    visit_classifications = Counter(ip_classifications[visit["ip"]] for visit in visits)
    collected_at = snapshot.get("collected_at")
    try:
        collection_age = int((current - datetime.fromisoformat(collected_at.replace("Z", "+00:00"))).total_seconds())
    except (AttributeError, TypeError, ValueError):
        collection_age = None
    return {
        "days": days, "period": period, "period_start": period_start.astimezone(EASTERN).date().isoformat(),
        "period_end": (period_end.astimezone(EASTERN).date() - timedelta(days=1)).isoformat(),
        "collected_at": collected_at, "available": snapshot.get("status") != "unavailable",
        "event_count": len(snapshot.get("events", [])),
        "earliest_event_at": snapshot["events"][0]["occurred_at"] if snapshot.get("events") else None,
        "trimmed_events": snapshot.get("trimmed_events", 0),
        "stale": collection_age is None or collection_age > 900,
        "unique_ips": unique_ips, "visit_count": len(visits),
        "page_views": sum(page_counts.values()), "average_duration_seconds": average,
        "median_duration_seconds": median, "unknown_duration_count": sum(item.get("duration_seconds") is None for item in visits),
        "classifications": classifications, "malformed_count": snapshot.get("malformed_count", 0),
        "visit_classifications": visit_classifications,
        "top_pages": [{"path": path, "views": count, "unique_ips": len(page_ips[path])} for path, count in page_counts.most_common(20)],
        "top_referrers": [{"domain": domain, "visits": count} for domain, count in referrers.most_common(20)],
        "recent_visits": visits[:100], "visit_groups": grouped_visits[:100],
    }
