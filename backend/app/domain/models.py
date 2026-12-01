from datetime import datetime, timezone
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field, model_validator


class NodeType(str, Enum):
    ORGANIZATION = "Organization"
    FACILITY = "Facility"
    MATERIAL = "Material"
    PRODUCT = "Product"
    SHIPMENT = "Shipment"
    ACTIVITY_EVENT = "ActivityEvent"


class ActivityType(str, Enum):
    SOURCING = "Sourcing"
    MANUFACTURING = "Manufacturing"
    WAREHOUSING = "Warehousing"
    TRANSPORTATION = "Transportation"
    DISTRIBUTION = "Distribution"
    DELIVERY = "Delivery"


class EdgeType(str, Enum):
    OCCURRED_AT = "OCCURRED_AT"
    PERFORMED_BY = "PERFORMED_BY"
    FED_INTO = "FED_INTO"
    PRODUCES = "PRODUCES"
    USES_SHIPMENT = "USES_SHIPMENT"
    DISPATCHES = "DISPATCHES"
    DESTINED_FOR = "DESTINED_FOR"
    DELIVERED_TO = "DELIVERED_TO"
    SUPPLIES = "SUPPLIES"
    NEXT_STAGE = "NEXT_STAGE"
    LOCATED_AT = "LOCATED_AT"


class ConfidenceLevel(str, Enum):
    VERIFIED = "verified"
    INFERRED = "inferred"
    UNKNOWN = "unknown"


class CompletenessStatus(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    MISSING_LOCATION = "missing_location"
    UNKNOWN_UPSTREAM = "unknown_upstream"


class GapType(str, Enum):
    MISSING_COORDINATES = "missing_coordinates"
    UNKNOWN_ACTOR = "unknown_actor"
    MISSING_TIMESTAMP = "missing_timestamp"
    MISSING_FACILITY = "missing_facility"
    MISSING_WHAT = "missing_what"
    UNVERIFIED_PROVENANCE = "unverified_provenance"


class DataGapItem(BaseModel):
    entity_id: str
    entity_label: str
    entity_type: NodeType
    gap_type: GapType
    severity: str = "warning"
    missing_dimensions: list[str] = Field(default_factory=list)
    message: str


class Provenance(BaseModel):
    """Shared provenance and confidence metadata across nodes, edges, and events."""

    dataset_id: str = Field(..., min_length=1)
    source: str | None = None
    source_row: int | None = Field(default=None, ge=1)
    confidence: ConfidenceLevel = ConfidenceLevel.UNKNOWN
    completeness: CompletenessStatus = CompletenessStatus.PARTIAL
    notes: str | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Coordinates(BaseModel):
    """Validated WGS84 longitude/latitude pair; nullable when unknown."""

    longitude: float = Field(..., ge=-180.0, le=180.0)
    latitude: float = Field(..., ge=-90.0, le=90.0)


class FacilityProperties(BaseModel):
    """Attributes specific to physical Facility nodes."""

    facility_type: str | None = None
    city: str | None = None
    country: str | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)

    @model_validator(mode="after")
    def validate_coordinate_pair(self) -> "FacilityProperties":
        has_lat = self.latitude is not None
        has_lon = self.longitude is not None
        if has_lat != has_lon:
            raise ValueError("latitude and longitude must both be provided or both be null")
        return self


class GraphNode(BaseModel):
    """Canonical graph node DTO consumed identically by Graph View and Map View."""

    id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    node_type: NodeType
    activity_type: ActivityType | None = None
    coordinates: Coordinates | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    provenance: Provenance
    is_stub: bool = False


class GraphEdge(BaseModel):
    """Canonical directed graph edge DTO with provenance."""

    id: str = Field(..., min_length=1)
    source_id: str = Field(..., min_length=1)
    target_id: str = Field(..., min_length=1)
    edge_type: EdgeType
    label: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)
    provenance: Provenance

    @model_validator(mode="after")
    def reject_self_loop_same_id(self) -> "GraphEdge":
        if self.source_id == self.target_id:
            raise ValueError("source_id and target_id must reference distinct nodes")
        return self


class GraphStats(BaseModel):
    node_count: int
    edge_count: int
    node_type_counts: dict[str, int] = Field(default_factory=dict)
    activity_type_counts: dict[str, int] = Field(default_factory=dict)
    mapped_facility_count: int = 0
    unmapped_facility_count: int = 0
    master_count: int = 0
    event_count: int = 0
    gap_count: int = 0
    completeness_score_pct: float = 100.0


class CanonicalGraphResponse(BaseModel):
    dataset_id: str | None = None
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    stats: GraphStats
    gaps: list[DataGapItem] = Field(default_factory=list)


class ValidationSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"


class ValidationIssue(BaseModel):
    row_number: int
    field: str | None = None
    severity: ValidationSeverity
    message: str


class ParsedGraphBundle(BaseModel):
    dataset_id: str
    source_name: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    rows_total: int
    rows_accepted: int
    rows_rejected: int
    issues: list[ValidationIssue] = Field(default_factory=list)


class UploadResponse(BaseModel):
    dataset_id: str
    source_name: str
    rows_total: int
    rows_accepted: int
    rows_rejected: int
    nodes_upserted: int
    edges_upserted: int
    issues: list[ValidationIssue] = Field(default_factory=list)
    graph: CanonicalGraphResponse


class DatasetSummary(BaseModel):
    dataset_id: str
    source_names: list[str] = Field(default_factory=list)
    node_count: int
    edge_count: int
    mapped_facility_count: int
    unmapped_facility_count: int
    confidence_counts: dict[str, int] = Field(default_factory=dict)


class TraceResponse(BaseModel):
    root_node_id: str
    direction: str
    max_depth: int
    node_ids: list[str]
    edge_ids: list[str]
    upstream_node_ids: list[str]
    downstream_node_ids: list[str]

