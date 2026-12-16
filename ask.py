"""Question -> pick the tables -> SQL (up to 3 queries) -> read-only run -> plain-English answer.

Choosing tables first keeps each request small enough for Groq's free tier.
"""
VERSION = "11"

import json
import re
import sqlite3
import time
from pathlib import Path
from datetime import datetime

MODEL = "openai/gpt-oss-120b"
MAX_ROWS = 30
MAX_TABLES = 6

CATALOG = {
    "wards": "ward names, specialty, bed numbers", "beds": "status of every bed right now",
    "patients": "age, sex, area, record completeness", "staff": "all employees, role, licence, training, leavers",
    "shifts": "nurses required vs present and overtime per ward shift", "admissions": "inpatient stays, diagnosis, discharge delay, outcome, readmission, documentation",
    "ed_visits": "emergency department", "opd_visits": "outpatient clinic appointments and waiting",
    "surgeries": "operations, theatres, cancellations, surgical outcomes", "anc_visits": "antenatal clinic",
    "deliveries": "births, caesarean, maternal and newborn outcomes", "incidents": "patient safety incidents",
    "infections": "hospital-acquired infections", "ipc_audits": "hand hygiene, PPE, cleaning, sterilisation audits",
    "lab_tests": "laboratory requests, turnaround, critical results", "imaging": "radiology studies and report times",
    "prescriptions": "medicines prescribed and dispensed, antibiotics", "drug_stock": "medicine stock and expiry",
    "supplies": "consumable stock and expiry", "equipment": "biomedical equipment register, status, maintenance and calibration dates",
    "work_orders": "biomedical repairs, preventive maintenance, downtime, cost", "facility_daily": "electricity, water, generator, oxygen, laundry, meals, waste",
    "facility_requests": "building maintenance requests", "ambulance_trips": "ambulance calls and response times",
    "bills": "charges, payer, payment status (revenue)", "claims": "insurance claims by insurer: approvals, rejections, rejection reasons, payment",
    "insurer_summary": "ready-made per-insurer totals: claims, rejected claims, rejection rate %, value claimed and rejected (use this for insurer comparisons)",
    "expenses": "monthly spending and budget by category", "unbilled_services": "revenue leakage found",
    "feedback": "patient satisfaction scores", "complaints": "patient complaints",
    "data_feeds": "data synchronisation status", "alerts": "today's most urgent management problems, priorities, risks and what needs attention, with severity and recommended action",
}

NOTES = """Dates are text 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM:SS'. NULL closed_at/resolved_at means still open.
Current inpatients: admissions.discharged_at IS NULL. discharge_ready_at = fit to leave. Length of stay = julianday(discharged_at)-julianday(admitted_at).
Occupancy = beds with status 'Occupied' / all beds (200). Revenue = SUM(bills.amount). Booleans are 0/1.
Claim rejection rate = Rejected / (Paid+Approved+Rejected). Lab turnaround comparisons should exclude 'Blood culture'.
work_orders.equipment_id joins equipment.id.
Urgent problems / priorities / what needs attention: read the alerts table, ordered Critical, High, Moderate, Low.
Insurer names are in claims.insurer and the reason for a rejection is claims.rejection_reason.
Equipment not working = equipment.status <> 'Functional' (that covers both 'Out of service' and 'Awaiting repair'); list them all, critical ones have critical=1.
For 'which insurer rejects the most' give both the number of rejected claims and the rejection rate per insurer.
SQLite divides whole numbers as whole numbers (1/4 = 0): for rates and percentages multiply by 100.0 before dividing.
For insurer comparisons use insurer_summary; use claims for the reasons (rejection_reason).
Do not add date filters unless the question asks for a period; use the exact category values listed in brackets."""

ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


def open_db(db_path):
    """Read-only connection with no file locking. Safe because the records are only ever replaced
    as a whole new file, never edited in place."""
    con = sqlite3.connect(Path(db_path).resolve().as_uri() + "?immutable=1", uri=True, timeout=10)
    con.execute("PRAGMA query_only = ON")
    return con


def as_of(db_path):
    """The date the simulated records are 'as of'. Fixed inside the database, so figures never drift."""
    try:
        con = open_db(db_path)
        try:
            return datetime.strptime(con.execute("SELECT value FROM meta WHERE key = 'as_of'").fetchone()[0], "%Y-%m-%d %H:%M:%S")
        finally:
            con.close()
    except Exception:
        return datetime.now()


def run_query(db_path, sql, max_rows=MAX_ROWS, seconds=5):
    """Run ONE read-only query. Anything that could change data is refused."""
    con = open_db(db_path)
    try:
        con.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in ALLOWED else sqlite3.SQLITE_DENY)
        deadline = time.monotonic() + seconds
        con.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
        cur = con.execute(sql)  # sqlite3 rejects multiple statements
        if cur.description is None:
            raise sqlite3.DatabaseError("Not a SELECT query")
        columns = [c[0] for c in cur.description]
        rows = cur.fetchmany(max_rows + 1)
        return columns, rows[:max_rows], len(rows) > max_rows
    finally:
        con.close()


def describe(db_path, tables):
    """Columns of the chosen tables, with the allowed values of short category columns."""
    con = open_db(db_path)
    lines = []
    for table in tables:
        columns = []
        for _, name, kind, *_ in con.execute(f"PRAGMA table_info({table})"):
            if kind == "TEXT" and not re.search(r"(_at|_on|_due|date|day|month|bed_no|asset_tag|sync|title|detail|action)$", name):
                values = [v for v, in con.execute(f"SELECT DISTINCT {name} FROM (SELECT {name} FROM {table} LIMIT 4000) WHERE {name} IS NOT NULL LIMIT 21")]
                if 0 < len(values) <= 20:
                    name += " (" + " | ".join(values) + ")"
            columns.append(name)
        lines.append(f"{table}: {', '.join(columns)}")
    con.close()
    return "\n".join(lines)


def _chat(client, system, user, usage, limit=900):
    raw = client.chat.completions.with_raw_response.create(
        model=MODEL, temperature=0, reasoning_effort="low", max_completion_tokens=limit,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
    reply = raw.parse()
    usage["used"] = usage.get("used", 0) + reply.usage.total_tokens
    usage["model"] = reply.model  # the model Groq says it actually used
    usage["headers"] = dict(raw.headers)  # Groq reports the current limits here
    return (reply.choices[0].message.content or "").strip()


def _queries(text):
    """Accept a JSON array of SQL strings, or a bare/fenced query."""
    match = re.search(r"\[\s*\".*\"\s*\]", text, re.S)
    if match:
        try:
            found = json.loads(match.group(0), strict=False)
            return [q.strip().rstrip(";") for q in found if q.strip()][:3]
        except (json.JSONDecodeError, AttributeError):
            pass
    if "```" in text:
        text = re.sub(r"^(sql|json)", "", text.split("```")[1], flags=re.I)
    text = text.strip().rstrip(";")
    return [text] if re.match(r"(?i)\s*(select|with)\b", text) else []


NO_ANSWER = "The hospital records here can't answer that question."


def ask(client, db_path, question, usage=None):
    usage = {} if usage is None else usage
    now = as_of(db_path).strftime("%Y-%m-%d %H:%M (%A)")

    catalog = "\n".join(f"{t}: {d}" for t, d in CATALOG.items())
    picked = _chat(client, f"Hospital database tables:\n{catalog}\nReply with ONLY the names of the tables needed to answer "
                   f"the question, comma separated, at most {MAX_TABLES}. Reply NONE if no table is relevant.", question, usage, 600)
    tables = [t for t in re.findall(r"[a-z_]+", picked.lower()) if t in CATALOG]
    tables = list(dict.fromkeys(tables))[:MAX_TABLES]
    if not tables:  # second chance: ask for the closest tables instead of NONE
        picked = _chat(client, f"Hospital database tables:\n{catalog}\nThis question comes from a hospital administrator. Reply with ONLY "
                       f"the names of the closest tables, comma separated, at most {MAX_TABLES}.", question, usage, 600)
        tables = list(dict.fromkeys(t for t in re.findall(r"[a-z_]+", picked.lower()) if t in CATALOG))[:MAX_TABLES]
    if not tables:
        return {"answer": NO_ANSWER, "queries": [], "tables": [], "why": "No table in the database matched the question."}

    system = (f"You write SQLite queries for a 200-bed hospital.\n{describe(db_path, tables)}\n{NOTES}\nNow: {now}.\n"
              "Reply with ONLY a JSON array of 1 to 3 SELECT query strings. Use one query for a simple question; use up to "
              "three for 'why' or comparison questions (for example compare the last 90 days with earlier months). "
              f"Aggregate, use clear column names, at most {MAX_ROWS} rows each. If the data cannot answer, reply CANNOT_ANSWER.")
    reply = _chat(client, system, question, usage)
    queries = _queries(reply)
    if not queries:
        return {"answer": NO_ANSWER, "queries": [], "tables": tables,
                "why": "The model chose not to write a query: " + reply[:150].replace("\n", " ")}

    def run_all(items):
        results, errors = [], []
        for sql in items:
            try:
                columns, rows, truncated = run_query(db_path, sql)
                results.append({"sql": sql, "columns": columns, "rows": rows, "truncated": truncated})
            except sqlite3.Error as error:
                errors.append(f"{sql}\nError: {error}")
        return results, errors

    results, errors = run_all(queries)
    if not results:  # one retry, showing the model what went wrong
        queries = _queries(_chat(client, system, f"{question}\n\nThese failed:\n" + "\n".join(errors) + "\nFix them.", usage))
        results, errors = run_all(queries)
    if not results:
        return {"answer": "I couldn't run a safe query for that. Try rewording it.", "queries": [], "tables": tables,
                "why": "Query errors: " + " / ".join(e.split("Error: ")[-1] for e in errors)[:200]}
    if all(not r["rows"] for r in results):  # empty is usually a filter that was too narrow or a wrong category value
        seen = "\n".join(r["sql"] for r in results)
        again = _queries(_chat(client, system, f"{question}\n\nThese queries returned no rows:\n{seen}\n"
                               "Write new ones with fewer filters, no date limits and the exact category values listed.", usage))
        more, _ = run_all(again)
        if any(r["rows"] for r in more):
            results = more

    evidence = "\n\n".join(f"Query: {r['sql']}\nColumns: {r['columns']}\nRows{' (cut off)' if r['truncated'] else ''}: "
                           f"{json.dumps(r['rows'], default=str)[:2500]}" for r in results)
    answer = _chat(client,
                   "You brief a hospital administrator. Use ONLY the query results; never invent numbers or causes. "
                   "Give the direct answer first, in plain text without markdown tables, at most 120 words, and state the "
                   "period used. For 'why' questions, separate what the figures show from possible explanations to check. "
                   "If suggesting an action, make it operational, never a clinical decision about a patient. "
                   "If results are empty, say no matching records were found.",
                   f"Question: {question}\n\n{evidence}", usage)
    return {"answer": answer.replace("**", ""), "queries": results, "tables": tables}
