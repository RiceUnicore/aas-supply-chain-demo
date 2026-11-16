# Forward chain: institutions, value chain and procurement process

Status: draft v0.3 (2026-10-27)
Block: 1 Procurement (forward chain), see `main-document.md
orogin: main-document.md

## 1. What the forward chain is
Terms: "forward chain" and "reverse chain" are working names of this project. They descipe the flow of information along or against the supply chain.

The forward chain is the normal operation of the supply chain before any failure occurs. It covers three things: 
- the supplier provides a material with a passport (DMP)
- the producer buys the material, uses its data to run production
- the producer delivers a product with its own passport (DPP) to the customer


## 2. The three institutions

The three perspectives come from the 14.10. notes: TU leads to the DPP, HTW to production with the new HTW DPP, and the customer to the failure and tracing. [14.10.]

```mermaid
flowchart LR
  TU["TU Dresden<br/>Supplier, process industry<br/>Perspective: creates the passport"]
  HTW["HTW Dresden<br/>Producer, discrete manufacturing<br/>Perspective: produces, creates the DPP"]
  CUS["Customer (fictional)<br/>User of the product<br/>Perspective: failure and tracing"]
  TU == "adhesive" ==> HTW
  HTW == "product" ==> CUS
  HTW -. "request (scope open)" .-> TU
  TU -. "DMP" .-> HTW
  HTW -. "DPP" .-> CUS
```

Legend: thick arrows are the material flow, dotted arrows are information flows.

| Institution | Role | Domain | Real or simulated | 
|---|---|---|---|
| TU Dresden | Supplier of the adhesive and its passport | Process industry (chemistry) | Real partner, asked for data (no answer yet). The task says the process industry is simulated in software |
| HTW Dresden | Producer, last producer in the chain | Discrete manufacturing | Real institution with a testbed. Production equipment is simulated (Jumi handling unit, oven) |
| Customer | User of the HTW product, source of the failure | Not specified | Fictional, End of Product | 


## 3. The value chain

The chain is a supply chain (Lieferkette) of three stages. The task calls it "Wertschöpfungskette" [Task T3].

Model scope: a linear chain of three institutions. The task speaks more generally of "Wertschöpfungsnetzwerken". [Task G6]

### What each stage adds

| Stage | Institution | Value added | Material in, out | Information in, out |
|---|---|---|---|---|
| 1 | TU Dresden | Configures a material with defined technical and qualitative properties, and documents origin, sustainability and traceability [Task T4, T6] | raw materials (not modeled), adhesive | request, DMP |
| 2 | HTW Dresden | Uses the adhesive in a production process within material-defined limits and builds the product [Task T9, T10] | adhesive, product | DMP, then process data, then DPP |
| 3 | Customer | Uses the product, where the value is realized | product, none | DPP (and, in a failure, the tracing) |

### The flows along the chain

| Flow | Direction | Origin |
|---|---|---|
| Material (adhesive, then product) | Downstream, TU to HTW to customer | [Task T4, T6], [Derived] |
| Request for the material | Upstream, HTW to TU. Whether it is part of the demonstrator is open | [Task T5] |
| Passports (DMP, then DPP) | Downstream, with the material | [Task T6], [Slides] |
| Process data | Inside HTW, from the simulated production into the DPP | [Slides] |
| Money, orders, contracts | Not modeled. No source mentions them | [Derived] |

Out of the model: suppliers before TU, and the use after the customer (recycling and reuse appear only as data in the passport, [Task T8]). The 14.10. notes confirm that earlier stages exist: if no fault is in the TU data, the answer refers to the earlier supply chain.

### What the passports contain

| Passport | Created by | Content |
|---|---|---|
| DMP | TU | "Material-, Nachhaltigkeits- und Rückverfolgbarkeitsinformationen"; material-dependent limits such as processing temperature, cure time, humidity, storage and safety requirements; circular-economy data (open) |
| DPP | HTW | Created "aus den Daten und Prozessinformationen" of the production. Likely content: product ID, material lot reference, process parameters with timestamps, quality result |

The DPPs are not coupled or linked. [14.10.] A link between the DMP and the DPP therefore needs shared identifiers, such as the adhesive lot ID. [Derived]

## 4. The procurement and production process (BPMN Style)


```mermaid
flowchart TB
  subgraph HTW["HTW Dresden: producer, discrete manufacturing"]
    H1(("Material needed")) --> H2["Create material request (AAS data model)"]
    H2 --> H3(("Adhesive and DMP received"))
    H3 --> H4["Import DMP data into ERP and MES"]
    H4 --> H5["Derive process window, plan production"]
    H5 --> H6["Heat and mix adhesive"]
    H6 --> H7["Process: control temperature"]
    H7 --> H8["Cure and store"]
    H8 --> H9["Collect process data (Influx)"]
    H9 --> H10["Quality check"]
    H10 --> G1{"Within limits?"}
    G1 -- no --> X1((("Scrap or rework")))
    G1 -- yes --> H11["Create DPP (AAS) from material and process data"]
    H11 --> H12["Store and serve DPP (AAS server)"]
    H12 --> H13["Deliver product with DPP"]
    H13 --> H14((("Product delivered")))
  end

  subgraph TUD["TU Dresden: supplier, process industry"]
    T1(("Request received")) --> T2["Configure material formulation"]
    T2 --> T3["Create DMP (AAS): material, sustainability, traceability"]
    T3 --> T4["Store and serve DMP (AAS server)"]
    T4 --> T5["Deliver adhesive and DMP"]
    T5 --> T6((("Material delivered")))
  end

  subgraph CUS["Customer (fictional)"]
    K1(("Product with DPP received")) --> K2["Use product in the field"]
    K2 --> K3((("Continues in RMA process")))
  end

  H2 -. request .-> T1
  T5 -. adhesive and DMP .-> H3
  H13 -. product and DPP .-> K1
```

