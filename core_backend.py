import hashlib
import json
import re
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
import uvicorn
from aas_models import (
    build_kleber_dmp_aas,
    build_sensor_dpp_aas,
    build_combined_aas_environment,
    compute_sha256,
)

try:
    from mcp.server.fastmcp import FastMCP
    mcp_server = FastMCP("HTW-Core-SupplyChain-Agent")
except ImportError:
    mcp_server = None

MOCK_DB_BASE_URL = os.getenv("MOCK_DB_BASE_URL", "http://127.0.0.1:8001")

LLM_API_KEY = os.getenv("LLM_API_KEY", os.getenv("GROQ_API_KEY", ""))
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")

app = FastAPI(
    title="HTW Core Backend & MCP 2.x Agent",
    version="4.0.0" # Inkl. Multi-Tab Sessions & LocalStorage
)

# --- SESSION MANAGEMENT ---
# Ersetzt die globalen CHAT_MEMORY Variablen, um Tabs zu trennen
SESSIONS: Dict[str, Dict[str, Any]] = {}

SYSTEM_PROMPT = """Du bist der intelligente KI-Qualitäts- und Supply-Chain-Agent der HTW Dresden (Industrie 4.0 Demonstrator).
Du führst natürliche, freundliche und präzise Gespräche auf Deutsch.
- Wenn der Nutzer dich begrüßt, Smalltalk hält oder allgemeine Fragen stellt, antworte locker und natürlich (ohne Tool-Aufruf).
- Wenn der Nutzer Fragen zu Bauteilen (z. B. U-1042 Ofen-Grenzfall, U-1044 Schalen-/Leim-Fehler, U-1099 Honey-Part), Klebstoff-Chargen, Prozessfenstern oder Leim-/Schalen-Einflüssen (Anpressdruck, Klebespalt/Schichtdicke, Topfzeit/PotLife, offene Wartezeit, Oberflächenreinheit, Mischverhältnis, Luftfeuchte, Haltbarkeit/ExpiryDate, Ofentemperatur) stellt, nutze zwingend deine Tools.
- Unterscheide strikt zwischen echten Grenzwertverletzungen (z. B. U-1042: Ofentemperatur unter DMP-Minimum; U-1044: Topfzeit überschritten + zu geringer Anpressdruck beim Schalen-Leimen) und harmlosen Decoy-Abweichungen (z. B. Honey-Part U-1099: alle DMP- und Schalen-Grenzwerte eingehalten, nur +2 Min Vorwärmzeit -> kein Kleber-/Ofenfehler!).
- Gib niemals JSON-Blöcke aus, fasse Tool-Daten natürlich zusammen und hebe wichtige Werte **fett** hervor."""


# --- 1. FALLBACKS & DATEN-MOCKING ---
FALLBACK_TRACE = {
    "U-1042": {
        "part_id": "U-1042", "run_id": "RUN-2026-0088", "charg": "CH-2610-412",
        "htw_oven_min_limit": 160.0, "measured_min_temp": 161.2, "measured_max_temp": 174.5,
        "measured_avg_temp": 169.8, "hold_duration_min": 50, "violation_minutes": 8,
        "clamping_pressure_bar": 2.2, "adhesive_layer_thickness_mm": 0.24,
        "pot_life_elapsed_min": 18, "open_assembly_time_min": 6,
        "surface_cleanliness_ok": True, "mixing_ratio_deviation_pct": 1.1,
        "preheating_time_min": 15, "ambient_humidity_pct": 46.0,
        "anomaly_type": "UNDER_TEMP_DMP", "decoy_deviation_note": "none",
    },
    "U-1044": {
        "part_id": "U-1044", "run_id": "RUN-2026-0091", "charg": "CH-2610-412",
        "htw_oven_min_limit": 160.0, "measured_min_temp": 171.5, "measured_max_temp": 178.2,
        "measured_avg_temp": 175.0, "hold_duration_min": 50, "violation_minutes": 0,
        "clamping_pressure_bar": 1.1, "adhesive_layer_thickness_mm": 0.44,
        "pot_life_elapsed_min": 38, "open_assembly_time_min": 13,
        "surface_cleanliness_ok": True, "mixing_ratio_deviation_pct": 1.4,
        "preheating_time_min": 15, "ambient_humidity_pct": 48.0,
        "anomaly_type": "POT_LIFE_AND_CLAMPING_FAULT", "decoy_deviation_note": "none",
    },
    "U-1099": {
        "part_id": "U-1099", "run_id": "RUN-2026-0099", "charg": "CH-2610-412",
        "htw_oven_min_limit": 160.0, "measured_min_temp": 166.4, "measured_max_temp": 183.8,
        "measured_avg_temp": 175.1, "hold_duration_min": 48, "violation_minutes": 0,
        "clamping_pressure_bar": 2.1, "adhesive_layer_thickness_mm": 0.23,
        "pot_life_elapsed_min": 19, "open_assembly_time_min": 6,
        "surface_cleanliness_ok": True, "mixing_ratio_deviation_pct": 1.2,
        "preheating_time_min": 17, "ambient_humidity_pct": 52.0,
        "anomaly_type": "DECOY_HARMLESS_PREHEAT",
        "decoy_deviation_note": "Harmlose Decoy-Abweichung: Vorwaermzeit 17 Min statt 15 Min (+2 Min) und Luftfeuchte 52% (<55% Limit). Alle Ofen- und Schalen-Leim-Grenzwerte voll eingehalten.",
    },
}
FALLBACK_DMP_AAS = build_kleber_dmp_aas()


def check_mock_db_online() -> bool:
    try:
        with httpx.Client(timeout=1.2) as c: return c.get(f"{MOCK_DB_BASE_URL}/erp/stats/summary").status_code == 200
    except: return False

def fetch_erp_trace(part_id: str) -> Dict[str, Any]:
    part_id = part_id.upper().strip()
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get(f"{MOCK_DB_BASE_URL}/erp/trace/{part_id}")
            if resp.status_code == 200:
                d = resp.json()
                d["_source"] = "SQLite HTTP"
                return d
    except: pass
    if part_id in FALLBACK_TRACE:
        d = dict(FALLBACK_TRACE[part_id])
        d["_source"] = "Lokaler Fallback"
        return d
    raise KeyError(f"Bauteil {part_id} unbekannt.")

def fetch_tud_dmp_aas(charg: str) -> Dict[str, Any]:
    try:
        with httpx.Client(timeout=2.0) as c:
            r = c.get(f"{MOCK_DB_BASE_URL}/tud/aas/dmp/{charg.upper().strip()}")
            if r.status_code == 200: return r.json()
    except: pass
    return FALLBACK_DMP_AAS

def _extract_mlp_text(val: Any) -> Optional[str]:
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        for entry in val:
            if isinstance(entry, dict) and entry.get("language") == "de":
                return entry.get("text")
        if val and isinstance(val[0], dict):
            return val[0].get("text")
    return None

def _walk_submodel_elements(elements: list, ext: Dict[str, Any]) -> None:
    for el in elements:
        if not isinstance(el, dict):
            continue
        k = el.get("idShort")
        mtype = el.get("modelType")
        v = el.get("value")

        if mtype in ("SubmodelElementCollection", "SubmodelElementList") and isinstance(v, list):
            _walk_submodel_elements(v, ext)
            continue
        if mtype == "Entity" and isinstance(el.get("statements"), list):
            _walk_submodel_elements(el["statements"], ext)
            continue
        if mtype == "Range" and k == "CuringTemperatureRange_C":
            if el.get("min") is not None: ext["min_temp"] = float(el["min"])
            if el.get("max") is not None: ext["max_temp"] = float(el["max"])
            continue

        if k == "ManufacturerName":
            txt = _extract_mlp_text(v)
            if txt: ext["manufacturer"] = txt
        elif k in ("ProductName", "ManufacturerProductDesignation"):
            txt = _extract_mlp_text(v)
            if txt: ext["product_name"] = txt
        elif k in ("MATNR", "OrderCodeOfManufacturer", "SAP_MATNR"):
            if v is not None: ext["matnr"] = str(v)
        elif k in ("CHARG", "BatchNumber", "SupplierLotId"):
            if v is not None: ext["charg"] = str(v)
        elif k == "MinCuringTemp_C" and v is not None:
            ext["min_temp"] = float(v)
        elif k == "MaxCuringTemp_C" and v is not None:
            ext["max_temp"] = float(v)
        elif k == "MinHoldTime_Min" and v is not None:
            ext["min_hold_min"] = int(float(v))
        elif k == "ExpiryDate" and v is not None:
            ext["expiry_date"] = str(v)
        elif k == "OpenedShelfLife_Hours" and v is not None:
            ext["opened_shelf_life_hours"] = int(float(v))
        elif k == "ActivationTime_Min" and v is not None:
            ext["activation_time_min"] = int(float(v))
        elif k == "PreheatingTemp_C" and v is not None:
            ext["preheating_temp_c"] = float(v)
        elif k == "UVCuringRequired" and v is not None:
            ext["uv_curing_required"] = str(v).lower() == "true"
        elif k == "UVExposureTime_s" and v is not None:
            ext["uv_exposure_time_s"] = int(float(v))
        elif k == "MaxRelativeHumidity_Pct" and v is not None:
            ext["max_humidity_pct"] = float(v)
        elif k == "PotLife_Min" and v is not None:
            ext["pot_life_min"] = int(float(v))
        elif k == "MixingTolerance_Pct" and v is not None:
            ext["mixing_tolerance_pct"] = float(v)
        elif k == "MinClampingPressure_bar" and v is not None:
            ext["min_clamping_pressure_bar"] = float(v)
        elif k == "MaxClampingPressure_bar" and v is not None:
            ext["max_clamping_pressure_bar"] = float(v)
        elif k == "MinLayerThickness_mm" and v is not None:
            ext["min_layer_thickness_mm"] = float(v)
        elif k == "MaxLayerThickness_mm" and v is not None:
            ext["max_layer_thickness_mm"] = float(v)
        elif k == "OpenAssemblyTimeMax_Min" and v is not None:
            ext["open_assembly_time_max_min"] = int(float(v))
        elif k == "RequiredSurfaceTreatment" and v is not None:
            ext["required_surface_treatment"] = str(v)

def parse_dmp_submodels(dmp_aas: Dict[str, Any]) -> Dict[str, Any]:
    ext = {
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
        "uv_exposure_time_s": 0,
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
    for sm in dmp_aas.get("submodels", []):
        _walk_submodel_elements(sm.get("submodelElements", []), ext)
    ext["sha256_hash"] = compute_sha256(dmp_aas)
    return ext

def evaluate_part_violations(trace: Dict[str, Any], dmp: Dict[str, Any]) -> list:
    violations = []
    if trace["measured_min_temp"] < dmp["min_temp"]:
        violations.append(f"Ofentemperatur zu niedrig ({trace['measured_min_temp']} °C < {dmp['min_temp']} °C)")
    if trace["measured_max_temp"] > dmp["max_temp"]:
        violations.append(f"Ofentemperatur zu hoch ({trace['measured_max_temp']} °C > {dmp['max_temp']} °C)")
    p = trace.get("clamping_pressure_bar", 2.2)
    if p < dmp["min_clamping_pressure_bar"] or p > dmp["max_clamping_pressure_bar"]:
        violations.append(f"Schalen-Anpressdruck ausserhalb Fenster ({p} bar, Soll {dmp['min_clamping_pressure_bar']}-{dmp['max_clamping_pressure_bar']} bar)")
    th = trace.get("adhesive_layer_thickness_mm", 0.24)
    if th < dmp["min_layer_thickness_mm"] or th > dmp["max_layer_thickness_mm"]:
        violations.append(f"Klebespalt/Schichtdicke ausserhalb Fenster ({th} mm, Soll {dmp['min_layer_thickness_mm']}-{dmp['max_layer_thickness_mm']} mm)")
    pl = trace.get("pot_life_elapsed_min", 18)
    if pl > dmp["pot_life_min"]:
        violations.append(f"Leim-Topfzeit ueberschritten ({pl} Min > {dmp['pot_life_min']} Min)")
    oa = trace.get("open_assembly_time_min", 6)
    if oa > dmp["open_assembly_time_max_min"]:
        violations.append(f"Offene Wartezeit beim Schalenfuegen ueberschritten ({oa} Min > {dmp['open_assembly_time_max_min']} Min)")
    if not trace.get("surface_cleanliness_ok", True):
        violations.append(f"Schalenoberflaeche nicht sauber ({dmp['required_surface_treatment']} fehlgeschlagen)")
    mx = abs(trace.get("mixing_ratio_deviation_pct", 1.1))
    if mx > dmp["mixing_tolerance_pct"]:
        violations.append(f"Mischverhaeltnis Harz:Haerter abgewichen ({mx} % > {dmp['mixing_tolerance_pct']} %)")
    hum = trace.get("ambient_humidity_pct", 46.0)
    if hum > dmp["max_humidity_pct"]:
        violations.append(f"Luftfeuchte beim Leimen zu hoch ({hum} % > {dmp['max_humidity_pct']} %)")
    return violations

def build_dpp_aas(part_id: str) -> Dict[str, Any]:
    trace = fetch_erp_trace(part_id)
    dmp_aas = fetch_tud_dmp_aas(trace["charg"])
    dmp = parse_dmp_submodels(dmp_aas)
    violations = evaluate_part_violations(trace, dmp)
    ok = len(violations) == 0
    dpp_env = build_sensor_dpp_aas(
        part_id=trace["part_id"],
        charg=trace["charg"],
        matnr=dmp["matnr"],
        run_id=trace.get("run_id", "RUN-2026-0088"),
        measured_min_temp=trace["measured_min_temp"],
        measured_max_temp=trace["measured_max_temp"],
        measured_avg_temp=trace.get("measured_avg_temp", round((trace["measured_min_temp"] + trace["measured_max_temp"]) / 2.0, 1)),
        hold_duration_min=trace.get("hold_duration_min", 50),
        violation_minutes=trace.get("violation_minutes", 0 if trace["measured_min_temp"] >= dmp["min_temp"] else 8),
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
            "dmpCompliant": ok,
            "violations": violations,
        },
        "assetAdministrationShells": dpp_env["assetAdministrationShells"],
        "submodels": dpp_env["submodels"],
    }


# --- 2. MCP-TOOLS (inkl. echter FastMCP-Registrierung) ---
def tool_get_fleet_summary() -> Dict[str, Any]:
    with httpx.Client(timeout=4.0) as c: return c.get(f"{MOCK_DB_BASE_URL}/erp/stats/summary").json()

def tool_filter_anomalies(anomaly_type: str = "POT_LIFE_EXCEEDED", limit: int = 5) -> Dict[str, Any]:
    with httpx.Client(timeout=4.0) as c: return c.get(f"{MOCK_DB_BASE_URL}/erp/runs/filter", params={"anomaly_type": anomaly_type, "limit": limit}).json()

def tool_get_process_window(charg: str = "CH-2610-412") -> Dict[str, Any]:
    d = parse_dmp_submodels(fetch_tud_dmp_aas(charg))
    return {
        "tool": "get_process_window",
        "charg": d["charg"],
        "product_name": d["product_name"],
        "curing_temp_window_c": f"{d['min_temp']} - {d['max_temp']}",
        "min_hold_time_min": d["min_hold_min"],
        "expiry_date": d["expiry_date"],
        "opened_shelf_life_hours": d["opened_shelf_life_hours"],
        "activation_time_min": d["activation_time_min"],
        "preheating_temp_c": d["preheating_temp_c"],
        "uv_curing_required": d["uv_curing_required"],
        "max_humidity_pct": d["max_humidity_pct"],
        "pot_life_min": d["pot_life_min"],
        "mixing_tolerance_pct": d["mixing_tolerance_pct"],
        "clamping_pressure_window_bar": f"{d['min_clamping_pressure_bar']} - {d['max_clamping_pressure_bar']}",
        "layer_thickness_window_mm": f"{d['min_layer_thickness_mm']} - {d['max_layer_thickness_mm']}",
        "open_assembly_time_max_min": d["open_assembly_time_max_min"],
        "required_surface_treatment": d["required_surface_treatment"],
    }

def tool_get_dpp(part_id: str) -> Dict[str, Any]:
    return build_dpp_aas(part_id)

def tool_compare_to_window(part_id: str) -> Dict[str, Any]:
    t = fetch_erp_trace(part_id)
    d = parse_dmp_submodels(fetch_tud_dmp_aas(t["charg"]))
    violations = evaluate_part_violations(t, d)
    return {
        "tool": "compare_to_window",
        "part_id": t["part_id"],
        "charg": t["charg"],
        "anomaly_type": t.get("anomaly_type"),
        "min_temp": t["measured_min_temp"],
        "max_temp": t["measured_max_temp"],
        "dmp_min": d["min_temp"],
        "dmp_max": d["max_temp"],
        "clamping_pressure_bar": t.get("clamping_pressure_bar", 2.2),
        "adhesive_layer_thickness_mm": t.get("adhesive_layer_thickness_mm", 0.24),
        "pot_life_elapsed_min": t.get("pot_life_elapsed_min", 18),
        "open_assembly_time_min": t.get("open_assembly_time_min", 6),
        "surface_cleanliness_ok": t.get("surface_cleanliness_ok", True),
        "mixing_ratio_deviation_pct": t.get("mixing_ratio_deviation_pct", 1.1),
        "preheating_time_min": t.get("preheating_time_min", 15),
        "ambient_humidity_pct": t.get("ambient_humidity_pct", 46.0),
        "decoy_deviation_note": t.get("decoy_deviation_note", "none"),
        "violations": violations,
        "passed": len(violations) == 0,
    }

def tool_analyze_bonding_influences(part_id: str) -> Dict[str, Any]:
    """Detaillierte Analyse aller Einfluesse beim Leimen der Gehaeuseschalen und dem Leim gegen DMP-Sollwerte."""
    t = fetch_erp_trace(part_id)
    d = parse_dmp_submodels(fetch_tud_dmp_aas(t["charg"]))
    violations = evaluate_part_violations(t, d)
    return {
        "tool": "analyze_bonding_influences",
        "part_id": t["part_id"],
        "charg": t["charg"],
        "bonding_checks": {
            "clamping_pressure_bar": {"measured": t.get("clamping_pressure_bar", 2.2), "allowed": f"{d['min_clamping_pressure_bar']}-{d['max_clamping_pressure_bar']} bar"},
            "adhesive_layer_thickness_mm": {"measured": t.get("adhesive_layer_thickness_mm", 0.24), "allowed": f"{d['min_layer_thickness_mm']}-{d['max_layer_thickness_mm']} mm"},
            "pot_life_elapsed_min": {"measured": t.get("pot_life_elapsed_min", 18), "max_allowed": f"{d['pot_life_min']} min"},
            "open_assembly_time_min": {"measured": t.get("open_assembly_time_min", 6), "max_allowed": f"{d['open_assembly_time_max_min']} min"},
            "surface_cleanliness_ok": {"measured": t.get("surface_cleanliness_ok", True), "required": d["required_surface_treatment"]},
            "mixing_ratio_deviation_pct": {"measured": t.get("mixing_ratio_deviation_pct", 1.1), "max_allowed": f"{d['mixing_tolerance_pct']} %"},
            "ambient_humidity_pct": {"measured": t.get("ambient_humidity_pct", 46.0), "max_allowed": f"{d['max_humidity_pct']} %"},
            "curing_temp_c": {"measured": f"{t['measured_min_temp']}-{t['measured_max_temp']} °C", "allowed": f"{d['min_temp']}-{d['max_temp']} °C"},
        },
        "violations": violations,
        "decoy_deviation_note": t.get("decoy_deviation_note", "none"),
        "passed": len(violations) == 0,
    }

def tool_trace_backward(part_id: str) -> Dict[str, Any]:
    t = fetch_erp_trace(part_id)
    d = parse_dmp_submodels(fetch_tud_dmp_aas(t["charg"]))
    return {"tool": "trace_backward", "part_id": t["part_id"], "charg": t["charg"], "matnr": d["matnr"], "supplier": d["manufacturer"], "expiry_date": d["expiry_date"], "hash": d["sha256_hash"][:16]}

def tool_trace_forward(charg: str = "CH-2610-412") -> Dict[str, Any]:
    """Vorwaerts-Rueckverfolgung: findet alle weiteren Bauteile und Fehlerfaelle aus derselben Klebstoff-Charge."""
    charg_up = charg.upper().strip()
    try:
        with httpx.Client(timeout=4.0) as c:
            r = c.get(f"{MOCK_DB_BASE_URL}/erp/batch/{charg_up}/parts")
            if r.status_code == 200:
                res = r.json()
                res["tool"] = "trace_forward"
                return res
    except Exception:
        pass
    # Fallback auf lokale Demo-Daten derselben Charge
    matching = [v for v in FALLBACK_TRACE.values() if v["charg"].upper() == charg_up]
    breakdown: Dict[str, int] = {}
    affected = []
    for m in matching:
        at = m["anomaly_type"]
        breakdown[at] = breakdown.get(at, 0) + 1
        if at != "OK":
            affected.append({
                "part_id": m["part_id"],
                "run_id": m["run_id"],
                "anomaly_type": at,
                "measured_min_temp": m["measured_min_temp"],
                "clamping_pressure_bar": m.get("clamping_pressure_bar"),
                "pot_life_elapsed_min": m.get("pot_life_elapsed_min"),
            })
    return {
        "tool": "trace_forward",
        "charg": charg_up,
        "total_parts_in_batch": len(matching),
        "ok_count": sum(1 for m in matching if m["anomaly_type"] == "OK"),
        "faulty_or_noteworthy_count": len(affected),
        "anomaly_breakdown": breakdown,
        "affected_parts": affected,
    }


if mcp_server is not None:
    @mcp_server.tool(name="get_dpp", description="Liefert den IDTA-konformen Sensor-DPP inkl. BoM-Zuordnung fuer ein Bauteil.")
    def mcp_get_dpp(part_id: str) -> Dict[str, Any]:
        return tool_get_dpp(part_id)

    @mcp_server.tool(name="get_process_window", description="Liest alle DMP-Vorgaben (Ofen, Leim-Topfzeit, Anpressdruck, Klebespalt, Oberflaechenreinheit, Haltbarkeit) fuer eine Klebstoff-Charge.")
    def mcp_get_process_window(charg: str = "CH-2610-412") -> Dict[str, Any]:
        return tool_get_process_window(charg)

    @mcp_server.tool(name="compare_to_window", description="Prueft ein Bauteil gegen alle DMP- und Schalen-Leim-Grenzwerte (inkl. Decoy-Erkennung).")
    def mcp_compare_to_window(part_id: str) -> Dict[str, Any]:
        return tool_compare_to_window(part_id)

    @mcp_server.tool(name="analyze_bonding_influences", description="Analysiert gezielt alle Einfluesse beim Leimen der Schalen und dem Leim (Anpressdruck, Klebespalt, Topfzeit, offene Zeit, Mischverhaeltnis, Oberflaechenreinheit).")
    def mcp_analyze_bonding_influences(part_id: str) -> Dict[str, Any]:
        return tool_analyze_bonding_influences(part_id)

    @mcp_server.tool(name="trace_backward", description="Verfolgt die Herkunft eines Bauteils (Charge, MATNR, Lieferant, Haltbarkeit, DMP-Hash).")
    def mcp_trace_backward(part_id: str) -> Dict[str, Any]:
        return tool_trace_backward(part_id)

    @mcp_server.tool(name="trace_forward", description="Vorwaerts-Tracing: Findet alle anderen betroffenen Bauteile und Fehlerfaelle aus derselben Klebstoff-Charge.")
    def mcp_trace_forward(charg: str = "CH-2610-412") -> Dict[str, Any]:
        return tool_trace_forward(charg)

    @mcp_server.tool(name="get_fleet_summary", description="Aggregierte DB-Statistik ueber alle 5.000 Bauteile inkl. Aufschluesselung nach Leim- & Ofen-Anomalien.")
    def mcp_get_fleet_summary() -> Dict[str, Any]:
        return tool_get_fleet_summary()

    @mcp_server.tool(name="filter_anomalies", description="Filtert Bauteile nach Anomalietyp (Ofen- und Schalen-Leim-Fehler).")
    def mcp_filter_anomalies(anomaly_type: str = "POT_LIFE_EXCEEDED", limit: int = 5) -> Dict[str, Any]:
        return tool_filter_anomalies(anomaly_type, limit)


# --- 3. KI-AGENT ROUTING ---
AGENT_TOOLS_SCHEMA = [
    {"type": "function", "function": {"name": "compare_to_window", "description": "Prüft ein Bauteil gegen alle DMP- und Schalen-Leim-Grenzwerte (Ofentemperatur, Anpressdruck, Klebespalt, Topfzeit, Mischverhältnis, Oberflächenreinheit, Decoy-Check).", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "analyze_bonding_influences", "description": "Detaillierte Prüfung aller Einflüsse beim Leimen der Gehäuseschalen und dem Leim (Anpressdruck, Klebespalt, Topfzeit, offene Wartezeit, Oberflächenreinheit, Mischverhältnis, Luftfeuchte).", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "get_process_window", "description": "Liest alle DMP-Vorgaben einer Klebstoff-Charge (Ofenfenster, Haltbarkeit, Topfzeit, Anpressdruck, Klebespalt, Oberflächenbehandlung).", "parameters": {"type": "object", "properties": {"charg": {"type": "string"}}, "required": ["charg"]}}},
    {"type": "function", "function": {"name": "get_dpp", "description": "Lädt den vollständigen IDTA-konformen Sensor-DPP inkl. BoM-Zuordnung (HierarchicalStructures).", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "trace_backward", "description": "Verfolgt Herkunft eines Bauteils (Charge, Lieferant, MATNR, Haltbarkeit, DMP-Hash).", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "trace_forward", "description": "Vorwärts-Tracing für eine Klebstoff-Charge: Findet alle weiteren Bauteile und Fehlerfälle aus derselben Charge (z. B. ob es noch weitere Probleme in CH-2610-412 gibt).", "parameters": {"type": "object", "properties": {"charg": {"type": "string"}}, "required": ["charg"]}}},
    {"type": "function", "function": {"name": "get_fleet_summary", "description": "Aggregierte DB-Statistik über alle 5.000 Bauteile inkl. Verteilung der Leim- und Ofen-Fehler.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "filter_anomalies", "description": "Filtert Bauteile nach Anomalietyp (Ofen- oder Schalen-Leim-Fehler).", "parameters": {"type": "object", "properties": {"anomaly_type": {"type": "string", "enum": ["UNDER_TEMP_DMP", "OVER_TEMP_DMP", "LOW_CLAMPING_PRESSURE", "POT_LIFE_EXCEEDED", "SURFACE_CONTAMINATION", "MIXING_RATIO_ERROR", "POT_LIFE_AND_CLAMPING_FAULT", "DECOY_HARMLESS_PREHEAT"]}}, "required": ["anomaly_type"]}}}
]

def execute_mcp_tool(name: str, args: dict, default_part: str):
    pid = args.get("part_id", default_part).upper()
    if name == "compare_to_window": return tool_compare_to_window(pid)
    elif name == "analyze_bonding_influences": return tool_analyze_bonding_influences(pid)
    elif name == "get_process_window": return tool_get_process_window(args.get("charg", "CH-2610-412"))
    elif name == "get_dpp": return tool_get_dpp(pid)
    elif name == "trace_backward": return tool_trace_backward(pid)
    elif name == "trace_forward": return tool_trace_forward(args.get("charg", "CH-2610-412"))
    elif name == "get_fleet_summary": return tool_get_fleet_summary()
    elif name == "filter_anomalies": return tool_filter_anomalies(args.get("anomaly_type", "POT_LIFE_EXCEEDED"))
    return {"error": "Tool unknown"}


def try_llm_agent(msg: str, part_id: str, session_id: str) -> Optional[Dict[str, Any]]:
    if not LLM_API_KEY and LLM_PROVIDER != "ollama":
        return None
    
    session = SESSIONS.setdefault(session_id, {"memory": [], "active_part": part_id})
    headers = {"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"}
    if LLM_PROVIDER == "ollama": headers = {"Content-Type": "application/json"}
    
    messages = [{"role": "system", "content": SYSTEM_PROMPT + f"\nFokus-Bauteil: {part_id}"}]
    messages.extend(session["memory"][-6:])
    messages.append({"role": "user", "content": msg})

    try:
        with httpx.Client(timeout=30.0) as client:
            r1 = client.post(f"{LLM_BASE_URL}/chat/completions", headers=headers, json={"model": LLM_MODEL, "messages": messages, "tools": AGENT_TOOLS_SCHEMA, "tool_choice": "auto"})
            
            if r1.status_code != 200:
                try: error_details = r1.json().get("error", {}).get("message", r1.text)
                except Exception: error_details = r1.text
                return {"reply": f"⚠️ **API-Fehler ({LLM_PROVIDER.upper()}):** Code {r1.status_code}\n`{error_details}`", "tool_used": "error", "tool_output": {}, "active_part": part_id}

            choice = r1.json()["choices"][0]["message"]
            tcalls = choice.get("tool_calls", [])
            
            if not tcalls:
                return {"reply": choice.get("content", ""), "tool_used": f"Direkter LLM Dialog", "tool_output": {}, "active_part": part_id}

            messages.append(choice)
            outputs, tools_run = {}, []
            new_part = part_id
            for tc in tcalls:
                fn = tc["function"]["name"]
                args = json.loads(tc["function"].get("arguments") or "{}")
                if "part_id" in args: new_part = args["part_id"].upper()
                res = execute_mcp_tool(fn, args, new_part)
                outputs[fn] = res
                tools_run.append(fn)
                messages.append({"role": "tool", "tool_call_id": tc["id"], "name": fn, "content": json.dumps(res)})
                if fn == "filter_anomalies" and res.get("results"): new_part = res["results"][0]["part_id"]

            r2 = client.post(f"{LLM_BASE_URL}/chat/completions", headers=headers, json={"model": LLM_MODEL, "messages": messages, "tools": None})
            
            if r2.status_code != 200:
                return {"reply": f"⚠️ **API-Fehler nach Tool-Ausführung:** Code {r2.status_code}", "tool_used": "error", "tool_output": outputs, "active_part": new_part}

            return {"reply": r2.json()["choices"][0]["message"].get("content", ""), "tool_used": " + ".join(tools_run), "tool_output": outputs, "active_part": new_part}
            
    except httpx.TimeoutException:
        return {"reply": f"⚠️ **Netzwerk-Timeout:** Groq hat zu lange gebraucht.", "tool_used": "error", "tool_output": {}, "active_part": part_id}
    except Exception as e:
        return {"reply": f"⚠️ **Netzwerk-Fehler:** {str(e)}", "tool_used": "error", "tool_output": {}, "active_part": part_id}


def smart_conversational_agent(msg: str, part_id: str) -> Dict[str, Any]:
    wants_forward = any(k in msg for k in ["weitere", "noch", "andere", "charge", "betroffen", "forward", "selbe", "gleiche", "problem"])
    wants_bonding = any(k in msg for k in ["leim", "schale", "anpress", "topfzeit", "spalt", "misch", "reinheit", "einfluss", "einflüsse"])
    wants_dmp = any(k in msg for k in ["dmp", "prozessfenster", "vorgabe", "haltbarkeit", "expiry"])
    wants_stats = "statistik" in msg or "tausende" in msg or "5.000" in msg
    wants_over = "über" in msg or "heiß" in msg or "max" in msg
    wants_rma = any(k in msg for k in ["warum", "fehler", "prüfe", "pruefe", "u-", "honey"])
    active = part_id

    if wants_stats:
        res = tool_get_fleet_summary()
        return {"reply": f"📊 **DB-Statistik:** **{res['total_parts_in_db']}** Bauteile in der Datenbank. Aufschlüsselung: `{res.get('anomaly_breakdown', {})}`.", "tool_used": "get_fleet_summary", "tool_output": res, "active_part": active}
    elif wants_forward and not any(k in msg for k in ["u-1042", "u-1044", "u-1099"]) or "derselben charge" in msg or "weitere" in msg:
        t = fetch_erp_trace(active)
        charg = t["charg"]
        res = tool_trace_forward(charg)
        parts_list = ", ".join([f"**{p['part_id']}** (`{p['anomaly_type']}`)" for p in res.get("affected_parts", [])[:6]])
        return {
            "reply": (
                f"🔎 **Vorwärts-Tracing für Charge `{charg}`:** "
                f"Insgesamt **{res['total_parts_in_batch']}** Bauteile in dieser Charge gefunden "
                f"(**{res['faulty_or_noteworthy_count']}** auffällig/fehlerhaft, **{res['ok_count']}** OK).\n"
                f"Betroffene Bauteile: {parts_list or 'keine weiteren'}.\n"
                f"*(Hinweis: Aktuell läuft der lokale Fallback-Agent — für freie KI-Analysen bitte Groq API-Key setzen.)*"
            ),
            "tool_used": "trace_forward",
            "tool_output": res,
            "active_part": active,
        }
    elif wants_bonding:
        res = tool_analyze_bonding_influences(active)
        if res["passed"]:
            note = f" Hinweis: {res['decoy_deviation_note']}" if res.get("decoy_deviation_note") != "none" else ""
            reply = f"✅ **Schalen-Leim-Analyse `{active}` (Charge `{res['charg']}`):** Alle Ofen- und Leim-Grenzwerte eingehalten!{note}"
        else:
            v_str = "; ".join(res["violations"])
            reply = f"❌ **Schalen-Leim-Analyse `{active}` (Charge `{res['charg']}`):** Verletzungen gefunden: **{v_str}**."
        return {"reply": reply, "tool_used": "analyze_bonding_influences", "tool_output": res, "active_part": active}
    elif wants_dmp:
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
            "active_part": active,
        }
    elif wants_over:
        res = tool_filter_anomalies("OVER_TEMP_DMP")
        if res.get("results"): active = res["results"][0]["part_id"]
        return {"reply": f"🔥 **Top Überschreitungen:** Bauteil `{active}` geladen.", "tool_used": "filter_anomalies", "tool_output": res, "active_part": active}
    elif wants_rma:
        res = tool_compare_to_window(active)
        if res["passed"]:
            note = f" ({res['decoy_deviation_note']})" if res.get("decoy_deviation_note") != "none" else ""
            reply = f"✅ **Prüfung `{active}` (Charge `{res['charg']}`):** Alle DMP- & Leim-Grenzwerte eingehalten!{note}"
        else:
            v_str = "; ".join(res.get("violations", []))
            reply = f"❌ **Prüfung `{active}` (Charge `{res['charg']}`):** Fehler erkannt — **{v_str}**."
        return {"reply": reply, "tool_used": "compare_to_window", "tool_output": res, "active_part": active}
    else:
        return {
            "reply": f"Ich prüfe aktuell **`{active}`**. Frag mich z. B. nach **weiteren Problemen in derselben Charge**, den **Schalen-Leim-Einflüssen** oder **DMP-Vorgaben** *(für volle KI-Antworten Groq API-Key unter ⚙️ KI konfigurieren eintragen)*.",
            "tool_used": "none",
            "tool_output": {},
            "active_part": active,
        }


# --- 4. FASTAPI ENDPUNKTE ---

class ChatRequest(BaseModel):
    message: str
    part_id: str = "U-1042"
    session_id: str = "default"

class ConfigRequest(BaseModel):
    provider: str
    api_key: str
    model_name: str

class ResetRequest(BaseModel):
    session_id: str

@app.post("/api/settings")
def update_settings(config: ConfigRequest):
    global LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_PROVIDER
    LLM_PROVIDER = config.provider
    LLM_MODEL = config.model_name.strip()
    
    if config.provider == "groq":
        LLM_BASE_URL = "https://api.groq.com/openai/v1"
        LLM_API_KEY = config.api_key.strip()
    elif config.provider == "openai":
        LLM_BASE_URL = "https://api.openai.com/v1"
        LLM_API_KEY = config.api_key.strip()
    elif config.provider == "ollama":
        LLM_BASE_URL = "http://127.0.0.1:11434/v1"
        if not LLM_MODEL: LLM_MODEL = "llama3.1"
        LLM_API_KEY = "ollama"
    else:
        LLM_API_KEY = ""
    return {"status": "ok", "provider": LLM_PROVIDER, "model": LLM_MODEL}

@app.get("/api/settings")
def get_settings():
    return {"provider": LLM_PROVIDER, "model": LLM_MODEL, "has_api_key": bool(LLM_API_KEY), "db_online": check_mock_db_online()}

@app.get("/api/dpp/{part_id}")
def api_get_dpp(part_id: str):
    try: return build_dpp_aas(part_id)
    except KeyError as e: raise HTTPException(status_code=404, detail=str(e))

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
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.post("/api/reset")
def api_reset(req: ResetRequest):
    if req.session_id in SESSIONS:
        SESSIONS[req.session_id] = {"memory": [], "active_part": "U-1042"}
    return {"status": "ok"}

@app.post("/api/chat")
def api_chat(req: ChatRequest):
    session = SESSIONS.setdefault(req.session_id, {"memory": [], "active_part": req.part_id})
    msg = req.message.lower()
    pm = re.search(r"u-\d{4,5}", msg)
    pid = pm.group(0).upper() if pm else (req.part_id.upper() or session["active_part"])

    try:
        llm_res = try_llm_agent(msg, pid, req.session_id)
        if llm_res:
            if llm_res.get("tool_used") != "error":
                session["active_part"] = llm_res["active_part"]
                session["memory"].extend([{"role": "user", "content": msg}, {"role": "assistant", "content": llm_res["reply"]}])
            return llm_res

        conv_res = smart_conversational_agent(msg, pid)
        session["active_part"] = conv_res["active_part"]
        return conv_res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/", response_class=HTMLResponse)
def serve_ui():
    return r"""
<!DOCTYPE html>
<html lang="de">
<head>
    <meta charset="UTF-8">
    <title>HTW Core & MCP 2.x Agent</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
    <style>
        :root {
            --bg-main: #0f172a; --bg-panel: #1e293b; --bg-terminal: #020617;
            --accent: #3b82f6; --accent-hover: #2563eb;
            --text-primary: #f8fafc; --text-muted: #94a3b8;
            --border: rgba(255,255,255,0.08); --left-w: 45%;
        }
        body { font-family: 'Inter', sans-serif; margin: 0; background: var(--bg-main); color: var(--text-primary); display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
        
        .topbar { height: 60px; background: rgba(15, 23, 42, 0.75); backdrop-filter: blur(16px); border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between; padding: 0 24px; z-index: 10; }
        .brand { font-weight: 600; font-size: 16px; display: flex; align-items: center; gap: 12px; letter-spacing: -0.3px; }
        .brand span { color: var(--text-muted); font-weight: 400; font-size: 14px; margin-left: 8px; border-left: 1px solid var(--border); padding-left: 12px;}
        
        .btn-config { background: rgba(59, 130, 246, 0.1); border: 1px solid rgba(59, 130, 246, 0.3); color: #60a5fa; padding: 8px 16px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 500; transition: all 0.2s ease; display: flex; align-items: center; gap: 8px; }
        .btn-config:hover { background: rgba(59, 130, 246, 0.2); transform: translateY(-1px); }

        .workspace { flex: 1; display: flex; position: relative; overflow: hidden; }
        .left-pane { width: var(--left-w); display: flex; flex-direction: column; background: var(--bg-main); z-index: 2; }
        .right-pane { flex: 1; display: flex; flex-direction: column; background: var(--bg-terminal); position: relative; }
        
        .resizer { width: 6px; background: transparent; cursor: col-resize; z-index: 5; position: relative; transition: background 0.2s; }
        .resizer:hover, .resizer.dragging { background: var(--accent); }
        .resizer::after { content: ''; position: absolute; left: 2px; top: 50%; transform: translateY(-50%); height: 30px; width: 2px; background: rgba(255,255,255,0.2); border-radius: 2px; }

        /* --- NEU: TAB BAR --- */
        .tab-bar { display: flex; gap: 4px; padding: 12px 16px 0 16px; background: rgba(15, 23, 42, 0.95); border-bottom: 1px solid var(--border); overflow-x: auto; align-items: flex-end; }
        .tab { padding: 8px 14px; background: rgba(255,255,255,0.03); border: 1px solid transparent; border-radius: 8px 8px 0 0; cursor: pointer; font-size: 13px; color: var(--text-muted); display: flex; align-items: center; gap: 8px; transition: 0.2s; }
        .tab:hover { background: rgba(255,255,255,0.06); }
        .tab.active { background: var(--bg-main); border: 1px solid var(--border); border-bottom: 1px solid var(--bg-main); color: var(--accent); font-weight: 500; position: relative; top: 1px; }
        .close-tab { font-size: 16px; line-height: 1; opacity: 0.5; padding-left: 4px; }
        .close-tab:hover { opacity: 1; color: #ef4444; }
        
        .btn-icon { background: transparent; border: 1px solid var(--border); color: var(--text-muted); padding: 4px 10px; border-radius: 6px; cursor: pointer; font-size: 14px; margin-bottom: 6px; margin-left: 4px; transition: 0.2s; }
        .btn-icon:hover { background: rgba(255,255,255,0.1); color: #fff; }
        .btn-icon.danger { background: rgba(239, 68, 68, 0.1); color: #ef4444; border-color: rgba(239, 68, 68, 0.3); font-size: 12px; font-weight: 600;}
        .btn-icon.danger:hover { background: rgba(239, 68, 68, 0.2); }

        #chat { flex: 1; padding: 24px; overflow-y: auto; display: flex; flex-direction: column; gap: 16px; scroll-behavior: smooth; }
        .msg-wrapper { display: flex; gap: 12px; max-width: 85%; }
        .msg-wrapper.user { align-self: flex-end; flex-direction: row-reverse; }
        .msg-wrapper.bot { align-self: flex-start; }
        .avatar { width: 32px; height: 32px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 16px; flex-shrink: 0; }
        .avatar.user-av { background: linear-gradient(135deg, #3b82f6, #2563eb); box-shadow: 0 4px 12px rgba(59, 130, 246, 0.3); }
        .avatar.bot-av { background: #1e293b; border: 1px solid rgba(255,255,255,0.1); }
        .msg { padding: 14px 18px; border-radius: 12px; font-size: 14px; line-height: 1.5; box-shadow: 0 4px 6px rgba(0,0,0,0.1); }
        .msg.user { background: var(--accent); color: #fff; border-top-right-radius: 4px; }
        .msg.bot { background: var(--bg-panel); border: 1px solid var(--border); color: #e2e8f0; border-top-left-radius: 4px; }
        
        details.drawer { margin-top: 12px; background: rgba(0,0,0,0.2); border: 1px solid rgba(255,255,255,0.05); border-radius: 8px; overflow: hidden; }
        details.drawer summary { padding: 8px 12px; font-family: 'JetBrains Mono', monospace; font-size: 12px; color: #60a5fa; cursor: pointer; user-select: none; }
        .drawer-content { padding: 12px; font-family: 'JetBrains Mono', monospace; font-size: 11px; color: #a7f3d0; border-top: 1px solid rgba(255,255,255,0.05); white-space: pre-wrap; word-break: break-all; }

        .controls { padding: 20px 24px; background: var(--bg-main); border-top: 1px solid var(--border); box-shadow: 0 -10px 40px rgba(0,0,0,0.2); z-index: 10; }
        .chips { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
        .chip { background: var(--bg-panel); color: var(--text-muted); border: 1px solid var(--border); padding: 6px 12px; border-radius: 20px; cursor: pointer; font-size: 12px; transition: all 0.2s; }
        .chip:hover { background: #334155; color: #fff; }
        .input-row { display: flex; gap: 12px; background: #020617; padding: 6px; border-radius: 12px; border: 1px solid var(--border); align-items: center; }
        .input-row:focus-within { border-color: #3b82f6; box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.2); }
        input[type="text"].chat-input { flex: 1; padding: 10px 14px; border: none; background: transparent; color: #fff; font-size: 14px; outline: none; }
        button.send { background: var(--accent); color: #fff; border: none; height: 36px; padding: 0 20px; border-radius: 8px; cursor: pointer; font-weight: 500; transition: background 0.2s; }
        button.send:hover { background: var(--accent-hover); }

        .kpi-strip { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; padding: 16px; background: #0f172a; border-bottom: 1px solid var(--border); }
        .kpi-card { background: rgba(255,255,255,0.02); border: 1px solid rgba(255,255,255,0.05); padding: 12px 16px; border-radius: 10px; display: flex; flex-direction: column; gap: 4px; }
        .kpi-label { font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: 600; letter-spacing: 0.5px; }
        .kpi-val { font-family: 'JetBrains Mono', monospace; font-size: 13px; color: #f8fafc; }
        .kpi-val.success { color: #34d399; }
        .kpi-val.error { color: #f87171; }
        
        .terminal-wrapper { flex: 1; position: relative; overflow: auto; padding: 20px; }
        pre#json-view { margin: 0; font-family: 'JetBrains Mono', monospace; font-size: 13px; line-height: 1.6; color: #e2e8f0; tab-size: 2; }
        .json-key { color: #7dd3fc; } .json-string { color: #a7f3d0; } .json-number { color: #fca5a5; } .json-boolean { color: #fde047; font-weight: 600; }

        .modal-overlay { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.7); backdrop-filter: blur(8px); z-index: 100; align-items: center; justify-content: center; opacity: 0; transition: opacity 0.3s ease; }
        .modal-overlay.show { display: flex; opacity: 1; }
        .modal { background: #1e293b; border: 1px solid rgba(255,255,255,0.1); padding: 28px; border-radius: 16px; width: 420px; box-shadow: 0 25px 50px -12px rgba(0,0,0,0.5); transform: translateY(20px); transition: transform 0.3s ease; }
        .modal-overlay.show .modal { transform: translateY(0); }
        .modal h3 { margin: 0 0 20px 0; font-size: 18px; display: flex; align-items: center; gap: 8px; }
        .modal label { font-size: 13px; color: #94a3b8; display: block; margin-bottom: 8px; font-weight: 500; }
        .modal select, .modal input { width: 100%; padding: 12px; background: #0f172a; border: 1px solid #334155; color: #fff; border-radius: 8px; margin-bottom: 20px; font-size: 14px; outline: none; box-sizing: border-box; }
        
        ::-webkit-scrollbar { width: 8px; height: 8px; }
        ::-webkit-scrollbar-track { background: transparent; }
        ::-webkit-scrollbar-thumb { background: #334155; border-radius: 4px; }
    </style>
</head>
<body>
    <div class="topbar">
        <div class="brand">🤖 HTW Dresden <span>AAS Supply Chain Agent</span></div>
        <div style="display:flex; gap:16px; align-items:center;">
            <div style="display:flex; align-items:center; gap:6px;">
                <div id="status-dot" style="width:8px; height:8px; border-radius:50%; background:#34d399; box-shadow:0 0 8px #34d399;"></div>
                <span id="llm-badge" style="font-size:13px; color:#cbd5e1; font-weight:500;">Modus: Fallback</span>
            </div>
            <button class="btn-config" onclick="openModal()">⚙️ KI konfigurieren</button>
        </div>
    </div>

    <div class="workspace" id="workspace">
        <div class="left-pane" id="left-pane">
            
            <div class="tab-bar" id="tab-bar">
                <!-- Tabs rendered by JS -->
            </div>

            <div id="chat"></div>
            
            <div class="controls">
                <div class="chips">
                    <button class="chip" onclick="sendQuick('Prüfe U-1042')">🚨 Ofen-Fehler U-1042</button>
                    <button class="chip" onclick="sendQuick('Analysiere alle Leim- und Schalen-Einflüsse bei U-1044')">🧪 Schalen-Leim U-1044</button>
                    <button class="chip" onclick="sendQuick('Gibt es noch weitere Fehlerfälle in derselben Charge?')">🔎 Weitere Teile in Charge</button>
                    <button class="chip" onclick="sendQuick('Prüfe Honey-Part U-1099: Liegt ein Kleber- oder Ofenfehler vor?')">🍯 Honey-Part U-1099</button>
                    <button class="chip" onclick="sendQuick('Zeige alle DMP-Vorgaben für Leim und Schalen-Fügen bei CH-2610-412')">📋 DMP-Vorgaben</button>
                    <button class="chip" onclick="sendQuick('Statistik über alle Bauteile und Fehlerarten')">📊 5.000er Statistik</button>
                </div>
                <div class="input-row">
                    <input type="text" id="inp" class="chat-input" placeholder="Nachricht an den Agenten..." onkeydown="if(event.key==='Enter') sendMsg()">
                    <button class="send" onclick="sendMsg()">Senden 🚀</button>
                </div>
            </div>
        </div>
        
        <div class="resizer" id="resizer"></div>
        
        <div class="right-pane">
            <div class="kpi-strip">
                <div class="kpi-card"><span class="kpi-label">Aktuelles Bauteil / Charge</span><span class="kpi-val" id="kpi-part">Lade...</span></div>
                <div class="kpi-card"><span class="kpi-label">DMP Cross-Domain Status</span><span class="kpi-val" id="kpi-status">Lade...</span></div>
            </div>
            <div class="terminal-wrapper"><pre id="json-view">Lade AAS-JSON...</pre></div>
        </div>
    </div>

    <!-- Configuration Modal -->
    <div id="modal" class="modal-overlay">
        <div class="modal">
            <h3>⚙️ KI-Modus konfigurieren</h3>
            <label>LLM Provider:</label>
            <select id="sel-provider" onchange="toggleKeyField()">
                <option value="fallback">Lokaler Rule-based Dialog (Ohne LLM)</option>
                <option value="groq">Groq Cloud (Extrem schnell)</option>
                <option value="openai">OpenAI</option>
                <option value="ollama">Ollama (Lokal auf Port 11434)</option>
            </select>
            <div id="key-box" style="display:none;">
                <label>Exakter Modell-Name:</label>
                <input type="text" id="inp-model" value="openai/gpt-oss-120b">
                <label id="lbl-key">API Key (z.B. gsk_...):</label>
                <input type="password" id="inp-key" placeholder="API Key hier einfügen...">
            </div>
            <div style="display:flex; gap:12px; justify-content:flex-end; margin-top:24px;">
                <button class="chip" style="background:transparent; border:none; padding:10px;" onclick="closeModal()">Abbrechen</button>
                <button class="send" onclick="saveConfig()">Speichern</button>
            </div>
        </div>
    </div>

    <script>
        const DEFAULT_WELCOME = `<div class="msg-wrapper bot"><div class="avatar bot-av">🤖</div><div class="msg bot">Willkommen im Chat! Nutze <b>⚙️ KI konfigurieren</b> um das LLM zu aktivieren. Ich speichere deinen Verlauf in diesem Tab automatisch.</div></div>`;
        let currentPart = 'U-1042';
        
        // --- SESSION / TAB MANAGEMENT ---
        let sessions = JSON.parse(localStorage.getItem('htw_sessions')) || { 
            'session_1': { name: 'Szenario 1', html: DEFAULT_WELCOME, part: 'U-1042' }
        };
        let currentSessionId = localStorage.getItem('htw_current_session') || 'session_1';
        if (!sessions[currentSessionId]) currentSessionId = Object.keys(sessions)[0];

        function saveSessions() {
            localStorage.setItem('htw_sessions', JSON.stringify(sessions));
            localStorage.setItem('htw_current_session', currentSessionId);
        }

        function renderTabs() {
            const bar = document.getElementById('tab-bar');
            bar.innerHTML = '';
            for (const [id, s] of Object.entries(sessions)) {
                const isActive = (id === currentSessionId) ? 'active' : '';
                bar.innerHTML += `
                    <div class="tab ${isActive}" onclick="switchTab('${id}')">
                        📝 ${s.name}
                        ${Object.keys(sessions).length > 1 ? `<span class="close-tab" onclick="event.stopPropagation(); closeTab('${id}')">&times;</span>` : ''}
                    </div>
                `;
            }
            bar.innerHTML += `<button class="btn-icon" onclick="newTab()" title="Neuen Tab öffnen">➕</button>`;
            bar.innerHTML += `<button class="btn-icon danger" style="margin-left:auto;" onclick="resetTab()" title="Löscht den aktuellen Chat komplett">🗑️ Reset</button>`;
        }

        function switchTab(id) {
            if (sessions[currentSessionId]) sessions[currentSessionId].html = document.getElementById('chat').innerHTML;
            currentSessionId = id;
            document.getElementById('chat').innerHTML = sessions[id].html;
            currentPart = sessions[id].part;
            renderTabs();
            saveSessions();
            loadDPP(currentPart);
            document.getElementById('chat').scrollTop = document.getElementById('chat').scrollHeight;
        }

        function newTab() {
            const newId = 'session_' + Date.now();
            sessions[newId] = { name: 'Szenario ' + (Object.keys(sessions).length + 1), html: DEFAULT_WELCOME, part: 'U-1042' };
            switchTab(newId);
        }

        function closeTab(id) {
            delete sessions[id];
            if (currentSessionId === id) switchTab(Object.keys(sessions)[0]);
            else { renderTabs(); saveSessions(); }
        }

        async function resetTab() {
            sessions[currentSessionId].html = DEFAULT_WELCOME;
            sessions[currentSessionId].part = 'U-1042';
            document.getElementById('chat').innerHTML = DEFAULT_WELCOME;
            currentPart = 'U-1042';
            saveSessions();
            loadDPP(currentPart);
            
            // Dem Python Backend sagen, dass es das Gedächtnis für diesen Tab löschen soll
            await fetch('/api/reset', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({session_id: currentSessionId}) });
        }

        // --- RESIZER ---
        const resizer = document.getElementById('resizer');
        const workspace = document.getElementById('workspace');
        let isDragging = false;
        resizer.addEventListener('mousedown', () => { isDragging = true; resizer.classList.add('dragging'); document.body.style.cursor = 'col-resize'; document.body.style.userSelect = 'none'; });
        document.addEventListener('mousemove', (e) => {
            if (!isDragging) return;
            let newWidth = (e.clientX / workspace.clientWidth) * 100;
            if (newWidth > 20 && newWidth < 80) document.documentElement.style.setProperty('--left-w', newWidth + '%');
        });
        document.addEventListener('mouseup', () => { isDragging = false; resizer.classList.remove('dragging'); document.body.style.cursor = ''; document.body.style.userSelect = ''; });

        function syntaxHighlight(json) {
            json = json.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
            return json.replace(/("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g, function (match) {
                let cls = 'json-number';
                if (/^"/.test(match)) { cls = /:$/.test(match) ? 'json-key' : 'json-string'; } else if (/true|false/.test(match)) { cls = 'json-boolean'; }
                return '<span class="' + cls + '">' + match + '</span>';
            });
        }
        function formatMarkdown(text) { return text.replace(/\*\*(.*?)\*\*/g, '<b>$1</b>').replace(/`(.*?)`/g, '<code style="background:rgba(0,0,0,0.3); padding:2px 4px; border-radius:4px; font-family:monospace;">$1</code>').replace(/\n/g, '<br>'); }
        function openModal() { document.getElementById('modal').classList.add('show'); }
        function closeModal() { document.getElementById('modal').classList.remove('show'); }

        function toggleKeyField() {
            const val = document.getElementById('sel-provider').value;
            const box = document.getElementById('key-box');
            box.style.display = (val !== 'fallback') ? 'block' : 'none';
            if(val === 'ollama') { document.getElementById('lbl-key').style.display = 'none'; document.getElementById('inp-key').style.display = 'none'; } 
            else { document.getElementById('lbl-key').style.display = 'block'; document.getElementById('inp-key').style.display = 'block'; }
        }

        async function loadConfigStatus() {
            const r = await fetch('/api/settings');
            const d = await r.json();
            document.getElementById('sel-provider').value = d.provider;
            document.getElementById('inp-model').value = d.model;
            const dot = document.getElementById('status-dot');
            const needsKey = (d.provider === 'groq' || d.provider === 'openai') && !d.has_api_key;
            if (needsKey) {
                document.getElementById('llm-badge').innerHTML = `Modus: <b style="color:#fbbf24">${d.provider.toUpperCase()} (API-Key fehlt)</b>`;
                dot.style.background = '#f59e0b'; dot.style.boxShadow = '0 0 8px #f59e0b';
            } else if (d.provider !== 'fallback') {
                document.getElementById('llm-badge').innerHTML = `Modus: <b style="color:#fff">${d.provider.toUpperCase()}</b>`;
                dot.style.background = '#3b82f6'; dot.style.boxShadow = '0 0 8px #3b82f6';
            } else {
                document.getElementById('llm-badge').innerHTML = `Modus: <b style="color:#fff">FALLBACK</b>`;
                dot.style.background = '#f59e0b'; dot.style.boxShadow = '0 0 8px #f59e0b';
            }
            toggleKeyField();
        }

        async function saveConfig() {
            const p = document.getElementById('sel-provider').value;
            const m = document.getElementById('inp-model').value;
            const k = document.getElementById('inp-key').value;
            await fetch('/api/settings', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({provider: p, model_name: m, api_key: k}) });
            closeModal(); document.getElementById('inp-key').value = ''; loadConfigStatus();
            appendBotMsg(`⚙️ Konfiguration aktualisiert.`);
        }

        async function loadDPP(partId) {
            currentPart = partId;
            if(sessions[currentSessionId]) { sessions[currentSessionId].part = partId; saveSessions(); }
            const r = await fetch('/api/dpp/' + partId);
            const d = await r.json();
            if (d.summaryKpis) {
                document.getElementById('kpi-part').textContent = `${d.summaryKpis.partId} | ${d.summaryKpis.batchCharg}`;
                const st = document.getElementById('kpi-status');
                if(d.summaryKpis.dmpCompliant) { st.textContent = '✅ OK'; st.className = 'kpi-val success'; } else { st.textContent = '❌ FAIL'; st.className = 'kpi-val error'; }
            }
            document.getElementById('json-view').innerHTML = syntaxHighlight(JSON.stringify(d, null, 2));
        }

        function appendUserMsg(text) {
            const chat = document.getElementById('chat');
            chat.innerHTML += `<div class="msg-wrapper user"><div class="avatar user-av">👤</div><div class="msg user">${formatMarkdown(text)}</div></div>`;
            chat.scrollTop = chat.scrollHeight;
            sessions[currentSessionId].html = chat.innerHTML; saveSessions();
        }

        function appendBotMsg(text, toolStr = '', payload = null) {
            const chat = document.getElementById('chat');
            let toolHtml = '';
            if (toolStr && toolStr !== 'none' && toolStr !== 'error') toolHtml = `<details class="drawer"><summary>🛠️ Tool Payload anzeigen (${toolStr})</summary><div class="drawer-content">${payload ? JSON.stringify(payload, null, 2) : ''}</div></details>`;
            chat.innerHTML += `<div class="msg-wrapper bot"><div class="avatar bot-av">🤖</div><div class="msg bot">${formatMarkdown(text)}${toolHtml}</div></div>`;
            chat.scrollTop = chat.scrollHeight;
            sessions[currentSessionId].html = chat.innerHTML; saveSessions();
        }

        function sendQuick(t) { document.getElementById('inp').value = t; sendMsg(); }

        async function sendMsg() {
            const inp = document.getElementById('inp');
            const text = inp.value.trim();
            if (!text) return;
            inp.value = '';
            
            appendUserMsg(text);
            
            const r = await fetch('/api/chat', { 
                method: 'POST', 
                headers: {'Content-Type': 'application/json'}, 
                body: JSON.stringify({message: text, part_id: currentPart, session_id: currentSessionId}) 
            });
            const d = await r.json();
            
            appendBotMsg(d.reply, d.tool_used, d.tool_output);
            if(d.active_part && d.active_part !== currentPart) loadDPP(d.active_part);
        }

        // Init
        renderTabs();
        document.getElementById('chat').innerHTML = sessions[currentSessionId].html;
        loadDPP(sessions[currentSessionId].part);
        loadConfigStatus();
    </script>
</body>
</html>
"""

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)