"""Every department page is defined here: figures, charts, tables and sample questions.

SQL parameters: :start and :end bound the chosen period, :now is the current time.
Targets are DEMONSTRATION values, not clinical standards.
"""

VERSION = "10"

def K(label, sql, unit="", target=None, good=None, drill=None):
    return dict(label=label, sql=sql, unit=unit, target=target, good=good, drill=drill)

def C(title, kind, sql):
    return dict(title=title, kind=kind, sql=sql)

def T(title, sql):
    return dict(title=title, sql=sql)

def W(col):  # "column falls inside the chosen period"
    return f"{col} >= :start AND {col} < :end"

def count(table, col, where="1"):
    return f"SELECT COUNT(*) FROM {table} WHERE {W(col)} AND ({where})"

def pct(table, col, condition, where="1"):
    return f"SELECT 100.0*AVG({condition}) FROM {table} WHERE {W(col)} AND ({where})"

def avg(table, col, expr, where="1"):
    return f"SELECT AVG({expr}) FROM {table} WHERE {W(col)} AND ({where})"

def rows(table, col, columns, where="1"):  # drill-down to records
    return f"SELECT {columns} FROM {table} WHERE {W(col)} AND ({where}) ORDER BY {col} DESC LIMIT 100"

def trend(table, col, value="COUNT(*)", where="1"):
    return f"SELECT date({col}) d, {value} v FROM {table} WHERE {W(col)} AND ({where}) GROUP BY d ORDER BY d"

def by(table, col, group, value="COUNT(*)", where="1"):
    return f"SELECT {group} k, {value} v FROM {table} WHERE {W(col)} AND ({where}) GROUP BY k ORDER BY v DESC LIMIT 12"

LOS = "julianday(discharged_at)-julianday(admitted_at)"
IN_NOW = "discharged_at IS NULL"
OCC = "SELECT 100.0*SUM(status='Occupied')/COUNT(*) FROM beds"
ADM_COLS = "id, patient_id, ward, diagnosis, clinician, admitted_at, discharged_at, outcome"
DEATH_RATE = pct("admissions", "discharged_at", "outcome='Died'")
READMIT = pct("admissions", "discharged_at", "readmission_30d")
REVENUE = f"SELECT SUM(amount) FROM bills WHERE {W('billed_at')}"
SCORECARD = f"""SELECT w.name AS Ward, w.beds AS Beds,
 (SELECT COUNT(*) FROM beds b WHERE b.ward=w.name AND b.status='Occupied') AS Occupied,
 (SELECT COUNT(*) FROM admissions WHERE ward=w.name AND {W('admitted_at')}) AS Admissions,
 (SELECT ROUND(AVG({LOS}),1) FROM admissions WHERE ward=w.name AND {W('discharged_at')}) AS "Avg stay (days)",
 (SELECT ROUND(100.0*AVG(outcome='Died'),1) FROM admissions WHERE ward=w.name AND {W('discharged_at')}) AS "Mortality %",
 (SELECT ROUND(100.0*AVG(readmission_30d),1) FROM admissions WHERE ward=w.name AND {W('discharged_at')}) AS "Readmission %",
 (SELECT COUNT(*) FROM incidents WHERE ward=w.name AND {W('occurred_at')}) AS Incidents,
 (SELECT COUNT(*) FROM infections WHERE ward=w.name AND {W('detected_at')}) AS Infections
 FROM wards w ORDER BY Admissions DESC"""

MODULES = []
def module(id, group, name, questions, kpis, charts=(), tables=()):
    MODULES.append(dict(id=id, group=group, name=name, questions=questions, kpis=list(kpis), charts=list(charts), tables=list(tables)))

module("overview", "Command", "Executive Overview",
 ["What are the five most urgent management problems today?", "Which ward is performing worst this period?"],
 [K("Bed occupancy", OCC, "%", 85, "lo", "SELECT ward, bed_no, status FROM beds ORDER BY ward LIMIT 200"),
  K("Admissions", count("admissions", "admitted_at"), drill=rows("admissions", "admitted_at", ADM_COLS)),
  K("Discharges", count("admissions", "discharged_at"), drill=rows("admissions", "discharged_at", ADM_COLS)),
  K("Emergency visits", count("ed_visits", "arrived_at")),
  K("Outpatient visits", count("opd_visits", "scheduled_at", "status='Completed'")),
  K("Operations done", count("surgeries", "scheduled_at", "status='Completed'")),
  K("Avg length of stay", avg("admissions", "discharged_at", LOS), "days", 4.5, "lo"),
  K("Inpatient mortality", DEATH_RATE, "%", 3, "lo", rows("admissions", "discharged_at", ADM_COLS, "outcome='Died'")),
  K("30-day readmission", READMIT, "%", 8, "lo", rows("admissions", "discharged_at", ADM_COLS, "readmission_30d=1")),
  K("Revenue billed", REVENUE, "money"),
  K("Patient satisfaction", avg("feedback", "given_at", "score"), "/5", 4, "hi"),
  K("Critical results unacknowledged", "SELECT COUNT(*) FROM lab_tests WHERE critical=1 AND acknowledged=0", "", 0, "lo", "SELECT id, patient_id, department, test, requested_at FROM lab_tests WHERE critical=1 AND acknowledged=0 ORDER BY requested_at DESC LIMIT 100")],
 [C("Admissions per day", "line", trend("admissions", "admitted_at")),
  C("Revenue per day", "line", trend("bills", "billed_at", "ROUND(SUM(amount))")),
  C("Attendance by service", "donut", f"SELECT 'Outpatient', COUNT(*) FROM opd_visits WHERE {W('scheduled_at')} AND status='Completed' UNION ALL SELECT 'Emergency', COUNT(*) FROM ed_visits WHERE {W('arrived_at')} UNION ALL SELECT 'Inpatient', COUNT(*) FROM admissions WHERE {W('admitted_at')}")],
 [T("Ward scorecard", SCORECARD)])

module("beds", "Patient care", "Beds & Patient Flow",
 ["Can we take 15 more patients tomorrow?", "Which ward has the most delayed discharges?"],
 [K("Beds available now", "SELECT COUNT(*) FROM beds WHERE status='Available'"),
  K("Occupied now", "SELECT COUNT(*) FROM beds WHERE status='Occupied'"),
  K("Occupancy", OCC, "%", 85, "lo"),
  K("Under cleaning", "SELECT COUNT(*) FROM beds WHERE status='Under cleaning'"),
  K("Blocked or in repair", "SELECT COUNT(*) FROM beds WHERE status IN ('Blocked (infection control)','Under maintenance')"),
  K("Fit to leave, still in bed", f"SELECT COUNT(*) FROM admissions WHERE {IN_NOW} AND discharge_ready_at IS NOT NULL", "", 5, "lo", f"SELECT patient_id, ward, diagnosis, admitted_at, discharge_ready_at FROM admissions WHERE {IN_NOW} AND discharge_ready_at IS NOT NULL ORDER BY discharge_ready_at LIMIT 100"),
  K("Avg discharge delay", avg("admissions", "discharged_at", "24*(julianday(discharged_at)-julianday(discharge_ready_at))"), "hours", 8, "lo"),
  K("Stays over 14 days now", f"SELECT COUNT(*) FROM admissions WHERE {IN_NOW} AND julianday(:now)-julianday(admitted_at)>14", "", None, "lo", f"SELECT patient_id, ward, diagnosis, admitted_at FROM admissions WHERE {IN_NOW} AND julianday(:now)-julianday(admitted_at)>14 ORDER BY admitted_at")],
 [C("Beds by status", "donut", "SELECT status, COUNT(*) FROM beds GROUP BY 1 ORDER BY 2 DESC"),
  C("Occupancy by ward now (%)", "bar", "SELECT ward, ROUND(100.0*SUM(status='Occupied')/COUNT(*)) v FROM beds GROUP BY 1 ORDER BY v DESC"),
  C("Discharges per day", "line", trend("admissions", "discharged_at"))],
 [T("Bed board", "SELECT ward AS Ward, SUM(status='Occupied') AS Occupied, SUM(status='Available') AS Available, SUM(status='Reserved') AS Reserved, SUM(status='Under cleaning') AS Cleaning, SUM(status='Under maintenance') AS Maintenance, SUM(status LIKE 'Blocked%') AS Blocked, COUNT(*) AS Total FROM beds GROUP BY ward")])

module("emergency", "Patient care", "Emergency Department",
 ["What is the average emergency wait by triage level?", "At what hours is the emergency department busiest?"],
 [K("Attendances", count("ed_visits", "arrived_at")),
  K("Wait to clinician", avg("ed_visits", "arrived_at", "mins_to_clinician"), "min", 40, "lo"),
  K("Wait to triage", avg("ed_visits", "arrived_at", "mins_to_triage"), "min", 10, "lo"),
  K("Time in department", avg("ed_visits", "arrived_at", "stay_mins"), "min", 240, "lo"),
  K("Admitted", pct("ed_visits", "arrived_at", "disposition='Admitted'"), "%"),
  K("Left without being seen", pct("ed_visits", "arrived_at", "disposition='Left without being seen'"), "%", 2, "lo"),
  K("Returned within 72h", pct("ed_visits", "arrived_at", "returned_72h"), "%", 4, "lo"),
  K("Deaths", count("ed_visits", "arrived_at", "disposition='Died'"), "", None, "lo", rows("ed_visits", "arrived_at", "patient_id, arrived_at, complaint, triage_level, mins_to_clinician", "disposition='Died'"))],
 [C("Attendances per day", "line", trend("ed_visits", "arrived_at")),
  C("Arrivals by hour", "bar", f"SELECT strftime('%H', arrived_at)||':00', COUNT(*) FROM ed_visits WHERE {W('arrived_at')} GROUP BY 1 ORDER BY 1"),
  C("By triage level (1 = most urgent)", "bar", f"SELECT 'Level '||triage_level, COUNT(*) FROM ed_visits WHERE {W('arrived_at')} GROUP BY 1 ORDER BY 1"),
  C("Outcome", "donut", by("ed_visits", "arrived_at", "disposition"))],
 [T("Presenting complaints", f"SELECT complaint AS Complaint, COUNT(*) AS Visits, ROUND(AVG(mins_to_clinician)) AS \"Avg wait (min)\" FROM ed_visits WHERE {W('arrived_at')} GROUP BY 1 ORDER BY 2 DESC")])

module("outpatient", "Patient care", "Outpatient Clinics",
 ["Which clinic has the longest waiting time?", "Which clinic has the highest no-show rate?"],
 [K("Visits completed", count("opd_visits", "scheduled_at", "status='Completed'")),
  K("New patients", count("opd_visits", "scheduled_at", "status='Completed' AND visit_type='New'")),
  K("Average wait", avg("opd_visits", "scheduled_at", "wait_mins"), "min", 40, "lo"),
  K("Consultation time", avg("opd_visits", "scheduled_at", "consult_mins"), "min"),
  K("No-show rate", pct("opd_visits", "scheduled_at", "status='No-show'"), "%", 10, "lo"),
  K("Cancellation rate", pct("opd_visits", "scheduled_at", "status='Cancelled'"), "%", 5, "lo"),
  K("Referral rate", pct("opd_visits", "scheduled_at", "referred", "status='Completed'"), "%")],
 [C("Visits per day", "line", trend("opd_visits", "scheduled_at", where="status='Completed'")),
  C("Visits by clinic", "bar", by("opd_visits", "scheduled_at", "clinic", where="status='Completed'")),
  C("Common diagnoses", "bar", by("opd_visits", "scheduled_at", "diagnosis", where="diagnosis IS NOT NULL"))],
 [T("Clinic performance", f"SELECT clinic AS Clinic, SUM(status='Completed') AS Seen, ROUND(AVG(wait_mins)) AS \"Avg wait (min)\", ROUND(100.0*AVG(status='No-show'),1) AS \"No-show %\" FROM opd_visits WHERE {W('scheduled_at')} GROUP BY 1 ORDER BY 3 DESC")])

module("inpatient", "Patient care", "Inpatient & Wards",
 ["Why has the length of stay in the Medical Ward increased over the last three months?", "Which diagnoses account for the longest admissions?"],
 [K("Current inpatients", f"SELECT COUNT(*) FROM admissions WHERE {IN_NOW}"),
  K("Avg length of stay", avg("admissions", "discharged_at", LOS), "days", 4.5, "lo"),
  K("Medical Ward stay", avg("admissions", "discharged_at", LOS, "ward='Medical Ward'"), "days", 5.5, "lo"),
  K("Discharged home", pct("admissions", "discharged_at", "outcome='Discharged home'"), "%"),
  K("Referred out", pct("admissions", "discharged_at", "outcome='Referred'"), "%"),
  K("Absconded", count("admissions", "discharged_at", "outcome='Absconded'"), "", 0, "lo")],
 [C("Average stay by ward (days)", "bar", by("admissions", "discharged_at", "ward", f"ROUND(AVG({LOS}),1)")),
  C("Medical Ward average stay, monthly (days)", "line", f"SELECT substr(discharged_at,1,7) d, ROUND(AVG({LOS}),2) FROM admissions WHERE ward='Medical Ward' AND discharged_at IS NOT NULL GROUP BY d ORDER BY d"),
  C("Admission type", "donut", by("admissions", "admitted_at", "admission_type"))],
 [T("Longest-stay diagnoses", f"SELECT specialty AS Specialty, diagnosis AS Diagnosis, COUNT(*) AS Cases, ROUND(AVG({LOS}),1) AS \"Avg stay (days)\" FROM admissions WHERE {W('discharged_at')} GROUP BY 1,2 HAVING Cases>=3 ORDER BY 4 DESC LIMIT 12")])

module("theatre", "Patient care", "Surgery & Theatre",
 ["Why are operations being cancelled?", "Which surgeon performed the most procedures?"],
 [K("Operations done", count("surgeries", "scheduled_at", "status='Completed'")),
  K("Cancelled or postponed", pct("surgeries", "scheduled_at", "status<>'Completed'"), "%", 8, "lo", rows("surgeries", "scheduled_at", "patient_id, specialty, scheduled_at, status, cancel_reason", "status<>'Completed'")),
  K("Emergency cases", pct("surgeries", "scheduled_at", "urgency='Emergency'", "status='Completed'"), "%"),
  K("Avg procedure", avg("surgeries", "scheduled_at", "duration_mins"), "min"),
  K("Avg start delay", avg("surgeries", "scheduled_at", "start_delay_mins"), "min", 15, "lo"),
  K("Turnover time", avg("surgeries", "scheduled_at", "turnover_mins"), "min", 30, "lo"),
  K("Surgical-site infection", pct("surgeries", "scheduled_at", "surgical_site_infection", "status='Completed'"), "%", 2.5, "lo"),
  K("Return to theatre", pct("surgeries", "scheduled_at", "return_to_theatre", "status='Completed'"), "%", 2, "lo")],
 [C("Operations per day", "line", trend("surgeries", "scheduled_at", where="status='Completed'")),
  C("Reasons for cancellation", "bar", by("surgeries", "scheduled_at", "cancel_reason", where="cancel_reason IS NOT NULL")),
  C("By specialty", "donut", by("surgeries", "scheduled_at", "specialty"))],
 [T("Theatre use", f"SELECT theatre AS Theatre, SUM(status='Completed') AS Cases, ROUND(SUM(duration_mins)/60.0) AS \"Operating hours\", SUM(status<>'Completed') AS \"Not done\" FROM surgeries WHERE {W('scheduled_at')} GROUP BY 1")])

module("maternal", "Patient care", "Maternal, Neonatal & Child",
 ["What is our caesarean section rate and how has it changed?", "What are the commonest paediatric diagnoses?"],
 [K("Deliveries", count("deliveries", "delivered_at")),
  K("Caesarean rate", pct("deliveries", "delivered_at", "mode LIKE '%caesarean'"), "%", 25, "lo"),
  K("Antenatal visits", count("anc_visits", "visited_at")),
  K("High-risk antenatal", pct("anc_visits", "visited_at", "high_risk"), "%"),
  K("Postpartum haemorrhage", count("deliveries", "delivered_at", "pph=1"), "", None, "lo", rows("deliveries", "delivered_at", "patient_id, delivered_at, mode, outcome, gestation_weeks", "pph=1")),
  K("Maternal deaths", count("deliveries", "delivered_at", "maternal_death=1"), "", 0, "lo", rows("deliveries", "delivered_at", "patient_id, delivered_at, mode, outcome", "maternal_death=1")),
  K("Stillbirths", count("deliveries", "delivered_at", "outcome='Stillbirth'"), "", None, "lo"),
  K("Low birth weight", pct("deliveries", "delivered_at", "birth_weight_g<2500"), "%", 10, "lo"),
  K("Neonatal deaths", count("deliveries", "delivered_at", "neonatal_death=1"), "", 0, "lo"),
  K("Paediatric admissions", count("admissions", "admitted_at", "ward='Paediatric Ward'"))],
 [C("Deliveries per day", "line", trend("deliveries", "delivered_at")),
  C("Mode of delivery", "donut", by("deliveries", "delivered_at", "mode")),
  C("Paediatric diagnoses", "bar", by("admissions", "admitted_at", "diagnosis", where="ward='Paediatric Ward'")),
  C("Neonatal diagnoses", "bar", by("admissions", "admitted_at", "diagnosis", where="ward='Neonatal Unit'"))])

module("quality", "Safety", "Clinical Quality & Safety",
 ["Which wards have the most patient falls?", "How complete is our clinical documentation?"],
 [K("Inpatient deaths", count("admissions", "discharged_at", "outcome='Died'"), "", None, "lo", rows("admissions", "discharged_at", ADM_COLS, "outcome='Died'")),
  K("Mortality rate", DEATH_RATE, "%", 3, "lo"),
  K("30-day readmission", READMIT, "%", 8, "lo", rows("admissions", "discharged_at", ADM_COLS, "readmission_30d=1")),
  K("Safety incidents", count("incidents", "occurred_at"), "", None, "lo", rows("incidents", "occurred_at", "id, occurred_at, ward, type, severity, status")),
  K("Patient falls", count("incidents", "occurred_at", "type='Patient fall'"), "", None, "lo"),
  K("Medication errors", count("incidents", "occurred_at", "type='Medication error'"), "", None, "lo"),
  K("Discharge summaries done", pct("admissions", "discharged_at", "discharge_summary_done"), "%", 95, "hi", rows("admissions", "discharged_at", ADM_COLS, "discharge_summary_done=0")),
  K("VTE risk assessed", pct("admissions", "admitted_at", "vte_assessed"), "%", 90, "hi")],
 [C("Incidents by type", "bar", by("incidents", "occurred_at", "type")),
  C("Incidents by severity", "donut", by("incidents", "occurred_at", "severity")),
  C("Mortality by diagnosis (deaths)", "bar", by("admissions", "discharged_at", "diagnosis", where="outcome='Died'"))],
 [T("Open incidents", "SELECT occurred_at AS Date, ward AS Ward, type AS Type, severity AS Severity, status AS Status FROM incidents WHERE status<>'Closed' ORDER BY occurred_at DESC LIMIT 25"),
  T("Mortality and readmission by specialty", f"SELECT specialty AS Specialty, COUNT(*) AS Discharges, ROUND(100.0*AVG(outcome='Died'),1) AS \"Mortality %\", ROUND(100.0*AVG(readmission_30d),1) AS \"Readmission %\" FROM admissions WHERE {W('discharged_at')} GROUP BY 1 ORDER BY 3 DESC")])

module("infection", "Safety", "Infection Prevention",
 ["Is there any sign of an infection outbreak?", "Are there unusual patterns in antibiotic prescribing?"],
 [K("Hospital-acquired infections", count("infections", "detected_at"), "", None, "lo", rows("infections", "detected_at", "id, detected_at, ward, type, organism, multidrug_resistant")),
  K("Drug-resistant cases", count("infections", "detected_at", "multidrug_resistant=1"), "", None, "lo"),
  K("Surgical-site infections", count("infections", "detected_at", "type='Surgical-site infection'"), "", None, "lo"),
  K("Hand hygiene", avg("ipc_audits", "day", "compliance_pct", "audit='Hand hygiene'"), "%", 80, "hi"),
  K("Environmental cleaning", avg("ipc_audits", "day", "compliance_pct", "audit='Environmental cleaning'"), "%", 90, "hi"),
  K("Antibiotic share of prescriptions", pct("prescriptions", "prescribed_at", "antibiotic"), "%", 30, "lo"),
  K("Culture before antibiotics", pct("prescriptions", "prescribed_at", "culture_taken", "antibiotic=1"), "%", 50, "hi")],
 [C("Infections per day", "line", trend("infections", "detected_at")),
  C("Infections by ward", "bar", by("infections", "detected_at", "ward")),
  C("Organisms", "donut", by("infections", "detected_at", "organism"))],
 [T("Hand hygiene by ward", f"SELECT ward AS Ward, ROUND(AVG(compliance_pct),1) AS \"Compliance %\" FROM ipc_audits WHERE audit='Hand hygiene' AND {W('day')} GROUP BY 1 ORDER BY 2")])

module("diagnostics", "Services", "Laboratory & Radiology",
 ["Which laboratory test has the slowest turnaround?", "How many critical results are unacknowledged?"],
 [K("Lab tests requested", count("lab_tests", "requested_at")),
  K("Pending now", "SELECT COUNT(*) FROM lab_tests WHERE status='Pending'"),
  K("Lab turnaround", avg("lab_tests", "requested_at", "turnaround_mins", "test<>'Blood culture'"), "min", 100, "lo"),
  K("Sample rejection", pct("lab_tests", "requested_at", "rejected"), "%", 2, "lo"),
  K("Critical unacknowledged", "SELECT COUNT(*) FROM lab_tests WHERE critical=1 AND acknowledged=0", "", 0, "lo", "SELECT id, patient_id, department, test, requested_at FROM lab_tests WHERE critical=1 AND acknowledged=0 ORDER BY requested_at DESC LIMIT 100"),
  K("Imaging studies", count("imaging", "requested_at")),
  K("Awaiting report", "SELECT COUNT(*) FROM imaging WHERE status='Awaiting report'"),
  K("Report turnaround", avg("imaging", "requested_at", "report_hours"), "hours", 12, "lo")],
 [C("Lab turnaround, daily average (min, excluding cultures)", "line", trend("lab_tests", "requested_at", "ROUND(AVG(turnaround_mins))", "test<>'Blood culture'")),
  C("Tests by type", "bar", by("lab_tests", "requested_at", "test")),
  C("Imaging by modality", "donut", by("imaging", "requested_at", "modality"))],
 [T("Turnaround by test", f"SELECT test AS Test, COUNT(*) AS Requested, ROUND(AVG(turnaround_mins)) AS \"Avg turnaround (min)\", ROUND(100.0*AVG(rejected),1) AS \"Rejected %\" FROM lab_tests WHERE {W('requested_at')} GROUP BY 1 ORDER BY 3 DESC")])

module("pharmacy", "Services", "Pharmacy & Medication",
 ["Which essential medicines are out of stock or below reorder level?", "Which department prescribes the most antibiotics?"],
 [K("Prescriptions", count("prescriptions", "prescribed_at")),
  K("Avg dispensing time", avg("prescriptions", "prescribed_at", "dispense_mins"), "min", 30, "lo"),
  K("Partially dispensed", pct("prescriptions", "prescribed_at", "status='Partially dispensed'"), "%", 3, "lo"),
  K("Dispensing errors", pct("prescriptions", "prescribed_at", "error"), "%", 0.5, "lo"),
  K("Generic prescribing", pct("prescriptions", "prescribed_at", "generic"), "%", 80, "hi"),
  K("Essential out of stock", "SELECT COUNT(*) FROM drug_stock WHERE essential=1 AND stock_units=0", "", 0, "lo", "SELECT * FROM drug_stock WHERE essential=1 AND stock_units=0"),
  K("Below reorder level", "SELECT COUNT(*) FROM drug_stock WHERE stock_units<reorder_level", "", 0, "lo", "SELECT * FROM drug_stock WHERE stock_units<reorder_level"),
  K("Inventory value", "SELECT SUM(stock_units*unit_cost) FROM drug_stock", "money")],
 [C("Prescriptions per day", "line", trend("prescriptions", "prescribed_at")),
  C("Most prescribed", "bar", by("prescriptions", "prescribed_at", "drug")),
  C("Antibiotics by department", "bar", by("prescriptions", "prescribed_at", "department", where="antibiotic=1"))],
 [T("Medicine stock", "SELECT drug AS Medicine, stock_units AS Stock, reorder_level AS \"Reorder level\", ROUND(30.0*stock_units/monthly_use) AS \"Days left\", expiry_date AS Expiry FROM drug_stock ORDER BY 4")])

module("workforce", "Resources", "Workforce",
 ["Which wards are short of nurses?", "Which staff licences have expired or expire within 60 days?"],
 [K("Employees", "SELECT COUNT(*) FROM staff WHERE status<>'Left'"),
  K("On duty now", "SELECT COUNT(*) FROM staff WHERE status='On duty'"),
  K("On leave", "SELECT COUNT(*) FROM staff WHERE status='Leave'"),
  K("Nurse shift coverage", f"SELECT 100.0*SUM(nurses_present)/SUM(nurses_required) FROM shifts WHERE {W('day')}", "%", 95, "hi"),
  K("Overtime hours", f"SELECT SUM(overtime_hours) FROM shifts WHERE {W('day')}", "", None, "lo"),
  K("Left in last 12 months", "SELECT COUNT(*) FROM staff WHERE status='Left'"),
  K("Licences expired or due", "SELECT COUNT(*) FROM staff WHERE status<>'Left' AND licence_expiry<date(:now,'+60 day') AND role NOT IN ('Support','Administrative','Insurance officer')", "", 0, "lo", "SELECT id, role, department, licence_expiry FROM staff WHERE status<>'Left' AND licence_expiry<date(:now,'+60 day') AND role NOT IN ('Support','Administrative','Insurance officer') ORDER BY licence_expiry"),
  K("Mandatory training done", "SELECT 100.0*AVG(training_complete) FROM staff WHERE status<>'Left'", "%", 90, "hi")],
 [C("Staff by role", "bar", "SELECT role, COUNT(*) v FROM staff WHERE status<>'Left' GROUP BY 1 ORDER BY v DESC"),
  C("Shift coverage by ward (%)", "bar", f"SELECT ward, ROUND(100.0*SUM(nurses_present)/SUM(nurses_required),1) v FROM shifts WHERE {W('day')} GROUP BY 1 ORDER BY v"),
  C("Overtime per day (hours)", "line", f"SELECT day, ROUND(SUM(overtime_hours)) FROM shifts WHERE {W('day')} GROUP BY 1 ORDER BY 1")])

module("finance", "Money", "Finance & Revenue",
 ["Which department generates the most revenue?", "Where are we spending more than budget?"],
 [K("Revenue billed", REVENUE, "money"),
  K("Collected so far", f"SELECT SUM(amount) FROM bills WHERE {W('billed_at')} AND status='Paid'", "money"),
  K("Collection rate", f"SELECT 100.0*SUM((status='Paid')*amount)/SUM(amount) FROM bills WHERE {W('billed_at')}", "%", 85, "hi"),
  K("Outstanding (all time)", "SELECT SUM(amount) FROM bills WHERE status='Pending'", "money", None, "lo"),
  K("Written off", f"SELECT SUM(amount) FROM bills WHERE {W('billed_at')} AND status='Written off'", "money", None, "lo"),
  K("Unbilled services found", f"SELECT SUM(estimated_value) FROM unbilled_services WHERE {W('service_date')}", "money", None, "lo", rows("unbilled_services", "service_date", "id, service_date, department, item, estimated_value")),
  K("Operating margin, 12 months", "SELECT 100.0*((SELECT SUM(amount) FROM bills WHERE status<>'Written off')-(SELECT SUM(amount) FROM expenses))/(SELECT SUM(amount) FROM bills WHERE status<>'Written off')", "%", 5, "hi")],
 [C("Revenue by month", "line", "SELECT substr(billed_at,1,7) d, ROUND(SUM(amount)) FROM bills GROUP BY d ORDER BY d"),
  C("Revenue by department", "bar", by("bills", "billed_at", "department", "ROUND(SUM(amount))")),
  C("Revenue by payer", "donut", by("bills", "billed_at", "payer", "ROUND(SUM(amount))"))],
 [T("Spending against budget, last 3 months", "SELECT category AS Category, ROUND(SUM(amount)) AS Spent, ROUND(SUM(budget)) AS Budget, ROUND(100.0*SUM(amount)/SUM(budget)-100,1) AS \"Over budget %\" FROM expenses WHERE month>=substr(date(:now,'-2 month','start of month'),1,7) GROUP BY 1 ORDER BY 4 DESC")])

module("insurance", "Money", "Insurance & Claims",
 ["Which insurer rejects the most claims and why?", "How much money is waiting in unsubmitted or pending claims?"],
 [K("Claims raised", count("claims", "service_date")),
  K("Amount claimed", f"SELECT SUM(claim_amount) FROM claims WHERE {W('service_date')}", "money"),
  K("Rejection rate", pct("claims", "submitted_at", "status='Rejected'", "status IN ('Paid','Approved','Rejected')"), "%", 8, "lo", rows("claims", "submitted_at", "id, insurer, department, claim_amount, rejection_reason", "status='Rejected'")),
  K("Rejected value", f"SELECT SUM(claim_amount) FROM claims WHERE status='Rejected' AND {W('submitted_at')}", "money", None, "lo"),
  K("Awaiting decision", "SELECT SUM(claim_amount) FROM claims WHERE status='Pending'", "money"),
  K("Not yet submitted", "SELECT SUM(claim_amount) FROM claims WHERE status='Not yet submitted'", "money", None, "lo", "SELECT id, insurer, department, service_date, claim_amount FROM claims WHERE status='Not yet submitted' ORDER BY service_date LIMIT 100"),
  K("Days to payment", "SELECT AVG(julianday(paid_at)-julianday(submitted_at)) FROM claims WHERE paid_at >= :start AND paid_at < :end", "days", 30, "lo")],
 [C("Claims by insurer", "donut", by("claims", "service_date", "insurer", "ROUND(SUM(claim_amount))")),
  C("Rejection reasons", "bar", by("claims", "submitted_at", "rejection_reason", where="status='Rejected'")),
  C("Claims submitted per day", "line", trend("claims", "submitted_at"))],
 [T("Insurer performance", f"SELECT insurer AS Insurer, COUNT(*) AS Claims, ROUND(SUM(claim_amount)) AS Claimed, ROUND(100.0*SUM(status='Rejected')/NULLIF(SUM(status IN ('Paid','Approved','Rejected')),0),1) AS \"Rejected %\", ROUND(AVG(julianday(paid_at)-julianday(submitted_at))) AS \"Days to pay\" FROM claims WHERE {W('service_date')} GROUP BY 1 ORDER BY 4 DESC")])

module("experience", "Resources", "Patient Experience",
 ["What do patients complain about most?", "Which department has the lowest satisfaction?"],
 [K("Satisfaction score", avg("feedback", "given_at", "score"), "/5", 4, "hi"),
  K("Would recommend", pct("feedback", "given_at", "would_recommend"), "%", 75, "hi"),
  K("Feedback received", count("feedback", "given_at")),
  K("Complaints", count("complaints", "opened_at"), "", None, "lo", rows("complaints", "opened_at", "id, opened_at, department, category, severity, resolved_at")),
  K("Unresolved now", "SELECT COUNT(*) FROM complaints WHERE resolved_at IS NULL", "", 5, "lo", "SELECT id, opened_at, department, category, severity FROM complaints WHERE resolved_at IS NULL ORDER BY opened_at"),
  K("Days to resolve", avg("complaints", "opened_at", "julianday(resolved_at)-julianday(opened_at)"), "days", 7, "lo")],
 [C("Satisfaction by day", "line", trend("feedback", "given_at", "ROUND(AVG(score),2)")),
  C("Satisfaction by department", "bar", by("feedback", "given_at", "department", "ROUND(AVG(score),2)")),
  C("Feedback themes (low scores)", "bar", by("feedback", "given_at", "theme", where="score<=2"))])

module("biomedical", "Resources", "Biomedical Engineering",
 ["Which critical equipment is out of service right now?", "Which equipment has the most breakdowns and repair costs?"],
 [K("Equipment items", "SELECT COUNT(*) FROM equipment"),
  K("Functional", "SELECT 100.0*AVG(status='Functional') FROM equipment", "%", 95, "hi"),
  K("Critical items down", "SELECT COUNT(*) FROM equipment WHERE critical=1 AND status<>'Functional'", "", 0, "lo", "SELECT asset_tag, name, department, status FROM equipment WHERE critical=1 AND status<>'Functional'"),
  K("Maintenance overdue", "SELECT COUNT(*) FROM equipment WHERE next_ppm_due<date(:now)", "", 5, "lo", "SELECT asset_tag, name, department, last_ppm, next_ppm_due FROM equipment WHERE next_ppm_due<date(:now) ORDER BY next_ppm_due"),
  K("Calibration overdue", "SELECT COUNT(*) FROM equipment WHERE calibration_due<date(:now)", "", 0, "lo", "SELECT asset_tag, name, department, calibration_due FROM equipment WHERE calibration_due<date(:now)"),
  K("Open work orders", "SELECT COUNT(*) FROM work_orders WHERE closed_at IS NULL", "", None, "lo"),
  K("Repair turnaround", avg("work_orders", "opened_at", "24*(julianday(closed_at)-julianday(opened_at))", "kind='Corrective'"), "hours", 48, "lo"),
  K("Repair and service cost", f"SELECT SUM(cost) FROM work_orders WHERE {W('opened_at')}", "money"),
  K("Older than 8 years", "SELECT COUNT(*) FROM equipment WHERE purchased_on<date(:now,'-8 year')")],
 [C("Equipment status", "donut", "SELECT status, COUNT(*) FROM equipment GROUP BY 1 ORDER BY 2 DESC"),
  C("Breakdowns by equipment type", "bar", f"SELECT e.name, COUNT(*) v FROM work_orders w JOIN equipment e ON e.id=w.equipment_id WHERE w.kind='Corrective' AND {W('w.opened_at')} GROUP BY 1 ORDER BY v DESC LIMIT 12"),
  C("Faults", "bar", by("work_orders", "opened_at", "fault", where="kind='Corrective'"))],
 [T("Not working now", "SELECT e.asset_tag AS Tag, e.name AS Equipment, e.department AS Location, e.status AS Status, MIN(w.opened_at) AS Since FROM equipment e LEFT JOIN work_orders w ON w.equipment_id=e.id AND w.closed_at IS NULL WHERE e.status<>'Functional' GROUP BY e.id ORDER BY e.critical DESC")])

module("facilities", "Resources", "Facilities, Supplies & Transport",
 ["Which supplies are below reorder level?", "How long do ambulances take to respond to emergencies?"],
 [K("Electricity used", f"SELECT SUM(electricity_kwh) FROM facility_daily WHERE {W('day')}", "kWh"),
  K("Generator hours", f"SELECT SUM(generator_hours) FROM facility_daily WHERE {W('day')}", "hours", None, "lo"),
  K("Oxygen availability", avg("facility_daily", "day", "oxygen_supply_pct"), "%", 95, "hi"),
  K("Medical waste", f"SELECT SUM(medical_waste_kg) FROM facility_daily WHERE {W('day')}", "kg"),
  K("Open maintenance requests", "SELECT COUNT(*) FROM facility_requests WHERE closed_at IS NULL", "", 10, "lo", "SELECT id, opened_at, category, location FROM facility_requests WHERE closed_at IS NULL ORDER BY opened_at"),
  K("Supplies below reorder", "SELECT COUNT(*) FROM supplies WHERE stock_units<reorder_level", "", 0, "lo", "SELECT * FROM supplies WHERE stock_units<reorder_level"),
  K("Ambulance response", avg("ambulance_trips", "called_at", "response_mins", "purpose='Emergency pickup'"), "min", 20, "lo")],
 [C("Electricity per day (kWh)", "line", f"SELECT day, electricity_kwh FROM facility_daily WHERE {W('day')} ORDER BY day"),
  C("Maintenance requests", "bar", by("facility_requests", "opened_at", "category")),
  C("Ambulance trips", "donut", by("ambulance_trips", "called_at", "purpose"))],
 [T("Supplies", "SELECT item AS Item, category AS Category, stock_units AS Stock, reorder_level AS \"Reorder level\", lead_days AS \"Lead time (days)\" FROM supplies ORDER BY 1.0*stock_units/reorder_level")])

module("data", "Governance", "Data Quality & Governance",
 ["Which data feeds are delayed?", "How many patient records are missing allergy information?"],
 [K("Complete demographics", "SELECT 100.0*AVG(demographics_complete) FROM patients", "%", 98, "hi"),
  K("Allergy status recorded", "SELECT 100.0*AVG(allergy_recorded) FROM patients", "%", 95, "hi"),
  K("Vital signs complete", pct("admissions", "admitted_at", "vitals_complete"), "%", 95, "hi"),
  K("Diagnosis documented", pct("admissions", "admitted_at", "diagnosis_documented"), "%", 98, "hi"),
  K("Consent documented", pct("admissions", "admitted_at", "consent_documented"), "%", 95, "hi"),
  K("Discharge summaries missing", count("admissions", "discharged_at", "discharge_summary_done=0"), "", 0, "lo", rows("admissions", "discharged_at", ADM_COLS, "discharge_summary_done=0")),
  K("Delayed data feeds", "SELECT COUNT(*) FROM data_feeds WHERE status<>'OK'", "", 0, "lo")],
 [],
 [T("Data feeds", "SELECT source AS Source, last_sync AS \"Last sync\", status AS Status, records_failed AS \"Failed records\" FROM data_feeds ORDER BY status<>'OK' DESC, source")])
