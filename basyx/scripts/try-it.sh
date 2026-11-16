#!/usr/bin/env bash
# Walks through the BaSyx REST API (AAS Part 2, V3) with the two sample passports.
# Run after `docker compose up -d`:   ./scripts/try-it.sh
set -euo pipefail

ENV=http://localhost:8081
REG=http://localhost:8082
DISC=http://localhost:8084

# AAS V3 rule: identifiers in URLs are base64url-encoded, without padding
b64() { printf '%s' "$1" | base64 | tr -d '\n=' | tr '+/' '-_'; }
pretty() { if command -v python3 >/dev/null; then python3 -m json.tool; else cat; fi; }
step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }

DMP_PROC_SM="urn:tud:sm:adhesive:TUD-ADH-2026-0042:processing"
DPP_PROC_SM="urn:htwd:sm:product:HTW-PRD-000117:process"
DPP_MAT_SM="urn:htwd:sm:product:HTW-PRD-000117:materials"

step "1. Which shells are in the repository?"
curl -s "$ENV/shells" | pretty | grep -E '"(idShort|id)"' | grep -v '"value"'

step "2. Registry: where does each shell live? (this is what another company would query)"
curl -s "$REG/shell-descriptors" | pretty | grep -E '"(idShort|href)"'

step "3. Discovery: which shell belongs to the adhesive lot asset?"
curl -s "$DISC/lookup/shells?assetIds=$(b64 '{"name":"globalAssetId","value":"urn:tud:asset:adhesive:lot:TUD-ADH-2026-0042"}')" | pretty

step "4. DPP: which adhesive lot went into unit HTW-PRD-000117?"
curl -s "$ENV/submodels/$(b64 "$DPP_MAT_SM")/submodel-elements/Adhesive/\$value" | pretty

step "5. DMP: allowed cure temperature for that lot (ValueOnly view via \$value)"
curl -s "$ENV/submodels/$(b64 "$DMP_PROC_SM")/submodel-elements/AfterProcessing.CureTemperature/\$value" | pretty

step "6. DPP: measured cure temperature"
curl -s "$ENV/submodels/$(b64 "$DPP_PROC_SM")/submodel-elements/Curing.MeasuredCureTemperature/\$value"; echo
echo "   -> 72.4 is below the 75-85 window. That is the kind of finding the RMA tracing should surface."

step "7. Write: the (simulated) oven reports a new value"
curl -s -o /dev/null -w "   PATCH status %{http_code}\n" -X PATCH \
  -H 'Content-Type: application/json' -d '"73.0"' \
  "$ENV/submodels/$(b64 "$DPP_PROC_SM")/submodel-elements/Curing.MeasuredCureTemperature/\$value"
printf '   now: '; curl -s "$ENV/submodels/$(b64 "$DPP_PROC_SM")/submodel-elements/Curing.MeasuredCureTemperature/\$value"; echo
curl -s -o /dev/null -X PATCH -H 'Content-Type: application/json' -d '"72.4"' \
  "$ENV/submodels/$(b64 "$DPP_PROC_SM")/submodel-elements/Curing.MeasuredCureTemperature/\$value"
echo "   (reset to 72.4)"

step "Done. Explore further:"
echo "   Web UI      http://localhost:3000"
echo "   Swagger UI  $ENV/swagger-ui/index.html"
