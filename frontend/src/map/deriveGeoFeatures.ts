import type { GraphEdge, GraphNode } from "../domain/types";

export interface DerivedRoute {
  id: string;
  canonicalNodeId: string;
  label: string;
  transportMode: string | null;
  confidence: string;
  origin: GraphNode;
  destination: GraphNode;
}

export interface DerivedGeoData {
  mappedFacilities: GraphNode[];
  unmappedFacilities: GraphNode[];
  routes: DerivedRoute[];
}

/**
 * Derive geolocated entity points (Facilities + geolocated Organizations)
 * and origin->destination route lines strictly from canonical graph state.
 */
export function deriveGeoData(
  nodes: GraphNode[],
  edges: GraphEdge[],
): DerivedGeoData {
  const nodeById = new Map(nodes.map((n) => [n.id, n]));

  const mappedFacilities = nodes.filter((n) => n.coordinates !== null);
  const unmappedFacilities = nodes.filter(
    (n) =>
      n.coordinates === null &&
      (n.node_type === "Facility" ||
        (n.node_type === "Organization" &&
          Boolean(n.properties.location_name || n.properties.city))),
  );

  const routes: DerivedRoute[] = [];
  const seenPairs = new Set<string>();

  const addRoute = (
    canonicalNodeId: string,
    label: string,
    transportMode: string | null,
    confidence: string,
    origin: GraphNode | undefined,
    destination: GraphNode | undefined,
  ) => {
    if (!origin?.coordinates || !destination?.coordinates) return;
    if (origin.id === destination.id) return;
    const pairKey = `${canonicalNodeId}:${origin.id}->${destination.id}`;
    if (seenPairs.has(pairKey)) return;
    seenPairs.add(pairKey);
    routes.push({
      id: `route:${canonicalNodeId}:${origin.id}->${destination.id}`,
      canonicalNodeId,
      label,
      transportMode,
      confidence,
      origin,
      destination,
    });
  };

  // 1. Routes mediated by Shipment nodes (Origin Facility/Org -> Shipment -> Dest Facility/Org)
  const shipments = nodes.filter((n) => n.node_type === "Shipment");
  for (const shp of shipments) {
    const dispatchEdge = edges.find(
      (e) => e.edge_type === "DISPATCHES" && e.target_id === shp.id,
    );
    const destEdge = edges.find(
      (e) =>
        (e.edge_type === "DESTINED_FOR" || e.edge_type === "DELIVERED_TO") &&
        e.source_id === shp.id,
    );
    let origin = dispatchEdge ? nodeById.get(dispatchEdge.source_id) : undefined;
    if (!origin?.coordinates) {
      // Fallback: check the ActivityEvent that uses this shipment -> PERFORMED_BY org
      const useEdge = edges.find(
        (e) => e.edge_type === "USES_SHIPMENT" && e.target_id === shp.id,
      );
      if (useEdge) {
        const perfEdge = edges.find(
          (e) => e.edge_type === "PERFORMED_BY" && e.source_id === useEdge.source_id,
        );
        if (perfEdge) origin = nodeById.get(perfEdge.target_id);
      }
    }
    const destination = destEdge ? nodeById.get(destEdge.target_id) : undefined;
    addRoute(
      shp.id,
      shp.label,
      typeof shp.properties.transport_mode === "string"
        ? shp.properties.transport_mode
        : null,
      shp.provenance.confidence,
      origin,
      destination,
    );
  }

  // 2. Routes from ActivityEvents connecting geolocated origin & destination entities
  const events = nodes.filter((n) => n.node_type === "ActivityEvent");
  for (const evt of events) {
    const usesShipment = edges.some(
      (e) => e.edge_type === "USES_SHIPMENT" && e.source_id === evt.id,
    );
    if (usesShipment) continue;

    const occEdge = edges.find(
      (e) =>
        (e.edge_type === "OCCURRED_AT" || e.edge_type === "PERFORMED_BY") &&
        e.source_id === evt.id,
    );
    const destEdge = edges.find(
      (e) =>
        (e.edge_type === "DESTINED_FOR" || e.edge_type === "DELIVERED_TO") &&
        e.source_id === evt.id,
    );
    if (!occEdge || !destEdge) continue;
    addRoute(
      evt.id,
      evt.label,
      evt.activity_type,
      evt.provenance.confidence,
      nodeById.get(occEdge.target_id),
      nodeById.get(destEdge.target_id),
    );
  }

  // 3. Direct supply/delivery routes between geolocated Organizations
  for (const edge of edges) {
    if (edge.edge_type !== "SUPPLIES" && edge.edge_type !== "DELIVERED_TO") continue;
    const src = nodeById.get(edge.source_id);
    const tgt = nodeById.get(edge.target_id);
    if (src?.node_type === "Organization" && tgt?.node_type === "Organization") {
      addRoute(
        src.id,
        `${src.label} → ${tgt.label}`,
        edge.edge_type,
        edge.provenance.confidence,
        src,
        tgt,
      );
    }
  }

  return { mappedFacilities, unmappedFacilities, routes };
}
