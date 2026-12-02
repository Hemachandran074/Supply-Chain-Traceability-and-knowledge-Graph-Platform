"""Tests for the Neo4j Cypher 25 skill-compliant SupplyChainKG conversational chatbot."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from app.chat.cypher_guard import CypherGuard, CypherValidationError
from app.chat.models import ChatLLMOverride, ChatRequest
from app.chat.service import SupplyChainChatService
from app.config import get_settings
from app.db.neo4j_client import Neo4jClient
from app.main import app


class _DummyNeo4j:
    """Minimal stub for static CypherGuard unit tests without network access."""

    def run_session(self, fn):  # pragma: no cover - unused in static checks
        raise RuntimeError("No DB in static unit test")


def test_cypher_guard_write_gate_and_traps() -> None:
    guard = CypherGuard(_DummyNeo4j(), cypher_25_supported=True)  # type: ignore[arg-type]
    allowed = {"Organization", "Facility", "Material", "Product", "Shipment", "ActivityEvent"}

    # Write & DDL clauses must be blocked
    for bad in [
        "MATCH (n:Organization) CREATE (m:Organization {id: 'x'}) RETURN m.id",
        "MERGE (n:Product {id: 'p1'}) RETURN n.id",
        "MATCH (n:Facility {id: 'f1'}) SET n.label = 'x' RETURN n.id",
        "MATCH (n:Material {id: 'm1'}) DETACH DELETE n",
        "MATCH (n:Shipment) CALL apoc.refactor.rename.label('Shipment', 'Pkg', [])",
    ]:
        with pytest.raises(CypherValidationError):
            guard.sanitize_and_validate(bad, allowed_labels=allowed)

    # Syntax traps must be blocked
    for trap in [
        "MATCH (n) RETURN n.id",  # label-free MATCH
        "MATCH (n:Organization) RETURN *",  # RETURN *
        "MATCH (n:Organization) WHERE n.label = null RETURN n.id",  # = null
        "-- sql comment\nMATCH (n:Organization) RETURN n.id",  # -- comment
        "MATCH (n:Organization) RETURN id(n) AS nid",  # deprecated id(n)
        "MATCH (n:UnknownLabel) RETURN n.id",  # schema hallucination
        "MATCH (n:Product) RETURN n.id ORDER BY n.label AS lbl DESC",  # AS inside ORDER BY
    ]:
        with pytest.raises(CypherValidationError):
            guard.sanitize_and_validate(trap, allowed_labels=allowed)


def test_cypher_guard_normalizes_cypher25_and_limit() -> None:
    guard = CypherGuard(_DummyNeo4j(), cypher_25_supported=True)  # type: ignore[arg-type]
    allowed = {"Organization", "Material", "Product"}

    cleaned = guard.sanitize_and_validate(
        """```cypher
        MATCH (o:Organization)-[:SUPPLIES]->(m:Material)
        MATCH (o)
        WHERE toLower(m.label) CONTAINS 'lithium'
        RETURN o.id AS org_id, o.label AS supplier, m.id AS item_id, m.label AS material
        ```""",
        allowed_labels=allowed,
    )
    assert cleaned.startswith("CYPHER 25\n")
    assert "LIMIT 25" in cleaned

    # String literals containing write words like 'create' must still pass read gate
    with_lit = guard.sanitize_and_validate(
        "CYPHER 25 MATCH (p:Product) WHERE toLower(p.label) CONTAINS 'create' RETURN p.id AS id",
        allowed_labels=allowed,
    )
    assert with_lit.startswith("CYPHER 25")

    # Repeated CYPHER 25 after UNION ALL must be stripped automatically
    union_q = guard.sanitize_and_validate(
        "CYPHER 25 MATCH (o:Organization) RETURN o.id AS id LIMIT 5 "
        "UNION ALL CYPHER 25 MATCH (p:Product) RETURN p.id AS id LIMIT 5",
        allowed_labels=allowed,
    )
    assert union_q.count("CYPHER 25") == 1


def test_live_neo4j_chat_status_and_grounded_queries() -> None:
    settings = get_settings()
    neo4j = Neo4jClient(settings)
    svc = SupplyChainChatService(neo4j, settings)

    status = svc.get_status()
    assert status.neo4j_connected is True
    assert status.cypher_25_enabled is True
    assert "Organization" in status.node_labels
    assert "SUPPLIES" in status.relationship_types

    # Test real grounded query against live Neo4j AuraDB (schema_planner verifies Cypher 25 + EXPLAIN + AuraDB records)
    resp = svc.ask(
        ChatRequest(
            question="Who supplies what in the EV battery supply chain?",
            dataset_id="ev-battery-supply-chain",
            llm_config=ChatLLMOverride(provider="schema_planner"),
        )
    )
    assert resp.mode == "schema_planner"
    assert len(resp.cypher_queries) >= 1
    assert all(q.explain_ok for q in resp.cypher_queries)
    assert all(q.cypher.startswith("CYPHER 25") for q in resp.cypher_queries)
    assert len(resp.citations) > 0
    assert "Pilbara" in resp.answer or "CATL" in resp.answer or "Tianqi" in resp.answer

    # Test FastAPI HTTP endpoints via TestClient
    with TestClient(app) as client:
        st_res = client.get("/api/chat/status")
        assert st_res.status_code == 200
        assert st_res.json()["cypher_25_enabled"] is True

        ask_res = client.post(
            "/api/chat/ask",
            json={
                "question": "Summarize the facilities and missing locations in this dataset.",
                "dataset_id": "laptop-supply-chain",
                "llm_config": {"provider": "schema_planner"},
            },
        )
        assert ask_res.status_code == 200
        body = ask_res.json()
        assert body["dataset_id"] == "laptop-supply-chain"
        assert len(body["cypher_queries"]) >= 1
        assert body["cypher_queries"][0]["explain_ok"] is True
        assert len(body["answer"]) > 20
