"""
mcp_server.py - Eigenständiger MCP-Server (Model Context Protocol) für unseren AAS-Demonstrator.

Warum ein eigener MCP-Server?
- Statt dass ein KI-Agent Datenbank- und AAS-Aufrufe hart einkodiert, stellt dieser Server
  alle 11 Werkzeuge (Tools) und das Datenbankschema (Resource) über den offenen
  MCP-Standard bereit.
- Externe MCP-Clients (z. B. Claude Desktop, VS Code, Cursor oder ein eigener Agent)
  können sich direkt mit `http://localhost:8002/mcp` (Streamable HTTP) verbinden.

Starten:
  python mcp_server.py
  (oder automatisch über `docker compose up --build` im Service `mcp-server`)
"""

import json
import os

from mcp.server.fastmcp import FastMCP

# Wir importieren die fertigen Tool-Funktionen aus core_backend.py,
# damit keine Logik doppelt gepflegt werden muss.
from core_backend import (
    tool_analyze_bonding_influences,
    tool_compare_to_window,
    tool_filter_anomalies,
    tool_get_db_schema,
    tool_get_dpp,
    tool_get_fleet_summary,
    tool_get_process_window,
    tool_query_production_db,
    tool_read_basyx_aas,
    tool_trace_backward,
    tool_trace_forward,
)

MCP_HOST = os.getenv("MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("MCP_PORT", "8002"))

mcp = FastMCP(
    name="HTW-AAS-SupplyChain-MCP",
    host=MCP_HOST,
    port=MCP_PORT,
)


# ==============================================================================
# 1. MCP-RESOURCE (Schreibgeschützte Metadaten für das LLM)
# ==============================================================================

@mcp.resource("supplychain://db/schema")
def resource_db_schema() -> str:
    """Stellt das SQLite-Tabellenschema als lesbare MCP-Resource bereit."""
    return json.dumps(tool_get_db_schema(), indent=2, ensure_ascii=False)


# ==============================================================================
# 2. MCP-TOOLS (11 Werkzeuge für Datenbank, AAS/BaSyx & Traceability)
# ==============================================================================

@mcp.tool()
def get_db_schema() -> dict:
    """Gibt alle Tabellen und Spalten der Produktionsdatenbank zurück (vor SQL-Abfragen aufrufen)."""
    return tool_get_db_schema()


@mcp.tool()
def query_production_db(sql: str) -> dict:
    """Führt eine sichere Read-Only-SELECT-Abfrage auf der SQLite-Datenbank aus (max. 50 Zeilen)."""
    return tool_query_production_db(sql)


@mcp.tool()
def read_basyx_aas(query_id: str = "U-1042") -> dict:
    """Liest live die echten Shells und Submodels aus Eclipse BaSyx (:8081)."""
    return tool_read_basyx_aas(query_id)


@mcp.tool()
def get_dpp(part_id: str) -> dict:
    """Liefert den vollständigen IDTA-konformen Sensor-DPP inkl. BoM-Zuordnung (IDTA 02011)."""
    return tool_get_dpp(part_id)


@mcp.tool()
def get_process_window(charg: str = "CH-2610-412") -> dict:
    """Liest alle DMP-Vorgaben einer Klebstoff-Charge (Ofen, Topfzeit, Anpressdruck, Klebespalt, Haltbarkeit)."""
    return tool_get_process_window(charg)


@mcp.tool()
def compare_to_window(part_id: str) -> dict:
    """Prüft ein Bauteil gegen alle DMP- und Schalen-Leim-Grenzwerte (inkl. Decoy-Erkennung)."""
    return tool_compare_to_window(part_id)


@mcp.tool()
def analyze_bonding_influences(part_id: str) -> dict:
    """Analysiert gezielt alle Einflüsse beim Leimen der Gehäuseschalen und dem Leim."""
    return tool_analyze_bonding_influences(part_id)


@mcp.tool()
def trace_backward(part_id: str) -> dict:
    """Rückwärts-Tracing: Bauteil -> Klebstoff-Charge -> Lieferant -> DMP-Snapshot-Hash."""
    return tool_trace_backward(part_id)


@mcp.tool()
def trace_forward(charg: str = "CH-2610-412") -> dict:
    """Vorwärts-Tracing: Findet alle weiteren betroffenen Bauteile aus derselben Klebstoff-Charge."""
    return tool_trace_forward(charg)


@mcp.tool()
def get_fleet_summary() -> dict:
    """Gibt eine Gesamtstatistik über alle 5.000 produzierten Bauteile und Fehlerarten zurück."""
    return tool_get_fleet_summary()


@mcp.tool()
def filter_anomalies(
    anomaly_type: str = "",
    charg: str = "",
    min_temp_below: float = 0.0,
    max_temp_above: float = 0.0,
    max_pressure_below: float = 0.0,
    pot_life_above: int = 0,
    limit: int = 10,
) -> dict:
    """Filtert Bauteile gezielt nach Fehlerart, Charge, Temperatur, Anpressdruck oder Topfzeit."""
    return tool_filter_anomalies(
        anomaly_type=anomaly_type,
        charg=charg,
        min_temp_below=min_temp_below,
        max_temp_above=max_temp_above,
        max_pressure_below=max_pressure_below,
        pot_life_above=pot_life_above,
        limit=limit,
    )


if __name__ == "__main__":
    print(f"[mcp-server] Starte HTW-AAS-SupplyChain-MCP auf http://{MCP_HOST}:{MCP_PORT} ...")
    try:
        # MCP 2.x Standard: Streamable HTTP (/mcp)
        mcp.run(transport="streamable-http")
    except Exception:
        # Fallback für ältere mcp-Versionen: SSE (/sse)
        mcp.run(transport="sse")
