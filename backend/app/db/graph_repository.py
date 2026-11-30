from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from app.db.neo4j_client import Neo4jClient
from app.domain.models import (
    ActivityType,
    CanonicalGraphResponse,
    CompletenessStatus,
    ConfidenceLevel,
    Coordinates,
    DatasetSummary,
    EdgeType,
    GraphEdge,
    GraphNode,
    GraphStats,
    NodeType,
    ParsedGraphBundle,
    Provenance,
    TraceResponse,
)


def _serialize_props(props: dict[str, Any]) -> str:
    cleaned = {k: v for k, v in props.items() if v is not None}
    return json.dumps(cleaned, default=str)


def _deserialize_props(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _record_to_node(record: dict[str, Any]) -> GraphNode:
    lat = record.get("latitude")
    lon = record.get("longitude")
    coords = (
        Coordinates(latitude=float(lat), longitude=float(lon))
        if lat is not None and lon is not None
        else None
    )
    act_raw = record.get("activity_type")
    activity_type = ActivityType(act_raw) if act_raw else None
    updated_raw = record.get("updated_at")
    updated_at = (
        datetime.fromisoformat(updated_raw)
        if isinstance(updated_raw, str) and updated_raw
        else datetime.now(timezone.utc)
    )
    return GraphNode(
        id=str(record["id"]),
        label=str(record["label"]),
        node_type=NodeType(str(record["node_type"])),
        activity_type=activity_type,
        coordinates=coords,
        properties=_deserialize_props(record.get("properties_json")),
        provenance=Provenance(
            dataset_id=str(record.get("dataset_id") or "default"),
            source=record.get("source"),
            source_row=record.get("source_row"),
            confidence=ConfidenceLevel(str(record.get("confidence") or "unknown")),
            completeness=CompletenessStatus(str(record.get("completeness") or "partial")),
            notes=record.get("notes"),
            updated_at=updated_at,
        ),
    )


def _record_to_edge(record: dict[str, Any]) -> GraphEdge:
    updated_raw = record.get("updated_at")
    updated_at = (
        datetime.fromisoformat(updated_raw)
        if isinstance(updated_raw, str) and updated_raw
        else datetime.now(timezone.utc)
    )
    return GraphEdge(
        id=str(record["id"]),
        source_id=str(record["source_id"]),
        target_id=str(record["target_id"]),
        edge_type=EdgeType(str(record["edge_type"])),
        label=record.get("label"),
        properties=_deserialize_props(record.get("properties_json")),
        provenance=Provenance(
            dataset_id=str(record.get("dataset_id") or "default"),
            source=record.get("source"),
            source_row=record.get("source_row"),
            confidence=ConfidenceLevel(str(record.get("confidence") or "unknown")),
            completeness=CompletenessStatus(str(record.get("completeness") or "partial")),
            notes=record.get("notes"),
            updated_at=updated_at,
        ),
    )


class GraphRepository:
    """Canonical Neo4j persistence and traceability query repository."""

    def __init__(self, client: Neo4jClient) -> None:
        self._client = client

    def delete_dataset(self, dataset_id: str) -> dict[str, int]:
        """Remove a dataset cleanly without deleting canonical nodes shared by other datasets."""
        def _op(session: Any) -> dict[str, int]:
            edge_res = session.run(
                """
                MATCH ()-[r]->()
                WHERE $dataset_id IN coalesce(r.dataset_ids, [r.dataset_id])
                WITH r, [d IN coalesce(r.dataset_ids, [r.dataset_id]) WHERE d <> $dataset_id] AS remaining
                FOREACH (_ IN CASE WHEN size(remaining) = 0 THEN [1] ELSE [] END | DELETE r)
                FOREACH (_ IN CASE WHEN size(remaining) > 0 THEN [1] ELSE [] END |
                    SET r.dataset_ids = remaining, r.dataset_id = remaining[0]
                )
                RETURN count(r) AS affected_edges
                """,
                dataset_id=dataset_id,
            ).single()

            node_res = session.run(
                """
                MATCH (n)
                WHERE $dataset_id IN coalesce(n.dataset_ids, [n.dataset_id])
                WITH n, [d IN coalesce(n.dataset_ids, [n.dataset_id]) WHERE d <> $dataset_id] AS remaining
                FOREACH (_ IN CASE WHEN size(remaining) = 0 THEN [1] ELSE [] END | DETACH DELETE n)
                FOREACH (_ IN CASE WHEN size(remaining) > 0 THEN [1] ELSE [] END |
                    SET n.dataset_ids = remaining, n.dataset_id = remaining[0]
                )
                RETURN count(n) AS affected_nodes
                """,
                dataset_id=dataset_id,
            ).single()

            return {
                "affected_nodes": int(node_res["affected_nodes"]) if node_res else 0,
                "affected_edges": int(edge_res["affected_edges"]) if edge_res else 0,
            }

        return self._client.run_session(_op)

    def upsert_bundle(self, bundle: ParsedGraphBundle, replace: bool = True) -> dict[str, int]:
        """Idempotently MERGE canonical nodes and typed relationships into Neo4j."""
        if replace:
            self.delete_dataset(bundle.dataset_id)

        nodes_by_type: dict[NodeType, list[dict[str, Any]]] = {}
        for node in bundle.nodes:
            payload = {
                "id": node.id,
                "label": node.label,
                "node_type": node.node_type.value,
                "activity_type": node.activity_type.value if node.activity_type else None,
                "latitude": node.coordinates.latitude if node.coordinates else None,
                "longitude": node.coordinates.longitude if node.coordinates else None,
                "properties_json": _serialize_props(node.properties),
                "dataset_id": bundle.dataset_id,
                "source": node.provenance.source,
                "source_row": node.provenance.source_row,
                "confidence": node.provenance.confidence.value,
                "completeness": node.provenance.completeness.value,
                "notes": node.provenance.notes,
                "updated_at": node.provenance.updated_at.isoformat(),
            }
            nodes_by_type.setdefault(node.node_type, []).append(payload)

        edges_by_type: dict[EdgeType, list[dict[str, Any]]] = {}
        for edge in bundle.edges:
            payload = {
                "id": edge.id,
                "source_id": edge.source_id,
                "target_id": edge.target_id,
                "edge_type": edge.edge_type.value,
                "label": edge.label or edge.edge_type.value,
                "properties_json": _serialize_props(edge.properties),
                "dataset_id": bundle.dataset_id,
                "source": edge.provenance.source,
                "source_row": edge.provenance.source_row,
                "confidence": edge.provenance.confidence.value,
                "completeness": edge.provenance.completeness.value,
                "notes": edge.provenance.notes,
                "updated_at": edge.provenance.updated_at.isoformat(),
            }
            edges_by_type.setdefault(edge.edge_type, []).append(payload)

        def _op(session: Any) -> dict[str, int]:
            nodes_upserted = 0
            edges_upserted = 0
            for node_type, rows in nodes_by_type.items():
                label = node_type.value
                res = session.run(
                    f"""
                    UNWIND $rows AS row
                    MERGE (n:{label} {{id: row.id}})
                    SET n.label = row.label,
                        n.node_type = row.node_type,
                        n.activity_type = coalesce(row.activity_type, n.activity_type),
                        n.latitude = coalesce(row.latitude, n.latitude),
                        n.longitude = coalesce(row.longitude, n.longitude),
                        n.properties_json = row.properties_json,
                        n.dataset_id = row.dataset_id,
                        n.dataset_ids = CASE
                            WHEN n.dataset_ids IS NULL THEN [row.dataset_id]
                            WHEN NOT row.dataset_id IN n.dataset_ids THEN n.dataset_ids + row.dataset_id
                            ELSE n.dataset_ids
                        END,
                        n.source = coalesce(row.source, n.source),
                        n.source_row = coalesce(row.source_row, n.source_row),
                        n.confidence = row.confidence,
                        n.completeness = row.completeness,
                        n.notes = coalesce(row.notes, n.notes),
                        n.updated_at = row.updated_at
                    RETURN count(n) AS count
                    """,
                    rows=rows,
                ).single()
                nodes_upserted += int(res["count"]) if res else 0

            for edge_type, rows in edges_by_type.items():
                rel = edge_type.value
                res = session.run(
                    f"""
                    UNWIND $rows AS row
                    MATCH (s {{id: row.source_id}})
                    MATCH (t {{id: row.target_id}})
                    MERGE (s)-[r:{rel} {{id: row.id}}]->(t)
                    SET r.edge_type = row.edge_type,
                        r.label = row.label,
                        r.properties_json = row.properties_json,
                        r.dataset_id = row.dataset_id,
                        r.dataset_ids = CASE
                            WHEN r.dataset_ids IS NULL THEN [row.dataset_id]
                            WHEN NOT row.dataset_id IN r.dataset_ids THEN r.dataset_ids + row.dataset_id
                            ELSE r.dataset_ids
                        END,
                        r.source = coalesce(row.source, r.source),
                        r.source_row = coalesce(row.source_row, r.source_row),
                        r.confidence = row.confidence,
                        r.completeness = row.completeness,
                        r.notes = coalesce(row.notes, r.notes),
                        r.updated_at = row.updated_at
                    RETURN count(r) AS count
                    """,
                    rows=rows,
                ).single()
                edges_upserted += int(res["count"]) if res else 0

            return {"nodes_upserted": nodes_upserted, "edges_upserted": edges_upserted}

        return self._client.run_session(_op)

    def list_datasets(self) -> list[DatasetSummary]:
        rows = self._client.run_session(
            lambda session: session.run(
                """
                MATCH (n)
                UNWIND coalesce(n.dataset_ids, [n.dataset_id]) AS ds
                WITH ds, collect(DISTINCT n) AS ns
                OPTIONAL MATCH ()-[r]->()
                WHERE ds IN coalesce(r.dataset_ids, [r.dataset_id])
                RETURN ds AS dataset_id,
                       [x IN ns WHERE x.source IS NOT NULL | x.source] AS sources,
                       size(ns) AS node_count,
                       count(DISTINCT r) AS edge_count,
                       size([x IN ns WHERE x.node_type = 'Facility' AND x.latitude IS NOT NULL AND x.longitude IS NOT NULL]) AS mapped_facilities,
                       size([x IN ns WHERE x.node_type = 'Facility' AND (x.latitude IS NULL OR x.longitude IS NULL)]) AS unmapped_facilities,
                       [x IN ns | coalesce(x.confidence, 'unknown')] AS confidences
                ORDER BY dataset_id ASC
                """
            ).data()
        )

        summaries: list[DatasetSummary] = []
        for row in rows:
            if not row.get("dataset_id"):
                continue
            conf_counts = dict(Counter(row.get("confidences") or []))
            unique_sources = sorted({str(s) for s in (row.get("sources") or []) if s})
            summaries.append(
                DatasetSummary(
                    dataset_id=str(row["dataset_id"]),
                    source_names=unique_sources,
                    node_count=int(row["node_count"]),
                    edge_count=int(row["edge_count"]),
                    mapped_facility_count=int(row["mapped_facilities"]),
                    unmapped_facility_count=int(row["unmapped_facilities"]),
                    confidence_counts=conf_counts,
                )
            )
        return summaries

    def get_graph(
        self,
        dataset_id: str | None = None,
        node_types: list[str] | None = None,
        activity_types: list[str] | None = None,
        confidence: str | None = None,
    ) -> CanonicalGraphResponse:
        def _op(session: Any) -> tuple[list[GraphNode], list[GraphEdge]]:
            node_rows = session.run(
                """
                MATCH (n)
                WHERE ($dataset_id IS NULL OR $dataset_id IN coalesce(n.dataset_ids, [n.dataset_id]))
                  AND ($node_types IS NULL OR n.node_type IN $node_types)
                  AND ($activity_types IS NULL OR n.node_type <> 'ActivityEvent' OR n.activity_type IN $activity_types)
                  AND ($confidence IS NULL OR n.confidence = $confidence)
                RETURN n.id AS id,
                       n.label AS label,
                       n.node_type AS node_type,
                       n.activity_type AS activity_type,
                       n.latitude AS latitude,
                       n.longitude AS longitude,
                       n.properties_json AS properties_json,
                       n.dataset_id AS dataset_id,
                       n.source AS source,
                       n.source_row AS source_row,
                       n.confidence AS confidence,
                       n.completeness AS completeness,
                       n.notes AS notes,
                       n.updated_at AS updated_at
                ORDER BY n.node_type ASC, n.label ASC
                """,
                dataset_id=dataset_id,
                node_types=node_types if node_types else None,
                activity_types=activity_types if activity_types else None,
                confidence=confidence,
            ).data()

            parsed_nodes = [_record_to_node(r) for r in node_rows]
            node_id_set = [n.id for n in parsed_nodes]

            edge_rows: list[dict[str, Any]] = []
            if node_id_set:
                edge_rows = session.run(
                    """
                    MATCH (s)-[r]->(t)
                    WHERE s.id IN $node_ids
                      AND t.id IN $node_ids
                      AND ($dataset_id IS NULL OR $dataset_id IN coalesce(r.dataset_ids, [r.dataset_id]))
                    RETURN r.id AS id,
                           s.id AS source_id,
                           t.id AS target_id,
                           coalesce(r.edge_type, type(r)) AS edge_type,
                           r.label AS label,
                           r.properties_json AS properties_json,
                           r.dataset_id AS dataset_id,
                           r.source AS source,
                           r.source_row AS source_row,
                           r.confidence AS confidence,
                           r.completeness AS completeness,
                           r.notes AS notes,
                           r.updated_at AS updated_at
                    """,
                    node_ids=node_id_set,
                    dataset_id=dataset_id,
                ).data()

            return parsed_nodes, [_record_to_edge(r) for r in edge_rows]

        nodes, edges = self._client.run_session(_op)

        node_type_counts = dict(Counter(n.node_type.value for n in nodes))
        activity_type_counts = dict(
            Counter(n.activity_type.value for n in nodes if n.activity_type is not None)
        )
        mapped_facs = sum(
            1 for n in nodes if n.node_type == NodeType.FACILITY and n.coordinates is not None
        )
        unmapped_facs = sum(
            1 for n in nodes if n.node_type == NodeType.FACILITY and n.coordinates is None
        )

        return CanonicalGraphResponse(
            dataset_id=dataset_id,
            nodes=nodes,
            edges=edges,
            stats=GraphStats(
                node_count=len(nodes),
                edge_count=len(edges),
                node_type_counts=node_type_counts,
                activity_type_counts=activity_type_counts,
                mapped_facility_count=mapped_facs,
                unmapped_facility_count=unmapped_facs,
            ),
        )

    def trace_node(
        self,
        node_id: str,
        direction: str = "both",
        max_depth: int = 8,
        dataset_id: str | None = None,
    ) -> TraceResponse:
        """Trace upstream suppliers/events and/or downstream destinations from a canonical node."""
        depth = max(1, min(max_depth, 12))

        def _op(session: Any) -> tuple[set[str], set[str], set[str]]:
            root_exists = session.run(
                "MATCH (n {id: $node_id}) RETURN n.id AS id", node_id=node_id
            ).single()
            if not root_exists:
                raise KeyError(f"Node '{node_id}' not found")

            upstream_nodes: set[str] = set()
            downstream_nodes: set[str] = set()
            edge_ids: set[str] = set()

            if direction in {"upstream", "both"}:
                up_res = session.run(
                    f"""
                    MATCH p = (u)-[r*1..{depth}]->(root {{id: $node_id}})
                    WHERE $dataset_id IS NULL
                       OR ALL(rel IN r WHERE $dataset_id IN coalesce(rel.dataset_ids, [rel.dataset_id]))
                    UNWIND nodes(p) AS n
                    UNWIND relationships(p) AS rel
                    RETURN collect(DISTINCT n.id) AS node_ids,
                           collect(DISTINCT rel.id) AS edge_ids
                    """,
                    node_id=node_id,
                    dataset_id=dataset_id,
                ).single()
                if up_res:
                    upstream_nodes.update(up_res["node_ids"] or [])
                    edge_ids.update(up_res["edge_ids"] or [])

            if direction in {"downstream", "both"}:
                down_res = session.run(
                    f"""
                    MATCH p = (root {{id: $node_id}})-[r*1..{depth}]->(d)
                    WHERE $dataset_id IS NULL
                       OR ALL(rel IN r WHERE $dataset_id IN coalesce(rel.dataset_ids, [rel.dataset_id]))
                    UNWIND nodes(p) AS n
                    UNWIND relationships(p) AS rel
                    RETURN collect(DISTINCT n.id) AS node_ids,
                           collect(DISTINCT rel.id) AS edge_ids
                    """,
                    node_id=node_id,
                    dataset_id=dataset_id,
                ).single()
                if down_res:
                    downstream_nodes.update(down_res["node_ids"] or [])
                    edge_ids.update(down_res["edge_ids"] or [])

            return upstream_nodes, downstream_nodes, edge_ids

        upstream_nodes, downstream_nodes, edge_ids = self._client.run_session(_op)

        upstream_nodes.discard(node_id)
        downstream_nodes.discard(node_id)
        all_nodes = sorted({node_id, *upstream_nodes, *downstream_nodes})

        return TraceResponse(
            root_node_id=node_id,
            direction=direction,
            max_depth=depth,
            node_ids=all_nodes,
            edge_ids=sorted(edge_ids),
            upstream_node_ids=sorted(upstream_nodes),
            downstream_node_ids=sorted(downstream_nodes),
        )
