from __future__ import annotations

from pathlib import Path
from typing import Any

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
    _load_dataframe,
    _merge_node,
    _normalize_activity_type,
    _normalize_completeness,
    _normalize_confidence,
    _normalize_item_type,
    _slugify,
    _split_multi,
)


MASTER_TEMPLATE_COLUMNS: list[str] = [
    "entity_type",
    "entity_id",
    "name",
    "role_or_type",
    "tier",
    "category",
    "brand",
    "sku",
    "city",
    "country",
    "latitude",
    "longitude",
    "parent_org_name",
    "source",
    "confidence",
    "completeness",
    "notes",
]

EVENT_TEMPLATE_COLUMNS: list[str] = [
    "event_id",
    "previous_event_id",
    "why_activity_type",
    "why_activity_name",
    "when_timestamp",
    "status",
    "who_organization",
    "counterparty_org_name",
    "where_facility",
    "where_destination",
    "what_inputs",
    "input_item_type",
    "what_outputs",
    "output_item_type",
    "shipment_id",
    "tracking_code",
    "transport_mode",
    "quantity",
    "unit",
    "departure_date",
    "arrival_date",
    "source",
    "confidence",
    "notes",
]


def _pick(raw: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        val = _clean_str(raw.get(key))
        if val is not None:
            return val
    return None


def _normalize_master_entity_type(raw: str | None) -> NodeType:
    if not raw:
        raise ValueError("entity_type is required (Organization, Facility, Material, or Product)")
    lowered = raw.strip().lower()
    mapping = {
        "organization": NodeType.ORGANIZATION,
        "org": NodeType.ORGANIZATION,
        "supplier": NodeType.ORGANIZATION,
        "company": NodeType.ORGANIZATION,
        "facility": NodeType.FACILITY,
        "location": NodeType.FACILITY,
        "site": NodeType.FACILITY,
        "plant": NodeType.FACILITY,
        "warehouse": NodeType.FACILITY,
        "material": NodeType.MATERIAL,
        "component": NodeType.MATERIAL,
        "raw_material": NodeType.MATERIAL,
        "product": NodeType.PRODUCT,
        "finished_good": NodeType.PRODUCT,
        "sku": NodeType.PRODUCT,
    }
    if lowered in mapping:
        return mapping[lowered]
    raise ValueError(
        f"Unsupported Master entity_type '{raw}'. Expected Organization, Facility, Material, or Product."
    )


def _master_node_id(node_type: NodeType, name: str, explicit_id: str | None) -> str:
    prefixes = {
        NodeType.ORGANIZATION: "org",
        NodeType.FACILITY: "fac",
        NodeType.MATERIAL: "mat",
        NodeType.PRODUCT: "prd",
    }
    prefix = prefixes[node_type]
    if explicit_id:
        if explicit_id.startswith(f"{prefix}:"):
            return explicit_id
        return f"{prefix}:{_slugify(explicit_id)}"
    return f"{prefix}:{_slugify(name)}"


def parse_master_data_file(
    content: bytes,
    filename: str,
    dataset_id: str | None = None,
) -> ParsedGraphBundle:
    """Parse Master Data (CSV, Excel, or JSON) into canonical Organizations, Facilities, Materials, Products."""
    resolved_dataset_id = _slugify(dataset_id or Path(filename).stem or "master-dataset")
    ext = Path(filename).suffix.lower()
    if ext in {".json", ".jsonl", ".jsonld"}:
        from app.ingestion.epcis_parser import parse_epcis_json
        from app.ingestion.generic_mapper import (
            normalize_records_to_df,
            parse_generic_dataframe,
            parse_generic_graph_json,
            parse_json_payload,
        )

        shape, payload = parse_json_payload(content, filename)
        if shape == "epcis":
            return parse_epcis_json(
                payload,
                filename,
                resolved_dataset_id,
                compact_locations=False,
            )
        if shape == "graph":
            return parse_generic_graph_json(payload, filename, resolved_dataset_id)
        if shape == "sections":
            bundles = [
                parse_generic_dataframe(
                    normalize_records_to_df(rows),
                    f"{filename}#{sec}",
                    resolved_dataset_id,
                    prefer_layer="master",
                    compact_locations=False,
                )
                for sec, rows in payload.items()
                if rows
            ]
            return merge_parsed_bundles(bundles, None, resolved_dataset_id)
        df = normalize_records_to_df(payload)
        return parse_generic_dataframe(
            df, filename, resolved_dataset_id, prefer_layer="master"
        )

    df = _load_dataframe(content, filename)
    issues: list[ValidationIssue] = []

    if df.empty:
        issues.append(
            ValidationIssue(
                row_number=0,
                severity=ValidationSeverity.ERROR,
                message="Master data file contains no rows.",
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

    if "entity_type" not in df.columns or "name" not in df.columns:
        from app.ingestion.generic_mapper import parse_generic_dataframe
        from app.ingestion.relational_adapter import try_parse_relational_master

        rel_bundle = try_parse_relational_master(df, filename, resolved_dataset_id)
        if rel_bundle is not None:
            return rel_bundle

        return parse_generic_dataframe(
            df, filename, resolved_dataset_id, prefer_layer="master"
        )

    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    rows_accepted = 0
    rows_rejected = 0

    for row_num, raw in enumerate(df.to_dict(orient="records"), start=2):
        if not any(_clean_str(v) for v in raw.values()):
            continue

        try:
            node_type = _normalize_master_entity_type(_clean_str(raw.get("entity_type")))
            name = _clean_str(raw.get("name"))
            if not name:
                raise ValueError("name is required for Master Data row")

            lat = _clean_float(raw.get("latitude"), "latitude")
            lon = _clean_float(raw.get("longitude"), "longitude")
            if (lat is None) != (lon is None):
                raise ValueError("latitude and longitude must both be present or both blank")

            coords = (
                Coordinates(latitude=lat, longitude=lon)
                if lat is not None and lon is not None
                else None
            )
            has_missing_coords = node_type == NodeType.FACILITY and coords is None
            has_unknown_actor = (
                node_type == NodeType.ORGANIZATION and name.lower().startswith("unknown")
            )

            confidence = _normalize_confidence(_clean_str(raw.get("confidence")))
            completeness = _normalize_completeness(
                _clean_str(raw.get("completeness")),
                has_missing_coords=has_missing_coords,
                has_unknown_actor=has_unknown_actor,
            )
            prov = Provenance(
                dataset_id=resolved_dataset_id,
                source=_clean_str(raw.get("source")) or filename,
                source_row=row_num,
                confidence=confidence,
                completeness=completeness,
                notes=_clean_str(raw.get("notes")),
            )

            node_id = _master_node_id(node_type, name, _clean_str(raw.get("entity_id")))
            role_or_type = _clean_str(raw.get("role_or_type"))

            props: dict[str, Any] = {"data_layer": "master"}
            if node_type == NodeType.ORGANIZATION:
                props.update(
                    {
                        "role": role_or_type,
                        "tier": _clean_str(raw.get("tier")),
                        "country": _clean_str(raw.get("country")),
                    }
                )
            elif node_type == NodeType.FACILITY:
                props.update(
                    {
                        "facility_type": role_or_type or "Facility",
                        "city": _clean_str(raw.get("city")),
                        "country": _clean_str(raw.get("country")),
                        "latitude": lat,
                        "longitude": lon,
                    }
                )
                if coords is None:
                    issues.append(
                        ValidationIssue(
                            row_number=row_num,
                            field="latitude/longitude",
                            severity=ValidationSeverity.WARNING,
                            message=f"Master facility '{name}' missing coordinates; marked unmapped.",
                        )
                    )
            elif node_type == NodeType.MATERIAL:
                props.update(
                    {
                        "category": _clean_str(raw.get("category")) or role_or_type,
                    }
                )
            elif node_type == NodeType.PRODUCT:
                props.update(
                    {
                        "category": _clean_str(raw.get("category")) or role_or_type,
                        "brand": _clean_str(raw.get("brand")),
                        "sku": _clean_str(raw.get("sku")),
                    }
                )

            _merge_node(
                nodes,
                GraphNode(
                    id=node_id,
                    label=name,
                    node_type=node_type,
                    coordinates=coords,
                    properties=props,
                    provenance=prov,
                    is_stub=False,
                ),
            )

            parent_org = _clean_str(raw.get("parent_org_name"))
            if parent_org:
                parent_id = f"org:{_slugify(parent_org)}"
                if parent_id not in nodes:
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
                if node_type in {NodeType.MATERIAL, NodeType.PRODUCT, NodeType.ORGANIZATION}:
                    _add_edge(edges, parent_id, node_id, EdgeType.SUPPLIES, prov)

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

    return ParsedGraphBundle(
        dataset_id=resolved_dataset_id,
        source_name=filename,
        nodes=list(nodes.values()),
        edges=list(edges.values()),
        rows_total=len(df),
        rows_accepted=rows_accepted,
        rows_rejected=rows_rejected,
        issues=issues,
    )


def parse_event_data_file(
    content: bytes,
    filename: str,
    dataset_id: str | None = None,
    max_rows: int | None = 150,
) -> ParsedGraphBundle:
    """
    Parse GS1-aligned Event Data (CSV, Excel, or JSON) tolerating incomplete fields.
    References Master entities via stub canonical nodes so Master metadata is never overwritten.
    """
    resolved_dataset_id = _slugify(dataset_id or Path(filename).stem or "event-dataset")
    ext = Path(filename).suffix.lower()
    if ext in {".json", ".jsonl", ".jsonld"}:
        from app.ingestion.epcis_parser import parse_epcis_json
        from app.ingestion.generic_mapper import (
            normalize_records_to_df,
            parse_generic_dataframe,
            parse_generic_graph_json,
            parse_json_payload,
        )

        shape, payload = parse_json_payload(content, filename)
        if shape == "epcis":
            return parse_epcis_json(
                payload,
                filename,
                resolved_dataset_id,
                max_events=max_rows,
                compact_locations=False,
            )
        if shape == "graph":
            return parse_generic_graph_json(payload, filename, resolved_dataset_id)
        if shape == "sections":
            bundles = [
                parse_generic_dataframe(
                    normalize_records_to_df(rows),
                    f"{filename}#{sec}",
                    resolved_dataset_id,
                    prefer_layer="event",
                    max_event_rows=max_rows,
                    compact_locations=False,
                )
                for sec, rows in payload.items()
                if rows
            ]
            return merge_parsed_bundles(None, bundles, resolved_dataset_id)
        df = normalize_records_to_df(payload)
        return parse_generic_dataframe(
            df,
            filename,
            resolved_dataset_id,
            prefer_layer="event",
            max_event_rows=max_rows,
            compact_locations=False,
        )

    df = _load_dataframe(content, filename)
    issues: list[ValidationIssue] = []

    if df.empty:
        issues.append(
            ValidationIssue(
                row_number=0,
                severity=ValidationSeverity.ERROR,
                message="Event data file contains no rows.",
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

    has_why_type = any(c in df.columns for c in ("why_activity_type", "activity_type"))
    has_why_name = any(c in df.columns for c in ("why_activity_name", "activity_name"))
    if not (has_why_type and has_why_name):
        from app.ingestion.generic_mapper import parse_generic_dataframe
        from app.ingestion.relational_adapter import try_parse_relational_events

        rel_bundle = try_parse_relational_events(
            df, filename, resolved_dataset_id, max_rows=max_rows
        )
        if rel_bundle is not None:
            return rel_bundle

        return parse_generic_dataframe(
            df,
            filename,
            resolved_dataset_id,
            prefer_layer="event",
            max_event_rows=max_rows,
            compact_locations=False,
        )

    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    rows_accepted = 0
    rows_rejected = 0

    for row_num, raw in enumerate(df.to_dict(orient="records"), start=2):
        if not any(_clean_str(v) for v in raw.values()):
            continue

        try:
            activity_type = _normalize_activity_type(
                _pick(raw, "why_activity_type", "activity_type")
            )
            activity_name = _pick(raw, "why_activity_name", "activity_name")
            if not activity_name:
                raise ValueError("why_activity_name / activity_name is required")

            raw_event_id = _pick(raw, "event_id")
            prev_raw = _pick(raw, "previous_event_id")
            when_ts = _pick(raw, "when_timestamp", "timestamp")
            status = _pick(raw, "status") or "Recorded"
            who_org = _pick(raw, "who_organization", "organization_name")
            counterparty = _pick(raw, "counterparty_org_name", "recipient_org_name")
            where_fac = _pick(raw, "where_facility", "facility_name")
            where_dest = _pick(raw, "where_destination", "destination_facility_name")
            what_in = _pick(raw, "what_inputs", "input_item_name")
            what_out = _pick(raw, "what_outputs", "output_item_name")

            input_type = _normalize_item_type(
                _pick(raw, "input_item_type"), NodeType.MATERIAL
            )
            output_type = _normalize_item_type(
                _pick(raw, "output_item_type"),
                NodeType.PRODUCT
                if activity_type in {ActivityType.MANUFACTURING, ActivityType.DISTRIBUTION, ActivityType.DELIVERY}
                else NodeType.MATERIAL,
            )

            shipment_id = _pick(raw, "shipment_id")
            tracking_code = _pick(raw, "tracking_code")
            transport_mode = _pick(raw, "transport_mode")
            quantity = _clean_float(_pick(raw, "quantity"), "quantity")
            unit = _pick(raw, "unit")
            departure_date = _pick(raw, "departure_date")
            arrival_date = _pick(raw, "arrival_date")

            missing_dims: list[str] = []
            if not (what_in or what_out or shipment_id):
                missing_dims.append("what")
            if not where_fac:
                missing_dims.append("where")
            if not when_ts:
                missing_dims.append("when")
            if not who_org or who_org.lower().startswith("unknown"):
                missing_dims.append("who")

            confidence = _normalize_confidence(_pick(raw, "confidence"))
            completeness = (
                CompletenessStatus.COMPLETE
                if not missing_dims and confidence == ConfidenceLevel.VERIFIED
                else CompletenessStatus.UNKNOWN_UPSTREAM
                if "who" in missing_dims and confidence == ConfidenceLevel.UNKNOWN
                else CompletenessStatus.PARTIAL
                if missing_dims
                else CompletenessStatus.COMPLETE
            )

            prov = Provenance(
                dataset_id=resolved_dataset_id,
                source=_pick(raw, "source") or filename,
                source_row=row_num,
                confidence=confidence,
                completeness=completeness,
                notes=_pick(raw, "notes"),
            )

            if missing_dims:
                issues.append(
                    ValidationIssue(
                        row_number=row_num,
                        field=",".join(missing_dims),
                        severity=ValidationSeverity.WARNING,
                        message=(
                            f"Event '{activity_name}' ingested with missing GS1 dimension(s): "
                            f"{', '.join(missing_dims)}."
                        ),
                    )
                )

            event_id = (
                f"evt:{_slugify(raw_event_id)}"
                if raw_event_id
                else f"evt:{resolved_dataset_id}:{row_num}:{_slugify(activity_name)}"
            )
            _merge_node(
                nodes,
                GraphNode(
                    id=event_id,
                    label=activity_name,
                    node_type=NodeType.ACTIVITY_EVENT,
                    activity_type=activity_type,
                    coordinates=None,
                    properties={
                        "data_layer": "event",
                        "activity_type": activity_type.value,
                        "timestamp": when_ts,
                        "status": status,
                        "gs1_what": what_out or what_in or shipment_id,
                        "gs1_where": where_fac,
                        "gs1_when": when_ts,
                        "gs1_why": activity_type.value,
                        "missing_dimensions": ", ".join(missing_dims) if missing_dims else None,
                    },
                    provenance=prov,
                    is_stub=False,
                ),
            )

            for prev_item in _split_multi(prev_raw):
                prev_id = f"evt:{_slugify(prev_item)}"
                _add_edge(edges, prev_id, event_id, EdgeType.NEXT_STAGE, prov)

            stub_prov = prov.model_copy(
                update={"confidence": ConfidenceLevel.INFERRED, "completeness": CompletenessStatus.PARTIAL}
            )

            org_id: str | None = None
            if who_org:
                org_id = f"org:{_slugify(who_org)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=org_id,
                        label=who_org,
                        node_type=NodeType.ORGANIZATION,
                        properties={"data_layer": "master"},
                        provenance=stub_prov,
                        is_stub=True,
                    ),
                )
                _add_edge(edges, event_id, org_id, EdgeType.PERFORMED_BY, prov)

            counterparty_id: str | None = None
            if counterparty:
                counterparty_id = f"org:{_slugify(counterparty)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=counterparty_id,
                        label=counterparty,
                        node_type=NodeType.ORGANIZATION,
                        properties={"data_layer": "master"},
                        provenance=stub_prov,
                        is_stub=True,
                    ),
                )
                if org_id:
                    rel = (
                        EdgeType.DELIVERED_TO
                        if activity_type in {ActivityType.DELIVERY, ActivityType.DISTRIBUTION}
                        else EdgeType.SUPPLIES
                    )
                    _add_edge(edges, org_id, counterparty_id, rel, prov)

            fac_id: str | None = None
            if where_fac:
                fac_id = f"fac:{_slugify(where_fac)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=fac_id,
                        label=where_fac,
                        node_type=NodeType.FACILITY,
                        properties={"data_layer": "master"},
                        provenance=stub_prov.model_copy(
                            update={"completeness": CompletenessStatus.MISSING_LOCATION}
                        ),
                        is_stub=True,
                    ),
                )
                _add_edge(edges, event_id, fac_id, EdgeType.OCCURRED_AT, prov)

            dest_fac_id: str | None = None
            if where_dest:
                dest_fac_id = f"fac:{_slugify(where_dest)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=dest_fac_id,
                        label=where_dest,
                        node_type=NodeType.FACILITY,
                        properties={"data_layer": "master"},
                        provenance=stub_prov.model_copy(
                            update={"completeness": CompletenessStatus.MISSING_LOCATION}
                        ),
                        is_stub=True,
                    ),
                )
                _add_edge(edges, event_id, dest_fac_id, EdgeType.DESTINED_FOR, prov)

            input_ids: list[str] = []
            for item_name in _split_multi(what_in):
                prefix = "prd" if input_type == NodeType.PRODUCT else "mat"
                item_id = f"{prefix}:{_slugify(item_name)}"
                input_ids.append(item_id)
                _merge_node(
                    nodes,
                    GraphNode(
                        id=item_id,
                        label=item_name,
                        node_type=input_type,
                        properties={"data_layer": "master"},
                        provenance=stub_prov,
                        is_stub=True,
                    ),
                )
                _add_edge(
                    edges,
                    item_id,
                    event_id,
                    EdgeType.FED_INTO,
                    prov,
                    properties={"quantity": quantity, "unit": unit},
                )
                if org_id and activity_type == ActivityType.SOURCING:
                    _add_edge(edges, org_id, item_id, EdgeType.SUPPLIES, prov)

            for item_name in _split_multi(what_out):
                prefix = "prd" if output_type == NodeType.PRODUCT else "mat"
                item_id = f"{prefix}:{_slugify(item_name)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=item_id,
                        label=item_name,
                        node_type=output_type,
                        properties={"data_layer": "master"},
                        provenance=stub_prov,
                        is_stub=True,
                    ),
                )
                if item_id not in input_ids:
                    _add_edge(
                        edges,
                        event_id,
                        item_id,
                        EdgeType.PRODUCES,
                        prov,
                        properties={"quantity": quantity, "unit": unit},
                    )
                if org_id and activity_type in {ActivityType.SOURCING, ActivityType.MANUFACTURING}:
                    _add_edge(edges, org_id, item_id, EdgeType.SUPPLIES, prov)
                if counterparty_id and activity_type == ActivityType.DELIVERY:
                    _add_edge(edges, event_id, counterparty_id, EdgeType.DELIVERED_TO, prov)

            if shipment_id or tracking_code or transport_mode:
                ship_key = shipment_id or tracking_code or f"{row_num}-{activity_name}"
                ship_id = f"shp:{_slugify(ship_key)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=ship_id,
                        label=shipment_id or tracking_code or f"Shipment ({transport_mode})",
                        node_type=NodeType.SHIPMENT,
                        properties={
                            "data_layer": "event",
                            "tracking_code": tracking_code,
                            "transport_mode": transport_mode,
                            "quantity": quantity,
                            "unit": unit,
                            "departure_date": departure_date,
                            "arrival_date": arrival_date,
                        },
                        provenance=prov,
                        is_stub=False,
                    ),
                )
                _add_edge(edges, event_id, ship_id, EdgeType.USES_SHIPMENT, prov)
                if fac_id:
                    _add_edge(edges, fac_id, ship_id, EdgeType.DISPATCHES, prov)
                if dest_fac_id:
                    _add_edge(edges, ship_id, dest_fac_id, EdgeType.DESTINED_FOR, prov)
                if counterparty_id and activity_type in {ActivityType.DISTRIBUTION, ActivityType.DELIVERY}:
                    _add_edge(edges, ship_id, counterparty_id, EdgeType.DELIVERED_TO, prov)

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

    return ParsedGraphBundle(
        dataset_id=resolved_dataset_id,
        source_name=filename,
        nodes=list(nodes.values()),
        edges=list(edges.values()),
        rows_total=len(df),
        rows_accepted=rows_accepted,
        rows_rejected=rows_rejected,
        issues=issues,
    )


def merge_parsed_bundles(
    master_bundle: ParsedGraphBundle | list[ParsedGraphBundle] | None,
    event_bundle: ParsedGraphBundle | list[ParsedGraphBundle] | None,
    dataset_id: str,
) -> ParsedGraphBundle:
    """Merge Master Data and Event Data bundles into one canonical validated bundle."""
    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    issues: list[ValidationIssue] = []
    source_parts: list[str] = []
    rows_total = 0
    rows_accepted = 0
    rows_rejected = 0

    all_bundles: list[ParsedGraphBundle] = []
    for item in (master_bundle, event_bundle):
        if item is None:
            continue
        if isinstance(item, list):
            all_bundles.extend(item)
        else:
            all_bundles.append(item)

    for bundle in all_bundles:
        source_parts.append(bundle.source_name)
        rows_total += bundle.rows_total
        rows_accepted += bundle.rows_accepted
        rows_rejected += bundle.rows_rejected
        issues.extend(bundle.issues)

        for node in bundle.nodes:
            fixed_node = node.model_copy(
                update={
                    "provenance": node.provenance.model_copy(
                        update={"dataset_id": dataset_id}
                    )
                }
            )
            _merge_node(nodes, fixed_node)

        for edge in bundle.edges:
            fixed_edge = edge.model_copy(
                update={
                    "provenance": edge.provenance.model_copy(
                        update={"dataset_id": dataset_id}
                    )
                }
            )
            edges[fixed_edge.id] = fixed_edge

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

    # Link chronological EPCIS events uploaded across separate files when they share items/shipments
    item_event_timeline: dict[str, list[tuple[str, str]]] = {}
    for edge in valid_edges:
        if edge.edge_type == EdgeType.FED_INTO:
            src = nodes.get(edge.source_id)
            tgt = nodes.get(edge.target_id)
            if src and tgt and tgt.node_type == NodeType.ACTIVITY_EVENT and tgt.properties.get("epcis_event_type"):
                ts = str(tgt.properties.get("timestamp") or "")
                item_event_timeline.setdefault(src.id, []).append((ts, tgt.id))
        elif edge.edge_type in {EdgeType.PRODUCES, EdgeType.USES_SHIPMENT}:
            src = nodes.get(edge.source_id)
            tgt = nodes.get(edge.target_id)
            if src and tgt and src.node_type == NodeType.ACTIVITY_EVENT and src.properties.get("epcis_event_type"):
                ts = str(src.properties.get("timestamp") or "")
                item_event_timeline.setdefault(tgt.id, []).append((ts, src.id))

    existing_edge_ids = {e.id for e in valid_edges}
    for item_id, occs in item_event_timeline.items():
        unique_occs = list({(ts, eid) for ts, eid in occs})
        if len(unique_occs) < 2:
            continue
        ordered = sorted(unique_occs, key=lambda p: p[0])
        for prev_p, next_p in zip(ordered, ordered[1:]):
            if prev_p[1] == next_p[1]:
                continue
            eid = f"edge:next_stage:{prev_p[1]}->{next_p[1]}"
            if eid not in existing_edge_ids:
                existing_edge_ids.add(eid)
                valid_edges.append(
                    GraphEdge(
                        id=eid,
                        source_id=prev_p[1],
                        target_id=next_p[1],
                        edge_type=EdgeType.NEXT_STAGE,
                        label=EdgeType.NEXT_STAGE.value,
                        properties={"shared_entity": item_id},
                        provenance=Provenance(
                            dataset_id=_slugify(dataset_id),
                            source="epcis-cross-file-continuity",
                            confidence=ConfidenceLevel.INFERRED,
                            completeness=CompletenessStatus.COMPLETE,
                        ),
                    )
                )

    from app.ingestion.location_compactor import compact_location_nodes

    final_nodes, final_edges = compact_location_nodes(list(nodes.values()), valid_edges)

    return ParsedGraphBundle(
        dataset_id=_slugify(dataset_id),
        source_name=" + ".join(source_parts) if source_parts else "linked-upload",
        nodes=final_nodes,
        edges=final_edges,
        rows_total=rows_total,
        rows_accepted=rows_accepted,
        rows_rejected=rows_rejected,
        issues=issues,
    )
