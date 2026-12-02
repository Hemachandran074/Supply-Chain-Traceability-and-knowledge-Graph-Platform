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

export type LLMProviderName =
  | "auto"
  | "anthropic"
  | "gemini"
  | "groq"
  | "openai"
  | "ollama"
  | "schema_planner";

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface ChatLLMOverride {
  provider: LLMProviderName;
  model?: string | null;
  api_key?: string | null;
  base_url?: string | null;
}

export interface EntityCitation {
  id: string;
  label: string;
  node_type?: NodeType | string | null;
  activity_type?: ActivityType | string | null;
  dataset_id?: string | null;
}

export interface CypherExecutionTrace {
  purpose: string;
  cypher: string;
  parameters: Record<string, unknown>;
  row_count: number;
  explain_ok: boolean;
  plan_operators: string[];
  notifications: string[];
  error?: string | null;
  recovered?: boolean;
  sample_rows: Record<string, unknown>[];
}

export interface ChatResponse {
  answer: string;
  dataset_id?: string | null;
  mode: "llm" | "schema_planner";
  provider?: string | null;
  model?: string | null;
  fallback_reason?: string | null;
  citations: EntityCitation[];
  highlight_node_ids: string[];
  cypher_queries: CypherExecutionTrace[];
  suggested_followups: string[];
  schema_version?: string | null;
}

export interface ChatStatusResponse {
  neo4j_connected: boolean;
  neo4j_version?: string | null;
  cypher_25_enabled: boolean;
  schema_retrieved_at?: string | null;
  schema_file?: string | null;
  node_labels: string[];
  relationship_types: string[];
  datasets: Array<{ dataset_id: string; node_count: number; labels?: string[] }>;
  configured_provider?: string | null;
  configured_model?: string | null;
  available_providers: string[];
}
