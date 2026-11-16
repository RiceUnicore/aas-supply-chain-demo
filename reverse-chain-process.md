# Reverse chain: failure tracing and RMA reference process

Status: draft v0.1 (2026-11-08)
Block: 2 RMA (reverse chain), see `main-document.md`. Mirror of `forward-chain-process.md`.

## 1. What the reverse chain is

The reverse chain starts where the forward chain ends: a failure shows up at the customer. It then uses the passports and the production data to answer two questions: where does the failure come from (backward), and which other units are affected (forward from the cause).

It covers three things:
- the customer reports or asks about a failed unit
- HTW reads its own DPP and process data and decides whether the cause is in its own process
- the supplier side check for a cause in the material.  

-> The result is a list of affected units for the customer. 

Terms: "reverse chain" is a working name of this project, like "forward chain". RMA (Return Merchandise Authorization) is the customer's complaint and return process. 

## 2. The three institutions

Same institutions as in the forward chain. Their role changes: the customer becomes the starting point, HTW the investigator, and the TU a possible source of the cause. [14.10.]

```mermaid
flowchart LR
  CUS["Customer (fictional)<br/>Perspective: failure and tracing"]
  HTW["HTW Dresden<br/>Producer, last in the chain<br/>Holds DPP, process data, genealogy"]
  TU["TU Dresden<br/>Supplier<br/>Holds DMP per lot"]
  EC["Earlier supply chain<br/>Out of model"]
  CUS -. "failure report" .-> HTW
  HTW -. "suspect adhesive lot" .-> TU
  TU -. "pointer (open)" .-> EC
  TU -. "affected deliveries" .-> HTW
  HTW -. "affected units" .-> CUS
```

Legend: all arrows are information flows. The upper arrows go against the material flow, the lower ones follow it.

| Institution | Role in the reverse chain | Real or simulated |
|---|---|---|
| Customer | Detects the failure, asks for the cause, receives the affected units. Works directly on the data with the AI | Fictional |
| HTW Dresden | Reads its DPP, compares the run with the DMP window, finds all units of an affected run or lot | Real institution, simulated production |
| TU Dresden | Checks the lot and its data, names affected deliveries or refers to the earlier supply chain | Simulated in software (task G4b), real partner not yet answered |
| Earlier supply chain | Possible origin of a cause that is not in the TU data. Only a pointer, not modeled | Not modeled |

## 3. The tracing chain

### What each stage does in the reverse chain

Stages are numbered in the direction of the tracing, so the customer is stage 1.

| Stage | Institution | Role in tracing | Data held 
|---|---|---|---|
| 1 | Customer | Reports the failure or asks the agent. Receives affected units and blocks or returns them | Failed unit ID, symptom, time |
| 2 | HTW | Backward: unit to run to lot, compare with the window. Forward: run or lot to all units | DPP, genealogy (unit, run, lot), process KPIs, received DMP |
| 3 | TU | Checks the lot data. Names affected deliveries or refers to the earlier chain | DMP per lot, pointer to the earlier chain |

### The flows along the chain

| Flow | Direction 
|---|---|
| Failure report | Upstream: customer to HTW, then HTW to TU if the cause is not at HTW |
| Affected deliveries and units | Downstream: TU to HTW to customer |
| Passport reads (DPP, DMP) | Read only, along shared identifiers. DPPs are not coupled |
| Evidence (run ID, lot ID, AAS element paths) | From the data into the answer of the agent |
| Physical return of units, claims, credit | Not modeled. No source mentions them |

Out of the model: the earlier supply chain beyond the TU, and everything after the customer blocks or returns the units.

### The identifiers that link the passports

Because the DPPs are not coupled [14.10.], tracing only works if the forward chain recorded these links. [Derived]

```mermaid
flowchart LR
  U["Unit (serial number)<br/>in the HTW DPP"] -- "made in" --> R["Production run<br/>process data, quality decision"]
  R -- "used" --> L["Adhesive lot<br/>in the DMP"]
  L -. "pointer (open)" .-> E["Earlier supply chain<br/>out of model"]
```

Legend: the arrows show the backward query. The forward query walks them the other way.

### The two tracing queries

| Query | Start | Path | Result | Used in step |
|---|---|---|---|---|
| Backward | Failed unit | Unit, run, adhesive lot, DMP window. Compare run data with the window | Process deviation, material, or earlier chain | RH2, RH3 |
| Forward | Suspect run or lot | Lot, runs, units | All affected units | RH6 |


### Possible findings

| Finding | Typical condition | Path in the process |
|---|---|---|
| Cause in the HTW process | Run data outside the DMP window or the HTW tolerance, or a deviation inside the limits that still passed the quality check | RG1 yes |
| Cause in the material | Run inside the window, but the lot data in the DMP is faulty | RG1 no, RG2 yes |
| Cause in the earlier supply chain | No fault in the TU data | RG1 no, RG2 no |


## 4. The reference process (BPMN Style)

```mermaid
flowchart TB
  subgraph CUS["Customer (fictional)"]
    RK1(("Failure detected in the field")) --> RK2["Collect failure data: unit ID, symptom, time"]
    RK2 --> RK3["Report failure to HTW (RMA request)"]
    RK4(("Affected units received")) --> RK5["Block and return affected units"]
    RK5 --> RK6((("Case closed")))
  end

  subgraph HTW["HTW Dresden: producer, last in the chain"]
    RH1(("Failure report received")) --> RH2["Read DPP of the failed unit: run, adhesive lot, quality decision"]
    RH2 --> RH3["Compare run data with the DMP process window"]
    RH3 --> RG1{"Cause in HTW process?"}
    RG1 -- no --> RH4["Notify TU with the adhesive lot ID"]
    RH4 --> RH5(("TU answer received"))
    RH5 --> RG2{"TU names affected deliveries?"}
    RG2 -- no --> RH9((("Cause in earlier supply chain")))
    RG1 -- yes --> RM{" "}
    RG2 -- yes --> RM
    RM --> RH6["Find all units of the affected run or adhesive lot"]
    RH6 --> RH7["Send affected units to customer"]
    RH7 --> RH8((("Result sent")))
  end

  subgraph TUD["TU Dresden: supplier"]
    RT1(("Notification received")) --> RT2["Investigate the adhesive lot: DMP data, origin"]
    RT2 --> RTG{"Cause in TU data?"}
    RTG -- yes --> RT3["Determine affected deliveries"]
    RT3 --> RT4["Send affected deliveries to HTW"]
    RT4 --> RT5((("Answer sent: cause found")))
    RTG -- no --> RT6["Report: no cause in TU data, see earlier supply chain"]
    RT6 --> RT7((("Answer sent: no cause")))
  end

  RK3 -. failure report .-> RH1
  RH4 -. adhesive lot ID .-> RT1
  RT4 -. affected deliveries .-> RH5
  RT6 -. no cause in TU data .-> RH5
  RH7 -. affected units .-> RK4

  classDef ai fill:#dbeafe,stroke:#2563eb,color:#111;
  classDef out stroke:#888,stroke-dasharray:5 4,color:#444;
  class RH2,RH3,RG1,RH6 ai;
  class RK3,RH1,RH7,RK4,RH4,RH5,RG2,RT1,RT2,RTG,RT3,RT4,RT5,RT6,RT7 out;
```

Legend: dotted arrows between lanes are message flows. Blue steps are done by the tracing agent in the demonstrator. Dashed steps are communication or work that the demonstrator leaves out, or whose scope is open (section 5). Plain steps are reference only or on the customer side.


### What the forward chain must have recorded

A missing forward-chain element is a missing tracing element. [main-document §7]

| Reverse step | Needs from the forward chain | Forward step (`forward-chain-process.md`) |
|---|---|---|
| RH2 | DPP of the unit with run ID and adhesive lot ID | H11, H12 |
| RH2 | Link unit, run, lot (genealogy) | Not a step of its own. [Gesamtprozess] has "Charge, Seriennummer, Zeit speichern". Proposal: make it part of H11 or a new step after H10 |
| RH3 | Process window from the DMP | H4, H5 |
| RH3 | Process data and run KPIs | H9 |
| RH3 | Quality decision (a deviation inside the limits passed) | H10, G1 |
| RT2 | DMP per lot, with pointer to the earlier chain | T3, T4 |

## 5. Scope in the demonstrator

| Part | In or out | Origin |
|---|---|---|
| Customer asks the AI about a failed unit, works directly on the data | In | [14.10.], [Stack §6.2] |
| Backward query, window comparison, forward query (RH2, RH3, RG1, RH6) | In, done by the agent | [Derived], [Stack §8] |
| Answer with evidence: run ID, lot ID, AAS element paths | In | [Stack §6.2] |
| Communication between HTW and the customer (RK3, RH1, RH7, RK4) | Out | [14.10.] |
| TU investigation as its own process (RH4, RH5, RG2, RT1 to RT7) | Open. Either the agent reads the DMP, or the TU answers by message | Q8 |
| Physical return, claims, credit | Out | [Derived] |
| Earlier supply chain beyond the TU | Out, pointer only | [14.10.] |
| Coupling of the DPPs | Out | [14.10.] |

Complexity: medium in the demonstrator, higher complexity (more tiers, DPP coupling) as outlook. [14.10.] |
