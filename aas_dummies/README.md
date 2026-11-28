# IDTA-konforme AAS V3.0 Dummys (Kleber DMP, Sensor DPP & Zuordnung)

Dieses Verzeichnis enthält standardkonforme **AAS V3.0 Environment JSON-Dateien** (kompatibel mit **Eclipse BaSyx AAS Environment V2** und **AASX Package Explorer**).

## Dateien

| Datei | Inhalt |
|---|---|
| `kleber_dmp_CH-2610-412.json` | **Kleber DMP** (`StructaBond 4K-Epoxid`, Charge `CH-2610-412`, SAP `MATNR` `000000000001049281`) |
| `sensor_dpp_U-1042.json` | **Sensor DPP** (`HTW-InduSens Pro`, Seriennummer `U-1042`, RMA-Fehlerfall `UNDER_TEMP_DMP`) inkl. BoM-Zuordnung zum Kleber DMP |
| `aas_environment_complete.json` | **Kombinierte AAS V3.0 Environment** mit beiden Shells (DMP + DPP) und allen 9 Submodels |

## Verwendete IDTA Submodel Templates (SMT)

| IDTA Nr. | Submodel Template | Verwendete `semanticId` | Nutzung |
|---|---|---|---|
| **IDTA 02006-3-0** | Digital Nameplate for Industrial Equipment | `https://admin-shell.io/idta/nameplate/3/0/Nameplate` | DMP & DPP (mit IEC CDD + ECLASS `supplementalSemanticIds`) |
| **IDTA 02003-1-2 / 2-0** | Generic Frame for Technical Data | `https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/2` (Suppl.: `0173-1#01-AHX837#002`) | DMP (`ProcessingWindow`, ECLASS `23-07-15-01`) & DPP (Sensordaten, ECLASS `27-27-01-01`) |
| **IDTA 02011-1-1** | Hierarchical Structures enabling Bills of Material (BoM) | `https://admin-shell.io/idta/HierarchicalStructures/1/1/Submodel` | **Zuordnung Sensor DPP ↔ Kleber DMP** (`EntryNode` → `HasPart` → `SelfManagedEntity` Kleber-Charge) |
| **IDTA 02023-1-0** | Carbon Footprint | `https://admin-shell.io/idta/CarbonFootprint/CarbonFootprint/1/0` | DMP (`4.2 kg CO₂e`) & DPP (`6.05 kg CO₂e` inkl. Ofenenergie `1.85 kg CO₂e`) |
| *Custom* | `Traceability` (DMP) | `https://htw-dresden.de/aas/submodel/Traceability/1/0` | Herkunft, Rohstoffbasis, vorgelagerte Lieferkette, Recyclinghinweis |
| *Custom* | `ProductionProcess` (DPP) | `https://htw-dresden.de/aas/submodel/ProductionProcess/1/0` | Ofen-KPIs (`RUN-2026-0088`), Grenzwertvergleich, `QualityDecision`, InfluxDB-Referenz |

## Zuordnung Sensor DPP ↔ Kleber DMP

Die Zuordnung erfolgt im Submodel `HierarchicalStructures` (**IDTA 02011-1-1**) des Sensor-DPP:
- `EntryNode`: `Sensor_U_1042` (`SelfManagedEntity`, `globalAssetId: urn:htw-dresden:asset:sensor:U-1042`)
- `Node`: `Adhesive_StructaBond_CH_2610_412` (`SelfManagedEntity`, `globalAssetId: urn:tud-dresden:asset:adhesive-lot:CH-2610-412`)
- `RelationshipElement`: `HasPart_Adhesive` (`first`: Sensor → `second`: Kleber-Charge)
- **Entkoppelte Traceability** (gemäß Projektdokumentation `docs/tech-stack.md`): `SupplierLotId` (`CH-2610-412`), `SAP_MATNR`, `DmpAasReference` (`urn:tud-dresden:aas:dmp:CH-2610-412`) und unveränderlicher `DmpSnapshotSha256`-Hash des empfangenen DMP.

## Generierung

Alle Dateien werden deterministisch über `aas_models.py` erzeugt und über `core_backend.py` (`/api/dpp/{part_id}`, `/api/aas/dmp/{charg}`, `/api/aas/environment/{part_id}`) sowie `mock_db_service.py` (`/tud/aas/dmp/{charg}`) ausgeliefert.
