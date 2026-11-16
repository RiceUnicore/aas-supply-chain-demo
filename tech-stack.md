# Tech stack: AAS supply chain demonstrator

Status: draft v0.2 (2026-11-09), for team discussion
Purpose: What we build, what each part is made of, and how it runs.
Reading guide: Two zones run as containers (TUD = supplier, HTWD = producer). The customer is a browser using the UI hosted by HTWD.

## 1. Overview

```mermaid
flowchart TB
  CUS(("Customer<br/>browser, no container"))
  LLM["LLM provider<br/>hosted API or local model"]

  subgraph HTWD["Zone HTWD: producer"]
    WEB["web<br/>customer UI + chat"]
    AG["agent<br/>chatbot"]
    CORE["core<br/>MES logic, DPP builder, trace API"]
    ERP["erp<br/>SAP CAP, OData"]
    SIM["plant-sim<br/>oven + handling unit"]
    INF[("influx<br/>process data")]
    HAAS["htw-aas<br/>serves DPPs"]
  end

  subgraph TUD["Zone TUD: supplier"]
    TSEED["tud-seed<br/>mock DMP generator"]
    TAAS["tud-aas<br/>serves DMPs"]
  end

  CUS --> WEB
  WEB --> CORE
  WEB --> AG
  AG -- "tools" --> CORE
  AG --> LLM
  CORE -- "AAS REST" --> TAAS
  TSEED --> TAAS
  CORE <-- "OData" --> ERP
  SIM --"pregenerates"--> INF
  CORE --> INF
  CORE -- "publish DPP" --> HAAS
```

## 2. Containers

| Zone | Container? | Why |
|---|---|---|
| TUD | Yes, as a stub | The TU has not sent data yet. The stub offers the same interface, so the real TU can replace it later. |
| HTWD | Yes, one container per system | Shows real system boundaries and keeps HTWD isolated. Hosts the customer UI as well. |
| Customer | No | The customer is a role with a login and a restricted view in the HTWD web UI. There is no customer system to run. |

## 3. Components

ERP is the source of truth. The AAS servers only publish a copy of its data.

| Component | Zone | Tech | Job |
|---|---|---|---|
| web | HTWD | React + TypeScript | Customer UI, chat, chain visualization. Only public entry |
| agent | HTWD | Python, LLM, MCP | Answers the customer's questions using tools |
| core | HTWD | Python, FastAPI | Reads the DMP, derives the process window, checks the run, builds the DPP, offers the trace API |
| erp | HTWD | SAP CAP (Node.js), OData, Postgres | Stores materials, lots, orders, runs, units |
| plant-sim | HTWD | Python | Simulates oven and handling unit, creates fault cases |
| influx | HTWD | InfluxDB | Process data (time series) |
| htw-aas | HTWD | Eclipse BaSyx | Serves the HTWD DPPs |
| tud-aas | TUD | Eclipse BaSyx | Serves the DMPs |
| tud-seed | TUD | Python | Generates mock DMPs |

## 4. How it works

Normal production (forward chain):

1. TUD offers an adhesive lot with its DMP.
2. `core` fetches the DMP over AAS REST and stores the lot and a copy of the DMP in the ERP.
3. `core` derives the process window (allowed temperature and time) and starts a run in `plant-sim`.
4. `plant-sim` writes process data to Influx. `core` checks it against the window and saves the result in the ERP.
5. `core` builds the product's DPP from ERP and Influx data and publishes it to `htw-aas`.

Field failure (reverse chain):

1. The customer opens the UI and asks the chatbot why a unit failed.
2. `agent` calls `core` tools to look up the unit's DPP, run, lot and DMP window.
3. The answer names the run, the lot and the deviation that caused the failure.

## 5. Deployment

HTWD hosted ERP. On Prem Deployment?

## 6. Open questions

| ID | Question | Who decides |
|---|---|---|
| Q12 | Is a real SAP system with OData available, or do we mock it? | Supervisors |
| Q13 | Does the TU offer its DMPs through a REST API, or only as files? | Paul, team |
| Q14 | Where does the demo run (laptop, HTW VM, hosted)? | Supervisors, team |
| Q15 | where does the cause – error mapping happen? | Team |

## Related files

- `main-document.md`: project overview, blocks, open questions Q1 to Q11
- `tech-stack-details.md`: the full v0.1 proposal (principles, system of record, AAS model, agent, deployment options, phases, risks)
