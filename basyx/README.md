# BaSyx sandbox (PS02)

A local Eclipse BaSyx v2 stack to get a feel for AAS servers before we decide on the runtime (open point Q4). It comes preloaded with two toy passports from our use case.

Status: sandbox, tested 2026-10-28. Not the demonstrator architecture.

## Start

Needs Docker Desktop running.

```bash
cd ~/htw/projectseminar/basyx
docker compose up -d --wait     # first run pulls a few GB of images (Java/Spring Boot), then 1 to 2 minutes until all are healthy
./scripts/try-it.sh             # REST walkthrough with curl
```

Then open:

| What | URL |
|---|---|
| AAS Web UI | http://localhost:3000 |
| Swagger UI (try every API call in the browser) | http://localhost:8081/swagger-ui/index.html |
| AAS Registry | http://localhost:8082/shell-descriptors |
| Submodel Registry | http://localhost:8083/submodel-descriptors |

Stop with `docker compose down`. Logs: `docker compose logs -f aas-env`.

## What runs

```mermaid
flowchart LR
  UI["AAS Web UI :3000"] --> ENV
  UI --> REG
  UI --> SREG
  UI --> DISC
  subgraph ENV["AAS Environment :8081"]
    R1["AAS Repository"]
    R2["Submodel Repository"]
    R3["Concept Description Repository"]
  end
  ENV -- "auto-registers" --> REG["AAS Registry :8082"]
  ENV -- "auto-registers" --> SREG["Submodel Registry :8083"]
  ENV -- "assetId -> AAS id" --> DISC["AAS Discovery :8084"]
  FILES[("./aas/*.json")] -- "loaded at startup" --> ENV
```

- **AAS Environment**: stores and serves the shells and submodels (the actual passport data).
- **Registries**: the "phone book". They only store where a shell or submodel lives (endpoint URL), not the data. In a real cross-company setup, TU and HTW would each run their own environment and find each other through registries.
- **Discovery**: maps an asset ID (for example the adhesive lot) to the AAS ID that describes it.

Everything is **in-memory**. A restart wipes whatever you uploaded or changed; the files in `./aas` are reloaded every start.

Versions are pinned (BaSyx Java `2.0.0-milestone-15`, Web UI `v2-261013`), because the `SNAPSHOT` tags change daily.

## The sample passports

| File | AAS | Submodels |
|---|---|---|
| `aas/01_tud_adhesive_dmp.json` | DMP of adhesive lot `TUD-ADH-2026-0042` (TU) | Nameplate, ProcessingRequirements (before/processing/after, storage, safety), Traceability, Sustainability |
| `aas/02_htw_product_dpp.json` | DPP of unit `HTW-PRD-000117` (HTW) | Nameplate, UsedMaterials, ProductionProcess, QualityInspection |

All values are made up. They are built so the RMA story already has something to find:

- The DPP references the DMP only through the **lot ID** (plus a ReferenceElement). The passports are not coupled, as decided on 14.10.
- The DMP allows a cure temperature of **75 to 85 °C**; the DPP records **72.4 °C**. The unit was still released because it was not in the strength-test sample (answer to "why is it not filtered out earlier?").

Submodels whose semantic ID starts with `urn:htwd:ps02:` are placeholders of ours, not IDTA templates. Nameplate uses the IDTA ID but only a few of its fields. Units sit in a `Unit` qualifier as a shortcut; the proper way is ConceptDescriptions or ECLASS IRDIs.

To change the data, edit `scripts/generate_sample_aas.py`, run `python3 scripts/generate_sample_aas.py`, then `docker compose restart aas-env`. You can also drop any `.json`, `.xml` or `.aasx` (for example from AASX Package Explorer) into `./aas`, or upload it in the Web UI.

## Things worth trying

1. In the Web UI, open the product, then `UsedMaterials > Adhesive`. `LotId` and the `MaterialPassport` reference are the only link to the DMP; switch to the adhesive shell and compare `ProcessingRequirements > AfterProcessing` with `ProductionProcess > Curing`.
2. Swagger UI: `GET /submodels/{id}/submodel-elements/{path}/$value`. IDs in URLs must be **base64url without padding**. This catches everyone at first; `try-it.sh` has a `b64` helper.
3. `PATCH .../$value` to change a measured value. This is how the oven simulation or the MES could write process data into the DPP.
4. The "Visualization" and "UML" tabs in the UI.
5. Upload an IDTA template (e.g. Digital Nameplate, Carbon Footprint from https://github.com/admin-shell-io/submodel-templates) and compare it with our placeholders.

## Gotchas

- Numeric property values come back as strings in `$value` (`"72.4"`); Range min/max come back as numbers.
- The UI calls the APIs straight from your browser. That is why all URLs in `docker-compose.yml` say `localhost` and CORS is open (`*`). Do not expose this as it is.
- `/upload` answers `406` with curl when the Accept header doesn't match, but the file is still imported. The UI upload is easier.
- Port clash? Change the left-hand port in `docker-compose.yml` and the matching URLs in the `aas-web-ui` environment and `basyx.externalurl`.

## Possible next steps

- **Two infrastructures**: one BaSyx stack for TU (supplier) and one for HTW (producer). The Web UI can switch between several infrastructures (see `examples/MultiInfrastructure` in the basyx-aas-web-ui repo). That would make the cross-domain exchange visible and inform Q4.
- **Persistence**: switch `basyx.backend` to `MongoDB` and add a mongo service (see `examples/BaSyxMinimal` in basyx-java-server-sdk).
- **MQTT events**: BaSyx can publish every change to MQTT, which could feed the visualization (G5) or the AI side.
- **AI access (Q5)**: the REST API above is all an MCP server would need to wrap for the tracing chatbot.

## Sources

- BaSyx Java server SDK, examples/BaSyxMinimal: https://github.com/eclipse-basyx/basyx-java-server-sdk
- BaSyx AAS Web UI: https://github.com/eclipse-basyx/basyx-aas-web-ui
- Docker images: https://hub.docker.com/u/eclipsebasyx
