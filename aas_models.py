"""
IDTA-konforme AAS V3.0 Builder für:
- Kleber DMP (Digital Material Passport, TU Dresden / ChemTech Solutions)
- Sensor DPP (Digital Product Passport, HTW Dresden)
- Zuordnung Sensor DPP <-> Kleber DMP über IDTA 02011-1-1 (Hierarchical Structures enabling BoM)

Verwendete IDTA Submodel Templates (SMT):
- IDTA 02006-3-0 : Digital Nameplate for Industrial Equipment
  semanticId: https://admin-shell.io/idta/nameplate/3/0/Nameplate
- IDTA 02003-1-2 / 2-0 : Generic Frame for Technical Data for Industrial Equipment
  semanticId: https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/2
  supplementalSemanticId: 0173-1#01-AHX837#002
- IDTA 02023-1-0 : Carbon Footprint
  semanticId: https://admin-shell.io/idta/CarbonFootprint/CarbonFootprint/1/0
- IDTA 02011-1-1 : Hierarchical Structures enabling Bills of Material (BoM)
  semanticId: https://admin-shell.io/idta/HierarchicalStructures/1/1/Submodel
- Custom Domain Submodels (gemäß docs/tech-stack.md Abschnitt 7):
  - Traceability (DMP)
  - ProductionProcess (DPP)
"""

import hashlib
import json
import re
from typing import Any, Dict, List, Optional


# --- IDTA SEMANTIC ID CONSTANTS ---
SEM_NAMEPLATE_3_0 = "https://admin-shell.io/idta/nameplate/3/0/Nameplate"
SEM_TECHNICAL_DATA_1_2 = "https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/2"
SEM_TECHNICAL_DATA_2_0 = "0173-1#01-AHX837#002"
SEM_CARBON_FOOTPRINT_1_0 = "https://admin-shell.io/idta/CarbonFootprint/CarbonFootprint/1/0"
SEM_PCF_LIST_1_0 = "https://admin-shell.io/idta/CarbonFootprint/ProductCarbonFootprints/1/0"
SEM_PCF_ITEM_1_0 = "https://admin-shell.io/idta/CarbonFootprint/ProductCarbonFootprint/1/0"
SEM_HIERARCHICAL_1_1 = "https://admin-shell.io/idta/HierarchicalStructures/1/1/Submodel"
SEM_ARCHETYPE = "https://admin-shell.io/idta/HierarchicalStructures/ArcheType/1/0"
SEM_ENTRY_NODE = "https://admin-shell.io/idta/HierarchicalStructures/EntryNode/1/0"
SEM_NODE = "https://admin-shell.io/idta/HierarchicalStructures/Node/1/0"
SEM_HAS_PART = "https://admin-shell.io/idta/HierarchicalStructures/HasPart/1/0"
SEM_BULK_COUNT = "https://admin-shell.io/idta/HierarchicalStructures/BulkCount/1/0"

# Custom HTW/TUD Domain Semantic IDs
SEM_TRACEABILITY = "https://htw-dresden.de/aas/submodel/Traceability/1/0"
SEM_PRODUCTION_PROCESS = "https://htw-dresden.de/aas/submodel/ProductionProcess/1/0"
SEM_PROCESSING_WINDOW = "https://tud-dresden.de/aas/TechnicalData/ProcessingWindow/1/0"


def sanitize_id_short(raw: str) -> str:
    """AASd-002: idShort darf nur [a-zA-Z][a-zA-Z0-9_]* enthalten."""
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", raw)
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"ID_{cleaned}"
    return cleaned


def ext_ref(value: str) -> Dict[str, Any]:
    return {
        "type": "ExternalReference",
        "keys": [{"type": "GlobalReference", "value": value}],
    }


def model_ref(keys: List[Dict[str, str]]) -> Dict[str, Any]:
    return {
        "type": "ModelReference",
        "keys": keys,
    }


def prop(
    id_short: Optional[str],
    value: Any,
    value_type: str = "xs:string",
    semantic_id: Optional[str] = None,
    supplemental_semantic_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    el: Dict[str, Any] = {
        "modelType": "Property",
        "valueType": value_type,
        "value": str(value).lower() if isinstance(value, bool) else str(value),
    }
    if id_short is not None:
        el["idShort"] = id_short
    if semantic_id:
        el["semanticId"] = ext_ref(semantic_id)
    if supplemental_semantic_ids:
        el["supplementalSemanticIds"] = [ext_ref(s) for s in supplemental_semantic_ids]
    return el


def mlp(
    id_short: Optional[str],
    de: str,
    en: str,
    semantic_id: Optional[str] = None,
    supplemental_semantic_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    el: Dict[str, Any] = {
        "modelType": "MultiLanguageProperty",
        "value": [
            {"language": "de", "text": de},
            {"language": "en", "text": en},
        ],
    }
    if id_short is not None:
        el["idShort"] = id_short
    if semantic_id:
        el["semanticId"] = ext_ref(semantic_id)
    if supplemental_semantic_ids:
        el["supplementalSemanticIds"] = [ext_ref(s) for s in supplemental_semantic_ids]
    return el


def rng(
    id_short: Optional[str],
    min_val: Any,
    max_val: Any,
    value_type: str = "xs:double",
    semantic_id: Optional[str] = None,
) -> Dict[str, Any]:
    el: Dict[str, Any] = {
        "modelType": "Range",
        "valueType": value_type,
        "min": str(min_val),
        "max": str(max_val),
    }
    if id_short is not None:
        el["idShort"] = id_short
    if semantic_id:
        el["semanticId"] = ext_ref(semantic_id)
    return el


def smc(
    id_short: Optional[str],
    elements: List[Dict[str, Any]],
    semantic_id: Optional[str] = None,
) -> Dict[str, Any]:
    el: Dict[str, Any] = {
        "modelType": "SubmodelElementCollection",
        "value": elements,
    }
    if id_short is not None:
        el["idShort"] = id_short
    if semantic_id:
        el["semanticId"] = ext_ref(semantic_id)
    return el


def sml(
    id_short: str,
    type_value_list_element: str,
    elements: List[Dict[str, Any]],
    semantic_id: Optional[str] = None,
    value_type_list_element: Optional[str] = None,
    order_relevant: bool = False,
) -> Dict[str, Any]:
    el: Dict[str, Any] = {
        "modelType": "SubmodelElementList",
        "idShort": id_short,
        "orderRelevant": order_relevant,
        "typeValueListElement": type_value_list_element,
        "value": elements,
    }
    if value_type_list_element:
        el["valueTypeListElement"] = value_type_list_element
    if semantic_id:
        el["semanticId"] = ext_ref(semantic_id)
    return el


def compute_sha256(data: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()


def build_kleber_dmp_aas(
    charg: str = "CH-2610-412",
    matnr: str = "000000000001049281",
    product_name: str = "StructaBond 4K-Epoxid",
    manufacturer: str = "ChemTech Solutions (TU Dresden Simulation)",
    min_temp_c: float = 165.0,
    max_temp_c: float = 185.0,
    min_hold_min: int = 45,
    pcf_kg_co2e: float = 4.2,
    date_of_manufacture: str = "2026-10-12",
) -> Dict[str, Any]:
    """Erzeugt eine IDTA-konforme AAS V3.0 Environment für den Klebstoff-DMP."""
    charg_clean = sanitize_id_short(charg)
    aas_id = f"urn:tud-dresden:aas:dmp:{charg}"
    asset_id = f"urn:tud-dresden:asset:adhesive-lot:{charg}"

    sm_nameplate_id = f"urn:tud-dresden:sm:dmp:{charg}:nameplate"
    sm_techdata_id = f"urn:tud-dresden:sm:dmp:{charg}:technical-data"
    sm_pcf_id = f"urn:tud-dresden:sm:dmp:{charg}:carbon-footprint"
    sm_trace_id = f"urn:tud-dresden:sm:dmp:{charg}:traceability"

    sm_nameplate = {
        "modelType": "Submodel",
        "idShort": "Nameplate",
        "id": sm_nameplate_id,
        "kind": "Instance",
        "semanticId": ext_ref(SEM_NAMEPLATE_3_0),
        "submodelElements": [
            prop(
                "URIOfTheProduct",
                f"https://tud-dresden.de/materials/adhesive/{charg}",
                "xs:string",
                "0112/2///61987#ABN590#002",
                ["0173-1#02-AAY811#001"],
            ),
            mlp(
                "ManufacturerName",
                manufacturer,
                manufacturer,
                "0112/2///61987#ABA565#009",
                ["0173-1#02-AAO677#004"],
            ),
            mlp(
                "ManufacturerProductDesignation",
                product_name,
                product_name,
                "0112/2///61987#ABA567#009",
                ["0173-1#02-AAW338#003"],
            ),
            mlp(
                "ManufacturerProductFamily",
                "Hochtemperatur-Strukturklebstoff (2K-Epoxid)",
                "High-Temperature Structural Adhesive (2K Epoxy)",
                "0112/2///61987#ABP464#002",
                ["0173-1#02-AAU731#001"],
            ),
            prop(
                "OrderCodeOfManufacturer",
                matnr,
                "xs:string",
                "0112/2///61987#ABA950#009",
                ["0173-1#02-AAO227#004"],
            ),
            prop(
                "BatchNumber",
                charg,
                "xs:string",
                "0112/2///61987#ABB751#007",
                ["0173-1#02-AAO729#003"],
            ),
            prop(
                "DateOfManufacture",
                date_of_manufacture,
                "xs:date",
                "0112/2///61987#ABB757#007",
                ["0173-1#02-AAR972#002"],
            ),
            prop(
                "CountryOfOrigin",
                "DE",
                "xs:string",
                "0112/2///61987#ABP462#001",
                ["0173-1#02-AAO259#005"],
            ),
            smc(
                "AssetSpecificProperties",
                [
                    prop("MATNR", matnr, "xs:string", "https://sap.com/erp/MATNR"),
                    prop("CHARG", charg, "xs:string", "https://sap.com/erp/CHARG"),
                    prop("ProductName", product_name, "xs:string"),
                ],
                "0173-1#02-ABI218#003",
            ),
        ],
    }

    sm_technical_data = {
        "modelType": "Submodel",
        "idShort": "TechnicalData",
        "id": sm_techdata_id,
        "kind": "Instance",
        "semanticId": ext_ref(SEM_TECHNICAL_DATA_1_2),
        "supplementalSemanticIds": [ext_ref(SEM_TECHNICAL_DATA_2_0)],
        "submodelElements": [
            smc(
                "GeneralInformation",
                [
                    prop("ManufacturerName", manufacturer, "xs:string", "0173-1#02-AAO677#002"),
                    mlp(
                        "ManufacturerProductDesignation",
                        product_name,
                        product_name,
                        "0173-1#02-AAW338#001",
                    ),
                    prop("ManufacturerArticleNumber", matnr, "xs:string", "0173-1#02-AAO676#003"),
                    prop("ManufacturerOrderCode", f"SB4K-{charg}", "xs:string", "0173-1#02-AAO227#002"),
                ],
                "https://admin-shell.io/ZVEI/TechnicalData/GeneralInformation/1/1",
            ),
            smc(
                "ProductClassifications",
                [
                    smc(
                        "ProductClassificationItem_01",
                        [
                            prop("ClassificationSystem", "ECLASS", "xs:string", "https://admin-shell.io/ZVEI/TechnicalData/ClassificationSystem/1/1"),
                            prop("ClassificationSystemVersion", "14.0", "xs:string", "https://admin-shell.io/ZVEI/TechnicalData/ClassificationSystemVersion/1/1"),
                            prop("ClassId", "23-07-15-01", "xs:string", "https://admin-shell.io/ZVEI/TechnicalData/ClassId/1/1"),
                            mlp("ClassName", "Epoxidharz-Klebstoff", "Epoxy resin adhesive", "https://admin-shell.io/ZVEI/TechnicalData/ClassName/1/1"),
                        ],
                        "https://admin-shell.io/ZVEI/TechnicalData/ProductClassificationItem/1/1",
                    )
                ],
                "https://admin-shell.io/ZVEI/TechnicalData/ProductClassifications/1/1",
            ),
            smc(
                "TechnicalProperties",
                [
                    smc(
                        "ProcessingWindow",
                        [
                            rng("CuringTemperatureRange_C", min_temp_c, max_temp_c, "xs:double", "0173-1#02-BAA120#008"),
                            prop("MinCuringTemp_C", min_temp_c, "xs:double", "https://tud-dresden.de/aas/prop/MinCuringTemp_C"),
                            prop("MaxCuringTemp_C", max_temp_c, "xs:double", "https://tud-dresden.de/aas/prop/MaxCuringTemp_C"),
                            prop("MinHoldTime_Min", min_hold_min, "xs:integer", "https://tud-dresden.de/aas/prop/MinHoldTime_Min"),
                            prop("ExpiryDate", "2027-04-12", "xs:date", "https://tud-dresden.de/aas/prop/ExpiryDate"),
                            prop("ActivationTime_Min", 15, "xs:integer", "https://tud-dresden.de/aas/prop/ActivationTime_Min"),
                            prop("PreheatingTemp_C", 40.0, "xs:double", "https://tud-dresden.de/aas/prop/PreheatingTemp_C"),
                            prop("UVCuringRequired", False, "xs:boolean", "https://tud-dresden.de/aas/prop/UVCuringRequired"),
                            prop("UVExposureTime_s", 0, "xs:integer", "https://tud-dresden.de/aas/prop/UVExposureTime_s"),
                            prop("MaxRelativeHumidity_Pct", 55.0, "xs:double", "https://tud-dresden.de/aas/prop/MaxRelativeHumidity_Pct"),
                            prop("StorageHumidityMax_Pct", 60.0, "xs:double", "https://tud-dresden.de/aas/prop/StorageHumidityMax_Pct"),
                            prop("PotLife_Min", 30, "xs:integer", "https://tud-dresden.de/aas/prop/PotLife_Min"),
                            rng("StorageTemperatureRange_C", 5.0, 25.0, "xs:double", "https://tud-dresden.de/aas/prop/StorageTemperatureRange_C"),
                            prop("Viscosity_mPas", 4500.0, "xs:double", "0173-1#02-AAI660#003"),
                            prop("MixingRatio", "2:1 (Harz:Haerter)", "xs:string", "https://tud-dresden.de/aas/prop/MixingRatio"),
                        ],
                        SEM_PROCESSING_WINDOW,
                    )
                ],
                "https://admin-shell.io/ZVEI/TechnicalData/TechnicalProperties/1/1",
            ),
        ],
    }

    sm_carbon_footprint = {
        "modelType": "Submodel",
        "idShort": "CarbonFootprint",
        "id": sm_pcf_id,
        "kind": "Instance",
        "semanticId": ext_ref(SEM_CARBON_FOOTPRINT_1_0),
        "submodelElements": [
            sml(
                "ProductCarbonFootprints",
                "SubmodelElementCollection",
                [
                    smc(
                        None,
                        [
                            prop("PcfCalculationMethod", "ISO 14067", "xs:string", "0173-1#02-ABG854#003"),
                            prop("PcfCO2eq", pcf_kg_co2e, "xs:double", "0173-1#02-ABG855#003"),
                            prop("ReferenceImpactUnitForCalculation", "kg", "xs:string", "0173-1#02-ABG856#003"),
                            prop("QuantityOfMeasureForCalculation", 1, "xs:double", "0173-1#02-ABG857#003"),
                            sml(
                                "LifeCyclePhases",
                                "Property",
                                [
                                    prop(None, "A1 - Raw material supply", "xs:string"),
                                    prop(None, "A2 - Transport", "xs:string"),
                                    prop(None, "A3 - Manufacturing", "xs:string"),
                                ],
                                "0173-1#02-ABG858#003",
                                value_type_list_element="xs:string",
                            ),
                            prop("PublicationDate", date_of_manufacture, "xs:date", "https://admin-shell.io/idta/CarbonFootprint/PublicationDate/1/0"),
                        ],
                        SEM_PCF_ITEM_1_0,
                    )
                ],
                SEM_PCF_LIST_1_0,
            ),
        ],
    }

    sm_traceability = {
        "modelType": "Submodel",
        "idShort": "Traceability",
        "id": sm_trace_id,
        "kind": "Instance",
        "semanticId": ext_ref(SEM_TRACEABILITY),
        "submodelElements": [
            prop("SupplierOrganization", "TU Dresden / ChemTech Solutions", "xs:string"),
            prop("SupplierLotId", charg, "xs:string"),
            prop("SAP_MATNR", matnr, "xs:string"),
            prop("OriginCountry", "DE", "xs:string"),
            prop("RawMaterialBase", "Bisphenol-A-Epoxidharz + Aminhaerter", "xs:string"),
            prop("UpstreamSupplyChainReference", "urn:upstream:chemical-precursor:LOT-2026-091", "xs:string"),
            prop("RecyclabilityNote", "Thermische Trennung oberhalb 220 C fuer Komponenten-Rueckgewinnung moeglich", "xs:string"),
        ],
    }

    shell = {
        "modelType": "AssetAdministrationShell",
        "idShort": f"DMP_Adhesive_{charg_clean}",
        "id": aas_id,
        "assetInformation": {
            "assetKind": "Instance",
            "globalAssetId": asset_id,
            "specificAssetIds": [
                {"name": "CHARG", "value": charg},
                {"name": "MATNR", "value": matnr},
            ],
        },
        "submodels": [
            model_ref([{"type": "Submodel", "value": sm_nameplate_id}]),
            model_ref([{"type": "Submodel", "value": sm_techdata_id}]),
            model_ref([{"type": "Submodel", "value": sm_pcf_id}]),
            model_ref([{"type": "Submodel", "value": sm_trace_id}]),
        ],
    }

    return {
        "assetAdministrationShells": [shell],
        "submodels": [
            sm_nameplate,
            sm_technical_data,
            sm_carbon_footprint,
            sm_traceability,
        ],
    }


def build_sensor_dpp_aas(
    part_id: str = "U-1042",
    charg: str = "CH-2610-412",
    matnr: str = "000000000001049281",
    run_id: str = "RUN-2026-0088",
    measured_min_temp: float = 161.2,
    measured_max_temp: float = 174.5,
    measured_avg_temp: float = 169.8,
    hold_duration_min: int = 50,
    violation_minutes: int = 8,
    htw_oven_min_limit: float = 160.0,
    dmp_min_temp: float = 165.0,
    dmp_max_temp: float = 185.0,
    anomaly_type: str = "UNDER_TEMP_DMP",
    dmp_pcf_kg_co2e: float = 4.2,
    oven_energy_kg_co2e: float = 1.85,
    dmp_snapshot_sha256: Optional[str] = None,
    date_of_manufacture: str = "2026-10-18",
    preheating_time_min: int = 15,
    ambient_humidity_pct: float = 46.0,
    uv_exposure_applied_s: int = 0,
    decoy_deviation_note: str = "none",
) -> Dict[str, Any]:
    """Erzeugt eine IDTA-konforme AAS V3.0 Environment für den Sensor-DPP inkl. BoM-Zuordnung (IDTA 02011-1-1) zum Kleber-DMP."""
    part_clean = sanitize_id_short(part_id)
    charg_clean = sanitize_id_short(charg)

    aas_id = f"urn:htw-dresden:aas:dpp:sensor:{part_id}"
    asset_id = f"urn:htw-dresden:asset:sensor:{part_id}"

    # Ziel-Referenzen auf den Kleber-DMP (nicht live gekoppelt, über IDs + Snapshot-Hash zugeordnet)
    dmp_aas_id = f"urn:tud-dresden:aas:dmp:{charg}"
    dmp_asset_id = f"urn:tud-dresden:asset:adhesive-lot:{charg}"

    if dmp_snapshot_sha256 is None:
        dmp_snapshot_sha256 = compute_sha256(
            build_kleber_dmp_aas(
                charg=charg,
                matnr=matnr,
                min_temp_c=dmp_min_temp,
                max_temp_c=dmp_max_temp,
                pcf_kg_co2e=dmp_pcf_kg_co2e,
            )
        )

    dmp_compliant = measured_min_temp >= dmp_min_temp and measured_max_temp <= dmp_max_temp
    if dmp_compliant:
        quality_decision = "PASS_OPTIMAL"
    elif measured_min_temp >= htw_oven_min_limit and measured_max_temp <= dmp_max_temp:
        quality_decision = "SELLABLE_WITH_TOLERANCE"
    else:
        quality_decision = "SCRAP_OR_REWORK"

    total_pcf = round(dmp_pcf_kg_co2e + oven_energy_kg_co2e, 2)

    sm_nameplate_id = f"urn:htw-dresden:sm:dpp:sensor:{part_id}:nameplate"
    sm_techdata_id = f"urn:htw-dresden:sm:dpp:sensor:{part_id}:technical-data"
    sm_bom_id = f"urn:htw-dresden:sm:dpp:sensor:{part_id}:hierarchical-structures"
    sm_process_id = f"urn:htw-dresden:sm:dpp:sensor:{part_id}:production-process"
    sm_pcf_id = f"urn:htw-dresden:sm:dpp:sensor:{part_id}:carbon-footprint"

    entry_node_id_short = f"Sensor_{part_clean}"
    adhesive_node_id_short = f"Adhesive_StructaBond_{charg_clean}"

    sm_nameplate = {
        "modelType": "Submodel",
        "idShort": "Nameplate",
        "id": sm_nameplate_id,
        "kind": "Instance",
        "semanticId": ext_ref(SEM_NAMEPLATE_3_0),
        "submodelElements": [
            prop(
                "URIOfTheProduct",
                f"https://htw-dresden.de/products/sensor/{part_id}",
                "xs:string",
                "0112/2///61987#ABN590#002",
                ["0173-1#02-AAY811#001"],
            ),
            mlp(
                "ManufacturerName",
                "HTW Dresden - Smart Factory Testbed",
                "HTW Dresden - Smart Factory Testbed",
                "0112/2///61987#ABA565#009",
                ["0173-1#02-AAO677#004"],
            ),
            mlp(
                "ManufacturerProductDesignation",
                "HTW-InduSens Pro (Induktiver Hochtemperatur-Sensor)",
                "HTW-InduSens Pro (Inductive High-Temperature Sensor)",
                "0112/2///61987#ABA567#009",
                ["0173-1#02-AAW338#003"],
            ),
            mlp(
                "ManufacturerProductFamily",
                "Industriesensorik (Epoxid-vergossen)",
                "Industrial Sensors (Epoxy-potted)",
                "0112/2///61987#ABP464#002",
                ["0173-1#02-AAU731#001"],
            ),
            prop(
                "OrderCodeOfManufacturer",
                "HTW-SENS-HT-24V-IP67",
                "xs:string",
                "0112/2///61987#ABA950#009",
                ["0173-1#02-AAO227#004"],
            ),
            prop(
                "SerialNumber",
                part_id,
                "xs:string",
                "0112/2///61987#ABA951#009",
                ["0173-1#02-AAM556#004"],
            ),
            prop(
                "BatchNumber",
                run_id,
                "xs:string",
                "0112/2///61987#ABB751#007",
                ["0173-1#02-AAO729#003"],
            ),
            prop(
                "DateOfManufacture",
                date_of_manufacture,
                "xs:date",
                "0112/2///61987#ABB757#007",
                ["0173-1#02-AAR972#002"],
            ),
            prop(
                "CountryOfOrigin",
                "DE",
                "xs:string",
                "0112/2///61987#ABP462#001",
                ["0173-1#02-AAO259#005"],
            ),
        ],
    }

    sm_technical_data = {
        "modelType": "Submodel",
        "idShort": "TechnicalData",
        "id": sm_techdata_id,
        "kind": "Instance",
        "semanticId": ext_ref(SEM_TECHNICAL_DATA_1_2),
        "supplementalSemanticIds": [ext_ref(SEM_TECHNICAL_DATA_2_0)],
        "submodelElements": [
            smc(
                "GeneralInformation",
                [
                    prop("ManufacturerName", "HTW Dresden - Smart Factory Testbed", "xs:string", "0173-1#02-AAO677#002"),
                    mlp(
                        "ManufacturerProductDesignation",
                        "HTW-InduSens Pro (Induktiver Hochtemperatur-Sensor)",
                        "HTW-InduSens Pro (Inductive High-Temperature Sensor)",
                        "0173-1#02-AAW338#001",
                    ),
                    prop("ManufacturerArticleNumber", "HTW-SENS-HT-24V-IP67", "xs:string", "0173-1#02-AAO676#003"),
                ],
                "https://admin-shell.io/ZVEI/TechnicalData/GeneralInformation/1/1",
            ),
            smc(
                "ProductClassifications",
                [
                    smc(
                        "ProductClassificationItem_01",
                        [
                            prop("ClassificationSystem", "ECLASS", "xs:string", "https://admin-shell.io/ZVEI/TechnicalData/ClassificationSystem/1/1"),
                            prop("ClassificationSystemVersion", "14.0", "xs:string", "https://admin-shell.io/ZVEI/TechnicalData/ClassificationSystemVersion/1/1"),
                            prop("ClassId", "27-27-01-01", "xs:string", "https://admin-shell.io/ZVEI/TechnicalData/ClassId/1/1"),
                            mlp("ClassName", "Induktiver Naeherungsschalter", "Inductive proximity switch", "https://admin-shell.io/ZVEI/TechnicalData/ClassName/1/1"),
                        ],
                        "https://admin-shell.io/ZVEI/TechnicalData/ProductClassificationItem/1/1",
                    )
                ],
                "https://admin-shell.io/ZVEI/TechnicalData/ProductClassifications/1/1",
            ),
            smc(
                "TechnicalProperties",
                [
                    prop("SupplyVoltage_V", 24.0, "xs:double", "0173-1#02-BAA303#007"),
                    prop("IPRating", "IP67", "xs:string", "0173-1#02-AAA668#004"),
                    rng("OperatingTemperatureRange_C", -40.0, 125.0, "xs:double", "0173-1#02-BAA016#008"),
                    prop("HousingMaterial", "Edelstahl 1.4404 + Epoxid-Verguss", "xs:string"),
                ],
                "https://admin-shell.io/ZVEI/TechnicalData/TechnicalProperties/1/1",
            ),
        ],
    }

    # --- IDTA 02011-1-1: Hierarchical Structures enabling BoM (Zuordnung Sensor <-> Kleber DMP) ---
    sm_hierarchical_structures = {
        "modelType": "Submodel",
        "idShort": "HierarchicalStructures",
        "id": sm_bom_id,
        "kind": "Instance",
        "semanticId": ext_ref(SEM_HIERARCHICAL_1_1),
        "submodelElements": [
            prop("ArcheType", "Full", "xs:string", SEM_ARCHETYPE),
            {
                "modelType": "Entity",
                "idShort": entry_node_id_short,
                "semanticId": ext_ref(SEM_ENTRY_NODE),
                "entityType": "SelfManagedEntity",
                "globalAssetId": asset_id,
                "statements": [
                    {
                        "modelType": "Entity",
                        "idShort": adhesive_node_id_short,
                        "semanticId": ext_ref(SEM_NODE),
                        "entityType": "SelfManagedEntity",
                        "globalAssetId": dmp_asset_id,
                        "statements": [
                            prop("BulkCount", 1, "xs:integer", SEM_BULK_COUNT),
                            prop("SupplierLotId", charg, "xs:string", "https://sap.com/erp/CHARG"),
                            prop("SAP_MATNR", matnr, "xs:string", "https://sap.com/erp/MATNR"),
                            prop("DosageMass_g", 12.5, "xs:double"),
                            {
                                "modelType": "ReferenceElement",
                                "idShort": "DmpAasReference",
                                "semanticId": ext_ref("https://htw-dresden.de/aas/prop/DmpAasReference"),
                                "value": model_ref(
                                    [{"type": "AssetAdministrationShell", "value": dmp_aas_id}]
                                ),
                            },
                            prop(
                                "DmpSnapshotSha256",
                                dmp_snapshot_sha256,
                                "xs:string",
                                "https://htw-dresden.de/aas/prop/DmpSnapshotSha256",
                            ),
                        ],
                    },
                    {
                        "modelType": "RelationshipElement",
                        "idShort": "HasPart_Adhesive",
                        "semanticId": ext_ref(SEM_HAS_PART),
                        "first": model_ref(
                            [
                                {"type": "Submodel", "value": sm_bom_id},
                                {"type": "Entity", "value": entry_node_id_short},
                            ]
                        ),
                        "second": model_ref(
                            [
                                {"type": "Submodel", "value": sm_bom_id},
                                {"type": "Entity", "value": entry_node_id_short},
                                {"type": "Entity", "value": adhesive_node_id_short},
                            ]
                        ),
                    },
                ],
            },
        ],
    }

    sm_production_process = {
        "modelType": "Submodel",
        "idShort": "ProductionProcess",
        "id": sm_process_id,
        "kind": "Instance",
        "semanticId": ext_ref(SEM_PRODUCTION_PROCESS),
        "submodelElements": [
            prop("RunId", run_id, "xs:string"),
            prop("WorkCenter", "HTW-CuringOven-01", "xs:string"),
            prop("HandlingUnit", "Jumi-01", "xs:string"),
            prop("MeasuredMinTemp_C", measured_min_temp, "xs:double"),
            prop("MeasuredMaxTemp_C", measured_max_temp, "xs:double"),
            prop("MeasuredAvgTemp_C", measured_avg_temp, "xs:double"),
            prop("HoldDuration_Min", hold_duration_min, "xs:integer"),
            prop("PreheatingTime_Min", preheating_time_min, "xs:integer"),
            prop("AmbientHumidity_Pct", ambient_humidity_pct, "xs:double"),
            prop("UVExposureApplied_s", uv_exposure_applied_s, "xs:integer"),
            prop("TimeOutsideDmpWindow_Min", violation_minutes, "xs:integer"),
            prop("HtwOvenMinLimit_C", htw_oven_min_limit, "xs:double"),
            prop("CrossDomain_DMP_Compliance", dmp_compliant, "xs:boolean"),
            prop("QualityDecision", quality_decision, "xs:string"),
            prop("AnomalyType", anomaly_type, "xs:string"),
            prop("DecoyDeviationNote", decoy_deviation_note, "xs:string"),
            prop("OvenEnergy_kgCO2e", oven_energy_kg_co2e, "xs:double"),
            prop("InfluxTimeSeriesQueryRef", f"influx://htw/curing_oven?run_id={run_id}&part_id={part_id}", "xs:string"),
        ],
    }

    sm_carbon_footprint = {
        "modelType": "Submodel",
        "idShort": "CarbonFootprint",
        "id": sm_pcf_id,
        "kind": "Instance",
        "semanticId": ext_ref(SEM_CARBON_FOOTPRINT_1_0),
        "submodelElements": [
            sml(
                "ProductCarbonFootprints",
                "SubmodelElementCollection",
                [
                    smc(
                        None,
                        [
                            prop("PcfCalculationMethod", "ISO 14067", "xs:string", "0173-1#02-ABG854#003"),
                            prop("PcfCO2eq", total_pcf, "xs:double", "0173-1#02-ABG855#003"),
                            prop("ReferenceImpactUnitForCalculation", "piece", "xs:string", "0173-1#02-ABG856#003"),
                            prop("QuantityOfMeasureForCalculation", 1, "xs:double", "0173-1#02-ABG857#003"),
                            sml(
                                "LifeCyclePhases",
                                "Property",
                                [
                                    prop(None, "A1 - Raw material supply", "xs:string"),
                                    prop(None, "A2 - Transport", "xs:string"),
                                    prop(None, "A3 - Manufacturing", "xs:string"),
                                ],
                                "0173-1#02-ABG858#003",
                                value_type_list_element="xs:string",
                            ),
                            prop("PublicationDate", date_of_manufacture, "xs:date", "https://admin-shell.io/idta/CarbonFootprint/PublicationDate/1/0"),
                        ],
                        SEM_PCF_ITEM_1_0,
                    )
                ],
                SEM_PCF_LIST_1_0,
            ),
        ],
    }

    shell = {
        "modelType": "AssetAdministrationShell",
        "idShort": f"DPP_Sensor_{part_clean}",
        "id": aas_id,
        "assetInformation": {
            "assetKind": "Instance",
            "globalAssetId": asset_id,
            "specificAssetIds": [
                {"name": "SerialNumber", "value": part_id},
                {"name": "RunId", "value": run_id},
                {"name": "SupplierAdhesiveLotId", "value": charg},
            ],
        },
        "submodels": [
            model_ref([{"type": "Submodel", "value": sm_nameplate_id}]),
            model_ref([{"type": "Submodel", "value": sm_techdata_id}]),
            model_ref([{"type": "Submodel", "value": sm_bom_id}]),
            model_ref([{"type": "Submodel", "value": sm_process_id}]),
            model_ref([{"type": "Submodel", "value": sm_pcf_id}]),
        ],
    }

    return {
        "assetAdministrationShells": [shell],
        "submodels": [
            sm_nameplate,
            sm_technical_data,
            sm_hierarchical_structures,
            sm_production_process,
            sm_carbon_footprint,
        ],
    }


def build_honeypart_sensor_dpp_aas(
    charg: str = "CH-2610-412",
    dmp_snapshot_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Erzeugt das Honey-Part U-1099 mit harmloser Decoy-Abweichung (+2 Min Vorwaermzeit), aber 100% innerhalb aller DMP-Grenzwerte."""
    return build_sensor_dpp_aas(
        part_id="U-1099",
        charg=charg,
        run_id="RUN-2026-0099",
        measured_min_temp=166.4,
        measured_max_temp=183.8,
        measured_avg_temp=175.1,
        hold_duration_min=48,
        violation_minutes=0,
        htw_oven_min_limit=160.0,
        dmp_min_temp=165.0,
        dmp_max_temp=185.0,
        anomaly_type="DECOY_HARMLESS_PREHEAT",
        dmp_pcf_kg_co2e=4.2,
        oven_energy_kg_co2e=1.82,
        dmp_snapshot_sha256=dmp_snapshot_sha256,
        date_of_manufacture="2026-10-19",
        preheating_time_min=17,
        ambient_humidity_pct=52.0,
        uv_exposure_applied_s=0,
        decoy_deviation_note="Harmlose Decoy-Abweichung: Vorwaermzeit 17 Min statt 15 Min (+2 Min) und Luftfeuchte 52% (<55% Limit). Alle DMP-Aushaertegrenzen voll eingehalten.",
    )


def build_combined_aas_environment(
    part_id: str = "U-1042",
    charg: str = "CH-2610-412",
    include_honeypart: bool = True,
) -> Dict[str, Any]:
    """Kombiniert Kleber-DMP, Sensor-DPP U-1042 (Fehlerfall) und optional Honey-Part U-1099 in einer AAS V3.0 Environment."""
    dmp = build_kleber_dmp_aas(charg=charg)
    dmp_hash = compute_sha256(dmp)
    dpp = build_sensor_dpp_aas(part_id=part_id, charg=charg, dmp_snapshot_sha256=dmp_hash)
    shells = list(dmp["assetAdministrationShells"]) + list(dpp["assetAdministrationShells"])
    submodels = list(dmp["submodels"]) + list(dpp["submodels"])
    if include_honeypart and part_id.upper() != "U-1099":
        honey = build_honeypart_sensor_dpp_aas(charg=charg, dmp_snapshot_sha256=dmp_hash)
        shells.extend(honey["assetAdministrationShells"])
        submodels.extend(honey["submodels"])
    return {
        "assetAdministrationShells": shells,
        "submodels": submodels,
    }
