"""Schema-First Protocol manager for live Neo4j introspection & prompt grounding."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings
from app.db.neo4j_client import Neo4jClient


ENTITY_LABELS = (
    "Organization",
    "Facility",
    "Material",
    "Product",
    "Shipment",
    "ActivityEvent",
)
LABEL_UNION_EXPR = "|".join(ENTITY_LABELS)


@dataclass
class SchemaContext:
    """Complete Neo4j schema + dataset-level metadata snapshot."""

    database: str
    neo4j_version: str
    cypher_25_supported: bool
    schema_retrieved_at: str
    schema_file_path: str | None
    apoc_available: bool
    node_labels: list[str]
    relationship_types: list[str]
    node_schema: dict[str, Any]
    rel_schema: dict[str, Any]
    indexes: list[dict[str, Any]]
    constraints: list[dict[str, Any]]
    datasets: list[dict[str, Any]]
    activity_types: list[str]
    json_property_keys_by_label: dict[str, list[str]]
    sample_entities_by_dataset: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def to_prompt_text(self, dataset_id: str | None = None) -> str:
        """Render an exact, concise schema reference for Cypher 25 generation."""
        lines: list[str] = [
            f"Database: `{self.database}` | Neo4j Kernel: `{self.neo4j_version}` | "
            f"Cypher 25 supported: `{self.cypher_25_supported}` | "
            f"Schema retrieved at: `{self.schema_retrieved_at}`",
            f"Allowed Node Labels: {', '.join(self.node_labels)}",
            f"Allowed Relationship Types: {', '.join(self.relationship_types)}",
            "",
            "Node Labels, Counts, Outgoing/Incoming Directions, and JSON Metadata Keys:",
        ]

        for label in self.node_labels:
            meta = self.node_schema.get(label, {})
            count = meta.get("count", 0)
            props = sorted((meta.get("properties") or {}).keys())
            json_keys = self.json_property_keys_by_label.get(label, [])
            rels = meta.get("relationships") or {}
            rel_parts: list[str] = []
            for rtype, rinfo in sorted(rels.items()):
                direction = rinfo.get("direction", "out")
                targets = ", ".join(rinfo.get("labels") or [])
                rcount = rinfo.get("count", 0)
                arrow = f"-[:{rtype}]->({targets})" if direction == "out" else f"<-[:{rtype}]-({targets})"
                rel_parts.append(f"{arrow} [{rcount}]")
            lines.append(
                f"- :{label} (count={count})\n"
                f"  Direct properties: {', '.join(props)}\n"
                f"  JSON keys inside properties_json (access via apoc.convert.fromJsonMap(n.properties_json)): "
                f"{', '.join(json_keys) if json_keys else 'none observed'}\n"
                f"  Relationships: {'; '.join(rel_parts) if rel_parts else 'none'}"
            )

        online_idx = [
            f"{i.get('labelsOrTypes')}({','.join(i.get('properties') or [])}) [{i.get('type')}]"
            for i in self.indexes
            if i.get("state") == "ONLINE" and i.get("properties")
        ]
        if online_idx:
            lines.append("")
            lines.append("Online Indexes: " + "; ".join(online_idx))

        if self.activity_types:
            lines.append(f"Observed ActivityEvent.activity_type values: {', '.join(self.activity_types)}")

        lines.append("")
        lines.append("Available Datasets:")
        for ds in self.datasets:
            lines.append(
                f"- dataset_id='{ds.get('dataset_id')}' (nodes={ds.get('node_count')}, "
                f"labels={ds.get('labels')})"
            )

        scope_samples = self.sample_entities_by_dataset.get(dataset_id or "__all__", [])
        if scope_samples:
            lines.append("")
            lines.append(
                f"Sample Entities in scope ({dataset_id or 'all datasets'}):"
            )
            for item in scope_samples[:18]:
                lines.append(
                    f"- id='{item.get('id')}' | labels={item.get('labels')} | "
                    f"label='{item.get('label')}' | activity_type={item.get('activity_type')}"
                )

        return "\n".join(lines)


class SchemaService:
    """Inspects, caches, and persists `<db>-schema.json` following Schema-First Protocol."""

    def __init__(self, neo4j_client: Neo4jClient, settings: Settings, cache_ttl_seconds: int = 120) -> None:
        self._neo4j = neo4j_client
        self._settings = settings
        self._ttl = cache_ttl_seconds
        self._lock = threading.Lock()
        self._cached: SchemaContext | None = None
        self._cached_at: float = 0.0
        self._backend_dir = Path(__file__).resolve().parents[2]
        self._project_dir = Path(__file__).resolve().parents[3]

    def invalidate(self) -> None:
        """Clear cached schema when datasets change."""
        with self._lock:
            self._cached = None
            self._cached_at = 0.0

    def _find_schema_file(self) -> Path | None:
        db_name = self._settings.neo4j_database or "neo4j"
        candidates = [
            self._backend_dir / f"{db_name}-schema.json",
            self._project_dir / f"{db_name}-schema.json",
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate
        return None

    def get_schema(self, *, force_refresh: bool = False) -> SchemaContext:
        """Return fresh SchemaContext from live Neo4j (falling back to schema file if DB unreachable)."""
        now = time.monotonic()
        with self._lock:
            if not force_refresh and self._cached is not None and (now - self._cached_at) < self._ttl:
                return self._cached

        try:
            ctx = self._inspect_live_schema()
            self._persist_schema_file(ctx)
        except Exception:
            file_ctx = self._load_from_schema_file()
            if file_ctx is not None:
                ctx = file_ctx
            else:
                raise

        with self._lock:
            self._cached = ctx
            self._cached_at = time.monotonic()
        return ctx

    def _inspect_live_schema(self) -> SchemaContext:
        db_name = self._settings.neo4j_database or "neo4j"
        schema_path = self._backend_dir / f"{db_name}-schema.json"

        def _query(session: Any) -> dict[str, Any]:
            components = [
                dict(r)
                for r in session.run(
                    "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition"
                )
            ]
            kernel_ver = "unknown"
            cypher_25 = False
            for comp in components:
                if comp.get("name") == "Neo4j Kernel":
                    vers = comp.get("versions") or []
                    kernel_ver = str(vers[0]) if vers else "unknown"
                elif comp.get("name") == "Cypher":
                    vers = [str(v) for v in (comp.get("versions") or [])]
                    cypher_25 = "25" in vers

            indexes = [
                dict(r)
                for r in session.run(
                    "SHOW INDEXES YIELD name, type, entityType, labelsOrTypes, properties, state "
                    "RETURN name, type, entityType, labelsOrTypes, properties, state"
                )
            ]
            constraints = [
                dict(r)
                for r in session.run(
                    "SHOW CONSTRAINTS YIELD name, type, entityType, labelsOrTypes, properties "
                    "RETURN name, type, entityType, labelsOrTypes, properties"
                )
            ]
            apoc_procs = list(
                session.run("SHOW PROCEDURES YIELD name WHERE name = 'apoc.meta.schema' RETURN name")
            )
            apoc_available = len(apoc_procs) > 0

            raw_meta: dict[str, Any] = {}
            if apoc_available:
                rows = [dict(r) for r in session.run("CALL apoc.meta.schema() YIELD value RETURN value")]
                if rows:
                    raw_meta = rows[0].get("value") or {}

            labels = [r["label"] for r in session.run("CALL db.labels() YIELD label RETURN label")]
            rel_types = [
                r["relationshipType"]
                for r in session.run("CALL db.relationshipTypes() YIELD relationshipType RETURN relationshipType")
            ]

            prefix = "CYPHER 25 " if cypher_25 else ""
            active_label_union = "|".join(l for l in labels if l.isidentifier()) or LABEL_UNION_EXPR

            datasets = [
                dict(r)
                for r in session.run(
                    f"{prefix}MATCH (n:{active_label_union}) "
                    "UNWIND coalesce(n.dataset_ids, [n.dataset_id]) AS ds "
                    "WITH ds, count(DISTINCT n) AS node_count, collect(DISTINCT n.node_type) AS labels "
                    "WHERE ds IS NOT NULL "
                    "RETURN ds AS dataset_id, node_count, labels "
                    "ORDER BY node_count DESC"
                )
            ]

            activity_rows = list(
                session.run(
                    f"{prefix}MATCH (a:ActivityEvent) "
                    "WHERE a.activity_type IS NOT NULL "
                    "RETURN DISTINCT a.activity_type AS activity_type "
                    "ORDER BY activity_type"
                )
            )
            activity_types = [str(r["activity_type"]) for r in activity_rows]

            json_keys_by_label: dict[str, list[str]] = {}
            for lbl in labels:
                if not lbl.isidentifier():
                    continue
                if apoc_available:
                    k_rows = list(
                        session.run(
                            f"{prefix}MATCH (n:{lbl}) "
                            "WHERE n.properties_json IS NOT NULL AND n.properties_json <> '{}' "
                            "WITH n LIMIT 60 "
                            "UNWIND keys(apoc.convert.fromJsonMap(n.properties_json)) AS k "
                            "RETURN DISTINCT k AS propKey ORDER BY propKey LIMIT 40"
                        )
                    )
                    json_keys_by_label[lbl] = [str(r["propKey"]) for r in k_rows]
                else:
                    json_keys_by_label[lbl] = []

            samples_by_ds: dict[str, list[dict[str, Any]]] = {}
            all_samples = [
                dict(r)
                for r in session.run(
                    f"{prefix}MATCH (n:{active_label_union}) "
                    "RETURN n.id AS id, labels(n) AS labels, n.label AS label, n.activity_type AS activity_type "
                    "LIMIT 20"
                )
            ]
            samples_by_ds["__all__"] = all_samples
            for ds in datasets:
                ds_id = ds.get("dataset_id")
                if not ds_id:
                    continue
                samples_by_ds[ds_id] = [
                    dict(r)
                    for r in session.run(
                        f"{prefix}MATCH (n:{active_label_union}) "
                        "WHERE $dataset_id IN coalesce(n.dataset_ids, [n.dataset_id]) "
                        "RETURN n.id AS id, labels(n) AS labels, n.label AS label, n.activity_type AS activity_type "
                        "LIMIT 20",
                        dataset_id=ds_id,
                    )
                ]

            return {
                "kernel_ver": kernel_ver,
                "cypher_25": cypher_25,
                "indexes": indexes,
                "constraints": constraints,
                "apoc_available": apoc_available,
                "raw_meta": raw_meta,
                "labels": labels,
                "rel_types": rel_types,
                "datasets": datasets,
                "activity_types": activity_types,
                "json_keys_by_label": json_keys_by_label,
                "samples_by_ds": samples_by_ds,
            }

        data = self._neo4j.run_session(_query)
        raw_meta: dict[str, Any] = data["raw_meta"]
        node_schema = {k: v for k, v in raw_meta.items() if isinstance(v, dict) and v.get("type") != "relationship"}
        rel_schema = {k: v for k, v in raw_meta.items() if isinstance(v, dict) and v.get("type") == "relationship"}

        return SchemaContext(
            database=db_name,
            neo4j_version=data["kernel_ver"],
            cypher_25_supported=data["cypher_25"],
            schema_retrieved_at=datetime.now(timezone.utc).isoformat(),
            schema_file_path=str(schema_path),
            apoc_available=data["apoc_available"],
            node_labels=data["labels"],
            relationship_types=data["rel_types"],
            node_schema=node_schema,
            rel_schema=rel_schema,
            indexes=data["indexes"],
            constraints=data["constraints"],
            datasets=data["datasets"],
            activity_types=data["activity_types"],
            json_property_keys_by_label=data["json_keys_by_label"],
            sample_entities_by_dataset=data["samples_by_ds"],
        )

    def _persist_schema_file(self, ctx: SchemaContext) -> None:
        if not ctx.schema_file_path:
            return
        try:
            merged_value: dict[str, Any] = {}
            merged_value.update(ctx.node_schema)
            merged_value.update(ctx.rel_schema)
            payload = {
                "schema_retrieved_at": ctx.schema_retrieved_at,
                "database": ctx.database,
                "neo4j_version": ctx.neo4j_version,
                "cypher_versions": ["5", "25"] if ctx.cypher_25_supported else ["5"],
                "value": merged_value,
            }
            Path(ctx.schema_file_path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _load_from_schema_file(self) -> SchemaContext | None:
        path = self._find_schema_file()
        if path is None:
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        val = raw.get("value") or {}
        node_schema = {k: v for k, v in val.items() if isinstance(v, dict) and v.get("type") != "relationship"}
        rel_schema = {k: v for k, v in val.items() if isinstance(v, dict) and v.get("type") == "relationship"}
        return SchemaContext(
            database=raw.get("database") or self._settings.neo4j_database,
            neo4j_version=raw.get("neo4j_version") or "5.27-aura",
            cypher_25_supported="25" in [str(v) for v in (raw.get("cypher_versions") or ["25"])],
            schema_retrieved_at=raw.get("schema_retrieved_at") or datetime.now(timezone.utc).isoformat(),
            schema_file_path=str(path),
            apoc_available=True,
            node_labels=sorted(node_schema.keys()),
            relationship_types=sorted(rel_schema.keys()),
            node_schema=node_schema,
            rel_schema=rel_schema,
            indexes=[],
            constraints=[],
            datasets=[],
            activity_types=["Sourcing", "Manufacturing", "Warehousing", "Transportation", "Distribution", "Delivery"],
            json_property_keys_by_label={},
            sample_entities_by_dataset={},
        )
