from pathlib import Path

from fastapi.testclient import TestClient

from app.domain.models import GapType, NodeType
from app.ingestion.gs1_parser import (
    merge_parsed_bundles,
    parse_event_data_file,
    parse_master_data_file,
)
from app.main import app


SAMPLES_DIR = Path(__file__).resolve().parents[1] / "samples"


def test_parse_linked_gs1_master_and_event_data_preserves_master_metadata() -> None:
    master_path = SAMPLES_DIR / "laptop_master_data.csv"
    event_path = SAMPLES_DIR / "laptop_event_data.csv"

    master_bundle = parse_master_data_file(
        master_path.read_bytes(), master_path.name, dataset_id="gs1-test"
    )
    event_bundle = parse_event_data_file(
        event_path.read_bytes(), event_path.name, dataset_id="gs1-test"
    )
    merged = merge_parsed_bundles(master_bundle, event_bundle, "gs1-test")

    # Single-owner location metadata folds cleanly onto BOE Technology Group without overwriting Master coordinates
    boe_org = next(n for n in merged.nodes if n.id == "org:boe-technology-group")
    assert boe_org.coordinates is not None
    assert abs(boe_org.coordinates.latitude - 31.8206) < 0.001
    assert boe_org.properties.get("location_name") == "BOE Hefei Gen-10.5 Fab"
    assert not any(n.id == "fac:boe-hefei-gen-10-5-fab" for n in merged.nodes)

    # Hub facilities with shipment routes remain separate Facility nodes
    pudong = next(n for n in merged.nodes if n.id == "fac:shanghai-pudong-bonded-hub")
    assert pudong.coordinates is not None

    # Missing coordinates on Tier-3 refinery preserved on Unknown Tier-3 Mining Co
    mining_org = next(n for n in merged.nodes if n.id == "org:unknown-tier-3-mining-co")
    assert mining_org.coordinates is None
    assert mining_org.properties.get("location_name") == "Tier-3 Cobalt Refinery"

    # Event gs1-06 omitted who_organization -> still ingested with missing_dimensions
    wms_evt = next(n for n in merged.nodes if n.id == "evt:gs1-06")
    assert wms_evt.node_type == NodeType.ACTIVITY_EVENT
    assert "who" in str(wms_evt.properties.get("missing_dimensions"))


def test_api_linked_upload_and_gap_detection() -> None:
    master_csv = "\n".join(
        [
            "entity_type,name,role_or_type,city,country,latitude,longitude,confidence",
            "Organization,Acme Copper,Supplier,,Chile,,,verified",
            "Facility,Atacama Mine,Mine,Antofagasta,Chile,-23.6509,-70.3975,verified",
            "Facility,Unmapped Smelter,Refinery,,Peru,,,unknown",
            "Material,Copper Cathode,Raw Material,,,,,verified",
        ]
    )
    event_csv = "\n".join(
        [
            "event_id,why_activity_type,why_activity_name,when_timestamp,who_organization,where_facility,what_inputs,what_outputs,confidence",
            "cu-1,Sourcing,Extract Copper Ore,2026-03-01T08:00:00Z,Acme Copper,Atacama Mine,,Copper Ore,verified",
            "cu-2,Manufacturing,Smelt Copper Cathode,,,Unmapped Smelter,Copper Ore,Copper Cathode,unknown",
        ]
    )
    ds_id = "test-stage5-gs1"

    with TestClient(app) as client:
        client.delete(f"/api/datasets/{ds_id}")

        # 1. Upload Master Data first
        r_master = client.post(
            "/api/upload/linked",
            data={"dataset_id": ds_id, "replace": "true"},
            files={"master_file": ("master.csv", master_csv.encode("utf-8"), "text/csv")},
        )
        assert r_master.status_code == 200, r_master.text

        # 2. Upload Event Data second with replace=false (links without wiping master coords)
        r_event = client.post(
            "/api/upload/linked",
            data={"dataset_id": ds_id, "replace": "false"},
            files={"event_file": ("events.csv", event_csv.encode("utf-8"), "text/csv")},
        )
        assert r_event.status_code == 200, r_event.text

        g_resp = client.get("/api/graph", params={"dataset_id": ds_id})
        assert g_resp.status_code == 200
        graph = g_resp.json()

        # Atacama Mine still retains Master coordinates!
        atacama = next(n for n in graph["nodes"] if n["id"] == "fac:atacama-mine")
        assert atacama["coordinates"]["latitude"] == -23.6509

        # Gap detector flags missing coordinates on Unmapped Smelter + missing timestamp & actor on cu-2
        gap_types = {g["gap_type"] for g in graph["gaps"]}
        assert GapType.MISSING_COORDINATES.value in gap_types
        assert GapType.MISSING_TIMESTAMP.value in gap_types
        assert GapType.UNKNOWN_ACTOR.value in gap_types
        assert graph["stats"]["gap_count"] == len(graph["gaps"])
        assert graph["stats"]["completeness_score_pct"] < 100.0

        # Templates for master and event download cleanly
        assert client.get("/api/template", params={"kind": "master"}).status_code == 200
        assert client.get("/api/template", params={"kind": "event"}).status_code == 200

        client.delete(f"/api/datasets/{ds_id}")


def test_seed_linked_gs1_laptop_sample() -> None:
    with TestClient(app) as client:
        resp = client.post("/api/datasets/seed-sample", params={"sample_name": "laptop_gs1_linked"})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["dataset_id"] == "laptop-gs1-traceability"
        assert data["graph"]["stats"]["master_count"] >= 15
        assert data["graph"]["stats"]["event_count"] >= 9
        assert data["graph"]["stats"]["gap_count"] >= 3


def test_relational_supply_chain_dataset_files_ingest_cleanly() -> None:
    sc_dir = Path(__file__).resolve().parents[2] / "data" / "SupplyChainDataset"
    if not sc_dir.is_dir():
        return

    with TestClient(app) as client:
        ds_id = "test-relational-sc"
        client.delete(f"/api/datasets/{ds_id}")

        resp = client.post(
            "/api/upload/linked",
            data={"dataset_id": ds_id, "replace": "true", "max_event_rows": "30"},
            files=[
                ("master_files", ("supplier_master.csv", (sc_dir / "supplier_master.csv").read_bytes(), "text/csv")),
                ("master_files", ("product_master.csv", (sc_dir / "product_master.csv").read_bytes(), "text/csv")),
                ("master_files", ("customer_master.csv", (sc_dir / "customer_master.csv").read_bytes(), "text/csv")),
                ("event_files", ("procurement_orders.csv", (sc_dir / "procurement_orders.csv").read_bytes(), "text/csv")),
                ("event_files", ("sales_orders.csv", (sc_dir / "sales_orders.csv").read_bytes(), "text/csv")),
            ],
        )
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        assert payload["nodes_upserted"] >= 800
        # Customer locations are attributes on Customer Organizations (no duplicate fac:cust* nodes)
        assert not any(n["id"].startswith("fac:cust") for n in payload["graph"]["nodes"])
        assert payload["graph"]["stats"]["mapped_facility_count"] > 0
        assert payload["graph"]["stats"]["event_count"] > 0
        assert payload["graph"]["stats"]["gap_count"] > 0

        client.delete(f"/api/datasets/{ds_id}")
