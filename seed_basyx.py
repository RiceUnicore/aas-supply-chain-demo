"""
BaSyx AAS V3.0 Seed-Skript.
Laedt beim Start alle Submodels und Asset Administration Shells aus
`aas_dummies/aas_environment_complete.json` per AAS-V3-REST-API
(POST /submodels, POST /shells) idempotent in die Eclipse BaSyx AAS Environment.
"""

import base64
import json
import os
import sys
import time
from pathlib import Path

import httpx

BASYX_URL = os.getenv("BASYX_URL", "http://aas-environment:8081").rstrip("/")
DUMMY_FILE = Path(os.getenv("AAS_DUMMY_FILE", "aas_dummies/aas_environment_complete.json"))
WAIT_SECONDS = int(os.getenv("BASYX_WAIT_SECONDS", "60"))


def b64url_encode(raw_id: str) -> str:
    return base64.urlsafe_b64encode(raw_id.encode("utf-8")).decode("ascii").rstrip("=")


def wait_for_basyx(client: httpx.Client) -> bool:
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        try:
            r = client.get(f"{BASYX_URL}/shells")
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def upsert_resource(client: httpx.Client, endpoint: str, payload: dict) -> str:
    res_id = payload["id"]
    r = client.post(f"{BASYX_URL}/{endpoint}", json=payload)
    if r.status_code in (200, 201):
        return "CREATED"
    if r.status_code == 409:
        encoded = b64url_encode(res_id)
        r_put = client.put(f"{BASYX_URL}/{endpoint}/{encoded}", json=payload)
        if r_put.status_code in (200, 204):
            return "UPDATED"
        raise RuntimeError(f"PUT /{endpoint}/{encoded} fehlgeschlagen ({r_put.status_code}): {r_put.text}")
    raise RuntimeError(f"POST /{endpoint} fehlgeschlagen ({r.status_code}): {r.text}")


def seed() -> int:
    if not DUMMY_FILE.exists():
        print(f"[basyx-seed] Datei nicht gefunden: {DUMMY_FILE}", file=sys.stderr)
        return 1

    env = json.loads(DUMMY_FILE.read_text(encoding="utf-8"))
    submodels = env.get("submodels", [])
    shells = env.get("assetAdministrationShells", [])

    print(f"[basyx-seed] Warte auf BaSyx unter {BASYX_URL} ...")
    with httpx.Client(timeout=10.0) as client:
        if not wait_for_basyx(client):
            print(f"[basyx-seed] Timeout: BaSyx unter {BASYX_URL} nicht erreichbar.", file=sys.stderr)
            return 1

        print(f"[basyx-seed] BaSyx online! Lade {len(submodels)} Submodels und {len(shells)} Shells hoch...")

        for sm in submodels:
            status = upsert_resource(client, "submodels", sm)
            print(f"  - Submodel {sm['idShort']} ({sm['id']}): {status}")

        for aas in shells:
            status = upsert_resource(client, "shells", aas)
            print(f"  - Shell    {aas['idShort']} ({aas['id']}): {status}")

    print("[basyx-seed] Seeding erfolgreich abgeschlossen!")
    return 0


if __name__ == "__main__":
    raise SystemExit(seed())
