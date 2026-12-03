"""Delete ALL data and load demo donors around Karachi.

    uv run python scripts/reset_db.py            # reset + demo donors
    uv run python scripts/reset_db.py --empty    # reset only

Add your own phone number as a donor from the Donors page to test WhatsApp.
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal, reset_database  # noqa: E402
from app.models import Donor, KARACHI_CENTROIDS  # noqa: E402

FIRST = ["Ahmed", "Ayesha", "Bilal", "Fatima", "Hamza", "Hira", "Imran", "Maryam", "Usman", "Sana",
         "Zain", "Rabia", "Faisal", "Nadia", "Kashif", "Mehwish", "Saad", "Amna", "Tariq", "Zara"]
LAST = ["Khan", "Siddiqui", "Qureshi", "Sheikh", "Baloch", "Memon", "Abbasi", "Raza", "Hussain", "Malik"]
GROUPS = ["O+"] * 7 + ["B+"] * 6 + ["A+"] * 5 + ["AB+"] * 2 + ["O-", "A-", "B-", "AB-"]

if __name__ == "__main__":
    reset_database()
    if "--empty" not in sys.argv:
        random.seed(7)
        areas = [k for k in KARACHI_CENTROIDS if "hospital" not in k]
        db = SessionLocal()
        for i in range(40):
            area = random.choice(areas)
            c = KARACHI_CENTROIDS[area]
            name = f"{random.choice(FIRST)} {random.choice(LAST)}"
            db.add(Donor(
                name=name, email=f"donor{i + 1}@example.com", phone=f"0300{1000000 + i:07d}",
                blood_group=random.choice(GROUPS), location=area.title(),
                latitude=c["lat"] + random.uniform(-0.01, 0.01), longitude=c["lon"] + random.uniform(-0.01, 0.01),
            ))
        db.commit()
        db.close()
        print("Loaded 40 demo donors.")
    print("Database reset.")
