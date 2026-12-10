"""Scheduled JimzPage-only collection; the web application never executes this."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .maintenance import _safe_collect, check
from .traffic import MAX_SNAPSHOT_BYTES, build_snapshot, merge_events, read_log_files, read_snapshot


def atomic_snapshot(path, payload):
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(encoded) > MAX_SNAPSHOT_BYTES:
        raise ValueError("snapshot exceeds bounded size")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".snapshot-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o640)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def site_files(root):
    index = root / "index.html"
    present = index.is_file() and index.stat().st_size > 0
    return check("application.files", "JimzPage published files", "healthy" if present else "critical",
                 "Published homepage is present." if present else "Published homepage is missing or empty.",
                 details={"document_root": str(root), "index_bytes": index.stat().st_size if present else 0,
                          "index_modified_at": datetime.fromtimestamp(index.stat().st_mtime, timezone.utc).isoformat() if present else None})


def site_https(url):
    with urlopen(Request(url, headers={"User-Agent": "JimzPage-Monitor/1.0"}), timeout=4) as response:
        expected_host = urlsplit(url).hostname
        final_host = urlsplit(response.url).hostname
        body = response.read(128_000)
        good = response.status == 200 and final_host == expected_host and b"James Irwin" in body
        return check("application.https", "Public JimzPage homepage", "healthy" if good else "critical",
                     "HTTPS homepage returned the expected JimzPage content." if good else "Homepage response did not match JimzPage.",
                     details={"http_status": response.status, "hostname": expected_host, "final_hostname": final_host,
                              "probe": "external request from this VPS; independent uptime monitoring still needed"})


def tls_certificate(url):
    host = urlsplit(url).hostname
    with socket.create_connection((host, 443), timeout=4) as connection:
        with ssl.create_default_context().wrap_socket(connection, server_hostname=host) as tls:
            cert = tls.getpeercert()
    expiry = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
    days = (expiry - datetime.now(timezone.utc)).days
    return check("domain.tls", "JimzPage TLS certificate", "critical" if days < 14 else "warning" if days < 30 else "healthy",
                 f"Certificate has {days} days remaining.", details={"hostname": host, "expires_at": expiry.isoformat()},
                 recommendation="Check cPanel AutoSSL renewal before expiry." if days < 30 else None)


def service_state(unit):
    result = subprocess.run(("/usr/bin/systemctl", "show", unit, "--property=LoadState,ActiveState,SubState", "--no-pager"),
                            capture_output=True, text=True, timeout=8, check=False)
    state = dict(line.split("=", 1) for line in result.stdout[:4096].splitlines() if "=" in line)
    healthy = result.returncode == 0 and state.get("ActiveState") == "active"
    label = "Apache (shared web server)" if unit == "httpd.service" else "JimzPage dashboard service"
    return check("services." + unit.replace(".", "_"), label, "healthy" if healthy else "critical",
                 state.get("ActiveState", "unavailable"), details=state)


def storage(root):
    usage = shutil.disk_usage(root)
    percent = round(100 * usage.used / usage.total, 1)
    return check("resources.storage", "JimzPage filesystem capacity (shared)", "critical" if percent >= 95 else "warning" if percent >= 85 else "healthy",
                 f"{percent}% used on the filesystem holding JimzPage.", details={"free_bytes": usage.free, "total_bytes": usage.total,
                 "scope": "shared filesystem capacity, not JimzPage-only disk consumption"})


def resources():
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        memory[key] = int(value.strip().split()[0])
    used = round(100 * (1 - memory["MemAvailable"] / memory["MemTotal"]), 1)
    load = os.getloadavg()[0]
    cpus = os.cpu_count() or 1
    return [check("resources.memory", "VPS memory (shared)", "warning" if used >= 90 else "healthy", f"{used}% memory used across this VPS."),
            check("resources.cpu", "VPS CPU load (shared)", "warning" if load > cpus * 1.5 else "healthy", f"1-minute load {load:.2f}; {cpus} logical CPUs.")]


def collect_maintenance(root, url, host_id):
    checks = [
        _safe_collect(lambda: site_files(root), "application.files", "JimzPage published files"),
        _safe_collect(lambda: site_https(url), "application.https", "Public JimzPage homepage"),
        _safe_collect(lambda: tls_certificate(url), "domain.tls", "JimzPage TLS certificate"),
        _safe_collect(lambda: storage(root), "resources.storage", "JimzPage filesystem capacity (shared)"),
    ]
    checks.extend(_safe_collect(lambda unit=unit: service_state(unit), "services." + unit.replace(".", "_"), unit)
                  for unit in ("httpd.service", "jimzpage-dashboard.service"))
    try:
        checks.extend(resources())
    except (OSError, ValueError, KeyError):
        checks.append(check("resources.metrics", "Shared VPS resources", "unknown", "Resource readings are unavailable."))
    now = datetime.now(timezone.utc)
    for item in checks:
        item["source"] = "host_collector"
    return {"schema_version": 1, "site_id": "jimzpage", "host_id": host_id, "collector_version": "jimzpage-1",
            "collected_at": now.isoformat(), "expires_at": (now + timedelta(minutes=15)).isoformat(), "checks": checks}


def collect_traffic(log_dir, history=()):
    # Only this virtual host's dedicated logs. Read rotations oldest first, current last.
    paths = sorted(log_dir.glob("access.log*"), key=lambda path: path.stat().st_mtime)
    if not paths:
        raise FileNotFoundError("JimzPage access logs are not available yet")
    events, malformed = read_log_files(paths)
    events = merge_events(history, events)
    return bounded_traffic_snapshot(events, malformed)


def bounded_traffic_snapshot(events, malformed):
    total = len(events)
    while True:
        payload = build_snapshot(events, malformed)
        payload["trimmed_events"] = total - len(events)
        payload["earliest_event_at"] = events[0]["occurred_at"] if events else None
        if len(json.dumps(payload, separators=(",", ":")).encode()) <= MAX_SNAPSHOT_BYTES:
            return payload
        events = events[len(events) // 2:]


def historical_log_paths(site_root, vhost, *, domlogs_root=Path("/etc/apache2/logs/domlogs"), archive_dir=None):
    """Only the requested website's access logs; never byte logs or other sites."""
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", vhost):
        raise ValueError("invalid virtual host name")
    site_root = Path(site_root)
    if len(site_root.parts) != 5 or site_root.parts[1] != "home" or site_root.parts[3] != "public_html":
        raise ValueError("expected the website's /home/USER/public_html/DOMAIN directory")
    owner = site_root.parts[2]
    paths = []
    for directory in (domlogs_root / owner, domlogs_root):
        for name in (vhost, vhost + "-ssl_log"):
            if (directory / name).is_file():
                paths.append(directory / name)
    archive_pattern = re.compile(re.escape(vhost) + r"(?:-ssl_log)?-[A-Za-z]{3}-[0-9]{4}\.gz$")
    for path in (archive_dir or site_root.parent.parent / "logs").glob("*.gz"):
        if archive_pattern.fullmatch(path.name) and path.is_file():
            paths.append(path)
    return sorted(paths, key=lambda path: path.stat().st_mtime)


def import_history(site_root, vhost, output):
    paths = historical_log_paths(site_root, vhost)
    if not paths:
        raise FileNotFoundError("No matching historical access logs were found")
    events, malformed = read_log_files(paths)
    if not events:
        raise ValueError("No parseable requests within the last 30 days; history was not changed")
    existing_path = output / "traffic-history.json"
    if existing_path.exists():
        existing = read_snapshot(existing_path)
        if existing.get("status") == "unavailable":
            raise ValueError("Existing history snapshot is invalid; preserve it for investigation")
        events = merge_events(existing["events"], events)
    payload = bounded_traffic_snapshot(events, malformed)
    atomic_snapshot(existing_path, payload)
    unique_files = {(path.stat().st_dev, path.stat().st_ino) for path in paths}
    print(f"Historical import: {len(unique_files)} unique source files; {len(payload['events'])} retained requests; {malformed} malformed records.")
    print(f"Earliest retained request: {payload['earliest_event_at']}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("maintenance", "traffic", "history"))
    parser.add_argument("--vhost", help="Exact virtual-host name for a one-time historical import")
    args = parser.parse_args()
    output = Path(os.getenv("JIMZPAGE_SNAPSHOT_DIR", "/var/lib/jimzpage-dashboard"))
    if args.kind == "history":
        if not args.vhost:
            parser.error("history requires --vhost")
        import_history(Path(os.environ["JIMZPAGE_SITE_ROOT"]), args.vhost, output)
        return
    if args.kind == "maintenance":
        payload = collect_maintenance(Path(os.environ["JIMZPAGE_SITE_ROOT"]), os.environ["JIMZPAGE_PUBLIC_URL"],
                                      os.getenv("JIMZPAGE_HOST_ID", "jimzpage-vps"))
    else:
        history_path = output / "traffic-history.json"
        history = read_snapshot(history_path) if history_path.exists() else None
        if history is not None and history.get("status") == "unavailable":
            raise ValueError("Historical traffic snapshot is invalid; collection was not overwritten")
        payload = collect_traffic(Path("/var/log/jimzpage"), history["events"] if history else ())
        if history and len(history["events"]) != history.get("event_count"):
            atomic_snapshot(history_path, bounded_traffic_snapshot(history["events"], history.get("malformed_count", 0)))
    atomic_snapshot(output / (args.kind + ".json"), payload)


if __name__ == "__main__":
    main()
