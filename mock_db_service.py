import sqlite3
import random
import json
import hashlib
from fastapi import FastAPI, HTTPException
import uvicorn

app = FastAPI(title="HTW Mock DB Service (TUD & ERP)")

DB_FILE = "supply_chain_mock.db"

def init_and_seed_mass_db():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    # Tabellen erstellen
    cursor.execute("CREATE TABLE IF NOT EXISTS erp_materials (matnr TEXT PRIMARY KEY, name TEXT, manufacturer TEXT)")
    cursor.execute("CREATE TABLE IF NOT EXISTS erp_batches (charg TEXT PRIMARY KEY, matnr TEXT, min_temp REAL, max_temp REAL, min_hold INTEGER, pcf REAL)")
    cursor.execute("CREATE TABLE IF NOT EXISTS htw_production_runs (part_id TEXT PRIMARY KEY, charg TEXT, run_id TEXT, htw_oven_min REAL, measured_min REAL, measured_max REAL, anomaly_type TEXT, oven_energy_co2 REAL)")
    
    # Checken ob Daten schon da sind
    cursor.execute("SELECT COUNT(*) FROM htw_production_runs")
    if cursor.fetchone()[0] > 0:
        conn.close()
        return

    print("Generiere Massendaten (2.000 Chargen, 5.000 Bauteile)...")
    
    # Fester Seed für deterministische, immer gleiche Daten bei der Präsentation
    random.seed(42)
    
    cursor.execute("INSERT OR IGNORE INTO erp_materials VALUES ('000000000001049281', 'StructaBond 4K-Epoxid', 'ChemTech Solutions')")
    
    # Chargen generieren (TUD Simulation)
    batches = []
    for i in range(1, 2001):
        charg = f"CH-2610-{i:04d}"
        min_t = round(random.uniform(164.0, 166.0), 1)
        max_t = round(min_t + 20.0, 1)
        pcf = round(random.uniform(3.8, 4.5), 2)
        batches.append((charg, '000000000001049281', min_t, max_t, 45, pcf))
        
    # Sicherstellen, dass unsere Demo-Charge exakt die gewünschten Werte hat
    batches.append(("CH-2610-412", '000000000001049281', 165.0, 185.0, 45, 4.2))
    cursor.executemany("INSERT OR IGNORE INTO erp_batches VALUES (?, ?, ?, ?, ?, ?)", batches)
    
    # 5.000 Bauteile generieren
    runs = []
    # Demo Fälle fest verdrahten
    runs.append(("U-1042", "CH-2610-412", "RUN-0088", 160.0, 161.2, 174.5, "UNDER_TEMP_DMP", 1.85))
    runs.append(("U-1041", "CH-2610-412", "RUN-0088", 160.0, 168.5, 175.0, "OK", 1.85))
    
    anomaly_choices = ["OK", "UNDER_TEMP_DMP", "OVER_TEMP_DMP", "HTW_ALARM"]
    weights = [0.82, 0.10, 0.05, 0.03]
    
    for i in range(10001, 15001):
        part_id = f"U-{i}"
        b = random.choice(batches)
        charg = b[0]
        dmp_min = b[2]
        dmp_max = b[3]
        
        anomaly = random.choices(anomaly_choices, weights=weights)[0]
        htw_limit = 160.0
        
        if anomaly == "OK":
            meas_min = round(random.uniform(dmp_min, dmp_max - 5), 1)
        elif anomaly == "UNDER_TEMP_DMP":
            meas_min = round(random.uniform(htw_limit, dmp_min - 0.1), 1)
        elif anomaly == "OVER_TEMP_DMP":
            meas_min = round(random.uniform(dmp_max + 0.1, dmp_max + 10), 1)
        else: # HTW_ALARM
            meas_min = round(random.uniform(140.0, htw_limit - 0.1), 1)
            
        meas_max = round(meas_min + random.uniform(5.0, 15.0), 1)
        runs.append((part_id, charg, f"RUN-{random.randint(100, 999)}", htw_limit, meas_min, meas_max, anomaly, round(random.uniform(1.5, 2.2), 2)))

    cursor.executemany("INSERT OR IGNORE INTO htw_production_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)", runs)
    conn.commit()
    conn.close()
    print("Datenbank erfolgreich generiert!")

# Datenbank sofort beim Start initialisieren
init_and_seed_mass_db()

def get_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn

@app.get("/erp/stats/summary")
def get_summary():
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) FROM htw_production_runs").fetchone()[0]
    conn.close()
    return {"total_parts_in_db": total, "status": "online"}

@app.get("/erp/runs/filter")
def filter_runs(anomaly_type: str = "OVER_TEMP_DMP", limit: int = 5):
    conn = get_db()
    rows = conn.execute("SELECT * FROM htw_production_runs WHERE anomaly_type = ? LIMIT ?", (anomaly_type, limit)).fetchall()
    conn.close()
    return {"results": [dict(r) for r in rows]}

@app.get("/erp/trace/{part_id}")
def get_trace(part_id: str):
    conn = get_db()
    row = conn.execute("SELECT * FROM htw_production_runs WHERE part_id = ?", (part_id.upper(),)).fetchone()
    conn.close()
    if not row: raise HTTPException(status_code=404, detail="Part not found")
    return {
        "part_id": row["part_id"], "charg": row["charg"], "run_id": row["run_id"],
        "htw_oven_min_limit": row["htw_oven_min"], "measured_min_temp": row["measured_min"],
        "measured_max_temp": row["measured_max"], "anomaly_type": row["anomaly_type"],
        "oven_energy_kg_co2e": row["oven_energy_co2"]
    }

@app.get("/tud/aas/dmp/{charg}")
def get_dmp(charg: str):
    conn = get_db()
    row = conn.execute("SELECT b.*, m.name as mat_name, m.manufacturer FROM erp_batches b JOIN erp_materials m ON b.matnr = m.matnr WHERE b.charg = ?", (charg.upper(),)).fetchone()
    conn.close()
    if not row: raise HTTPException(status_code=404, detail="Charge not found")
    
    return {
        "assetAdministrationShells": [],
        "submodels": [
            {"idShort": "MaterialMasterData", "submodelElements": [
                {"idShort": "ManufacturerName", "value": row["manufacturer"]},
                {"idShort": "ProductName", "value": row["mat_name"]},
                {"idShort": "MATNR", "value": row["matnr"]},
                {"idShort": "CHARG", "value": row["charg"]}
            ]},
            {"idShort": "TechnicalProcessWindow", "submodelElements": [
                {"idShort": "MinCuringTemp_C", "value": row["min_temp"]},
                {"idShort": "MaxCuringTemp_C", "value": row["max_temp"]},
                {"idShort": "MinHoldTime_Min", "value": row["min_hold"]}
            ]},
            {"idShort": "ProductCarbonFootprint", "submodelElements": [
                {"idShort": "PCF_CradleToGate_kgCO2e", "value": row["pcf"]}
            ]}
        ]
    }

# WICHTIG: 0.0.0.0 bindet den Server an alle Docker-Netzwerkschnittstellen
if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8001)