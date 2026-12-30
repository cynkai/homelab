"""Extend the existing FastAPI object and its request-ID middleware."""
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse
import psycopg

from main import app


def read_probe():
    # One short connection per manual probe. No pool or retry loop in the app.
    password = Path("/run/secrets/gp73_reader").read_text(encoding="ascii").strip()
    with psycopg.connect(
        host="db", port=5432, dbname="homelab", user="gp73_reader",
        password=password, connect_timeout=3, autocommit=True,
        options="-c statement_timeout=2000", application_name="gp73-probe",
    ) as conn:
        row = conn.execute("""
            SELECT current_user, message,
                   has_table_privilege(current_user, 'lab.probe',
                                       'INSERT,UPDATE,DELETE,TRUNCATE')
            FROM lab.probe WHERE id = 1
        """).fetchone()
    if row is None or row[0] != "gp73_reader" or row[2] is not False:
        return None
    return row[1]


@app.get("/api/db/health")
def db_health(request: Request):
    try:
        message = read_probe()
    except (OSError, UnicodeError, psycopg.Error):
        message = None
    if message != "GP73 DB OK":
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "request_id": request.state.request_id},
        )
    return {
        "status": "ok", "database": "postgresql", "message": message,
        "request_id": request.state.request_id,
    }
