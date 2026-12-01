export type NodeType =
  | "Organization"
  | "Facility"
  | "Material"
  | "Product"
  | "Shipment"
  | "ActivityEvent";

export type ActivityType =
  | "Sourcing"
  | "Manufacturing"
  | "Warehousing"
  | "Transportation"
  | "Distribution"
  | "Delivery";

export type EdgeType =
  | "OCCURRED_AT"
  | "PERFORMED_BY"
  | "FED_INTO"
  | "PRODUCES"
  | "USES_SHIPMENT"
  | "DISPATCHES"
  | "DESTINED_FOR"
  | "DELIVERED_TO"
  | "SUPPLIES"
  | "NEXT_STAGE";

export type ConfidenceLevel = "verified" | "inferred" | "unknown";

export type CompletenessStatus =
  | "complete"
  | "partial"
  | "missing_location"
  | "unknown_upstream";

export type ThemeMode = "dark" | "light";
export type GraphLayoutName = "dagre-lr" | "dagre-tb" | "cose" | "concentric";

export interface Provenance {
  dataset_id: string;
  source: string | null;
  source_row: number | null;
  confidence: ConfidenceLevel;
  completeness: CompletenessStatus;
  notes: string | null;
  updated_at: string;
}

export interface Coordinates {
  longitude: number;
  latitude: number;
}

export interface GraphNode {
  id: string;
  label: string;
  node_type: NodeType;
  activity_type: ActivityType | null;
  coordinates: Coordinates | null;
  properties: Record<string, unknown>;
  provenance: Provenance;
}

export interface GraphEdge {
  id: string;
  source_id: string;
  target_id: string;
  edge_type: EdgeType;
  label: string | null;
  properties: Record<string, unknown>;
  provenance: Provenance;
}

export interface DataGapItem {
  entity_id: string;
  entity_label: string;
  entity_type: NodeType;
  gap_type: string;
  severity: "warning" | "info";
  missing_dimensions: string[];
  message: string;
}

export interface GraphStats {
  node_count: number;
  edge_count: number;
  node_type_counts: Record<string, number>;
  activity_type_counts: Record<string, number>;
  mapped_facility_count: number;
  unmapped_facility_count: number;
  master_count: number;
  event_count: number;
  gap_count: number;
  completeness_score_pct: number;
}

export interface CanonicalGraphResponse {
  dataset_id: string | null;
  nodes: GraphNode[];
  edges: GraphEdge[];
  stats: GraphStats;
  gaps: DataGapItem[];
}

export interface DatasetSummary {
  dataset_id: string;
  source_names: string[];
  node_count: number;
  edge_count: number;
  mapped_facility_count: number;
  unmapped_facility_count: number;
  confidence_counts: Record<string, number>;
}

export interface ValidationIssue {
  row_number: number;
  field: string | null;
  severity: "error" | "warning";
  message: string;
}

export interface UploadResponse {
  dataset_id: string;
  source_name: string;
  rows_total: number;
  rows_accepted: number;
  rows_rejected: number;
  nodes_upserted: number;
  edges_upserted: number;
  issues: ValidationIssue[];
  graph: CanonicalGraphResponse;
}

export interface TraceResponse {
  root_node_id: string;
  direction: "upstream" | "downstream" | "both";
  max_depth: number;
  node_ids: string[];
  edge_ids: string[];
  upstream_node_ids: string[];
  downstream_node_ids: string[];
}

export type SelectedEntity =
  | { kind: "node"; node: GraphNode }
  | { kind: "edge"; edge: GraphEdge };

export const ALL_NODE_TYPES: NodeType[] = [
  "Organization",
  "Facility",
  "Material",
  "Product",
  "Shipment",
  "ActivityEvent",
];

export const NODE_META: Record<
  NodeType,
  { label: string; plural: string; color: string; tint: string }
> = {
  Organization: {
    label: "Organization",
    plural: "Organizations",
    color: "#6366f1",
    tint: "rgba(99, 102, 241, 0.16)",
  },
  Facility: {
    label: "Facility",
    plural: "Facilities",
    color: "#06b6d4",
    tint: "rgba(6, 182, 212, 0.16)",
  },
  Material: {
    label: "Material",
    plural: "Materials",
    color: "#f97316",
    tint: "rgba(249, 115, 22, 0.16)",
  },
  Product: {
    label: "Product",
    plural: "Products",
    color: "#ec4899",
    tint: "rgba(236, 72, 153, 0.16)",
  },
  Shipment: {
    label: "Shipment",
    plural: "Shipments",
    color: "#eab308",
    tint: "rgba(234, 179, 8, 0.16)",
  },
  ActivityEvent: {
    label: "Activity Event",
    plural: "Events",
    color: "#8b5cf6",
    tint: "rgba(139, 92, 246, 0.16)",
  },
};
