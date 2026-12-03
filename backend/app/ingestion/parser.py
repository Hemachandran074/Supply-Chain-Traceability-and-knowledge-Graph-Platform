from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import BaseModel, Field, field_validator, model_validator

from app.domain.models import (
    ActivityType,
    CompletenessStatus,
    ConfidenceLevel,
    Coordinates,
    EdgeType,
    GraphEdge,
    GraphNode,
    NodeType,
    ParsedGraphBundle,
    Provenance,
    ValidationIssue,
    ValidationSeverity,
)


TEMPLATE_COLUMNS: list[str] = [
    "event_id",
    "previous_event_id",
    "activity_type",
    "activity_name",
    "timestamp",
    "status",
    "organization_name",
    "organization_role",
    "organization_tier",
    "organization_country",
    "counterparty_org_name",
    "counterparty_org_role",
    "facility_name",
    "facility_type",
    "facility_city",
    "facility_country",
    "latitude",
    "longitude",
    "destination_facility_name",
    "destination_facility_type",
    "destination_city",
    "destination_country",
    "destination_latitude",
    "destination_longitude",
    "input_item_name",
    "input_item_type",
    "input_category",
    "output_item_name",
    "output_item_type",
    "output_category",
    "output_brand",
    "output_sku",
    "shipment_id",
    "tracking_code",
    "transport_mode",
    "quantity",
    "unit",
    "departure_date",
    "arrival_date",
    "source",
    "confidence",
    "completeness",
    "notes",
]


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if cleaned:
        return cleaned[:64]
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:12]


def _clean_str(val: Any) -> str | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    text = str(val).strip()
    if not text or text.lower() in {"nan", "none", "null", "n/a"}:
        return None
    return text


def _clean_float(val: Any, field_name: str) -> float | None:
    text = _clean_str(val)
    if text is None:
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be numeric, got '{text}'") from exc


def _split_multi(val: str | None) -> list[str]:
    if not val:
        return []
    return [part.strip() for part in re.split(r"[;|]", val) if part.strip()]


def _normalize_activity_type(raw: str | None) -> ActivityType:
    if not raw:
        raise ValueError("activity_type is required")
    normalized = raw.strip().lower()
    mapping = {
        "sourcing": ActivityType.SOURCING,
        "source": ActivityType.SOURCING,
        "extraction": ActivityType.SOURCING,
        "manufacturing": ActivityType.MANUFACTURING,
        "manufacture": ActivityType.MANUFACTURING,
        "assembly": ActivityType.MANUFACTURING,
        "production": ActivityType.MANUFACTURING,
        "warehousing": ActivityType.WAREHOUSING,
        "warehouse": ActivityType.WAREHOUSING,
        "storage": ActivityType.WAREHOUSING,
        "transportation": ActivityType.TRANSPORTATION,
        "transport": ActivityType.TRANSPORTATION,
        "shipping": ActivityType.TRANSPORTATION,
        "logistics": ActivityType.TRANSPORTATION,
        "distribution": ActivityType.DISTRIBUTION,
        "retail": ActivityType.DISTRIBUTION,
        "delivery": ActivityType.DELIVERY,
        "last_mile": ActivityType.DELIVERY,
        "last mile": ActivityType.DELIVERY,
    }
    if normalized in mapping:
        return mapping[normalized]
    allowed = ", ".join(a.value for a in ActivityType)
    raise ValueError(f"Unsupported activity_type '{raw}'. Expected one of: {allowed}")


def _normalize_confidence(raw: str | None) -> ConfidenceLevel:
    if not raw:
        return ConfidenceLevel.UNKNOWN
    lowered = raw.strip().lower()
    for level in ConfidenceLevel:
        if lowered == level.value:
            return level
    raise ValueError(f"confidence must be verified, inferred, or unknown; got '{raw}'")


def _normalize_completeness(
    raw: str | None,
    has_missing_coords: bool,
    has_unknown_actor: bool,
) -> CompletenessStatus:
    if raw:
        lowered = raw.strip().lower()
        for status in CompletenessStatus:
            if lowered == status.value:
                return status
        raise ValueError(
            "completeness must be complete, partial, missing_location, or unknown_upstream"
        )
    if has_missing_coords:
        return CompletenessStatus.MISSING_LOCATION
    if has_unknown_actor:
        return CompletenessStatus.UNKNOWN_UPSTREAM
    return CompletenessStatus.COMPLETE


def _normalize_item_type(raw: str | None, default: NodeType) -> NodeType:
    if not raw:
        return default
    lowered = raw.strip().lower()
    if lowered in {"material", "component", "raw_material", "part"}:
        return NodeType.MATERIAL
    if lowered in {"product", "finished_good", "sku", "goods"}:
        return NodeType.PRODUCT
    raise ValueError(f"item_type must be Material or Product; got '{raw}'")


class DenormalizedSupplyRow(BaseModel):
    """Pydantic validation model for one row in a denormalized CSV/Excel upload."""

    event_id: str | None = None
    previous_event_id: str | None = None
    activity_type: ActivityType
    activity_name: str = Field(..., min_length=1)
    timestamp: str | None = None
    status: str | None = None

    organization_name: str | None = None
    organization_role: str | None = None
    organization_tier: str | None = None
    organization_country: str | None = None

    counterparty_org_name: str | None = None
    counterparty_org_role: str | None = None

    facility_name: str | None = None
    facility_type: str | None = None
    facility_city: str | None = None
    facility_country: str | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)

    destination_facility_name: str | None = None
    destination_facility_type: str | None = None
    destination_city: str | None = None
    destination_country: str | None = None
    destination_latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    destination_longitude: float | None = Field(default=None, ge=-180.0, le=180.0)

    input_item_name: str | None = None
    input_item_type: NodeType = NodeType.MATERIAL
    input_category: str | None = None

    output_item_name: str | None = None
    output_item_type: NodeType = NodeType.MATERIAL
    output_category: str | None = None
    output_brand: str | None = None
    output_sku: str | None = None

    shipment_id: str | None = None
    tracking_code: str | None = None
    transport_mode: str | None = None
    quantity: float | None = Field(default=None, ge=0.0)
    unit: str | None = None
    departure_date: str | None = None
    arrival_date: str | None = None

    source: str | None = None
    confidence: ConfidenceLevel = ConfidenceLevel.UNKNOWN
    completeness: CompletenessStatus = CompletenessStatus.PARTIAL
    notes: str | None = None

    @field_validator("latitude", "longitude", "destination_latitude", "destination_longitude", mode="before")
    @classmethod
    def coerce_float(cls, v: Any) -> float | None:
        return _clean_float(v, "coordinate")

    @model_validator(mode="after")
    def validate_coordinate_pairs(self) -> "DenormalizedSupplyRow":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must both be present or both blank")
        if (self.destination_latitude is None) != (self.destination_longitude is None):
            raise ValueError(
                "destination_latitude and destination_longitude must both be present or both blank"
            )
        return self


def _load_dataframe(content: bytes, filename: str) -> pd.DataFrame:
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        # Strip leading empty/all-comma lines (e.g. sales_orders.csv blank line 1)
        # and support UTF-8 BOM or latin-1 fallback.
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("latin-1")
        lines = text.splitlines()
        while lines and not lines[0].replace(",", "").strip():
            lines.pop(0)
        cleaned_buf = io.StringIO("\n".join(lines))
        df = pd.read_csv(cleaned_buf, dtype=str, keep_default_na=False, index_col=False)
    elif ext in {".xlsx", ".xls"}:
        df = pd.read_excel(io.BytesIO(content), dtype=str, keep_default_na=False)
    elif ext in {".json", ".jsonl", ".jsonld"}:
        from app.ingestion.generic_mapper import normalize_records_to_df, parse_json_payload

        shape, payload = parse_json_payload(content, filename)
        if shape != "records":
            raise ValueError(
                "Multi-section, EPCIS, or graph JSON payload should be handled by JSON/EPCIS parser."
            )
        return normalize_records_to_df(payload)
    else:
        raise ValueError(
            f"Unsupported file extension '{ext}'. Upload a .csv, .xlsx, .xls, .json, .jsonld, or .jsonl file."
        )
    df.columns = [re.sub(r"[\s\-]+", "_", str(c).strip().lower()) for c in df.columns]
    return df


def _merge_node(
    node_map: dict[str, GraphNode],
    node: GraphNode,
) -> GraphNode:
    """Keep one canonical GraphNode per ID while enriching missing optional fields."""
    existing = node_map.get(node.id)
    if existing is None:
        node_map[node.id] = node
        return node

    # A full/master record replaces a stub reference while keeping provenance clean
    if existing.is_stub and not node.is_stub:
        node_map[node.id] = node
        return node

    if not existing.is_stub and node.is_stub:
        return existing

    if existing.coordinates is None and node.coordinates is not None:
        existing.coordinates = node.coordinates
    for k, v in node.properties.items():
        if v is not None and existing.properties.get(k) is None:
            existing.properties[k] = v

    # Upgrade confidence if a verified source also references this canonical node
    rank = {ConfidenceLevel.UNKNOWN: 0, ConfidenceLevel.INFERRED: 1, ConfidenceLevel.VERIFIED: 2}
    if rank[node.provenance.confidence] > rank[existing.provenance.confidence]:
        existing.provenance.confidence = node.provenance.confidence
        existing.provenance.source = node.provenance.source
    if (
        existing.provenance.completeness == CompletenessStatus.MISSING_LOCATION
        and existing.coordinates is not None
    ):
        existing.provenance.completeness = node.provenance.completeness
    return existing


def _add_edge(
    edge_map: dict[str, GraphEdge],
    source_id: str,
    target_id: str,
    edge_type: EdgeType,
    provenance: Provenance,
    label: str | None = None,
    properties: dict[str, Any] | None = None,
) -> None:
    if source_id == target_id:
        return
    edge_id = f"edge:{edge_type.value.lower()}:{source_id}->{target_id}"
    if edge_id in edge_map:
        return
    edge_map[edge_id] = GraphEdge(
        id=edge_id,
        source_id=source_id,
        target_id=target_id,
        edge_type=edge_type,
        label=label or edge_type.value,
        properties=properties or {},
        provenance=provenance,
    )


def parse_supply_chain_file(
    content: bytes,
    filename: str,
    dataset_id: str | None = None,
) -> ParsedGraphBundle:
    """Parse and validate a CSV, Excel, or JSON file into canonical nodes and edges."""
    resolved_dataset_id = _slugify(dataset_id or Path(filename).stem or "uploaded-dataset")
    ext = Path(filename).suffix.lower()

    if ext in {".json", ".jsonl", ".jsonld"}:
        from app.ingestion.epcis_parser import parse_epcis_json
        from app.ingestion.generic_mapper import (
            normalize_records_to_df,
            parse_generic_dataframe,
            parse_generic_graph_json,
            parse_json_payload,
        )
        from app.ingestion.gs1_parser import merge_parsed_bundles

        shape, payload = parse_json_payload(content, filename)
        if shape == "epcis":
            return parse_epcis_json(payload, filename, resolved_dataset_id, max_events=300)
        if shape == "graph":
            return parse_generic_graph_json(payload, filename, resolved_dataset_id)
        if shape == "sections":
            bundles: list[ParsedGraphBundle] = []
            for section_name, rows in payload.items():
                sec_df = normalize_records_to_df(rows)
                if sec_df.empty:
                    continue
                layer = (
                    "master"
                    if any(k in section_name for k in ("master", "supplier", "product", "customer", "facility", "material"))
                    else "event"
                    if any(k in section_name for k in ("event", "order", "shipment", "activity"))
                    else None
                )
                bundles.append(
                    parse_generic_dataframe(
                        sec_df,
                        f"{filename}#{section_name}",
                        resolved_dataset_id,
                        prefer_layer=layer,
                        compact_locations=False,
                    )
                )
            return merge_parsed_bundles(bundles, None, resolved_dataset_id)
        df = normalize_records_to_df(payload)
        return parse_generic_dataframe(df, filename, resolved_dataset_id, max_event_rows=300)

    df = _load_dataframe(content, filename)
    issues: list[ValidationIssue] = []

    if df.empty:
        issues.append(
            ValidationIssue(
                row_number=0,
                severity=ValidationSeverity.ERROR,
                message="Uploaded file contains no data rows.",
            )
        )
        return ParsedGraphBundle(
            dataset_id=resolved_dataset_id,
            source_name=filename,
            nodes=[],
            edges=[],
            rows_total=0,
            rows_accepted=0,
            rows_rejected=0,
            issues=issues,
        )

    if "activity_type" not in df.columns or "activity_name" not in df.columns:
        from app.ingestion.generic_mapper import parse_generic_dataframe

        return parse_generic_dataframe(
            df, filename, resolved_dataset_id, max_event_rows=300
        )

    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    rows_accepted = 0
    rows_rejected = 0

    for row_num, raw in enumerate(df.to_dict(orient="records"), start=2):

        # Skip completely blank rows
        if not any(_clean_str(v) for v in raw.values()):
            continue

        try:
            activity_type = _normalize_activity_type(_clean_str(raw.get("activity_type")))
            activity_name = _clean_str(raw.get("activity_name"))
            if not activity_name:
                raise ValueError("activity_name is required")

            facility_name = _clean_str(raw.get("facility_name"))
            dest_facility_name = _clean_str(raw.get("destination_facility_name"))
            lat = _clean_float(raw.get("latitude"), "latitude")
            lon = _clean_float(raw.get("longitude"), "longitude")
            dest_lat = _clean_float(raw.get("destination_latitude"), "destination_latitude")
            dest_lon = _clean_float(raw.get("destination_longitude"), "destination_longitude")

            org_name = _clean_str(raw.get("organization_name"))
            has_missing_coords = (facility_name is not None and (lat is None or lon is None)) or (
                dest_facility_name is not None and (dest_lat is None or dest_lon is None)
            )
            has_unknown_actor = org_name is None or org_name.lower().startswith("unknown")

            confidence = _normalize_confidence(_clean_str(raw.get("confidence")))
            completeness = _normalize_completeness(
                _clean_str(raw.get("completeness")),
                has_missing_coords=has_missing_coords,
                has_unknown_actor=has_unknown_actor,
            )

            default_output_type = (
                NodeType.PRODUCT
                if activity_type in {ActivityType.MANUFACTURING, ActivityType.DISTRIBUTION, ActivityType.DELIVERY}
                and _clean_str(raw.get("output_sku")) is not None
                else NodeType.MATERIAL
            )

            validated = DenormalizedSupplyRow(
                event_id=_clean_str(raw.get("event_id")),
                previous_event_id=_clean_str(raw.get("previous_event_id")),
                activity_type=activity_type,
                activity_name=activity_name,
                timestamp=_clean_str(raw.get("timestamp")),
                status=_clean_str(raw.get("status")) or "Recorded",
                organization_name=org_name,
                organization_role=_clean_str(raw.get("organization_role")),
                organization_tier=_clean_str(raw.get("organization_tier")),
                organization_country=_clean_str(raw.get("organization_country")),
                counterparty_org_name=_clean_str(raw.get("counterparty_org_name")),
                counterparty_org_role=_clean_str(raw.get("counterparty_org_role")),
                facility_name=facility_name,
                facility_type=_clean_str(raw.get("facility_type")),
                facility_city=_clean_str(raw.get("facility_city")),
                facility_country=_clean_str(raw.get("facility_country")),
                latitude=lat,
                longitude=lon,
                destination_facility_name=dest_facility_name,
                destination_facility_type=_clean_str(raw.get("destination_facility_type")),
                destination_city=_clean_str(raw.get("destination_city")),
                destination_country=_clean_str(raw.get("destination_country")),
                destination_latitude=dest_lat,
                destination_longitude=dest_lon,
                input_item_name=_clean_str(raw.get("input_item_name")),
                input_item_type=_normalize_item_type(
                    _clean_str(raw.get("input_item_type")), NodeType.MATERIAL
                ),
                input_category=_clean_str(raw.get("input_category")),
                output_item_name=_clean_str(raw.get("output_item_name")),
                output_item_type=_normalize_item_type(
                    _clean_str(raw.get("output_item_type")), default_output_type
                ),
                output_category=_clean_str(raw.get("output_category")),
                output_brand=_clean_str(raw.get("output_brand")),
                output_sku=_clean_str(raw.get("output_sku")),
                shipment_id=_clean_str(raw.get("shipment_id")),
                tracking_code=_clean_str(raw.get("tracking_code")),
                transport_mode=_clean_str(raw.get("transport_mode")),
                quantity=_clean_float(raw.get("quantity"), "quantity"),
                unit=_clean_str(raw.get("unit")),
                departure_date=_clean_str(raw.get("departure_date")),
                arrival_date=_clean_str(raw.get("arrival_date")),
                source=_clean_str(raw.get("source")) or filename,
                confidence=confidence,
                completeness=completeness,
                notes=_clean_str(raw.get("notes")),
            )
        except Exception as exc:
            rows_rejected += 1
            issues.append(
                ValidationIssue(
                    row_number=row_num,
                    severity=ValidationSeverity.ERROR,
                    message=str(exc),
                )
            )
            continue

        rows_accepted += 1
        prov = Provenance(
            dataset_id=resolved_dataset_id,
            source=validated.source,
            source_row=row_num,
            confidence=validated.confidence,
            completeness=validated.completeness,
            notes=validated.notes,
        )

        if has_missing_coords:
            issues.append(
                ValidationIssue(
                    row_number=row_num,
                    field="latitude/longitude",
                    severity=ValidationSeverity.WARNING,
                    message=f"Facility missing coordinates on row {row_num}; kept in graph as unmapped.",
                )
            )

        # 1. Explicit ActivityEvent node (places are modeled on Facility nodes)
        event_id = (
            f"evt:{_slugify(validated.event_id)}"
            if validated.event_id
            else f"evt:{resolved_dataset_id}:{row_num}:{_slugify(validated.activity_name)}"
        )
        _merge_node(
            nodes,
            GraphNode(
                id=event_id,
                label=validated.activity_name,
                node_type=NodeType.ACTIVITY_EVENT,
                activity_type=validated.activity_type,
                coordinates=None,
                properties={
                    "activity_type": validated.activity_type.value,
                    "timestamp": validated.timestamp,
                    "status": validated.status,
                },
                provenance=prov,
            ),
        )
        for prev_raw in _split_multi(validated.previous_event_id):
            prev_event_id = f"evt:{_slugify(prev_raw)}"
            _add_edge(edges, prev_event_id, event_id, EdgeType.NEXT_STAGE, prov)

        # 2. Performing Organization node
        org_node_id: str | None = None
        if validated.organization_name:
            org_node_id = f"org:{_slugify(validated.organization_name)}"
            _merge_node(
                nodes,
                GraphNode(
                    id=org_node_id,
                    label=validated.organization_name,
                    node_type=NodeType.ORGANIZATION,
                    properties={
                        "role": validated.organization_role,
                        "tier": validated.organization_tier,
                        "country": validated.organization_country,
                    },
                    provenance=prov,
                ),
            )
            _add_edge(edges, event_id, org_node_id, EdgeType.PERFORMED_BY, prov)

        # 3. Counterparty / Recipient Organization
        counterparty_id: str | None = None
        if validated.counterparty_org_name:
            counterparty_id = f"org:{_slugify(validated.counterparty_org_name)}"
            _merge_node(
                nodes,
                GraphNode(
                    id=counterparty_id,
                    label=validated.counterparty_org_name,
                    node_type=NodeType.ORGANIZATION,
                    properties={
                        "role": validated.counterparty_org_role,
                    },
                    provenance=prov,
                ),
            )
            if org_node_id:
                rel_type = (
                    EdgeType.DELIVERED_TO
                    if validated.activity_type in {ActivityType.DELIVERY, ActivityType.DISTRIBUTION}
                    else EdgeType.SUPPLIES
                )
                _add_edge(edges, org_node_id, counterparty_id, rel_type, prov)

        # 4. Primary Facility node
        facility_node_id: str | None = None
        if validated.facility_name:
            facility_node_id = f"fac:{_slugify(validated.facility_name)}"
            fac_coords = (
                Coordinates(longitude=validated.longitude, latitude=validated.latitude)
                if validated.latitude is not None and validated.longitude is not None
                else None
            )
            fac_prov = prov.model_copy(
                update={
                    "completeness": (
                        CompletenessStatus.MISSING_LOCATION
                        if fac_coords is None
                        else prov.completeness
                    )
                }
            )
            _merge_node(
                nodes,
                GraphNode(
                    id=facility_node_id,
                    label=validated.facility_name,
                    node_type=NodeType.FACILITY,
                    coordinates=fac_coords,
                    properties={
                        "facility_type": validated.facility_type or validated.activity_type.value,
                        "city": validated.facility_city,
                        "country": validated.facility_country,
                        "latitude": validated.latitude,
                        "longitude": validated.longitude,
                    },
                    provenance=fac_prov,
                ),
            )
            _add_edge(edges, event_id, facility_node_id, EdgeType.OCCURRED_AT, prov)

        # 5. Destination Facility node (for transport / distribution / delivery)
        dest_facility_id: str | None = None
        if validated.destination_facility_name:
            dest_facility_id = f"fac:{_slugify(validated.destination_facility_name)}"
            dest_coords = (
                Coordinates(
                    longitude=validated.destination_longitude,
                    latitude=validated.destination_latitude,
                )
                if validated.destination_latitude is not None
                and validated.destination_longitude is not None
                else None
            )
            dest_prov = prov.model_copy(
                update={
                    "completeness": (
                        CompletenessStatus.MISSING_LOCATION
                        if dest_coords is None
                        else prov.completeness
                    )
                }
            )
            _merge_node(
                nodes,
                GraphNode(
                    id=dest_facility_id,
                    label=validated.destination_facility_name,
                    node_type=NodeType.FACILITY,
                    coordinates=dest_coords,
                    properties={
                        "facility_type": validated.destination_facility_type or "Destination",
                        "city": validated.destination_city,
                        "country": validated.destination_country,
                        "latitude": validated.destination_latitude,
                        "longitude": validated.destination_longitude,
                    },
                    provenance=dest_prov,
                ),
            )
            _add_edge(edges, event_id, dest_facility_id, EdgeType.DESTINED_FOR, prov)

        # 6. Input Materials / Products (supports multi-value delimited by ; or |)
        input_names = _split_multi(validated.input_item_name)
        input_ids: list[str] = []
        for item_name in input_names:
            prefix = "prd" if validated.input_item_type == NodeType.PRODUCT else "mat"
            item_id = f"{prefix}:{_slugify(item_name)}"
            input_ids.append(item_id)
            _merge_node(
                nodes,
                GraphNode(
                    id=item_id,
                    label=item_name,
                    node_type=validated.input_item_type,
                    properties={"category": validated.input_category},
                    provenance=prov,
                ),
            )
            _add_edge(
                edges,
                item_id,
                event_id,
                EdgeType.FED_INTO,
                prov,
                properties={"quantity": validated.quantity, "unit": validated.unit},
            )
            if org_node_id and validated.activity_type == ActivityType.SOURCING:
                _add_edge(edges, org_node_id, item_id, EdgeType.SUPPLIES, prov)

        # 7. Output Materials / Products
        output_names = _split_multi(validated.output_item_name)
        output_ids: list[str] = []
        for item_name in output_names:
            prefix = "prd" if validated.output_item_type == NodeType.PRODUCT else "mat"
            item_id = f"{prefix}:{_slugify(item_name)}"
            output_ids.append(item_id)
            _merge_node(
                nodes,
                GraphNode(
                    id=item_id,
                    label=item_name,
                    node_type=validated.output_item_type,
                    properties={
                        "category": validated.output_category,
                        "brand": validated.output_brand,
                        "sku": validated.output_sku,
                    },
                    provenance=prov,
                ),
            )
            if item_id not in input_ids:
                _add_edge(
                    edges,
                    event_id,
                    item_id,
                    EdgeType.PRODUCES,
                    prov,
                    properties={"quantity": validated.quantity, "unit": validated.unit},
                )
            if org_node_id and validated.activity_type in {ActivityType.SOURCING, ActivityType.MANUFACTURING}:
                _add_edge(edges, org_node_id, item_id, EdgeType.SUPPLIES, prov)
            if counterparty_id and validated.activity_type == ActivityType.DELIVERY:
                _add_edge(edges, event_id, counterparty_id, EdgeType.DELIVERED_TO, prov)

        # 8. Shipment node (optional)
        if validated.shipment_id or validated.tracking_code or validated.transport_mode:
            ship_key = validated.shipment_id or validated.tracking_code or f"{row_num}-{validated.activity_name}"
            ship_node_id = f"shp:{_slugify(ship_key)}"
            _merge_node(
                nodes,
                GraphNode(
                    id=ship_node_id,
                    label=validated.shipment_id or validated.tracking_code or f"Shipment ({validated.transport_mode})",
                    node_type=NodeType.SHIPMENT,
                    properties={
                        "tracking_code": validated.tracking_code,
                        "transport_mode": validated.transport_mode,
                        "quantity": validated.quantity,
                        "unit": validated.unit,
                        "departure_date": validated.departure_date,
                        "arrival_date": validated.arrival_date,
                    },
                    provenance=prov,
                ),
            )
            _add_edge(edges, event_id, ship_node_id, EdgeType.USES_SHIPMENT, prov)
            if facility_node_id:
                _add_edge(edges, facility_node_id, ship_node_id, EdgeType.DISPATCHES, prov)
            if dest_facility_id:
                _add_edge(edges, ship_node_id, dest_facility_id, EdgeType.DESTINED_FOR, prov)
            if counterparty_id and validated.activity_type in {ActivityType.DISTRIBUTION, ActivityType.DELIVERY}:
                _add_edge(edges, ship_node_id, counterparty_id, EdgeType.DELIVERED_TO, prov)

    valid_edges: list[GraphEdge] = []
    for edge in edges.values():
        if edge.source_id in nodes and edge.target_id in nodes:
            valid_edges.append(edge)
        else:
            issues.append(
                ValidationIssue(
                    row_number=edge.provenance.source_row or 0,
                    field="previous_event_id",
                    severity=ValidationSeverity.WARNING,
                    message=f"Skipped edge '{edge.id}' because endpoint '{edge.source_id}' or '{edge.target_id}' is not present.",
                )
            )

    from app.ingestion.location_compactor import compact_location_nodes

    final_nodes, final_edges = compact_location_nodes(list(nodes.values()), valid_edges)

    return ParsedGraphBundle(
        dataset_id=resolved_dataset_id,
        source_name=filename,
        nodes=final_nodes,
        edges=final_edges,
        rows_total=len(df),
        rows_accepted=rows_accepted,
        rows_rejected=rows_rejected,
        issues=issues,
    )
