import json
from fastapi.testclient import TestClient

from app.domain.models import ActivityType, NodeType
from app.ingestion.gs1_parser import parse_event_data_file, parse_master_data_file
from app.ingestion.parser import parse_supply_chain_file
from app.main import app


def test_generic_arbitrary_csv_columns() -> None:
    csv_text = "\n".join(
        [
            "step_name,stage,vendor,origin_facility,lat,lng,inputs,product,date,confidence",
            "Roast Arabica Beans,Manufacturing,Andes Roasters,Bogota Roastery,4.711,-74.0721,Green Coffee Beans,Espresso Roast 1kg,2026-04-01,verified",
            "Ship to Cafe,Transport,Andes Logistics,Bogota Roastery,4.711,-74.0721,Espresso Roast 1kg,Espresso Roast 1kg,,inferred",
        ]
    )
    bundle = parse_supply_chain_file(csv_text.encode("utf-8"), "coffee_custom.csv")
    assert bundle.rows_accepted == 2
    assert bundle.rows_rejected == 0

    events = [n for n in bundle.nodes if n.node_type == NodeType.ACTIVITY_EVENT]
    assert len(events) == 2
    assert any(e.activity_type == ActivityType.MANUFACTURING for e in events)
    assert any(e.activity_type == ActivityType.TRANSPORTATION for e in events)

    fac = next(n for n in bundle.nodes if n.node_type == NodeType.FACILITY)
    assert fac.coordinates is not None
    assert abs(fac.coordinates.latitude - 4.711) < 0.001


def test_generic_nested_json_and_jsonl() -> None:
    nested_json = json.dumps(
        {
            "events": [
                {
                    "event_id": "j-01",
                    "stage": "Assembly",
                    "event": "Assemble Industrial Sensor",
                    "who": "SensorWorks GmbH",
                    "where": {"name": "Stuttgart Lab", "lat": 48.7758, "lon": 9.1829},
                    "inputs": ["MEMS Chip", "Aluminum Housing"],
                    "output": "IoT Vibration Sensor",
                    "when": "2026-05-10T09:00:00Z",
                    "confidence": "verified",
                }
            ]
        }
    ).encode("utf-8")

    bundle = parse_supply_chain_file(nested_json, "sensor_events.json")
    assert bundle.rows_accepted == 1
    labels = {n.label for n in bundle.nodes}
    assert "Assemble Industrial Sensor" in labels
    assert "SensorWorks GmbH" in labels
    assert "MEMS Chip" in labels
    assert "Aluminum Housing" in labels
    assert "IoT Vibration Sensor" in labels

    # Single-owner site metadata folded cleanly onto SensorWorks GmbH
    org = next(n for n in bundle.nodes if n.label == "SensorWorks GmbH")
    assert org.coordinates is not None
    assert abs(org.coordinates.longitude - 9.1829) < 0.001
    assert org.properties.get("location_name") == "Stuttgart Lab"

    # NDJSON / JSONL
    jsonl_bytes = "\n".join(
        [
            json.dumps({"type": "Facility", "name": "Osaka Wafer Fab", "lat": 34.6937, "lng": 135.5023}),
            json.dumps({"type": "Product", "name": "Power IC", "sku": "PIC-900"}),
        ]
    ).encode("utf-8")
    m_bundle = parse_master_data_file(jsonl_bytes, "master_items.jsonl")
    assert m_bundle.rows_accepted == 2
    assert any(n.node_type == NodeType.FACILITY and n.coordinates is not None for n in m_bundle.nodes)
    assert any(n.node_type == NodeType.PRODUCT and n.label == "Power IC" for n in m_bundle.nodes)


def test_generic_multi_section_and_graph_json() -> None:
    multi_json = json.dumps(
        {
            "master": [
                {"kind": "Facility", "name": "Milan Mill", "lat": 45.4642, "lon": 9.19},
                {"kind": "Organization", "name": "Lombardy Textiles", "role": "Manufacturer"},
            ],
            "events": [
                {
                    "event_id": "tx-1",
                    "stage": "Manufacturing",
                    "event": "Weave Organic Cotton",
                    "actor": "Lombardy Textiles",
                    "facility": "Milan Mill",
                    "inputs": "Organic Yarn",
                    "outputs": "Denim Roll",
                }
            ],
        }
    ).encode("utf-8")

    bundle = parse_supply_chain_file(multi_json, "apparel_sections.json")
    assert bundle.rows_accepted == 3
    org = next(n for n in bundle.nodes if n.label == "Lombardy Textiles")
    assert org.coordinates is not None
    assert abs(org.coordinates.latitude - 45.4642) < 0.001
    assert org.properties.get("location_name") == "Milan Mill"

    graph_json = json.dumps(
        {
            "nodes": [
                {"id": "n1", "label": "Tokyo Hub", "type": "Facility", "lat": 35.6762, "lon": 139.6503},
                {"id": "n2", "label": "OLED Panel", "type": "Material"},
            ],
            "edges": [{"source": "n1", "target": "n2", "type": "PRODUCES"}],
        }
    ).encode("utf-8")
    g_bundle = parse_supply_chain_file(graph_json, "direct_graph.json")
    assert len(g_bundle.nodes) == 2
    assert len(g_bundle.edges) == 1


def test_api_upload_generic_json_end_to_end() -> None:
    ds_id = "test-stage6-json"
    master_json = json.dumps(
        [
            {"kind": "Facility", "name": "Munich Test Lab", "lat": 48.1351, "lon": 11.582},
            {"kind": "Organization", "name": "Bavaria Optics", "role": "Supplier"},
        ]
    ).encode("utf-8")
    event_json = json.dumps(
        [
            {
                "event_id": "opt-1",
                "stage": "Manufacturing",
                "event": "Polish Camera Lens",
                "actor": "Bavaria Optics",
                "facility": "Munich Test Lab",
                "inputs": "Optical Glass",
                "outputs": "50mm Lens",
                "date": "2026-06-01",
            }
        ]
    ).encode("utf-8")

    with TestClient(app) as client:
        client.delete(f"/api/datasets/{ds_id}")
        resp = client.post(
            "/api/upload/linked",
            data={"dataset_id": ds_id, "replace": "true"},
            files=[
                ("master_files", ("master.json", master_json, "application/json")),
                ("event_files", ("events.json", event_json, "application/json")),
            ],
        )
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        assert payload["graph"]["stats"]["mapped_facility_count"] == 1
        assert payload["graph"]["stats"]["event_count"] >= 1
        client.delete(f"/api/datasets/{ds_id}")
