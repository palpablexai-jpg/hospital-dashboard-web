"""Builds hospital.db: a MADE-UP 200-bed secondary hospital with 12 months of records.

A few problems are planted on purpose (rising Medical Ward stay, slower laboratory,
medicine shortages, broken equipment) so the dashboard has something to find.
"""
VERSION = "11"

import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from insights import write_alerts

DB_PATH = Path(__file__).with_name("hospital.db")

# ward, specialty, beds, usual stay (days), target fill
WARDS = [("Medical Ward", "Internal Medicine", 40, 5.0, .90), ("Surgical Ward", "Surgery", 34, 4.5, .85),
         ("Paediatric Ward", "Paediatrics", 28, 3.2, .80), ("Maternity Ward", "Obstetrics & Gynaecology", 32, 2.6, .78),
         ("Orthopaedic Ward", "Orthopaedics", 20, 6.5, .82), ("Emergency Ward", "Emergency", 18, 1.2, .75),
         ("Neonatal Unit", "Neonatology", 18, 6.0, .78), ("ICU", "Critical Care", 10, 4.0, .80)]

DIAGNOSES = {
    "Internal Medicine": ["Hypertensive crisis", "Diabetes complications", "Pneumonia", "Stroke", "Heart failure", "Malaria", "Chronic kidney disease"],
    "Surgery": ["Appendicitis", "Hernia", "Intestinal obstruction", "Cholecystitis", "Abscess"],
    "Paediatrics": ["Malaria", "Pneumonia", "Gastroenteritis", "Sepsis", "Severe malnutrition", "Asthma"],
    "Obstetrics & Gynaecology": ["Normal delivery", "Caesarean delivery", "Pre-eclampsia", "Postpartum haemorrhage", "Miscarriage"],
    "Orthopaedics": ["Femur fracture", "Tibia fracture", "Hip replacement", "Spinal injury"],
    "Emergency": ["Road traffic injury", "Poisoning", "Severe malaria", "Burns", "Acute abdomen"],
    "Neonatology": ["Neonatal sepsis", "Prematurity", "Birth asphyxia", "Neonatal jaundice"],
    "Critical Care": ["Septic shock", "Respiratory failure", "Head injury", "Multi-organ failure"],
}

SCHEMA = """
CREATE TABLE wards(name TEXT PRIMARY KEY, specialty TEXT, beds INTEGER);
CREATE TABLE beds(id INTEGER PRIMARY KEY, ward TEXT, bed_no TEXT, status TEXT);
CREATE TABLE patients(id INTEGER PRIMARY KEY, sex TEXT, age INTEGER, area TEXT, registered_at TEXT, demographics_complete INTEGER, allergy_recorded INTEGER);
CREATE TABLE staff(id INTEGER PRIMARY KEY, role TEXT, department TEXT, status TEXT, hired_at TEXT, left_at TEXT, licence_expiry TEXT, training_complete INTEGER);
CREATE TABLE shifts(day TEXT, ward TEXT, shift TEXT, nurses_required INTEGER, nurses_present INTEGER, overtime_hours REAL);
CREATE TABLE admissions(id INTEGER PRIMARY KEY, patient_id INTEGER, ward TEXT, specialty TEXT, diagnosis TEXT, clinician TEXT, admitted_at TEXT, discharge_ready_at TEXT, discharged_at TEXT, admission_type TEXT, outcome TEXT, readmission_30d INTEGER, discharge_summary_done INTEGER, vitals_complete INTEGER, diagnosis_documented INTEGER, consent_documented INTEGER, vte_assessed INTEGER);
CREATE TABLE ed_visits(id INTEGER PRIMARY KEY, patient_id INTEGER, arrived_at TEXT, arrival_mode TEXT, complaint TEXT, triage_level INTEGER, mins_to_triage INTEGER, mins_to_clinician INTEGER, stay_mins INTEGER, disposition TEXT, returned_72h INTEGER);
CREATE TABLE opd_visits(id INTEGER PRIMARY KEY, patient_id INTEGER, clinic TEXT, clinician TEXT, scheduled_at TEXT, status TEXT, visit_type TEXT, wait_mins INTEGER, consult_mins INTEGER, diagnosis TEXT, referred INTEGER);
CREATE TABLE surgeries(id INTEGER PRIMARY KEY, patient_id INTEGER, specialty TEXT, surgeon TEXT, theatre TEXT, scheduled_at TEXT, urgency TEXT, status TEXT, cancel_reason TEXT, duration_mins INTEGER, start_delay_mins INTEGER, turnover_mins INTEGER, surgical_site_infection INTEGER, return_to_theatre INTEGER);
CREATE TABLE anc_visits(id INTEGER PRIMARY KEY, patient_id INTEGER, visited_at TEXT, visit_type TEXT, high_risk INTEGER);
CREATE TABLE deliveries(id INTEGER PRIMARY KEY, patient_id INTEGER, delivered_at TEXT, mode TEXT, outcome TEXT, birth_weight_g INTEGER, gestation_weeks INTEGER, pph INTEGER, hypertensive INTEGER, maternal_death INTEGER, neonatal_admission INTEGER, neonatal_death INTEGER);
CREATE TABLE incidents(id INTEGER PRIMARY KEY, occurred_at TEXT, ward TEXT, type TEXT, severity TEXT, status TEXT);
CREATE TABLE infections(id INTEGER PRIMARY KEY, detected_at TEXT, ward TEXT, type TEXT, organism TEXT, multidrug_resistant INTEGER);
CREATE TABLE ipc_audits(day TEXT, ward TEXT, audit TEXT, compliance_pct REAL);
CREATE TABLE lab_tests(id INTEGER PRIMARY KEY, patient_id INTEGER, requested_at TEXT, department TEXT, test TEXT, status TEXT, turnaround_mins INTEGER, rejected INTEGER, critical INTEGER, acknowledged INTEGER);
CREATE TABLE imaging(id INTEGER PRIMARY KEY, patient_id INTEGER, requested_at TEXT, department TEXT, modality TEXT, status TEXT, report_hours REAL, critical INTEGER, repeated INTEGER);
CREATE TABLE prescriptions(id INTEGER PRIMARY KEY, patient_id INTEGER, prescribed_at TEXT, department TEXT, drug TEXT, antibiotic INTEGER, broad_spectrum INTEGER, generic INTEGER, status TEXT, dispense_mins INTEGER, error INTEGER, culture_taken INTEGER);
CREATE TABLE drug_stock(drug TEXT, essential INTEGER, stock_units INTEGER, reorder_level INTEGER, monthly_use INTEGER, expiry_date TEXT, unit_cost REAL);
CREATE TABLE supplies(item TEXT, category TEXT, stock_units INTEGER, reorder_level INTEGER, monthly_use INTEGER, expiry_date TEXT, lead_days INTEGER);
CREATE TABLE equipment(id INTEGER PRIMARY KEY, asset_tag TEXT, name TEXT, department TEXT, critical INTEGER, status TEXT, purchased_on TEXT, last_ppm TEXT, next_ppm_due TEXT, calibration_due TEXT, replacement_cost REAL);
CREATE TABLE work_orders(id INTEGER PRIMARY KEY, equipment_id INTEGER, opened_at TEXT, closed_at TEXT, kind TEXT, fault TEXT, cost REAL, downtime_hours REAL);
CREATE TABLE facility_daily(day TEXT, electricity_kwh REAL, water_m3 REAL, generator_hours REAL, oxygen_supply_pct REAL, laundry_kg REAL, meals_served INTEGER, medical_waste_kg REAL);
CREATE TABLE facility_requests(id INTEGER PRIMARY KEY, opened_at TEXT, closed_at TEXT, category TEXT, location TEXT);
CREATE TABLE ambulance_trips(id INTEGER PRIMARY KEY, called_at TEXT, purpose TEXT, response_mins INTEGER, distance_km REAL);
CREATE TABLE bills(id INTEGER PRIMARY KEY, patient_id INTEGER, billed_at TEXT, department TEXT, service TEXT, payer TEXT, amount REAL, status TEXT);
CREATE TABLE claims(id INTEGER PRIMARY KEY, patient_id INTEGER, insurer TEXT, department TEXT, service_date TEXT, submitted_at TEXT, claim_amount REAL, approved_amount REAL, status TEXT, rejection_reason TEXT, paid_at TEXT);
CREATE TABLE expenses(month TEXT, category TEXT, amount REAL, budget REAL);
CREATE TABLE unbilled_services(id INTEGER PRIMARY KEY, service_date TEXT, department TEXT, item TEXT, estimated_value REAL);
CREATE TABLE feedback(id INTEGER PRIMARY KEY, given_at TEXT, department TEXT, score INTEGER, would_recommend INTEGER, theme TEXT);
CREATE TABLE complaints(id INTEGER PRIMARY KEY, opened_at TEXT, department TEXT, category TEXT, severity TEXT, resolved_at TEXT);
CREATE TABLE data_feeds(source TEXT, last_sync TEXT, status TEXT, records_failed INTEGER);
CREATE TABLE alerts(severity TEXT, module TEXT, title TEXT, detail TEXT, recommended_action TEXT);
"""


def build(path=DB_PATH, now=None, seed=42):
    R = random.Random(seed)
    now = (now or datetime.now()).replace(microsecond=0)
    Path(path).unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)

    f = lambda d: None if d is None else d.strftime("%Y-%m-%d %H:%M:%S")
    day = lambda d: d.strftime("%Y-%m-%d")
    chance = lambda p: int(R.random() < p)
    pick = lambda items, weights=None: R.choices(items, weights)[0]
    pid = lambda: R.randrange(1, 24001)
    start = now - timedelta(days=365)
    midnight = now.replace(hour=0, minute=0, second=0)
    days = [midnight - timedelta(days=i) for i in range(365, -1, -1)]
    at = lambda d, lo=0, hi=24: d.replace(hour=R.randrange(lo, hi), minute=R.randrange(60))
    recent = lambda d: max(0.0, 1 - (now - d).days / 90)  # 0 → 1 over the last 3 months

    def insert(table, rows):
        if rows:
            con.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", rows)

    insert("wards", [(w[0], w[1], w[2]) for w in WARDS])
    areas = ["Central", "North", "South", "East", "West", "Outside district"]
    insert("patients", [(i, pick(["Female", "Male"], [56, 44]), int(R.triangular(0, 90, 24)), pick(areas, [30, 18, 17, 14, 13, 8]),
                         f(now - timedelta(days=R.randrange(0, 1500))), chance(.94), chance(.81)) for i in range(1, 24001)])

    # ---- admissions: each ward is simulated bed by bed so occupancy stays realistic
    rows, inpatients = [], {}
    for name, spec, beds, los, fill in WARDS:
        free_at = [start - timedelta(days=R.random() * los) for _ in range(beds)]
        for b in range(beds):
            t = free_at[b]
            while t < now:
                admitted = t + timedelta(days=R.expovariate(1 / (los * (1 - fill) / fill)))
                if admitted >= now:
                    break
                stay_mean = los * (1 + .45 * recent(admitted) if name == "Medical Ward" else 1)
                stay = max(.15, R.gammavariate(2, stay_mean / 2))
                delay = R.expovariate(1 / (.15 + (.9 * recent(admitted) if name == "Medical Ward" else 0)))
                ready = admitted + timedelta(days=stay)
                out = ready + timedelta(days=min(delay, 4))
                done = out <= now
                death = {"ICU": .14, "Neonatal Unit": .05, "Medical Ward": .045, "Emergency Ward": .03}.get(name, .012)
                outcome = pick(["Discharged home", "Referred", "Died", "Absconded"], [1 - death - .05, .04, death, .01]) if done else None
                rows.append((None, pid(), name, spec, pick(DIAGNOSES[spec]), f"Dr {spec[:3].upper()}-{R.randrange(1, 6)}",
                             f(admitted), f(ready) if ready <= now else None, f(out) if done else None,
                             pick(["Emergency", "Elective"], [62, 38]), outcome, chance(.085) if done else None,
                             chance(.86) if done else None, chance(.91), chance(.95), chance(.89), chance(.78)))
                if not done:
                    inpatients[name] = inpatients.get(name, 0) + 1
                t = out + timedelta(hours=R.uniform(1, 5))
    insert("admissions", rows)

    beds_rows, n = [], 0
    for name, _, beds, *_ in WARDS:
        occupied = inpatients.get(name, 0)
        others = [pick(["Available", "Reserved", "Under cleaning", "Under maintenance", "Blocked (infection control)"], [68, 10, 12, 6, 4])
                  for _ in range(beds - occupied)]
        for i, status in enumerate(["Occupied"] * occupied + others, 1):
            n += 1
            beds_rows.append((n, name, f"{name.split()[0][:3].upper()}-{i:02d}", status))
    insert("beds", beds_rows)

    # ---- workforce
    staff = [("Doctor", s, c) for s, c in [("Internal Medicine", 9), ("Surgery", 7), ("Paediatrics", 6), ("Obstetrics & Gynaecology", 6), ("Orthopaedics", 3), ("Emergency", 8), ("Neonatology", 2), ("Critical Care", 3)]]
    staff += [("Nurse", w[0], int(w[2] * .9)) for w in WARDS] + [("Nurse", "Outpatient", 18), ("Nurse", "Theatre", 14)]
    staff += [("Laboratory scientist", "Laboratory", 16), ("Radiographer", "Radiology", 7), ("Pharmacist", "Pharmacy", 12), ("Biomedical engineer", "Biomedical Engineering", 4), ("Biomedical technician", "Biomedical Engineering", 5), ("Insurance officer", "Insurance", 6), ("Administrative", "Administration", 38), ("Support", "Facilities", 60)]
    rows = []
    for role, dept, count in staff:
        for _ in range(count):
            left = now - timedelta(days=R.randrange(360)) if R.random() < .07 else None
            rows.append((None, role, dept, "Left" if left else pick(["On duty", "Off duty", "Leave", "Absent"], [44, 45, 8, 3]),
                         day(now - timedelta(days=R.randrange(30, 3000))), day(left) if left else None,
                         day(now + timedelta(days=R.randrange(-15, 700))), chance(.83)))
    insert("staff", rows)
    rows = []
    for d in days[-120:]:
        for name, _, beds, *_ in WARDS:
            for shift in ["Morning", "Afternoon", "Night"]:
                need = max(2, round(beds / (2 if name in ("ICU", "Neonatal Unit") else 7 if shift == "Night" else 5)))
                short = .35 if name == "Medical Ward" else .15
                got = need - (R.choice([1, 1, 2]) if R.random() < short else 0)
                rows.append((day(d), name, shift, need, max(1, got), round(R.uniform(0, 3) * (3 if got < need else 1), 1)))
    insert("shifts", rows)

    # ---- emergency, outpatient, theatre, maternity
    ed, opd, surg, anc, deliv = [], [], [], [], []
    complaints_ed = ["Fever", "Road traffic injury", "Abdominal pain", "Breathing difficulty", "Chest pain", "Labour", "Convulsion", "Fall", "Burns"]
    clinics = {"General Outpatient": 70, "Internal Medicine": 30, "Paediatrics": 25, "Surgery": 15, "Orthopaedics": 14, "Antenatal": 28, "Eye": 10, "Dental": 10, "ENT": 8}
    for d in days:
        weekend = d.weekday() >= 5
        for _ in range(R.randint(48, 68) + (10 if d.weekday() == 0 else 0)):
            when = at(d)
            if when > now:
                continue
            level = pick([1, 2, 3, 4, 5], [4, 12, 34, 34, 16])
            busy = 1.4 if 17 <= when.hour <= 22 else 1
            wait = int(R.uniform(.4, 1.8) * [2, 12, 35, 60, 85][level - 1] * busy * (1 + .25 * recent(when)))
            disp = "Left without being seen" if level >= 4 and R.random() < .06 else pick(["Admitted", "Discharged", "Referred", "Died"], [[70, 5, 17, 8], [48, 42, 9, 1], [22, 73, 5, 0], [6, 92, 2, 0], [2, 96, 2, 0]][level - 1])
            ed.append((None, pid(), f(when), pick(["Walk-in", "Ambulance", "Referral"], [74, 12, 14]), pick(complaints_ed), level,
                       R.randint(1, 20), wait, int(wait + R.uniform(30, 260) + (240 if disp == "Admitted" and R.random() < .3 else 0)), disp, chance(.04)))
        for clinic, volume in clinics.items():
            for _ in range(max(1, int(volume * R.uniform(.7, 1.2) * (.2 if weekend else 1)))):
                when = d.replace(hour=R.randrange(8, 17), minute=R.choice([0, 15, 30, 45]))
                status = "Scheduled" if when > now else pick(["Completed", "No-show", "Cancelled"], [83, 12, 5])
                done = status == "Completed"
                opd.append((None, pid(), clinic, f"Dr {clinic[:3].upper()}-{R.randrange(1, 5)}", f(when), status, pick(["New", "Follow-up"], [38, 62]),
                            int(R.gammavariate(2, 28 if clinic == "General Outpatient" else 18)) if done else None, R.randint(6, 28) if done else None,
                            pick(["Hypertension", "Diabetes", "Malaria", "Upper respiratory infection", "Pregnancy care", "Back pain", "Skin infection", "Peptic ulcer"]) if done else None,
                            chance(.05) if done else 0))
        for _ in range(R.randint(1, 4) if weekend else R.randint(7, 13)):
            when = at(d, 8, 18)
            if when > now:
                continue
            spec = pick(["Surgery", "Orthopaedics", "Obstetrics & Gynaecology"], [45, 25, 30])
            status = pick(["Completed", "Cancelled", "Postponed"], [87, 8, 5])
            done = status == "Completed"
            surg.append((None, pid(), spec, f"Surgeon {spec[:3].upper()}-{R.randrange(1, 5)}", pick(["Theatre 1", "Theatre 2", "Theatre 3"]), f(when),
                         pick(["Elective", "Emergency"], [68, 32]), status,
                         None if done else pick(["Patient not prepared", "No blood available", "Equipment fault", "Staff unavailable", "Financial clearance", "Ran out of theatre time"], [20, 10, 22, 12, 24, 12]),
                         R.randint(30, 210) if done else None, int(R.expovariate(1 / 22)) if done else None, R.randint(15, 60) if done else None,
                         chance(.035) if done else 0, chance(.012) if done else 0))
        for _ in range(R.randint(18, 32) if not weekend else 4):
            when = at(d, 8, 15)
            if when <= now:
                anc.append((None, pid(), f(when), pick(["New registration", "Follow-up"], [25, 75]), chance(.16)))
        for _ in range(R.randint(5, 12)):
            when = at(d)
            if when > now:
                continue
            mode = pick(["Spontaneous vaginal", "Assisted vaginal", "Elective caesarean", "Emergency caesarean"], [67, 5, 10, 18])
            weeks = max(28, min(42, round(R.gauss(39, 1.8))))
            live = not chance(.018)
            deliv.append((None, pid(), f(when), mode, "Live birth" if live else "Stillbirth", int(R.gauss(3100, 480) - (39 - weeks) * 150 if weeks < 39 else R.gauss(3200, 420)),
                          weeks, chance(.045), chance(.06), chance(.0008), chance(.11) if live else 0, chance(.012) if live else 0))
    for t, r in [("ed_visits", ed), ("opd_visits", opd), ("surgeries", surg), ("anc_visits", anc), ("deliveries", deliv)]:
        insert(t, r)

    # ---- safety, infection control
    inc, inf, aud = [], [], []
    wards = [w[0] for w in WARDS]
    for d in days:
        if R.random() < .75:
            when = at(d)
            if when <= now:
                age = (now - when).days
                inc.append((None, f(when), pick(wards, [30, 20, 12, 12, 10, 8, 4, 4]), pick(["Patient fall", "Medication error", "Pressure injury", "Identification error", "Equipment-related", "Transfusion reaction", "Absconded patient"], [24, 30, 14, 10, 12, 4, 6]),
                            pick(["Low", "Moderate", "High", "Critical"], [55, 30, 12, 3]), "Closed" if age > 30 or R.random() < .35 else pick(["Open", "Under investigation"])))
        outbreak = (now - d).days < 12
        for _ in range(pick([0, 1, 2], [55, 33, 12]) + (1 if outbreak and R.random() < .7 else 0)):
            when = at(d)
            if when <= now:
                spike = outbreak and R.random() < .6
                inf.append((None, f(when), "Surgical Ward" if spike else pick(wards), "Surgical-site infection" if spike else pick(["Surgical-site infection", "Catheter-associated UTI", "Bloodstream infection", "Hospital-acquired pneumonia"]),
                            "MRSA" if spike else pick(["E. coli", "Klebsiella", "MRSA", "Pseudomonas", "Staph. aureus"]), 1 if spike else chance(.2)))
    for d in days[::7]:
        for w in wards:
            for audit, base in [("Hand hygiene", 78), ("PPE use", 88), ("Environmental cleaning", 90), ("Sterilisation", 97)]:
                low = 17 if w == "Surgical Ward" and audit == "Hand hygiene" and (now - d).days < 28 else 0
                aud.append((day(d), w, audit, round(min(100, max(30, R.gauss(base - low, 4))), 1)))
    insert("incidents", inc); insert("infections", inf); insert("ipc_audits", aud)

    # ---- laboratory, radiology, pharmacy
    tests = {"Full blood count": 90, "Malaria test": 45, "Electrolytes and urea": 180, "Blood glucose": 35, "Liver function": 240, "Blood culture": 3600, "Urinalysis": 50, "Crossmatch": 100}
    depts = [w[1] for w in WARDS] + ["Outpatient"]
    lab, img, rx = [], [], []
    drugs = [("Paracetamol", 0, 0), ("Amoxicillin", 1, 0), ("Ceftriaxone", 1, 1), ("Metronidazole", 1, 0), ("Ciprofloxacin", 1, 1), ("Meropenem", 1, 1), ("Artemether-lumefantrine", 0, 0), ("Amlodipine", 0, 0), ("Metformin", 0, 0), ("Insulin", 0, 0), ("Oxytocin", 0, 0), ("Magnesium sulphate", 0, 0), ("Salbutamol", 0, 0), ("Omeprazole", 0, 0), ("IV fluids", 0, 0), ("Tramadol", 0, 0)]
    for d in days:
        slow = 1 + .5 * recent(d)
        for _ in range(R.randint(150, 230)):
            when = at(d)
            if when > now:
                continue
            test = pick(list(tests), [28, 20, 14, 14, 8, 4, 9, 3])
            minutes = int(tests[test] * R.gammavariate(4, .25) * slow)
            ready = when + timedelta(minutes=minutes) <= now
            critical = chance(.025) if ready else 0
            lab.append((None, pid(), f(when), pick(depts), test, "Completed" if ready else "Pending", minutes if ready else None, chance(.022), critical,
                        int(R.random() < (.65 if (now - when).total_seconds() < 86400 else .995)) if critical else None))
        for _ in range(R.randint(25, 45)):
            when = at(d)
            if when > now:
                continue
            kind = pick(["X-ray", "Ultrasound", "CT scan", "ECG"], [45, 35, 8, 12])
            hours = round(R.gammavariate(2, {"X-ray": 5, "Ultrasound": 2, "CT scan": 14, "ECG": 1.5}[kind]), 1)
            ready = when + timedelta(hours=hours) <= now
            img.append((None, pid(), f(when), pick(depts), kind, "Reported" if ready else "Awaiting report", hours if ready else None, chance(.03), chance(.04)))
        for _ in range(R.randint(150, 220)):
            when = at(d)
            if when > now:
                continue
            name, ab, broad = pick(drugs, [20, 10, 9, 8, 5, 2, 10, 7, 6, 4, 4, 1, 4, 6, 12, 5])
            status = "Pending" if (now - when).total_seconds() < 7200 and R.random() < .5 else pick(["Dispensed", "Partially dispensed", "Not collected"], [91, 6, 3])
            rx.append((None, pid(), f(when), pick(depts), name, ab, broad, chance(.74), status, int(R.gammavariate(3, 9)) if status != "Pending" else None, chance(.006), chance(.38) if ab else None))
    insert("lab_tests", lab); insert("imaging", img); insert("prescriptions", rx)

    stock = []
    for i, (name, *_) in enumerate(drugs):
        use = R.randint(400, 6000)
        level = int(use * .5)
        qty = 0 if name == "Magnesium sulphate" else int(level * .4) if name in ("Insulin", "Ceftriaxone", "Oxytocin") else int(use * R.uniform(.8, 3))
        stock.append((name, int(name not in ("Tramadol", "Omeprazole")), qty, level, use, day(now + timedelta(days=R.choice([20, 55, 75]) if i % 5 == 0 else R.randrange(150, 700))), round(R.uniform(.1, 18), 2)))
    insert("drug_stock", stock)
    supplies = [("Surgical gloves", "Consumable"), ("Syringes", "Consumable"), ("IV cannulas", "Consumable"), ("Gauze", "Consumable"), ("Sutures", "Theatre"), ("Blood bags", "Laboratory"), ("Test reagent kits", "Laboratory"), ("X-ray film", "Radiology"), ("Oxygen masks", "Consumable"), ("Face masks", "PPE"), ("Aprons", "PPE"), ("ECG electrodes", "Consumable")]
    insert("supplies", [(n, c, int((u := R.randint(300, 4000)) * (R.uniform(.2, .4) if n in ("Blood bags", "IV cannulas") else R.uniform(.9, 3))), int(u * .5), u, day(now + timedelta(days=R.randrange(25, 600))), R.randint(5, 45)) for n, c in supplies])

    # ---- biomedical engineering
    kinds = [("Patient monitor", ["ICU", "Emergency Ward", "Surgical Ward", "Medical Ward"], 24, 1, 3500), ("Ventilator", ["ICU", "Neonatal Unit", "Theatre"], 10, 1, 22000),
             ("Anaesthetic machine", ["Theatre"], 4, 1, 30000), ("Defibrillator", ["ICU", "Emergency Ward", "Theatre", "Medical Ward"], 7, 1, 6000), ("Infusion pump", ["ICU", "Paediatric Ward", "Medical Ward", "Neonatal Unit"], 40, 0, 900),
             ("Infant incubator", ["Neonatal Unit"], 9, 1, 8000), ("Phototherapy unit", ["Neonatal Unit"], 4, 1, 2500), ("X-ray machine", ["Radiology"], 2, 1, 90000), ("Ultrasound scanner", ["Radiology", "Maternity Ward"], 5, 1, 28000), ("CT scanner", ["Radiology"], 1, 1, 350000),
             ("Haematology analyser", ["Laboratory"], 2, 1, 18000), ("Chemistry analyser", ["Laboratory"], 2, 1, 40000), ("Autoclave", ["CSSD"], 3, 1, 15000), ("Suction machine", ["Theatre", "Surgical Ward", "Maternity Ward"], 16, 0, 700), ("Oxygen concentrator", ["Medical Ward", "Paediatric Ward", "Emergency Ward"], 14, 0, 1200), ("ECG machine", ["Medical Ward", "Emergency Ward", "Outpatient"], 6, 0, 2800), ("Fetal monitor", ["Maternity Ward"], 6, 1, 3000)]
    eq, wo, n = [], [], 0
    for name, where, count, critical, cost in kinds:
        for i in range(count):
            n += 1
            bought = now - timedelta(days=R.randrange(100, 4200))
            status = pick(["Functional", "Awaiting repair", "Out of service"], [91, 6, 3])
            if n in (25, 26, 27) or (name == "Chemistry analyser" and i == 0):
                status = "Awaiting repair"
            last = now - timedelta(days=R.randrange(5, 240))
            eq.append((n, f"BME-{n:04d}", name, R.choice(where), critical, status, day(bought), day(last), day(last + timedelta(days=182)), day(now + timedelta(days=R.randrange(-40, 330))), cost))
            for _ in range(R.randint(0, 4) + (status != "Functional")):
                opened = now - timedelta(days=R.randrange(2, 365), hours=R.randrange(24))
                hours = R.gammavariate(1.5, 40)
                closed = opened + timedelta(hours=hours)
                wo.append((None, n, f(opened), f(closed) if closed < now else None, "Corrective", pick(["Power supply", "Sensor fault", "Battery", "Software error", "Mechanical wear", "Leak", "Display"]), round(R.uniform(20, cost * .06), 2), round(min(hours, (now - opened).total_seconds() / 3600), 1)))
            if status != "Functional":
                opened = now - timedelta(days=R.randrange(2, 20))
                wo.append((None, n, f(opened), None, "Corrective", pick(["Awaiting spare part", "Power supply", "Sensor fault"]), 0, round((now - opened).total_seconds() / 3600, 1)))
            wo.append((None, n, f(last), f(last + timedelta(hours=2)), "Preventive", "Scheduled maintenance", round(R.uniform(15, 150), 2), 2.0))
    insert("equipment", eq); insert("work_orders", wo)

    # ---- facilities, ambulance
    insert("facility_daily", [(day(d), round(R.gauss(3900, 260)), round(R.gauss(88, 9)), round(max(0, R.gauss(5, 2.5)), 1), round(min(100, R.gauss(93, 4)), 1), round(R.gauss(620, 60)), R.randint(430, 560), round(R.gauss(96, 12))) for d in days])
    req, amb = [], []
    for d in days:
        for _ in range(pick([0, 1, 2, 3], [20, 40, 28, 12])):
            opened = at(d)
            closed = opened + timedelta(hours=R.gammavariate(1.5, 30))
            if opened <= now:
                req.append((None, f(opened), f(closed) if closed < now else None, pick(["Plumbing", "Electrical", "Air conditioning", "Furniture", "Cleaning", "Laundry"]), pick(wards + ["Theatre", "Laboratory", "Outpatient"])))
        for _ in range(R.randint(2, 8)):
            when = at(d)
            if when <= now:
                amb.append((None, f(when), pick(["Emergency pickup", "Inter-facility transfer", "Referral out"], [55, 25, 20]), int(R.gammavariate(3, 7)), round(R.gammavariate(2, 8), 1)))
    insert("facility_requests", req); insert("ambulance_trips", amb)

    # ---- money: bills, insurance claims, expenses
    payers = ["Cash", "National insurance", "Private insurance", "Corporate"]
    insurers = ["National Health Scheme", "Crescent Health", "Unity Care", "Meridian Assurance"]
    services = {"Consultation": (25, 60), "Admission and bed": (90, 900), "Surgery": (400, 2500), "Laboratory": (8, 80), "Imaging": (25, 220), "Pharmacy": (5, 120), "Delivery": (150, 800)}
    bill, claim, unbilled = [], [], []
    for d in days:
        for _ in range(R.randint(230, 300) if d.weekday() < 5 else R.randint(130, 190)):
            when = at(d)
            if when > now:
                continue
            service = pick(list(services), [28, 9, 3, 24, 8, 26, 2])
            dept = {"Laboratory": "Laboratory", "Imaging": "Radiology", "Pharmacy": "Pharmacy", "Delivery": "Obstetrics & Gynaecology"}.get(service) or pick(depts)
            payer = pick(payers, [46, 30, 16, 8])
            amount = round(R.uniform(*services[service]), 2)
            age = (now - when).days
            status = pick(["Paid", "Pending", "Written off"], [90, 9, 1] if age > 30 else [66, 34, 0])
            bill.append((None, pid(), f(when), dept, service, payer, amount, status))
            if payer != "Cash" and R.random() < .55:
                insurer = insurers[0] if payer == "National insurance" else pick(insurers[1:])
                sent = when + timedelta(days=R.randrange(1, 12))
                if sent > now:
                    claim.append((None, pid(), insurer, dept, f(when), None, amount, None, "Not yet submitted", None, None))
                    continue
                reject = .19 if insurer == "Unity Care" else .07
                state = "Pending" if (now - sent).days < R.randrange(10, 60) else pick(["Paid", "Approved", "Rejected"], [1 - reject - .08, .08, reject])
                claim.append((None, pid(), insurer, dept, f(when), f(sent), amount, round(amount * R.uniform(.85, 1), 2) if state in ("Paid", "Approved") else (0 if state == "Rejected" else None), state,
                              pick(["Missing authorisation code", "Incomplete documentation", "Service not covered", "Late submission", "Duplicate claim"], [32, 34, 16, 10, 8]) if state == "Rejected" else None,
                              f(min(now, sent + timedelta(days=R.randrange(15, 55)))) if state == "Paid" else None))
        for _ in range(pick([0, 1, 2, 4], [35, 35, 22, 8])):
            when = at(d)
            if when <= now:
                unbilled.append((None, f(when), pick(depts + ["Laboratory", "Radiology", "Pharmacy"]), pick(["Investigation done, not billed", "Procedure not charged", "Medicine dispensed, not billed", "Unclosed encounter"]), round(R.uniform(10, 400), 2)))
    insert("bills", bill); insert("claims", claim); insert("unbilled_services", unbilled)

    # Expenses are set as a share of billing, so the margin is believable.
    monthly = dict(con.execute("SELECT substr(billed_at,1,7), SUM(amount) FROM bills GROUP BY 1"))
    full = sorted(monthly.values())[len(monthly) // 2]
    exp = []
    for month in sorted(monthly):
        part = now.day / 30 if month == now.strftime("%Y-%m") else 1
        for cat, share in [("Staff salaries", .46), ("Medicines", .15), ("Laboratory", .06), ("Consumables", .07), ("Equipment maintenance", .04), ("Utilities", .06), ("Administration", .05), ("Outsourced services", .03)]:
            budget = full * share
            exp.append((month, cat, round(budget * part * R.uniform(.93, 1.08)), round(budget * part)))
    insert("expenses", exp)

    # ---- patient experience, data feeds
    fb, comp = [], []
    themes = ["Waiting time", "Communication", "Staff attitude", "Medicine availability", "Cleanliness", "Billing", "Discharge delay", "Food"]
    areas_f = ["Outpatient", "Emergency", "Medical Ward", "Surgical Ward", "Maternity Ward", "Paediatric Ward", "Pharmacy", "Laboratory", "Insurance"]
    for d in days:
        for _ in range(R.randint(6, 14)):
            dept = pick(areas_f)
            score = pick([1, 2, 3, 4, 5], [10, 15, 24, 31, 20] if dept in ("Emergency", "Outpatient") else [4, 8, 18, 40, 30])
            theme = pick(themes, [34, 14, 12, 11, 7, 12, 5, 5])
            when = at(d)
            if when <= now:
                fb.append((None, f(when), dept, score, int(score >= 4), theme))
        if R.random() < .6:
            opened = at(d)
            closed = opened + timedelta(days=R.gammavariate(2, 4))
            if opened <= now:
                comp.append((None, f(opened), pick(areas_f), pick(themes, [30, 15, 17, 10, 6, 14, 5, 3]), pick(["Low", "Moderate", "High"], [55, 35, 10]), f(closed) if closed < now else None))
    insert("feedback", fb); insert("complaints", comp)
    feeds = ["Patient registration", "Admissions", "Laboratory system", "Radiology system", "Pharmacy", "Billing and claims", "HR and payroll", "Inventory", "Biomedical assets", "Patient feedback"]
    insert("data_feeds", [(s, f(now - (timedelta(hours=31) if s == "HR and payroll" else timedelta(minutes=R.randint(2, 55)))), "Delayed" if s == "HR and payroll" else "OK", 14 if s == "HR and payroll" else R.choice([0, 0, 0, 1])) for s in feeds])

    for n, (table, column) in enumerate([
            ("admissions", "admitted_at"), ("admissions", "discharged_at"), ("admissions", "ward"), ("ed_visits", "arrived_at"),
            ("opd_visits", "scheduled_at"), ("surgeries", "scheduled_at"), ("deliveries", "delivered_at"), ("anc_visits", "visited_at"),
            ("incidents", "occurred_at"), ("infections", "detected_at"), ("ipc_audits", "day"), ("lab_tests", "requested_at"),
            ("imaging", "requested_at"), ("prescriptions", "prescribed_at"), ("bills", "billed_at"), ("claims", "service_date"),
            ("claims", "submitted_at"), ("claims", "status"), ("feedback", "given_at"), ("complaints", "opened_at"),
            ("work_orders", "equipment_id"), ("work_orders", "opened_at"), ("shifts", "day"), ("facility_daily", "day"),
            ("facility_requests", "opened_at"), ("ambulance_trips", "called_at"), ("unbilled_services", "service_date"),
            ("lab_tests", "critical"), ("beds", "ward")]):
        con.execute(f"CREATE INDEX ix{n} ON {table}({column})")
    con.execute("ANALYZE")
    write_alerts(con, now)
    con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO meta VALUES ('as_of', ?)", (now.strftime("%Y-%m-%d %H:%M:%S"),))
    # Ready-made, correctly calculated summaries, so the AI does not have to get the arithmetic right itself
    con.execute("""CREATE VIEW insurer_summary AS
        SELECT insurer, COUNT(*) AS total_claims,
               SUM(status = 'Rejected') AS rejected_claims,
               SUM(status IN ('Paid','Approved','Rejected')) AS decided_claims,
               ROUND(100.0 * SUM(status = 'Rejected') / SUM(status IN ('Paid','Approved','Rejected')), 1) AS rejection_rate_pct,
               ROUND(SUM(claim_amount), 0) AS total_claimed,
               ROUND(SUM(CASE WHEN status = 'Rejected' THEN claim_amount ELSE 0 END), 0) AS rejected_value
        FROM claims GROUP BY insurer""")
    con.commit()
    con.close()


if __name__ == "__main__":
    import time
    t = time.time(); build(); print("built in", round(time.time() - t, 1), "s")
