"""Snapshot contracts adapted from Tile_Solver_Thingy; see SOURCE.md."""
from __future__ import annotations
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

STATUSES = ("healthy", "warning", "critical", "unknown", "not_configured", "stale")
STATUS_PRIORITY = {"critical": 5, "warning": 4, "stale": 3, "unknown": 2, "not_configured": 1, "healthy": 0}
SNAPSHOT_SCHEMA_VERSION = 1
MAX_SNAPSHOT_BYTES = 1_000_000
MAX_DETAIL_ITEMS = 40


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or utc_now()).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class HealthCheck:
    id: str
    label: str
    status: str
    summary: str
    observed_at: str
    source: str
    details: Mapping[str, Any] = field(default_factory=dict)
    recommendation: str | None = None

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"Unsupported health status: {self.status}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check(check_id: str, label: str, status: str, summary: str, *, source: str = "live", details: Mapping[str, Any] | None = None, recommendation: str | None = None, observed_at: str | None = None) -> dict[str, Any]:
    """Build the normalized, template-safe check contract."""
    safe_details = dict(list((details or {}).items())[:MAX_DETAIL_ITEMS])
    return HealthCheck(check_id, label, status, str(summary)[:500], observed_at or _iso(), source, safe_details, recommendation).to_dict()


def unavailable(check_id: str, label: str, summary: str, *, configured: bool = True, source: str = "live", recommendation: str | None = None) -> dict[str, Any]:
    return check(check_id, label, "unknown" if configured else "not_configured", summary, source=source, recommendation=recommendation)


def _safe_collect(factory: Callable[[], dict[str, Any]], check_id: str, label: str) -> dict[str, Any]:
    try:
        return factory()
    except Exception as exc:  # each boundary must degrade independently
        return unavailable(check_id, label, f"Collector unavailable ({type(exc).__name__}).", recommendation="Review the collector logs and configuration; no other checks were interrupted.")



def read_host_snapshot(path: Path, *, max_age_seconds: int, expected_host: str = "", now: datetime | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read and validate the bounded scheduled snapshot without following bad data."""
    if not path.is_file():
        return [], {"status": "not_configured", "summary": "Scheduled host snapshot is not available.", "path": str(path)}
    if path.stat().st_size > MAX_SNAPSHOT_BYTES:
        return [], {"status": "unknown", "summary": "Host snapshot exceeds the safe size limit."}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("site_id") != "jimzpage" or payload.get("schema_version") != SNAPSHOT_SCHEMA_VERSION:
            raise ValueError("unsupported schema version")
        host_id = str(payload.get("host_id", ""))
        if expected_host and host_id != expected_host:
            raise ValueError("snapshot host does not match configured host")
        collected = datetime.fromisoformat(str(payload["collected_at"]).replace("Z", "+00:00"))
        current = now or utc_now()
        age = (current - collected).total_seconds()
        if age < -300:
            raise ValueError("snapshot timestamp is in the future")
        expires_raw = payload.get("expires_at")
        expired = False
        if expires_raw:
            expires_at = datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
            expired = current > expires_at
        raw_checks = payload.get("checks")
        if not isinstance(raw_checks, list):
            raise ValueError("checks must be a list")
        checks: list[dict[str, Any]] = []
        for raw in raw_checks[:200]:
            if not isinstance(raw, dict) or raw.get("status") not in STATUSES or not all(key in raw for key in ("id", "label", "summary")):
                continue
            item = check(str(raw["id"])[:100], str(raw["label"])[:120], "stale" if expired or age > max_age_seconds else str(raw["status"]), str(raw["summary"]), source="host_collector", details=raw.get("details") if isinstance(raw.get("details"), dict) else {}, recommendation=str(raw["recommendation"])[:500] if raw.get("recommendation") else None, observed_at=str(raw.get("observed_at") or payload["collected_at"]))
            checks.append(item)
        stale = expired or age > max_age_seconds
        return checks, {"status": "stale" if stale else "healthy", "summary": f"Host snapshot is {int(max(age, 0))} seconds old" + (" and expired." if expired else "."), "age_seconds": int(max(age, 0)), "collected_at": _iso(collected), "collector_version": str(payload.get("collector_version", "unknown"))[:50]}
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return [], {"status": "unknown", "summary": "Host snapshot is malformed or cannot be validated."}


def aggregate(checks: list[dict[str, Any]], snapshot_meta: Mapping[str, Any]) -> dict[str, Any]:
    actionable = [item for item in checks if item["status"] in {"critical", "warning", "stale", "unknown"}]
    actionable.sort(key=lambda item: (-STATUS_PRIORITY[item["status"]], item["label"]))
    required_unknown = any(item["status"] in {"stale", "unknown"} for item in checks)
    operational = max(checks, key=lambda item: STATUS_PRIORITY[item["status"]])["status"] if checks else "unknown"
    if operational == "not_configured" or required_unknown:
        operational = "unknown" if operational != "critical" and operational != "warning" else operational
    total = len(checks)
    reporting = sum(item["status"] not in {"unknown", "stale"} for item in checks)
    issues = actionable[:12]
    return {"status": operational, "issues": issues, "warning_issues": [item for item in actionable if item["status"] == "warning"][:12], "coverage_percent": round(reporting / total * 100) if total else 0, "configured_checks": total, "reporting_checks": reporting, "total_checks": total, "total_enabled_checks": total, "snapshot": dict(snapshot_meta)}



SECTIONS = (("application", "JimzPage website"), ("domain", "JimzPage HTTPS"), ("services", "Supporting services"), ("resources", "Shared VPS resources"))

def dashboard(path: Path, expected_host: str) -> dict[str, Any]:
    checks, meta = read_host_snapshot(path, max_age_seconds=900, expected_host=expected_host)
    if not checks:
        checks = [unavailable("application.snapshot", "Maintenance collection", meta["summary"], source="host_collector")]
    return {"attention": aggregate(checks, meta), "sections": [{"id": key, "label": label, "checks": [item for item in checks if item["id"].startswith(key + ".")]} for key, label in SECTIONS]}
