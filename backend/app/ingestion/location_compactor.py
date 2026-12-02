from __future__ import annotations

from app.domain.models import (
    CompletenessStatus,
    EdgeType,
    GraphEdge,
    GraphNode,
    NodeType,
)


def compact_location_nodes(
    nodes: list[GraphNode],
    edges: list[GraphEdge],
) -> tuple[list[GraphNode], list[GraphEdge]]:
    """
    Keep Location as entity metadata by default, and retain a separate Facility
    node only when the location itself participates in meaningful graph relationships:
    - serves as a Shipment/Event route endpoint (DISPATCHES or DESTINED_FOR)
    - is shared by 2+ events or 2+ organizations
    - has no associated Organization to carry its location metadata
    """
    node_by_id = {n.id: n for n in nodes}
    edges_to_node: dict[str, list[GraphEdge]] = {}
    edges_from_node: dict[str, list[GraphEdge]] = {}
    for edge in edges:
        edges_to_node.setdefault(edge.target_id, []).append(edge)
        edges_from_node.setdefault(edge.source_id, []).append(edge)

    removed_fac_ids: set[str] = set()
    removed_edge_ids: set[str] = set()

    for node in nodes:
        if node.node_type != NodeType.FACILITY:
            continue

        incoming = edges_to_node.get(node.id, [])
        outgoing = edges_from_node.get(node.id, [])

        # Keep if it participates in shipment/transfer routes
        has_route_edge = any(
            e.edge_type in {EdgeType.DISPATCHES, EdgeType.DESTINED_FOR, EdgeType.DELIVERED_TO}
            for e in (*incoming, *outgoing)
        )
        if has_route_edge:
            continue

        occ_edges = [e for e in incoming if e.edge_type == EdgeType.OCCURRED_AT]
        loc_edges = [e for e in incoming if e.edge_type == EdgeType.LOCATED_AT]

        # Keep if shared across multiple events or organizations
        if len(occ_edges) > 1 or len(loc_edges) > 1:
            continue

        # Identify single owning Organization (via LOCATED_AT or via single ActivityEvent -> PERFORMED_BY)
        owner_org: GraphNode | None = None
        if len(loc_edges) == 1 and len(occ_edges) == 0:
            candidate = node_by_id.get(loc_edges[0].source_id)
            if candidate and candidate.node_type == NodeType.ORGANIZATION:
                owner_org = candidate
        elif len(occ_edges) == 1 and len(loc_edges) == 0:
            evt_id = occ_edges[0].source_id
            perf_edges = [
                e for e in edges_from_node.get(evt_id, []) if e.edge_type == EdgeType.PERFORMED_BY
            ]
            if len(perf_edges) == 1:
                candidate = node_by_id.get(perf_edges[0].target_id)
                if candidate and candidate.node_type == NodeType.ORGANIZATION:
                    owner_org = candidate

        if owner_org is None:
            continue

        # Fold Facility location attributes onto the owning Organization (and event if present)
        if owner_org.coordinates is None and node.coordinates is not None:
            owner_org.coordinates = node.coordinates
        if owner_org.properties.get("location_name") is None:
            owner_org.properties["location_name"] = node.label
        for key in ("facility_type", "city", "country", "latitude", "longitude"):
            val = node.properties.get(key)
            if val is not None and owner_org.properties.get(key) is None:
                owner_org.properties[key] = val
        if owner_org.coordinates is not None and owner_org.provenance.completeness == CompletenessStatus.PARTIAL:
            owner_org.provenance.completeness = node.provenance.completeness
        elif node.coordinates is None and owner_org.coordinates is None:
            owner_org.provenance.completeness = CompletenessStatus.MISSING_LOCATION

        if len(occ_edges) == 1:
            evt_node = node_by_id.get(occ_edges[0].source_id)
            if evt_node is not None:
                evt_node.properties.setdefault("gs1_where", node.label)
                if node.coordinates is not None:
                    evt_node.properties.setdefault("location_latitude", node.coordinates.latitude)
                    evt_node.properties.setdefault("location_longitude", node.coordinates.longitude)

        removed_fac_ids.add(node.id)
        for e in (*incoming, *outgoing):
            removed_edge_ids.add(e.id)

    compacted_nodes = [n for n in nodes if n.id not in removed_fac_ids]
    compacted_edges = [e for e in edges if e.id not in removed_edge_ids]
    return compacted_nodes, compacted_edges
