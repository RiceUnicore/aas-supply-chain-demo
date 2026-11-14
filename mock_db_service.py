import sqlite3
import json
import hashlib
import random
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException, Query
import uvicorn

DB_FILE = Path("supply_chain_mock.db")

app = FastAPI(
    title="TUD-AAS & ERP Mass-Data Mock-Service",
    description="Hält 2.000 Klebstoff-Chargen und 5.000 Bauteile bereit und liefert per SQL-Filter nur relevante Ausschnitte.",
    version="2.0.0"
)


def build_dmp_dict(charg: str, matnr: str, min_t: float, max_t: float, hold_min: int, pcf: float) -> dict:
    """Erzeugt für jede Charge ein individuelles AAS-V3-DMP-Strukturmodell."""
    return {
        "assetAdministrationShells": [
            {
                "idShort": f"StructaBond_DMP_{charg.replace('-', '_')}",
                "id": f"https://chemtech-tud.de/aas/dmp/{charg}",
                "assetInformation": {
                    "assetKind": "Instance",
                    "globalAssetId": f"https://chemtech-tud.de/assets/batch/{charg}"
                }
            }
        ],
        "submodels": [
            {
                "idShort": "MaterialMasterData",
                "id": f"https://chemtech-tud.de/sm/material/{charg}",
                "submodelElements": [
                    {"idShort": "ManufacturerName", "value": "ChemTech Solutions (TUD Stub)"},
                    {"idShort": "ProductName", "value": "StructaBond 4K-Epoxid"},
                    {"idShort": "MATNR", "value": matnr},
                    {"idShort": "CHARG", "value": charg}
                ]
            },
            {
                "idShort": "TechnicalProcessWindow",
                "id": f"https://chemtech-tud.de/sm/processwindow/{charg}",
                "submodelElements": [
                    {"idShort": "MinCuringTemp_C", "value": min_t},
                    {"idShort": "MaxCuringTemp_C", "value": max_t},
                    {"idShort": "MinHoldTime_Min", "value": hold_min}
                ]
            },
            {
                "idShort": "ProductCarbonFootprint",
                "id": f"https://chemtech-tud.de/sm/pcf/{charg}",
                "submodelElements": [
                    {"idShort": "PCF_CradleToGate_kgCO2e", "value": pcf}
                ]
            }
        ]
    }


def init_and_seed_mass_db(num_batches: int = 2000, num_parts: int = 5000):
    """Generiert 2.000 Chargen und 5.000 Produktionsläufe mit realistischen Ausreißern."""
    random.seed(42)  # Fester Seed für reproduzierbare Ergebnisse im Team
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()

    cursor.executescript("""
        DROP TABLE IF EXISTS oven_timeseries;
        DROP TABLE IF EXISTS htw_production_runs;
        DROP TABLE IF EXISTS erp_batches;
        DROP TABLE IF EXISTS erp_materials;

        CREATE TABLE erp_materials (
            matnr TEXT PRIMARY KEY,
            product_name TEXT,
            manufacturer TEXT,
            material_group TEXT
        );

        CREATE TABLE erp_batches (
            charg TEXT PRIMARY KEY,
            matnr TEXT,
            min_curing_temp REAL,
            max_curing_temp REAL,
            min_hold_time_min INTEGER,
            pcf_kg_co2e REAL,
            dmp_sha256_hash TEXT,
            dmp_json TEXT
        );

        CREATE TABLE htw_production_runs (
            part_id TEXT PRIMARY KEY,
            run_id TEXT,
            charg TEXT,
            htw_oven_min_limit REAL,
            measured_min_temp REAL,
            measured_max_temp REAL,
            measured_avg_temp REAL,
            hold_duration_min INTEGER,
            violation_minutes INTEGER,
            anomaly_type TEXT,
            oven_energy_kg_co2e REAL
        );

        CREATE INDEX idx_runs_charg ON htw_production_runs(charg);
        CREATE INDEX idx_runs_anomaly ON htw_production_runs(anomaly_type);
        CREATE INDEX idx_runs_mintemp ON htw_production_runs(measured_min_temp);
        CREATE INDEX idx_runs_maxtemp ON htw_production_runs(measured_max_temp);
    """)

    matnr = "000000000001049281"
    cursor.execute("""
        INSERT INTO erp_materials VALUES (?, ?, ?, ?)
    """, (matnr, "StructaBond 4K-Epoxid", "ChemTech Solutions (TUD Stub)", "ADHESIVE-4K"))

    # 1. Bekannte Referenz-Charge CH-2610-412 + 2.000 Zufalls-Chargen generieren
    batches_to_insert = []
    batch_specs = {}

    # Hero-Charge CH-2610-412
    hero_dmp = build_dmp_dict("CH-2610-412", matnr, 165.0, 185.0, 45, 4.2)
    hero_str = json.dumps(hero_dmp, sort_keys=True)
    hero_hash = hashlib.sha256(hero_str.encode("utf-8")).hexdigest()
    batches_to_insert.append(("CH-2610-412", matnr, 165.0, 185.0, 45, 4.2, hero_hash, hero_str))
    batch_specs["CH-2610-412"] = (165.0, 185.0, 45, 4.2)

    for i in range(1, num_batches + 1):
        charg_id = f"CH-2610-{i:04d}"
        if charg_id == "CH-2610-0412":
            continue
        # Leichte chargenspezifische Schwankungen im DMP-Prozessfenster
        min_t = round(random.uniform(164.0, 166.5), 1)
        max_t = round(random.uniform(183.5, 186.5), 1)
        hold_m = random.choice([42, 45, 45, 48, 50])
        # PCF liegt normal bei 3.9 - 4.5, selten leicht darüber (bis 5.3)
        pcf = round(random.uniform(3.9, 4.5) if random.random() < 0.9 else random.uniform(4.6, 5.3), 2)

        dmp_obj = build_dmp_dict(charg_id, matnr, min_t, max_t, hold_m, pcf)
        dmp_s = json.dumps(dmp_obj, sort_keys=True)
        # Schneller Hash über die Kerndaten
        dmp_h = hashlib.sha256(dmp_s.encode("utf-8")).hexdigest()

        batches_to_insert.append((charg_id, matnr, min_t, max_t, hold_m, pcf, dmp_h, dmp_s))
        batch_specs[charg_id] = (min_t, max_t, hold_m, pcf)

    cursor.executemany("""
        INSERT INTO erp_batches VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, batches_to_insert)

    # 2. Bekannte Referenz-Bauteile (U-1042 & U-1041) + 5.000 Zufalls-Bauteile generieren
    runs_to_insert = [
        ("U-1042", "RUN-2026-0088", "CH-2610-412", 160.0, 161.2, 174.5, 169.8, 50, 8, "UNDER_TEMP_DMP", 1.85),
        ("U-1041", "RUN-2026-0087", "CH-2610-412", 160.0, 168.4, 175.2, 172.1, 48, 0, "OK", 1.80)
    ]

    all_batch_ids = list(batch_specs.keys())

    for j in range(1, num_parts + 1):
        part_id = f"U-{10000 + j}"
        run_id = f"RUN-2026-{10000 + j}"
        charg_id = random.choice(all_batch_ids)
        b_min_t, b_max_t, b_hold, _ = batch_specs[charg_id]
        htw_limit = 160.0

        roll = random.random()
        if roll < 0.82:
            # 82 % Gutteile: sauber innerhalb der Grenzen
            meas_min = round(random.uniform(b_min_t + 0.5, b_min_t + 7.5), 1)
            meas_max = round(random.uniform(meas_min + 4.0, b_max_t - 0.5), 1)
            hold_dur = random.randint(b_hold, b_hold + 8)
            viol_min = 0
            anomaly = "OK"
        elif roll < 0.92:
            # 10 % Verdeckte DMP-Unterschreitung (zwischen 160.1 °C und DMP-Min)
            meas_min = round(random.uniform(160.2, b_min_t - 0.3), 1)
            meas_max = round(random.uniform(171.0, b_max_t - 1.0), 1)
            hold_dur = random.randint(b_hold, b_hold + 6)
            viol_min = random.randint(3, 12)
            anomaly = "UNDER_TEMP_DMP"
        elif roll < 0.97:
            # 5 % Temperatur-Überschreitung (ein wenig über der Max-Grenze!)
            meas_min = round(random.uniform(b_min_t + 1.0, b_min_t + 6.0), 1)
            meas_max = round(random.uniform(b_max_t + 0.4, b_max_t + 5.8), 1)
            hold_dur = random.randint(b_hold, b_hold + 6)
            viol_min = random.randint(2, 9)
            anomaly = "OVER_TEMP_DMP"
        else:
            # 3 % Harter HTW-Ofen-Alarm (unter 160.0 °C)
            meas_min = round(random.uniform(154.5, 159.8), 1)
            meas_max = round(random.uniform(168.0, 176.0), 1)
            hold_dur = random.randint(b_hold - 5, b_hold + 4)
            viol_min = random.randint(10, 20)
            anomaly = "HTW_ALARM"

        meas_avg = round((meas_min + meas_max) / 2.0 + random.uniform(-1.0, 1.0), 1)
        oven_co2 = round(random.uniform(1.65, 2.15), 2)

        runs_to_insert.append((
            part_id, run_id, charg_id, htw_limit,
            meas_min, meas_max, meas_avg, hold_dur, viol_min, anomaly, oven_co2
        ))

    cursor.executemany("""
        INSERT INTO htw_production_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, runs_to_insert)

    conn.commit()
    conn.close()


# Beim Start automatisch generieren
init_and_seed_mass_db()


# --- GEZIELTE FILTER- & ABFRAGE-ENDPUNKTE (KEIN DUMP ALLER DATEN!) ---

@app.get("/erp/stats/summary", tags=["SQL Filter & Aggregation"])
def get_database_summary():
    """Aggregiert alle 2.000 Chargen und 5.000 Bauteile direkt in SQL zu einer kompakten Übersicht."""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*), ROUND(AVG(pcf_kg_co2e), 2), MAX(pcf_kg_co2e) FROM erp_batches")
    b_count, avg_pcf, max_pcf = cursor.fetchone()

    cursor.execute("""
        SELECT anomaly_type, COUNT(*) 
        FROM htw_production_runs 
        GROUP BY anomaly_type
    """)
    breakdown = {row[0]: row[1] for row in cursor.fetchall()}
    conn.close()

    return {
        "total_batches_in_db": b_count,
        "total_parts_in_db": sum(breakdown.values()),
        "batch_avg_pcf_kg_co2e": avg_pcf,
        "batch_max_pcf_kg_co2e": max_pcf,
        "parts_by_status": breakdown
    }


@app.get("/erp/runs/filter", tags=["SQL Filter & Aggregation"])
def filter_production_runs(
    anomaly_type: Optional[str] = Query(None, description="OK, UNDER_TEMP_DMP, OVER_TEMP_DMP oder HTW_ALARM"),
    charg: Optional[str] = Query(None, description="Exakte Chargennummer, z. B. CH-2610-0015"),
    min_temp_below: Optional[float] = Query(None, description="Filtert Läufe mit Min-Temp unter diesem Wert"),
    max_temp_above: Optional[float] = Query(None, description="Filtert Läufe mit Max-Temp über diesem Wert"),
    limit: int = Query(10, ge=1, le=50, description="Maximale Trefferzahl (verhindert Datenflut)")
):
    """Filtert gezielt die relevanten Problem-Bauteile aus den 5.000 Datensätzen heraus."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    query = """
        SELECT r.part_id, r.run_id, r.charg, r.measured_min_temp, r.measured_max_temp,
               b.min_curing_temp AS dmp_min_allowed, b.max_curing_temp AS dmp_max_allowed,
               r.violation_minutes, r.anomaly_type
        FROM htw_production_runs r
        JOIN erp_batches b ON r.charg = b.charg
        WHERE 1=1
    """
    params = []

    if anomaly_type:
        query += " AND r.anomaly_type = ?"
        params.append(anomaly_type.upper())
    if charg:
        query += " AND r.charg = ?"
        params.append(charg.upper())
    if min_temp_below is not None:
        query += " AND r.measured_min_temp < ?"
        params.append(min_temp_below)
    if max_temp_above is not None:
        query += " AND r.measured_max_temp > ?"
        params.append(max_temp_above)

    query += " ORDER BY r.violation_minutes DESC LIMIT ?"
    params.append(limit)

    cursor.execute(query, params)
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return {"returned_count": len(rows), "limit": limit, "results": rows}


@app.get("/erp/batches/filter", tags=["SQL Filter & Aggregation"])
def filter_batches(
    min_pcf: Optional[float] = Query(None, description="Filtert Chargen mit CO2-Wert über diesem Limit"),
    min_temp_above: Optional[float] = Query(None, description="Filtert Chargen mit strengerem Mindesttemperatur-Limit"),
    limit: int = Query(10, ge=1, le=50)
):
    """Filtert aus den 2.000 Klebstoff-Chargen nur jene mit bestimmten Grenzwerten heraus."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    query = """
        SELECT charg, matnr, min_curing_temp, max_curing_temp, min_hold_time_min, pcf_kg_co2e, dmp_sha256_hash
        FROM erp_batches
        WHERE 1=1
    """
    params = []
    if min_pcf is not None:
        query += " AND pcf_kg_co2e >= ?"
        params.append(min_pcf)
    if min_temp_above is not None:
        query += " AND min_curing_temp >= ?"
        params.append(min_temp_above)

    query += " ORDER BY pcf_kg_co2e DESC LIMIT ?"
    params.append(limit)

    cursor.execute(query, params)
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return {"returned_count": len(rows), "results": rows}


@app.get("/tud/aas/dmp/{charg}", tags=["Single Record Lookup"])
def get_tud_dmp_aas(charg: str):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT dmp_json FROM erp_batches WHERE charg = ?", (charg.upper(),))
    row = cursor.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail=f"Charge {charg} nicht gefunden")
    return json.loads(row[0])


@app.get("/erp/trace/{part_id}", tags=["Single Record Lookup"])
def trace_part_in_erp(part_id: str):
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM htw_production_runs WHERE part_id = ?", (part_id.upper(),))
    row = cursor.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail=f"Bauteil {part_id} nicht gefunden")
    return dict(row)


@app.get("/timeseries/{run_id}", tags=["Single Record Lookup"])
def get_oven_curve(run_id: str):
    """Erzeugt deterministisch die 50-Minuten-Messkurve passend zu den KPIs des jeweiligen Laufs."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT r.*, b.min_curing_temp, b.max_curing_temp
        FROM htw_production_runs r
        JOIN erp_batches b ON r.charg = b.charg
        WHERE r.run_id = ?
    """, (run_id.upper(),))
    row = cursor.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail=f"Lauf {run_id} nicht gefunden")

    r = dict(row)
    dur = r["hold_duration_min"]
    viol = r["violation_minutes"]
    min_t = r["measured_min_temp"]
    max_t = r["measured_max_temp"]
    avg_t = r["measured_avg_temp"]
    anomaly = r["anomaly_type"]

    series = []
    for m in range(1, dur + 1):
        if anomaly in ("UNDER_TEMP_DMP", "HTW_ALARM") and 18 <= m < 18 + viol:
            t = min_t if m == 20 else round(min_t + 0.6, 1)
        elif anomaly == "OVER_TEMP_DMP" and 25 <= m < 25 + viol:
            t = max_t if m == 27 else round(max_t - 0.4, 1)
        elif m == 10:
            t = max_t
        elif m == 35:
            t = min_t if viol == 0 else avg_t
        else:
            t = avg_t
        series.append({"minute_offset": m, "temperature_c": t})

    return {"run_id": run_id, "anomaly_type": anomaly, "points_count": len(series), "series": series}


if __name__ == "__main__":
    print("Starte Mass-Data Mock-DB (2.000 Chargen / 5.000 Bauteile) auf http://127.0.0.1:8001 ...")
    uvicorn.run(app, host="127.0.0.1", port=8001)