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

try:
    from mcp.server.fastmcp import FastMCP
    mcp_server = FastMCP("HTW-Core-SupplyChain-Agent")
except ImportError:
    mcp_server = None

MOCK_DB_BASE_URL = "http://127.0.0.1:8001"

# --- GLOBALE LLM KONFIGURATION ---
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
LLM_PROVIDER = "fallback"

app = FastAPI(
    title="HTW Core Backend & MCP 2.x Agent",
    version="3.0.0" # UI Overhaul
)

CHAT_MEMORY: list[Dict[str, str]] = []
LAST_ACTIVE_PART: str = "U-1042"

SYSTEM_PROMPT = """Du bist der intelligente KI-Qualitäts- und Supply-Chain-Agent der HTW Dresden (Industrie 4.0 Demonstrator).
Du führst natürliche, freundliche und präzise Gespräche auf Deutsch.
- Wenn der Nutzer dich begrüßt, Smalltalk hält oder allgemeine Fragen stellt, antworte locker und natürlich (ohne Tool-Aufruf).
- Wenn der Nutzer Fragen zu Bauteilen (z. B. U-1042), Klebstoff-Chargen, Prozessfenstern, Fehlern (RMA) oder Statistiken stellt, nutze zwingend deine Tools.
- Gib niemals JSON-Blöcke aus, fasse Tool-Daten natürlich zusammen und hebe wichtige Werte **fett** hervor."""


# --- 1. FALLBACKS & DATEN-MOCKING ---
FALLBACK_TRACE = {
    "U-1042": {
        "part_id": "U-1042", "run_id": "RUN-2026-0088", "charg": "CH-2610-412",
        "htw_oven_min_limit": 160.0, "measured_min_temp": 161.2, "measured_max_temp": 174.5,
        "measured_avg_temp": 169.8, "hold_duration_min": 50, "violation_minutes": 8,
        "anomaly_type": "UNDER_TEMP_DMP", "oven_energy_kg_co2e": 1.85
    }
}
FALLBACK_DMP_AAS = {
    "assetAdministrationShells": [],
    "submodels": [
        {"idShort": "MaterialMasterData", "submodelElements": [
            {"idShort": "ManufacturerName", "value": "ChemTech Solutions"},
            {"idShort": "ProductName", "value": "StructaBond 4K-Epoxid"},
            {"idShort": "MATNR", "value": "000000000001049281"},
            {"idShort": "CHARG", "value": "CH-2610-412"}
        ]},
        {"idShort": "TechnicalProcessWindow", "submodelElements": [
            {"idShort": "MinCuringTemp_C", "value": 165.0},
            {"idShort": "MaxCuringTemp_C", "value": 185.0},
            {"idShort": "MinHoldTime_Min", "value": 45}
        ]},
        {"idShort": "ProductCarbonFootprint", "submodelElements": [
            {"idShort": "PCF_CradleToGate_kgCO2e", "value": 4.2}
        ]}
    ]
}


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


def parse_dmp_submodels(dmp_aas: Dict[str, Any]) -> Dict[str, Any]:
    ext = {
        "manufacturer": "ChemTech", "product_name": "StructaBond", "matnr": "000000000001049281",
        "charg": "CH-2610-412", "min_temp": 165.0, "max_temp": 185.0, "min_hold_min": 45, "pcf_kg_co2e": 4.2
    }
    for sm in dmp_aas.get("submodels", []):
        for el in sm.get("submodelElements", []):
            k, v = el.get("idShort"), el.get("value")
            if k == "ManufacturerName": ext["manufacturer"] = v
            elif k == "ProductName": ext["product_name"] = v
            elif k == "MATNR": ext["matnr"] = v
            elif k == "CHARG": ext["charg"] = v
            elif k == "MinCuringTemp_C": ext["min_temp"] = float(v)
            elif k == "MaxCuringTemp_C": ext["max_temp"] = float(v)
            elif k == "MinHoldTime_Min": ext["min_hold_min"] = int(v)
            elif k == "PCF_CradleToGate_kgCO2e": ext["pcf_kg_co2e"] = float(v)
    ext["sha256_hash"] = hashlib.sha256(json.dumps(dmp_aas, sort_keys=True).encode()).hexdigest()
    return ext


def build_dpp_aas(part_id: str) -> Dict[str, Any]:
    trace = fetch_erp_trace(part_id)
    dmp = parse_dmp_submodels(fetch_tud_dmp_aas(trace["charg"]))
    ok = (trace["measured_min_temp"] >= dmp["min_temp"] and trace["measured_max_temp"] <= dmp["max_temp"])
    return {
        "modelType": "AssetAdministrationShellEnvironment",
        "summaryKpis": {
            "partId": part_id, "batchCharg": trace["charg"], "anomalyType": trace.get("anomaly_type", "UNKNOWN"),
            "measuredRangeC": f"{trace['measured_min_temp']} - {trace['measured_max_temp']} °C",
            "allowedWindowC": f"{dmp['min_temp']} - {dmp['max_temp']} °C",
            "dmpCompliant": ok, "totalPcfKgCo2e": round(dmp["pcf_kg_co2e"] + trace["oven_energy_kg_co2e"], 2)
        },
        "assetAdministrationShells": [{"idShort": f"DPP_{part_id}"}],
        "submodels": [
            {"idShort": "ProductionProcess", "submodelElements": [
                {"idShort": "MeasuredMinTemp_C", "value": trace["measured_min_temp"]},
                {"idShort": "CrossDomain_DMP_Compliance", "value": ok}
            ]}
        ]
    }


# --- 2. MCP-TOOLS ---
def tool_get_fleet_summary() -> Dict[str, Any]:
    with httpx.Client(timeout=2.0) as c: return c.get(f"{MOCK_DB_BASE_URL}/erp/stats/summary").json()

def tool_filter_anomalies(anomaly_type: str = "OVER_TEMP_DMP", limit: int = 5) -> Dict[str, Any]:
    with httpx.Client(timeout=2.0) as c: return c.get(f"{MOCK_DB_BASE_URL}/erp/runs/filter", params={"anomaly_type": anomaly_type, "limit": limit}).json()

def tool_compare_to_window(part_id: str) -> Dict[str, Any]:
    t = fetch_erp_trace(part_id)
    d = parse_dmp_submodels(fetch_tud_dmp_aas(t["charg"]))
    return {"tool": "compare_to_window", "part_id": t["part_id"], "charg": t["charg"], "anomaly_type": t.get("anomaly_type"), "min_temp": t["measured_min_temp"], "dmp_min": d["min_temp"], "passed": t["measured_min_temp"] >= d["min_temp"]}

def tool_trace_backward(part_id: str) -> Dict[str, Any]:
    t = fetch_erp_trace(part_id)
    d = parse_dmp_submodels(fetch_tud_dmp_aas(t["charg"]))
    return {"tool": "trace_backward", "part_id": t["part_id"], "charg": t["charg"], "matnr": d["matnr"], "supplier": d["manufacturer"], "hash": d["sha256_hash"][:16]}

def tool_get_carbon_footprint(part_id: str) -> Dict[str, Any]:
    t = fetch_erp_trace(part_id)
    d = parse_dmp_submodels(fetch_tud_dmp_aas(t["charg"]))
    return {"tool": "get_carbon_footprint", "part_id": t["part_id"], "pcf_total": round(d["pcf_kg_co2e"] + t["oven_energy_kg_co2e"], 2)}


# --- 3. KI-AGENT ROUTING ---
AGENT_TOOLS_SCHEMA = [
    {"type": "function", "function": {"name": "compare_to_window", "description": "Prüft ein Bauteil gegen das Prozessfenster (RMA-Analyse).", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "trace_backward", "description": "Verfolgt Herkunft eines Bauteils (Charge, Lieferant).", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "get_carbon_footprint", "description": "Berechnet den CO2-Fußabdruck.", "parameters": {"type": "object", "properties": {"part_id": {"type": "string"}}, "required": ["part_id"]}}},
    {"type": "function", "function": {"name": "get_fleet_summary", "description": "Aggregierte DB-Statistik über 5.000 Bauteile.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "filter_anomalies", "description": "Filtert defekte Bauteile.", "parameters": {"type": "object", "properties": {"anomaly_type": {"type": "string", "enum": ["OVER_TEMP_DMP", "UNDER_TEMP_DMP"]}}, "required": ["anomaly_type"]}}}
]

def execute_mcp_tool(name: str, args: dict, default_part: str):
    pid = args.get("part_id", default_part).upper()
    if name == "compare_to_window": return tool_compare_to_window(pid)
    elif name == "trace_backward": return tool_trace_backward(pid)
    elif name == "get_carbon_footprint": return tool_get_carbon_footprint(pid)
    elif name == "get_fleet_summary": return tool_get_fleet_summary()
    elif name == "filter_anomalies": return tool_filter_anomalies(args.get("anomaly_type", "OVER_TEMP_DMP"))
    return {"error": "Tool unknown"}


def try_llm_agent(msg: str, part_id: str) -> Optional[Dict[str, Any]]:
    if not LLM_API_KEY and LLM_PROVIDER != "ollama":
        return None
    headers = {"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"}
    if LLM_PROVIDER == "ollama": headers = {"Content-Type": "application/json"}
    
    messages = [{"role": "system", "content": SYSTEM_PROMPT + f"\nFokus-Bauteil: {part_id}"}]
    messages.extend(CHAT_MEMORY[-6:])
    messages.append({"role": "user", "content": msg})

    try:
        with httpx.Client(timeout=15.0) as client:
            r1 = client.post(f"{LLM_BASE_URL}/chat/completions", headers=headers, json={"model": LLM_MODEL, "messages": messages, "tools": AGENT_TOOLS_SCHEMA, "tool_choice": "auto"})
            
            if r1.status_code != 200:
                try: error_details = r1.json().get("error", {}).get("message", r1.text)
                except Exception: error_details = r1.text
                return {"reply": f"⚠️ **API-Fehler ({LLM_PROVIDER.upper()} | Modell: {LLM_MODEL}):** Code {r1.status_code}\n`{error_details}`\n\nBitte prüfe unter '⚙️ KI konfigurieren', ob der Modellname und API-Key exakt stimmen.", "tool_used": "error", "tool_output": {}, "active_part": part_id}

            choice = r1.json()["choices"][0]["message"]
            tcalls = choice.get("tool_calls", [])
            
            if not tcalls:
                return {"reply": choice.get("content", ""), "tool_used": f"Direkter LLM Dialog ({LLM_MODEL})", "tool_output": {}, "active_part": part_id}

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

            r2 = client.post(f"{LLM_BASE_URL}/chat/completions", headers=headers, json={"model": LLM_MODEL, "messages": messages})
            return {"reply": r2.json()["choices"][0]["message"].get("content", ""), "tool_used": " + ".join(tools_run), "tool_output": outputs, "active_part": new_part}
    except Exception as e:
        return {"reply": f"⚠️ **Netzwerk-Fehler:** Kann {LLM_PROVIDER.upper()} nicht erreichen. ({str(e)})", "tool_used": "error", "tool_output": {}, "active_part": part_id}


def smart_conversational_agent(msg: str, part_id: str) -> Dict[str, Any]:
    wants_stats = "statistik" in msg or "tausende" in msg
    wants_over = "über" in msg or "heiß" in msg or "max" in msg
    wants_under = "unter" in msg or "kalt" in msg or "min" in msg
    wants_rma = "warum" in msg or "fehler" in msg or "u-" in msg
    active = part_id

    if wants_stats:
        res = tool_get_fleet_summary()
        reply = f"📊 **DB-Statistik:** {res['total_parts_in_db']} Bauteile gefunden."
        return {"reply": reply, "tool_used": "get_fleet_summary", "tool_output": res, "active_part": active}
    elif wants_over:
        res = tool_filter_anomalies("OVER_TEMP_DMP")
        if res.get("results"): active = res["results"][0]["part_id"]
        reply = f"🔥 **Top Überschreitungen:** Bauteil `{active}` geladen."
        return {"reply": reply, "tool_used": "filter_anomalies", "tool_output": res, "active_part": active}
    elif wants_rma:
        res = tool_compare_to_window(active)
        ok_str = "✅ OK" if res["passed"] else "❌ Fehler"
        reply = f"🔍 **Prüfung `{active}`:** {ok_str} (Gemessen: {res['min_temp']} °C, Limit: {res['dmp_min']} °C)"
        return {"reply": reply, "tool_used": "compare_to_window", "tool_output": res, "active_part": active}
    else:
        reply = f"Hallo! (Fallback-Agent). Ich prüfe gerade `{active}`. Wähle unten einen Schnellbefehl oder aktiviere oben das LLM."
        return {"reply": reply, "tool_used": "none", "tool_output": {}, "active_part": active}


# --- 4. FASTAPI ENDPUNKTE ---

class ChatRequest(BaseModel):
    message: str
    part_id: str = "U-1042"

class ConfigRequest(BaseModel):
    provider: str
    api_key: str
    model_name: str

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
    return {"provider": LLM_PROVIDER, "model": LLM_MODEL, "db_online": check_mock_db_online()}

@app.get("/api/dpp/{part_id}")
def api_get_dpp(part_id: str):
    try: return build_dpp_aas(part_id)
    except KeyError as e: raise HTTPException(status_code=404, detail=str(e))

@app.post("/api/chat")
def api_chat(req: ChatRequest):
    global LAST_ACTIVE_PART
    msg = req.message.lower()
    pm = re.search(r"u-\d{4,5}", msg)
    pid = pm.group(0).upper() if pm else (req.part_id.upper() or LAST_ACTIVE_PART)

    try:
        llm_res = try_llm_agent(msg, pid)
        if llm_res:
            if llm_res.get("tool_used") != "error":
                LAST_ACTIVE_PART = llm_res["active_part"]
                CHAT_MEMORY.extend([{"role": "user", "content": msg}, {"role": "assistant", "content": llm_res["reply"]}])
            return llm_res

        conv_res = smart_conversational_agent(msg, pid)
        LAST_ACTIVE_PART = conv_res["active_part"]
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
            --bg-main: #0f172a;
            --bg-panel: #1e293b;
            --bg-terminal: #020617;
            --accent: #3b82f6;
            --accent-hover: #2563eb;
            --text-primary: #f8fafc;
            --text-muted: #94a3b8;
            --border: rgba(255,255,255,0.08);
            --left-w: 45%;
        }

        body { font-family: 'Inter', sans-serif; margin: 0; background: var(--bg-main); color: var(--text-primary); display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
        
        /* Modern Glass Topbar */
        .topbar { 
            height: 60px; 
            background: rgba(15, 23, 42, 0.75); 
            backdrop-filter: blur(16px); 
            -webkit-backdrop-filter: blur(16px);
            border-bottom: 1px solid var(--border); 
            display: flex; align-items: center; justify-content: space-between; padding: 0 24px; 
            z-index: 10;
        }
        .brand { font-weight: 600; font-size: 16px; display: flex; align-items: center; gap: 12px; letter-spacing: -0.3px; }
        .brand span { color: var(--text-muted); font-weight: 400; font-size: 14px; margin-left: 8px; border-left: 1px solid var(--border); padding-left: 12px;}
        
        .btn-config { 
            background: rgba(59, 130, 246, 0.1); border: 1px solid rgba(59, 130, 246, 0.3); 
            color: #60a5fa; padding: 8px 16px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 500;
            transition: all 0.2s ease; display: flex; align-items: center; gap: 8px;
        }
        .btn-config:hover { background: rgba(59, 130, 246, 0.2); transform: translateY(-1px); }

        /* Workspace & Resizer */
        .workspace { flex: 1; display: flex; position: relative; overflow: hidden; }
        .left-pane { width: var(--left-w); display: flex; flex-direction: column; background: var(--bg-main); z-index: 2; }
        .right-pane { flex: 1; display: flex; flex-direction: column; background: var(--bg-terminal); position: relative; }
        
        .resizer {
            width: 6px; background: transparent; cursor: col-resize; z-index: 5;
            position: relative; transition: background 0.2s;
        }
        .resizer:hover, .resizer.dragging { background: var(--accent); }
        .resizer::after { content: ''; position: absolute; left: 2px; top: 50%; transform: translateY(-50%); height: 30px; width: 2px; background: rgba(255,255,255,0.2); border-radius: 2px; }

        /* Chat Area */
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
        
        /* Drawer for Tools */
        details.drawer { margin-top: 12px; background: rgba(0,0,0,0.2); border: 1px solid rgba(255,255,255,0.05); border-radius: 8px; overflow: hidden; }
        details.drawer summary { padding: 8px 12px; font-family: 'JetBrains Mono', monospace; font-size: 12px; color: #60a5fa; cursor: pointer; user-select: none; }
        details.drawer summary:hover { background: rgba(255,255,255,0.02); }
        .drawer-content { padding: 12px; font-family: 'JetBrains Mono', monospace; font-size: 11px; color: #a7f3d0; border-top: 1px solid rgba(255,255,255,0.05); white-space: pre-wrap; word-break: break-all; }

        /* Input Controls */
        .controls { padding: 20px 24px; background: var(--bg-main); border-top: 1px solid var(--border); box-shadow: 0 -10px 40px rgba(0,0,0,0.2); z-index: 10; }
        .chips { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
        .chip { background: var(--bg-panel); color: var(--text-muted); border: 1px solid var(--border); padding: 6px 12px; border-radius: 20px; cursor: pointer; font-size: 12px; transition: all 0.2s; }
        .chip:hover { background: #334155; color: #fff; border-color: rgba(255,255,255,0.2); }
        
        .input-row { display: flex; gap: 12px; background: #020617; padding: 6px; border-radius: 12px; border: 1px solid var(--border); align-items: center; }
        .input-row:focus-within { border-color: #3b82f6; box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.2); }
        input[type="text"].chat-input { flex: 1; padding: 10px 14px; border: none; background: transparent; color: #fff; font-size: 14px; outline: none; }
        button.send { background: var(--accent); color: #fff; border: none; height: 36px; padding: 0 20px; border-radius: 8px; cursor: pointer; font-weight: 500; transition: background 0.2s; }
        button.send:hover { background: var(--accent-hover); }

        /* Right Pane: Dashboard Cards & Terminal */
        .kpi-strip { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; padding: 16px; background: #0f172a; border-bottom: 1px solid var(--border); }
        .kpi-card { background: rgba(255,255,255,0.02); border: 1px solid rgba(255,255,255,0.05); padding: 12px 16px; border-radius: 10px; display: flex; flex-direction: column; gap: 4px; }
        .kpi-label { font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: 600; letter-spacing: 0.5px; }
        .kpi-val { font-family: 'JetBrains Mono', monospace; font-size: 13px; color: #f8fafc; }
        .kpi-val.success { color: #34d399; }
        .kpi-val.error { color: #f87171; }
        
        .terminal-wrapper { flex: 1; position: relative; overflow: auto; padding: 20px; }
        pre#json-view { margin: 0; font-family: 'JetBrains Mono', monospace; font-size: 13px; line-height: 1.6; color: #e2e8f0; tab-size: 2; }
        
        /* Syntax Highlighting */
        .json-key { color: #7dd3fc; }
        .json-string { color: #a7f3d0; }
        .json-number { color: #fca5a5; }
        .json-boolean { color: #fde047; font-weight: 600; }

        /* Modal Overlay */
        .modal-overlay { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.7); backdrop-filter: blur(8px); z-index: 100; align-items: center; justify-content: center; opacity: 0; transition: opacity 0.3s ease; }
        .modal-overlay.show { display: flex; opacity: 1; }
        .modal { background: #1e293b; border: 1px solid rgba(255,255,255,0.1); padding: 28px; border-radius: 16px; width: 420px; box-shadow: 0 25px 50px -12px rgba(0,0,0,0.5); transform: translateY(20px); transition: transform 0.3s ease; }
        .modal-overlay.show .modal { transform: translateY(0); }
        .modal h3 { margin: 0 0 20px 0; font-size: 18px; display: flex; align-items: center; gap: 8px; }
        .modal label { font-size: 13px; color: #94a3b8; display: block; margin-bottom: 8px; font-weight: 500; }
        .modal select, .modal input { width: 100%; padding: 12px; background: #0f172a; border: 1px solid #334155; color: #fff; border-radius: 8px; margin-bottom: 20px; font-size: 14px; outline: none; box-sizing: border-box; }
        .modal select:focus, .modal input:focus { border-color: #3b82f6; }
        
        /* Custom Scrollbar */
        ::-webkit-scrollbar { width: 8px; height: 8px; }
        ::-webkit-scrollbar-track { background: transparent; }
        ::-webkit-scrollbar-thumb { background: #334155; border-radius: 4px; }
        ::-webkit-scrollbar-thumb:hover { background: #475569; }
    </style>
</head>
<body>
    <div class="topbar">
        <div class="brand">
            🤖 HTW Dresden <span>AAS Supply Chain Agent</span>
        </div>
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
            <div id="chat">
                <div class="msg-wrapper bot">
                    <div class="avatar bot-av">🤖</div>
                    <div class="msg bot">
                        Willkommen! Klicke oben rechts auf <b>⚙️ KI konfigurieren</b>, um das intelligente LLM zu aktivieren. 
                        Tipp: Du kannst die Trennwand in der Mitte mit der Maus verschieben, um mehr Platz für das JSON zu schaffen.
                    </div>
                </div>
            </div>
            
            <div class="controls">
                <div class="chips">
                    <button class="chip" onclick="sendQuick('Prüfe U-1042')">🚨 Prüfe U-1042</button>
                    <button class="chip" onclick="sendQuick('Statistik über alle Bauteile')">📊 5.000er Statistik</button>
                    <button class="chip" onclick="sendQuick('Zeige CO2 für dieses Bauteil')">🌱 CO2 prüfen</button>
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
                <div class="kpi-card">
                    <span class="kpi-label">Aktuelles Bauteil / Charge</span>
                    <span class="kpi-val" id="kpi-part">Lade...</span>
                </div>
                <div class="kpi-card">
                    <span class="kpi-label">DMP Cross-Domain Status</span>
                    <span class="kpi-val" id="kpi-status">Lade...</span>
                </div>
            </div>
            <div class="terminal-wrapper">
                <pre id="json-view">Lade AAS-JSON...</pre>
            </div>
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
                <label>Exakter Modell-Name (z.B. openai/gpt-oss-120b):</label>
                <input type="text" id="inp-model" value="openai/gpt-oss-120b">
                
                <label id="lbl-key">API Key (z.B. gsk_...):</label>
                <input type="password" id="inp-key" placeholder="API Key hier einfügen...">
            </div>
            
            <div style="display:flex; gap:12px; justify-content:flex-end; margin-top:24px;">
                <button class="chip" style="background:transparent; border:none; padding:10px;" onclick="closeModal()">Abbrechen</button>
                <button class="send" onclick="saveConfig()">Konfiguration speichern</button>
            </div>
        </div>
    </div>

    <script>
        let currentPart = 'U-1042';

        // --- Drag to Resize Pane ---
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

        // --- JSON Syntax Highlighting ---
        function syntaxHighlight(json) {
            json = json.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
            return json.replace(/("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g, function (match) {
                let cls = 'json-number';
                if (/^"/.test(match)) { cls = /:$/.test(match) ? 'json-key' : 'json-string'; } 
                else if (/true|false/.test(match)) { cls = 'json-boolean'; }
                return '<span class="' + cls + '">' + match + '</span>';
            });
        }

        function formatMarkdown(text) {
            return text.replace(/\*\*(.*?)\*\*/g, '<b>$1</b>').replace(/`(.*?)`/g, '<code style="background:rgba(0,0,0,0.3); padding:2px 4px; border-radius:4px; font-family:monospace;">$1</code>').replace(/\n/g, '<br>');
        }

        // --- Modal Logic ---
        function openModal() { document.getElementById('modal').classList.add('show'); }
        function closeModal() { document.getElementById('modal').classList.remove('show'); }

        function toggleKeyField() {
            const val = document.getElementById('sel-provider').value;
            const box = document.getElementById('key-box');
            const mod = document.getElementById('inp-model');
            const keyLbl = document.getElementById('lbl-key');
            const keyInp = document.getElementById('inp-key');
            
            box.style.display = (val !== 'fallback') ? 'block' : 'none';
            if(val === 'ollama') {
                keyLbl.style.display = 'none'; keyInp.style.display = 'none';
                if(!mod.value || mod.value.includes('gpt')) mod.value = 'llama3.1';
            } else {
                keyLbl.style.display = 'block'; keyInp.style.display = 'block';
                if(val === 'groq' && (!mod.value || mod.value === 'llama3.1')) mod.value = 'openai/gpt-oss-120b';
                if(val === 'openai' && (!mod.value || mod.value === 'llama3.1')) mod.value = 'gpt-4o-mini';
            }
        }

        async function loadConfigStatus() {
            const r = await fetch('/api/settings');
            const d = await r.json();
            document.getElementById('sel-provider').value = d.provider;
            document.getElementById('inp-model').value = d.model;
            document.getElementById('llm-badge').innerHTML = `Modus: <b style="color:#fff">${d.provider.toUpperCase()}</b>`;
            
            const dot = document.getElementById('status-dot');
            if(d.provider !== 'fallback') { dot.style.background = '#3b82f6'; dot.style.boxShadow = '0 0 8px #3b82f6'; } 
            else { dot.style.background = '#f59e0b'; dot.style.boxShadow = '0 0 8px #f59e0b'; }
            toggleKeyField();
        }

        async function saveConfig() {
            const p = document.getElementById('sel-provider').value;
            const m = document.getElementById('inp-model').value;
            const k = document.getElementById('inp-key').value;
            await fetch('/api/settings', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({provider: p, model_name: m, api_key: k}) });
            closeModal();
            document.getElementById('inp-key').value = '';
            loadConfigStatus();
            
            appendBotMsg(`⚙️ Konfiguration gespeichert. Provider: <b>${p.toUpperCase()}</b> | Modell: <b>${m}</b>. Lass uns loslegen!`);
        }

        // --- Data Fetching & Chat ---
        async function loadDPP(partId) {
            currentPart = partId;
            const r = await fetch('/api/dpp/' + partId);
            const d = await r.json();
            if (d.summaryKpis) {
                document.getElementById('kpi-part').textContent = `${d.summaryKpis.partId} | ${d.summaryKpis.batchCharg}`;
                const st = document.getElementById('kpi-status');
                if(d.summaryKpis.dmpCompliant) { st.textContent = '✅ OK'; st.className = 'kpi-val success'; } 
                else { st.textContent = '❌ FAIL'; st.className = 'kpi-val error'; }
            }
            document.getElementById('json-view').innerHTML = syntaxHighlight(JSON.stringify(d, null, 2));
        }

        function appendUserMsg(text) {
            const chat = document.getElementById('chat');
            chat.innerHTML += `<div class="msg-wrapper user"><div class="avatar user-av">👤</div><div class="msg user">${formatMarkdown(text)}</div></div>`;
            chat.scrollTop = chat.scrollHeight;
        }

        function appendBotMsg(text, toolStr = '', payload = null) {
            const chat = document.getElementById('chat');
            let toolHtml = '';
            if (toolStr && toolStr !== 'none' && toolStr !== 'error') {
                toolHtml = `<details class="drawer"><summary>🛠️ Tool Payload anzeigen (${toolStr})</summary><div class="drawer-content">${payload ? JSON.stringify(payload, null, 2) : ''}</div></details>`;
            }
            chat.innerHTML += `<div class="msg-wrapper bot"><div class="avatar bot-av">🤖</div><div class="msg bot">${formatMarkdown(text)}${toolHtml}</div></div>`;
            chat.scrollTop = chat.scrollHeight;
        }

        function sendQuick(t) { document.getElementById('inp').value = t; sendMsg(); }

        async function sendMsg() {
            const inp = document.getElementById('inp');
            const text = inp.value.trim();
            if (!text) return;
            inp.value = '';
            
            appendUserMsg(text);
            
            const r = await fetch('/api/chat', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({message: text, part_id: currentPart}) });
            const d = await r.json();
            
            appendBotMsg(d.reply, d.tool_used, d.tool_output);
            if(d.active_part && d.active_part !== currentPart) loadDPP(d.active_part);
        }

        loadDPP('U-1042');
        loadConfigStatus();
    </script>
</body>
</html>
"""

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)