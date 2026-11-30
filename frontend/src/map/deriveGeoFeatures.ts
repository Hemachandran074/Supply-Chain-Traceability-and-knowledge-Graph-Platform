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
 * Derive geolocated Facility points and origin->destination route lines
 * strictly from canonical graph nodes/edges without mutating graph state.
 */
export function deriveGeoData(
  nodes: GraphNode[],
  edges: GraphEdge[],
): DerivedGeoData {
  const nodeById = new Map(nodes.map((n) => [n.id, n]));

  const facilities = nodes.filter((n) => n.node_type === "Facility");
  const mappedFacilities = facilities.filter((f) => f.coordinates !== null);
  const unmappedFacilities = facilities.filter((f) => f.coordinates === null);

  const routes: DerivedRoute[] = [];
  const seenPairs = new Set<string>();

  // 1. Routes mediated by Shipment nodes (Facility -DISPATCHES-> Shipment -DESTINED_FOR-> Facility)
  const shipments = nodes.filter((n) => n.node_type === "Shipment");
  for (const shp of shipments) {
    const dispatchEdge = edges.find(
      (e) => e.edge_type === "DISPATCHES" && e.target_id === shp.id,
    );
    const destEdge = edges.find(
      (e) => e.edge_type === "DESTINED_FOR" && e.source_id === shp.id,
    );
    if (!dispatchEdge || !destEdge) continue;

    const origin = nodeById.get(dispatchEdge.source_id);
    const destination = nodeById.get(destEdge.target_id);
    if (!origin?.coordinates || !destination?.coordinates) continue;

    const pairKey = `${shp.id}:${origin.id}->${destination.id}`;
    if (seenPairs.has(pairKey)) continue;
    seenPairs.add(pairKey);

    routes.push({
      id: `route:${shp.id}`,
      canonicalNodeId: shp.id,
      label: shp.label,
      transportMode:
        typeof shp.properties.transport_mode === "string"
          ? shp.properties.transport_mode
          : null,
      confidence: shp.provenance.confidence,
      origin,
      destination,
    });
  }

  // 2. Fallback routes from ActivityEvents with both OCCURRED_AT and DESTINED_FOR
  const events = nodes.filter((n) => n.node_type === "ActivityEvent");
  for (const evt of events) {
    const usesShipment = edges.some(
      (e) => e.edge_type === "USES_SHIPMENT" && e.source_id === evt.id,
    );
    if (usesShipment) continue;

    const occEdge = edges.find(
      (e) => e.edge_type === "OCCURRED_AT" && e.source_id === evt.id,
    );
    const destEdge = edges.find(
      (e) => e.edge_type === "DESTINED_FOR" && e.source_id === evt.id,
    );
    if (!occEdge || !destEdge) continue;

    const origin = nodeById.get(occEdge.target_id);
    const destination = nodeById.get(destEdge.target_id);
    if (!origin?.coordinates || !destination?.coordinates) continue;

    const pairKey = `${evt.id}:${origin.id}->${destination.id}`;
    if (seenPairs.has(pairKey)) continue;
    seenPairs.add(pairKey);

    routes.push({
      id: `route:${evt.id}`,
      canonicalNodeId: evt.id,
      label: evt.label,
      transportMode: evt.activity_type,
      confidence: evt.provenance.confidence,
      origin,
      destination,
    });
  }

  return { mappedFacilities, unmappedFacilities, routes };
}
