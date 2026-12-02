"""Core SupplyChainKG conversational chatbot orchestrator grounded in Neo4j Cypher 25."""

from __future__ import annotations

import json
import re
from typing import Any

from app.config import Settings
from app.db.neo4j_client import Neo4jClient

from .cypher_guard import CypherGuard, CypherValidationError
from .llm_client import MultiProviderLLMClient, ResolvedLLMConfig, detect_available_providers, resolve_llm_config
from .models import (
    ChatRequest,
    ChatResponse,
    ChatStatusResponse,
    CypherExecutionTrace,
    EntityCitation,
)
from .planner_fallback import SchemaGroundedCypherPlanner
from .schema_service import LABEL_UNION_EXPR, SchemaContext, SchemaService


def _extract_json_block(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*\n(.*?)```", cleaned, re.IGNORECASE | re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(cleaned[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


class SupplyChainChatService:
    """Natural-language graph QA service adhering strictly to neo4j-cypher-skill."""

    def __init__(self, neo4j_client: Neo4jClient, settings: Settings) -> None:
        self._neo4j = neo4j_client
        self._settings = settings
        self._schema_service = SchemaService(neo4j_client, settings)
        self._llm = MultiProviderLLMClient()

    def invalidate_schema(self) -> None:
        """Invalidate cached Neo4j schema after data ingestion/deletion."""
        self._schema_service.invalidate()

    def get_status(self) -> ChatStatusResponse:
        """Return live Neo4j connectivity, schema metadata, and available LLM providers."""
        llm_cfg = resolve_llm_config()
        try:
            schema = self._schema_service.get_schema()
            return ChatStatusResponse(
                neo4j_connected=True,
                neo4j_version=schema.neo4j_version,
                cypher_25_enabled=schema.cypher_25_supported,
                schema_retrieved_at=schema.schema_retrieved_at,
                schema_file=schema.schema_file_path,
                node_labels=schema.node_labels,
                relationship_types=schema.relationship_types,
                datasets=schema.datasets,
                configured_provider=llm_cfg.provider if llm_cfg else "schema_planner",
                configured_model=llm_cfg.model if llm_cfg else "cypher-25-planner",
                available_providers=detect_available_providers(),
            )
        except Exception:
            return ChatStatusResponse(
                neo4j_connected=False,
                configured_provider=llm_cfg.provider if llm_cfg else "schema_planner",
                configured_model=llm_cfg.model if llm_cfg else "cypher-25-planner",
                available_providers=detect_available_providers(),
            )

    def ask(self, req: ChatRequest) -> ChatResponse:
        """Understand question, generate & EXPLAIN-validate Cypher 25, execute, and synthesize grounded reply."""
        schema = self._schema_service.get_schema()
        guard = CypherGuard(self._neo4j, cypher_25_supported=schema.cypher_25_supported)
        llm_cfg = resolve_llm_config(req.llm_config)

        if llm_cfg is not None:
            try:
                return self._ask_with_llm(req=req, schema=schema, guard=guard, llm_cfg=llm_cfg)
            except Exception as exc:
                # Fall back gracefully to schema-grounded deterministic Cypher planner
                planner = SchemaGroundedCypherPlanner(guard)
                answer, traces, raw_entities, followups = planner.answer_question(
                    question=req.question,
                    schema=schema,
                    dataset_id=req.dataset_id,
                    selected_node_id=req.selected_node_id,
                )
                citations = self._resolve_citations(schema, req.dataset_id, raw_entities, traces)
                return ChatResponse(
                    answer=answer,
                    dataset_id=req.dataset_id,
                    mode="schema_planner",
                    provider="schema_planner",
                    model="cypher-25-planner",
                    fallback_reason=f"LLM `{llm_cfg.provider}` unavailable ({exc}); used schema-grounded Cypher 25 planner.",
                    citations=citations,
                    highlight_node_ids=[c.id for c in citations],
                    cypher_queries=traces,
                    suggested_followups=followups,
                    schema_version=f"Neo4j {schema.neo4j_version} ({schema.schema_retrieved_at})",
                )

        planner = SchemaGroundedCypherPlanner(guard)
        answer, traces, raw_entities, followups = planner.answer_question(
            question=req.question,
            schema=schema,
            dataset_id=req.dataset_id,
            selected_node_id=req.selected_node_id,
        )
        citations = self._resolve_citations(schema, req.dataset_id, raw_entities, traces)
        return ChatResponse(
            answer=answer,
            dataset_id=req.dataset_id,
            mode="schema_planner",
            provider="schema_planner",
            model="cypher-25-planner",
            citations=citations,
            highlight_node_ids=[c.id for c in citations],
            cypher_queries=traces,
            suggested_followups=followups,
            schema_version=f"Neo4j {schema.neo4j_version} ({schema.schema_retrieved_at})",
        )

    def _ask_with_llm(
        self,
        *,
        req: ChatRequest,
        schema: SchemaContext,
        guard: CypherGuard,
        llm_cfg: ResolvedLLMConfig,
    ) -> ChatResponse:
        schema_prompt = schema.to_prompt_text(dataset_id=req.dataset_id)
        cypher_prefix = "CYPHER 25" if schema.cypher_25_supported else "(omit CYPHER 25 prefix)"
        scope_note = (
            f"Active dataset scope: `$dataset_id = '{req.dataset_id}'`. Every node pattern MUST filter "
            "`$dataset_id IN coalesce(var.dataset_ids, [var.dataset_id])`."
            if req.dataset_id
            else "Active dataset scope: ALL datasets (`$dataset_id` not restricted)."
        )
        selected_note = (
            f"Currently selected node in UI: `id = '{req.selected_node_id}'`."
            if req.selected_node_id
            else "No node is currently selected in the UI."
        )

        cypher_system_prompt = (
            "You are the Neo4j Cypher 25 query planner for SupplyChainKG.\n"
            "You MUST strictly obey every neo4j-cypher-skill constraint:\n"
            f"1. Start every top-level query with `{cypher_prefix}` (never repeat after UNION or inside subqueries).\n"
            "2. READ-ONLY ONLY: Never generate CREATE, MERGE, SET, DELETE, DETACH, REMOVE, DROP, ALTER, INSERT, FOREACH, or write procedures.\n"
            "3. Never use label-free `MATCH (n)` unless `n` is already bound. Always use schema labels from the list below.\n"
            "4. Use `$parameters` for all values (`$dataset_id`, `$term`, `$node_id`, etc.) — never hardcode user literals inside Cypher.\n"
            "5. Project named fields (`n.id AS id, n.label AS label, n.node_type AS node_type, ...`), NEVER `RETURN *` or raw full nodes.\n"
            "6. Always include entity `id`, `label`, and `node_type` in projections whenever returning entities so the UI can highlight them.\n"
            "7. Use directed relationships matching the exact directions in the schema below.\n"
            "8. Dynamic entity attributes live in `n.properties_json` (JSON string). Read them via `apoc.convert.fromJsonMap(n.properties_json)` or case-insensitive `toLower(n.properties_json) CONTAINS toLower($term)`.\n"
            "9. Avoid traps: `--` comments (use `//`), `id(n)` (use `n.id` or `elementId(n)`), `= null` (`IS NULL`), `ORDER BY ... AS`, `UNWIND ... WHERE` without `WITH`.\n"
            "10. Put `LIMIT 25` on exploratory reads (or `WITH n LIMIT 25` before variable-length traversals).\n\n"
            f"{scope_note}\n{selected_note}\n\n"
            "LIVE NEO4J SCHEMA:\n"
            f"{schema_prompt}\n\n"
            "Respond ONLY with valid JSON matching:\n"
            "{\n"
            '  "queries": [\n'
            '    {"purpose": "short description", "cypher": "CYPHER 25 ...", "parameters": {"dataset_id": "..."}}\n'
            "  ]\n"
            "}\n"
            "Generate 1 to 2 focused queries that retrieve exact facts needed to answer the question."
        )

        history_msgs = [{"role": t.role, "content": t.content} for t in req.history[-6:]]
        plan_raw = self._llm.complete(
            llm_cfg,
            system_prompt=cypher_system_prompt,
            messages=[*history_msgs, {"role": "user", "content": req.question}],
            temperature=0.0,
            max_tokens=1200,
        )
        plan_json = _extract_json_block(plan_raw)
        planned_queries = (plan_json or {}).get("queries") or []
        if not planned_queries:
            raise RuntimeError("LLM planner returned no executable Cypher queries.")

        allowed_labels = set(schema.node_labels)
        traces: list[CypherExecutionTrace] = []
        all_rows: list[dict[str, Any]] = []

        for q_item in planned_queries[:2]:
            if not isinstance(q_item, dict):
                continue
            purpose = str(q_item.get("purpose") or "Graph query")
            raw_cypher = str(q_item.get("cypher") or "")
            params = dict(q_item.get("parameters") or {})
            if req.dataset_id and "dataset_id" not in params and "$dataset_id" in raw_cypher:
                params["dataset_id"] = req.dataset_id
            if req.selected_node_id and "node_id" not in params and "$node_id" in raw_cypher:
                params["node_id"] = req.selected_node_id

            recovered = False
            try:
                validated, rows = guard.execute_read(
                    raw_cypher,
                    params,
                    allowed_labels=allowed_labels,
                    default_limit=25,
                )
                # Failure Recovery if query succeeded syntactically yet returned 0 rows -> try one relaxed recovery pass
                if len(rows) == 0 and not traces:
                    rec_query = self._attempt_llm_recovery(
                        llm_cfg=llm_cfg,
                        schema_prompt=schema_prompt,
                        question=req.question,
                        dataset_id=req.dataset_id,
                        failed_cypher=validated.cypher,
                        failed_params=validated.parameters,
                        diagnostic="Query executed cleanly but returned 0 rows. Relax strict equality/direction filters (e.g. case-insensitive CONTAINS on label/properties_json or broader relationship hops) while keeping schema labels and dataset scope.",
                    )
                    if rec_query:
                        rec_cypher = str(rec_query.get("cypher") or "")
                        rec_params = dict(rec_query.get("parameters") or {})
                        if req.dataset_id and "dataset_id" not in rec_params and "$dataset_id" in rec_cypher:
                            rec_params["dataset_id"] = req.dataset_id
                        validated, rows = guard.execute_read(
                            rec_cypher,
                            rec_params,
                            allowed_labels=allowed_labels,
                            default_limit=25,
                        )
                        recovered = True
                traces.append(
                    CypherExecutionTrace(
                        purpose=purpose,
                        cypher=validated.cypher,
                        parameters=validated.parameters,
                        row_count=len(rows),
                        explain_ok=validated.explain_ok,
                        plan_operators=validated.plan_operators[:10],
                        notifications=validated.notifications,
                        recovered=recovered,
                        sample_rows=rows[:10],
                    )
                )
                all_rows.extend(rows)
            except CypherValidationError as exc:
                # Failure Recovery pass on EXPLAIN / syntax / label error
                rec_query = self._attempt_llm_recovery(
                    llm_cfg=llm_cfg,
                    schema_prompt=schema_prompt,
                    question=req.question,
                    dataset_id=req.dataset_id,
                    failed_cypher=raw_cypher,
                    failed_params=params,
                    diagnostic=str(exc),
                )
                if rec_query:
                    try:
                        rec_cypher = str(rec_query.get("cypher") or "")
                        rec_params = dict(rec_query.get("parameters") or {})
                        if req.dataset_id and "dataset_id" not in rec_params and "$dataset_id" in rec_cypher:
                            rec_params["dataset_id"] = req.dataset_id
                        validated, rows = guard.execute_read(
                            rec_cypher,
                            rec_params,
                            allowed_labels=allowed_labels,
                            default_limit=25,
                        )
                        traces.append(
                            CypherExecutionTrace(
                                purpose=purpose,
                                cypher=validated.cypher,
                                parameters=validated.parameters,
                                row_count=len(rows),
                                explain_ok=validated.explain_ok,
                                plan_operators=validated.plan_operators[:10],
                                notifications=validated.notifications,
                                recovered=True,
                                sample_rows=rows[:10],
                            )
                        )
                        all_rows.extend(rows)
                        continue
                    except CypherValidationError as exc2:
                        traces.append(
                            CypherExecutionTrace(
                                purpose=purpose,
                                cypher=raw_cypher,
                                parameters=params,
                                row_count=0,
                                explain_ok=False,
                                error=str(exc2),
                            )
                        )
                        continue

                traces.append(
                    CypherExecutionTrace(
                        purpose=purpose,
                        cypher=raw_cypher,
                        parameters=params,
                        row_count=0,
                        explain_ok=False,
                        error=str(exc),
                    )
                )

        # If all LLM Cypher attempts failed EXPLAIN/validation, fall back to SchemaGroundedCypherPlanner
        if not any(t.explain_ok for t in traces):
            planner = SchemaGroundedCypherPlanner(guard)
            answer, fb_traces, raw_entities, followups = planner.answer_question(
                question=req.question,
                schema=schema,
                dataset_id=req.dataset_id,
                selected_node_id=req.selected_node_id,
            )
            citations = self._resolve_citations(schema, req.dataset_id, raw_entities, fb_traces)
            return ChatResponse(
                answer=answer,
                dataset_id=req.dataset_id,
                mode="schema_planner",
                provider="schema_planner",
                model="cypher-25-planner",
                fallback_reason="Generated Cypher failed EXPLAIN gate; used verified schema-grounded Cypher 25 queries.",
                citations=citations,
                highlight_node_ids=[c.id for c in citations],
                cypher_queries=traces + fb_traces,
                suggested_followups=followups,
                schema_version=f"Neo4j {schema.neo4j_version} ({schema.schema_retrieved_at})",
            )

        # Grounded synthesis step using ONLY retrieved Neo4j evidence
        evidence_payload = [
            {
                "purpose": t.purpose,
                "row_count": t.row_count,
                "rows": t.sample_rows,
                "error": t.error,
            }
            for t in traces
        ]
        synth_system_prompt = (
            "You are SupplyChainKG Assistant, a supply chain knowledge graph analyst.\n"
            "Answer the user's question STRICTLY from the retrieved Neo4j query results below.\n"
            "Rules:\n"
            "- NEVER invent or extrapolate entities, IDs, counts, locations, or relationships not present in the Neo4j rows.\n"
            "- Format cleanly in concise GitHub-flavored Markdown (bullet points or compact tables when helpful).\n"
            "- Reference entity labels and technical IDs where relevant (e.g., **Nova Eco LLC** (`org:nova-eco-llc`)).\n"
            "- If the graph has missing data, gaps, or 0 matching rows, state that transparently.\n"
            "- Respond with JSON:\n"
            "{\n"
            '  "answer": "markdown answer string",\n'
            '  "cited_ids": ["entity-id-1", "entity-id-2"],\n'
            '  "suggested_followups": ["question 1", "question 2", "question 3"]\n'
            "}"
        )
        synth_user = (
            f"Dataset Scope: {req.dataset_id or 'All Datasets'}\n"
            f"Question: {req.question}\n\n"
            f"Neo4j Query Evidence:\n{json.dumps(evidence_payload, indent=2, default=str)[:12000]}"
        )
        synth_raw = self._llm.complete(
            llm_cfg,
            system_prompt=synth_system_prompt,
            messages=[{"role": "user", "content": synth_user}],
            temperature=0.1,
            max_tokens=1400,
        )
        synth_json = _extract_json_block(synth_raw)
        if synth_json and isinstance(synth_json.get("answer"), str):
            answer_text = synth_json["answer"].strip()
            cited_ids = [str(i) for i in (synth_json.get("cited_ids") or []) if i]
            followups = [str(f) for f in (synth_json.get("suggested_followups") or []) if f][:3]
        else:
            answer_text = synth_raw.strip()
            cited_ids = []
            followups = []

        raw_entities = [{"id": cid} for cid in cited_ids] + all_rows
        citations = self._resolve_citations(schema, req.dataset_id, raw_entities, traces)
        if not followups:
            followups = SchemaGroundedCypherPlanner._build_followups(req.dataset_id, [c.model_dump() for c in citations])

        return ChatResponse(
            answer=answer_text,
            dataset_id=req.dataset_id,
            mode="llm",
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            citations=citations,
            highlight_node_ids=[c.id for c in citations],
            cypher_queries=traces,
            suggested_followups=followups,
            schema_version=f"Neo4j {schema.neo4j_version} ({schema.schema_retrieved_at})",
        )

    def _attempt_llm_recovery(
        self,
        *,
        llm_cfg: ResolvedLLMConfig,
        schema_prompt: str,
        question: str,
        dataset_id: str | None,
        failed_cypher: str,
        failed_params: dict[str, Any],
        diagnostic: str,
    ) -> dict[str, Any] | None:
        rec_prompt = (
            "Your previous Cypher query failed or returned 0 rows.\n"
            "Fix it using neo4j-cypher-skill Failure Recovery rules & exact schema.\n"
            f"Original question: {question}\n"
            f"Active dataset_id: {dataset_id}\n"
            f"Failed Cypher:\n{failed_cypher}\n"
            f"Failed Params: {json.dumps(failed_params)}\n"
            f"Diagnostic: {diagnostic}\n\n"
            f"Schema:\n{schema_prompt}\n\n"
            'Return ONLY JSON: {"cypher": "CYPHER 25 ...", "parameters": {...}}'
        )
        try:
            raw = self._llm.complete(
                llm_cfg,
                system_prompt="You fix failed Neo4j Cypher 25 read queries strictly using the given schema.",
                messages=[{"role": "user", "content": rec_prompt}],
                temperature=0.0,
                max_tokens=700,
            )
            return _extract_json_block(raw)
        except Exception:
            return None

    def _resolve_citations(
        self,
        schema: SchemaContext,
        dataset_id: str | None,
        raw_items: list[dict[str, Any]],
        traces: list[CypherExecutionTrace],
    ) -> list[EntityCitation]:
        """Verify cited entity IDs directly against Neo4j nodes so clickable pills always match graph IDs."""
        candidate_ids: list[str] = []
        seen: set[str] = set()

        def _collect_ids(obj: Any) -> None:
            if isinstance(obj, str):
                # Domain IDs look like org:..., fac:..., mat:..., prd:..., shp:..., evt:...
                if ":" in obj and len(obj) <= 120 and " " not in obj and obj not in seen:
                    seen.add(obj)
                    candidate_ids.append(obj)
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    if k in ("id", "org_id", "item_id", "node_id", "source_id", "target_id") and isinstance(v, str) and v not in seen:
                        seen.add(v)
                        candidate_ids.append(v)
                    else:
                        _collect_ids(v)
            elif isinstance(obj, list):
                for item in obj:
                    _collect_ids(item)

        _collect_ids(raw_items)
        for tr in traces:
            _collect_ids(tr.sample_rows)

        if not candidate_ids:
            return []

        label_union = "|".join(l for l in schema.node_labels if l.isidentifier()) or LABEL_UNION_EXPR
        prefix = "CYPHER 25 " if schema.cypher_25_supported else ""
        scope_clause = "AND $dataset_id IN coalesce(n.dataset_ids, [n.dataset_id])" if dataset_id else ""

        def _lookup(session: Any) -> list[EntityCitation]:
            res = session.run(
                f"{prefix}MATCH (n:{label_union}) "
                f"WHERE n.id IN $ids {scope_clause} "
                "RETURN n.id AS id, n.label AS label, n.node_type AS node_type, "
                "n.activity_type AS activity_type, n.dataset_id AS dataset_id "
                "LIMIT 25",
                ids=candidate_ids[:30],
                dataset_id=dataset_id,
            )
            return [
                EntityCitation(
                    id=str(r["id"]),
                    label=str(r["label"] or r["id"]),
                    node_type=r.get("node_type"),
                    activity_type=r.get("activity_type"),
                    dataset_id=r.get("dataset_id"),
                )
                for r in res
            ]

        try:
            return self._neo4j.run_session(_lookup)
        except Exception:
            return []
