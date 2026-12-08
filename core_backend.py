"""
core_backend.py - Haupt-Backend für unseren AAS Supply Chain Demonstrator (HTW Dresden).

Aufgaben dieses Skripts:
1. Lädt Produktionsdaten (ERP) und Kleber-DMPs (TU Dresden) aus `mock_db_service.py`
   (oder nutzt lokale Fallback-Daten, falls die DB mal nicht läuft).
2. Baut daraus den IDTA-konformen Sensor-DPP inkl. BoM-Zuordnung zum Kleber-DMP.
3. Prüft alle Grenzwerte für Ofenaushärtung und das Leimen der Gehäuseschalen.
4. Stellt 8 Werkzeuge (MCP-Tools) für den KI-Agenten (Groq) bereit.
5. Liefert die Weboberfläche (`index.html`) und die REST-API über FastAPI aus.
"""

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from aas_models import (
    build_kleber_dmp_aas,
    build_sensor_dpp_aas,
    compute_sha256,
)

# Optional: FastMCP für echte MCP-Tool-Registrierung
try:
    from mcp.server.fastmcp import FastMCP
    mcp_server = FastMCP("HTW-Core-SupplyChain-Agent")
except ImportError:
    mcp_server = None


# ==============================================================================
# 1. KONFIGURATION & STANDARD-EINSTELLUNGEN
# ==============================================================================

MOCK_DB_BASE_URL = os.getenv("MOCK_DB_BASE_URL", "http://127.0.0.1:8001")
BASYX_URL = os.getenv("BASYX_URL", "http://127.0.0.1:8081").rstrip("/")
INDEX_HTML_PATH = Path(__file__).parent / "index.html"

# Standard-KI ist Groq Cloud (Key kommt aus .env, Umgebungsvariable oder Web-UI)
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
LLM_API_KEY = os.getenv("LLM_API_KEY", os.getenv("GROQ_API_KEY", ""))

app = FastAPI(title="HTW Core Backend & MCP Agent", version="4.2.0")

# Speichert den Chat-Verlauf getrennt pro Tab (session_id)
SESSIONS: Dict[str, Dict[str, Any]] = {}

# Protokolliert Kunden-Eskalationen (Kunden-Chatbot -> HTW-Chatbot)
HTW_ESCALATIONS: List[Dict[str, Any]] = []

SYSTEM_PROMPT = """Du bist der interne KI-Qualitäts- und Supply-Chain-Agent der HTW Dresden (MCP-gestützt).
Antworte freundlich, präzise und auf Deutsch.
- Bei Begrüßungen oder Smalltalk antworte einfach locker ohne Tool-Aufruf.
- Du darfst mehrere MCP-Tools nacheinander kombinieren (Multi-Step-Analyse):
  * Für freie Auswertungen über alle 5.000 Bauteile oder 2.000 Chargen rufe erst `get_db_schema` und dann `query_production_db` mit einer sauberen SQLite-`SELECT`-Abfrage auf.
  * Für Live-Abfragen der echten Verwaltungsschalen nutze `read_basyx_aas`.
  * Für Fehleranalysen kombiniere bei Bedarf `compare_to_window`, `analyze_bonding_influences`, `trace_backward` und `trace_forward`.
- Unterscheide strikt zwischen echten Grenzwertverletzungen (z. B. U-1042: Ofentemperatur zu niedrig; U-1044: Topfzeit überschritten + Anpressdruck zu niedrig) und harmlosen Decoy-Abweichungen (z. B. Honey-Part U-1099: alle Grenzwerte eingehalten, nur +2 Min Vorwärmzeit -> kein Fehler!).
- Nenne bei Fehlerursachen nach Möglichkeit eine kurze Wahrscheinlichkeits-Einschätzung (z. B. 80 % Ofentemperatur unter DMP-Limit, 15 % Sensor-Drift, 5 % Chargenstreuung).
- Gib im Chat keine rohen JSON-Blöcke aus, sondern fasse die Ergebnisse verständlich zusammen und hebe wichtige Werte **fett** hervor."""

CUSTOMER_SYSTEM_PROMPT = """Du bist der Kunden-Support-Chatbot für gelieferte Sensoren der HTW Dresden.
WICHTIGE SICHERHEITSREGEL: Du hast KEINEN direkten Zugriff auf die interne HTW-Datenbank oder interne TU-Daten.
Du darfst ausschließlich:
1. Mit `read_customer_dpp` den mitgelieferten Digitalen Produktpass (DPP) dieses einen Kunden-Bauteils prüfen.
2. Mit `escalate_to_htw_agent` eine RMA-Anfrage an den internen HTW-Qualitätsagenten weiterleiten, WENN:
   - im gelieferten DPP kein Fehler sichtbar ist (z. B. bei Honey-Part U-1099) und der Kunde trotzdem ein Problem meldet, ODER
   - der Kunde nach weiteren betroffenen Bauteilen derselben Charge oder tieferen Produktions-/Lieferantendaten fragt.
Antworte auf Deutsch, höflich, präzise und gib keine rohen JSON-Blöcke oder internen Betriebsgeheimnisse aus."""


# ==============================================================================
# 2. LOKALE FALLBACK-DATEN (falls mock_db_service.py mal nicht läuft)
# ==============================================================================

FALLBACK_TRACE = {
    "U-1042": {
        "part_id": "U-1042",
        "run_id": "RUN-2026-0088",
        "charg": "CH-2610-412",
        "htw_oven_min_limit": 160.0,
        "measured_min_temp": 161.2,
        "measured_max_temp": 174.5,
        "measured_avg_temp": 169.8,
        "hold_duration_min": 50,
        "violation_minutes": 8,
        "clamping_pressure_bar": 2.2,
        "adhesive_layer_thickness_mm": 0.24,
        "pot_life_elapsed_min": 18,
        "open_assembly_time_min": 6,
        "surface_cleanliness_ok": True,
        "mixing_ratio_deviation_pct": 1.1,
        "preheating_time_min": 15,
        "ambient_humidity_pct": 46.0,
        "anomaly_type": "UNDER_TEMP_DMP",
        "decoy_deviation_note": "none",
    },
    "U-1044": {
        "part_id": "U-1044",
        "run_id": "RUN-2026-0091",
        "charg": "CH-2610-412",
        "htw_oven_min_limit": 160.0,
        "measured_min_temp": 171.5,
        "measured_max_temp": 178.2,
        "measured_avg_temp": 175.0,
        "hold_duration_min": 50,
        "violation_minutes": 0,
        "clamping_pressure_bar": 1.1,
        "adhesive_layer_thickness_mm": 0.44,
        "pot_life_elapsed_min": 38,
        "open_assembly_time_min": 13,
        "surface_cleanliness_ok": True,
        "mixing_ratio_deviation_pct": 1.4,
        "preheating_time_min": 15,
        "ambient_humidity_pct": 48.0,
        "anomaly_type": "POT_LIFE_AND_CLAMPING_FAULT",
        "decoy_deviation_note": "none",
    },
    "U-1099": {
        "part_id": "U-1099",
        "run_id": "RUN-2026-0099",
        "charg": "CH-2610-412",
        "htw_oven_min_limit": 160.0,
        "measured_min_temp": 166.4,
        "measured_max_temp": 183.8,
        "measured_avg_temp": 175.1,
        "hold_duration_min": 48,
        "violation_minutes": 0,
        "clamping_pressure_bar": 2.1,
        "adhesive_layer_thickness_mm": 0.23,
        "pot_life_elapsed_min": 19,
        "open_assembly_time_min": 6,
        "surface_cleanliness_ok": True,
        "mixing_ratio_deviation_pct": 1.2,
        "preheating_time_min": 17,
        "ambient_humidity_pct": 52.0,
        "anomaly_type": "DECOY_HARMLESS_PREHEAT",
        "decoy_deviation_note": (
            "Harmlose Decoy-Abweichung: Vorwaermzeit 17 Min statt 15 Min (+2 Min) "
            "und Luftfeuchte 52% (<55% Limit). Alle Ofen- und Schalen-Leim-Grenzwerte voll eingehalten."
        ),
    },
}

FALLBACK_DMP_AAS = build_kleber_dmp_aas()


# ==============================================================================
# 3. DATEN LADEN & IDTA-SUBMODELS AUSLESEN
# ==============================================================================

def check_mock_db_online() -> bool:
    """Prüft kurz, ob der Mock-DB-Service erreichbar ist."""
    try:
        with httpx.Client(timeout=1.2) as client:
            resp = client.get(f"{MOCK_DB_BASE_URL}/erp/stats/summary")
            return resp.status_code == 200
    except Exception:
        return False


def fetch_erp_trace(part_id: str) -> Dict[str, Any]:
    """Holt die Produktions- und Leimdaten eines Bauteils aus der Mock-DB (oder Fallback)."""
    part_id = part_id.upper().strip()
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get(f"{MOCK_DB_BASE_URL}/erp/trace/{part_id}")
            if resp.status_code == 200:
                data = resp.json()
                data["_source"] = "SQLite HTTP"
                return data
    except Exception:
        pass

    if part_id in FALLBACK_TRACE:
        data = dict(FALLBACK_TRACE[part_id])
        data["_source"] = "Lokaler Fallback"
        return data

    raise KeyError(f"Bauteil {part_id} wurde nicht gefunden.")


def fetch_tud_dmp_aas(charg: str) -> Dict[str, Any]:
    """Holt den Kleber-DMP (IDTA AAS JSON) für eine Charge von der simulierten TU Dresden."""
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get(f"{MOCK_DB_BASE_URL}/tud/aas/dmp/{charg.upper().strip()}")
            if resp.status_code == 200:
                return resp.json()
    except Exception:
        pass
    return FALLBACK_DMP_AAS


def _get_german_text(value: Any) -> Optional[str]:
    """Holt aus einer IDTA MultiLanguageProperty den deutschen Text (oder den ersten Eintrag)."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and item.get("language") == "de":
                return item.get("text")
        if value and isinstance(value[0], dict):
            return value[0].get("text")
    return None


def _read_elements_recursive(elements: List[Dict[str, Any]], result: Dict[str, Any]) -> None:
    """Durchläuft verschachtelte AAS-SubmodelElements und liest alle relevanten DMP-Werte aus."""
    for el in elements:
        if not isinstance(el, dict):
            continue

        key = el.get("idShort")
        model_type = el.get("modelType")
        val = el.get("value")

        # Falls es eine Sammlung oder Liste ist -> einfach eine Ebene tiefer gehen
        if model_type in ("SubmodelElementCollection", "SubmodelElementList") and isinstance(val, list):
            _read_elements_recursive(val, result)
            continue
        if model_type == "Entity" and isinstance(el.get("statements"), list):
            _read_elements_recursive(el["statements"], result)
            continue

        # Range-Element für Temperaturfenster
        if model_type == "Range" and key == "CuringTemperatureRange_C":
            if el.get("min") is not None:
                result["min_temp"] = float(el["min"])
            if el.get("max") is not None:
                result["max_temp"] = float(el["max"])
            continue

        # Einzelne Properties zuordnen
        if key == "ManufacturerName":
            text = _get_german_text(val)
            if text:
                result["manufacturer"] = text
        elif key in ("ProductName", "ManufacturerProductDesignation"):
            text = _get_german_text(val)
            if text:
                result["product_name"] = text
        elif key in ("MATNR", "OrderCodeOfManufacturer", "SAP_MATNR") and val is not None:
            result["matnr"] = str(val)
        elif key in ("CHARG", "BatchNumber", "SupplierLotId") and val is not None:
            result["charg"] = str(val)
        elif key == "MinCuringTemp_C" and val is not None:
            result["min_temp"] = float(val)
        elif key == "MaxCuringTemp_C" and val is not None:
            result["max_temp"] = float(val)
        elif key == "MinHoldTime_Min" and val is not None:
            result["min_hold_min"] = int(float(val))
        elif key == "ExpiryDate" and val is not None:
            result["expiry_date"] = str(val)
        elif key == "OpenedShelfLife_Hours" and val is not None:
            result["opened_shelf_life_hours"] = int(float(val))
        elif key == "ActivationTime_Min" and val is not None:
            result["activation_time_min"] = int(float(val))
        elif key == "PreheatingTemp_C" and val is not None:
            result["preheating_temp_c"] = float(val)
        elif key == "UVCuringRequired" and val is not None:
            result["uv_curing_required"] = str(val).lower() == "true"
        elif key == "MaxRelativeHumidity_Pct" and val is not None:
            result["max_humidity_pct"] = float(val)
        elif key == "PotLife_Min" and val is not None:
            result["pot_life_min"] = int(float(val))
        elif key == "MixingTolerance_Pct" and val is not None:
            result["mixing_tolerance_pct"] = float(val)
        elif key == "MinClampingPressure_bar" and val is not None:
            result["min_clamping_pressure_bar"] = float(val)
        elif key == "MaxClampingPressure_bar" and val is not None:
            result["max_clamping_pressure_bar"] = float(val)
        elif key == "MinLayerThickness_mm" and val is not None:
            result["min_layer_thickness_mm"] = float(val)
        elif key == "MaxLayerThickness_mm" and val is not None:
            result["max_layer_thickness_mm"] = float(val)
        elif key == "OpenAssemblyTimeMax_Min" and val is not None:
            result["open_assembly_time_max_min"] = int(float(val))
        elif key == "RequiredSurfaceTreatment" and val is not None:
            result["required_surface_treatment"] = str(val)


def parse_dmp_submodels(dmp_aas: Dict[str, Any]) -> Dict[str, Any]:
    """Extrahiert alle wichtigen Grenzwerte + den SHA-256-Hash aus dem Kleber-DMP."""
    extracted = {
        "manufacturer": "ChemTech Solutions (TU Dresden Simulation)",
        "product_name": "StructaBond 4K-Epoxid",
        "matnr": "000000000001049281",
        "charg": "CH-2610-412",
        "min_temp": 165.0,
        "max_temp": 185.0,
        "min_hold_min": 45,
        "expiry_date": "2027-04-12",
        "opened_shelf_life_hours": 72,
        "activation_time_min": 15,
        "preheating_temp_c": 40.0,
        "uv_curing_required": False,
        "max_humidity_pct": 55.0,
        "pot_life_min": 30,
        "mixing_tolerance_pct": 3.0,
        "min_clamping_pressure_bar": 1.5,
        "max_clamping_pressure_bar": 3.0,
        "min_layer_thickness_mm": 0.15,
        "max_layer_thickness_mm": 0.35,
        "open_assembly_time_max_min": 10,
        "required_surface_treatment": "Plasma-Reinigung & Isopropanol-Entfettung",
    }

    for submodel in dmp_aas.get("submodels", []):
        _read_elements_recursive(submodel.get("submodelElements", []), extracted)

    extracted["sha256_hash"] = compute_sha256(dmp_aas)
    return extracted


# ==============================================================================
# 4. GRENZWERT-PRÜFUNG (OFEN + SCHALEN-LEIMEN) & DPP-BUILDER
# ==============================================================================

def evaluate_part_violations(trace: Dict[str, Any], dmp: Dict[str, Any]) -> List[str]:
    """Vergleicht alle gemessenen Ofen- und Schalen-Leim-Werte mit den DMP-Vorgaben."""
    violations = []

    # 1) Ofentemperatur prüfen
    if trace["measured_min_temp"] < dmp["min_temp"]:
        violations.append(f"Ofentemperatur zu niedrig ({trace['measured_min_temp']} °C < {dmp['min_temp']} °C)")
    if trace["measured_max_temp"] > dmp["max_temp"]:
        violations.append(f"Ofentemperatur zu hoch ({trace['measured_max_temp']} °C > {dmp['max_temp']} °C)")

    # 2) Anpressdruck beim Zusammenfügen der Schalen prüfen
    pressure = trace.get("clamping_pressure_bar", 2.2)
    if pressure < dmp["min_clamping_pressure_bar"] or pressure > dmp["max_clamping_pressure_bar"]:
        violations.append(
            f"Schalen-Anpressdruck ausserhalb Fenster ({pressure} bar, Soll {dmp['min_clamping_pressure_bar']}-{dmp['max_clamping_pressure_bar']} bar)"
        )

    # 3) Klebespalt / Schichtdicke prüfen
    thickness = trace.get("adhesive_layer_thickness_mm", 0.24)
    if thickness < dmp["min_layer_thickness_mm"] or thickness > dmp["max_layer_thickness_mm"]:
        violations.append(
            f"Klebespalt/Schichtdicke ausserhalb Fenster ({thickness} mm, Soll {dmp['min_layer_thickness_mm']}-{dmp['max_layer_thickness_mm']} mm)"
        )

    # 4) Topfzeit & offene Wartezeit des Leims prüfen
    pot_life = trace.get("pot_life_elapsed_min", 18)
    if pot_life > dmp["pot_life_min"]:
        violations.append(f"Leim-Topfzeit ueberschritten ({pot_life} Min > {dmp['pot_life_min']} Min)")

    open_time = trace.get("open_assembly_time_min", 6)
    if open_time > dmp["open_assembly_time_max_min"]:
        violations.append(f"Offene Wartezeit beim Schalenfuegen ueberschritten ({open_time} Min > {dmp['open_assembly_time_max_min']} Min)")

    # 5) Oberflächenreinheit, Mischverhältnis & Luftfeuchte prüfen
    if not trace.get("surface_cleanliness_ok", True):
        violations.append(f"Schalenoberflaeche nicht sauber ({dmp['required_surface_treatment']} fehlgeschlagen)")

    mix_dev = abs(trace.get("mixing_ratio_deviation_pct", 1.1))
    if mix_dev > dmp["mixing_tolerance_pct"]:
        violations.append(f"Mischverhaeltnis Harz:Haerter abgewichen ({mix_dev} % > {dmp['mixing_tolerance_pct']} %)")

    humidity = trace.get("ambient_humidity_pct", 46.0)
    if humidity > dmp["max_humidity_pct"]:
        violations.append(f"Luftfeuchte beim Leimen zu hoch ({humidity} % > {dmp['max_humidity_pct']} %)")

    return violations


def build_dpp_aas(part_id: str) -> Dict[str, Any]:
    """Baut den kompletten Sensor-DPP (inkl. KPI-Zusammenfassung für das Frontend)."""
    trace = fetch_erp_trace(part_id)
    dmp_aas = fetch_tud_dmp_aas(trace["charg"])
    dmp = parse_dmp_submodels(dmp_aas)

    violations = evaluate_part_violations(trace, dmp)
    is_compliant = (len(violations) == 0)

    avg_temp = trace.get("measured_avg_temp", round((trace["measured_min_temp"] + trace["measured_max_temp"]) / 2.0, 1))
    violation_min = trace.get("violation_minutes", 0 if trace["measured_min_temp"] >= dmp["min_temp"] else 8)

    dpp_env = build_sensor_dpp_aas(
        part_id=trace["part_id"],
        charg=trace["charg"],
        matnr=dmp["matnr"],
        run_id=trace.get("run_id", "RUN-2026-0088"),
        measured_min_temp=trace["measured_min_temp"],
        measured_max_temp=trace["measured_max_temp"],
        measured_avg_temp=avg_temp,
        hold_duration_min=trace.get("hold_duration_min", 50),
        violation_minutes=violation_min,
        htw_oven_min_limit=trace.get("htw_oven_min_limit", 160.0),
        dmp_min_temp=dmp["min_temp"],
        dmp_max_temp=dmp["max_temp"],
        anomaly_type=trace.get("anomaly_type", "UNKNOWN"),
        dmp_snapshot_sha256=dmp["sha256_hash"],
        preheating_time_min=trace.get("preheating_time_min", 15),
        ambient_humidity_pct=trace.get("ambient_humidity_pct", 46.0),
        clamping_pressure_bar=trace.get("clamping_pressure_bar", 2.2),
        adhesive_layer_thickness_mm=trace.get("adhesive_layer_thickness_mm", 0.24),
        pot_life_elapsed_min=trace.get("pot_life_elapsed_min", 18),
        open_assembly_time_min=trace.get("open_assembly_time_min", 6),
        surface_cleanliness_ok=trace.get("surface_cleanliness_ok", True),
        mixing_ratio_deviation_pct=trace.get("mixing_ratio_deviation_pct", 1.1),
        decoy_deviation_note=trace.get("decoy_deviation_note", "none"),
    )

    return {
        "summaryKpis": {
            "partId": trace["part_id"],
            "batchCharg": trace["charg"],
            "anomalyType": trace.get("anomaly_type", "UNKNOWN"),
            "measuredRangeC": f"{trace['measured_min_temp']} - {trace['measured_max_temp']} °C",
            "allowedWindowC": f"{dmp['min_temp']} - {dmp['max_temp']} °C",
            "clampingPressureBar": trace.get("clamping_pressure_bar", 2.2),
            "potLifeElapsedMin": trace.get("pot_life_elapsed_min", 18),
            "dmpCompliant": is_compliant,
            "violations": violations,
        },
        "assetAdministrationShells": dpp_env["assetAdministrationShells"],
        "submodels": dpp_env["submodels"],
    }


# ==============================================================================
# 5. MCP-TOOLS (Die 8 Werkzeuge für unseren KI-Agenten)
# ==============================================================================

def tool_get_fleet_summary() -> Dict[str, Any]:
    with httpx.Client(timeout=4.0) as client:
        return client.get(f"{MOCK_DB_BASE_URL}/erp/stats/summary").json()


def tool_filter_anomalies(
    anomaly_type: str = "",
    charg: str = "",
    min_temp_below: float = 0.0,
    max_temp_above: float = 0.0,
    max_pressure_below: float = 0.0,
    pot_life_above: int = 0,
    limit: int = 10,
) -> Dict[str, Any]:
    params: Dict[str, Any] = {"limit": limit}
    if anomaly_type:
        params["anomaly_type"] = anomaly_type
    if charg:
        params["charg"] = charg
    if min_temp_below > 0:
        params["min_temp_below"] = min_temp_below
    if max_temp_above > 0:
        params["max_temp_above"] = max_temp_above
    if max_pressure_below > 0:
        params["max_pressure_below"] = max_pressure_below
    if pot_life_above > 0:
        params["pot_life_above"] = pot_life_above

    with httpx.Client(timeout=4.0) as client:
        return client.get(f"{MOCK_DB_BASE_URL}/erp/runs/filter", params=params).json()


def tool_get_process_window(charg: str = "CH-2610-412") -> Dict[str, Any]:
    dmp = parse_dmp_submodels(fetch_tud_dmp_aas(charg))
    return {
        "tool": "get_process_window",
        "charg": dmp["charg"],
        "product_name": dmp["product_name"],
        "curing_temp_window_c": f"{dmp['min_temp']} - {dmp['max_temp']}",
        "min_hold_time_min": dmp["min_hold_min"],
        "expiry_date": dmp["expiry_date"],
        "opened_shelf_life_hours": dmp["opened_shelf_life_hours"],
        "activation_time_min": dmp["activation_time_min"],
        "preheating_temp_c": dmp["preheating_temp_c"],
        "uv_curing_required": dmp["uv_curing_required"],
        "max_humidity_pct": dmp["max_humidity_pct"],
        "pot_life_min": dmp["pot_life_min"],
        "mixing_tolerance_pct": dmp["mixing_tolerance_pct"],
        "clamping_pressure_window_bar": f"{dmp['min_clamping_pressure_bar']} - {dmp['max_clamping_pressure_bar']}",
        "layer_thickness_window_mm": f"{dmp['min_layer_thickness_mm']} - {dmp['max_layer_thickness_mm']}",
        "open_assembly_time_max_min": dmp["open_assembly_time_max_min"],
        "required_surface_treatment": dmp["required_surface_treatment"],
    }


def tool_get_dpp(part_id: str) -> Dict[str, Any]:
    return build_dpp_aas(part_id)


def tool_compare_to_window(part_id: str) -> Dict[str, Any]:
    trace = fetch_erp_trace(part_id)
    dmp = parse_dmp_submodels(fetch_tud_dmp_aas(trace["charg"]))
    violations = evaluate_part_violations(trace, dmp)
    return {
        "tool": "compare_to_window",
        "part_id": trace["part_id"],
        "charg": trace["charg"],
        "anomaly_type": trace.get("anomaly_type"),
        "min_temp": trace["measured_min_temp"],
        "max_temp": trace["measured_max_temp"],
        "dmp_min": dmp["min_temp"],
        "dmp_max": dmp["max_temp"],
        "clamping_pressure_bar": trace.get("clamping_pressure_bar", 2.2),
        "adhesive_layer_thickness_mm": trace.get("adhesive_layer_thickness_mm", 0.24),
        "pot_life_elapsed_min": trace.get("pot_life_elapsed_min", 18),
        "open_assembly_time_min": trace.get("open_assembly_time_min", 6),
        "surface_cleanliness_ok": trace.get("surface_cleanliness_ok", True),
        "mixing_ratio_deviation_pct": trace.get("mixing_ratio_deviation_pct", 1.1),
        "preheating_time_min": trace.get("preheating_time_min", 15),
        "ambient_humidity_pct": trace.get("ambient_humidity_pct", 46.0),
        "decoy_deviation_note": trace.get("decoy_deviation_note", "none"),
        "violations": violations,
        "passed": len(violations) == 0,
    }


def tool_analyze_bonding_influences(part_id: str) -> Dict[str, Any]:
    trace = fetch_erp_trace(part_id)
    dmp = parse_dmp_submodels(fetch_tud_dmp_aas(trace["charg"]))
    violations = evaluate_part_violations(trace, dmp)
    return {
        "tool": "analyze_bonding_influences",
        "part_id": trace["part_id"],
        "charg": trace["charg"],
        "bonding_checks": {
            "clamping_pressure_bar": {"measured": trace.get("clamping_pressure_bar", 2.2), "allowed": f"{dmp['min_clamping_pressure_bar']}-{dmp['max_clamping_pressure_bar']} bar"},
            "adhesive_layer_thickness_mm": {"measured": trace.get("adhesive_layer_thickness_mm", 0.24), "allowed": f"{dmp['min_layer_thickness_mm']}-{dmp['max_layer_thickness_mm']} mm"},
            "pot_life_elapsed_min": {"measured": trace.get("pot_life_elapsed_min", 18), "max_allowed": f"{dmp['pot_life_min']} min"},
            "open_assembly_time_min": {"measured": trace.get("open_assembly_time_min", 6), "max_allowed": f"{dmp['open_assembly_time_max_min']} min"},
            "surface_cleanliness_ok": {"measured": trace.get("surface_cleanliness_ok", True), "required": dmp["required_surface_treatment"]},
            "mixing_ratio_deviation_pct": {"measured": trace.get("mixing_ratio_deviation_pct", 1.1), "max_allowed": f"{dmp['mixing_tolerance_pct']} %"},
            "ambient_humidity_pct": {"measured": trace.get("ambient_humidity_pct", 46.0), "max_allowed": f"{dmp['max_humidity_pct']} %"},
            "curing_temp_c": {"measured": f"{trace['measured_min_temp']}-{trace['measured_max_temp']} °C", "allowed": f"{dmp['min_temp']}-{dmp['max_temp']} °C"},
        },
        "violations": violations,
        "decoy_deviation_note": trace.get("decoy_deviation_note", "none"),
        "passed": len(violations) == 0,
    }


def tool_trace_backward(part_id: str) -> Dict[str, Any]:
    trace = fetch_erp_trace(part_id)
    dmp = parse_dmp_submodels(fetch_tud_dmp_aas(trace["charg"]))
    return {
        "tool": "trace_backward",
        "part_id": trace["part_id"],
        "charg": trace["charg"],
        "matnr": dmp["matnr"],
        "supplier": dmp["manufacturer"],
        "expiry_date": dmp["expiry_date"],
        "hash": dmp["sha256_hash"][:16],
    }


def tool_trace_forward(charg: str = "CH-2610-412") -> Dict[str, Any]:
    """Findet alle weiteren Bauteile und Fehlerfälle, die dieselbe Klebstoff-Charge nutzen."""
    charg_clean = charg.upper().strip()
    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.get(f"{MOCK_DB_BASE_URL}/erp/batch/{charg_clean}/parts")
            if resp.status_code == 200:
                data = resp.json()
                data["tool"] = "trace_forward"
                return data
    except Exception:
        pass

    # Fallback auf lokale Demo-Teile
    matching = [item for item in FALLBACK_TRACE.values() if item["charg"].upper() == charg_clean]
    breakdown: Dict[str, int] = {}
    affected = []
    for item in matching:
        anomaly = item["anomaly_type"]
        breakdown[anomaly] = breakdown.get(anomaly, 0) + 1
        if anomaly != "OK":
            affected.append({
                "part_id": item["part_id"],
                "run_id": item["run_id"],
                "anomaly_type": anomaly,
                "measured_min_temp": item["measured_min_temp"],
                "clamping_pressure_bar": item.get("clamping_pressure_bar"),
                "pot_life_elapsed_min": item.get("pot_life_elapsed_min"),
            })

    return {
        "tool": "trace_forward",
        "charg": charg_clean,
        "total_parts_in_batch": len(matching),
        "ok_count": sum(1 for item in matching if item["anomaly_type"] == "OK"),
        "faulty_or_noteworthy_count": len(affected),
        "anomaly_breakdown": breakdown,
        "affected_parts": affected,
    }


def tool_get_db_schema() -> Dict[str, Any]:
    """Liest das Tabellen-Schema der Produktionsdatenbank aus (hilft dem LLM beim SQL-Schreiben)."""
    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.get(f"{MOCK_DB_BASE_URL}/erp/schema")
            if resp.status_code == 200:
                data = resp.json()
                data["tool"] = "get_db_schema"
                return data
    except Exception:
        pass
    return {
        "tool": "get_db_schema",
        "error": "Mock-DB nicht erreichbar. Verfügbare Tabellen: erp_materials, erp_batches, htw_production_runs.",
    }


def tool_query_production_db(sql: str) -> Dict[str, Any]:
    """Führt eine sichere Read-Only-SELECT-Abfrage auf der SQLite-Datenbank aus (max. 50 Zeilen)."""
    try:
        with httpx.Client(timeout=6.0) as client:
            resp = client.post(f"{MOCK_DB_BASE_URL}/erp/query", json={"sql": sql})
            if resp.status_code == 200:
                data = resp.json()
                data["tool"] = "query_production_db"
                return data
            return {"tool": "query_production_db", "error": resp.json().get("detail", resp.text)}
    except Exception as exc:
        return {"tool": "query_production_db", "error": f"Datenbank-Abfrage fehlgeschlagen: {exc}"}


def tool_read_basyx_aas(query_id: str = "U-1042") -> Dict[str, Any]:
    """Liest live die echten Verwaltungsschalen (Shells & Submodels) aus Eclipse BaSyx (:8081)."""
    search = query_id.upper().strip()
    try:
        with httpx.Client(timeout=4.0) as client:
            shells_resp = client.get(f"{BASYX_URL}/shells")
            submodels_resp = client.get(f"{BASYX_URL}/submodels")
            if shells_resp.status_code != 200:
                return {"tool": "read_basyx_aas", "error": f"BaSyx antwortet mit Status {shells_resp.status_code}"}

            shells = shells_resp.json().get("result", [])
            submodels = submodels_resp.json().get("result", []) if submodels_resp.status_code == 200 else []

            # Passende Shells zur Suchanfrage (z. B. U-1042, U-1044, CH-2610-412) finden
            matched_shells = [
                s for s in shells
                if search in s.get("id", "").upper() or search in s.get("idShort", "").upper()
            ]
            # Zugehörige Submodels sammeln
            sm_ids = set()
            for shell in matched_shells:
                for ref in shell.get("submodels", []):
                    for key in ref.get("keys", []):
                        sm_ids.add(key.get("value"))

            matched_submodels = [sm for sm in submodels if sm.get("id") in sm_ids]
            return {
                "tool": "read_basyx_aas",
                "basyx_url": BASYX_URL,
                "query": search,
                "total_shells_in_basyx": len(shells),
                "matched_shells": [
                    {"idShort": s.get("idShort"), "id": s.get("id"), "globalAssetId": s.get("assetInformation", {}).get("globalAssetId")}
                    for s in matched_shells
                ],
                "matched_submodels": [
                    {"idShort": sm.get("idShort"), "id": sm.get("id"), "semanticId": (sm.get("semanticId", {}).get("keys") or [{}])[0].get("value")}
                    for sm in matched_submodels
                ],
            }
    except Exception as exc:
        return {"tool": "read_basyx_aas", "error": f"BaSyx unter {BASYX_URL} nicht erreichbar: {exc}"}


# Echte Registrierung aller 11 Tools im FastMCP-Server (falls mcp-Paket installiert ist)
if mcp_server is not None:
    mcp_server.tool(name="get_db_schema")(tool_get_db_schema)
    mcp_server.tool(name="query_production_db")(tool_query_production_db)
    mcp_server.tool(name="read_basyx_aas")(tool_read_basyx_aas)
    mcp_server.tool(name="get_dpp")(tool_get_dpp)
    mcp_server.tool(name="get_process_window")(tool_get_process_window)
    mcp_server.tool(name="compare_to_window")(tool_compare_to_window)
    mcp_server.tool(name="analyze_bonding_influences")(tool_analyze_bonding_influences)
    mcp_server.tool(name="trace_backward")(tool_trace_backward)
    mcp_server.tool(name="trace_forward")(tool_trace_forward)
    mcp_server.tool(name="get_fleet_summary")(tool_get_fleet_summary)
    mcp_server.tool(name="filter_anomalies")(tool_filter_anomalies)


# ==============================================================================
# 6. KI-AGENT (Multi-Step-Loop mit Groq/OpenAI/Ollama + lokaler Regel-Fallback)
# ==============================================================================

AGENT_TOOLS_SCHEMA = [
    {"type": "function", "function": {"name": "get_db_schema", "description": "Gibt Tabellen- und Spaltennamen der Produktionsdatenbank zurück (immer vor query_production_db aufrufen).", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "query_production_db", "description": "Führt eine sichere Read-Only-SELECT-Abfrage (SQLite) über alle 5.000 Bauteile und 2.000 Chargen aus (max. 50 Zeilen).", "parameters": {"type": "object", "properties": {"sql": {"type": "string", "description": "Gültige SQLite SELECT-Abfrage"}}, "required": ["sql"]}}},
    {"type": "function", "function": {"name": "read_basyx_aas", "description": "Liest live Shells und Submodels direkt aus dem Eclipse BaSyx AAS-Server (:8081).", "parameters": {"type": "object", "properties": {"query_id": {"type": "string", "description": "Bauteil-ID oder Charge, z. B. U-1042, U-1044 oder CH-2610-412"}}, "required": ["query_id"]}}},
    {"type": "function", "function": {"name": "compare_to_window", "description": "Prüft ein Bauteil gegen alle DMP- und Schalen-Leim-Grenzwerte.", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "analyze_bonding_influences", "description": "Prüft alle Einflüsse beim Leimen der Schalen und dem Leim (Anpressdruck, Klebespalt, Topfzeit, offene Zeit, Oberflächenreinheit, Mischverhältnis).", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "get_process_window", "description": "Liest alle DMP-Vorgaben einer Klebstoff-Charge.", "parameters": {"type": "object", "properties": {"charg": {"type": "string"}}, "required": ["charg"]}}},
    {"type": "function", "function": {"name": "get_dpp", "description": "Lädt den vollständigen IDTA-Sensor-DPP inkl. BoM-Zuordnung.", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "trace_backward", "description": "Verfolgt die Herkunft eines Bauteils (Charge, Lieferant, MATNR, Haltbarkeit).", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "trace_forward", "description": "Findet alle weiteren Bauteile und Fehlerfälle aus derselben Klebstoff-Charge.", "parameters": {"type": "object", "properties": {"charg": {"type": "string"}}, "required": ["charg"]}}},
    {"type": "function", "function": {"name": "get_fleet_summary", "description": "Zeigt die Gesamtstatistik über alle 5.000 Bauteile.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "filter_anomalies", "description": "Filtert Bauteile per SQL nach Fehlerart, Charge, Temperaturgrenze, Anpressdruck oder Topfzeit.", "parameters": {"type": "object", "properties": {"anomaly_type": {"type": "string", "enum": ["UNDER_TEMP_DMP", "OVER_TEMP_DMP", "LOW_CLAMPING_PRESSURE", "POT_LIFE_EXCEEDED", "SURFACE_CONTAMINATION", "MIXING_RATIO_ERROR", "POT_LIFE_AND_CLAMPING_FAULT", "DECOY_HARMLESS_PREHEAT"]}, "charg": {"type": "string"}, "min_temp_below": {"type": "number"}, "max_temp_above": {"type": "number"}, "max_pressure_below": {"type": "number"}, "pot_life_above": {"type": "integer"}, "limit": {"type": "integer"}}}}},
]


def run_tool_by_name(name: str, args: dict, default_part: str) -> Dict[str, Any]:
    """Führt das vom LLM angeforderte MCP-Tool aus."""
    part_id = args.get("part_id", default_part).upper()

    if name == "get_db_schema":
        return tool_get_db_schema()
    if name == "query_production_db":
        return tool_query_production_db(args.get("sql", ""))
    if name == "read_basyx_aas":
        return tool_read_basyx_aas(args.get("query_id", part_id))
    if name == "compare_to_window":
        return tool_compare_to_window(part_id)
    if name == "analyze_bonding_influences":
        return tool_analyze_bonding_influences(part_id)
    if name == "get_process_window":
        return tool_get_process_window(args.get("charg", "CH-2610-412"))
    if name == "get_dpp":
        return tool_get_dpp(part_id)
    if name == "trace_backward":
        return tool_trace_backward(part_id)
    if name == "trace_forward":
        return tool_trace_forward(args.get("charg", "CH-2610-412"))
    if name == "get_fleet_summary":
        return tool_get_fleet_summary()
    if name == "filter_anomalies":
        return tool_filter_anomalies(
            anomaly_type=args.get("anomaly_type", ""),
            charg=args.get("charg", ""),
            min_temp_below=float(args.get("min_temp_below", 0.0) or 0.0),
            max_temp_above=float(args.get("max_temp_above", 0.0) or 0.0),
            max_pressure_below=float(args.get("max_pressure_below", 0.0) or 0.0),
            pot_life_above=int(args.get("pot_life_above", 0) or 0),
            limit=int(args.get("limit", 10) or 10),
        )

    return {"error": f"Unbekanntes Tool: {name}"}


def ask_llm_agent(msg: str, part_id: str, session_id: str, max_rounds: int = 4) -> Optional[Dict[str, Any]]:
    """
    Multi-Step-Agent-Loop:
    Das LLM darf in bis zu `max_rounds` Schritten nacheinander MCP-Tools aufrufen
    (z. B. erst Schema -> dann SQL-Query -> dann Bauteil-Detailprüfung), bevor es antwortet.
    """
    if LLM_PROVIDER == "fallback":
        return None
    if not LLM_API_KEY and LLM_PROVIDER != "ollama":
        return None

    session = SESSIONS.setdefault(session_id, {"memory": [], "active_part": part_id})
    headers = {"Content-Type": "application/json"}
    if LLM_PROVIDER != "ollama":
        headers["Authorization"] = f"Bearer {LLM_API_KEY}"

    messages = [{"role": "system", "content": SYSTEM_PROMPT + f"\nAktuelles Fokus-Bauteil: {part_id}"}]
    messages.extend(session["memory"][-6:])
    messages.append({"role": "user", "content": msg})

    steps: List[Dict[str, Any]] = []
    tool_outputs: Dict[str, Any] = {}
    tools_used: List[str] = []
    active_part = part_id

    try:
        with httpx.Client(timeout=35.0) as client:
            for round_idx in range(1, max_rounds + 1):
                # In der letzten Runde zwingen wir das LLM zu einer finalen Antwort (tools=None)
                allow_tools = (round_idx < max_rounds)
                payload: Dict[str, Any] = {
                    "model": LLM_MODEL,
                    "messages": messages,
                }
                if allow_tools:
                    payload["tools"] = AGENT_TOOLS_SCHEMA
                    payload["tool_choice"] = "auto"

                resp = client.post(f"{LLM_BASE_URL}/chat/completions", headers=headers, json=payload)
                if resp.status_code != 200:
                    return {
                        "reply": f"⚠️ **API-Fehler ({LLM_PROVIDER.upper()}):** Code {resp.status_code}\n`{resp.text}`",
                        "tool_used": "error",
                        "tool_output": tool_outputs,
                        "steps": steps,
                        "active_part": active_part,
                    }

                choice = resp.json()["choices"][0]["message"]
                tool_calls = choice.get("tool_calls", []) if allow_tools else []

                # Wenn das LLM kein weiteres Tool braucht -> wir haben die finale Antwort!
                if not tool_calls:
                    return {
                        "reply": choice.get("content", ""),
                        "tool_used": " → ".join(tools_used) if tools_used else "Direkter LLM Dialog",
                        "tool_output": tool_outputs,
                        "steps": steps,
                        "active_part": active_part,
                    }

                # Alle Tool-Aufrufe dieser Runde ausführen und in `messages` zurückfüttern
                messages.append(choice)
                for call in tool_calls:
                    fn_name = call["function"]["name"]
                    fn_args = json.loads(call["function"].get("arguments") or "{}")
                    if "part_id" in fn_args:
                        active_part = fn_args["part_id"].upper()

                    result = run_tool_by_name(fn_name, fn_args, active_part)
                    step_num = len(steps) + 1
                    steps.append({
                        "step": step_num,
                        "tool": fn_name,
                        "args": fn_args,
                        "result": result,
                    })
                    tool_outputs[f"{step_num}_{fn_name}"] = result
                    tools_used.append(fn_name)

                    messages.append({
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "name": fn_name,
                        "content": json.dumps(result, ensure_ascii=False),
                    })

                    if fn_name == "filter_anomalies" and result.get("results"):
                        active_part = result["results"][0]["part_id"]

            return {
                "reply": "Die Analyse wurde nach maximalen MCP-Schritten abgeschlossen.",
                "tool_used": " → ".join(tools_used),
                "tool_output": tool_outputs,
                "steps": steps,
                "active_part": active_part,
            }

    except httpx.TimeoutException:
        return {"reply": "⚠️ **Timeout:** Das LLM hat zu lange gebraucht.", "tool_used": "error", "tool_output": {}, "steps": steps, "active_part": active_part}
    except Exception as exc:
        return {"reply": f"⚠️ **Netzwerk-Fehler:** {exc}", "tool_used": "error", "tool_output": {}, "steps": steps, "active_part": active_part}


def fallback_rule_agent(msg: str, part_id: str) -> Dict[str, Any]:
    """Einfacher Regel-Agent, der einspringt, wenn noch kein Groq API-Key eingetragen ist."""
    wants_stats = any(w in msg for w in ["statistik", "tausende", "5.000"])
    wants_forward = any(w in msg for w in ["weitere", "noch", "andere", "charge", "betroffen", "forward", "selbe", "gleiche", "problem"])
    wants_bonding = any(w in msg for w in ["leim", "schale", "anpress", "topfzeit", "spalt", "misch", "reinheit", "einfluss", "einflüsse"])
    wants_dmp = any(w in msg for w in ["dmp", "prozessfenster", "vorgabe", "haltbarkeit", "expiry"])
    wants_rma = any(w in msg for w in ["warum", "fehler", "prüfe", "pruefe", "u-", "honey"])

    if wants_stats:
        res = tool_get_fleet_summary()
        return {
            "reply": f"📊 **DB-Statistik:** **{res['total_parts_in_db']}** Bauteile in der Datenbank. Aufschlüsselung: `{res.get('anomaly_breakdown', {})}`.",
            "tool_used": "get_fleet_summary",
            "tool_output": res,
            "active_part": part_id,
        }

    if (wants_forward and not any(p in msg for p in ["u-1042", "u-1044", "u-1099"])) or "derselben charge" in msg or "weitere" in msg:
        charg = fetch_erp_trace(part_id)["charg"]
        res = tool_trace_forward(charg)
        parts_list = ", ".join([f"**{p['part_id']}** (`{p['anomaly_type']}`)" for p in res.get("affected_parts", [])[:6]])
        return {
            "reply": (
                f"🔎 **Vorwärts-Tracing für Charge `{charg}`:** "
                f"Insgesamt **{res['total_parts_in_batch']}** Bauteile gefunden "
                f"(**{res['faulty_or_noteworthy_count']}** auffällig/fehlerhaft, **{res['ok_count']}** OK).\n"
                f"Betroffene Bauteile: {parts_list or 'keine weiteren'}.\n"
                f"*(Hinweis: Aktuell läuft der lokale Fallback-Agent — für freie KI-Analysen bitte Groq API-Key setzen.)*"
            ),
            "tool_used": "trace_forward",
            "tool_output": res,
            "active_part": part_id,
        }

    if wants_bonding:
        res = tool_analyze_bonding_influences(part_id)
        if res["passed"]:
            note = f" Hinweis: {res['decoy_deviation_note']}" if res.get("decoy_deviation_note") != "none" else ""
            reply = f"✅ **Schalen-Leim-Analyse `{part_id}` (Charge `{res['charg']}`):** Alle Ofen- und Leim-Grenzwerte eingehalten!{note}"
        else:
            reply = f"❌ **Schalen-Leim-Analyse `{part_id}` (Charge `{res['charg']}`):** Verletzungen: **{' ; '.join(res['violations'])}**."
        return {"reply": reply, "tool_used": "analyze_bonding_influences", "tool_output": res, "active_part": part_id}

    if wants_dmp:
        res = tool_get_process_window("CH-2610-412")
        return {
            "reply": (
                f"📋 **DMP-Vorgaben `{res['charg']}` ({res['product_name']}):** "
                f"Ofen **{res['curing_temp_window_c']} °C** (min. **{res['min_hold_time_min']} Min**), "
                f"Anpressdruck **{res['clamping_pressure_window_bar']} bar**, "
                f"Klebespalt **{res['layer_thickness_window_mm']} mm**, "
                f"Topfzeit max. **{res['pot_life_min']} Min**, Haltbarkeit bis **{res['expiry_date']}**."
            ),
            "tool_used": "get_process_window",
            "tool_output": res,
            "active_part": part_id,
        }

    if wants_rma:
        res = tool_compare_to_window(part_id)
        if res["passed"]:
            note = f" ({res['decoy_deviation_note']})" if res.get("decoy_deviation_note") != "none" else ""
            reply = f"✅ **Prüfung `{part_id}` (Charge `{res['charg']}`):** Alle DMP- & Leim-Grenzwerte eingehalten!{note}"
        else:
            reply = f"❌ **Prüfung `{part_id}` (Charge `{res['charg']}`):** Fehler erkannt — **{' ; '.join(res.get('violations', []))}**."
        return {"reply": reply, "tool_used": "compare_to_window", "tool_output": res, "active_part": part_id}

    return {
        "reply": f"Ich prüfe aktuell **`{part_id}`**. Frag mich z. B. nach **weiteren Problemen in derselben Charge**, den **Schalen-Leim-Einflüssen** oder **DMP-Vorgaben**.",
        "tool_used": "none",
        "tool_output": {},
        "active_part": part_id,
    }


# ==============================================================================
# 6b. KUNDEN-CHATBOT (Eingeschränkte Rechte: nur eigener DPP + Weiterleitung an HTW)
# ==============================================================================

CUSTOMER_TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "read_customer_dpp",
            "description": "Liest ausschließlich den mitgelieferten Digitalen Produktpass (DPP) dieses einzelnen Kunden-Bauteils (kein Datenbank-Vollzugriff).",
            "parameters": {
                "type": "object",
                "properties": {"part_id": {"type": "string"}},
                "required": ["part_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "escalate_to_htw_agent",
            "description": "Leitet eine RMA- oder Tiefenprüfungs-Anfrage an den internen HTW-Qualitätsagenten weiter (z. B. wenn im DPP kein Fehler sichtbar ist oder weitere Teile derselben Charge geprüft werden sollen).",
            "parameters": {
                "type": "object",
                "properties": {
                    "part_id": {"type": "string"},
                    "customer_question": {"type": "string"},
                },
                "required": ["part_id", "customer_question"],
            },
        },
    },
]


def tool_read_customer_dpp(part_id: str) -> Dict[str, Any]:
    """Kunden-Ansicht des DPP: enthält nur die eigenen Produktpass-Daten, keine internen HTW-Statistiken."""
    dpp = build_dpp_aas(part_id)
    k = dpp["summaryKpis"]
    return {
        "tool": "read_customer_dpp",
        "part_id": k["partId"],
        "adhesive_batch_charg": k["batchCharg"],
        "measured_oven_temp_c": k["measuredRangeC"],
        "allowed_dmp_window_c": k["allowedWindowC"],
        "clamping_pressure_bar": k["clampingPressureBar"],
        "pot_life_elapsed_min": k["potLifeElapsedMin"],
        "dmp_compliant": k["dmpCompliant"],
        "visible_violations": k["violations"],
    }


def tool_escalate_to_htw_agent(part_id: str, customer_question: str) -> Dict[str, Any]:
    """
    Agent-to-Agent Weiterleitung:
    Der Kunden-Chatbot ruft hierüber den internen HTW-Chatbot auf, der vollen MCP-Zugriff
    auf die 5.000er SQL-Datenbank, BaSyx und die TU-DMPs hat.
    """
    part_clean = part_id.upper().strip()
    htw_prompt = (
        f"[Kunden-Eskalation für Bauteil {part_clean}] "
        f"Kundenfrage: {customer_question}. "
        f"Prüfe intern alle Produktions-, Schalen-Leim-, Chargen- und TU-DMP-Daten und formuliere "
        f"eine klare, kundenfreundliche Rückmeldung (ohne interne Ausschussquoten oder geheime Lieferanten-Rohstoffe)."
    )

    # Internen HTW-Agenten (Groq oder Fallback) befragen
    htw_res = ask_llm_agent(htw_prompt, part_clean, session_id=f"htw_escalation_{part_clean}")
    if not htw_res or htw_res.get("tool_used") == "error":
        htw_res = fallback_rule_agent(customer_question.lower() + f" {part_clean.lower()}", part_clean)

    ticket = {
        "ticket_id": f"RMA-{len(HTW_ESCALATIONS) + 1:03d}",
        "part_id": part_clean,
        "customer_question": customer_question,
        "htw_tools_used": htw_res.get("tool_used", "none"),
        "htw_reply": htw_res.get("reply", ""),
    }
    HTW_ESCALATIONS.append(ticket)

    return {
        "tool": "escalate_to_htw_agent",
        "ticket_id": ticket["ticket_id"],
        "escalated_to": "HTW-Qualitätsagent (Vollzugriff: SQL-MCP + BaSyx + TU-DMP)",
        "htw_tools_used": ticket["htw_tools_used"],
        "htw_steps": htw_res.get("steps", []),
        "htw_answer_for_customer": ticket["htw_reply"],
    }


def fallback_customer_agent(msg: str, part_id: str) -> Dict[str, Any]:
    """Lokaler Kunden-Fallback (ohne API-Key): prüft erst eigenen DPP, eskaliert sonst automatisch an HTW."""
    dpp_view = tool_read_customer_dpp(part_id)
    steps: List[Dict[str, Any]] = [
        {"step": 1, "tool": "read_customer_dpp", "args": {"part_id": part_id}, "result": dpp_view}
    ]

    wants_deep_check = any(w in msg for w in ["weitere", "charge", "andere", "datenbank", "tu", "lieferant", "tief", "prüf", "fehler", "warum"])

    # Wenn im DPP bereits klare Fehler stehen UND nicht nach weiteren Teilen/DB gefragt wurde -> direkt antworten
    if not dpp_view["dmp_compliant"] and not any(w in msg for w in ["weitere", "andere", "charge"]):
        v_str = "; ".join(dpp_view["visible_violations"])
        return {
            "reply": (
                f"**Auswertung Ihres gelieferten Produktpasses (`{part_id}`):**\n"
                f"Im DPP wurde bereits eine Abweichung festgestellt: **{v_str}**.\n"
                f"Sie können direkt eine RMA-Reklamation auslösen oder nachfragen, ob weitere Teile Ihrer Charge **`{dpp_view['adhesive_batch_charg']}`** betroffen sind (dann leite ich an die HTW weiter)."
            ),
            "tool_used": "read_customer_dpp",
            "tool_output": dpp_view,
            "steps": steps,
            "escalated_to_htw": False,
            "active_part": part_id,
        }

    # Im DPP ist kein Fehler sichtbar (z. B. Honey-Part U-1099) ODER der Kunde will Chargen-/DB-Prüfung -> Weiterleitung an HTW!
    if dpp_view["dmp_compliant"] or wants_deep_check:
        esc = tool_escalate_to_htw_agent(part_id, msg)
        steps.append({"step": 2, "tool": "escalate_to_htw_agent", "args": {"part_id": part_id}, "result": esc})
        return {
            "reply": (
                f"Im gelieferten Produktpass (`{part_id}`) wurden keine direkten Fehler gefunden — daher wurde Ihre Anfrage automatisch als Ticket **`{esc['ticket_id']}`** an den **HTW-Qualitätsagenten** weitergeleitet.\n\n"
                f"**Rückmeldung der HTW Dresden:**\n{esc['htw_answer_for_customer']}"
            ),
            "tool_used": "read_customer_dpp → escalate_to_htw_agent",
            "tool_output": {"customer_dpp": dpp_view, "htw_escalation": esc},
            "steps": steps,
            "escalated_to_htw": True,
            "active_part": part_id,
        }

    return {
        "reply": f"Ich bin Ihr Kunden-Assistent für Bauteil **`{part_id}`**. Stellen Sie mir eine Frage zum Produktpass oder zu einem möglichen Fehlerfall.",
        "tool_used": "none",
        "tool_output": {},
        "steps": [],
        "escalated_to_htw": False,
        "active_part": part_id,
    }


def ask_customer_agent(msg: str, part_id: str, session_id: str) -> Dict[str, Any]:
    """Kunden-Chatbot mit strikt begrenzten Rechten (nur read_customer_dpp & escalate_to_htw_agent)."""
    if LLM_PROVIDER == "fallback" or (not LLM_API_KEY and LLM_PROVIDER != "ollama"):
        return fallback_customer_agent(msg, part_id)

    session = SESSIONS.setdefault(session_id, {"memory": [], "active_part": part_id})
    headers = {"Content-Type": "application/json"}
    if LLM_PROVIDER != "ollama":
        headers["Authorization"] = f"Bearer {LLM_API_KEY}"

    messages = [{"role": "system", "content": CUSTOMER_SYSTEM_PROMPT + f"\nGeliefertes Kunden-Bauteil: {part_id}"}]
    messages.extend(session["memory"][-6:])
    messages.append({"role": "user", "content": msg})

    steps: List[Dict[str, Any]] = []
    tool_outputs: Dict[str, Any] = {}
    tools_used: List[str] = []
    escalated = False

    try:
        with httpx.Client(timeout=45.0) as client:
            for round_idx in range(1, 4):
                allow_tools = (round_idx < 3)
                payload: Dict[str, Any] = {"model": LLM_MODEL, "messages": messages}
                if allow_tools:
                    payload["tools"] = CUSTOMER_TOOLS_SCHEMA
                    payload["tool_choice"] = "auto"

                resp = client.post(f"{LLM_BASE_URL}/chat/completions", headers=headers, json=payload)
                if resp.status_code != 200:
                    return fallback_customer_agent(msg, part_id)

                choice = resp.json()["choices"][0]["message"]
                tool_calls = choice.get("tool_calls", []) if allow_tools else []
                if not tool_calls:
                    return {
                        "reply": choice.get("content", ""),
                        "tool_used": " → ".join(tools_used) if tools_used else "Kunden-Dialog",
                        "tool_output": tool_outputs,
                        "steps": steps,
                        "escalated_to_htw": escalated,
                        "active_part": part_id,
                    }

                messages.append(choice)
                for call in tool_calls:
                    fn_name = call["function"]["name"]
                    fn_args = json.loads(call["function"].get("arguments") or "{}")
                    pid = fn_args.get("part_id", part_id).upper()

                    if fn_name == "read_customer_dpp":
                        result = tool_read_customer_dpp(pid)
                    elif fn_name == "escalate_to_htw_agent":
                        escalated = True
                        result = tool_escalate_to_htw_agent(pid, fn_args.get("customer_question", msg))
                    else:
                        result = {"error": "Zugriff verweigert: Dieses Tool ist für Kunden gesperrt."}

                    step_num = len(steps) + 1
                    steps.append({"step": step_num, "tool": fn_name, "args": fn_args, "result": result})
                    tool_outputs[f"{step_num}_{fn_name}"] = result
                    tools_used.append(fn_name)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "name": fn_name,
                        "content": json.dumps(result, ensure_ascii=False),
                    })

        return fallback_customer_agent(msg, part_id)
    except Exception:
        return fallback_customer_agent(msg, part_id)


# ==============================================================================
# 7. FASTAPI WEB-ENDPUNKTE
# ==============================================================================

class ChatRequest(BaseModel):
    message: str
    part_id: str = "U-1042"
    session_id: str = "default"
    role: str = "htw"  # "customer" (Kunden-Portal) oder "htw" (HTW-Intern)


class ConfigRequest(BaseModel):
    provider: str
    api_key: str
    model_name: str


class ResetRequest(BaseModel):
    session_id: str


@app.get("/", response_class=HTMLResponse)
def serve_ui():
    """Liefert unsere Weboberfläche (HTW-Intern + Umschalter zum Kunden-Portal) aus."""
    return INDEX_HTML_PATH.read_text(encoding="utf-8")


@app.get("/customer", response_class=HTMLResponse)
def serve_customer_ui():
    """Direktlink ins Kunden-Portal (öffnet automatisch im Kunden-Modus)."""
    return INDEX_HTML_PATH.read_text(encoding="utf-8")


@app.get("/api/escalations")
def api_get_escalations():
    """Zeigt alle Weiterleitungen vom Kunden-Chatbot an den HTW-Chatbot."""
    return {"count": len(HTW_ESCALATIONS), "escalations": HTW_ESCALATIONS[-20:]}


@app.get("/api/settings")
def get_settings():
    return {
        "provider": LLM_PROVIDER,
        "model": LLM_MODEL,
        "has_api_key": bool(LLM_API_KEY),
        "db_online": check_mock_db_online(),
        "mcp_tools_count": len(AGENT_TOOLS_SCHEMA),
    }


@app.get("/api/mcp/tools")
def api_list_mcp_tools():
    """Zeigt alle 11 registrierten MCP-Tools inkl. Beschreibung (ideal für Swagger UI / Demo)."""
    return {
        "mcp_server_name": "HTW-AAS-SupplyChain-MCP",
        "tool_count": len(AGENT_TOOLS_SCHEMA),
        "tools": [
            {
                "name": t["function"]["name"],
                "description": t["function"]["description"],
                "parameters": t["function"]["parameters"],
            }
            for t in AGENT_TOOLS_SCHEMA
        ],
    }


@app.post("/api/settings")
def update_settings(config: ConfigRequest):
    global LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_PROVIDER
    LLM_PROVIDER = config.provider
    LLM_MODEL = config.model_name.strip()

    if config.provider == "groq":
        LLM_BASE_URL = "https://api.groq.com/openai/v1"
        LLM_MODEL = LLM_MODEL or "openai/gpt-oss-120b"
        LLM_API_KEY = config.api_key.strip()
    elif config.provider == "gemini":
        # Google AI Studio bietet einen offiziellen OpenAI-kompatiblen Endpunkt
        LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
        LLM_MODEL = LLM_MODEL or "gemini-2.5-flash"
        LLM_API_KEY = config.api_key.strip()
    elif config.provider == "openrouter":
        LLM_BASE_URL = "https://openrouter.ai/api/v1"
        LLM_MODEL = LLM_MODEL or "meta-llama/llama-3.3-70b-instruct:free"
        LLM_API_KEY = config.api_key.strip()
    elif config.provider == "openai":
        LLM_BASE_URL = "https://api.openai.com/v1"
        LLM_MODEL = LLM_MODEL or "gpt-4o-mini"
        LLM_API_KEY = config.api_key.strip()
    elif config.provider == "ollama":
        LLM_BASE_URL = "http://127.0.0.1:11434/v1"
        LLM_MODEL = LLM_MODEL or "qwen2.5:7b"
        LLM_API_KEY = "ollama"
    else:
        LLM_API_KEY = ""

    return {"status": "ok", "provider": LLM_PROVIDER, "model": LLM_MODEL}


@app.get("/api/dpp/{part_id}")
def api_get_dpp(part_id: str):
    try:
        return build_dpp_aas(part_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/aas/dmp/{charg}")
def api_get_dmp_aas(charg: str):
    return fetch_tud_dmp_aas(charg)


@app.get("/api/aas/environment/{part_id}")
def api_get_aas_environment(part_id: str):
    try:
        trace = fetch_erp_trace(part_id)
        dmp_env = fetch_tud_dmp_aas(trace["charg"])
        dpp_resp = build_dpp_aas(part_id)
        return {
            "assetAdministrationShells": dmp_env.get("assetAdministrationShells", []) + dpp_resp.get("assetAdministrationShells", []),
            "submodels": dmp_env.get("submodels", []) + dpp_resp.get("submodels", []),
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/reset")
def api_reset(req: ResetRequest):
    if req.session_id in SESSIONS:
        SESSIONS[req.session_id] = {"memory": [], "active_part": "U-1042"}
    return {"status": "ok"}


@app.post("/api/chat")
def api_chat(req: ChatRequest):
    session_key = f"{req.role}:{req.session_id}"
    session = SESSIONS.setdefault(session_key, {"memory": [], "active_part": req.part_id})
    msg_lower = req.message.lower()

    # Falls im Text eine Bauteilnummer (z. B. U-1044) steht, direkt darauf wechseln
    match = re.search(r"u-\d{4,5}", msg_lower)
    active_part = match.group(0).upper() if match else (req.part_id.upper() or session["active_part"])

    try:
        # Rolle "customer": strikt begrenzter Kunden-Chatbot (nur eigener DPP + Weiterleitung an HTW)
        if req.role == "customer":
            cust_reply = ask_customer_agent(msg_lower, active_part, session_key)
            session["active_part"] = cust_reply["active_part"]
            session["memory"].append({"role": "user", "content": msg_lower})
            session["memory"].append({"role": "assistant", "content": cust_reply["reply"]})
            return cust_reply

        # Rolle "htw": interner HTW-Chatbot mit allen 11 MCP-Tools (inkl. Read-Only SQL & BaSyx)
        llm_reply = ask_llm_agent(msg_lower, active_part, session_key)
        if llm_reply:
            if llm_reply.get("tool_used") != "error":
                session["active_part"] = llm_reply["active_part"]
                session["memory"].append({"role": "user", "content": msg_lower})
                session["memory"].append({"role": "assistant", "content": llm_reply["reply"]})
            return llm_reply

        fallback_reply = fallback_rule_agent(msg_lower, active_part)
        session["active_part"] = fallback_reply["active_part"]
        return fallback_reply
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)