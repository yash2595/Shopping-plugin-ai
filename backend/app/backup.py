"""Database backup/restore: python -m app.backup backup|restore ...

pg_dump/pg_restore ka istemal hota hai (PostgreSQL ke apne tools).
Database URL kabhi print nahi hota — password log me nahi jayega.
Restore jaan-bujh kar --yes maangta hai, kyunki wo maujooda data ke
upar likhta hai.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from sqlalchemy.engine.url import make_url

from app.config import get_settings


def _libpq_url(database_url: str) -> str:
    """SQLAlchemy wala postgresql+psycopg:// ko libpq wale roop me badlo."""
    url = make_url(database_url)
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


def _run(tool: str, args: list[str], database_url: str, *, db_flag: bool = False) -> None:
    exe = shutil.which(tool)
    if exe is None:
        raise SystemExit(
            f"{tool} nahi mila. PostgreSQL client tools install karo "
            "(Docker image me ye pehle se hain)."
        )
    env = {**os.environ, "PGCONNECT_TIMEOUT": "10"}
    command = [exe, *args]
    if db_flag:
        command += ["-d", _libpq_url(database_url)]
    else:
        command.append(_libpq_url(database_url))
    result = subprocess.run(
        command,
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        # stderr me URL/password aa sakta hai, isliye sirf tool ka naam.
        raise SystemExit(f"{tool} fail ho gaya (exit {result.returncode})")


def backup(output: Path, database_url: str) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    _run(
        "pg_dump",
        ["--format=custom", "--no-owner", "--no-privileges", "-f", str(output)],
        database_url,
    )
    if not output.exists() or output.stat().st_size == 0:
        raise SystemExit("Backup file khaali hai — backup nahi mana jayega")
    return output


def restore(input_path: Path, database_url: str) -> None:
    if not input_path.exists() or input_path.stat().st_size == 0:
        raise SystemExit("Restore file nahi mili ya khaali hai")
    _run(
        "pg_restore",
        ["--clean", "--if-exists", "--no-owner", "--no-privileges", str(input_path)],
        database_url,
        db_flag=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vaani database backup/restore")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("backup")
    b.add_argument("output", type=Path)
    r = sub.add_parser("restore")
    r.add_argument("input", type=Path)
    r.add_argument("--yes", action="store_true", help="Maujooda data ke upar likho")
    args = parser.parse_args(argv)
    database_url = os.environ.get("DATABASE_URL") or get_settings().DATABASE_URL
    if args.command == "backup":
        path = backup(args.output, database_url)
        print(f"Backup ho gaya: {path} ({path.stat().st_size} bytes)")
    else:
        if not args.yes:
            raise SystemExit("Restore ke liye --yes lazmi hai (data ke upar likhega)")
        restore(args.input, database_url)
        print("Restore ho gaya. Ab /health/ready check karo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
