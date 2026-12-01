from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse

from app.db.graph_repository import GraphRepository
from app.domain.models import (
    CanonicalGraphResponse,
    DatasetSummary,
    TraceResponse,
    UploadResponse,
)
from app.ingestion.gs1_parser import (
    EVENT_TEMPLATE_COLUMNS,
    MASTER_TEMPLATE_COLUMNS,
    merge_parsed_bundles,
    parse_event_data_file,
    parse_master_data_file,
)
from app.ingestion.parser import TEMPLATE_COLUMNS, parse_supply_chain_file


router = APIRouter(prefix="/api", tags=["supply-chain-graph"])

SAMPLES_DIR = Path(__file__).resolve().parents[2] / "samples"


def _repo(request: Request) -> GraphRepository:
    return GraphRepository(request.app.state.neo4j)


@router.get("/datasets", response_model=list[DatasetSummary])
def list_datasets(request: Request) -> list[DatasetSummary]:
    return _repo(request).list_datasets()


@router.get("/graph", response_model=CanonicalGraphResponse)
def get_graph(
    request: Request,
    dataset_id: str | None = Query(default=None),
    node_type: list[str] | None = Query(default=None),
    activity_type: list[str] | None = Query(default=None),
    confidence: str | None = Query(default=None),
) -> CanonicalGraphResponse:
    return _repo(request).get_graph(
        dataset_id=dataset_id,
        node_types=node_type,
        activity_types=activity_type,
        confidence=confidence,
    )


@router.post("/upload", response_model=UploadResponse)
async def upload_dataset(
    request: Request,
    file: UploadFile = File(...),
    dataset_id: str | None = Form(default=None),
    replace: bool = Form(default=True),
) -> UploadResponse:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename on uploaded file.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        bundle = parse_supply_chain_file(
            content=content,
            filename=file.filename,
            dataset_id=dataset_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if bundle.rows_accepted == 0:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "No valid supply-chain rows could be ingested.",
                "issues": [issue.model_dump() for issue in bundle.issues],
            },
        )

    repo = _repo(request)
    counts = repo.upsert_bundle(bundle, replace=replace)
    graph = repo.get_graph(dataset_id=bundle.dataset_id)

    return UploadResponse(
        dataset_id=bundle.dataset_id,
        source_name=bundle.source_name,
        rows_total=bundle.rows_total,
        rows_accepted=bundle.rows_accepted,
        rows_rejected=bundle.rows_rejected,
        nodes_upserted=counts["nodes_upserted"],
        edges_upserted=counts["edges_upserted"],
        issues=bundle.issues,
        graph=graph,
    )


@router.post("/upload/linked", response_model=UploadResponse)
async def upload_linked_datasets(
    request: Request,
    master_file: UploadFile | None = File(default=None),
    event_file: UploadFile | None = File(default=None),
    master_files: list[UploadFile] | None = File(default=None),
    event_files: list[UploadFile] | None = File(default=None),
    dataset_id: str | None = Form(default=None),
    replace: bool = Form(default=True),
    max_event_rows: int = Form(default=150, ge=10, le=5000),
) -> UploadResponse:
    """Ingest linked Master Data and/or GS1 Event Data (single or multi-table CSV/Excel)."""
    all_masters = [f for f in ([master_file] + (master_files or [])) if f and f.filename]
    all_events = [f for f in ([event_file] + (event_files or [])) if f and f.filename]

    if not all_masters and not all_events:
        raise HTTPException(
            status_code=400,
            detail="Provide at least one file: master_file(s) and/or event_file(s).",
        )

    first_name = (
        all_events[0].filename if all_events else all_masters[0].filename
    ) or "linked-dataset"
    resolved_ds = (
        dataset_id.strip()
        if dataset_id and dataset_id.strip()
        else Path(first_name).stem
    )

    master_bundles = []
    event_bundles = []

    try:
        for mf in all_masters:
            m_bytes = await mf.read()
            if not m_bytes:
                raise HTTPException(status_code=400, detail=f"Master file '{mf.filename}' is empty.")
            master_bundles.append(
                parse_master_data_file(
                    content=m_bytes,
                    filename=mf.filename or "master.csv",
                    dataset_id=resolved_ds,
                )
            )

        for ef in all_events:
            e_bytes = await ef.read()
            if not e_bytes:
                raise HTTPException(status_code=400, detail=f"Event file '{ef.filename}' is empty.")
            event_bundles.append(
                parse_event_data_file(
                    content=e_bytes,
                    filename=ef.filename or "events.csv",
                    dataset_id=resolved_ds,
                    max_rows=max_event_rows,
                )
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    combined = merge_parsed_bundles(master_bundles, event_bundles, resolved_ds)
    if combined.rows_accepted == 0:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "No valid Master or Event rows could be ingested.",
                "issues": [issue.model_dump() for issue in combined.issues],
            },
        )

    repo = _repo(request)
    counts = repo.upsert_bundle(combined, replace=replace)
    graph = repo.get_graph(dataset_id=combined.dataset_id)

    return UploadResponse(
        dataset_id=combined.dataset_id,
        source_name=combined.source_name,
        rows_total=combined.rows_total,
        rows_accepted=combined.rows_accepted,
        rows_rejected=combined.rows_rejected,
        nodes_upserted=counts["nodes_upserted"],
        edges_upserted=counts["edges_upserted"],
        issues=combined.issues,
        graph=graph,
    )


@router.get("/trace/{node_id}", response_model=TraceResponse)
def trace_node(
    request: Request,
    node_id: str,
    direction: str = Query(default="both", pattern="^(upstream|downstream|both)$"),
    max_depth: int = Query(default=8, ge=1, le=12),
    dataset_id: str | None = Query(default=None),
) -> TraceResponse:
    try:
        return _repo(request).trace_node(
            node_id=node_id,
            direction=direction,
            max_depth=max_depth,
            dataset_id=dataset_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/datasets/{dataset_id}")
def delete_dataset(request: Request, dataset_id: str) -> dict[str, object]:
    result = _repo(request).delete_dataset(dataset_id)
    return {"dataset_id": dataset_id, **result}


@router.post("/datasets/seed-sample", response_model=UploadResponse)
def seed_sample_dataset(
    request: Request,
    sample_name: str = Query(default="laptop_supply_chain.csv"),
) -> UploadResponse:
    repo = _repo(request)

    if sample_name == "laptop_gs1_linked":
        master_path = SAMPLES_DIR / "laptop_master_data.csv"
        event_path = SAMPLES_DIR / "laptop_event_data.csv"
        if not master_path.is_file() or not event_path.is_file():
            raise HTTPException(status_code=404, detail="Linked GS1 sample files not found.")

        master_bundle = parse_master_data_file(
            master_path.read_bytes(), master_path.name, dataset_id="laptop-gs1-traceability"
        )
        event_bundle = parse_event_data_file(
            event_path.read_bytes(), event_path.name, dataset_id="laptop-gs1-traceability"
        )
        bundle = merge_parsed_bundles(master_bundle, event_bundle, "laptop-gs1-traceability")
        counts = repo.upsert_bundle(bundle, replace=True)
        graph = repo.get_graph(dataset_id=bundle.dataset_id)
        return UploadResponse(
            dataset_id=bundle.dataset_id,
            source_name=bundle.source_name,
            rows_total=bundle.rows_total,
            rows_accepted=bundle.rows_accepted,
            rows_rejected=bundle.rows_rejected,
            nodes_upserted=counts["nodes_upserted"],
            edges_upserted=counts["edges_upserted"],
            issues=bundle.issues,
            graph=graph,
        )

    sample_path = (SAMPLES_DIR / sample_name).resolve()
    if not sample_path.is_file() or sample_path.parent != SAMPLES_DIR.resolve():
        raise HTTPException(status_code=404, detail=f"Sample '{sample_name}' not found.")

    bundle = parse_supply_chain_file(
        content=sample_path.read_bytes(),
        filename=sample_path.name,
        dataset_id=sample_path.stem,
    )
    counts = repo.upsert_bundle(bundle, replace=True)
    graph = repo.get_graph(dataset_id=bundle.dataset_id)
    return UploadResponse(
        dataset_id=bundle.dataset_id,
        source_name=bundle.source_name,
        rows_total=bundle.rows_total,
        rows_accepted=bundle.rows_accepted,
        rows_rejected=bundle.rows_rejected,
        nodes_upserted=counts["nodes_upserted"],
        edges_upserted=counts["edges_upserted"],
        issues=bundle.issues,
        graph=graph,
    )


@router.get("/template")
def download_csv_template(
    kind: str = Query(default="combined", pattern="^(combined|master|event)$"),
) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf)

    if kind == "master":
        writer.writerow(MASTER_TEMPLATE_COLUMNS)
        writer.writerow(
            [
                "Facility",
                "",
                "BOE Hefei Gen-10.5 Fab",
                "Factory",
                "Tier 1",
                "",
                "",
                "",
                "Hefei",
                "China",
                "31.8206",
                "117.2272",
                "BOE Technology Group",
                "master_registry_2026.csv",
                "verified",
                "complete",
                "Registered Tier-1 display fab",
            ]
        )
        filename = "master_data_template.csv"
    elif kind == "event":
        writer.writerow(EVENT_TEMPLATE_COLUMNS)
        writer.writerow(
            [
                "evt-01",
                "",
                "Sourcing",
                "Fabricate 14-inch IPS Display Panels",
                "2026-01-09T08:30:00Z",
                "Completed",
                "BOE Technology Group",
                "LCFC (Lenovo Hefei)",
                "BOE Hefei Gen-10.5 Fab",
                "",
                "Optical Glass Substrate",
                "Material",
                "14-inch IPS LCD Panel",
                "Material",
                "",
                "",
                "",
                "5000",
                "units",
                "",
                "",
                "epcis_events_2026.csv",
                "verified",
                "GS1 sourcing event",
            ]
        )
        filename = "event_data_template.csv"
    else:
        writer.writerow(TEMPLATE_COLUMNS)
        writer.writerow(
            [
                "evt-01",
                "",
                "Sourcing",
                "Source Display Panel",
                "2026-01-10T08:00:00Z",
                "Completed",
                "BOE Technology",
                "Tier-1 Supplier",
                "Tier 1",
                "China",
                "Lenovo Manufacturing",
                "OEM",
                "BOE Hefei Fab",
                "Factory",
                "Hefei",
                "China",
                "31.8206",
                "117.2272",
                "",
                "",
                "",
                "",
                "",
                "",
                "Glass Substrate",
                "Material",
                "Raw Material",
                "14-inch IPS Display Panel",
                "Material",
                "Display",
                "",
                "",
                "",
                "",
                "",
                "5000",
                "units",
                "",
                "",
                "supplier_disclosure_2026.csv",
                "verified",
                "complete",
                "Verified supplier disclosure",
            ]
        )
        filename = "supply_chain_template.csv"

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
