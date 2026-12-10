"""Creates hospital.db filled with MADE-UP data (no real patients)."""
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).with_name("hospital.db")

# name, beds, share of admissions, typical stay (days), typical bill
DEPARTMENTS = [
    ("Emergency", 20, 14, 1.5, 900),
    ("General Medicine", 60, 28, 4.0, 2200),
    ("Surgery", 40, 18, 4.5, 6500),
    ("Paediatrics", 30, 14, 3.0, 1500),
    ("Maternity", 30, 14, 2.5, 2800),
    ("Cardiology", 25, 8, 5.0, 5200),
    ("Orthopaedics", 25, 7, 5.5, 4800),
    ("ICU", 12, 4, 6.0, 11000),
]

SCHEMA = """
CREATE TABLE departments(id INTEGER PRIMARY KEY, name TEXT, beds INTEGER);
CREATE TABLE patients(id INTEGER PRIMARY KEY, gender TEXT, age INTEGER);
CREATE TABLE admissions(id INTEGER PRIMARY KEY, patient_id INTEGER, department_id INTEGER,
    admitted_at TEXT, discharged_at TEXT, admission_type TEXT, outcome TEXT);
CREATE TABLE appointments(id INTEGER PRIMARY KEY, patient_id INTEGER, department_id INTEGER,
    scheduled_at TEXT, status TEXT);
CREATE TABLE er_visits(id INTEGER PRIMARY KEY, patient_id INTEGER, arrived_at TEXT,
    triage_level INTEGER, wait_minutes INTEGER, admitted INTEGER);
CREATE TABLE billing(id INTEGER PRIMARY KEY, patient_id INTEGER, department_id INTEGER,
    billed_at TEXT, amount REAL, payment_status TEXT);
"""


def build(path=DB_PATH, now=None, seed=42):
    rng = random.Random(seed)
    now = now or datetime.now().replace(microsecond=0)
    start = now - timedelta(days=365)
    fmt = lambda d: d.strftime("%Y-%m-%d %H:%M:%S")
    moment = lambda day: day.replace(hour=rng.randrange(24), minute=rng.randrange(60), second=0)

    Path(path).unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO departments VALUES (?,?,?)",
                    [(i, d[0], d[1]) for i, d in enumerate(DEPARTMENTS, 1)])
    patients = 3000
    con.executemany("INSERT INTO patients VALUES (?,?,?)",
                    [(i, rng.choice(["Female", "Male"]), rng.randrange(0, 91))
                     for i in range(1, patients + 1)])
    ids = range(1, len(DEPARTMENTS) + 1)
    weights = [d[2] for d in DEPARTMENTS]
    pick_dept = lambda: rng.choices(ids, weights)[0]
    pick_patient = lambda: rng.randrange(1, patients + 1)

    # Start 30 days early so beds are already occupied on day one.
    for offset in range(-30, 366):
        day = start + timedelta(days=offset)
        for _ in range(rng.randint(24, 40)):
            dept = pick_dept()
            admitted = moment(day)
            if admitted > now:
                continue
            stay = max(0.2, rng.expovariate(1 / DEPARTMENTS[dept - 1][3]))
            discharged = admitted + timedelta(days=stay)
            done = discharged <= now
            outcome = rng.choices(["Recovered", "Referred", "Died"], [93, 5, 2])[0] if done else None
            patient = pick_patient()
            con.execute("INSERT INTO admissions VALUES (NULL,?,?,?,?,?,?)",
                        (patient, dept, fmt(admitted), fmt(discharged) if done else None,
                         rng.choices(["Emergency", "Elective"], [55, 45])[0], outcome))
            if done:
                amount = round(DEPARTMENTS[dept - 1][4] * rng.uniform(0.6, 1.6), 2)
                con.execute("INSERT INTO billing VALUES (NULL,?,?,?,?,?)",
                            (patient, dept, fmt(discharged), amount,
                             rng.choices(["Paid", "Pending", "Insurance claim"], [65, 15, 20])[0]))
        if offset < 0:
            continue
        # Appointments, including two weeks into the future.
        for _ in range(rng.randint(15, 35) if day.weekday() >= 5 else rng.randint(70, 110)):
            when = day.replace(hour=rng.randrange(8, 17), minute=rng.choice([0, 15, 30, 45]), second=0)
            status = ("Scheduled" if when > now else
                      rng.choices(["Completed", "No-show", "Cancelled"], [82, 11, 7])[0])
            con.execute("INSERT INTO appointments VALUES (NULL,?,?,?,?)",
                        (pick_patient(), pick_dept(), fmt(when), status))
        for _ in range(rng.randint(40, 70)):
            arrived = moment(day)
            if arrived > now:
                continue
            level = rng.choices([1, 2, 3, 4, 5], [4, 12, 34, 34, 16])[0]
            wait = int(rng.uniform(0.4, 1.6) * [3, 12, 35, 60, 80][level - 1])
            con.execute("INSERT INTO er_visits VALUES (NULL,?,?,?,?,?)",
                        (pick_patient(), fmt(arrived), level, wait,
                         int(rng.random() < [0.8, 0.5, 0.2, 0.07, 0.02][level - 1])))
    for day in range(1, 15):
        when = (now + timedelta(days=day)).replace(hour=10, minute=0, second=0)
        con.executemany("INSERT INTO appointments VALUES (NULL,?,?,?,'Scheduled')",
                        [(pick_patient(), pick_dept(), fmt(when)) for _ in range(40)])
    con.commit()
    con.close()


if __name__ == "__main__":
    build()
    print("Created", DB_PATH)
