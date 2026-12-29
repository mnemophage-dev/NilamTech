#!/usr/bin/env python3
"""One-shot NilamTech setup. Run from the project folder:

    python setup_all.py                # everything
    python setup_all.py --skip-db      # you already created the PostgreSQL user + database
    python setup_all.py --run          # ...and start the website at the end

Steps: venv -> pip install -> .env (random secrets) -> PostgreSQL user/db -> clean CSV
       -> migrations -> import data -> ARIMA forecasts -> (optional) admin user.
Safe to re-run: it never overwrites an existing .env and skips what already exists.
Requires: Python 3.10+, PostgreSQL installed and running.
"""
import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
ENV = ROOT / ".env"
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def step(msg):
    print(f"\n==> {msg}")


def run(cmd, **kw):
    print("   $", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT, **kw)


def read_env() -> dict:
    out = {}
    for line in ENV.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def ensure_env() -> dict:
    if ENV.exists():
        print("   .env already exists - keeping it")
        return read_env()
    text = (ROOT / ".env.example").read_text()
    text = text.replace("DJANGO_SECRET_KEY=change-me", f"DJANGO_SECRET_KEY={secrets.token_urlsafe(50)}")
    text = text.replace("POSTGRES_PASSWORD=change-me", f"POSTGRES_PASSWORD={secrets.token_urlsafe(18)}")
    ENV.write_text(text)
    print("   created .env with generated secrets (add your Twilio keys to it later)")
    return read_env()


def _psql(prefix, sql):
    return subprocess.run(prefix + ["-X", "-tA", "-c", sql], capture_output=True, text=True,
                          env={**os.environ, "PGCONNECT_TIMEOUT": "5"})


def setup_database(cfg: dict):
    user, db, pw = cfg["POSTGRES_USER"], cfg["POSTGRES_DB"], cfg["POSTGRES_PASSWORD"]
    host, port = cfg.get("POSTGRES_HOST", "localhost"), cfg.get("POSTGRES_PORT", "5432")
    if not (IDENT.match(user) and IDENT.match(db)):
        sys.exit("POSTGRES_USER / POSTGRES_DB in .env may only contain letters, digits and underscores")
    if not shutil.which("psql"):
        raise RuntimeError("psql not found - install PostgreSQL (and make sure psql is on your PATH)")

    admin = ["psql", "-h", host, "-p", port, "-U", os.environ.get("PG_ADMIN_USER", "postgres"), "-d", "postgres"]
    candidates = [admin]
    if os.name != "nt" and shutil.which("sudo"):
        candidates.append(["sudo", "-u", "postgres", "psql", "-d", "postgres"])

    prefix = next((c for c in candidates if _psql(c, "SELECT 1").returncode == 0), None)
    if prefix is None:  # probably needs the postgres admin password
        import getpass
        pgpw = getpass.getpass("   PostgreSQL admin ('postgres') password (Enter to skip): ")
        if pgpw:
            os.environ["PGPASSWORD"] = pgpw
            if _psql(admin, "SELECT 1").returncode == 0:
                prefix = admin
    if prefix is None:
        raise RuntimeError("could not connect to PostgreSQL as an admin user")

    safe_pw = pw.replace("'", "''")
    exists = _psql(prefix, f"SELECT 1 FROM pg_roles WHERE rolname='{user}'").stdout.strip() == "1"
    sql = f"ALTER ROLE {user} LOGIN PASSWORD '{safe_pw}'" if exists else \
          f"CREATE ROLE {user} LOGIN PASSWORD '{safe_pw}'"
    r = _psql(prefix, sql)
    if r.returncode:
        raise RuntimeError(r.stderr.strip())
    print(f"   role '{user}' {'updated' if exists else 'created'}")

    if _psql(prefix, f"SELECT 1 FROM pg_database WHERE datname='{db}'").stdout.strip() == "1":
        print(f"   database '{db}' already exists")
    else:
        r = _psql(prefix, f'CREATE DATABASE "{db}" OWNER {user}')
        if r.returncode:
            raise RuntimeError(r.stderr.strip())
        print(f"   database '{db}' created")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-db", action="store_true", help="don't create the PostgreSQL user/database")
    ap.add_argument("--skip-forecast", action="store_true", help="stop after importing the data")
    ap.add_argument("--no-superuser", action="store_true", help="don't offer to create an admin login")
    ap.add_argument("--run", action="store_true", help="start the dev server when done")
    args = ap.parse_args()

    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is required")
    manage = [PY, "manage.py"]

    step("1/7 Virtual environment + packages")
    if not PY.exists():
        venv.create(VENV, with_pip=True)
    run([PY, "-m", "pip", "install", "--upgrade", "pip", "-q"])
    run([PY, "-m", "pip", "install", "-r", "requirements-pipeline.txt"])

    step("2/7 Configuration (.env)")
    cfg = ensure_env()

    step("3/7 PostgreSQL user + database")
    if args.skip_db:
        print("   skipped (--skip-db)")
    else:
        try:
            setup_database(cfg)
        except RuntimeError as exc:
            sys.exit(f"\n   Could not set up PostgreSQL automatically: {exc}\n\n"
                     f"   Create it yourself, then re-run with --skip-db:\n"
                     f"     CREATE USER {cfg['POSTGRES_USER']} WITH PASSWORD '<POSTGRES_PASSWORD from .env>';\n"
                     f"     CREATE DATABASE {cfg['POSTGRES_DB']} OWNER {cfg['POSTGRES_USER']};")

    step("4/7 Clean the AgMarknet CSVs (data/raw/*.csv)")
    run([PY, "scripts/clean_data.py"])

    step("5/7 Database tables")
    run(manage + ["makemigrations", "market"])
    run(manage + ["migrate"])

    step("6/7 Import data")
    run(manage + ["import_market_data"])

    step("7/7 ARIMA forecasts")
    if args.skip_forecast:
        print("   skipped (--skip-forecast)")
    else:
        run(manage + ["run_forecasts"])

    if not args.no_superuser and sys.stdin.isatty():
        if input("\nCreate an admin login for /admin/ now? [y/N] ").strip().lower() == "y":
            run(manage + ["create_first_admin"])

    activate = ".venv\\Scripts\\activate" if os.name == "nt" else "source .venv/bin/activate"
    print("\nAll done. Next:")
    print("  activate venv  : " + activate)
    print("  start the site : python manage.py runserver")
    print("  preview SMS    : python manage.py send_alerts --dry-run   (after registering a test farmer)")
    print("  Twilio keys    : add them to .env before running send_alerts for real")
    if args.run:
        step("Starting server at http://127.0.0.1:8000/  (Ctrl+C to stop)")
        run(manage + ["runserver"])


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"\nStep failed (exit code {exc.returncode}): {' '.join(map(str, exc.cmd))}")
