"""Validation tests for official GS1 EPCIS 2.0 JSON-LD fixtures and end-to-end traceability scenarios."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.domain.models import ActivityType, ConfidenceLevel, EdgeType, NodeType
from app.ingestion.epcis_parser import parse_epcis_bytes
from app.ingestion.gs1_parser import merge_parsed_bundles, parse_event_data_file
from app.ingestion.parser import parse_supply_chain_file
from app.main import app


SAMPLES_DIR = Path(__file__).resolve().parents[1] / "samples"
OFFICIAL_EPCIS_DIR = SAMPLES_DIR / "epcis_official"


def test_official_gs1_epcis_full_combination_fixtures() -> None:
    """Validate all 5 official gs1/EPCIS JSON/WithFullCombinationOfFields documents parse cleanly."""
    fixture_files = sorted(OFFICIAL_EPCIS_DIR.glob("*.jsonld"))
    assert len(fixture_files) == 5

    bundles = []
    for path in fixture_files:
        bundle = parse_supply_chain_file(path.read_bytes(), path.name, "gs1-official-combined")
        assert bundle.rows_rejected == 0, f"{path.name} had rejected rows: {bundle.issues}"
        assert bundle.rows_accepted == 1
        assert len(bundle.nodes) >= 4
        assert len(bundle.edges) >= 4
        bundles.append(bundle)

    # Also test combining all 5 official events via GS1 event ingestion (shared SGTIN/SSCC/PGLN/SGLN must merge!)
    event_bundles = [
        parse_event_data_file(p.read_bytes(), p.name, "gs1-official-combined")
        for p in fixture_files
    ]
    merged = merge_parsed_bundles(None, event_bundles, "gs1-official-combined")

    events = [n for n in merged.nodes if n.node_type == NodeType.ACTIVITY_EVENT]
    assert len(events) == 5

    # Verify shared EPCs (SGTIN 0614141.107346.2018 & SSCC 0614141.1234567890) create NEXT_STAGE continuity!
    next_stage_edges = [e for e in merged.edges if e.edge_type == EdgeType.NEXT_STAGE]
    assert len(next_stage_edges) >= 2

    # Ensure shared SGTIN 0614141.107346.2018 was NOT duplicated across Material and Product
    sgtin_matches = [
        n for n in merged.nodes if "0614141.107346.2018" in str(n.properties.get("epc_uri", ""))
    ]
    assert len(sgtin_matches) == 1
    assert sgtin_matches[0].node_type == NodeType.PRODUCT


def test_realistic_cold_chain_epcis_scenario_knowledge_graph() -> None:
    """Validate end-to-end 5-event cold-chain biologics EPCIS 2.0 traceability & graph semantics."""
    path = SAMPLES_DIR / "epcis_cold_chain_traceability.jsonld"
    bundle = parse_supply_chain_file(path.read_bytes(), path.name, "epcis-cold-chain-test")

    assert bundle.rows_total == 5
    assert bundle.rows_accepted == 5
    assert bundle.rows_rejected == 0

    by_id = {n.id: n for n in bundle.nodes}
    assert any(n.label == "mRNA Antigen Bulk Solution (Lot 88)" and n.node_type == NodeType.MATERIAL for n in bundle.nodes)
    assert any(n.label == "mRNA-Vax 10-Dose Vial Box #1001" and n.node_type == NodeType.PRODUCT for n in bundle.nodes)
    assert any(n.node_type == NodeType.SHIPMENT and "SSCC" in n.label or "Cryo Pallet" in n.label for n in bundle.nodes)

    # All 3 Master Data BusinessLocations should carry verified GPS coordinates
    facs = [n for n in bundle.nodes if n.node_type == NodeType.FACILITY]
    assert len(facs) == 3
    assert all(f.coordinates is not None for f in facs)

    # Verify chronological NEXT_STAGE chain + sensor readings + ILMD attributes on graph nodes
    next_edges = [e for e in bundle.edges if e.edge_type == EdgeType.NEXT_STAGE]
    assert len(next_edges) >= 3

    tx_event = next(
        n for n in bundle.nodes
        if n.node_type == NodeType.ACTIVITY_EVENT and n.activity_type == ActivityType.TRANSPORTATION
    )
    assert tx_event.label == "Outbound Dispatch"
    assert tx_event.properties.get("epcis_event_type") == "TransactionEvent"
    assert tx_event.properties.get("biz_step") == "shipping"
    assert tx_event.properties.get("disposition") == "in_transit"
    assert tx_event.properties.get("action") == "ADD"
    assert "DESADV-772" in str(tx_event.properties.get("biz_transactions", ""))
    assert "4.1 CEL" in str(tx_event.properties.get("sensor_readings", ""))

    box_1001 = next(n for n in bundle.nodes if "1001" in n.label and n.node_type == NodeType.PRODUCT)
    assert box_1001.properties.get("epc_uri") == "urn:epc:id:sgtin:7612345.090001.1001"
    assert box_1001.properties.get("lotNumber") == "HVX-2026-03A"
    assert box_1001.provenance.confidence == ConfidenceLevel.VERIFIED
    assert len(by_id) >= 13


def test_realistic_laptop_epcis_scenario_with_gaps_and_cbv_uris() -> None:
    """Verify full CBV URNs, Digital Link / URN parsing, and missing-location gap detection."""
    path = SAMPLES_DIR / "epcis_laptop_multi_tier_traceability.jsonld"
    bundle = parse_epcis_bytes(path.read_bytes(), path.name, "epcis-laptop-test")

    assert bundle.rows_total == 4
    assert bundle.rows_accepted == 4
    assert bundle.rows_rejected == 0

    rotterdam = next(n for n in bundle.nodes if "Rotterdam" in n.label)
    assert rotterdam.node_type == NodeType.FACILITY
    assert rotterdam.coordinates is None
    assert rotterdam.provenance.completeness.value == "missing_location"


def test_live_neo4j_epcis_upload_trace_gaps_and_cleanup() -> None:
    """End-to-end validation against live Neo4j AuraDB: ingest EPCIS -> verify graph, trace, gaps, chat, cleanup."""
    path = SAMPLES_DIR / "epcis_cold_chain_traceability.jsonld"
    ds_id = "epcis-cold-chain-e2e-val"

    with TestClient(app) as client:
        try:
            up_res = client.post(
                "/api/upload",
                data={"dataset_id": ds_id, "replace": "true"},
                files={"file": (path.name, path.read_bytes(), "application/ld+json")},
            )
            assert up_res.status_code == 200, up_res.text
            up_body = up_res.json()
            assert up_body["rows_accepted"] == 5
            assert up_body["nodes_upserted"] >= 13
            assert up_body["edges_upserted"] >= 20

            graph_res = client.get(f"/api/graph?dataset_id={ds_id}")
            assert graph_res.status_code == 200
            g = graph_res.json()
            assert g["stats"]["mapped_facility_count"] == 3
            assert g["stats"]["unmapped_facility_count"] == 0

            # Trace downstream from mRNA Antigen Bulk Solution (Lot 88) to Hospital Pharmacy & Boston Depot
            antigen = next(n for n in g["nodes"] if "Antigen" in n["label"])
            trace_res = client.get(f"/api/trace/{antigen['id']}?direction=downstream&dataset_id={ds_id}")
            assert trace_res.status_code == 200
            tr = trace_res.json()
            traced_labels = {n["label"] for n in g["nodes"] if n["id"] in tr["downstream_node_ids"]}
            assert any("mRNA-Vax 10-Dose Vial Box #1001" in lbl for lbl in traced_labels)
            assert any("Boston Cold Distribution Vault" in lbl for lbl in traced_labels)
            assert any("Baystate Medical Center" in lbl for lbl in traced_labels)

            # Query the live ingested EPCIS graph using our Cypher 25 Chatbot
            chat_res = client.post(
                "/api/chat/ask",
                json={
                    "question": "Trace the suppliers, facilities, and shipments in this dataset.",
                    "dataset_id": ds_id,
                    "llm_config": {"provider": "schema_planner"},
                },
            )
            assert chat_res.status_code == 200
            cb = chat_res.json()
            assert len(cb["cypher_queries"]) >= 1
            assert all(q["explain_ok"] for q in cb["cypher_queries"])
            assert len(cb["citations"]) > 0
        finally:
            client.delete(f"/api/datasets/{ds_id}")
