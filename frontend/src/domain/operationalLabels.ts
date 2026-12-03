/**
 * Operational visibility translation layer for SupplyChainKG.
 *
 * The backend stores original EPCIS 2.0 / GS1 fields (`epcis_event_type`, `biz_step`,
 * `disposition`, `epc_uri`, `read_point`, `biz_location`, `biz_transactions`, etc.)
 * verbatim. This module translates technical identifiers and schema codes into clear
 * operational language for supply-chain operators while keeping raw EPCIS details
 * inspectable on demand.
 */

import type { EdgeType, GraphEdge, GraphNode, NodeType } from "./types";

const EPCIS_EVENT_TITLE_MAP: Record<string, string> = {
  "Receiving (ObjectEvent)": "Inbound Facility Receipt",
  "Shipping (TransactionEvent)": "Outbound Dispatch",
  "Commissioning (TransformationEvent)": "Manufacture & Commission",
  "Packing (AggregationEvent)": "Pack & Palletize",
  "Receiving (AggregationEvent)": "Inbound Unit Receipt",
  "Assembling (AssociationEvent)": "Attach Telemetry / Assemble",
};

const DISPOSITION_LABELS: Record<string, string> = {
  active: "Active",
  in_progress: "In Progress",
  in_transit: "In Transit",
  sellable_accessible: "Available / Ready for Sale",
  sellable_not_accessible: "Held in Storage",
  non_sellable_other: "On Hold",
  destroyed: "Destroyed / Scrapped",
  encoded: "Encoded",
  inactive: "Decommissioned",
  reserved: "Allocated",
  retail_sold: "Sold to Customer",
};

const BIZSTEP_LABELS: Record<string, string> = {
  commissioning: "Commissioning & Production",
  packing: "Packing & Palletizing",
  unpacking: "Unpacking",
  assembling: "Component / Sensor Pairing",
  shipping: "Outbound Dispatch",
  receiving: "Inbound Receiving",
  storing: "Warehouse Storage",
  transporting: "Transit Movement",
  inspecting: "Quality Inspection",
  retail_selling: "Final Sale / Handover",
};

export const EDGE_OPERATIONAL_LABELS: Record<EdgeType, string> = {
  PERFORMED_BY: "Executed by",
  OCCURRED_AT: "Occurred at",
  FED_INTO: "Used in",
  PRODUCES: "Produced",
  USES_SHIPMENT: "Moved via shipment",
  DISPATCHES: "Dispatched shipment",
  DESTINED_FOR: "Bound for",
  DELIVERED_TO: "Delivered to",
  SUPPLIES: "Supplies",
  NEXT_STAGE: "Followed by",
};

const TECHNICAL_EPCIS_KEYS = new Set([
  "epcis_event_type",
  "epcis_event_id",
  "biz_step",
  "disposition",
  "action",
  "read_point",
  "biz_location",
  "biz_transactions",
  "epc_uri",
  "certification_info",
  "error_reason",
  "timezone_offset",
  "data_layer",
  "gs1_what",
  "gs1_where",
  "gs1_when",
  "gs1_why",
  "missing_dimensions",
  "activity_type",
]);

const ATTRIBUTE_LABELS: Record<string, string> = {
  timestamp: "Event Time",
  status: "Status",
  role: "Partner Role",
  tier: "Supply Tier",
  country: "Country",
  city: "City",
  location_name: "Site Name",
  facility_type: "Site Type",
  category: "Category",
  brand: "Brand",
  sku: "Product Code / SKU",
  uom: "Unit of Measure",
  quantity: "Quantity",
  transport_mode: "Transport Mode",
  tracking_code: "Tracking Reference",
  departure_date: "Departure Date",
  arrival_date: "Arrival Date",
  sensor_readings: "Condition Telemetry",
  sensor_devices: "Monitoring Device",
  lotNumber: "Batch / Lot Number",
  countryOfOrigin: "Country of Origin",
  countryOfExport: "Country of Export",
  grossWeight: "Gross Weight",
  netWeight: "Net Weight",
  drainedWeight: "Drained Weight",
  latitude: "Latitude",
  longitude: "Longitude",
  location_latitude: "Site Latitude",
  location_longitude: "Site Longitude",
  epcis_event_type: "EPCIS Event Type",
  epcis_event_id: "EPCIS Event ID",
  biz_step: "CBV Business Step",
  disposition: "CBV Disposition",
  action: "EPCIS Action",
  read_point: "Read Point (SGLN)",
  biz_location: "Business Location (SGLN)",
  biz_transactions: "Business Transactions",
  epc_uri: "GS1 EPC / Identifier URI",
  certification_info: "Certification URI",
  error_reason: "Correction / Error Reason",
  timezone_offset: "Timezone Offset",
  data_layer: "Data Layer",
  gs1_what: "Recorded Item (What)",
  gs1_where: "Recorded Site (Where)",
  gs1_when: "Recorded Time (When)",
  gs1_why: "Activity Category (Why)",
  missing_dimensions: "Missing Visibility Fields",
};

const NODE_ROLE_LABELS: Record<NodeType, string> = {
  Organization: "Partner / Organization",
  Facility: "Facility / Site",
  Material: "Material / Component",
  Product: "Product / Asset",
  Shipment: "Shipment / Consignment",
  ActivityEvent: "Supply Chain Event",
};

export function formatNodeRoleLabel(node: GraphNode): string {
  const base = NODE_ROLE_LABELS[node.node_type] ?? node.node_type;
  return node.activity_type ? `${base} · ${node.activity_type}` : base;
}

export function formatOperationalNodeLabel(node: GraphNode): string {
  const raw = node.label;
  if (raw in EPCIS_EVENT_TITLE_MAP) {
    return EPCIS_EVENT_TITLE_MAP[raw];
  }
  const parensMatch = raw.match(
    /^(.+?)\s+\((?:ObjectEvent|AggregationEvent|TransformationEvent|TransactionEvent|AssociationEvent)\)$/,
  );
  if (parensMatch) {
    return parensMatch[1];
  }
  if (/^SSCC\s+(.+)$/i.test(raw)) {
    return `Shipment ${raw.replace(/^SSCC\s+/i, "")}`;
  }
  if (/^SGLN\s+(.+)$/i.test(raw)) {
    return `Site ${raw.replace(/^SGLN\s+/i, "")}`;
  }
  if (/^PGLN\s+(.+)$/i.test(raw)) {
    return `Partner ${raw.replace(/^PGLN\s+/i, "")}`;
  }
  if (/^SGTIN\s+(.+)$/i.test(raw)) {
    return `Product ${raw.replace(/^SGTIN\s+/i, "")}`;
  }
  if (/^LGTIN\s+(.+)$/i.test(raw)) {
    return `Batch Lot ${raw.replace(/^LGTIN\s+/i, "")}`;
  }
  if (/^GRAI\s+(.+)$/i.test(raw)) {
    return `Asset ${raw.replace(/^GRAI\s+/i, "")}`;
  }
  if (/^GIAI\s+(.+)$/i.test(raw)) {
    return `Equipment ${raw.replace(/^GIAI\s+/i, "")}`;
  }
  return raw;
}

export function formatOperationalEdgeLabel(edge: GraphEdge): string {
  return EDGE_OPERATIONAL_LABELS[edge.edge_type] ?? edge.label ?? edge.edge_type;
}

export function formatPropertyKey(key: string): string {
  if (key in ATTRIBUTE_LABELS) {
    return ATTRIBUTE_LABELS[key];
  }
  return key
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function formatPropertyValue(key: string, value: unknown): string {
  const str = String(value);
  if (key === "disposition") {
    return DISPOSITION_LABELS[str.toLowerCase()] ?? str.replace(/_/g, " ");
  }
  if (key === "biz_step") {
    return BIZSTEP_LABELS[str.toLowerCase()] ?? str.replace(/_/g, " ");
  }
  return str;
}

export function splitOperationalAndEpcisProperties(
  properties: Record<string, unknown>,
): {
  operational: Array<[string, unknown]>;
  epcisStandards: Array<[string, unknown]>;
} {
  const operational: Array<[string, unknown]> = [];
  const epcisStandards: Array<[string, unknown]> = [];

  for (const [key, val] of Object.entries(properties)) {
    if (val === null || val === undefined || val === "") continue;
    if (TECHNICAL_EPCIS_KEYS.has(key)) {
      if (key !== "activity_type") {
        epcisStandards.push([key, val]);
      }
    } else {
      operational.push([key, val]);
    }
  }
  return { operational, epcisStandards };
}
