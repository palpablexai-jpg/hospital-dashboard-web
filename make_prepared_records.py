"""Run once: python make_prepared_records.py
Builds the simulated hospital and saves it as hospital.db.gz. The server then unpacks it in about a second
instead of building it, so every visitor sees the same figures and nobody waits for a build."""
import gzip
import shutil
from datetime import datetime
from pathlib import Path

import database

temp = Path("hospital.tmp")
database.build(temp, now=datetime.now())
with open(temp, "rb") as source, gzip.open("hospital.db.gz", "wb", 9) as out:
    shutil.copyfileobj(source, out)
temp.unlink()
print("Saved hospital.db.gz")
