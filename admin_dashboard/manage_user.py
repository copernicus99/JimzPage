"""Create or rotate the private administrator account without shell-history secrets."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import tempfile
from pathlib import Path

from werkzeug.security import generate_password_hash


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("username")
    parser.add_argument("--file", type=Path, default=Path("/etc/jimzpage-dashboard/admin.json"))
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", args.username):
        parser.error("Use 1–64 letters, numbers, dots, underscores, or hyphens.")
    password = getpass.getpass("New administrator password (at least 16 characters): ")
    if len(password) < 16 or password != getpass.getpass("Confirm password: "):
        parser.error("Passwords must match and contain at least 16 characters.")
    args.file.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=args.file.parent, prefix=".admin-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"username": args.username, "password_hash": generate_password_hash(password)}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o640)
        os.replace(temporary, args.file)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print("Administrator account saved.")


if __name__ == "__main__":
    main()
