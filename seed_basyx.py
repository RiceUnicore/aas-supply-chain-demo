"""
seed_basyx.py - Lädt unsere AAS-Dummys beim Start automatisch in Eclipse BaSyx hoch.

Ablauf:
1. Warten, bis der BaSyx-Server unter http://aas-environment:8081 erreichbar ist.
2. Die Datei `aas_dummies/aas_environment_complete.json` einlesen.
3. Erst alle Submodels per POST /submodels hochladen.
4. Danach alle Asset Administration Shells per POST /shells hochladen.
   (Falls ein Element schon existiert -> Status 409 -> per PUT aktualisieren.)
"""

import base64
import json
import os
import sys
import time
from pathlib import Path

import httpx

# Einstellungen (kommen aus docker-compose.yml oder nutzen Standardwerte)
BASYX_URL = os.getenv("BASYX_URL", "http://aas-environment:8081").rstrip("/")
DUMMY_FILE = Path(os.getenv("AAS_DUMMY_FILE", "aas_dummies/aas_environment_complete.json"))
MAX_WAIT_SECONDS = int(os.getenv("BASYX_WAIT_SECONDS", "60"))


def encode_id_base64url(raw_id: str) -> str:
    """
    Die AAS-V3-REST-API verlangt IDs in URL-Pfaden (z.B. bei PUT /submodels/{id})
    als Base64-URL-kodierten String ohne '='-Zeichen am Ende.
    """
    encoded_bytes = base64.urlsafe_b64encode(raw_id.encode("utf-8"))
    return encoded_bytes.decode("ascii").rstrip("=")


def wait_for_basyx(client: httpx.Client) -> bool:
    """Prüft alle 2 Sekunden, ob BaSyx schon hochgefahren ist."""
    end_time = time.time() + MAX_WAIT_SECONDS
    while time.time() < end_time:
        try:
            response = client.get(f"{BASYX_URL}/shells")
            if response.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def upload_or_update(client: httpx.Client, endpoint: str, data: dict) -> str:
    """Lädt eine Shell oder ein Submodel hoch (POST) oder aktualisiert es (PUT bei 409)."""
    response = client.post(f"{BASYX_URL}/{endpoint}", json=data)

    if response.status_code in (200, 201):
        return "CREATED"

    if response.status_code == 409:
        # 409 bedeutet: existiert schon -> wir überschreiben es sauber per PUT
        encoded_id = encode_id_base64url(data["id"])
        put_response = client.put(f"{BASYX_URL}/{endpoint}/{encoded_id}", json=data)
        if put_response.status_code in (200, 204):
            return "UPDATED"
        raise RuntimeError(f"PUT /{endpoint} fehlgeschlagen ({put_response.status_code}): {put_response.text}")

    raise RuntimeError(f"POST /{endpoint} fehlgeschlagen ({response.status_code}): {response.text}")


def main() -> int:
    if not DUMMY_FILE.exists():
        print(f"[basyx-seed] Fehler: Datei nicht gefunden: {DUMMY_FILE}", file=sys.stderr)
        return 1

    # JSON-Datei mit allen Shells und Submodels laden
    aas_env = json.loads(DUMMY_FILE.read_text(encoding="utf-8"))
    submodels = aas_env.get("submodels", [])
    shells = aas_env.get("assetAdministrationShells", [])

    print(f"[basyx-seed] Warte auf BaSyx unter {BASYX_URL} ...")
    with httpx.Client(timeout=10.0) as client:
        if not wait_for_basyx(client):
            print("[basyx-seed] Timeout: BaSyx hat nicht rechtzeitig geantwortet.", file=sys.stderr)
            return 1

        print(f"[basyx-seed] BaSyx ist online! Lade {len(submodels)} Submodels und {len(shells)} Shells hoch...")

        for sm in submodels:
            status = upload_or_update(client, "submodels", sm)
            print(f"  - Submodel {sm['idShort']} ({sm['id']}): {status}")

        for shell in shells:
            status = upload_or_update(client, "shells", shell)
            print(f"  - Shell    {shell['idShort']} ({shell['id']}): {status}")

    print("[basyx-seed] Fertig! Alle AAS-Dummys sind jetzt in BaSyx.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
