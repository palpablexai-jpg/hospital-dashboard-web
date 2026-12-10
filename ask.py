"""Plain-English question -> SQL (written by the LLM) -> read-only run -> plain-English answer."""
import json
import sqlite3
import time
from datetime import datetime

MODEL = "openai/gpt-oss-120b"
MAX_ROWS = 50  # keeps requests small enough for the free tier

SCHEMA_NOTES = """SQLite database of one hospital. Dates are text 'YYYY-MM-DD HH:MM:SS'.
departments(id, name, beds)  -- names: Emergency, General Medicine, Surgery, Paediatrics, Maternity, Cardiology, Orthopaedics, ICU
patients(id, gender 'Female'|'Male', age)
admissions(id, patient_id, department_id, admitted_at, discharged_at NULL if still in hospital,
           admission_type 'Emergency'|'Elective', outcome 'Recovered'|'Referred'|'Died'|NULL)
appointments(id, patient_id, department_id, scheduled_at, status 'Completed'|'No-show'|'Cancelled'|'Scheduled')
er_visits(id, patient_id, arrived_at, triage_level 1(most urgent)-5, wait_minutes, admitted 0|1)
billing(id, patient_id, department_id, billed_at, amount, payment_status 'Paid'|'Pending'|'Insurance claim')
Occupied beds now = admissions with discharged_at IS NULL."""

ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


def run_query(db_path, sql, max_rows=MAX_ROWS, seconds=5):
    """Run ONE read-only query. Anything that could change data is refused."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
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


def _chat(client, system, user, usage):
    raw = client.chat.completions.with_raw_response.create(
        model=MODEL, temperature=0, reasoning_effort="low", max_completion_tokens=1500,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
    reply = raw.parse()
    usage["used"] = usage.get("used", 0) + reply.usage.total_tokens
    usage["model"] = reply.model  # the model Groq says it actually used
    usage["headers"] = dict(raw.headers)  # Groq reports the current limits here
    return (reply.choices[0].message.content or "").strip()


def _extract_sql(text):
    if "```" in text:
        text = text.split("```")[1]
        if text.lower().startswith("sql"):
            text = text[3:]
    return text.strip().rstrip(";").strip()


def ask(client, db_path, question, usage=None):
    usage = {} if usage is None else usage
    now = datetime.now().strftime("%Y-%m-%d %H:%M (%A)")
    system = (f"You write SQLite queries.\n{SCHEMA_NOTES}\nThe current date and time is {now}.\n"
              "Reply with ONE SELECT query and nothing else. Use clear column names and aggregate "
              f"where possible; at most {MAX_ROWS} rows. If the database cannot answer the question, "
              "reply exactly CANNOT_ANSWER.")
    sql = _extract_sql(_chat(client, system, question, usage))
    if "CANNOT_ANSWER" in sql or not sql:
        return {"answer": "The hospital records here can't answer that question.", "sql": None}
    try:
        columns, rows, truncated = run_query(db_path, sql)
    except sqlite3.Error as first_error:
        # One retry, showing the model what went wrong.
        sql = _extract_sql(_chat(client, system,
                                 f"{question}\n\nThis query failed:\n{sql}\nError: {first_error}\nFix it.", usage))
        try:
            columns, rows, truncated = run_query(db_path, sql)
        except sqlite3.Error as error:
            return {"answer": f"I couldn't run a safe query for that. Try rewording it. ({error})", "sql": sql}
    answer = _chat(
        client,
        "You brief a hospital administrator. Answer in 1-4 plain sentences using ONLY the query result. "
        "State the period or filter the query used. If the result is empty, say no matching records were found. "
        "Never invent numbers.",
        f"Question: {question}\nQuery: {sql}\nResult columns: {columns}\n"
        f"Rows{' (cut off, there are more)' if truncated else ''}: {json.dumps(rows, default=str)}",
        usage)
    return {"answer": answer, "sql": sql, "columns": columns, "rows": rows, "truncated": truncated}
