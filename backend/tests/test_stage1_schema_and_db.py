from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError

from app.domain.models import (
    ActivityType,
    CompletenessStatus,
    ConfidenceLevel,
    Coordinates,
    EdgeType,
    FacilityProperties,
    GraphEdge,
    GraphNode,
    NodeType,
    Provenance,
)
from app.main import app


def test_facility_coordinates_must_be_complete_pair() -> None:
    with pytest.raises(ValidationError):
        FacilityProperties(city="Shenzhen", latitude=22.5431, longitude=None)

    valid_missing = FacilityProperties(city="Shenzhen", latitude=None, longitude=None)
    assert valid_missing.latitude is None

    valid_coords = FacilityProperties(city="Shenzhen", latitude=22.5431, longitude=114.0579)
    assert valid_coords.longitude == 114.0579


def test_graph_edge_rejects_self_loop() -> None:
    prov = Provenance(dataset_id="laptop-demo", confidence=ConfidenceLevel.VERIFIED)
    with pytest.raises(ValidationError):
        GraphEdge(
            id="edge-1",
            source_id="node-1",
            target_id="node-1",
            edge_type=EdgeType.OCCURRED_AT,
            provenance=prov,
        )


def test_canonical_node_with_shared_provenance() -> None:
    prov = Provenance(
        dataset_id="laptop-demo",
        source="lenovo_chain.csv",
        source_row=3,
        confidence=ConfidenceLevel.INFERRED,
        completeness=CompletenessStatus.MISSING_LOCATION,
    )
    node = GraphNode(
        id="evt-mfg-1",
        label="Laptop Motherboard Assembly",
        node_type=NodeType.ACTIVITY_EVENT,
        activity_type=ActivityType.MANUFACTURING,
        coordinates=Coordinates(longitude=121.5654, latitude=25.033),
        properties={"batch": "MB-2026-01"},
        provenance=prov,
    )
    assert node.activity_type == ActivityType.MANUFACTURING
    assert node.provenance.confidence == ConfidenceLevel.INFERRED


def test_api_schema_endpoint() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/schema")
        assert resp.status_code == 200
        data = resp.json()
        assert "ActivityEvent" in data["node_types"]
        assert "Facility" in data["node_types"]
        assert "Manufacturing" in data["activity_types"]
        assert "Warehousing" in data["activity_types"]
        assert "Transportation" in data["activity_types"]


def test_api_health_and_live_neo4j_connectivity() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        assert payload["status"] == "ok"
        assert payload["neo4j"]["connected"] is True
        assert payload["neo4j"]["constraints_count"] >= 6
