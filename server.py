"""Small back end: serves the HTML page, reads the database and keeps the Groq key private."""
import hmac
import os
import sqlite3
import threading
import time
from datetime import date, timedelta
from urllib.parse import unquote

import groq
from flask import Flask, jsonify, request, send_from_directory

import database
from ask import MODEL, ask

DAILY_TOKENS = int(os.environ.get("DAILY_TOKENS", 200_000))  # check yours at console.groq.com
app = Flask(__name__, static_folder="static")
lock = threading.Lock()
usage = {}


def fresh_database():
    """Build the made-up data, and rebuild it daily so the demo stays current."""
    db = database.DB_PATH
    with lock:
        if not db.exists() or date.fromtimestamp(db.stat().st_mtime) != date.today():
            temp = db.with_suffix(".tmp")
            database.build(temp)
            os.replace(temp, db)
    return db


def today_usage():
    if usage.get("day") != date.today():
        usage.clear()
        usage.update(day=date.today(), used=0, headers={}, model=None)
    return usage


def usage_summary():
    u = today_usage()
    h = u["headers"]
    return {"model": u["model"] or MODEL, "confirmed": bool(u["model"]), "allowance": DAILY_TOKENS,
            "used": u["used"], "remaining": max(DAILY_TOKENS - u["used"], 0),
            "minute_left": h.get("x-ratelimit-remaining-tokens"),
            "minute_limit": h.get("x-ratelimit-limit-tokens"),
            "requests_left": h.get("x-ratelimit-remaining-requests")}


@app.before_request
def check_password():
    password = os.environ.get("APP_PASSWORD")
    if password and request.path.startswith("/api/"):
        given = unquote(request.headers.get("X-Password", ""))
        if not hmac.compare_digest(given.encode("utf-8", "replace"), password.encode()):
            time.sleep(1)  # slows down password guessing
            return jsonify(error="Wrong password."), 401


@app.get("/")
def home():
    return send_from_directory("static", "index.html")


@app.get("/api/usage")
def get_usage():
    return jsonify(usage_summary())


@app.get("/api/overview")
def overview():
    days = min(max(request.args.get("days", 30, int), 1), 365)
    dept = request.args.get("department", 0, int)
    con = sqlite3.connect(fresh_database())
    rows = lambda sql, p=(): con.execute(sql, p).fetchall()
    one = lambda sql, p=(): rows(sql, p)[0][0]
    start = str(date.today() - timedelta(days=days - 1))
    only = "AND department_id = ?" if dept else ""
    extra = (dept,) if dept else ()
    span = (start,) + extra
    occupancy = rows("""SELECT d.name, COUNT(a.id), d.beds FROM departments d
        LEFT JOIN admissions a ON a.department_id = d.id AND a.discharged_at IS NULL
        WHERE ? IN (0, d.id) GROUP BY d.id ORDER BY 1.0 * COUNT(a.id) / d.beds DESC""", (dept,))
    visits, wait = rows("SELECT COUNT(*), AVG(wait_minutes) FROM er_visits WHERE arrived_at >= ?", (start,))[0]
    daily = dict(rows(f"SELECT date(admitted_at), COUNT(*) FROM admissions WHERE admitted_at >= ? {only} GROUP BY 1", span))
    result = {
        "departments": rows("SELECT id, name FROM departments ORDER BY id"),
        "admissions": one(f"SELECT COUNT(*) FROM admissions WHERE admitted_at >= ? {only}", span),
        "discharges": one(f"SELECT COUNT(*) FROM admissions WHERE discharged_at >= ? {only}", span),
        "billed": one(f"SELECT COALESCE(SUM(amount),0) FROM billing WHERE billed_at >= ? {only}", span),
        "er_visits": visits, "er_wait": wait,
        "occupied": sum(r[1] for r in occupancy), "beds": sum(r[2] for r in occupancy),
        "occupancy": occupancy,
        "daily": [[d, daily.get(d, 0)] for d in
                  (str(date.today() - timedelta(days=i)) for i in range(days - 1, -1, -1))],
        "by_department": rows(f"""SELECT d.name, COUNT(*) FROM admissions a JOIN departments d ON d.id = a.department_id
            WHERE admitted_at >= ? {only} GROUP BY 1 ORDER BY 2 DESC""", span),
        # Up to the end of today, so future bookings are not counted.
        "appointments": rows(f"""SELECT status, COUNT(*) FROM appointments WHERE scheduled_at >= ?
            AND scheduled_at < date('{date.today()}', '+1 day') {only} GROUP BY 1 ORDER BY 2 DESC""", span),
    }
    con.close()
    return jsonify(result)


@app.post("/api/ask")
def question():
    text = str((request.get_json(silent=True) or {}).get("question", "")).strip()[:300]
    if not text:
        return jsonify(error="Type a question first."), 400
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return jsonify(error="The server has no GROQ_API_KEY set."), 500
    try:
        result = ask(groq.Groq(api_key=key), fresh_database(), text, today_usage())
    except groq.AuthenticationError:
        return jsonify(error="Groq rejected the API key on the server."), 502
    except groq.RateLimitError:
        return jsonify(error="Free tier limit reached. Wait a minute and try again."), 429
    except groq.APIError:
        app.logger.exception("Groq error")
        return jsonify(error="Groq could not answer just now. Please try again."), 502
    return jsonify(result=result, usage=usage_summary())


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 8000)))
