from __future__ import annotations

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
    _slugify,
)


def try_parse_relational_master(
    df: pd.DataFrame,
    filename: str,
    dataset_id: str,
) -> ParsedGraphBundle | None:
    """
    Detect and parse entity-specific Master Data tables:
    - Supplier Master (supplier_id + supplier_name)
    - Product Master (product_id + product_name)
    - Customer Master (customer_id + customer_name)
    - Facility Master (facility_id + facility_name)
    Returns None if the DataFrame does not match any relational Master signature.
    """
    cols = set(df.columns)
    is_supplier = {"supplier_id", "supplier_name"}.issubset(cols)
    is_product = {"product_id", "product_name"}.issubset(cols)
    is_customer = {"customer_id", "customer_name"}.issubset(cols)
    is_facility = {"facility_id", "facility_name"}.issubset(cols)

    if not (is_supplier or is_product or is_customer or is_facility):
        return None

    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    issues: list[ValidationIssue] = []
    rows_accepted = 0
    rows_rejected = 0

    for row_num, raw in enumerate(df.to_dict(orient="records"), start=2):
        if not any(_clean_str(v) for v in raw.values()):
            continue
        try:
            if is_supplier:
                sup_id = _clean_str(raw.get("supplier_id"))
                sup_name = _clean_str(raw.get("supplier_name"))
                if not sup_id or not sup_name:
                    raise ValueError("supplier_id and supplier_name are required")

                prov = Provenance(
                    dataset_id=dataset_id,
                    source=filename,
                    source_row=row_num,
                    confidence=ConfidenceLevel.VERIFIED,
                    completeness=CompletenessStatus.PARTIAL,
                    notes="Supplier master record (no street/coordinate location provided)",
                )
                preferred = _clean_str(raw.get("preferred_supplier_flag")) == "1"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=f"org:{_slugify(sup_id)}",
                        label=sup_name,
                        node_type=NodeType.ORGANIZATION,
                        properties={
                            "data_layer": "master",
                            "supplier_id": sup_id,
                            "role": "Supplier",
                            "tier": "Preferred Supplier" if preferred else "Supplier",
                            "country": _clean_str(raw.get("country")),
                            "region": _clean_str(raw.get("region")),
                            "on_time_delivery_rate": _clean_float(
                                raw.get("on_time_delivery_rate"), "on_time_delivery_rate"
                            ),
                            "certification_level": _clean_str(raw.get("certification_level")),
                        },
                        provenance=prov,
                        is_stub=False,
                    ),
                )

            elif is_product:
                prod_id = _clean_str(raw.get("product_id"))
                prod_name = _clean_str(raw.get("product_name"))
                if not prod_id or not prod_name:
                    raise ValueError("product_id and product_name are required")

                prov = Provenance(
                    dataset_id=dataset_id,
                    source=filename,
                    source_row=row_num,
                    confidence=ConfidenceLevel.VERIFIED,
                    completeness=CompletenessStatus.COMPLETE,
                )
                _merge_node(
                    nodes,
                    GraphNode(
                        id=f"prd:{_slugify(prod_id)}",
                        label=prod_name,
                        node_type=NodeType.PRODUCT,
                        properties={
                            "data_layer": "master",
                            "product_id": prod_id,
                            "sku": _clean_str(raw.get("sku")),
                            "category": _clean_str(raw.get("category")),
                            "subcategory": _clean_str(raw.get("subcategory")),
                            "unit": _clean_str(raw.get("unit")),
                            "unit_cost": _clean_float(raw.get("unit_cost"), "unit_cost"),
                            "standard_price": _clean_float(
                                raw.get("standard_price"), "standard_price"
                            ),
                            "launch_date": _clean_str(raw.get("launch_date")),
                            "discontinuation_date": _clean_str(raw.get("discontinuation_date")),
                        },
                        provenance=prov,
                        is_stub=False,
                    ),
                )

            elif is_customer:
                cust_id = _clean_str(raw.get("customer_id"))
                cust_name = _clean_str(raw.get("customer_name"))
                if not cust_id or not cust_name:
                    raise ValueError("customer_id and customer_name are required")

                lat = _clean_float(raw.get("latitude"), "latitude")
                lon = _clean_float(raw.get("longitude"), "longitude")
                valid_coords = (
                    lat is not None
                    and lon is not None
                    and -90.0 <= lat <= 90.0
                    and -180.0 <= lon <= 180.0
                )
                coords = Coordinates(latitude=lat, longitude=lon) if valid_coords else None
                city = _clean_str(raw.get("city"))
                country = _clean_str(raw.get("country"))

                prov = Provenance(
                    dataset_id=dataset_id,
                    source=filename,
                    source_row=row_num,
                    confidence=ConfidenceLevel.VERIFIED,
                    completeness=(
                        CompletenessStatus.COMPLETE
                        if coords is not None
                        else CompletenessStatus.MISSING_LOCATION
                    ),
                )
                org_id = f"org:{_slugify(cust_id)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=org_id,
                        label=cust_name,
                        node_type=NodeType.ORGANIZATION,
                        properties={
                            "data_layer": "master",
                            "customer_id": cust_id,
                            "role": "End Client",
                            "industry": _clean_str(raw.get("industry")),
                            "market_segment": _clean_str(raw.get("market_segment")),
                            "city": city,
                            "country": country,
                        },
                        provenance=prov,
                        is_stub=False,
                    ),
                )

                fac_id = f"fac:{_slugify(cust_id)}"
                fac_label = f"{cust_name} ({city})" if city else f"{cust_name} Site"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=fac_id,
                        label=fac_label,
                        node_type=NodeType.FACILITY,
                        coordinates=coords,
                        properties={
                            "data_layer": "master",
                            "facility_type": "Client Location",
                            "city": city,
                            "country": country,
                            "latitude": coords.latitude if coords else None,
                            "longitude": coords.longitude if coords else None,
                        },
                        provenance=prov,
                        is_stub=False,
                    ),
                )
                _add_edge(edges, org_id, fac_id, EdgeType.LOCATED_AT, prov)

            elif is_facility:
                fac_raw_id = _clean_str(raw.get("facility_id"))
                fac_name = _clean_str(raw.get("facility_name"))
                if not fac_raw_id or not fac_name:
                    raise ValueError("facility_id and facility_name are required")

                lat = _clean_float(raw.get("latitude"), "latitude")
                lon = _clean_float(raw.get("longitude"), "longitude")
                coords = (
                    Coordinates(latitude=lat, longitude=lon)
                    if lat is not None and lon is not None
                    else None
                )
                prov = Provenance(
                    dataset_id=dataset_id,
                    source=filename,
                    source_row=row_num,
                    confidence=ConfidenceLevel.VERIFIED,
                    completeness=(
                        CompletenessStatus.COMPLETE
                        if coords is not None
                        else CompletenessStatus.MISSING_LOCATION
                    ),
                )
                _merge_node(
                    nodes,
                    GraphNode(
                        id=f"fac:{_slugify(fac_raw_id)}",
                        label=fac_name,
                        node_type=NodeType.FACILITY,
                        coordinates=coords,
                        properties={
                            "data_layer": "master",
                            "facility_type": _clean_str(raw.get("facility_type")) or "Facility",
                            "city": _clean_str(raw.get("city")),
                            "country": _clean_str(raw.get("country")),
                            "latitude": lat,
                            "longitude": lon,
                        },
                        provenance=prov,
                        is_stub=False,
                    ),
                )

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
        dataset_id=dataset_id,
        source_name=filename,
        nodes=list(nodes.values()),
        edges=list(edges.values()),
        rows_total=len(df),
        rows_accepted=rows_accepted,
        rows_rejected=rows_rejected,
        issues=issues,
    )


def try_parse_relational_events(
    df: pd.DataFrame,
    filename: str,
    dataset_id: str,
    max_rows: int | None = 150,
) -> ParsedGraphBundle | None:
    """
    Detect and parse relational Event / Order logs:
    - Procurement Orders (po_id + supplier_id)
    - Sales Orders (order_id + customer_id + product_id)
    Returns None if the DataFrame does not match a known relational event signature.
    """
    cols = set(df.columns)
    is_po = {"po_id", "supplier_id"}.issubset(cols)
    is_sales = {"order_id", "customer_id", "product_id"}.issubset(cols)

    if not (is_po or is_sales):
        return None

    issues: list[ValidationIssue] = []
    total_rows = len(df)
    if max_rows is not None and total_rows > max_rows:
        df = df.head(max_rows)
        issues.append(
            ValidationIssue(
                row_number=0,
                severity=ValidationSeverity.WARNING,
                message=(
                    f"Loaded first {max_rows} of {total_rows} rows from '{filename}' "
                    "to keep interactive graph visualization responsive."
                ),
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
            if is_po:
                po_id = _clean_str(raw.get("po_id"))
                sup_id = _clean_str(raw.get("supplier_id"))
                mat_id = _clean_str(raw.get("raw_material_id")) or _clean_str(raw.get("product_id"))
                order_date = _clean_str(raw.get("order_date"))
                if not po_id or not sup_id:
                    raise ValueError("po_id and supplier_id are required")

                qty = _clean_float(raw.get("order_quantity"), "order_quantity")
                unit_cost = _clean_float(raw.get("unit_cost"), "unit_cost")
                total_cost = _clean_float(raw.get("total_cost"), "total_cost")
                planned_dt = _clean_str(raw.get("delivery_date_planned"))
                actual_dt = _clean_str(raw.get("delivery_date_actual"))

                prov = Provenance(
                    dataset_id=dataset_id,
                    source=filename,
                    source_row=row_num,
                    confidence=ConfidenceLevel.VERIFIED,
                    completeness=CompletenessStatus.PARTIAL,
                    notes="Procurement order missing origin facility location",
                )
                stub_prov = prov.model_copy(
                    update={
                        "confidence": ConfidenceLevel.INFERRED,
                        "completeness": CompletenessStatus.PARTIAL,
                    }
                )

                evt_id = f"evt:{_slugify(po_id)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=evt_id,
                        label=f"Procurement {po_id}",
                        node_type=NodeType.ACTIVITY_EVENT,
                        activity_type=ActivityType.SOURCING,
                        properties={
                            "data_layer": "event",
                            "po_id": po_id,
                            "activity_type": ActivityType.SOURCING.value,
                            "timestamp": order_date,
                            "status": "Delivered" if actual_dt else "Ordered",
                            "gs1_what": mat_id,
                            "gs1_when": order_date,
                            "gs1_why": ActivityType.SOURCING.value,
                            "total_cost": total_cost,
                        },
                        provenance=prov,
                        is_stub=False,
                    ),
                )

                org_id = f"org:{_slugify(sup_id)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=org_id,
                        label=sup_id,
                        node_type=NodeType.ORGANIZATION,
                        properties={"data_layer": "master", "supplier_id": sup_id, "role": "Supplier"},
                        provenance=stub_prov,
                        is_stub=True,
                    ),
                )
                _add_edge(edges, evt_id, org_id, EdgeType.PERFORMED_BY, prov)

                if mat_id:
                    item_id = f"prd:{_slugify(mat_id)}"
                    _merge_node(
                        nodes,
                        GraphNode(
                            id=item_id,
                            label=mat_id,
                            node_type=NodeType.PRODUCT,
                            properties={"data_layer": "master", "product_id": mat_id},
                            provenance=stub_prov,
                            is_stub=True,
                        ),
                    )
                    _add_edge(
                        edges,
                        evt_id,
                        item_id,
                        EdgeType.PRODUCES,
                        prov,
                        properties={"quantity": qty, "unit_cost": unit_cost},
                    )
                    _add_edge(edges, org_id, item_id, EdgeType.SUPPLIES, prov)

                if planned_dt or actual_dt:
                    shp_id = f"shp:{_slugify(po_id)}"
                    _merge_node(
                        nodes,
                        GraphNode(
                            id=shp_id,
                            label=f"PO Shipment {po_id}",
                            node_type=NodeType.SHIPMENT,
                            properties={
                                "data_layer": "event",
                                "quantity": qty,
                                "departure_date": order_date,
                                "arrival_date": actual_dt or planned_dt,
                            },
                            provenance=prov,
                            is_stub=False,
                        ),
                    )
                    _add_edge(edges, evt_id, shp_id, EdgeType.USES_SHIPMENT, prov)

            elif is_sales:
                order_id = _clean_str(raw.get("order_id"))
                cust_id = _clean_str(raw.get("customer_id"))
                prod_id = _clean_str(raw.get("product_id"))
                order_date = _clean_str(raw.get("order_date"))
                if not order_id or not cust_id or not prod_id:
                    raise ValueError("order_id, customer_id, and product_id are required")

                qty = _clean_float(raw.get("order_quantity"), "order_quantity")
                status = _clean_str(raw.get("order_status")) or "Recorded"
                ship_mode = _clean_str(raw.get("shipping_mode"))
                carrier = _clean_str(raw.get("shipping_carrier"))
                ship_sched = _clean_str(raw.get("shipping_date_scheduled"))
                ship_actual = _clean_str(raw.get("shipping_date_actual"))
                delivery_status = _clean_str(raw.get("delivery_status"))

                prov = Provenance(
                    dataset_id=dataset_id,
                    source=filename,
                    source_row=row_num,
                    confidence=ConfidenceLevel.VERIFIED,
                    completeness=CompletenessStatus.PARTIAL,
                    notes="Sales order event (origin warehouse not specified in order log)",
                )
                stub_prov = prov.model_copy(
                    update={
                        "confidence": ConfidenceLevel.INFERRED,
                        "completeness": CompletenessStatus.PARTIAL,
                    }
                )

                evt_id = f"evt:{_slugify(order_id)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=evt_id,
                        label=f"Order {order_id}",
                        node_type=NodeType.ACTIVITY_EVENT,
                        activity_type=ActivityType.DELIVERY,
                        properties={
                            "data_layer": "event",
                            "order_id": order_id,
                            "activity_type": ActivityType.DELIVERY.value,
                            "timestamp": order_date,
                            "status": status,
                            "delivery_status": delivery_status,
                            "gs1_what": prod_id,
                            "gs1_when": order_date,
                            "gs1_why": ActivityType.DELIVERY.value,
                        },
                        provenance=prov,
                        is_stub=False,
                    ),
                )

                prd_node_id = f"prd:{_slugify(prod_id)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=prd_node_id,
                        label=prod_id,
                        node_type=NodeType.PRODUCT,
                        properties={"data_layer": "master", "product_id": prod_id},
                        provenance=stub_prov,
                        is_stub=True,
                    ),
                )
                _add_edge(
                    edges,
                    prd_node_id,
                    evt_id,
                    EdgeType.FED_INTO,
                    prov,
                    properties={"quantity": qty},
                )

                cust_org_id = f"org:{_slugify(cust_id)}"
                _merge_node(
                    nodes,
                    GraphNode(
                        id=cust_org_id,
                        label=cust_id,
                        node_type=NodeType.ORGANIZATION,
                        properties={"data_layer": "master", "customer_id": cust_id, "role": "End Client"},
                        provenance=stub_prov,
                        is_stub=True,
                    ),
                )
                _add_edge(edges, evt_id, cust_org_id, EdgeType.DELIVERED_TO, prov)

                if carrier:
                    carrier_id = f"org:{_slugify(carrier)}"
                    _merge_node(
                        nodes,
                        GraphNode(
                            id=carrier_id,
                            label=carrier,
                            node_type=NodeType.ORGANIZATION,
                            properties={"data_layer": "master", "role": "Logistics Carrier"},
                            provenance=stub_prov,
                            is_stub=True,
                        ),
                    )
                    _add_edge(edges, evt_id, carrier_id, EdgeType.PERFORMED_BY, prov)

                if ship_mode or carrier or ship_actual or ship_sched:
                    shp_id = f"shp:{_slugify(order_id)}"
                    _merge_node(
                        nodes,
                        GraphNode(
                            id=shp_id,
                            label=f"Shipment {order_id}",
                            node_type=NodeType.SHIPMENT,
                            properties={
                                "data_layer": "event",
                                "transport_mode": ship_mode,
                                "carrier": carrier,
                                "quantity": qty,
                                "departure_date": ship_actual or ship_sched,
                                "delivery_status": delivery_status,
                            },
                            provenance=prov,
                            is_stub=False,
                        ),
                    )
                    _add_edge(edges, evt_id, shp_id, EdgeType.USES_SHIPMENT, prov)
                    _add_edge(edges, shp_id, cust_org_id, EdgeType.DELIVERED_TO, prov)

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
        dataset_id=dataset_id,
        source_name=filename,
        nodes=list(nodes.values()),
        edges=list(edges.values()),
        rows_total=total_rows,
        rows_accepted=rows_accepted,
        rows_rejected=rows_rejected,
        issues=issues,
    )
