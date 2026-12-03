"""Official GS1 EPCIS 2.0 JSON / JSON-LD parser & SupplyChainKG graph mapper.

Supports EPCISDocument, EPCISQueryDocument, epcisHeader Master Data vocabularies,
and all 5 canonical EPCIS 2.0 event types:
- ObjectEvent
- AggregationEvent
- TransformationEvent
- TransactionEvent
- AssociationEvent
"""

from __future__ import annotations

import json
import re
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
    _merge_node,
    _slugify,
)


EPCIS_EVENT_TYPES = {
    "ObjectEvent",
    "AggregationEvent",
    "TransformationEvent",
    "TransactionEvent",
    "AssociationEvent",
}

_BIZSTEP_TO_ACTIVITY: dict[str, ActivityType] = {
    "harvesting": ActivityType.SOURCING,
    "collecting": ActivityType.SOURCING,
    "sourcing": ActivityType.SOURCING,
    "extracting": ActivityType.SOURCING,
    "commissioning": ActivityType.MANUFACTURING,
    "creating_class_instance": ActivityType.MANUFACTURING,
    "transforming": ActivityType.MANUFACTURING,
    "assembling": ActivityType.MANUFACTURING,
    "manufacturing": ActivityType.MANUFACTURING,
    "packing": ActivityType.MANUFACTURING,
    "encoding": ActivityType.MANUFACTURING,
    "installing": ActivityType.MANUFACTURING,
    "unpacking": ActivityType.WAREHOUSING,
    "storing": ActivityType.WAREHOUSING,
    "holding": ActivityType.WAREHOUSING,
    "picking": ActivityType.WAREHOUSING,
    "stocking": ActivityType.WAREHOUSING,
    "receiving": ActivityType.WAREHOUSING,
    "accepting": ActivityType.WAREHOUSING,
    "inspecting": ActivityType.WAREHOUSING,
    "staging_outbound": ActivityType.WAREHOUSING,
    "cycle_counting": ActivityType.WAREHOUSING,
    "shipping": ActivityType.TRANSPORTATION,
    "departing": ActivityType.TRANSPORTATION,
    "arriving": ActivityType.TRANSPORTATION,
    "transporting": ActivityType.TRANSPORTATION,
    "loading": ActivityType.TRANSPORTATION,
    "unloading": ActivityType.TRANSPORTATION,
    "consigning": ActivityType.TRANSPORTATION,
    "distributing": ActivityType.DISTRIBUTION,
    "reserving": ActivityType.DISTRIBUTION,
    "issuing": ActivityType.DISTRIBUTION,
    "retail_selling": ActivityType.DELIVERY,
    "dispensing": ActivityType.DELIVERY,
    "delivering": ActivityType.DELIVERY,
}


def is_epcis_payload(payload: Any) -> bool:
    """Return True if parsed JSON matches GS1 EPCIS 2.0 Document or Event structures."""
    if isinstance(payload, dict):
        doc_type = str(payload.get("type") or "").strip()
        if doc_type in {"EPCISDocument", "EPCISQueryDocument", *EPCIS_EVENT_TYPES}:
            return True
        if isinstance(payload.get("epcisBody"), dict):
            return True
    elif isinstance(payload, list) and payload:
        first = payload[0]
        if isinstance(first, dict) and str(first.get("type") or "").strip() in EPCIS_EVENT_TYPES:
            return True
    return False


def _extract_token(uri_or_token: str | None) -> str | None:
    text = _clean_str(uri_or_token)
    if not text:
        return None
    # Handles cbv tokens ('shipping'), urn:epcglobal:cbv:bizstep:shipping, and gs1.org/cbv/BizStep-shipping
    if ":" in text or "/" in text:
        tail = re.split(r"[:/#]", text.rstrip("/"))[-1]
        if "-" in tail and tail.lower().startswith(("bizstep-", "disp-", "sdt-", "btt-")):
            tail = tail.split("-", 1)[1]
        return tail.strip()
    return text


def _operational_event_label(biz_step_token: str | None, evt_kind: str, action: str | None) -> str:
    """Produce a clear operational title for ActivityEvent while preserving raw EPCIS metadata in properties."""
    step = (biz_step_token or "").lower().replace("-", "_")
    act = (action or "").upper()
    mapping = {
        "harvesting": "Harvest / Source Material",
        "collecting": "Collect Raw Material",
        "sourcing": "Source Material",
        "extracting": "Extract Raw Input",
        "commissioning": "Manufacture & Commission" if evt_kind == "TransformationEvent" else "Commission Unit",
        "creating_class_instance": "Create Production Batch",
        "transforming": "Transform & Formulate",
        "assembling": "Attach Component / Assemble",
        "manufacturing": "Manufacture Product",
        "packing": "Pack & Palletize",
        "unpacking": "Unpack Cargo",
        "disassembling": "Disassemble / Detach",
        "storing": "Store in Warehouse",
        "holding": "Hold Inventory",
        "picking": "Pick Order Items",
        "stocking": "Stock Inventory",
        "receiving": "Inbound Facility Receipt",
        "accepting": "Accept Consignment",
        "inspecting": "Quality Inspection",
        "staging_outbound": "Stage Outbound Freight",
        "cycle_counting": "Inventory Audit",
        "shipping": "Outbound Dispatch",
        "departing": "Carrier Departure",
        "arriving": "Carrier Arrival",
        "transporting": "In-Transit Movement",
        "loading": "Load Freight",
        "unloading": "Unload Freight",
        "consigning": "Consign Freight",
        "distributing": "Regional Distribution",
        "reserving": "Allocate Stock",
        "issuing": "Issue Stock",
        "retail_selling": "Retail Handover",
        "dispensing": "Dispense / Deliver",
        "delivering": "Customer Delivery",
    }
    if step in mapping:
        if evt_kind in {"AggregationEvent", "AssociationEvent"} and act == "DELETE" and step not in {"unpacking", "disassembling"}:
            return f"Unpack / Remove ({step.replace('_', ' ').title()})"
        return mapping[step]
    fallback = (biz_step_token or evt_kind).replace("_", " ").title()
    return fallback


def _map_bizstep_to_activity(raw_bizstep: str | None, event_type: str) -> ActivityType:
    token = (_extract_token(raw_bizstep) or "").lower().replace("-", "_")
    if token in _BIZSTEP_TO_ACTIVITY:
        return _BIZSTEP_TO_ACTIVITY[token]
    if event_type in {"TransformationEvent", "AssociationEvent"}:
        return ActivityType.MANUFACTURING
    if event_type == "AggregationEvent":
        return ActivityType.WAREHOUSING
    if event_type == "TransactionEvent":
        return ActivityType.DISTRIBUTION
    return ActivityType.WAREHOUSING


def _short_epc_label(identifier: str) -> str:
    """Turn long GS1 URNs/Digital Link URIs into readable compact labels while keeping IDs intact."""
    text = identifier.strip()
    if text.startswith("urn:epc:"):
        # e.g. urn:epc:id:sgtin:0614141.107346.2018 -> SGTIN 0614141.107346.2018
        parts = text.split(":", 4)
        if len(parts) == 5:
            return f"{parts[3].upper()} {parts[4]}"
    if text.startswith("http://") or text.startswith("https://"):
        tail = "/".join(text.rstrip("/").split("/")[-2:])
        return tail or text
    return text


def _classify_epc_node_type(identifier: str, *, default_item_type: NodeType = NodeType.PRODUCT) -> NodeType:
    low = identifier.lower()
    if ":sscc:" in low or "/00/" in low or ":gsin:" in low or ":ginc:" in low:
        return NodeType.SHIPMENT
    if ":sgln:" in low or "/414/" in low:
        return NodeType.FACILITY
    if ":pgln:" in low or "/417/" in low:
        return NodeType.ORGANIZATION
    if ":sgtin:" in low or "/01/" in low or ":grai:" in low or "/8003/" in low:
        return NodeType.PRODUCT
    if ":lgtin:" in low or "/10/" in low or ":giai:" in low or "/8004/" in low:
        return NodeType.MATERIAL
    return default_item_type


def _parse_master_vocabulary(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Extract EPCISHeader epcisMasterData vocabularies (name, coords, type, city, country)."""
    vocab_map: dict[str, dict[str, Any]] = {}
    header = doc.get("epcisHeader")
    if not isinstance(header, dict):
        return vocab_map
    master = header.get("epcisMasterData")
    if not isinstance(master, dict):
        return vocab_map
    vocab_list = master.get("vocabularyList")
    if not isinstance(vocab_list, list):
        return vocab_map

    for vocab in vocab_list:
        if not isinstance(vocab, dict):
            continue
        v_type = str(vocab.get("type") or "")
        for elem in vocab.get("vocabularyElementList") or []:
            if not isinstance(elem, dict):
                continue
            eid = _clean_str(elem.get("id"))
            if not eid:
                continue
            attrs: dict[str, Any] = {"vocab_type": _extract_token(v_type) or v_type}
            for attr in elem.get("attributes") or []:
                if not isinstance(attr, dict):
                    continue
                ak = _extract_token(_clean_str(attr.get("id")))
                av = attr.get("attribute")
                if ak and av is not None:
                    attrs[ak] = av
            vocab_map[eid] = attrs
    return vocab_map


def _vocab_coords(attrs: dict[str, Any] | None) -> Coordinates | None:
    if not attrs:
        return None
    lat_raw = attrs.get("latitude") or attrs.get("geo_lat")
    lon_raw = attrs.get("longitude") or attrs.get("geo_lon")
    try:
        lat = _clean_float(lat_raw, "latitude")
        lon = _clean_float(lon_raw, "longitude")
        if lat is not None and lon is not None and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            return Coordinates(latitude=lat, longitude=lon)
    except ValueError:
        return None
    return None


def _summarize_sensors(sensor_list: Any) -> dict[str, Any]:
    if not isinstance(sensor_list, list) or not sensor_list:
        return {}
    readings: list[str] = []
    devices: list[str] = []
    for elem in sensor_list:
        if not isinstance(elem, dict):
            continue
        meta = elem.get("sensorMetadata") or {}
        if isinstance(meta, dict) and meta.get("deviceID"):
            devices.append(str(meta["deviceID"]))
        for rep in elem.get("sensorReport") or []:
            if not isinstance(rep, dict):
                continue
            rtype = rep.get("type") or "Sensor"
            val = rep.get("value") if rep.get("value") is not None else rep.get("meanValue")
            uom = rep.get("uom") or ""
            if val is not None:
                readings.append(f"{rtype}: {val} {uom}".strip())
    out: dict[str, Any] = {}
    if readings:
        out["sensor_readings"] = "; ".join(readings[:6])
    if devices:
        out["sensor_devices"] = "; ".join(dict.fromkeys(devices))
    return out


def _flatten_ilmd(ilmd: Any) -> dict[str, Any]:
    if not isinstance(ilmd, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in ilmd.items():
        if isinstance(v, (str, int, float, bool)):
            short_k = k.split(":", 1)[-1]
            out[short_k] = v
    return out


def parse_epcis_json(
    payload: Any,
    filename: str,
    dataset_id: str | None = None,
    *,
    max_events: int | None = None,
    compact_locations: bool = True,
) -> ParsedGraphBundle:
    """Parse an official GS1 EPCIS 2.0 JSON/JSON-LD Document into canonical SupplyChainKG nodes & edges."""
    resolved_dataset_id = _slugify(dataset_id or Path(filename).stem or "epcis-dataset")

    events_raw: list[dict[str, Any]] = []
    vocab_map: dict[str, dict[str, Any]] = {}
    doc_sender: str | None = None
    doc_receiver: str | None = None

    if isinstance(payload, dict):
        vocab_map = _parse_master_vocabulary(payload)
        doc_sender = _clean_str(payload.get("sender"))
        doc_receiver = _clean_str(payload.get("receiver"))
        body = payload.get("epcisBody")
        if isinstance(body, dict):
            if isinstance(body.get("eventList"), list):
                events_raw = [e for e in body["eventList"] if isinstance(e, dict)]
            elif isinstance(body.get("queryResults"), dict):
                rb = (body["queryResults"] or {}).get("resultsBody") or {}
                if isinstance(rb.get("eventList"), list):
                    events_raw = [e for e in rb["eventList"] if isinstance(e, dict)]
        elif str(payload.get("type") or "") in EPCIS_EVENT_TYPES:
            events_raw = [payload]
    elif isinstance(payload, list):
        events_raw = [e for e in payload if isinstance(e, dict)]

    total_events = len(events_raw)
    issues: list[ValidationIssue] = []
    if max_events is not None and total_events > max_events:
        events_raw = events_raw[:max_events]
        issues.append(
            ValidationIssue(
                row_number=0,
                severity=ValidationSeverity.WARNING,
                message=f"Loaded first {max_events} of {total_events} EPCIS events from '{filename}'.",
            )
        )

    if not events_raw:
        issues.append(
            ValidationIssue(
                row_number=0,
                severity=ValidationSeverity.ERROR,
                message=f"No EPCIS events found inside '{filename}'.",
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

    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}
    rows_accepted = 0
    rows_rejected = 0

    # Track ordered event occurrences per item/EPC for chronological NEXT_STAGE continuity
    epc_timeline: dict[str, list[tuple[str, str]]] = {}
    raw_event_id_map: dict[str, str] = {}
    corrective_links: list[tuple[str, str, Provenance]] = []

    def _ensure_org(org_ref: str, prov: Provenance, role: str | None = None) -> str:
        attrs = vocab_map.get(org_ref, {})
        label = _clean_str(attrs.get("name")) or _short_epc_label(org_ref)
        nid = f"org:{_slugify(org_ref)}"
        coords = _vocab_coords(attrs)
        _merge_node(
            nodes,
            GraphNode(
                id=nid,
                label=label,
                node_type=NodeType.ORGANIZATION,
                coordinates=coords,
                properties={
                    "epc_uri": org_ref,
                    "role": role or attrs.get("role"),
                    "country": attrs.get("countryCode") or attrs.get("country"),
                    "city": attrs.get("city"),
                },
                provenance=prov.model_copy(
                    update={
                        "confidence": ConfidenceLevel.VERIFIED if attrs else prov.confidence,
                        "completeness": CompletenessStatus.COMPLETE if coords else CompletenessStatus.PARTIAL,
                    }
                ),
            ),
        )
        return nid

    def _ensure_facility(fac_ref: str, prov: Provenance, fac_type: str | None = None) -> str:
        attrs = vocab_map.get(fac_ref, {})
        label = _clean_str(attrs.get("name")) or _short_epc_label(fac_ref)
        nid = f"fac:{_slugify(fac_ref)}"
        coords = _vocab_coords(attrs)
        fac_comp = CompletenessStatus.COMPLETE if coords else CompletenessStatus.MISSING_LOCATION
        _merge_node(
            nodes,
            GraphNode(
                id=nid,
                label=label,
                node_type=NodeType.FACILITY,
                coordinates=coords,
                properties={
                    "epc_uri": fac_ref,
                    "facility_type": attrs.get("siteType") or fac_type or "EPCIS Site",
                    "city": attrs.get("city"),
                    "country": attrs.get("countryCode") or attrs.get("country"),
                    "latitude": coords.latitude if coords else None,
                    "longitude": coords.longitude if coords else None,
                },
                provenance=prov.model_copy(
                    update={
                        "confidence": ConfidenceLevel.VERIFIED if attrs else prov.confidence,
                        "completeness": fac_comp,
                    }
                ),
            ),
        )
        return nid

    def _ensure_item(
        item_ref: str,
        prov: Provenance,
        *,
        default_type: NodeType,
        qty: float | None = None,
        uom: str | None = None,
        ilmd_props: dict[str, Any] | None = None,
    ) -> tuple[str, NodeType]:
        attrs = vocab_map.get(item_ref, {})
        vocab_kind = str(attrs.get("itemType") or "").strip().lower()
        if vocab_kind == "material":
            node_type = NodeType.MATERIAL
        elif vocab_kind == "product":
            node_type = NodeType.PRODUCT
        else:
            node_type = _classify_epc_node_type(item_ref, default_item_type=default_type)

        prefix = "shp" if node_type == NodeType.SHIPMENT else "prd" if node_type == NodeType.PRODUCT else "mat"
        nid = f"{prefix}:{_slugify(item_ref)}"
        label = _clean_str(attrs.get("name")) or _clean_str(attrs.get("description")) or _short_epc_label(item_ref)
        props: dict[str, Any] = {
            "epc_uri": item_ref,
            "category": attrs.get("category"),
            "brand": attrs.get("brand"),
            "sku": attrs.get("gtin") or attrs.get("sku"),
            "uom": uom,
            "quantity": qty,
        }
        if ilmd_props:
            props.update(ilmd_props)
        _merge_node(
            nodes,
            GraphNode(
                id=nid,
                label=label,
                node_type=node_type,
                properties=props,
                provenance=prov,
            ),
        )
        return nid, node_type

    for idx, evt in enumerate(events_raw, start=1):
        try:
            evt_kind = str(evt.get("type") or "ObjectEvent").strip()
            if evt_kind not in EPCIS_EVENT_TYPES:
                raise ValueError(f"Unsupported EPCIS event type '{evt_kind}'.")

            raw_eid = _clean_str(evt.get("eventID")) or _clean_str(evt.get("transformationID"))
            event_time = _clean_str(evt.get("eventTime"))
            biz_step_raw = _clean_str(evt.get("bizStep"))
            biz_step_token = _extract_token(biz_step_raw)
            disposition = _extract_token(_clean_str(evt.get("disposition")))
            action = _clean_str(evt.get("action"))
            activity_type = _map_bizstep_to_activity(biz_step_raw, evt_kind)

            step_display = (biz_step_token or evt_kind).replace("_", " ").title()
            activity_name = _operational_event_label(biz_step_token, evt_kind, action)

            pers_disp = evt.get("persistentDisposition") or {}
            pers_set = [str(x).lower() for x in (pers_disp.get("set") or [])] if isinstance(pers_disp, dict) else []
            confidence = (
                ConfidenceLevel.VERIFIED
                if any("verified" in s for s in pers_set) or bool(evt.get("certificationInfo"))
                else ConfidenceLevel.INFERRED
            )

            # Extract GS1 Where / Who / What
            read_point_id = _clean_str((evt.get("readPoint") or {}).get("id")) if isinstance(evt.get("readPoint"), dict) else None
            biz_loc_id = _clean_str((evt.get("bizLocation") or {}).get("id")) if isinstance(evt.get("bizLocation"), dict) else None
            primary_fac_ref = biz_loc_id or read_point_id

            source_locs: list[str] = []
            source_orgs: list[str] = []
            for s_item in evt.get("sourceList") or []:
                if not isinstance(s_item, dict):
                    continue
                s_type = (_extract_token(_clean_str(s_item.get("type"))) or "").lower()
                s_val = _clean_str(s_item.get("source"))
                if not s_val:
                    continue
                if "location" in s_type:
                    source_locs.append(s_val)
                elif "party" in s_type:
                    source_orgs.append(s_val)

            dest_locs: list[str] = []
            dest_orgs: list[str] = []
            for d_item in evt.get("destinationList") or []:
                if not isinstance(d_item, dict):
                    continue
                d_type = (_extract_token(_clean_str(d_item.get("type"))) or "").lower()
                d_val = _clean_str(d_item.get("destination"))
                if not d_val:
                    continue
                if "location" in d_type:
                    dest_locs.append(d_val)
                elif "party" in d_type:
                    dest_orgs.append(d_val)

            if not source_orgs and doc_sender:
                if _classify_epc_node_type(doc_sender) == NodeType.ORGANIZATION:
                    source_orgs.append(doc_sender)
                elif not source_locs and not primary_fac_ref:
                    source_locs.append(doc_sender)
            if not dest_orgs and doc_receiver:
                if _classify_epc_node_type(doc_receiver) == NodeType.ORGANIZATION:
                    dest_orgs.append(doc_receiver)
                elif not dest_locs:
                    dest_locs.append(doc_receiver)

            primary_fac_ref = primary_fac_ref or (source_locs[0] if source_locs else None)

            missing_dims: list[str] = []
            if not primary_fac_ref:
                missing_dims.append("where")
            if not event_time:
                missing_dims.append("when")
            if not source_orgs:
                missing_dims.append("who")

            completeness = (
                CompletenessStatus.UNKNOWN_UPSTREAM
                if not source_orgs
                else CompletenessStatus.PARTIAL
                if missing_dims
                else CompletenessStatus.COMPLETE
            )
            prov = Provenance(
                dataset_id=resolved_dataset_id,
                source=filename,
                source_row=idx,
                confidence=confidence,
                completeness=completeness,
                notes=_clean_str((evt.get("errorDeclaration") or {}).get("reason")) if isinstance(evt.get("errorDeclaration"), dict) else None,
            )

            event_id = (
                f"evt:{_slugify(raw_eid)}"
                if raw_eid
                else f"evt:{resolved_dataset_id}:{idx}:{_slugify(activity_name)}"
            )
            if raw_eid:
                raw_event_id_map[raw_eid] = event_id

            biz_txns = [
                f"{b.get('type', 'tx')}:{b.get('bizTransaction')}"
                for b in (evt.get("bizTransactionList") or [])
                if isinstance(b, dict) and b.get("bizTransaction")
            ]
            ilmd_props = _flatten_ilmd(evt.get("ilmd"))
            sensor_props = _summarize_sensors(evt.get("sensorElementList"))

            evt_props: dict[str, Any] = {
                "data_layer": "event",
                "epcis_event_type": evt_kind,
                "epcis_event_id": raw_eid,
                "biz_step": biz_step_token,
                "disposition": disposition,
                "action": action,
                "timestamp": event_time,
                "timezone_offset": _clean_str(evt.get("eventTimeZoneOffset")),
                "read_point": read_point_id,
                "biz_location": biz_loc_id,
                "certification_info": _clean_str(evt.get("certificationInfo")),
                "biz_transactions": "; ".join(biz_txns) if biz_txns else None,
                "error_reason": _clean_str((evt.get("errorDeclaration") or {}).get("reason")) if isinstance(evt.get("errorDeclaration"), dict) else None,
                **sensor_props,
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
                ),
            )

            if isinstance(evt.get("errorDeclaration"), dict):
                for corr in evt["errorDeclaration"].get("correctiveEventIDs") or []:
                    corr_s = _clean_str(corr)
                    if corr_s:
                        corrective_links.append((event_id, corr_s, prov))

            # Link WHO Organizations
            org_ids: list[str] = []
            for org_ref in dict.fromkeys(source_orgs):
                oid = _ensure_org(org_ref, prov, role="Performing / Possessing Party")
                org_ids.append(oid)
                _add_edge(edges, event_id, oid, EdgeType.PERFORMED_BY, prov)

            dest_org_ids: list[str] = []
            for d_org in dict.fromkeys(dest_orgs):
                doid = _ensure_org(d_org, prov, role="Destination / Receiving Party")
                dest_org_ids.append(doid)
                if org_ids and d_org not in source_orgs:
                    rel = (
                        EdgeType.DELIVERED_TO
                        if activity_type in {ActivityType.DISTRIBUTION, ActivityType.DELIVERY, ActivityType.TRANSPORTATION}
                        else EdgeType.SUPPLIES
                    )
                    _add_edge(edges, org_ids[0], doid, rel, prov)

            # Link WHERE Facilities
            fac_id: str | None = None
            if primary_fac_ref:
                fac_id = _ensure_facility(primary_fac_ref, prov, fac_type="EPCIS Business Location")
                _add_edge(edges, event_id, fac_id, EdgeType.OCCURRED_AT, prov)

            dest_fac_ids: list[str] = []
            for d_loc in dict.fromkeys(dest_locs):
                if d_loc == primary_fac_ref:
                    continue
                dfac_id = _ensure_facility(d_loc, prov, fac_type="Destination Location")
                dest_fac_ids.append(dfac_id)
                _add_edge(edges, event_id, dfac_id, EdgeType.DESTINED_FOR, prov)

            # Collect WHAT inputs, outputs, and shipments per official EPCIS event semantics
            handled_epcs: list[str] = []

            def _record_qty_entries(entries: Any, *, is_input: bool, default_type: NodeType) -> list[str]:
                created_ids: list[str] = []
                if not isinstance(entries, list):
                    return created_ids
                for q_obj in entries:
                    if not isinstance(q_obj, dict):
                        continue
                    epc_cls = _clean_str(q_obj.get("epcClass"))
                    if not epc_cls:
                        continue
                    qty_val = _clean_float(q_obj.get("quantity"), "quantity")
                    uom_val = _clean_str(q_obj.get("uom"))
                    nid, _ = _ensure_item(
                        epc_cls,
                        prov,
                        default_type=default_type,
                        qty=qty_val,
                        uom=uom_val,
                        ilmd_props=None if is_input else ilmd_props,
                    )
                    created_ids.append(nid)
                    handled_epcs.append(epc_cls)
                    rel = EdgeType.FED_INTO if is_input else EdgeType.PRODUCES
                    _add_edge(
                        edges,
                        nid if is_input else event_id,
                        event_id if is_input else nid,
                        rel,
                        prov,
                        properties={"quantity": qty_val, "unit": uom_val},
                    )
                    if org_ids and (
                        activity_type == ActivityType.SOURCING
                        or (not is_input and activity_type == ActivityType.MANUFACTURING)
                    ):
                        _add_edge(edges, org_ids[0], nid, EdgeType.SUPPLIES, prov)
                return created_ids

            def _record_epcs(epc_list: Any, *, is_input: bool, default_type: NodeType) -> list[str]:
                created_ids: list[str] = []
                if not isinstance(epc_list, list):
                    return created_ids
                for epc in epc_list:
                    epc_s = _clean_str(epc)
                    if not epc_s:
                        continue
                    nid, ntype = _ensure_item(
                        epc_s,
                        prov,
                        default_type=default_type,
                        ilmd_props=None if is_input else ilmd_props,
                    )
                    created_ids.append(nid)
                    handled_epcs.append(epc_s)
                    if ntype == NodeType.SHIPMENT:
                        _add_edge(edges, event_id, nid, EdgeType.USES_SHIPMENT, prov)
                    else:
                        rel = EdgeType.FED_INTO if is_input else EdgeType.PRODUCES
                        _add_edge(
                            edges,
                            nid if is_input else event_id,
                            event_id if is_input else nid,
                            rel,
                            prov,
                        )
                    if ntype != NodeType.SHIPMENT and org_ids and (
                        activity_type == ActivityType.SOURCING
                        or (not is_input and activity_type == ActivityType.MANUFACTURING)
                    ):
                        _add_edge(edges, org_ids[0], nid, EdgeType.SUPPLIES, prov)
                return created_ids

            if evt_kind == "TransformationEvent":
                _record_epcs(evt.get("inputEPCList"), is_input=True, default_type=NodeType.MATERIAL)
                _record_qty_entries(evt.get("inputQuantityList"), is_input=True, default_type=NodeType.MATERIAL)
                _record_epcs(evt.get("outputEPCList"), is_input=False, default_type=NodeType.PRODUCT)
                _record_qty_entries(evt.get("outputQuantityList"), is_input=False, default_type=NodeType.PRODUCT)
            elif evt_kind in {"AggregationEvent", "AssociationEvent"}:
                is_unpack = (action or "").upper() == "DELETE" or biz_step_token in {"unpacking", "disassembling"}
                _record_epcs(evt.get("childEPCs"), is_input=not is_unpack, default_type=NodeType.MATERIAL)
                _record_qty_entries(evt.get("childQuantityList"), is_input=not is_unpack, default_type=NodeType.MATERIAL)
                parent_id = _clean_str(evt.get("parentID"))
                if parent_id:
                    handled_epcs.append(parent_id)
                    pnid, ptype = _ensure_item(
                        parent_id,
                        prov,
                        default_type=NodeType.PRODUCT,
                        ilmd_props=ilmd_props,
                    )
                    if ptype == NodeType.SHIPMENT:
                        _add_edge(edges, event_id, pnid, EdgeType.USES_SHIPMENT, prov)
                        if fac_id:
                            _add_edge(edges, fac_id, pnid, EdgeType.DISPATCHES, prov)
                        for dfac in dest_fac_ids:
                            _add_edge(edges, pnid, dfac, EdgeType.DESTINED_FOR, prov)
                        for dorg in dest_org_ids:
                            _add_edge(edges, pnid, dorg, EdgeType.DELIVERED_TO, prov)
                    else:
                        rel = EdgeType.FED_INTO if is_unpack else EdgeType.PRODUCES
                        _add_edge(
                            edges,
                            pnid if is_unpack else event_id,
                            event_id if is_unpack else pnid,
                            rel,
                            prov,
                        )
            else:
                # ObjectEvent & TransactionEvent
                is_creation = (action or "").upper() == "ADD" and activity_type in {
                    ActivityType.SOURCING,
                    ActivityType.MANUFACTURING,
                }
                _record_epcs(evt.get("epcList"), is_input=not is_creation, default_type=NodeType.PRODUCT)
                _record_qty_entries(evt.get("quantityList"), is_input=not is_creation, default_type=NodeType.MATERIAL)
                parent_id = _clean_str(evt.get("parentID"))
                if parent_id:
                    handled_epcs.append(parent_id)
                    pnid, ptype = _ensure_item(parent_id, prov, default_type=NodeType.SHIPMENT)
                    if ptype == NodeType.SHIPMENT:
                        _add_edge(edges, event_id, pnid, EdgeType.USES_SHIPMENT, prov)
                        if fac_id:
                            _add_edge(edges, fac_id, pnid, EdgeType.DISPATCHES, prov)
                        for dfac in dest_fac_ids:
                            _add_edge(edges, pnid, dfac, EdgeType.DESTINED_FOR, prov)
                        for dorg in dest_org_ids:
                            _add_edge(edges, pnid, dorg, EdgeType.DELIVERED_TO, prov)
                    else:
                        _add_edge(edges, pnid, event_id, EdgeType.FED_INTO, prov)

                # If shipping/transport/delivery event has origin + destination/party without SSCC parentID, synthesize consignment Shipment
                if not parent_id and (dest_fac_ids or dest_org_ids) and activity_type in {
                    ActivityType.TRANSPORTATION,
                    ActivityType.DISTRIBUTION,
                    ActivityType.DELIVERY,
                }:
                    ship_key = biz_txns[0] if biz_txns else (raw_eid or f"{idx}-{step_display}")
                    shp_nid = f"shp:{_slugify(ship_key)}"
                    _merge_node(
                        nodes,
                        GraphNode(
                            id=shp_nid,
                            label=f"Consignment {_short_epc_label(ship_key)}",
                            node_type=NodeType.SHIPMENT,
                            properties={"data_layer": "event", "biz_transactions": "; ".join(biz_txns) if biz_txns else None},
                            provenance=prov,
                        ),
                    )
                    _add_edge(edges, event_id, shp_nid, EdgeType.USES_SHIPMENT, prov)
                    if fac_id:
                        _add_edge(edges, fac_id, shp_nid, EdgeType.DISPATCHES, prov)
                    for dfac in dest_fac_ids:
                        _add_edge(edges, shp_nid, dfac, EdgeType.DESTINED_FOR, prov)
                    for dorg in dest_org_ids:
                        _add_edge(edges, shp_nid, dorg, EdgeType.DELIVERED_TO, prov)

            # Record EPC occurrences for NEXT_STAGE timeline chaining
            sort_key = event_time or f"{idx:06d}"
            for epc_val in dict.fromkeys(handled_epcs):
                epc_timeline.setdefault(epc_val, []).append((sort_key, event_id))

            rows_accepted += 1
        except Exception as exc:
            rows_rejected += 1
            issues.append(
                ValidationIssue(
                    row_number=idx,
                    severity=ValidationSeverity.ERROR,
                    message=str(exc),
                )
            )

    # Chain consecutive EPCIS events touching the same EPC / Lot / SSCC via NEXT_STAGE
    for epc_val, occurrences in epc_timeline.items():
        if len(occurrences) < 2:
            continue
        ordered = sorted(occurrences, key=lambda pair: pair[0])
        for prev_pair, next_pair in zip(ordered, ordered[1:]):
            if prev_pair[1] != next_pair[1]:
                _add_edge(
                    edges,
                    prev_pair[1],
                    next_pair[1],
                    EdgeType.NEXT_STAGE,
                    Provenance(
                        dataset_id=resolved_dataset_id,
                        source=filename,
                        confidence=ConfidenceLevel.INFERRED,
                        completeness=CompletenessStatus.COMPLETE,
                        notes=f"EPCIS continuity on {epc_val}",
                    ),
                )

    # Link errorDeclaration.correctiveEventIDs when corrective event exists in bundle
    for err_evt_id, corr_raw, err_prov in corrective_links:
        corr_evt_id = raw_event_id_map.get(corr_raw) or f"evt:{_slugify(corr_raw)}"
        if corr_evt_id in nodes:
            _add_edge(edges, err_evt_id, corr_evt_id, EdgeType.NEXT_STAGE, err_prov)

    final_nodes = list(nodes.values())
    final_edges = list(edges.values())
    if compact_locations:
        from app.ingestion.location_compactor import compact_location_nodes

        final_nodes, final_edges = compact_location_nodes(final_nodes, final_edges)

    return ParsedGraphBundle(
        dataset_id=resolved_dataset_id,
        source_name=filename,
        nodes=final_nodes,
        edges=final_edges,
        rows_total=total_events,
        rows_accepted=rows_accepted,
        rows_rejected=rows_rejected,
        issues=issues,
    )


def parse_epcis_bytes(
    content: bytes,
    filename: str,
    dataset_id: str | None = None,
    *,
    max_events: int | None = None,
) -> ParsedGraphBundle:
    """Decode raw JSON/JSON-LD bytes and parse as EPCIS 2.0 document."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    payload = json.loads(text)
    return parse_epcis_json(payload, filename, dataset_id, max_events=max_events)
