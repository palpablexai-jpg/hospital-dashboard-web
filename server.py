"""Back end: serves the page, reads the hospital database and keeps the Groq key private."""
import gzip
import hmac
import os
import shutil
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import groq
from flask import Flask, jsonify, request, send_from_directory

import ask as ask_module
import database
import insights
import modules as modules_module
from ask import MODEL, as_of as read_as_of, ask, open_db
from insights import predictions
from modules import MODULES

VERSION = "11"
DAILY_TOKENS = int(os.environ.get("DAILY_TOKENS", 200_000))  # check yours at console.groq.com
ACTIONS_DB = Path(__file__).with_name("actions.db")
BY_ID = {m["id"]: m for m in MODULES}
STATUSES = ["Open", "In progress", "Resolved"]
app = Flask(__name__, static_folder="static")
lock = threading.Lock()
usage = {}
page_cache = {}  # short-lived copies of page results; cleared when the server restarts


build_state = {"running": False, "started": None, "seconds": None, "error": None, "source": None}


class Preparing(Exception):
    pass


PREBUILT = Path(__file__).with_name("hospital.db.gz")
_as_of = {}


def as_of():
    """The 'today' of the simulated records (fixed, stored in the database)."""
    db = database.DB_PATH
    key = db.stat().st_mtime if db.exists() else None
    if key is None:
        return datetime.now()
    if _as_of.get("key") != key:
        _as_of.update(key=key, value=read_as_of(db))
    return _as_of["value"]


def is_fresh():
    return database.DB_PATH.exists()


def build_now():
    """Unpack the prepared records (about a second), or build them if the file is missing. One at a time."""
    with lock:
        if is_fresh():
            return
        build_state.update(running=True, started=time.time(), error=None, source=None)
        try:
            temp = database.DB_PATH.with_suffix(".tmp")
            if PREBUILT.exists():
                app.logger.warning("Unpacking the prepared hospital records...")
                with gzip.open(PREBUILT, "rb") as source, open(temp, "wb") as out:
                    shutil.copyfileobj(source, out)
                build_state["source"] = "prepared file"
            else:
                app.logger.warning("Building hospital records...")
                database.build(temp)
                build_state["source"] = "built on the server"
            os.replace(temp, database.DB_PATH)
            build_state["seconds"] = round(time.time() - build_state["started"], 1)
            app.logger.warning("Hospital records ready in %s s", build_state["seconds"])
        except Exception as error:
            build_state["error"] = repr(error)
            app.logger.exception("Building hospital records failed")
        finally:
            build_state["running"] = False


def fresh_database():
    """Blocking version, used by tests."""
    build_now()
    return database.DB_PATH


def ready_database():
    """Never makes a visitor wait: serve what exists, rebuild in the background."""
    if not is_fresh() and not build_state["running"]:
        threading.Thread(target=build_now, daemon=True).start()
    if not database.DB_PATH.exists():
        raise Preparing()
    return database.DB_PATH


MODULE_SECONDS = float(os.environ.get("MODULE_SECONDS", 40))


def records():
    """Read-only connection that remembers its latest query and gives up when a page takes too long."""
    con = open_db(ready_database())
    request.last = {}
    con.set_trace_callback(lambda sql: request.last.update(sql=" ".join(sql.split())[:110]))
    started = time.time()
    con.set_progress_handler(lambda: time.time() - started > MODULE_SECONDS, 20_000)
    return con


@app.errorhandler(sqlite3.OperationalError)
def too_slow(error):
    last = getattr(request, "last", {}).get("sql", "unknown")
    app.logger.warning("Database step failed or timed out (%s). Last query: %s", error, last)
    return jsonify(error=f"The database step failed: {error}. Last query: {last}"), 500


@app.errorhandler(Preparing)
def preparing(_):
    if build_state["error"]:
        return jsonify(error="Building the hospital records failed: " + build_state["error"]), 500
    return jsonify(error="Preparing the hospital records. The free server is slow, so this can take a few minutes. Retrying automatically...", preparing=True), 503


@app.get("/status")
def status():
    return jsonify(versions={"server": VERSION, "ask": ask_module.VERSION, "data": database.VERSION,
                             "modules": modules_module.VERSION, "insights": insights.VERSION},
                   ready=database.DB_PATH.exists(), building=build_state["running"], error=build_state["error"],
                   build_seconds=build_state["seconds"], source=build_state["source"],
                   data_as_of=as_of().strftime("%d %b %Y") if database.DB_PATH.exists() else None,
                   running_for=round(time.time() - build_state["started"]) if build_state["running"] else None)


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
            "minute_left": h.get("x-ratelimit-remaining-tokens"), "minute_limit": h.get("x-ratelimit-limit-tokens"),
            "requests_left": h.get("x-ratelimit-remaining-requests")}


@app.before_request
def start_timer():
    request.started = time.time()


@app.after_request
def log_time(response):
    if request.path.startswith("/api/"):
        app.logger.warning("%s %s -> %s in %.1f s", request.method, request.full_path.rstrip("?"), response.status_code,
                           time.time() - getattr(request, "started", time.time()))
    return response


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


@app.get("/diag")
def diag():
    """Timings and versions only, no hospital data. Open it in the browser when something is slow."""
    import resource
    import sys
    db = database.DB_PATH
    info = {"version": VERSION, "python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version, "cpus": os.cpu_count(),
            "peak_memory_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
            "threads_running": threading.active_count(), "building": build_state["running"],
            "build_seconds": build_state["seconds"], "build_error": build_state["error"],
            "database_mb": round(db.stat().st_size / 1e6, 1) if db.exists() else None}
    if not db.exists():
        return jsonify(info)
    for mode, uri in [("normal", str(db)), ("immutable", None)]:  # which way of opening works here?
        try:
            if uri:
                sqlite3.connect(uri, timeout=3).execute("SELECT COUNT(*) FROM wards").fetchone()
            else:
                open_db(db).execute("SELECT COUNT(*) FROM wards").fetchone()
            info["open_" + mode] = "ok"
        except Exception as error:
            info["open_" + mode] = repr(error)
    con = open_db(db)
    started = time.time()
    con.set_progress_handler(lambda: time.time() - started > 25, 20_000)
    now = as_of().strftime("%Y-%m-%d %H:%M:%S")
    params = {"start": str(as_of().date() - timedelta(days=29)), "end": now, "now": now}
    timings, label = [], "(none)"
    try:
        t = time.time()
        info["count_admissions"] = con.execute("SELECT COUNT(*) FROM admissions").fetchone()[0]
        info["count_query_seconds"] = round(time.time() - t, 3)
        for item in BY_ID["overview"]["kpis"] + BY_ID["overview"]["charts"] + BY_ID["overview"]["tables"]:
            label = item.get("label") or item.get("title")
            t = time.time()
            con.execute(item["sql"], params).fetchall()
            timings.append((round(time.time() - t, 2), label))
        info["overview_ok"] = True
    except Exception as error:
        info.update(overview_ok=False, error=repr(error), stopped_at=label)
    info["overview_total_seconds"] = round(time.time() - started, 2)
    info["slowest_steps"] = sorted(timings, reverse=True)[:5]
    con.close()
    return jsonify(info)


@app.get("/api/usage")
def get_usage():
    return jsonify(usage_summary())


def period():
    days = min(max(request.args.get("days", 30, int), 1), 365)
    ready_database()
    start = as_of().date() - timedelta(days=days - 1)
    now = as_of().strftime("%Y-%m-%d %H:%M:%S")
    return days, {"start": str(start), "end": now, "now": now}, \
        {"start": str(start - timedelta(days=days)), "end": str(start), "now": now}


@app.get("/api/modules")
def module_list():
    ready_database()
    return jsonify([{k: m[k] for k in ("id", "group", "name", "questions")} for m in MODULES])


@app.get("/api/module/<module_id>")
def module(module_id):
    m = BY_ID.get(module_id)
    if not m:
        return jsonify(error="Unknown page."), 404
    days, now, before = period()
    app.logger.warning("Loading page %s...", module_id)
    cached = page_cache.get((module_id, days))
    if cached and time.time() - cached[0] < 60:
        return jsonify(cached[1])
    con = records()
    value = lambda sql, p: con.execute(sql, p).fetchone()[0]

    def table(sql):
        cur = con.execute(sql, now)
        return {"columns": [c[0] for c in cur.description], "rows": cur.fetchall()}

    kpis = []
    for i, k in enumerate(m["kpis"]):
        compare = ":start" in k["sql"] and days <= 180  # there is only one year of history
        kpis.append({"label": k["label"], "unit": k["unit"], "target": k["target"], "good": k["good"],
                     "value": value(k["sql"], now), "previous": value(k["sql"], before) if compare else None,
                     "drill": i if k["drill"] else None})
    result = {"kpis": kpis,
              "charts": [{"title": c["title"], "kind": c["kind"], "rows": con.execute(c["sql"], now).fetchall()} for c in m["charts"]],
              "tables": [{"title": t["title"], **table(t["sql"])} for t in m["tables"]],
              "stale": [r[0] for r in con.execute("SELECT source FROM data_feeds WHERE status<>'OK'")]}
    if module_id == "overview":
        result["alerts"] = [dict(zip(("severity", "module", "title", "detail", "action"), r))
                            for r in con.execute("SELECT * FROM alerts")]
    con.close()
    page_cache[(module_id, days)] = (time.time(), result)
    return jsonify(result)


@app.get("/api/drill/<module_id>/<int:index>")
def drill(module_id, index):
    m = BY_ID.get(module_id)
    if not m or index >= len(m["kpis"]) or not m["kpis"][index]["drill"]:
        return jsonify(error="No records for this figure."), 404
    con = records()
    cur = con.execute(m["kpis"][index]["drill"], period()[1])
    result = {"title": m["kpis"][index]["label"], "columns": [c[0] for c in cur.description], "rows": cur.fetchall()}
    con.close()
    return jsonify(result)


@app.get("/api/predict")
def predict():
    con = records()
    result = predictions(con, as_of())
    con.close()
    return jsonify(result)


def actions_db():
    con = sqlite3.connect(ACTIONS_DB)
    con.execute("""CREATE TABLE IF NOT EXISTS actions(id INTEGER PRIMARY KEY, created TEXT, problem TEXT, department TEXT,
        officer TEXT, action TEXT, deadline TEXT, status TEXT, outcome TEXT, resolved TEXT)""")
    con.row_factory = sqlite3.Row
    return con


@app.get("/api/actions")
def list_actions():
    con = actions_db()
    found = [dict(r) for r in con.execute("SELECT * FROM actions ORDER BY status='Resolved', deadline, id DESC")]
    con.close()
    return jsonify(found)


@app.post("/api/actions")
def save_action():
    data = request.get_json(silent=True) or {}
    text = lambda key: str(data.get(key) or "").strip()[:300]
    status = text("status") if text("status") in STATUSES else "Open"
    resolved = str(date.today()) if status == "Resolved" else None
    con = actions_db()
    with con:
        if isinstance(data.get("id"), int):
            con.execute("UPDATE actions SET status=?, outcome=?, resolved=? WHERE id=?",
                        (status, text("outcome"), resolved, data["id"]))
        elif not text("problem"):
            return jsonify(error="Describe the problem."), 400
        elif con.execute("SELECT COUNT(*) FROM actions").fetchone()[0] >= 500:
            return jsonify(error="The demo action list is full."), 400
        else:
            con.execute("INSERT INTO actions VALUES (NULL,?,?,?,?,?,?,?,?,?)",
                        (str(date.today()), text("problem"), text("department"), text("officer"), text("action"),
                         text("deadline"), status, "", resolved))
    con.close()
    return jsonify(ok=True)


@app.post("/api/ask")
def question():
    text = str((request.get_json(silent=True) or {}).get("question", "")).strip()[:300]
    if not text:
        return jsonify(error="Type a question first."), 400
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return jsonify(error="The server has no GROQ_API_KEY set."), 500
    try:
        client = groq.Groq(api_key=key, timeout=25, max_retries=1)
        result = ask(client, ready_database(), text, today_usage())
    except groq.AuthenticationError:
        return jsonify(error="Groq rejected the API key on the server."), 502
    except groq.RateLimitError:
        return jsonify(error="Free tier limit reached. Wait a minute and try again."), 429
    except groq.APIError:
        app.logger.exception("Groq error")
        return jsonify(error="Groq could not answer just now. Please try again."), 502
    return jsonify(result=result, usage=usage_summary())


# Prepare the records as soon as the server starts, so the first visitor waits less.
threading.Thread(target=build_now, daemon=True).start()

if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 8000)))
