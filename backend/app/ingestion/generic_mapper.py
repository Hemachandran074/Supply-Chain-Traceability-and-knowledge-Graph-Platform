from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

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
from app.ingestion.parser import (
    _add_edge,
    _clean_float,
    _clean_str,
    _merge_node,
    _normalize_activity_type,
    _normalize_confidence,
    _normalize_item_type,
    _slugify,
    _split_multi,
)


def _norm_key(key: str) -> str:
    return re.sub(r"[\s\-.]+", "_", str(key).strip().lower()).strip("_")


def _stringify_cell(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and pd.isna(val):
        return ""
    if isinstance(val, list):
        parts = [_stringify_cell(item) for item in val]
        return "; ".join(p for p in parts if p)
    if isinstance(val, dict):
        return json.dumps(val, ensure_ascii=False)
    return str(val)


def normalize_records_to_df(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Flatten arbitrary JSON objects into a normalized string DataFrame."""
    if not records:
        return pd.DataFrame()
    flat = pd.json_normalize(records, sep="_")
    for col in flat.columns:
        flat[col] = flat[col].map(_stringify_cell)
    flat.columns = [_norm_key(c) for c in flat.columns]
    return flat


def parse_json_payload(content: bytes, filename: str) -> tuple[str, Any]:
    """Decode UTF-8 / Latin-1 JSON or JSONL content and detect its structural shape."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    stripped = text.strip()
    if not stripped:
        raise ValueError("Uploaded JSON file is empty.")

    ext = Path(filename).suffix.lower()
    if ext == ".jsonl" or (not stripped.startswith("{") and not stripped.startswith("[")):
        rows: list[dict[str, Any]] = []
        for idx, line in enumerate(stripped.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError(f"JSONL line {idx} must be a JSON object.")
            rows.append(obj)
        return "records", rows

    parsed = json.loads(stripped)
    from app.ingestion.epcis_parser import is_epcis_payload

    if is_epcis_payload(parsed):
        return "epcis", parsed

    if isinstance(parsed, list):
        return "records", [r for r in parsed if isinstance(r, dict)]

    if not isinstance(parsed, dict):
        raise ValueError("JSON root must be an object or array of objects.")

    # Direct graph JSON: {"nodes": [...], "edges"|"links": [...]}
    if isinstance(parsed.get("nodes"), list) and (
        isinstance(parsed.get("edges"), list) or isinstance(parsed.get("links"), list)
    ):
        return "graph", parsed

    # Multi-section JSON: {"master": [...], "events": [...]} or {"suppliers": [...], "orders": [...], ...}
    list_sections = {
        _norm_key(k): [r for r in v if isinstance(r, dict)]
        for k, v in parsed.items()
        if isinstance(v, list) and any(isinstance(r, dict) for r in v)
    }
    if len(list_sections) == 1:
        only_rows = next(iter(list_sections.values()))
        return "records", only_rows
    if len(list_sections) > 1:
        return "sections", list_sections

    # Single JSON object record
    return "records", [parsed]


def _pick_first(raw: dict[str, Any], aliases: tuple[str, ...]) -> tuple[str | None, str | None]:
    """Return (value, matched_key) for the first non-empty alias in raw."""
    for alias in aliases:
        if alias in raw:
            val = _clean_str(raw.get(alias))
            if val is not None:
                return val, alias
    return None, None


def _pick_float_first(
    raw: dict[str, Any], aliases: tuple[str, ...]
) -> tuple[float | None, str | None]:
    for alias in aliases:
        if alias in raw:
            val = _clean_float(raw.get(alias), alias)
            if val is not None:
                return val, alias
    return None, None


# Generic semantic aliases so arbitrary CSV/Excel/JSON schemas map cleanly
EVENT_ID_ALIASES = (
    "event_id",
    "po_id",
    "order_id",
    "transaction_id",
    "record_id",
    "step_id",
    "activity_id",
    "id",
)
PREV_EVENT_ALIASES = (
    "previous_event_id",
    "prev_event_id",
    "parent_event_id",
    "upstream_event_id",
    "previous_step",
)
ACTIVITY_TYPE_ALIASES = (
    "why_activity_type",
    "activity_type",
    "event_type",
    "biz_step",
    "stage_type",
    "stage",
    "step_type",
    "process_type",
    "why",
    "action",
)
ACTIVITY_NAME_ALIASES = (
    "why_activity_name",
    "activity_name",
    "event_name",
    "step_name",
    "process_name",
    "event",
    "description",
    "title",
)
TIMESTAMP_ALIASES = (
    "when_timestamp",
    "timestamp",
    "event_time",
    "order_date",
    "occurred_at",
    "created_at",
    "date",
    "when",
    "ship_date",
)
STATUS_ALIASES = ("status", "order_status", "event_status", "delivery_status", "state")

ORG_ID_ALIASES = ("organization_id", "org_id", "supplier_id", "vendor_id", "company_id")
ORG_NAME_ALIASES = (
    "who_organization",
    "organization_name",
    "organization",
    "org_name",
    "supplier_name",
    "supplier",
    "vendor_name",
    "vendor",
    "company_name",
    "company",
    "actor",
    "who",
    "manufacturer",
    "shipping_carrier",
    "carrier",
)
ORG_ROLE_ALIASES = ("organization_role", "org_role", "actor_role", "role")
ORG_TIER_ALIASES = ("organization_tier", "tier", "supplier_tier")
ORG_COUNTRY_ALIASES = ("organization_country", "org_country", "supplier_country")

COUNTERPARTY_ID_ALIASES = ("counterparty_id", "customer_id", "buyer_id", "recipient_id")
COUNTERPARTY_NAME_ALIASES = (
    "counterparty_org_name",
    "counterparty",
    "recipient_org_name",
    "recipient",
    "customer_name",
    "customer",
    "buyer_name",
    "buyer",
    "client",
)
COUNTERPARTY_ROLE_ALIASES = ("counterparty_org_role", "recipient_role", "customer_segment")

FACILITY_ID_ALIASES = ("facility_id", "site_id", "location_id", "plant_id", "warehouse_id")
FACILITY_NAME_ALIASES = (
    "where_facility",
    "where_name",
    "facility_name",
    "facility",
    "origin_facility_name",
    "origin_facility",
    "origin_name",
    "site_name",
    "location_name",
    "plant_name",
    "warehouse_name",
    "where",
)
FACILITY_TYPE_ALIASES = ("facility_type", "site_type", "location_type", "where_type")
FACILITY_CITY_ALIASES = ("facility_city", "origin_city", "where_city", "city")
FACILITY_COUNTRY_ALIASES = ("facility_country", "origin_country", "where_country", "country")
LAT_ALIASES = (
    "latitude",
    "lat",
    "facility_latitude",
    "facility_lat",
    "where_latitude",
    "where_lat",
    "origin_latitude",
    "origin_lat",
    "coordinates_latitude",
    "coordinates_lat",
)
LON_ALIASES = (
    "longitude",
    "lon",
    "lng",
    "long",
    "facility_longitude",
    "facility_lon",
    "where_longitude",
    "where_lon",
    "where_lng",
    "origin_longitude",
    "origin_lon",
    "coordinates_longitude",
    "coordinates_lon",
    "coordinates_lng",
)

DEST_NAME_ALIASES = (
    "where_destination",
    "destination_facility_name",
    "destination_facility",
    "destination_name",
    "dest_facility",
    "destination",
    "to_facility",
)
DEST_TYPE_ALIASES = ("destination_facility_type", "dest_type")
DEST_CITY_ALIASES = ("destination_city", "dest_city", "to_city")
DEST_COUNTRY_ALIASES = ("destination_country", "dest_country", "to_country")
DEST_LAT_ALIASES = ("destination_latitude", "destination_lat", "dest_latitude", "dest_lat")
DEST_LON_ALIASES = (
    "destination_longitude",
    "destination_lon",
    "destination_lng",
    "dest_longitude",
    "dest_lon",
    "dest_lng",
)

INPUT_ALIASES = (
    "what_inputs",
    "input_item_name",
    "inputs",
    "input",
    "raw_material_name",
    "raw_material",
    "materials",
    "material",
    "component",
    "components",
)
INPUT_ID_ALIASES = ("input_item_id", "raw_material_id", "material_id")
OUTPUT_ALIASES = (
    "what_outputs",
    "output_item_name",
    "outputs",
    "output",
    "product_name",
    "product",
    "item_name",
    "item",
    "goods",
    "what",
)
OUTPUT_ID_ALIASES = ("output_item_id", "product_id")
OUTPUT_SKU_ALIASES = ("output_sku", "sku")
OUTPUT_BRAND_ALIASES = ("output_brand", "brand")
OUTPUT_CATEGORY_ALIASES = ("output_category", "category", "subcategory")

SHIPMENT_ALIASES = ("shipment_id", "tracking_code", "tracking_number", "awb", "bol")
TRANSPORT_MODE_ALIASES = ("transport_mode", "shipping_mode", "mode")
QUANTITY_ALIASES = ("quantity", "order_quantity", "qty", "amount")
UNIT_ALIASES = ("unit", "uom")
DEP_DATE_ALIASES = ("departure_date", "shipping_date_actual", "shipping_date_scheduled")
ARR_DATE_ALIASES = ("arrival_date", "delivery_date_actual", "delivery_date_planned")

SOURCE_ALIASES = ("source", "provenance_source", "data_source")
CONFIDENCE_ALIASES = ("confidence", "provenance_confidence")
COMPLETENESS_ALIASES = ("completeness", "provenance_completeness")
NOTES_ALIASES = ("notes", "comment", "remarks")

# Master entity explicit aliases
MASTER_TYPE_ALIASES = ("entity_type", "node_type", "record_type", "kind", "type")
MASTER_NAME_ALIASES = ("name", "label", "entity_name", "title")


def _infer_activity_type(
    raw_type: str | None,
    raw: dict[str, Any],
) -> ActivityType:
    if raw_type:
        try:
            return _normalize_activity_type(raw_type)
        except ValueError:
            # Fuzzy fallback on freeform text (e.g. "Air Freight" -> Transportation)
            lowered = raw_type.lower()
            if any(k in lowered for k in ("sourc", "mine", "procure", "extract", "raw")):
                return ActivityType.SOURCING
            if any(k in lowered for k in ("mfg", "manuf", "assembl", "refin", "produc", "smelt")):
                return ActivityType.MANUFACTURING
            if any(k in lowered for k in ("warehous", "stor", "depot", "hub", "stage")):
                return ActivityType.WAREHOUSING
            if any(k in lowered for k in ("ship", "freight", "air", "ocean", "truck", "rail", "transport", "transit")):
                return ActivityType.TRANSPORTATION
            if any(k in lowered for k in ("distrib", "allocat", "retail")):
                return ActivityType.DISTRIBUTION
            if any(k in lowered for k in ("deliv", "last", "order", "sale", "customer")):
                return ActivityType.DELIVERY

    cols = set(raw.keys())
    if "po_id" in cols or "raw_material_id" in cols:
        return ActivityType.SOURCING
    if "order_id" in cols and "customer_id" in cols:
        return ActivityType.DELIVERY
    if any(c in cols for c in ("shipment_id", "tracking_code", "transport_mode", "shipping_mode")):
        return ActivityType.TRANSPORTATION
    return ActivityType.MANUFACTURING


def _map_master_type(raw_type: str | None, cols: set[str]) -> NodeType | None:
    if raw_type:
        lowered = raw_type.strip().lower()
        mapping = {
            "organization": NodeType.ORGANIZATION,
            "org": NodeType.ORGANIZATION,
            "supplier": NodeType.ORGANIZATION,
            "vendor": NodeType.ORGANIZATION,
            "customer": NodeType.ORGANIZATION,
            "company": NodeType.ORGANIZATION,
            "carrier": NodeType.ORGANIZATION,
            "facility": NodeType.FACILITY,
            "site": NodeType.FACILITY,
            "location": NodeType.FACILITY,
            "plant": NodeType.FACILITY,
            "warehouse": NodeType.FACILITY,
            "port": NodeType.FACILITY,
            "material": NodeType.MATERIAL,
            "component": NodeType.MATERIAL,
            "raw_material": NodeType.MATERIAL,
            "part": NodeType.MATERIAL,
            "product": NodeType.PRODUCT,
            "sku": NodeType.PRODUCT,
            "finished_good": NodeType.PRODUCT,
            "goods": NodeType.PRODUCT,
        }
        if lowered in mapping:
            return mapping[lowered]

    if {"supplier_id", "supplier_name"}.issubset(cols) or {"customer_id", "customer_name"}.issubset(cols):
        return NodeType.ORGANIZATION
    if {"product_id", "product_name"}.issubset(cols):
        return NodeType.PRODUCT
    if {"material_id", "material_name"}.issubset(cols):
        return NodeType.MATERIAL
    if {"facility_id", "facility_name"}.issubset(cols):
        return NodeType.FACILITY
    return None


def _is_event_row(raw: dict[str, Any], cols: set[str]) -> bool:
    if any(_clean_str(raw.get(k)) for k in ACTIVITY_TYPE_ALIASES + ACTIVITY_NAME_ALIASES + EVENT_ID_ALIASES):
        # Make sure a pure Master row with `id` + `entity_type` isn't misclassified as an event
        if any(_clean_str(raw.get(k)) for k in MASTER_TYPE_ALIASES) and not any(
            _clean_str(raw.get(k)) for k in ACTIVITY_TYPE_ALIASES + ACTIVITY_NAME_ALIASES
        ):
            return False
        if _map_master_type(_pick_first(raw, MASTER_TYPE_ALIASES)[0], cols) is not None and not any(
            _clean_str(raw.get(k)) for k in ACTIVITY_TYPE_ALIASES + ACTIVITY_NAME_ALIASES
        ):
            return False
        return True
    if any(_clean_str(raw.get(k)) for k in TIMESTAMP_ALIASES + INPUT_ALIASES + OUTPUT_ALIASES + SHIPMENT_ALIASES):
        if _map_master_type(_pick_first(raw, MASTER_TYPE_ALIASES)[0], cols) is not None and not any(
            _clean_str(raw.get(k)) for k in INPUT_ALIASES + SHIPMENT_ALIASES
        ):
            return False
        return True
    return False


def parse_generic_graph_json(
    graph_obj: dict[str, Any],
    filename: str,
    dataset_id: str,
) -> ParsedGraphBundle:
    """Parse a generic JSON object containing `nodes` and `edges`/`links` arrays."""
    raw_nodes = graph_obj.get("nodes") or []
    raw_edges = graph_obj.get("edges") or graph_obj.get("links") or []

    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    issues: list[ValidationIssue] = []
    accepted = 0
    rejected = 0

    for idx, item in enumerate(raw_nodes, start=1):
        if not isinstance(item, dict):
            rejected += 1
            continue
        try:
            label = _clean_str(item.get("label") or item.get("name") or item.get("id"))
            if not label:
                raise ValueError("Graph JSON node requires 'label', 'name', or 'id'.")
            raw_type = _clean_str(item.get("node_type") or item.get("type") or item.get("category"))
            node_type = _map_master_type(raw_type, set(item.keys()))
            if node_type is None:
                if raw_type and raw_type.lower() in {"shipment", "transit"}:
                    node_type = NodeType.SHIPMENT
                elif raw_type and raw_type.lower() in {"event", "activity", "activityevent", "activity_event"}:
                    node_type = NodeType.ACTIVITY_EVENT
                else:
                    node_type = NodeType.ORGANIZATION

            node_id = _clean_str(item.get("id")) or f"{node_type.value[:3].lower()}:{_slugify(label)}"
            lat = _clean_float(item.get("latitude") or item.get("lat"), "latitude")
            lon = _clean_float(item.get("longitude") or item.get("lon") or item.get("lng"), "longitude")
            coords = (
                Coordinates(latitude=lat, longitude=lon)
                if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180
                else None
            )
            conf = _normalize_confidence(_clean_str(item.get("confidence")))
            prov = Provenance(
                dataset_id=dataset_id,
                source=_clean_str(item.get("source")) or filename,
                source_row=idx,
                confidence=conf,
                completeness=(
                    CompletenessStatus.MISSING_LOCATION
                    if node_type == NodeType.FACILITY and coords is None
                    else CompletenessStatus.COMPLETE
                ),
            )
            props = {
                k: v
                for k, v in item.items()
                if k not in {"id", "label", "name", "node_type", "type", "latitude", "longitude", "lat", "lon", "lng"}
                and v is not None
            }
            _merge_node(
                nodes,
                GraphNode(
                    id=node_id,
                    label=label,
                    node_type=node_type,
                    coordinates=coords,
                    properties=props,
                    provenance=prov,
                ),
            )
            accepted += 1
        except Exception as exc:
            rejected += 1
            issues.append(ValidationIssue(row_number=idx, severity=ValidationSeverity.ERROR, message=str(exc)))

    for idx, item in enumerate(raw_edges, start=1):
        if not isinstance(item, dict):
            continue
        src = _clean_str(item.get("source_id") or item.get("source") or item.get("from"))
        tgt = _clean_str(item.get("target_id") or item.get("target") or item.get("to"))
        if not src or not tgt or src not in nodes or tgt not in nodes or src == tgt:
            continue
        raw_rel = (_clean_str(item.get("edge_type") or item.get("type") or item.get("label")) or "SUPPLIES").upper()
        try:
            edge_type = EdgeType(raw_rel)
        except ValueError:
            edge_type = EdgeType.SUPPLIES
        prov = Provenance(
            dataset_id=dataset_id,
            source=_clean_str(item.get("source_doc")) or filename,
            source_row=idx,
            confidence=_normalize_confidence(_clean_str(item.get("confidence"))),
            completeness=CompletenessStatus.COMPLETE,
        )
        _add_edge(edges, src, tgt, edge_type, prov, label=raw_rel)

    return ParsedGraphBundle(
        dataset_id=dataset_id,
        source_name=filename,
        nodes=list(nodes.values()),
        edges=list(edges.values()),
        rows_total=len(raw_nodes),
        rows_accepted=accepted,
        rows_rejected=rejected,
        issues=issues,
    )


def parse_generic_dataframe(
    df: pd.DataFrame,
    filename: str,
    dataset_id: str,
    prefer_layer: str | None = None,
    max_event_rows: int | None = None,
    compact_locations: bool = True,
) -> ParsedGraphBundle:
    """
    Generic, schema-flexible parser for ANY tabular or normalized JSON dataset.
    Infers Master entities vs GS1 Event rows from column/field semantics without
    hardcoding file names, and preserves extra fields on node properties.
    """
    if df.empty:
        return ParsedGraphBundle(
            dataset_id=dataset_id,
            source_name=filename,
            nodes=[],
            edges=[],
            rows_total=0,
            rows_accepted=0,
            rows_rejected=0,
            issues=[
                ValidationIssue(
                    row_number=0,
                    severity=ValidationSeverity.ERROR,
                    message="Uploaded file contains no rows.",
                )
            ],
        )

    df = df.copy()
    df.columns = [_norm_key(c) for c in df.columns]
    cols = set(df.columns)
    total_rows = len(df)
    issues: list[ValidationIssue] = []

    if max_event_rows is not None and total_rows > max_event_rows and prefer_layer != "master":
        # Check if dataset looks transactional/event-heavy before capping
        sample_first = df.iloc[0].to_dict()
        if _is_event_row(sample_first, cols):
            df = df.head(max_event_rows)
            issues.append(
                ValidationIssue(
                    row_number=0,
                    severity=ValidationSeverity.WARNING,
                    message=f"Loaded first {max_event_rows} of {total_rows} rows from '{filename}' for responsive visualization.",
                )
            )

    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    rows_accepted = 0
    rows_rejected = 0

    for row_num, raw in enumerate(df.to_dict(orient="records"), start=2):
        if not any(_clean_str(v) for v in raw.values()):
            continue

        try:
            is_master_explicit = prefer_layer == "master" or (
                prefer_layer is None and not _is_event_row(raw, cols)
            )

            lat, _ = _pick_float_first(raw, LAT_ALIASES)
            lon, _ = _pick_float_first(raw, LON_ALIASES)
            if (lat is None) != (lon is None):
                raise ValueError("latitude and longitude must both be present or both blank")
            valid_coords = (
                lat is not None
                and lon is not None
                and -90.0 <= lat <= 90.0
                and -180.0 <= lon <= 180.0
            )
            coords = Coordinates(latitude=lat, longitude=lon) if valid_coords else None

            src, _ = _pick_first(raw, SOURCE_ALIASES)
            conf_raw, _ = _pick_first(raw, CONFIDENCE_ALIASES)
            comp_raw, _ = _pick_first(raw, COMPLETENESS_ALIASES)
            notes, _ = _pick_first(raw, NOTES_ALIASES)
            confidence = _normalize_confidence(conf_raw)

            if is_master_explicit:
                raw_type, _ = _pick_first(raw, MASTER_TYPE_ALIASES)
                node_type = _map_master_type(raw_type, cols)
                if node_type is None:
                    raise ValueError(
                        "Could not infer Master entity type (expected entity_type/name or supplier/product/customer/facility fields)."
                    )

                explicit_id, _ = _pick_first(
                    raw, ("entity_id", "supplier_id", "product_id", "customer_id", "facility_id", "material_id", "id")
                )
                label, _ = _pick_first(
                    raw,
                    MASTER_NAME_ALIASES
                    + ("supplier_name", "product_name", "customer_name", "facility_name", "material_name"),
                )
                label = label or explicit_id
                if not label:
                    raise ValueError("Master record requires a name or identifier.")

                prefixes = {
                    NodeType.ORGANIZATION: "org",
                    NodeType.FACILITY: "fac",
                    NodeType.MATERIAL: "mat",
                    NodeType.PRODUCT: "prd",
                }
                prefix = prefixes[node_type]
                id_token = explicit_id or label
                node_id = (
                    id_token
                    if id_token.startswith(f"{prefix}:")
                    else f"{prefix}:{_slugify(id_token)}"
                )

                completeness = (
                    CompletenessStatus.MISSING_LOCATION
                    if node_type == NodeType.FACILITY and coords is None
                    else CompletenessStatus.UNKNOWN_UPSTREAM
                    if node_type == NodeType.ORGANIZATION and label.lower().startswith("unknown")
                    else CompletenessStatus.PARTIAL
                    if comp_raw is None and node_type == NodeType.ORGANIZATION and coords is None
                    else CompletenessStatus.COMPLETE
                )
                if comp_raw:
                    completeness = CompletenessStatus(comp_raw.lower())

                prov = Provenance(
                    dataset_id=dataset_id,
                    source=src or filename,
                    source_row=row_num,
                    confidence=confidence if conf_raw else ConfidenceLevel.VERIFIED,
                    completeness=completeness,
                    notes=notes,
                )

                extra_props: dict[str, Any] = {"data_layer": "master"}
                for k, v in raw.items():
                    cleaned = _clean_str(v)
                    if cleaned is not None and k not in {"source", "confidence", "completeness", "notes"}:
                        extra_props[k] = cleaned

                _merge_node(
                    nodes,
                    GraphNode(
                        id=node_id,
                        label=label,
                        node_type=node_type,
                        coordinates=coords if node_type in {NodeType.FACILITY, NodeType.ORGANIZATION} else None,
                        properties=extra_props,
                        provenance=prov,
                        is_stub=False,
                    ),
                )

                parent_org, _ = _pick_first(raw, ("parent_org_name", "parent_org", "supplier_name"))
                if parent_org and parent_org != label:
                    parent_id = f"org:{_slugify(parent_org)}"
                    _merge_node(
                        nodes,
                        GraphNode(
                            id=parent_id,
                            label=parent_org,
                            node_type=NodeType.ORGANIZATION,
                            properties={"data_layer": "master"},
                            provenance=prov.model_copy(
                                update={"completeness": CompletenessStatus.PARTIAL}
                            ),
                            is_stub=True,
                        ),
                    )
                    _add_edge(edges, parent_id, node_id, EdgeType.SUPPLIES, prov)

                rows_accepted += 1
                continue

            # --- Generic Event / Activity / Order Row ---
            raw_act_type, _ = _pick_first(raw, ACTIVITY_TYPE_ALIASES)
            activity_type = _infer_activity_type(raw_act_type, raw)

            raw_evt_id, _ = _pick_first(raw, EVENT_ID_ALIASES)
            raw_act_name, _ = _pick_first(raw, ACTIVITY_NAME_ALIASES)
            what_in, _ = _pick_first(raw, INPUT_ALIASES)
            what_in_id, _ = _pick_first(raw, INPUT_ID_ALIASES)
            what_out, _ = _pick_first(raw, OUTPUT_ALIASES)
            what_out_id, _ = _pick_first(raw, OUTPUT_ID_ALIASES)

            in_items = _split_multi(what_in or what_in_id)
            out_items = _split_multi(what_out or what_out_id)

            activity_name = raw_act_name or (
                f"{activity_type.value} {raw_evt_id}"
                if raw_evt_id
                else f"{activity_type.value}: {out_items[0] if out_items else in_items[0] if in_items else f'Step {row_num}'}"
            )

            when_ts, _ = _pick_first(raw, TIMESTAMP_ALIASES)
            status, _ = _pick_first(raw, STATUS_ALIASES)
            who_org, _ = _pick_first(raw, ORG_NAME_ALIASES)
            who_org_id, _ = _pick_first(raw, ORG_ID_ALIASES)
            who_role, _ = _pick_first(raw, ORG_ROLE_ALIASES)
            who_tier, _ = _pick_first(raw, ORG_TIER_ALIASES)
            who_country, _ = _pick_first(raw, ORG_COUNTRY_ALIASES)

            cp_name, _ = _pick_first(raw, COUNTERPARTY_NAME_ALIASES)
            cp_id, _ = _pick_first(raw, COUNTERPARTY_ID_ALIASES)
            cp_role, _ = _pick_first(raw, COUNTERPARTY_ROLE_ALIASES)

            fac_name, _ = _pick_first(raw, FACILITY_NAME_ALIASES)
            fac_id_raw, _ = _pick_first(raw, FACILITY_ID_ALIASES)
            fac_type, _ = _pick_first(raw, FACILITY_TYPE_ALIASES)
            fac_city, _ = _pick_first(raw, FACILITY_CITY_ALIASES)
            fac_country, _ = _pick_first(raw, FACILITY_COUNTRY_ALIASES)

            dest_name, _ = _pick_first(raw, DEST_NAME_ALIASES)
            dest_type, _ = _pick_first(raw, DEST_TYPE_ALIASES)
            dest_city, _ = _pick_first(raw, DEST_CITY_ALIASES)
            dest_country, _ = _pick_first(raw, DEST_COUNTRY_ALIASES)
            dest_lat, _ = _pick_float_first(raw, DEST_LAT_ALIASES)
            dest_lon, _ = _pick_float_first(raw, DEST_LON_ALIASES)
            dest_coords = (
                Coordinates(latitude=dest_lat, longitude=dest_lon)
                if dest_lat is not None and dest_lon is not None and -90 <= dest_lat <= 90 and -180 <= dest_lon <= 180
                else None
            )

            ship_id, _ = _pick_first(raw, SHIPMENT_ALIASES)
            transport_mode, _ = _pick_first(raw, TRANSPORT_MODE_ALIASES)
            qty, _ = _pick_float_first(raw, QUANTITY_ALIASES)
            unit, _ = _pick_first(raw, UNIT_ALIASES)
            dep_date, _ = _pick_first(raw, DEP_DATE_ALIASES)
            arr_date, _ = _pick_first(raw, ARR_DATE_ALIASES)

            in_type_raw, _ = _pick_first(raw, ("input_item_type",))
            out_type_raw, _ = _pick_first(raw, ("output_item_type",))
            in_type = _normalize_item_type(
                in_type_raw,
                NodeType.PRODUCT if what_in_id and what_in_id.upper().startswith("PROD") else NodeType.MATERIAL,
            )
            out_type = _normalize_item_type(
                out_type_raw,
                NodeType.PRODUCT
                if (what_out_id and what_out_id.upper().startswith("PROD"))
                or activity_type in {ActivityType.MANUFACTURING, ActivityType.DISTRIBUTION, ActivityType.DELIVERY}
                else NodeType.MATERIAL,
            )

            missing_dims: list[str] = []
            if not (in_items or out_items or ship_id):
                missing_dims.append("what")
            if not (fac_name or fac_id_raw):
                missing_dims.append("where")
            if not when_ts:
                missing_dims.append("when")
            if not (who_org or who_org_id) or (who_org and who_org.lower().startswith("unknown")):
                missing_dims.append("who")

            completeness = (
                CompletenessStatus.UNKNOWN_UPSTREAM
                if "who" in missing_dims and confidence == ConfidenceLevel.UNKNOWN
                else CompletenessStatus.MISSING_LOCATION
                if (fac_name or fac_id_raw) and coords is None
                else CompletenessStatus.PARTIAL
                if missing_dims
                else CompletenessStatus.COMPLETE
            )
            if comp_raw:
                completeness = CompletenessStatus(comp_raw.lower())

            prov = Provenance(
                dataset_id=dataset_id,
                source=src or filename,
                source_row=row_num,
                confidence=confidence,
                completeness=completeness,
                notes=notes,
            )

            event_id = (
                f"evt:{_slugify(raw_evt_id)}"
                if raw_evt_id
                else f"evt:{dataset_id}:{row_num}:{_slugify(activity_name)}"
            )
            evt_props: dict[str, Any] = {
                "data_layer": "event",
                "activity_type": activity_type.value,
                "timestamp": when_ts,
                "status": status or "Recorded",
                "gs1_what": ", ".join(out_items or in_items) if (out_items or in_items) else ship_id,
                "gs1_where": fac_name or fac_id_raw,
                "gs1_when": when_ts,
                "gs1_why": activity_type.value,
                "missing_dimensions": ", ".join(missing_dims) if missing_dims else None,
            }
            _merge_node(
                nodes,
                GraphNode(
                    id=event_id,
                    label=activity_name,
                    node_type=NodeType.ACTIVITY_EVENT,
                    activity_type=activity_type,
                    properties=evt_props,
                    provenance=prov,
                    is_stub=False,
                ),
            )

            prev_raw, _ = _pick_first(raw, PREV_EVENT_ALIASES)
            for prev_item in _split_multi(prev_raw):
                _add_edge(edges, f"evt:{_slugify(prev_item)}", event_id, EdgeType.NEXT_STAGE, prov)

            use_stubs = prefer_layer == "event"
            ref_prov = (
                prov.model_copy(
                    update={
                        "confidence": ConfidenceLevel.INFERRED,
                        "completeness": CompletenessStatus.PARTIAL,
                    }
                )
                if use_stubs
                else prov
            )

            org_node_id: str | None = None
            if who_org or who_org_id:
                org_token = who_org_id or who_org or ""
                org_node_id = f"org:{_slugify(org_token)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=org_node_id,
                        label=who_org or who_org_id or "",
                        node_type=NodeType.ORGANIZATION,
                        properties={
                            "data_layer": "master",
                            "role": who_role,
                            "tier": who_tier,
                            "country": who_country,
                        },
                        provenance=ref_prov,
                        is_stub=use_stubs,
                    ),
                )
                _add_edge(edges, event_id, org_node_id, EdgeType.PERFORMED_BY, prov)

            cp_node_id: str | None = None
            if cp_name or cp_id:
                cp_token = cp_id or cp_name or ""
                cp_node_id = f"org:{_slugify(cp_token)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=cp_node_id,
                        label=cp_name or cp_id or "",
                        node_type=NodeType.ORGANIZATION,
                        properties={"data_layer": "master", "role": cp_role or "Client"},
                        provenance=ref_prov,
                        is_stub=use_stubs,
                    ),
                )
                if org_node_id:
                    rel = (
                        EdgeType.DELIVERED_TO
                        if activity_type in {ActivityType.DELIVERY, ActivityType.DISTRIBUTION}
                        else EdgeType.SUPPLIES
                    )
                    _add_edge(edges, org_node_id, cp_node_id, rel, prov)
                if activity_type == ActivityType.DELIVERY:
                    _add_edge(edges, event_id, cp_node_id, EdgeType.DELIVERED_TO, prov)

            fac_node_id: str | None = None
            if fac_name or fac_id_raw:
                fac_token = fac_id_raw or fac_name or ""
                fac_node_id = f"fac:{_slugify(fac_token)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=fac_node_id,
                        label=fac_name or fac_id_raw or "",
                        node_type=NodeType.FACILITY,
                        coordinates=coords,
                        properties={
                            "data_layer": "master",
                            "facility_type": fac_type or activity_type.value,
                            "city": fac_city,
                            "country": fac_country,
                            "latitude": lat,
                            "longitude": lon,
                        },
                        provenance=ref_prov.model_copy(
                            update={
                                "completeness": (
                                    CompletenessStatus.MISSING_LOCATION
                                    if coords is None
                                    else ref_prov.completeness
                                )
                            }
                        ),
                        is_stub=use_stubs and coords is None,
                    ),
                )
                _add_edge(edges, event_id, fac_node_id, EdgeType.OCCURRED_AT, prov)

            dest_node_id: str | None = None
            if dest_name:
                dest_node_id = f"fac:{_slugify(dest_name)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=dest_node_id,
                        label=dest_name,
                        node_type=NodeType.FACILITY,
                        coordinates=dest_coords,
                        properties={
                            "data_layer": "master",
                            "facility_type": dest_type or "Destination",
                            "city": dest_city,
                            "country": dest_country,
                            "latitude": dest_lat,
                            "longitude": dest_lon,
                        },
                        provenance=ref_prov.model_copy(
                            update={
                                "completeness": (
                                    CompletenessStatus.MISSING_LOCATION
                                    if dest_coords is None
                                    else ref_prov.completeness
                                )
                            }
                        ),
                        is_stub=use_stubs and dest_coords is None,
                    ),
                )
                _add_edge(edges, event_id, dest_node_id, EdgeType.DESTINED_FOR, prov)

            in_ids: list[str] = []
            for idx_item, item_label in enumerate(in_items):
                token = what_in_id if idx_item == 0 and what_in_id and len(in_items) == 1 else item_label
                prefix = "prd" if in_type == NodeType.PRODUCT else "mat"
                item_id = f"{prefix}:{_slugify(token)}"
                in_ids.append(item_id)
                _merge_node(
                    nodes,
                    GraphNode(
                        id=item_id,
                        label=item_label,
                        node_type=in_type,
                        properties={"data_layer": "master"},
                        provenance=ref_prov,
                        is_stub=use_stubs,
                    ),
                )
                _add_edge(
                    edges,
                    item_id,
                    event_id,
                    EdgeType.FED_INTO,
                    prov,
                    properties={"quantity": qty, "unit": unit},
                )
                if org_node_id and activity_type == ActivityType.SOURCING:
                    _add_edge(edges, org_node_id, item_id, EdgeType.SUPPLIES, prov)

            sku_val, _ = _pick_first(raw, OUTPUT_SKU_ALIASES)
            brand_val, _ = _pick_first(raw, OUTPUT_BRAND_ALIASES)
            cat_val, _ = _pick_first(raw, OUTPUT_CATEGORY_ALIASES)

            for idx_item, item_label in enumerate(out_items):
                token = what_out_id if idx_item == 0 and what_out_id and len(out_items) == 1 else item_label
                prefix = "prd" if out_type == NodeType.PRODUCT else "mat"
                item_id = f"{prefix}:{_slugify(token)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=item_id,
                        label=item_label,
                        node_type=out_type,
                        properties={
                            "data_layer": "master",
                            "category": cat_val,
                            "brand": brand_val,
                            "sku": sku_val,
                        },
                        provenance=ref_prov,
                        is_stub=use_stubs,
                    ),
                )
                if item_id not in in_ids:
                    _add_edge(
                        edges,
                        event_id,
                        item_id,
                        EdgeType.PRODUCES,
                        prov,
                        properties={"quantity": qty, "unit": unit},
                    )
                if org_node_id and activity_type in {ActivityType.SOURCING, ActivityType.MANUFACTURING}:
                    _add_edge(edges, org_node_id, item_id, EdgeType.SUPPLIES, prov)

            if ship_id or transport_mode or dep_date or arr_date:
                ship_key = ship_id or raw_evt_id or f"{row_num}-{activity_name}"
                ship_node_id = f"shp:{_slugify(ship_key)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=ship_node_id,
                        label=ship_id or f"Shipment ({transport_mode or ship_key})",
                        node_type=NodeType.SHIPMENT,
                        properties={
                            "data_layer": "event",
                            "transport_mode": transport_mode,
                            "quantity": qty,
                            "unit": unit,
                            "departure_date": dep_date,
                            "arrival_date": arr_date,
                        },
                        provenance=prov,
                        is_stub=False,
                    ),
                )
                _add_edge(edges, event_id, ship_node_id, EdgeType.USES_SHIPMENT, prov)
                if fac_node_id:
                    _add_edge(edges, fac_node_id, ship_node_id, EdgeType.DISPATCHES, prov)
                if dest_node_id:
                    _add_edge(edges, ship_node_id, dest_node_id, EdgeType.DESTINED_FOR, prov)
                if cp_node_id and activity_type in {ActivityType.DISTRIBUTION, ActivityType.DELIVERY}:
                    _add_edge(edges, ship_node_id, cp_node_id, EdgeType.DELIVERED_TO, prov)

            rows_accepted += 1
        except Exception as exc:
            rows_rejected += 1
            issues.append(
                ValidationIssue(
                    row_number=row_num,
                    severity=ValidationSeverity.ERROR,
                    message=str(exc),
                )
            )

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

    if compact_locations:
        from app.ingestion.location_compactor import compact_location_nodes

        final_nodes, final_edges = compact_location_nodes(list(nodes.values()), valid_edges)
    else:
        final_nodes, final_edges = list(nodes.values()), valid_edges

    return ParsedGraphBundle(
        dataset_id=dataset_id,
        source_name=filename,
        nodes=final_nodes,
        edges=final_edges,
        rows_total=total_rows,
        rows_accepted=rows_accepted,
        rows_rejected=rows_rejected,
        issues=issues,
    )
