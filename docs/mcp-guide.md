# MCP-Architektur & Multi-Step-KI-Agent — Erklärung fürs Team

> **Branch:** `feat/mcp-sql-multistep-agent` (basiert auf `feat/idta-aas-dummies`, lässt `main` komplett unberührt)

Dieses Dokument erklärt kurz und verständlich, wie unser **Model Context Protocol (MCP)**, der **Multi-Step-KI-Agent** und die **sichere Read-Only-SQL-Abfrage** zusammenarbeiten.

---

## 1. Warum nutzen wir MCP?

Ein Sprachmodell (z. B. Groq / OpenAI / Ollama) kennt unsere Produktionsdatenbank und unsere Eclipse-BaSyx-Verwaltungsschalen nicht auswendig.  
Das **Model Context Protocol (MCP)** ist wie ein standardisierter „USB-C-Anschluss“ für KI-Agenten:

* Unsere Backend-Logik wird in **11 klar benannte Werkzeuge (Tools)** und **1 Schema-Resource** verpackt (`mcp_server.py`).
* Das LLM entscheidet **selbstständig**, welches Tool es braucht, statt dass wir für jede mögliche Frage eine feste `if/else`-Regel programmieren müssen.
* Durch den eigenen MCP-Server auf Port **`8002`** können nicht nur unser Web-Chatbot, sondern auch externe MCP-Clients (z. B. VS Code, Cursor, Claude Desktop) direkt auf unsere AAS- und Produktionsdaten zugreifen.

---

## 2. Wie funktioniert der Multi-Step-Agent-Loop?

Früher durfte das LLM pro Frage nur **1 einziges Mal** ein Tool aufrufen. Jetzt läuft in `core_backend.py` (`ask_llm_agent`) eine **Multi-Step-Schleife (bis zu 4 Runden)**:

```mermaid
sequenceDiagram
  actor U as Nutzer / Prof
  participant UI as Web-UI (index.html)
  participant AG as KI-Agent (core_backend.py)
  participant DB as Mock-DB (mock_db_service.py)
  participant BX as Eclipse BaSyx (:8081)

  U->>UI: "Welche 3 Chargen haben die meisten Anpressdruck-Fehler?"
  UI->>AG: POST /api/chat
  AG->>DB: Schritt 1: get_db_schema()
  DB-->>AG: Tabellen & Spaltennamen
  AG->>DB: Schritt 2: query_production_db("SELECT charg, COUNT(*) ...")
  DB-->>AG: Top 3 Chargen (Read-Only, max. 50 Zeilen)
  AG->>BX: Optional Schritt 3: read_basyx_aas("CH-2610-412")
  BX-->>AG: Live AAS-Shells & Submodels
  AG-->>UI: Verständliche Antwort + ausklappbare MCP-Kette
```

Im Chat siehst du unter jeder Antwort direkt die ausklappbare **„🔗 MCP-Kette (N Schritte)“**, damit in der Präsentation live sichtbar wird, wie der Agent Schritt für Schritt gedacht hat.

---

## 3. Alle 11 MCP-Tools & 1 MCP-Resource im Überblick

Alle Tools sind sowohl im eigenständigen Server **[`mcp_server.py`](../mcp_server.py)** (Port `8002`) als auch im Chatbot-Backend **[`core_backend.py`](../core_backend.py)** registriert und unter `http://localhost:8090/api/mcp/tools` einsehbar:

| # | MCP-Tool | Aufgabe | Datenquelle |
|---|---|---|---|
| 1 | `get_db_schema` | Liefert Tabellen- & Spaltennamen der Produktions-DB | `GET /erp/schema` |
| 2 | `query_production_db(sql)` | Führt freie, sichere Read-Only-`SELECT`-Abfragen aus | `POST /erp/query` |
| 3 | `read_basyx_aas(query_id)` | Liest live echte Shells & Submodels aus Eclipse BaSyx | `GET :8081/shells` & `/submodels` |
| 4 | `get_dpp(part_id)` | Baut den IDTA-konformen Sensor-DPP inkl. BoM-Zuordnung | ERP + DMP (`aas_models.py`) |
| 5 | `get_process_window(charg)` | Liest alle DMP-Vorgaben (Ofen, Topfzeit, Anpressdruck, Haltbarkeit) | `GET /tud/aas/dmp/{charg}` |
| 6 | `compare_to_window(part_id)` | Prüft alle Grenzwerte + erkennt harmlose Decoys (Honey-Part) | ERP + DMP |
| 7 | `analyze_bonding_influences(part_id)` | Detail-Check aller 8 Ofen- & Schalen-Leim-Einflüsse | ERP + DMP |
| 8 | `trace_backward(part_id)` | Rückwärts-Tracing: Bauteil → Charge → Lieferant → DMP-Hash | ERP + DMP |
| 9 | `trace_forward(charg)` | Vorwärts-Tracing: Charge → alle anderen betroffenen Bauteile | `GET /erp/batch/{charg}/parts` |
| 10 | `get_fleet_summary()` | Gesamtstatistik über alle 5.000 Bauteile & Fehlerarten | `GET /erp/stats/summary` |
| 11 | `filter_anomalies(...)` | Gezielter SQL-Filter (Fehlerart, Charge, Temp, Druck, Topfzeit) | `GET /erp/runs/filter` |

Zusätzlich gibt es die **MCP-Resource** `supplychain://db/schema`, über die externe MCP-Clients das Datenbankschema direkt lesen können.

---

## 4. Sicherheit bei freien SQL-Abfragen (`query_production_db`)

Damit das LLM niemals Daten löschen oder verändern kann, ist `POST /erp/query` in `mock_db_service.py` **dreifach abgesichert**:
1. **Whitelist:** Nur Abfragen, die mit `SELECT` oder `WITH` starten, werden zugelassen.
2. **Blacklist:** Befehle wie `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `PRAGMA`, `ATTACH` sowie Mehrfach-Statements (`;`) werden sofort mit HTTP `400` blockiert.
3. **SQLite Read-Only-Modus + Zeilenlimit:** Die Verbindung öffnet SQLite mit `mode=ro` (echter Schreibschutz auf Betriebssystem-Ebene) und begrenzt Antworten auf maximal **50 Zeilen**.

---

## 5. Zwei-Agenten-Architektur: Kunden-Portal ↔ HTW-Intern

In der realen Lieferkette hat ein **Kunde** keinen direkten Zugriff auf interne Produktionsdatenbanken (ERP/SQL) oder Rohdaten der TU Dresden – er erhält mit der Lieferung nur den **Digitalen Produktpass (DPP)** seines Sensors und den zugehörigen **Kleber-DMP**.

Deshalb trennt `core_backend.py` strikt zwischen zwei Rollen (`role: "customer"` vs. `role: "htw"`):

```mermaid
sequenceDiagram
  actor K as Kunde
  participant UI as Web-UI (/customer)
  participant CA as Kunden-Agent (nur 2 Tools!)
  participant HA as HTW-Agent (11 MCP-Tools)
  participant DB as HTW-ERP & TU-DMP

  K->>UI: "Ist mein Sensor U-1099 wirklich in Ordnung?"
  UI->>CA: POST /api/chat (role="customer")
  CA->>CA: Tool 1: read_customer_dpp("U-1099")
  Note over CA: Kein Fehler im DPP sichtbar & kein SQL-Zugriff!
  CA->>HA: Tool 2: escalate_to_htw_agent("U-1099", Frage)
  HA->>DB: Multi-Step-Analyse (SQL / BaSyx / Charge / DMP)
  DB-->>HA: Prüfergebnis & Chargen-Abgleich
  HA-->>CA: Redigierte, kundensichere Zusammenfassung + Ticket RMA-xxx
  CA-->>UI: Antwort inkl. Eskalations-Badge an den Kunden
```

### Warum ist diese Trennung im Code so sauber gelöst?
1. **Strikte Tool-Begrenzung im Code (nicht nur im Prompt):** Der Kunden-Agent (`ask_customer_agent`) bekommt technisch **ausschließlich** zwei Werkzeuge:
   * `read_customer_dpp(part_id)`: Liest nur den gelieferten Sensor-DPP & den verknüpften Kleber-DMP.
   * `escalate_to_htw_agent(part_id, customer_question)`: Erstellt ein `RMA-xxx`-Ticket und leitet die Anfrage intern an den HTW-Agenten weiter.
2. **Kein Datenleck:** Der Kunden-Agent kann selbst bei Prompt-Injection kein SQL ausführen, weil `query_production_db` in seiner Tool-Liste schlicht nicht existiert.
3. **Eine einzige Web-App statt zwei Websites:** Über den Umschalter **`Kunden-Portal` | `HTW-Intern`** oben rechts (oder direkt per URL `http://localhost:8090/customer` in einem zweiten Browser-Tab) lassen sich beide Ansichten parallel vorführen. Alle eskalierten Anfragen sind zusätzlich unter `GET /api/escalations` einsehbar.

---

## 6. Starten & Ausprobieren (PowerShell / Terminal)

```powershell
git fetch origin
git checkout feat/mcp-sql-multistep-agent

# Optional: Groq API-Key setzen (oder in .env eintragen)
$env:GROQ_API_KEY="gsk_dein_api_key_hier"

docker compose up --build
```

### Dienste & URLs nach dem Start
| Dienst | URL | Beschreibung |
|---|---|---|
| **Web-Chatbot (HTW-Intern)** | http://localhost:8090 | Interner Experten-Agent (11 MCP-Tools) + DPP-Inspector |
| **Web-Chatbot (Kunden-Portal)** | http://localhost:8090/customer | Direkter Einstieg in die Kundenansicht (nur DPP + HTW-Eskalation) |
| **Eskalations-Log (JSON)** | http://localhost:8090/api/escalations | Alle vom Kunden-Agenten an die HTW weitergeleiteten `RMA`-Tickets |
| **Core Swagger UI (inkl. `/api/mcp/tools`)** | http://localhost:8090/docs | Alle REST- & MCP-Tool-Übersichten |
| **Standalone MCP-Server** | http://localhost:8002/mcp | Offener MCP-Endpunkt (Streamable HTTP) |
| **Eclipse BaSyx Web UI** | http://localhost:3000 | Visueller Browser für unsere 4 IDTA-Shells & 15 Submodels |
| **Eclipse BaSyx REST API** | http://localhost:8081/swagger-ui.html | Echte AAS V3.0 REST-API |

### Gute Demo-Fragen für die Präsentation
* **Kunden-Portal (`/customer`):** *„Prüfe meinen gelieferten Sensor U-1099 – gab es in der Produktion oder in der Charge ein Problem?“* *(liest DPP → kein Fehler sichtbar → automatische Eskalation an den HTW-Agenten mit `RMA`-Ticket!)*
* **Kunden-Portal (`/customer`):** *„Mein Sensor U-1042 macht Probleme, steht dazu etwas in meinem Produktpass?“* *(erkennt Ofenfehler direkt im DPP)*
* **HTW-Intern (`/`):** *„Prüfe U-1042 und schau nach, ob es in derselben Charge noch weitere Fehlerfälle gibt.“* *(Multi-Step: `compare_to_window` → `trace_forward`)*
* **HTW-Intern (`/`):** *„Analysiere alle Leim- und Schalen-Einflüsse bei U-1044 und schätze die Ursachenwahrscheinlichkeiten.“*
* **HTW-Intern (`/`):** *„Welche 3 Chargen haben in der Datenbank die meisten Fehler beim Anpressdruck oder der Topfzeit?“* *(Multi-Step: `get_db_schema` → `query_production_db`)*
* **HTW-Intern (`/`):** *„Welche Shells sind aktuell live in Eclipse BaSyx für U-1042 gespeichert?“* *(ruft `read_basyx_aas` auf)*
