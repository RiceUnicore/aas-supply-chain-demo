"""
mcp_server.py - Eigenständiger MCP-Server (Model Context Protocol, JSON-RPC 2.0 über HTTP)
für unseren AAS Supply Chain Demonstrator.

Warum so aufgebaut?
- Implementiert das offizielle MCP-Protokoll (Streamable HTTP unter `POST /mcp`)
  sauber direkt mit FastAPI/Uvicorn — dadurch gibt es keine Versionskonflikte
  zwischen `mcp` SDK v1 und v2.
- Unterstützt alle wichtigen MCP-Methoden:
    * `initialize`
    * `tools/list`
    * `tools/call`
    * `resources/list`
    * `resources/read` (`supplychain://db/schema`)
- Zusätzlich kannst du im Browser einfach `http://localhost:8002` oder
  `http://localhost:8002/docs` öffnen und alle 11 MCP-Tools direkt sehen!
"""

import json
import os
from typing import Any, Dict

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

# Wir nutzen die fertigen Tool-Funktionen aus core_backend.py (keine doppelte Logik!)
from core_backend import (
    AGENT_TOOLS_SCHEMA,
    run_tool_by_name,
    tool_get_db_schema,
)

MCP_HOST = os.getenv("MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("MCP_PORT", "8002"))

app = FastAPI(
    title="HTW AAS Supply Chain MCP Server",
    description="Model Context Protocol (MCP) Server für AAS/BaSyx & Read-Only-SQL-Abfragen",
    version="2.0.0",
)


def get_mcp_tool_definitions() -> list:
    """Wandelt unser Tool-Schema in das offizielle MCP `tools/list`-Format um."""
    mcp_tools = []
    for entry in AGENT_TOOLS_SCHEMA:
        fn = entry["function"]
        mcp_tools.append({
            "name": fn["name"],
            "description": fn["description"],
            "inputSchema": fn["parameters"],
        })
    return mcp_tools


# ==============================================================================
# 1. BROWSER-FREUNDLICHE STATUS- & ÜBERSICHTS-ENDPUNKTE
# ==============================================================================

@app.get("/")
def mcp_info():
    """Kurze Status-Übersicht, wenn man http://localhost:8002 im Browser öffnet."""
    return {
        "server": "HTW-AAS-SupplyChain-MCP",
        "protocol": "Model Context Protocol (JSON-RPC 2.0 / Streamable HTTP)",
        "mcp_endpoint": "/mcp",
        "tools_count": len(AGENT_TOOLS_SCHEMA),
        "resources": ["supplychain://db/schema"],
        "status": "online",
    }


@app.get("/tools")
def list_tools_rest():
    """Zeigt alle 11 MCP-Tools übersichtlich als JSON."""
    return {"tools": get_mcp_tool_definitions()}


# ==============================================================================
# 2. OFFIZIELLER MCP STREAMABLE-HTTP ENDPUNKT (POST /mcp)
# ==============================================================================

@app.post("/mcp")
async def mcp_jsonrpc_endpoint(request: Request):
    """Verarbeitet MCP JSON-RPC 2.0 Anfragen (initialize, tools/list, tools/call, resources/*)."""
    try:
        body: Dict[str, Any] = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Ungültiges JSON"}},
        )

    req_id = body.get("id")
    method = body.get("method", "")
    params = body.get("params") or {}

    # 1) Handshake beim Verbinden eines MCP-Clients
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2025-03-26",
                "serverInfo": {"name": "HTW-AAS-SupplyChain-MCP", "version": "2.0.0"},
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
            },
        }

    # Benachrichtigungen (ohne Antwort-ID) einfach mit 202 bestätigen
    if method.startswith("notifications/"):
        return JSONResponse(status_code=202, content={"status": "accepted"})

    # 2) Liste aller 11 MCP-Tools zurückgeben
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": get_mcp_tool_definitions()},
        }

    # 3) Ein bestimmtes MCP-Tool ausführen
    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        output = run_tool_by_name(tool_name, tool_args, default_part="U-1042")
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [
                    {"type": "text", "text": json.dumps(output, indent=2, ensure_ascii=False)}
                ],
                "isError": "error" in output,
            },
        }

    # 4) Liste der MCP-Resources (Datenbankschema)
    if method == "resources/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "resources": [
                    {
                        "uri": "supplychain://db/schema",
                        "name": "Produktionsdatenbank-Schema",
                        "description": "Tabellen- und Spaltenübersicht für sichere Read-Only-SQL-Abfragen",
                        "mimeType": "application/json",
                    }
                ]
            },
        }

    # 5) Inhalt einer MCP-Resource lesen
    if method == "resources/read":
        uri = params.get("uri", "")
        if uri == "supplychain://db/schema":
            schema_json = json.dumps(tool_get_db_schema(), indent=2, ensure_ascii=False)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "contents": [{"uri": uri, "mimeType": "application/json", "text": schema_json}]
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32602, "message": f"Unbekannte Resource: {uri}"},
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Unbekannte MCP-Methode: {method}"},
    }


if __name__ == "__main__":
    print(f"[mcp-server] Starte HTW-AAS-SupplyChain-MCP auf http://{MCP_HOST}:{MCP_PORT}/mcp ...")
    uvicorn.run(app, host=MCP_HOST, port=MCP_PORT)
