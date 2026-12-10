"""Offline IP-country lookup with a separately refreshed DB-IP Lite database."""
from __future__ import annotations

import argparse
import gzip
import io
import ipaddress
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

DEFAULT_DATABASE = "/var/lib/jimzpage-dashboard/ip-country.mmdb"
MAX_DOWNLOAD_BYTES = 20_000_000
MAX_DATABASE_BYTES = 64_000_000


def lookup_countries(addresses, database):
    """Read one local database per page; never make a network lookup for an IP."""
    result = {address: {"code": "--", "name": "Country unavailable"} for address in addresses}
    try:
        import maxminddb
    except (ImportError, OSError):
        return result, False
    opener = getattr(maxminddb, "open_database", None)
    # An inaccessible package directory can import as a namespace package with
    # no API. Treat it like an unavailable optional dependency, not a page error.
    if not callable(opener):
        return result, False
    database_error = getattr(maxminddb, "InvalidDatabaseError", ValueError)
    try:
        with opener(str(database)) as reader:
            for address in result:
                try:
                    if not ipaddress.ip_address(address).is_global:
                        result[address]["name"] = "Private or reserved IP address"
                        continue
                    record = reader.get(address) or {}
                    country = record.get("country", {})
                    code = country.get("iso_code", "")
                    if isinstance(code, str) and re.fullmatch(r"[A-Z]{2}", code) and code not in {"ZZ", "XX"}:
                        name = country.get("names", {}).get("en") or code
                        result[address] = {"code": code, "name": str(name)[:120]}
                except (ValueError, TypeError, AttributeError):
                    continue
        return result, True
    except (OSError, ValueError, database_error):
        # A missing/corrupt database must not take down the traffic dashboard.
        return {address: {"code": "--", "name": "Country database unavailable"} for address in result}, False


def update_database(path, *, now=None):
    """Download the public database over HTTPS; no visitor addresses are sent."""
    import maxminddb
    current = now or datetime.now(timezone.utc)
    month = current.replace(day=1)
    candidates = (month, month - timedelta(days=1))
    payload = None
    for candidate in candidates:
        url = f"https://download.db-ip.com/free/dbip-country-lite-{candidate:%Y-%m}.mmdb.gz"
        try:
            with urlopen(Request(url, headers={"User-Agent": "JimzPage-Dashboard/1.0"}), timeout=30) as response:
                compressed = response.read(MAX_DOWNLOAD_BYTES + 1)
            if len(compressed) > MAX_DOWNLOAD_BYTES:
                raise ValueError("country download exceeds size limit")
            with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
                payload = stream.read(MAX_DATABASE_BYTES + 1)
            if len(payload) > MAX_DATABASE_BYTES:
                raise ValueError("country database exceeds size limit")
            break
        except HTTPError as exc:
            if exc.code != 404:
                raise
    if payload is None:
        raise ValueError("No current or previous-month country database is available")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".ip-country-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        with maxminddb.open_database(temporary) as reader:
            metadata = reader.metadata()
            if "country" not in metadata.database_type.lower() or metadata.node_count <= 0:
                raise ValueError("download is not a country database")
            if not isinstance(reader.get("1.1.1.1"), dict):
                raise ValueError("country database lookup failed validation")
        os.chmod(temporary, 0o640)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print(f"Country database updated: DB-IP Lite {candidate:%Y-%m} ({len(payload):,} bytes).")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--update", action="store_true", required=True)
    parser.add_argument("--database", type=Path, default=Path(os.getenv("JIMZPAGE_COUNTRY_DB", DEFAULT_DATABASE)))
    args = parser.parse_args()
    update_database(args.database)


if __name__ == "__main__":
    main()
