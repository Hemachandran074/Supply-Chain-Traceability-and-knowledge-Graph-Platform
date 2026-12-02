"""Schema-grounded deterministic Cypher 25 query planner (fallback when no LLM key is active)."""

from __future__ import annotations

import json
import re
from typing import Any

from .cypher_guard import CypherGuard, CypherValidationError
from .models import CypherExecutionTrace
from .schema_service import LABEL_UNION_EXPR, SchemaContext


_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "chain", "data",
    "dataset", "details", "do", "does", "end", "entity", "entities", "find",
    "for", "from", "give", "graph", "has", "have", "how", "in", "info",
    "information", "is", "it", "its", "knowledge", "list", "many", "me",
    "node", "nodes", "of", "on", "or", "overview", "show", "summary",
    "supply", "tell", "that", "the", "their", "them", "there", "these",
    "this", "to", "what", "when", "where", "which", "who", "whom", "with",
}


def _scope_filter(var: str, dataset_id: str | None) -> str:
    if dataset_id:
        return f"$dataset_id IN coalesce({var}.dataset_ids, [{var}.dataset_id])"
    return "true"


def _extract_terms(question: str) -> list[str]:
    cleaned = re.sub(r"[^A-Za-z0-9_.:-]+", " ", question)
    tokens: list[str] = []
    for tok in cleaned.split():
        low = tok.lower().strip("._:-")
        if len(low) >= 2 and low not in _STOPWORDS:
            tokens.append(low)
    # Deduplicate preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for t in tokens:
        if t not in seen:
            seen.add(t)
            unique.append(t)
    return unique[:6]


def _parse_props(props_json: Any) -> dict[str, Any]:
    if isinstance(props_json, dict):
        return props_json
    if isinstance(props_json, str) and props_json.strip():
        try:
            parsed = json.loads(props_json)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {}


class SchemaGroundedCypherPlanner:
    """Builds and runs EXPLAIN-validated Cypher 25 queries against live Neo4j without hardcoded answers."""

    def __init__(self, guard: CypherGuard) -> None:
        self._guard = guard

    def answer_question(
        self,
        *,
        question: str,
        schema: SchemaContext,
        dataset_id: str | None,
        selected_node_id: str | None,
    ) -> tuple[str, list[CypherExecutionTrace], list[dict[str, Any]], list[str]]:
        allowed_labels = set(schema.node_labels)
        label_union = "|".join(l for l in schema.node_labels if l.isidentifier()) or LABEL_UNION_EXPR
        q_low = question.lower()
        terms = _extract_terms(question)

        traces: list[CypherExecutionTrace] = []
        collected_entities: list[dict[str, Any]] = []
        sections: list[str] = []

        def _exec(purpose: str, cypher: str, params: dict[str, Any]) -> list[dict[str, Any]]:
            try:
                validated, rows = self._guard.execute_read(
                    cypher,
                    params,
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
                        sample_rows=rows[:8],
                    )
                )
                return rows
            except CypherValidationError as exc:
                traces.append(
                    CypherExecutionTrace(
                        purpose=purpose,
                        cypher=cypher,
                        parameters=params,
                        row_count=0,
                        explain_ok=False,
                        error=str(exc),
                    )
                )
                return []

        scope_n = _scope_filter("n", dataset_id)
        base_params: dict[str, Any] = {"dataset_id": dataset_id} if dataset_id else {}

        # 1. Always inspect selected node neighborhood when user has a node selected and asks contextual question
        contextual_pronoun = bool(
            re.search(r"\b(this|selected|it|current|here|upstream|downstream|trace)\b", q_low)
        )
        if selected_node_id and (contextual_pronoun or not terms):
            rows = _exec(
                "Inspect selected entity & immediate neighborhood",
                f"""
                MATCH (n:{label_union} {{id: $node_id}})
                WHERE {scope_n}
                OPTIONAL MATCH (up:{label_union})-[r_in]->(n)
                OPTIONAL MATCH (n)-[r_out]->(down:{label_union})
                RETURN n.id AS id,
                       n.label AS label,
                       n.node_type AS node_type,
                       n.activity_type AS activity_type,
                       n.confidence AS confidence,
                       n.completeness AS completeness,
                       n.properties_json AS properties_json,
                       collect(DISTINCT {{id: up.id, label: up.label, type: up.node_type, rel: type(r_in)}}) AS upstream,
                       collect(DISTINCT {{id: down.id, label: down.label, type: down.node_type, rel: type(r_out)}}) AS downstream
                LIMIT 5
                """,
                {**base_params, "node_id": selected_node_id},
            )
            if rows:
                r = rows[0]
                collected_entities.append(r)
                up_items = [u for u in (r.get("upstream") or []) if u.get("id")]
                down_items = [d for d in (r.get("downstream") or []) if d.get("id")]
                for u in up_items + down_items:
                    collected_entities.append({"id": u["id"], "label": u["label"], "node_type": u.get("type")})
                props = _parse_props(r.get("properties_json"))
                prop_str = ", ".join(f"{k}: `{v}`" for k, v in list(props.items())[:6]) or "none"
                sections.append(
                    f"**Selected Entity — {r['label']}** (`{r['id']}`, {r['node_type']}"
                    + (f" · {r['activity_type']}" if r.get("activity_type") else "")
                    + f")\n- Attributes: {prop_str}\n"
                    + f"- Incoming ({len(up_items)}): "
                    + (", ".join(f"{u['label']} (`{u['rel']}`)" for u in up_items[:8]) or "none")
                    + f"\n- Outgoing ({len(down_items)}): "
                    + (", ".join(f"{d['label']} (`{d['rel']}`)" for d in down_items[:8]) or "none")
                )

        # 2. Match explicit entities mentioned in question (skip pure generic intents unless needed)
        matched_rows: list[dict[str, Any]] = []
        if terms:
            matched_rows = _exec(
                "Find entities matching question keywords",
                f"""
                MATCH (n:{label_union})
                WHERE {scope_n}
                  AND ANY(term IN $terms WHERE
                    toLower(coalesce(n.label, '')) CONTAINS term OR
                    toLower(coalesce(n.id, '')) CONTAINS term OR
                    toLower(coalesce(n.activity_type, '')) CONTAINS term OR
                    toLower(coalesce(n.properties_json, '')) CONTAINS term
                  )
                RETURN n.id AS id,
                       n.label AS label,
                       n.node_type AS node_type,
                       n.activity_type AS activity_type,
                       n.confidence AS confidence,
                       n.completeness AS completeness,
                       n.latitude AS latitude,
                       n.longitude AS longitude,
                       n.properties_json AS properties_json
                ORDER BY size(coalesce(n.label, '')) ASC
                LIMIT 15
                """,
                {**base_params, "terms": terms},
            )
            collected_entities.extend(matched_rows)

        # 3. Intent-specific parameterized Cypher 25 queries
        handled_domain = False

        if any(k in q_low for k in ("supplier", "supplies", "supply", "vendor", "who provides", "sourcing", "material")):
            handled_domain = True
            sup_rows = _exec(
                "Query suppliers and supplied materials/products",
                f"""
                MATCH (org:Organization)-[r:SUPPLIES]->(item:Material|Product|Organization)
                WHERE {_scope_filter('org', dataset_id)} AND {_scope_filter('item', dataset_id)}
                RETURN org.id AS org_id,
                       org.label AS supplier,
                       org.properties_json AS org_props,
                       type(r) AS relationship,
                       item.id AS item_id,
                       item.label AS supplied_item,
                       item.node_type AS item_type
                ORDER BY supplier, supplied_item
                LIMIT 25
                """,
                base_params,
            )
            if sup_rows:
                for sr in sup_rows:
                    collected_entities.append({"id": sr["org_id"], "label": sr["supplier"], "node_type": "Organization"})
                    collected_entities.append({"id": sr["item_id"], "label": sr["supplied_item"], "node_type": sr["item_type"]})
                lines = []
                for sr in sup_rows[:12]:
                    op = _parse_props(sr.get("org_props"))
                    loc = op.get("country") or op.get("city")
                    extra = f" ({loc})" if loc else ""
                    lines.append(
                        f"- **{sr['supplier']}**{extra} `SUPPLIES` **{sr['supplied_item']}** ({sr['item_type']})"
                    )
                sections.append(f"**Supply Relationships ({len(sup_rows)} shown):**\n" + "\n".join(lines))

        if any(k in q_low for k in ("gap", "missing", "unmapped", "incomplete", "confidence", "verified", "inferred", "unknown", "audit")):
            handled_domain = True
            gap_rows = _exec(
                "Audit completeness, confidence, and missing facility coordinates",
                f"""
                MATCH (n:{label_union})
                WHERE {scope_n}
                  AND (n.completeness <> 'complete' OR n.confidence <> 'verified' OR (n:Facility AND (n.latitude IS NULL OR n.longitude IS NULL)))
                RETURN n.id AS id,
                       n.label AS label,
                       n.node_type AS node_type,
                       n.confidence AS confidence,
                       n.completeness AS completeness,
                       n.latitude AS latitude,
                       n.longitude AS longitude,
                       n.notes AS notes
                LIMIT 25
                """,
                base_params,
            )
            collected_entities.extend(gap_rows)
            if gap_rows:
                lines = [
                    f"- **{gr['label']}** ({gr['node_type']}, `{gr['id']}`): "
                    f"confidence=`{gr['confidence']}`, completeness=`{gr['completeness']}`"
                    + (f" — {gr['notes']}" if gr.get("notes") else "")
                    for gr in gap_rows[:12]
                ]
                sections.append(f"**Data Gaps & Confidence Findings ({len(gap_rows)}):**\n" + "\n".join(lines))
            else:
                sections.append("No completeness gaps or unmapped facilities were found in the active dataset.")

        if any(k in q_low for k in ("facility", "facilities", "warehouse", "factory", "plant", "depot", "location", "map", "country", "city", "coordinate")):
            handled_domain = True
            fac_rows = _exec(
                "Query facilities and geographic metadata",
                f"""
                MATCH (f:Facility)
                WHERE {_scope_filter('f', dataset_id)}
                RETURN f.id AS id,
                       f.label AS label,
                       f.node_type AS node_type,
                       f.latitude AS latitude,
                       f.longitude AS longitude,
                       f.properties_json AS properties_json
                ORDER BY f.label
                LIMIT 25
                """,
                base_params,
            )
            collected_entities.extend(fac_rows)
            if fac_rows:
                lines = []
                for fr in fac_rows[:15]:
                    fp = _parse_props(fr.get("properties_json"))
                    loc = ", ".join(str(x) for x in [fp.get("city"), fp.get("country")] if x)
                    coords = (
                        f"({fr['latitude']:.2f}, {fr['longitude']:.2f})"
                        if fr.get("latitude") is not None and fr.get("longitude") is not None
                        else "unmapped coordinates"
                    )
                    lines.append(
                        f"- **{fr['label']}** (`{fr['id']}`)"
                        + (f" — {loc}" if loc else "")
                        + f" [{coords}]"
                    )
                sections.append(f"**Facilities ({len(fac_rows)}):**\n" + "\n".join(lines))

        if any(k in q_low for k in ("shipment", "deliver", "delivery", "transport", "logistics", "customer", "route")):
            handled_domain = True
            ship_rows = _exec(
                "Query shipments, dispatches, and deliveries",
                f"""
                MATCH (s:Shipment)
                WHERE {_scope_filter('s', dataset_id)}
                OPTIONAL MATCH (orig:Facility)-[:DISPATCHES]->(s)
                OPTIONAL MATCH (s)-[:DESTINED_FOR]->(destFac:Facility)
                OPTIONAL MATCH (s)-[:DELIVERED_TO]->(destOrg:Organization)
                RETURN s.id AS id,
                       s.label AS label,
                       s.node_type AS node_type,
                       s.properties_json AS properties_json,
                       collect(DISTINCT orig.label) AS origin_facilities,
                       collect(DISTINCT destFac.label) AS dest_facilities,
                       collect(DISTINCT destOrg.label) AS delivered_orgs
                ORDER BY s.label
                LIMIT 25
                """,
                base_params,
            )
            collected_entities.extend(ship_rows)
            if ship_rows:
                lines = []
                for sr in ship_rows[:12]:
                    sp = _parse_props(sr.get("properties_json"))
                    orig = ", ".join(sr.get("origin_facilities") or []) or "unspecified origin"
                    dest = ", ".join((sr.get("dest_facilities") or []) + (sr.get("delivered_orgs") or [])) or "unspecified destination"
                    mode = sp.get("transport_mode") or sp.get("mode") or ""
                    lines.append(
                        f"- **{sr['label']}** (`{sr['id']}`): {orig} -> {dest}"
                        + (f" [{mode}]" if mode else "")
                    )
                sections.append(f"**Shipments & Logistics ({len(ship_rows)}):**\n" + "\n".join(lines))

        if any(k in q_low for k in ("journey", "trace", "lineage", "flow", "path", "end-to-end", "upstream", "downstream", "product", "manufactur", "stage")):
            handled_domain = True
            anchor_id = selected_node_id or (matched_rows[0]["id"] if matched_rows else None)
            if anchor_id:
                path_rows = _exec(
                    "Trace supply chain upstream and downstream paths",
                    f"""
                    MATCH (anchor:{label_union} {{id: $anchor_id}})
                    WHERE {_scope_filter('anchor', dataset_id)}
                    OPTIONAL MATCH (up:{label_union})-[r1]->(anchor)
                    OPTIONAL MATCH (anchor)-[r2]->(down:{label_union})
                    RETURN anchor.id AS id,
                           anchor.label AS label,
                           anchor.node_type AS node_type,
                           collect(DISTINCT {{id: up.id, label: up.label, node_type: up.node_type, rel: type(r1)}}) AS upstream,
                           collect(DISTINCT {{id: down.id, label: down.label, node_type: down.node_type, rel: type(r2)}}) AS downstream
                    LIMIT 10
                    """,
                    {**base_params, "anchor_id": anchor_id},
                )
                for pr in path_rows:
                    collected_entities.append(pr)
                    ups = [u for u in (pr.get("upstream") or []) if u.get("id")]
                    downs = [d for d in (pr.get("downstream") or []) if d.get("id")]
                    for u in ups + downs:
                        collected_entities.append(u)
                    sections.append(
                        f"**Connected Flow Around {pr['label']}** (`{pr['id']}`):\n"
                        + "- Upstream inputs: "
                        + (", ".join(f"{u['label']} (`{u['rel']}`)" for u in ups[:8]) or "none")
                        + "\n- Downstream outputs: "
                        + (", ".join(f"{d['label']} (`{d['rel']}`)" for d in downs[:8]) or "none")
                    )
            else:
                prod_rows = _exec(
                    "List products and stages in active scope",
                    f"""
                    MATCH (p:Product)
                    WHERE {_scope_filter('p', dataset_id)}
                    OPTIONAL MATCH (e:ActivityEvent)-[:PRODUCES]->(p)
                    OPTIONAL MATCH (m:Material|Product)-[:FED_INTO]->(e)
                    RETURN p.id AS id,
                           p.label AS label,
                           p.node_type AS node_type,
                           p.properties_json AS properties_json,
                           collect(DISTINCT e.label) AS events,
                           collect(DISTINCT m.label) AS inputs
                    LIMIT 20
                    """,
                    base_params,
                )
                collected_entities.extend(prod_rows)
                if prod_rows:
                    lines = [
                        f"- **{pr['label']}** (`{pr['id']}`): produced by {pr.get('events') or ['—']}, inputs {pr.get('inputs') or ['—']}"
                        for pr in prod_rows[:12]
                    ]
                    sections.append(f"**Products & Production Flow ({len(prod_rows)}):**\n" + "\n".join(lines))

        # 4. If keyword matches were found and not already fully summarized, inspect their neighbors
        if matched_rows and not sections:
            top_ids = [r["id"] for r in matched_rows[:5] if r.get("id")]
            nbr_rows = _exec(
                "Inspect relationships of matched entities",
                f"""
                MATCH (n:{label_union})
                WHERE n.id IN $ids AND {scope_n}
                OPTIONAL MATCH (up:{label_union})-[r_in]->(n)
                OPTIONAL MATCH (n)-[r_out]->(down:{label_union})
                RETURN n.id AS id,
                       n.label AS label,
                       n.node_type AS node_type,
                       n.activity_type AS activity_type,
                       n.properties_json AS properties_json,
                       collect(DISTINCT {{id: up.id, label: up.label, rel: type(r_in)}}) AS incoming,
                       collect(DISTINCT {{id: down.id, label: down.label, rel: type(r_out)}}) AS outgoing
                LIMIT 10
                """,
                {**base_params, "ids": top_ids},
            )
            lines = []
            for nr in nbr_rows:
                props = _parse_props(nr.get("properties_json"))
                prop_preview = ", ".join(f"{k}={v}" for k, v in list(props.items())[:4])
                inc = [x for x in (nr.get("incoming") or []) if x.get("id")]
                out = [x for x in (nr.get("outgoing") or []) if x.get("id")]
                for x in inc + out:
                    collected_entities.append({"id": x["id"], "label": x["label"]})
                lines.append(
                    f"- **{nr['label']}** ({nr['node_type']}, `{nr['id']}`)"
                    + (f" [{prop_preview}]" if prop_preview else "")
                    + (f" · In: {', '.join(f'{x['label']} ({x['rel']})' for x in inc[:4])}" if inc else "")
                    + (f" · Out: {', '.join(f'{x['label']} ({x['rel']})' for x in out[:4])}" if out else "")
                )
            if lines:
                sections.append(f"**Matching Entities ({len(nbr_rows)}):**\n" + "\n".join(lines))

        # 5. Overview fallback (when user asks for summary/overview OR no domain match triggered)
        if any(k in q_low for k in ("overview", "summary", "summarize", "how many", "count", "stat", "what is", "describe", "explain")) or not (handled_domain or sections):
            overview_nodes = _exec(
                "Aggregate node counts by label and activity_type",
                f"""
                MATCH (n:{label_union})
                WHERE {scope_n}
                RETURN n.node_type AS node_type,
                       n.activity_type AS activity_type,
                       count(n) AS count
                ORDER BY count DESC
                LIMIT 25
                """,
                base_params,
            )
            overview_rels = _exec(
                "Aggregate relationship counts by type",
                f"""
                MATCH (a:{label_union})-[r]->(b:{label_union})
                WHERE {_scope_filter('a', dataset_id)} AND {_scope_filter('b', dataset_id)}
                RETURN type(r) AS rel_type, count(r) AS count
                ORDER BY count DESC
                LIMIT 25
                """,
                base_params,
            )
            if overview_nodes:
                by_type: dict[str, int] = {}
                acts: list[str] = []
                for row in overview_nodes:
                    nt = str(row.get("node_type") or "Unknown")
                    cnt = int(row.get("count") or 0)
                    by_type[nt] = by_type.get(nt, 0) + cnt
                    if row.get("activity_type"):
                        acts.append(f"{row['activity_type']} ({cnt})")
                total = sum(by_type.values())
                type_summary = ", ".join(f"{k}: **{v}**" for k, v in by_type.items())
                rel_summary = ", ".join(f"`{r['rel_type']}`: **{r['count']}**" for r in overview_rels[:8])
                sections.append(
                    f"**Graph Overview ({dataset_id or 'All Datasets'}) — {total} nodes**\n"
                    f"- Node Types: {type_summary}\n"
                    + (f"- Activity Stages: {', '.join(acts)}\n" if acts else "")
                    + (f"- Relationship Types: {rel_summary}" if rel_summary else "")
                )

        if not sections:
            sections.append(
                f"No matching records were found in Neo4j for `{question}` within "
                f"`{dataset_id or 'all datasets'}`."
            )

        followups = self._build_followups(dataset_id, collected_entities)
        return "\n\n".join(sections), traces, collected_entities, followups

    @staticmethod
    def _build_followups(dataset_id: str | None, entities: list[dict[str, Any]]) -> list[str]:
        suggestions = [
            "Who are all the suppliers and what materials or products do they provide?",
            "Which facilities have coordinates vs missing geographic locations?",
            "Show any data completeness or unverified confidence gaps in this dataset.",
        ]
        for ent in entities:
            if ent.get("node_type") in ("Product", "Material") and ent.get("label"):
                suggestions[0] = f"Trace the upstream and downstream journey of {ent['label']}."
                break
        if dataset_id:
            return suggestions
        return [
            "Summarize all datasets currently loaded in the knowledge graph.",
            *suggestions[:2],
        ]
