import sqlite3
import random
from fastapi import FastAPI, HTTPException
import uvicorn
from aas_models import build_kleber_dmp_aas

app = FastAPI(title="HTW Mock DB Service (TUD & ERP - Schalen-Leim & Prozessdaten)")

DB_FILE = "supply_chain_mock_v2.db"


def init_and_seed_mass_db():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()

    cursor.execute(
        "CREATE TABLE IF NOT EXISTS erp_materials ("
        "matnr TEXT PRIMARY KEY, name TEXT, manufacturer TEXT)"
    )
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS erp_batches ("
        "charg TEXT PRIMARY KEY, matnr TEXT, min_temp REAL, max_temp REAL, min_hold INTEGER)"
    )
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS htw_production_runs ("
        "part_id TEXT PRIMARY KEY, charg TEXT, run_id TEXT, "
        "htw_oven_min REAL, measured_min REAL, measured_max REAL, "
        "clamping_pressure_bar REAL, layer_thickness_mm REAL, "
        "pot_life_elapsed_min INTEGER, open_assembly_time_min INTEGER, "
        "surface_clean INTEGER, mixing_deviation_pct REAL, "
        "preheating_time_min INTEGER, ambient_humidity_pct REAL, "
        "anomaly_type TEXT, decoy_deviation_note TEXT)"
    )

    cursor.execute("SELECT COUNT(*) FROM htw_production_runs")
    if cursor.fetchone()[0] > 10:
        conn.close()
        return

    print("Generiere Massendaten (2.000 Chargen, 5.000 Bauteile inkl. Leim- & Schalen-Einfluesse)...")
    random.seed(42)

    cursor.execute(
        "INSERT OR IGNORE INTO erp_materials VALUES "
        "('000000000001049281', 'StructaBond 4K-Epoxid', 'ChemTech Solutions (TU Dresden Simulation)')"
    )

    batches = []
    for i in range(1, 2001):
        charg = f"CH-2610-{i:04d}"
        min_t = round(random.uniform(164.0, 166.0), 1)
        max_t = round(min_t + 20.0, 1)
        batches.append((charg, "000000000001049281", min_t, max_t, 45))

    batches.append(("CH-2610-412", "000000000001049281", 165.0, 185.0, 45))
    cursor.executemany("INSERT OR IGNORE INTO erp_batches VALUES (?, ?, ?, ?, ?)", batches)

    runs = [
        # Demo 1: Klassischer Ofen-Grenzfall (Temperatur unter DMP-Limit, Leimen sonst OK)
        ("U-1042", "CH-2610-412", "RUN-2026-0088", 160.0, 161.2, 174.5, 2.2, 0.24, 18, 6, 1, 1.1, 15, 46.0, "UNDER_TEMP_DMP", "none"),
        # Demo 2: Schalen-Leim-Fehlerfall (Ofen perfekt, aber Leim-Topfzeit & Anpressdruck verletzt)
        ("U-1044", "CH-2610-412", "RUN-2026-0091", 160.0, 171.5, 178.2, 1.1, 0.44, 38, 13, 1, 1.4, 15, 48.0, "POT_LIFE_AND_CLAMPING_FAULT", "none"),
        # Demo 3: Honey-Part (alle Grenzwerte eingehalten, nur harmlose Decoy-Abweichung)
        ("U-1099", "CH-2610-412", "RUN-2026-0099", 160.0, 166.4, 183.8, 2.1, 0.23, 19, 6, 1, 1.2, 17, 52.0, "DECOY_HARMLESS_PREHEAT",
         "Harmlose Decoy-Abweichung: Vorwaermzeit 17 Min statt 15 Min (+2 Min) und Luftfeuchte 52% (<55% Limit). Alle Ofen- und Schalen-Leim-Grenzwerte voll eingehalten."),
        # Demo 4: Gutteil
        ("U-1041", "CH-2610-412", "RUN-2026-0088", 160.0, 168.5, 175.0, 2.3, 0.25, 16, 5, 1, 0.8, 15, 44.0, "OK", "none"),
    ]

    anomaly_choices = [
        "OK",
        "UNDER_TEMP_DMP",
        "OVER_TEMP_DMP",
        "LOW_CLAMPING_PRESSURE",
        "POT_LIFE_EXCEEDED",
        "SURFACE_CONTAMINATION",
        "MIXING_RATIO_ERROR",
        "HTW_ALARM",
    ]
    weights = [0.76, 0.06, 0.03, 0.04, 0.04, 0.03, 0.02, 0.02]

    for i in range(10001, 15001):
        part_id = f"U-{i}"
        b = random.choice(batches)
        charg, _, dmp_min, dmp_max, _ = b
        anomaly = random.choices(anomaly_choices, weights=weights)[0]
        htw_limit = 160.0

        # Standard-Gutwerte fuer Ofen & Schalen-Leimen
        meas_min = round(random.uniform(dmp_min + 1.0, dmp_max - 6.0), 1)
        meas_max = round(min(dmp_max - 0.5, meas_min + random.uniform(4.0, 10.0)), 1)
        pressure = round(random.uniform(1.8, 2.7), 2)
        thickness = round(random.uniform(0.18, 0.31), 2)
        pot_life = random.randint(10, 25)
        open_time = random.randint(3, 8)
        surf_clean = 1
        mix_dev = round(random.uniform(0.2, 2.2), 2)
        preheat = random.randint(14, 16)
        humidity = round(random.uniform(40.0, 51.0), 1)

        if anomaly == "UNDER_TEMP_DMP":
            meas_min = round(random.uniform(htw_limit, dmp_min - 0.2), 1)
            meas_max = round(meas_min + random.uniform(6.0, 12.0), 1)
        elif anomaly == "OVER_TEMP_DMP":
            meas_min = round(random.uniform(dmp_min + 5.0, dmp_max - 2.0), 1)
            meas_max = round(random.uniform(dmp_max + 0.5, dmp_max + 9.0), 1)
        elif anomaly == "LOW_CLAMPING_PRESSURE":
            pressure = round(random.uniform(0.7, 1.35), 2)
            thickness = round(random.uniform(0.38, 0.52), 2)
        elif anomaly == "POT_LIFE_EXCEEDED":
            pot_life = random.randint(32, 46)
            open_time = random.randint(11, 16)
        elif anomaly == "SURFACE_CONTAMINATION":
            surf_clean = 0
        elif anomaly == "MIXING_RATIO_ERROR":
            mix_dev = round(random.uniform(3.8, 7.5), 2)
        elif anomaly == "HTW_ALARM":
            meas_min = round(random.uniform(142.0, htw_limit - 0.5), 1)
            meas_max = round(meas_min + random.uniform(5.0, 12.0), 1)

        runs.append((
            part_id, charg, f"RUN-{random.randint(100, 999)}",
            htw_limit, meas_min, meas_max,
            pressure, thickness, pot_life, open_time,
            surf_clean, mix_dev, preheat, humidity,
            anomaly, "none",
        ))

    cursor.executemany(
        "INSERT OR IGNORE INTO htw_production_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        runs,
    )
    conn.commit()
    conn.close()
    print("Datenbank erfolgreich generiert!")


init_and_seed_mass_db()


def get_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


@app.get("/erp/stats/summary")
def get_summary():
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) FROM htw_production_runs").fetchone()[0]
    by_type = conn.execute(
        "SELECT anomaly_type, COUNT(*) as cnt FROM htw_production_runs GROUP BY anomaly_type"
    ).fetchall()
    conn.close()
    return {
        "total_parts_in_db": total,
        "anomaly_breakdown": {r["anomaly_type"]: r["cnt"] for r in by_type},
        "status": "online",
    }


@app.get("/erp/runs/filter")
def filter_runs(anomaly_type: str = "POT_LIFE_EXCEEDED", limit: int = 5):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM htw_production_runs WHERE anomaly_type = ? LIMIT ?",
        (anomaly_type, limit),
    ).fetchall()
    conn.close()
    return {"results": [dict(r) for r in rows]}


@app.get("/erp/batch/{charg}/parts")
def get_batch_parts(charg: str, limit: int = 20):
    charg_up = charg.upper().strip()
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM htw_production_runs WHERE charg = ?",
        (charg_up,),
    ).fetchall()
    conn.close()
    if not rows:
        raise HTTPException(status_code=404, detail=f"Charge {charg_up} hat keine Produktionsdaten")

    breakdown = {}
    affected = []
    ok_count = 0
    for r in rows:
        at = r["anomaly_type"]
        breakdown[at] = breakdown.get(at, 0) + 1
        if at == "OK":
            ok_count += 1
        else:
            affected.append({
                "part_id": r["part_id"],
                "run_id": r["run_id"],
                "anomaly_type": at,
                "measured_min_temp": r["measured_min"],
                "measured_max_temp": r["measured_max"],
                "clamping_pressure_bar": r["clamping_pressure_bar"],
                "pot_life_elapsed_min": r["pot_life_elapsed_min"],
                "surface_cleanliness_ok": bool(r["surface_clean"]),
                "mixing_ratio_deviation_pct": r["mixing_deviation_pct"],
            })

    return {
        "charg": charg_up,
        "total_parts_in_batch": len(rows),
        "ok_count": ok_count,
        "faulty_or_noteworthy_count": len(affected),
        "anomaly_breakdown": breakdown,
        "affected_parts": affected[:limit],
    }


@app.get("/erp/trace/{part_id}")
def get_trace(part_id: str):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM htw_production_runs WHERE part_id = ?",
        (part_id.upper(),),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Part not found")
    return {
        "part_id": row["part_id"],
        "charg": row["charg"],
        "run_id": row["run_id"],
        "htw_oven_min_limit": row["htw_oven_min"],
        "measured_min_temp": row["measured_min"],
        "measured_max_temp": row["measured_max"],
        "clamping_pressure_bar": row["clamping_pressure_bar"],
        "adhesive_layer_thickness_mm": row["layer_thickness_mm"],
        "pot_life_elapsed_min": row["pot_life_elapsed_min"],
        "open_assembly_time_min": row["open_assembly_time_min"],
        "surface_cleanliness_ok": bool(row["surface_clean"]),
        "mixing_ratio_deviation_pct": row["mixing_deviation_pct"],
        "preheating_time_min": row["preheating_time_min"],
        "ambient_humidity_pct": row["ambient_humidity_pct"],
        "anomaly_type": row["anomaly_type"],
        "decoy_deviation_note": row["decoy_deviation_note"],
    }


@app.get("/tud/aas/dmp/{charg}")
def get_dmp(charg: str):
    conn = get_db()
    row = conn.execute(
        "SELECT b.*, m.name as mat_name, m.manufacturer "
        "FROM erp_batches b JOIN erp_materials m ON b.matnr = m.matnr "
        "WHERE b.charg = ?",
        (charg.upper(),),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Charge not found")

    return build_kleber_dmp_aas(
        charg=row["charg"],
        matnr=row["matnr"],
        product_name=row["mat_name"],
        manufacturer=row["manufacturer"],
        min_temp_c=row["min_temp"],
        max_temp_c=row["max_temp"],
        min_hold_min=row["min_hold"],
    )


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8001)