"""Alerts, forecasts, risk lists and anomaly checks. Simple, explainable statistics only."""
VERSION = "10"

from collections import defaultdict
from datetime import datetime, timedelta

# severity, module, SQL returning one number, fires when, title, recommended action
RULES = [
 ("Critical", "diagnostics", "SELECT COUNT(*) FROM lab_tests WHERE critical=1 AND acknowledged=0", lambda v: v > 0, "{v} critical laboratory results not acknowledged", "Duty clinician to review and acknowledge today."),
 ("Critical", "biomedical", "SELECT COUNT(*) FROM equipment WHERE critical=1 AND status<>'Functional'", lambda v: v > 0, "{v} critical equipment items not working", "Biomedical engineering to confirm backups and repair dates."),
 ("Critical", "pharmacy", "SELECT COUNT(*) FROM drug_stock WHERE essential=1 AND stock_units=0", lambda v: v > 0, "{v} essential medicine(s) out of stock", "Emergency procurement and agree substitutes."),
 ("High", "infection", "SELECT COUNT(*) FROM infections WHERE ward='Surgical Ward' AND detected_at>=date(:now,'-14 day')", lambda v: v >= 6, "{v} infections in Surgical Ward in 14 days: possible cluster", "Infection control team to investigate and audit hand hygiene."),
 ("High", "inpatient", "SELECT 100*((SELECT AVG(julianday(discharged_at)-julianday(admitted_at)) FROM admissions WHERE ward='Medical Ward' AND discharged_at>=date(:now,'-30 day'))/(SELECT AVG(julianday(discharged_at)-julianday(admitted_at)) FROM admissions WHERE ward='Medical Ward' AND discharged_at>=date(:now,'-300 day') AND discharged_at<date(:now,'-90 day'))-1)", lambda v: v > 15, "Medical Ward length of stay up {v}% on earlier months", "Review discharge delays and diagnostic turnaround."),
 ("High", "diagnostics", "SELECT 100*((SELECT AVG(turnaround_mins) FROM lab_tests WHERE test<>'Blood culture' AND requested_at>=date(:now,'-30 day'))/(SELECT AVG(turnaround_mins) FROM lab_tests WHERE test<>'Blood culture' AND requested_at<date(:now,'-90 day'))-1)", lambda v: v > 15, "Laboratory turnaround up {v}% on earlier months", "Check staffing, analyser downtime and reagent supply."),
 ("High", "beds", "SELECT 100.0*SUM(status='Occupied')/COUNT(*) FROM beds WHERE ward='Medical Ward'", lambda v: v >= 90, "Medical Ward {v}% full", "Prioritise discharges and plan overflow beds."),
 ("High", "pharmacy", "SELECT COUNT(*) FROM drug_stock WHERE stock_units>0 AND stock_units<reorder_level", lambda v: v > 0, "{v} medicines below reorder level", "Pharmacy to raise purchase orders."),
 ("High", "insurance", "SELECT ROUND(SUM(claim_amount)) FROM claims WHERE status='Not yet submitted' AND service_date<date(:now,'-7 day')", lambda v: v > 0, "{v} in claims unsubmitted for over 7 days", "Insurance office to submit before deadlines."),
 ("Moderate", "biomedical", "SELECT COUNT(*) FROM equipment WHERE next_ppm_due<date(:now)", lambda v: v > 5, "{v} equipment items overdue for maintenance", "Schedule preventive maintenance."),
 ("Moderate", "workforce", "SELECT COUNT(*) FROM staff WHERE status<>'Left' AND licence_expiry<date(:now) AND role IN ('Doctor','Nurse','Pharmacist','Radiographer','Laboratory scientist')", lambda v: v > 0, "{v} clinical staff with expired licences", "HR to verify before next shift."),
 ("Moderate", "quality", "SELECT 100.0*AVG(discharge_summary_done) FROM admissions WHERE discharged_at>=date(:now,'-30 day')", lambda v: v < 95, "Only {v}% of discharge summaries completed", "Heads of department to clear the backlog."),
 ("Moderate", "facilities", "SELECT COUNT(*) FROM supplies WHERE stock_units<reorder_level", lambda v: v > 0, "{v} supply items below reorder level", "Procurement to reorder, allowing for lead time."),
 ("Moderate", "experience", "SELECT COUNT(*) FROM complaints WHERE resolved_at IS NULL AND severity='High'", lambda v: v > 0, "{v} serious complaints unresolved", "Quality manager to follow up."),
 ("Low", "data", "SELECT COUNT(*) FROM data_feeds WHERE status<>'OK'", lambda v: v > 0, "{v} data feed(s) delayed: some figures may be stale", "ICT to restore synchronisation."),
]


def write_alerts(con, now):
    con.execute("DELETE FROM alerts")
    for severity, module, sql, fires, title, action in RULES:
        value = con.execute(sql, {"now": str(now)}).fetchone()[0]
        if value is not None and fires(value):
            shown = f"{round(value):,}"
            con.execute("INSERT INTO alerts VALUES (?,?,?,?,?)",
                        (severity, module, title.format(v=shown), "Rule-based check on simulated records", action))
    con.commit()


def forecast(series, horizon=7):
    """series = [(date, value)] for complete days. Same-weekday average of 8 weeks, scaled by recent trend."""
    def predict(history, day):
        same = [v for d, v in history if d.weekday() == day.weekday()][-8:]
        last, before = [v for _, v in history[-14:]], [v for _, v in history[-56:]]
        trend = (sum(last) / len(last)) / (sum(before) / len(before) or 1)
        return sum(same) / len(same) * min(1.15, max(.85, trend))
    errors = [abs(predict(series[:i], series[i][0]) - series[i][1]) / series[i][1]
              for i in range(len(series) - 14, len(series)) if series[i][1]]
    last_day = series[-1][0]
    future = [(last_day + timedelta(days=i), predict(series, last_day + timedelta(days=i))) for i in range(1, horizon + 1)]
    return future, 100 * sum(errors) / max(1, len(errors))


def predictions(con, now):
    today = now.date()
    days = [today - timedelta(days=i) for i in range(90, 0, -1)]

    def daily(sql):
        found = dict(con.execute(sql))
        return [(d, found.get(str(d), 0)) for d in days]

    adm = con.execute("SELECT admitted_at, discharged_at FROM admissions WHERE discharged_at IS NULL OR discharged_at>=?",
                      (str(days[0]),)).fetchall()
    census = [(d, sum(a[:10] <= str(d) and (b is None or b[:10] > str(d)) for a, b in adm)) for d in days]
    series = [("Beds occupied at midnight (of 200)", census),
              ("Emergency attendances", daily("SELECT date(arrived_at), COUNT(*) FROM ed_visits GROUP BY 1")),
              ("Admissions", daily("SELECT date(admitted_at), COUNT(*) FROM admissions GROUP BY 1")),
              ("Discharges", daily("SELECT date(discharged_at), COUNT(*) FROM admissions WHERE discharged_at IS NOT NULL GROUP BY 1"))]
    charts = []
    for title, data in series:
        future, error = forecast(data)
        charts.append({"title": title, "error": round(error, 1),
                       "past": [[str(d), v] for d, v in data[-28:]],
                       "future": [[str(d), round(v)] for d, v in future]})

    history = defaultdict(list)
    for diagnosis, flag in con.execute("SELECT diagnosis, readmission_30d FROM admissions WHERE readmission_30d IS NOT NULL"):
        history[diagnosis].append(flag)
    rate = {k: sum(v) / len(v) for k, v in history.items()}
    risk = []
    for pid, ward, diagnosis, since, age, prior in con.execute("""SELECT a.patient_id, a.ward, a.diagnosis, a.admitted_at, p.age,
            (SELECT COUNT(*) FROM admissions x WHERE x.patient_id=a.patient_id AND x.id<>a.id)
            FROM admissions a JOIN patients p ON p.id=a.patient_id WHERE a.discharged_at IS NULL"""):
        stay = (now - datetime.fromisoformat(since)).days
        parts = [("age 65+", 2 if age >= 65 else 0), (f"{prior} earlier admission(s)", min(3, prior)),
                 ("diagnosis with higher readmission", 2 if rate.get(diagnosis, 0) > .095 else 0), ("stay over 7 days", 1 if stay > 7 else 0)]
        score = sum(p for _, p in parts)
        if score >= 3:
            risk.append([pid, ward, diagnosis, stay, score, ", ".join(n for n, p in parts if p)])
    risk.sort(key=lambda r: -r[4])

    anomalies = []
    for label, table, col, value in [("Emergency attendances", "ed_visits", "arrived_at", "COUNT(*)"), ("Admissions", "admissions", "admitted_at", "COUNT(*)"),
            ("Infections", "infections", "detected_at", "COUNT(*)"), ("Safety incidents", "incidents", "occurred_at", "COUNT(*)"),
            ("Antibiotic prescriptions", "prescriptions", "prescribed_at", "SUM(antibiotic)"), ("Lab turnaround (min)", "lab_tests", "requested_at", "AVG(turnaround_mins)"),
            ("Complaints", "complaints", "opened_at", "COUNT(*)"), ("Theatre cancellations", "surgeries", "scheduled_at", "SUM(status<>'Completed')")]:
        weeks = []
        for i in range(13):
            end = today - timedelta(days=7 * i)
            weeks.append(con.execute(f"SELECT {value} FROM {table} WHERE {col}>=? AND {col}<?", (str(end - timedelta(days=7)), str(end))).fetchone()[0] or 0)
        latest, past = weeks[0], weeks[1:]
        mean = sum(past) / 12
        sd = (sum((w - mean) ** 2 for w in past) / 11) ** .5 or 1
        z = (latest - mean) / sd
        anomalies.append([label, round(latest), round(mean, 1), round(z, 1), "Unusually high" if z > 2 else "Unusually low" if z < -2 else "Normal"])

    free = con.execute("SELECT COUNT(*) FROM beds WHERE status IN ('Available','Reserved','Under cleaning')").fetchone()[0]
    ready = con.execute("SELECT COUNT(*) FROM admissions WHERE discharged_at IS NULL AND discharge_ready_at IS NOT NULL").fetchone()[0]
    return {"charts": charts, "risk": risk[:25], "anomalies": anomalies, "free_beds": free, "ready_to_leave": ready,
            "stock": con.execute("SELECT drug, stock_units, ROUND(30.0*stock_units/monthly_use) FROM drug_stock WHERE 30.0*stock_units/monthly_use<30 ORDER BY 3").fetchall()}
