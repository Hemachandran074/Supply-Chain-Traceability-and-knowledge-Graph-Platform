"""Strict Cypher 25 static validator, write gate, and EXPLAIN verification engine.

Implements all constraints from `neo4j-cypher-skill`:
- CYPHER 25 prefix enforcement (for Neo4j >= 2025.06 / version 25 support)
- Read-only enforcement (rejects write/DDL/admin/mutating procedures)
- No `--` SQL comments, no deprecated `id(n)`, no `RETURN *`, no `= null`
- No label-free `MATCH (n)` scans on unbound anchors
- Default `LIMIT 25` cap on non-aggregating exploratory reads
- Live `EXPLAIN` verification before executing any query, capturing `AllNodesScan`,
  `CartesianProduct`, and `01N50` schema warnings for Failure Recovery.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.db.neo4j_client import Neo4jClient


class CypherValidationError(ValueError):
    """Raised when a generated Cypher query violates safety or skill rules."""


_WRITE_KEYWORDS_RE = re.compile(
    r"\b("
    r"CREATE|MERGE|SET|DELETE|DETACH|REMOVE|DROP|ALTER|INSERT|FOREACH|"
    r"LOAD\s+CSV|PERIODIC\s+COMMIT|IN\s+(?:\d+\s+CONCURRENT\s+)?TRANSACTIONS|"
    r"GRANT|DENY|REVOKE|SHOW\s+DATABASES"
    r")\b",
    re.IGNORECASE,
)

_FORBIDDEN_PROCS_RE = re.compile(
    r"\b(?:apoc\.(?:refactor|trigger|merge|create|periodic|cypher\.doIt|do)|"
    r"gds\..*\.write|dbms\.security|tx\.)\b",
    re.IGNORECASE,
)

_AGGREGATIONS_RE = re.compile(
    r"\b(?:count|sum|avg|min|max|collect|stDev|stDevP|percentileCont|percentileDisc)\s*\(",
    re.IGNORECASE,
)


def _strip_comments_and_literals(cypher: str) -> str:
    """Replace comments and quoted literals with placeholders before keyword checks."""
    out: list[str] = []
    i = 0
    n = len(cypher)
    while i < n:
        ch = cypher[i]
        # Line comment //
        if ch == "/" and i + 1 < n and cypher[i + 1] == "/":
            while i < n and cypher[i] != "\n":
                i += 1
            out.append(" ")
            continue
        # Block comment /* ... */
        if ch == "/" and i + 1 < n and cypher[i + 1] == "*":
            end = cypher.find("*/", i + 2)
            i = n if end == -1 else end + 2
            out.append(" ")
            continue
        # Quoted string or backticked identifier
        if ch in ("'", '"', "`"):
            quote = ch
            i += 1
            while i < n:
                if cypher[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if cypher[i] == quote:
                    i += 1
                    break
                i += 1
            out.append(" __LIT__ ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _extract_markdown_cypher(raw: str) -> str:
    text = raw.strip()
    fence = re.search(r"```(?:cypher)?\s*\n(.*?)```", text, re.IGNORECASE | re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    # Remove leading EXPLAIN / PROFILE if the caller slipped it in
    text = re.sub(r"^\s*(?:EXPLAIN|PROFILE)\s+", "", text, flags=re.IGNORECASE)
    return text.rstrip(";").strip()


def _collect_plan_operators(plan: Any, out: list[str] | None = None) -> list[str]:
    if out is None:
        out = []
    if plan is None:
        return out
    op_type = getattr(plan, "operator_type", None) or (plan.get("operatorType") if isinstance(plan, dict) else None)
    if op_type:
        out.append(str(op_type))
    children = getattr(plan, "children", None) or (plan.get("children") if isinstance(plan, dict) else None) or []
    for child in children:
        _collect_plan_operators(child, out)
    return out


def serialize_neo4j_value(val: Any) -> Any:
    """Convert Neo4j driver objects (Node, Relationship, Path, temporal) into JSON-safe Python values."""
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, list):
        return [serialize_neo4j_value(v) for v in val]
    if isinstance(val, tuple):
        return [serialize_neo4j_value(v) for v in val]
    if isinstance(val, dict):
        return {str(k): serialize_neo4j_value(v) for k, v in val.items()}
    # Neo4j Node / Relationship / Path duck typing
    if hasattr(val, "element_id") and hasattr(val, "labels"):
        props = dict(val)
        return {
            "id": props.get("id"),
            "label": props.get("label"),
            "node_type": props.get("node_type"),
            "labels": sorted(list(val.labels)),
            "properties": {k: serialize_neo4j_value(v) for k, v in props.items() if k != "properties_json"},
        }
    if hasattr(val, "element_id") and hasattr(val, "type"):
        props = dict(val)
        return {
            "type": val.type,
            "id": props.get("id"),
            "label": props.get("label"),
        }
    if hasattr(val, "nodes") and hasattr(val, "relationships"):
        return {
            "nodes": [serialize_neo4j_value(n) for n in val.nodes],
            "relationships": [serialize_neo4j_value(r) for r in val.relationships],
        }
    if hasattr(val, "iso_format"):
        return val.iso_format()
    return str(val)


@dataclass
class ValidatedCypher:
    """Result of static + EXPLAIN validation of a Cypher query."""

    cypher: str
    parameters: dict[str, Any]
    explain_ok: bool
    plan_operators: list[str] = field(default_factory=list)
    notifications: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class CypherGuard:
    """Validates read-only Cypher 25 queries statically and via Neo4j EXPLAIN."""

    def __init__(self, neo4j_client: Neo4jClient, *, cypher_25_supported: bool = True) -> None:
        self._neo4j = neo4j_client
        self._cypher_25 = cypher_25_supported

    def sanitize_and_validate(
        self,
        raw_cypher: str,
        parameters: dict[str, Any] | None = None,
        *,
        allowed_labels: set[str] | None = None,
        default_limit: int = 25,
    ) -> str:
        """Apply Cypher 25 style/safety checks statically and return normalized query."""
        cypher = _extract_markdown_cypher(raw_cypher)
        if not cypher:
            raise CypherValidationError("Empty Cypher query.")

        stripped = _strip_comments_and_literals(cypher)

        # Single statement check (no semicolon chaining)
        if ";" in stripped:
            raise CypherValidationError("Multiple statements separated by ';' are not allowed.")

        # SQL comment trap (`-- comment`)
        if re.search(r"(^|\s)--", cypher):
            raise CypherValidationError("Invalid SQL-style `--` comment; use `//` comments in Cypher.")

        # Read-only write gate
        write_match = _WRITE_KEYWORDS_RE.search(stripped)
        if write_match:
            raise CypherValidationError(
                f"Write or admin clause `{write_match.group(1)}` blocked by read-only chatbot gate."
            )

        proc_match = _FORBIDDEN_PROCS_RE.search(stripped)
        if proc_match:
            raise CypherValidationError(
                f"Mutating/admin procedure `{proc_match.group(0)}` blocked by read-only gate."
            )

        # Common syntax traps from references/syntax-traps.md
        if re.search(r"(?<![.\w])id\s*\(\s*[A-Za-z_]\w*\s*\)", stripped):
            raise CypherValidationError("Deprecated `id(n)` detected; use domain `n.id` or `elementId(n)`.")

        if re.search(r"(?:=|<>)\s*null\b", stripped, re.IGNORECASE):
            raise CypherValidationError("Invalid null comparison `= null` or `<> null`; use `IS NULL` / `IS NOT NULL`.")

        if re.search(r"\bRETURN\s+\*(?:\s|$)", stripped, re.IGNORECASE):
            raise CypherValidationError("`RETURN *` is disallowed; project named properties explicitly.")

        if re.search(r"\bORDER\s+BY\b.*\bAS\b", stripped, re.IGNORECASE):
            raise CypherValidationError("`AS alias` is invalid inside `ORDER BY`.")

        if re.search(r"\bNULLS\s+(?:FIRST|LAST)\b", stripped, re.IGNORECASE):
            raise CypherValidationError("`NULLS FIRST/LAST` is SQL syntax, not valid in Cypher.")

        # Enforce or normalize CYPHER 25 prefix cleanly (first token only, never repeated after UNION)
        has_prefix = bool(re.match(r"^\s*CYPHER\s+25\b", cypher, re.IGNORECASE))
        if self._cypher_25:
            # Strip any misplaced CYPHER 25 inside UNION branches first
            cypher = re.sub(r"\b(UNION(?:\s+ALL)?)\s+CYPHER\s+25\b", r"\1", cypher, flags=re.IGNORECASE)
            if not has_prefix:
                cypher = f"CYPHER 25\n{cypher}"
            else:
                cypher = re.sub(r"^\s*CYPHER\s+25\b", "CYPHER 25", cypher, count=1, flags=re.IGNORECASE)
        elif has_prefix:
            cypher = re.sub(r"^\s*CYPHER\s+25\s*", "", cypher, count=1, flags=re.IGNORECASE).strip()

        # Track variables bound with an explicit label or procedure/input before allowing unbound checks
        labeled_vars = set(
            re.findall(
                r"\(\s*([A-Za-z_]\w*)\s*:[A-Za-z_]",
                re.sub(r"\[[^\]]*\]", "[]", stripped),
            )
        )
        # Check label-free MATCH anchor: e.g. `MATCH (n)` with no `:Label`, not already bound, and no `$($label)`
        for match in re.finditer(
            r"\b(?:OPTIONAL\s+)?MATCH\s+(?:[A-Za-z_]\w*\s*=\s*)?\(\s*([A-Za-z_]\w*)\s*\)",
            stripped,
            re.IGNORECASE,
        ):
            var_name = match.group(1)
            if var_name in labeled_vars:
                continue
            after = stripped[match.end(): match.end() + 80]
            if not re.search(rf"\b{re.escape(var_name)}\s*:\s*\$\(", after):
                raise CypherValidationError(
                    f"Label-free anchor `MATCH ({var_name})` is forbidden by neo4j-cypher-skill; specify label(s) from schema."
                )

        # Check referenced labels against schema if allowed_labels provided
        if allowed_labels:
            # Find node labels in patterns like (n:Label1|Label2) — strip out relationship [:REL] first
            no_rels = re.sub(r"\[[^\]]*\]", "[]", stripped)
            for lbl_group in re.finditer(r"\([^)]*:([A-Za-z_][A-Za-z0-9_|&!]*)", no_rels):
                raw_expr = lbl_group.group(1)
                for candidate in re.split(r"[|&!]+", raw_expr):
                    candidate = candidate.strip()
                    if candidate and candidate not in allowed_labels:
                        raise CypherValidationError(
                            f"Unknown node label `:{candidate}` not in schema ({sorted(allowed_labels)})."
                        )

        # Ensure exploratory read queries carry a LIMIT if they end with RETURN without LIMIT or aggregation
        stripped_final = _strip_comments_and_literals(cypher)
        tail_return = re.split(r"\bRETURN\b", stripped_final, flags=re.IGNORECASE)[-1]
        has_limit = bool(re.search(r"\bLIMIT\s+(?:\d+|\$[A-Za-z_]\w*)\s*$", tail_return, re.IGNORECASE))
        has_union = bool(re.search(r"\bUNION\b", stripped_final, re.IGNORECASE))
        has_agg = bool(_AGGREGATIONS_RE.search(tail_return))
        if not has_limit and not has_union and not has_agg and "SHOW " not in stripped_final.upper():
            cypher = f"{cypher}\nLIMIT {default_limit}"

        return cypher

    def explain_and_validate(
        self,
        raw_cypher: str,
        parameters: dict[str, Any] | None = None,
        *,
        allowed_labels: set[str] | None = None,
        default_limit: int = 25,
    ) -> ValidatedCypher:
        """Run static validation AND live `EXPLAIN` pre-flight check on Neo4j."""
        params = dict(parameters or {})
        cypher = self.sanitize_and_validate(
            raw_cypher,
            params,
            allowed_labels=allowed_labels,
            default_limit=default_limit,
        )

        # Prepare EXPLAIN statement (insert EXPLAIN right after CYPHER 25 if present, else prefix EXPLAIN)
        if re.match(r"^\s*CYPHER\s+25\b", cypher, re.IGNORECASE):
            explain_stmt = re.sub(r"^\s*CYPHER\s+25\b", "CYPHER 25 EXPLAIN", cypher, count=1, flags=re.IGNORECASE)
        else:
            explain_stmt = f"EXPLAIN {cypher}"

        def _run_explain(session: Any) -> ValidatedCypher:
            result = session.run(explain_stmt, **params)
            summary = result.consume()
            operators = _collect_plan_operators(summary.plan)
            notifications: list[str] = []
            for gql in getattr(summary, "gql_status_objects", None) or []:
                status = getattr(gql, "gql_status", "")
                desc = getattr(gql, "status_description", "")
                sev = str(getattr(gql, "raw_severity", ""))
                if sev == "WARNING" or (status and not status.startswith("00")):
                    notifications.append(f"[{status}] {desc}")

            warnings: list[str] = []
            if "AllNodesScan" in operators:
                warnings.append("Query plan includes `AllNodesScan`.")
            if "CartesianProduct" in operators:
                warnings.append("Query plan includes `CartesianProduct`.")

            unrecognized = [msg for msg in notifications if "01N50" in msg or "does not exist" in msg.lower()]
            if unrecognized:
                raise CypherValidationError(
                    "Schema validation warning during EXPLAIN: " + "; ".join(unrecognized)
                )

            return ValidatedCypher(
                cypher=cypher,
                parameters=params,
                explain_ok=True,
                plan_operators=operators,
                notifications=notifications,
                warnings=warnings,
            )

        try:
            return self._neo4j.run_session(_run_explain)
        except CypherValidationError:
            raise
        except Exception as exc:
            raise CypherValidationError(f"Neo4j EXPLAIN failed: {exc}") from exc

    def execute_read(
        self,
        raw_cypher: str,
        parameters: dict[str, Any] | None = None,
        *,
        allowed_labels: set[str] | None = None,
        default_limit: int = 25,
    ) -> tuple[ValidatedCypher, list[dict[str, Any]]]:
        """Validate with EXPLAIN, then execute read-only query cleanly."""
        validated = self.explain_and_validate(
            raw_cypher,
            parameters,
            allowed_labels=allowed_labels,
            default_limit=default_limit,
        )

        def _run_read(session: Any) -> list[dict[str, Any]]:
            result = session.run(validated.cypher, **validated.parameters)
            rows: list[dict[str, Any]] = []
            for record in result:
                rows.append({str(k): serialize_neo4j_value(record[k]) for k in record.keys()})
                if len(rows) >= 100:
                    break
            return rows

        rows = self._neo4j.run_session(_run_read)
        return validated, rows
