#!/usr/bin/env python3
"""
Generates two toy AAS environments (AAS V3 JSON) for a first BaSyx test:

  aas/01_tud_adhesive_dmp.json   TU Dresden: adhesive lot with a Digital Material Passport (DMP)
  aas/02_htw_product_dpp.json    HTW Dresden: one produced unit with a Digital Product Passport (DPP)

The two passports are NOT coupled (decision 14.10.). They are linked only by the
shared adhesive lot ID, which also sits in a ReferenceElement in the DPP.

All values are made up. Semantic IDs marked "urn:htwd:ps02:..." are our own
placeholders, not IDTA templates. Swap them for real IDTA/ECLASS IDs later.

No dependencies, plain Python 3. Run from the basyx/ folder:
    python3 scripts/generate_sample_aas.py
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "aas"

LOT_ID = "TUD-ADH-2026-0042"
DMP_AAS_ID = "urn:tud:aas:adhesive:lot:" + LOT_ID
DPP_AAS_ID = "urn:htwd:aas:product:unit:HTW-PRD-000117"


# ---------- tiny helpers for AAS V3 JSON ----------

def ext_ref(value):
    return {"type": "ExternalReference", "keys": [{"type": "GlobalReference", "value": value}]}


def model_ref(submodel_id):
    return {"type": "ModelReference", "keys": [{"type": "Submodel", "value": submodel_id}]}


def aas_ref(aas_id):
    return {"type": "ModelReference", "keys": [{"type": "AssetAdministrationShell", "value": aas_id}]}


def desc(de, en):
    return [{"language": "de", "text": de}, {"language": "en", "text": en}]


def prop(id_short, value, vtype="xs:string", semantic=None, unit=None, description=None):
    p = {"modelType": "Property", "idShort": id_short, "valueType": vtype, "value": str(value)}
    if semantic:
        p["semanticId"] = ext_ref(semantic)
    if description:
        p["description"] = description
    if unit:
        # unit as qualifier keeps it visible without needing ConceptDescriptions
        p["qualifiers"] = [{"type": "Unit", "valueType": "xs:string", "value": unit}]
    return p


def rng(id_short, vmin, vmax, vtype="xs:double", unit=None, semantic=None, description=None):
    r = {"modelType": "Range", "idShort": id_short, "valueType": vtype, "min": str(vmin), "max": str(vmax)}
    if semantic:
        r["semanticId"] = ext_ref(semantic)
    if description:
        r["description"] = description
    if unit:
        r["qualifiers"] = [{"type": "Unit", "valueType": "xs:string", "value": unit}]
    return r


def mlp(id_short, de, en):
    return {"modelType": "MultiLanguageProperty", "idShort": id_short,
            "value": [{"language": "de", "text": de}, {"language": "en", "text": en}]}


def smc(id_short, elements, description=None):
    c = {"modelType": "SubmodelElementCollection", "idShort": id_short, "value": elements}
    if description:
        c["description"] = description
    return c


def submodel(sm_id, id_short, semantic, elements, description=None):
    s = {
        "modelType": "Submodel",
        "id": sm_id,
        "idShort": id_short,
        "kind": "Instance",
        "administration": {"version": "1", "revision": "0"},
        "semanticId": ext_ref(semantic),
        "submodelElements": elements,
    }
    if description:
        s["description"] = description
    return s


def shell(aas_id, id_short, global_asset_id, submodels, description, asset_type=None):
    a = {
        "modelType": "AssetAdministrationShell",
        "id": aas_id,
        "idShort": id_short,
        "description": description,
        "administration": {"version": "1", "revision": "0"},
        "assetInformation": {"assetKind": "Instance", "globalAssetId": global_asset_id},
        "submodels": [model_ref(s["id"]) for s in submodels],
    }
    if asset_type:
        a["assetInformation"]["assetType"] = asset_type
    return a


# ---------- TU Dresden: adhesive DMP ----------

def build_dmp():
    base = "urn:tud:sm:adhesive:" + LOT_ID + ":"

    nameplate = submodel(
        base + "nameplate", "Nameplate",
        "https://admin-shell.io/idta/nameplate/3/0/Nameplate",
        [
            mlp("ManufacturerName", "TU Dresden, Professur PLT (simuliert)", "TU Dresden, PLT chair (simulated)"),
            mlp("ManufacturerProductDesignation", "2K-Epoxidklebstoff DemoBond 210", "2K epoxy adhesive DemoBond 210"),
            prop("SerialNumber", LOT_ID, description=desc("Hier: Chargennummer", "Here: lot number")),
            prop("YearOfConstruction", "2026"),
            prop("DateOfManufacture", "2026-10-12", "xs:date"),
        ],
        desc("Vereinfachtes Typenschild, angelehnt an IDTA 02006", "Simplified nameplate, loosely based on IDTA 02006"),
    )

    processing = submodel(
        base + "processing", "ProcessingRequirements",
        "urn:htwd:ps02:sm:ProcessingRequirements:0:1",
        [
            smc("BeforeProcessing", [
                rng("PreheatTemperature", 35, 45, unit="degC"),
                prop("MixingRatioResinHardener", "100:45", description=desc("Gewichtsanteile", "parts by weight")),
                prop("PotLife", 40, "xs:integer", unit="min"),
            ], desc("Vorbereitung: Erwärmen, Mischen", "Preparation: heating, mixing")),
            smc("Processing", [
                rng("ProcessingTemperature", 18, 30, unit="degC"),
                rng("RelativeHumidity", 30, 60, unit="%"),
            ], desc("Verarbeitung", "Processing")),
            smc("AfterProcessing", [
                rng("CureTemperature", 75, 85, unit="degC"),
                rng("CureTime", 55, 65, "xs:integer", unit="min"),
                prop("MinStrengthAfterCure", 18, "xs:double", unit="MPa",
                     description=desc("Zugscherfestigkeit", "Lap shear strength")),
            ], desc("Aushärtung", "Curing")),
            smc("Storage", [
                rng("StorageTemperature", 5, 25, unit="degC"),
                prop("ShelfLifeMonths", 12, "xs:integer", unit="month"),
                prop("BestBefore", "2027-10-12", "xs:date"),
            ]),
            smc("Safety", [
                prop("GHSPictograms", "GHS07, GHS09"),
                prop("SafetyDataSheet", "https://example.org/sds/demobond-210.pdf", "xs:anyURI"),
            ]),
        ],
        desc("Materialabhängige Prozessgrenzen für ERP/MES (Aufgabe T10)",
             "Material-dependent process limits for ERP/MES (task T10)"),
    )

    traceability = submodel(
        base + "traceability", "Traceability",
        "urn:htwd:ps02:sm:MaterialTraceability:0:1",
        [
            prop("LotId", LOT_ID),
            prop("BatchSize", 25, "xs:double", unit="kg"),
            prop("ProductionSite", "Dresden, DE"),
            smc("RawMaterials", [
                smc("RawMaterial01", [prop("Name", "Bisphenol-A-Epoxidharz"), prop("SupplierLot", "RM-EP-7781"), prop("Origin", "DE")]),
                smc("RawMaterial02", [prop("Name", "Aminhärter"), prop("SupplierLot", "RM-AH-1204"), prop("Origin", "BE")]),
            ]),
        ],
    )

    sustainability = submodel(
        base + "sustainability", "Sustainability",
        "urn:htwd:ps02:sm:Sustainability:0:1",
        [
            prop("PCFCO2eq", 6.8, "xs:double", unit="kg CO2e/kg",
                 description=desc("Cradle-to-gate, geschätzt", "cradle-to-gate, estimated")),
            prop("BioBasedContent", 0, "xs:double", unit="%"),
            prop("Recyclability", "Ausgehärtet nicht recyclebar, thermische Verwertung"),
        ],
        desc("Kreislaufwirtschaftsdaten (Aufgabe T8, Umfang offen Q3). Später gegen IDTA Carbon Footprint tauschen.",
             "Circular-economy data (task T8, scope open Q3). Replace with IDTA Carbon Footprint later."),
    )

    sms = [nameplate, processing, traceability, sustainability]
    aas = shell(DMP_AAS_ID, "Adhesive_" + LOT_ID.replace("-", "_"), "urn:tud:asset:adhesive:lot:" + LOT_ID, sms,
                desc("Digitaler Materialpass (DMP) einer Klebstoffcharge", "Digital Material Passport (DMP) of an adhesive lot"))
    return {"assetAdministrationShells": [aas], "submodels": sms, "conceptDescriptions": []}


# ---------- HTW Dresden: product DPP ----------

def build_dpp():
    unit_id = "HTW-PRD-000117"
    base = "urn:htwd:sm:product:" + unit_id + ":"

    nameplate = submodel(
        base + "nameplate", "Nameplate",
        "https://admin-shell.io/idta/nameplate/3/0/Nameplate",
        [
            mlp("ManufacturerName", "HTW Dresden, Testbed", "HTW Dresden, testbed"),
            mlp("ManufacturerProductDesignation", "Geklebte Sensorhalterung (Demo)", "Bonded sensor bracket (demo)"),
            prop("SerialNumber", unit_id),
            prop("DateOfManufacture", "2026-10-20", "xs:date"),
        ],
    )

    bill_of_material = submodel(
        base + "materials", "UsedMaterials",
        "urn:htwd:ps02:sm:UsedMaterials:0:1",
        [
            smc("Adhesive", [
                prop("LotId", LOT_ID, description=desc("Gemeinsamer Schlüssel zum DMP", "Shared key to the DMP")),
                {"modelType": "ReferenceElement", "idShort": "MaterialPassport", "value": aas_ref(DMP_AAS_ID)},
                prop("AmountUsed", 3.2, "xs:double", unit="g"),
            ]),
        ],
        desc("Welche Materialchargen stecken in dieser Einheit", "Which material lots went into this unit"),
    )

    process = submodel(
        base + "process", "ProductionProcess",
        "urn:htwd:ps02:sm:ProductionProcessRecord:0:1",
        [
            prop("OrderId", "FA-2026-1020-03"),
            smc("Preheat", [
                prop("Start", "2026-10-20T08:02:00Z", "xs:dateTime"),
                prop("MeasuredTemperature", 41.5, "xs:double", unit="degC"),
            ]),
            smc("Bonding", [
                prop("Start", "2026-10-20T08:15:00Z", "xs:dateTime"),
                prop("AmbientTemperature", 22.1, "xs:double", unit="degC"),
                prop("RelativeHumidity", 47, "xs:double", unit="%"),
            ]),
            smc("Curing", [
                prop("OvenId", "OVEN-01 (simuliert)"),
                prop("Start", "2026-10-20T08:20:00Z", "xs:dateTime"),
                prop("MeasuredCureTemperature", 72.4, "xs:double", unit="degC",
                     description=desc("Liegt knapp unter dem DMP-Fenster 75-85", "Just below the DMP window 75-85")),
                prop("CureTime", 61, "xs:integer", unit="min"),
            ]),
            prop("ProcessDataSource", "influx://testbed/bucket/oven01 (Platzhalter)", "xs:anyURI"),
        ],
        desc("Prozessdaten aus der (simulierten) Fertigung", "Process data from the (simulated) production"),
    )

    quality = submodel(
        base + "quality", "QualityInspection",
        "urn:htwd:ps02:sm:QualityInspection:0:1",
        [
            prop("InspectionDate", "2026-10-20T10:05:00Z", "xs:dateTime"),
            prop("VisualCheck", "passed"),
            prop("SampleStrengthTest", "not sampled",
                 description=desc("Nur Stichprobe, diese Einheit nicht geprüft", "Sampling only, this unit not tested")),
            prop("Result", "released"),
        ],
        desc("Warum wird die Abweichung nicht vorher herausgefiltert? Weil diese Einheit nicht in der Stichprobe war.",
             "Why is the deviation not filtered out earlier? Because this unit was not in the sample."),
    )

    sms = [nameplate, bill_of_material, process, quality]
    aas = shell(DPP_AAS_ID, "Product_" + unit_id.replace("-", "_"), "urn:htwd:asset:product:unit:" + unit_id, sms,
                desc("Digitaler Produktpass (DPP) einer gefertigten Einheit", "Digital Product Passport (DPP) of a produced unit"))
    return {"assetAdministrationShells": [aas], "submodels": sms, "conceptDescriptions": []}


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for name, env in [("01_tud_adhesive_dmp.json", build_dmp()), ("02_htw_product_dpp.json", build_dpp())]:
        (OUT / name).write_text(json.dumps(env, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("wrote", OUT / name)
