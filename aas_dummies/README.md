# IDTA-konforme AAS V3.0 Dummys (Kleber DMP, Sensor DPPs & Schalen-Leim-Einflüsse)

Dieses Verzeichnis enthält standardkonforme **AAS V3.0 Environment JSON-Dateien** (kompatibel mit **Eclipse BaSyx AAS Environment V2** und **AASX Package Explorer**) mit Fokus auf **Traceability** sowie **Leim- und Schalen-Füge-Einflüsse** (ohne CO₂ / Carbon Footprint).

## Dateien

| Datei | Inhalt |
|---|---|
| `kleber_dmp_CH-2610-412.json` | **Kleber DMP** (`StructaBond 4K-Epoxid`, Charge `CH-2610-412`) inkl. `ProcessingWindow` & `ShellBondingRequirements` |
| `sensor_dpp_U-1042.json` | **Sensor DPP `U-1042`** (Ofen-Grenzfall `UNDER_TEMP_DMP`: `161,2 °C < 165 °C`, Schalen-Leim-Parameter OK) |
| `sensor_dpp_U-1044_bonding_fault.json` | **Sensor DPP `U-1044`** (Schalen-/Leim-Fehlerfall: Ofen OK, aber Topfzeit `38 Min > 30 Min`, offene Zeit `13 Min > 10 Min`, Anpressdruck `1,1 bar < 1,5 bar`, Klebespalt `0,44 mm > 0,35 mm`) |
| `sensor_dpp_U-1099_honeypart.json` | **Sensor DPP `U-1099`** (Honey-Part: harmlose +2 Min Vorwärm-Decoy-Abweichung, alle DMP- & Schalen-Grenzwerte eingehalten) |
| `aas_environment_complete.json` | **Kombinierte AAS V3.0 Environment** mit allen **4 Shells** und **15 Submodels** (wird automatisch von `seed_basyx.py` in BaSyx geladen) |

## Verwendete IDTA Submodel Templates (SMT)

| IDTA Nr. | Submodel Template | Verwendete `semanticId` | Nutzung |
|---|---|---|---|
| **IDTA 02006-3-0** | Digital Nameplate | `https://admin-shell.io/idta/nameplate/3/0/Nameplate` | DMP & DPPs |
| **IDTA 02003-1-2 / 2-0** | Technical Data | `https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/2` (Suppl.: `0173-1#01-AHX837#002`) | DMP (`ProcessingWindow` + `ShellBondingRequirements`) & DPPs |
| **IDTA 02011-1-1** | Hierarchical Structures enabling BoM | `https://admin-shell.io/idta/HierarchicalStructures/1/1/Submodel` | **Zuordnung Sensor DPP ↔ Kleber DMP** (`EntryNode` → `HasPart` → `SelfManagedEntity` + `DmpAasReference` + `DmpSnapshotSha256`) |
| *Custom* | `Traceability` (DMP) | `https://htw-dresden.de/aas/submodel/Traceability/1/0` | Herkunft, Rohstoffbasis, vorgelagerte Lieferkette |
| *Custom* | `ProductionProcess` (DPP) | `https://htw-dresden.de/aas/submodel/ProductionProcess/1/0` | `CuringOvenMetrics` + `ShellBondingInfluences` (Anpressdruck, Klebespalt, Topfzeit, offene Wartezeit, Oberflächenreinheit, Mischverhältnis, Luftfeuchte) |
