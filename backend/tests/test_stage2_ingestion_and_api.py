import io
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

from app.domain.models import CompletenessStatus, NodeType, ValidationSeverity
from app.ingestion.parser import parse_supply_chain_file
from app.main import app


SAMPLES_DIR = Path(__file__).resolve().parents[1] / "samples"


def test_parse_laptop_sample_deduplicates_and_flags_missing_location() -> None:
    sample_path = SAMPLES_DIR / "laptop_supply_chain.csv"
    bundle = parse_supply_chain_file(sample_path.read_bytes(), sample_path.name)

    assert bundle.rows_total == 10
    assert bundle.rows_accepted == 10
    assert bundle.rows_rejected == 0

    node_ids = [n.id for n in bundle.nodes]
    assert len(node_ids) == len(set(node_ids)), "Canonical nodes must not be duplicated"

    # Tier-3 refinery location metadata folds onto Unknown Tier-3 Mining Co with missing coords
    mining_org = next(n for n in bundle.nodes if n.id == "org:unknown-tier-3-mining-co")
    assert mining_org.coordinates is None
    assert mining_org.properties.get("location_name") == "Tier-3 Cobalt Refinery"
    assert mining_org.provenance.completeness == CompletenessStatus.MISSING_LOCATION

    # Shanghai Pudong Bonded Hub participates in warehousing + shipment routes -> kept as Facility node once
    shanghai_hubs = [n for n in bundle.nodes if n.id == "fac:shanghai-pudong-bonded-hub"]
    assert len(shanghai_hubs) == 1
    assert shanghai_hubs[0].coordinates is not None

    # Warning emitted for missing coordinates on row 2
    warnings = [i for i in bundle.issues if i.severity == ValidationSeverity.WARNING]
    assert len(warnings) >= 1


def test_parse_excel_upload_and_reject_bad_row() -> None:
    df = pd.DataFrame(
        [
            {
                "event_id": "c-1",
                "activity_type": "Sourcing",
                "activity_name": "Harvest Arabica Cherries",
                "organization_name": "Huila Growers Coop",
                "facility_name": "Huila Wet Mill",
                "latitude": "2.19",
                "longitude": "-75.62",
                "output_item_name": "Green Coffee Beans",
                "output_item_type": "Material",
                "confidence": "verified",
            },
            {
                "event_id": "c-bad",
                "activity_type": "Transportation",
                "activity_name": "Invalid Coordinate Leg",
                "facility_name": "Bad Port",
                "latitude": "195.0",
                "longitude": "10.0",
            },
        ]
    )
    buf = io.BytesIO()
    df.to_excel(buf, index=False)

    bundle = parse_supply_chain_file(buf.getvalue(), "coffee_chain.xlsx", dataset_id="test-xlsx")
    assert bundle.rows_total == 2
    assert bundle.rows_accepted == 1
    assert bundle.rows_rejected == 1
    assert any(i.severity == ValidationSeverity.ERROR for i in bundle.issues)
    coop = next(n for n in bundle.nodes if n.node_type == NodeType.ORGANIZATION and n.label == "Huila Growers Coop")
    assert coop.properties.get("location_name") == "Huila Wet Mill"
    assert coop.coordinates is not None and abs(coop.coordinates.latitude - 2.19) < 0.001


def test_api_upload_query_trace_and_delete_non_laptop_dataset() -> None:
    csv_text = "\n".join(
        [
            "event_id,previous_event_id,activity_type,activity_name,organization_name,organization_role,counterparty_org_name,counterparty_org_role,facility_name,facility_type,facility_city,facility_country,latitude,longitude,destination_facility_name,destination_facility_type,destination_city,destination_country,destination_latitude,destination_longitude,input_item_name,input_item_type,output_item_name,output_item_type,output_sku,shipment_id,transport_mode,source,confidence",
            "med-1,,Sourcing,Synthesize Active Pharmaceutical Ingredient,BioSynth Labs,Supplier,MedPack Pharma,OEM,Basel API Plant,Factory,Basel,Switzerland,47.5596,7.5886,,,,,,,Chemical Precursor,Material,API Powder,Material,,,,batch_api.csv,verified",
            "med-2,med-1,Manufacturing,Formulate & Blister Pack Tablets,MedPack Pharma,OEM,, ,Zurich Pharma Plant,Factory,Zurich,Switzerland,47.3769,8.5417,,,,,,,API Powder,Material,CardioRelief 50mg,Product,CR-50,,,mfg_log.csv,verified",
            "med-3,med-2,Transportation,Cold-Chain Air Transport to Hospital Hub,AeroMed Logistics,Logistics,City Hospital Pharmacy,End Client,Zurich Airport Cargo,Warehouse,Zurich,Switzerland,47.4582,8.5555,Munich Clinical Depot,Distribution Center,Munich,Germany,48.3538,11.7861,CardioRelief 50mg,Product,CardioRelief 50mg,Product,CR-50,SHP-MED-9,Air,airwaybill.csv,verified",
        ]
    )
    ds_id = "test-stage2-pharma"

    with TestClient(app) as client:
        # Clean slate if rerun
        client.delete(f"/api/datasets/{ds_id}")

        upload_resp = client.post(
            "/api/upload",
            data={"dataset_id": ds_id, "replace": "true"},
            files={"file": ("pharma_chain.csv", csv_text.encode("utf-8"), "text/csv")},
        )
        assert upload_resp.status_code == 200, upload_resp.text
        up = upload_resp.json()
        assert up["dataset_id"] == ds_id
        assert up["rows_accepted"] == 3
        assert up["nodes_upserted"] > 0
        assert up["edges_upserted"] > 0

        # Datasets endpoint lists it
        ds_resp = client.get("/api/datasets")
        assert ds_resp.status_code == 200
        assert any(d["dataset_id"] == ds_id for d in ds_resp.json())

        # Canonical graph query (4 facilities fold cleanly onto 2 orgs + 2 airport/depot hubs)
        graph_resp = client.get("/api/graph", params={"dataset_id": ds_id})
        assert graph_resp.status_code == 200
        graph = graph_resp.json()
        assert graph["stats"]["mapped_facility_count"] >= 3
        assert graph["stats"]["unmapped_facility_count"] == 0

        # Trace upstream & downstream from the Manufacturing event
        trace_resp = client.get("/api/trace/evt:med-2", params={"dataset_id": ds_id, "direction": "both"})
        assert trace_resp.status_code == 200, trace_resp.text
        trace = trace_resp.json()
        assert "evt:med-1" in trace["upstream_node_ids"]
        assert "evt:med-3" in trace["downstream_node_ids"]
        assert "prd:cardiorelief-50mg" in trace["downstream_node_ids"]

        # Template download works
        tpl_resp = client.get("/api/template")
        assert tpl_resp.status_code == 200
        assert "activity_type" in tpl_resp.text

        # Cleanup test dataset
        del_resp = client.delete(f"/api/datasets/{ds_id}")
        assert del_resp.status_code == 200


def test_seed_sample_laptop_dataset() -> None:
    with TestClient(app) as client:
        resp = client.post("/api/datasets/seed-sample", params={"sample_name": "laptop_supply_chain.csv"})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["dataset_id"] == "laptop-supply-chain"
        assert data["graph"]["stats"]["mapped_facility_count"] >= 7
        assert data["graph"]["stats"]["unmapped_facility_count"] == 1
