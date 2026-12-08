"""
mock_db_service.py - Simuliert die Datenbanken für TU Dresden (Kleber-Chargen)
und HTW Dresden (ERP / Produktionsläufe).

Was dieses Skript beim Start macht:
1. Legt eine lokale SQLite-Datenbank (`supply_chain_mock_v2.db`) an.
2. Erzeugt 2.000 Klebstoff-Chargen und 5.000 produzierte Sensoren (mit festem Zufalls-Seed,
   damit bei der Präsentation immer dieselben Zahlen herauskommen).
3. Legt unsere 4 festen Demo-Bauteile an:
   - U-1042: Ofen-Temperatur zu niedrig (Grenzbereich-Fehler)
   - U-1044: Schalen-Leim-Fehler (Topfzeit überschritten + Anpressdruck zu gering)
   - U-1099: Honey-Part (nur harmlose +2 Min Vorwärmzeit, sonst alles OK)
   - U-1041: Optimales Gutteil
4. Stellt kleine REST-Endpunkte bereit, die `core_backend.py` abfragt.
"""

import random
import re
import sqlite3

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from aas_models import build_kleber_dmp_aas

app = FastAPI(title="HTW Mock DB Service (TUD & ERP)")
DB_FILE = "supply_chain_mock_v2.db"


# ==============================================================================
# 1. DATENBANK ANLEGEN & MIT BEISPIELDATEN FÜLLEN
# ==============================================================================

def create_tables(cursor: sqlite3.Cursor) -> None:
    """Erstellt die drei Tabellen für Materialien, Chargen und Produktionsläufe."""
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS erp_materials (
            matnr TEXT PRIMARY KEY,
            name TEXT,
            manufacturer TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS erp_batches (
            charg TEXT PRIMARY KEY,
            matnr TEXT,
            min_temp REAL,
            max_temp REAL,
            min_hold INTEGER
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS htw_production_runs (
            part_id TEXT PRIMARY KEY,
            charg TEXT,
            run_id TEXT,
            htw_oven_min REAL,
            measured_min REAL,
            measured_max REAL,
            clamping_pressure_bar REAL,
            layer_thickness_mm REAL,
            pot_life_elapsed_min INTEGER,
            open_assembly_time_min INTEGER,
            surface_clean INTEGER,
            mixing_deviation_pct REAL,
            preheating_time_min INTEGER,
            ambient_humidity_pct REAL,
            anomaly_type TEXT,
            decoy_deviation_note TEXT
        )
    """)


def init_and_seed_database() -> None:
    """Füllt die Datenbank einmalig mit 2.000 Chargen und 5.000 Bauteilen."""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    create_tables(cursor)

    # Wenn schon Daten drin sind, nichts doppelt anlegen
    cursor.execute("SELECT COUNT(*) FROM htw_production_runs")
    if cursor.fetchone()[0] > 10:
        conn.close()
        return

    print("Erzeuge Beispieldaten (2.000 Chargen, 5.000 Bauteile)...")
    random.seed(42)  # Fester Seed -> immer gleiche Daten bei jeder Demo

    # 1) Materialstamm (unser Kleber von TU Dresden / ChemTech)
    cursor.execute(
        "INSERT OR IGNORE INTO erp_materials VALUES (?, ?, ?)",
        ("000000000001049281", "StructaBond 4K-Epoxid", "ChemTech Solutions (TU Dresden Simulation)"),
    )

    # 2) 2.000 Klebstoff-Chargen erzeugen + unsere feste Demo-Charge CH-2610-412
    batches = []
    for i in range(1, 2001):
        charg = f"CH-2610-{i:04d}"
        min_temp = round(random.uniform(164.0, 166.0), 1)
        max_temp = round(min_temp + 20.0, 1)
        batches.append((charg, "000000000001049281", min_temp, max_temp, 45))

    batches.append(("CH-2610-412", "000000000001049281", 165.0, 185.0, 45))
    cursor.executemany("INSERT OR IGNORE INTO erp_batches VALUES (?, ?, ?, ?, ?)", batches)

    # 3) Unsere 4 festen Demo-Bauteile für die Präsentation
    runs = [
        # U-1042: Ofentemperatur zu niedrig (161.2 °C < 165 °C), Schalen-Leimen sonst OK
        (
            "U-1042", "CH-2610-412", "RUN-2026-0088",
            160.0, 161.2, 174.5,
            2.2, 0.24, 18, 6, 1, 1.1, 15, 46.0,
            "UNDER_TEMP_DMP", "none",
        ),
        # U-1044: Ofen perfekt, aber Leim-Topfzeit überschritten (38 Min) & Anpressdruck zu gering (1.1 bar)
        (
            "U-1044", "CH-2610-412", "RUN-2026-0091",
            160.0, 171.5, 178.2,
            1.1, 0.44, 38, 13, 1, 1.4, 15, 48.0,
            "POT_LIFE_AND_CLAMPING_FAULT", "none",
        ),
        # U-1099: Honey-Part (alle Grenzwerte eingehalten, nur harmlose +2 Min Vorwärmzeit)
        (
            "U-1099", "CH-2610-412", "RUN-2026-0099",
            160.0, 166.4, 183.8,
            2.1, 0.23, 19, 6, 1, 1.2, 17, 52.0,
            "DECOY_HARMLESS_PREHEAT",
            "Harmlose Decoy-Abweichung: Vorwaermzeit 17 Min statt 15 Min (+2 Min) und Luftfeuchte 52% (<55% Limit). Alle Ofen- und Schalen-Leim-Grenzwerte voll eingehalten.",
        ),
        # U-1041: Optimales Gutteil als Vergleich
        (
            "U-1041", "CH-2610-412", "RUN-2026-0088",
            160.0, 168.5, 175.0,
            2.3, 0.25, 16, 5, 1, 0.8, 15, 44.0,
            "OK", "none",
        ),
    ]

    # 4) 5.000 weitere zufällige Bauteile mit realistischen Fehlerarten erzeugen
    anomaly_types = [
        "OK",
        "UNDER_TEMP_DMP",
        "OVER_TEMP_DMP",
        "LOW_CLAMPING_PRESSURE",
        "POT_LIFE_EXCEEDED",
        "SURFACE_CONTAMINATION",
        "MIXING_RATIO_ERROR",
        "HTW_ALARM",
    ]
    probabilities = [0.76, 0.06, 0.03, 0.04, 0.04, 0.03, 0.02, 0.02]

    for i in range(10001, 15001):
        part_id = f"U-{i}"
        charg, _, dmp_min, dmp_max, _ = random.choice(batches)
        anomaly = random.choices(anomaly_types, weights=probabilities)[0]
        htw_limit = 160.0

        # Erstmal normale "Gut"-Werte setzen
        meas_min = round(random.uniform(dmp_min + 1.0, dmp_max - 6.0), 1)
        meas_max = round(min(dmp_max - 0.5, meas_min + random.uniform(4.0, 10.0)), 1)
        pressure = round(random.uniform(1.8, 2.7), 2)
        thickness = round(random.uniform(0.18, 0.31), 2)
        pot_life = random.randint(10, 25)
        open_time = random.randint(3, 8)
        surface_clean = 1
        mix_dev = round(random.uniform(0.2, 2.2), 2)
        preheat = random.randint(14, 16)
        humidity = round(random.uniform(40.0, 51.0), 1)

        # Je nach ausgewählter Fehlerart den passenden Messwert verschlechtern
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
            surface_clean = 0
        elif anomaly == "MIXING_RATIO_ERROR":
            mix_dev = round(random.uniform(3.8, 7.5), 2)
        elif anomaly == "HTW_ALARM":
            meas_min = round(random.uniform(142.0, htw_limit - 0.5), 1)
            meas_max = round(meas_min + random.uniform(5.0, 12.0), 1)

        runs.append((
            part_id, charg, f"RUN-{random.randint(100, 999)}",
            htw_limit, meas_min, meas_max,
            pressure, thickness, pot_life, open_time,
            surface_clean, mix_dev, preheat, humidity,
            anomaly, "none",
        ))

    cursor.executemany(
        "INSERT OR IGNORE INTO htw_production_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        runs,
    )
    conn.commit()
    conn.close()
    print("Datenbank erfolgreich angelegt!")


# Beim Start des Services direkt initialisieren
init_and_seed_database()


def get_db() -> sqlite3.Connection:
    """Öffnet eine SQLite-Verbindung mit Spaltennamen-Zugriff (dict-ähnlich)."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


# ==============================================================================
# 2. REST-ENDPUNKTE (werden vom Core-Backend abgefragt)
# ==============================================================================

@app.get("/erp/stats/summary")
def get_summary():
    """Gibt die Gesamtanzahl aller Bauteile und die Verteilung der Fehlerarten zurück."""
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) FROM htw_production_runs").fetchone()[0]
    rows = conn.execute(
        "SELECT anomaly_type, COUNT(*) as cnt FROM htw_production_runs GROUP BY anomaly_type"
    ).fetchall()
    conn.close()

    return {
        "total_parts_in_db": total,
        "anomaly_breakdown": {row["anomaly_type"]: row["cnt"] for row in rows},
        "status": "online",
    }


class SqlQueryRequest(BaseModel):
    sql: str


FORBIDDEN_SQL_WORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|PRAGMA|ATTACH|DETACH|VACUUM|TRIGGER)\b",
    re.IGNORECASE,
)


@app.get("/erp/schema")
def get_db_schema():
    """Gibt das komplette Datenbankschema zurück, damit MCP/LLM saubere SELECT-Abfragen schreiben können."""
    return {
        "database": DB_FILE,
        "tables": {
            "erp_materials": {
                "description": "Klebstoff-Stammdaten (SAP-Format)",
                "columns": ["matnr (TEXT PK)", "name (TEXT)", "manufacturer (TEXT)"],
            },
            "erp_batches": {
                "description": "2.000 Klebstoff-Chargen mit erlaubtem Aushärte-Temperaturfenster",
                "columns": ["charg (TEXT PK)", "matnr (TEXT)", "min_temp (REAL)", "max_temp (REAL)", "min_hold (INTEGER)"],
            },
            "htw_production_runs": {
                "description": "5.000+ produzierte Sensoren inkl. Ofen- und Schalen-Leim-Messwerten",
                "columns": [
                    "part_id (TEXT PK)", "charg (TEXT)", "run_id (TEXT)",
                    "htw_oven_min (REAL)", "measured_min (REAL)", "measured_max (REAL)",
                    "clamping_pressure_bar (REAL, Soll 1.5-3.0)",
                    "layer_thickness_mm (REAL, Soll 0.15-0.35)",
                    "pot_life_elapsed_min (INTEGER, max 30)",
                    "open_assembly_time_min (INTEGER, max 10)",
                    "surface_clean (INTEGER, 1=OK / 0=verunreinigt)",
                    "mixing_deviation_pct (REAL, max 3.0)",
                    "preheating_time_min (INTEGER, Soll 15)",
                    "ambient_humidity_pct (REAL, max 55.0)",
                    "anomaly_type (TEXT)", "decoy_deviation_note (TEXT)",
                ],
            },
        },
        "notes": "Nur SELECT-Abfragen erlaubt. Ergebnisse werden automatisch auf maximal 50 Zeilen begrenzt.",
    }


@app.post("/erp/query")
def run_readonly_sql(req: SqlQueryRequest):
    """Führt eine sichere Read-Only-SELECT-Abfrage auf der SQLite-Datenbank aus."""
    sql = req.sql.strip().rstrip(";")

    # Sicherheitsprüfung 1: Nur SELECT oder WITH erlaubt, keine Mehrfach-Statements
    if not re.match(r"^(SELECT|WITH)\b", sql, re.IGNORECASE):
        raise HTTPException(status_code=400, detail="Nur SELECT-Abfragen sind erlaubt.")
    if ";" in sql or FORBIDDEN_SQL_WORDS.search(sql):
        raise HTTPException(status_code=400, detail="Schreibende oder unsichere SQL-Befehle sind blockiert.")

    # Sicherheitsprüfung 2: SQLite im echten Read-Only-Modus öffnen
    try:
        conn = sqlite3.connect(f"file:{DB_FILE}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql).fetchmany(50)
        conn.close()
        return {
            "sql": sql,
            "row_count": len(rows),
            "truncated_to_50": len(rows) == 50,
            "rows": [dict(row) for row in rows],
        }
    except sqlite3.Error as exc:
        raise HTTPException(status_code=400, detail=f"SQL-Fehler: {exc}")


@app.get("/erp/runs/filter")
def filter_runs(
    anomaly_type: str = "",
    charg: str = "",
    min_temp_below: float = 0.0,
    max_temp_above: float = 0.0,
    max_pressure_below: float = 0.0,
    pot_life_above: int = 0,
    limit: int = 10,
):
    """Filtert Bauteile gezielt per SQL nach Fehlerart, Charge, Temperatur, Anpressdruck oder Topfzeit."""
    conn = get_db()
    query = "SELECT * FROM htw_production_runs WHERE 1=1"
    params = []

    if anomaly_type:
        query += " AND anomaly_type = ?"
        params.append(anomaly_type.upper().strip())
    if charg:
        query += " AND charg = ?"
        params.append(charg.upper().strip())
    if min_temp_below > 0:
        query += " AND measured_min < ?"
        params.append(min_temp_below)
    if max_temp_above > 0:
        query += " AND measured_max > ?"
        params.append(max_temp_above)
    if max_pressure_below > 0:
        query += " AND clamping_pressure_bar < ?"
        params.append(max_pressure_below)
    if pot_life_above > 0:
        query += " AND pot_life_elapsed_min > ?"
        params.append(pot_life_above)

    query += " LIMIT ?"
    params.append(min(max(limit, 1), 50))

    rows = conn.execute(query, params).fetchall()
    conn.close()
    return {"count": len(rows), "results": [dict(row) for row in rows]}


@app.get("/erp/batch/{charg}/parts")
def get_batch_parts(charg: str, limit: int = 20):
    """Vorwärts-Tracing: findet alle Bauteile, die dieselbe Klebstoff-Charge verwendet haben."""
    charg_clean = charg.upper().strip()
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM htw_production_runs WHERE charg = ?",
        (charg_clean,),
    ).fetchall()
    conn.close()

    if not rows:
        raise HTTPException(status_code=404, detail=f"Keine Bauteile für Charge {charg_clean} gefunden")

    breakdown = {}
    affected_parts = []
    ok_count = 0

    for row in rows:
        anomaly = row["anomaly_type"]
        breakdown[anomaly] = breakdown.get(anomaly, 0) + 1

        if anomaly == "OK":
            ok_count += 1
        else:
            affected_parts.append({
                "part_id": row["part_id"],
                "run_id": row["run_id"],
                "anomaly_type": anomaly,
                "measured_min_temp": row["measured_min"],
                "measured_max_temp": row["measured_max"],
                "clamping_pressure_bar": row["clamping_pressure_bar"],
                "pot_life_elapsed_min": row["pot_life_elapsed_min"],
                "surface_cleanliness_ok": bool(row["surface_clean"]),
                "mixing_ratio_deviation_pct": row["mixing_deviation_pct"],
            })

    return {
        "charg": charg_clean,
        "total_parts_in_batch": len(rows),
        "ok_count": ok_count,
        "faulty_or_noteworthy_count": len(affected_parts),
        "anomaly_breakdown": breakdown,
        "affected_parts": affected_parts[:limit],
    }


@app.get("/erp/trace/{part_id}")
def get_trace(part_id: str):
    """Liefert alle gespeicherten Produktions- und Leimdaten für ein einzelnes Bauteil."""
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM htw_production_runs WHERE part_id = ?",
        (part_id.upper().strip(),),
    ).fetchone()
    conn.close()

    if not row:
        raise HTTPException(status_code=404, detail=f"Bauteil {part_id} nicht gefunden")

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
    """Simuliert den AAS-Server der TU Dresden und liefert den Kleber-DMP als IDTA-JSON."""
    conn = get_db()
    row = conn.execute(
        "SELECT b.*, m.name as mat_name, m.manufacturer "
        "FROM erp_batches b JOIN erp_materials m ON b.matnr = m.matnr "
        "WHERE b.charg = ?",
        (charg.upper().strip(),),
    ).fetchone()
    conn.close()

    if not row:
        raise HTTPException(status_code=404, detail=f"Charge {charg} nicht gefunden")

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