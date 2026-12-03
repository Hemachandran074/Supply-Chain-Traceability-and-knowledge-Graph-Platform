import { useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Layers,
  X,
} from "lucide-react";
import type {
  DataGapItem,
  GraphEdge,
  GraphNode,
  GraphStats,
} from "../domain/types";
import { NODE_META } from "../domain/types";
import { formatOperationalNodeLabel } from "../domain/operationalLabels";

interface AuditPanelProps {
  nodes: GraphNode[];
  edges: GraphEdge[];
  stats: GraphStats | null;
  gaps: DataGapItem[];
  onClose: () => void;
  onSelectNode: (node: GraphNode) => void;
}

type AuditTab = "gaps" | "events" | "master";

export function AuditPanel({
  nodes,
  edges,
  stats,
  gaps,
  onClose,
  onSelectNode,
}: AuditPanelProps) {
  const [tab, setTab] = useState<AuditTab>(gaps.length > 0 ? "gaps" : "events");

  const nodeById = useMemo(
    () => new Map(nodes.map((n) => [n.id, n])),
    [nodes],
  );

  const eventRows = useMemo(() => {
    return nodes
      .filter((n) => n.node_type === "ActivityEvent")
      .map((evt) => {
        const out = edges.filter((e) => e.source_id === evt.id);
        const fedIn = edges.filter(
          (e) => e.target_id === evt.id && e.edge_type === "FED_INTO",
        );
        const facility = out
          .filter((e) => e.edge_type === "OCCURRED_AT")
          .map((e) => nodeById.get(e.target_id)?.label)
          .filter(Boolean)[0];
        const org = out
          .filter((e) => e.edge_type === "PERFORMED_BY")
          .map((e) => nodeById.get(e.target_id)?.label)
          .filter(Boolean)[0];
        const produced = out
          .filter((e) => e.edge_type === "PRODUCES")
          .map((e) => nodeById.get(e.target_id)?.label)
          .filter(Boolean);
        const consumed = fedIn
          .map((e) => nodeById.get(e.source_id)?.label)
          .filter(Boolean);

        return {
          node: evt,
          why: evt.activity_type ?? "Event",
          what:
            produced.join(", ") ||
            consumed.join(", ") ||
            (typeof evt.properties.gs1_what === "string"
              ? evt.properties.gs1_what
              : "Missing"),
          where:
            facility ??
            (typeof evt.properties.gs1_where === "string"
              ? evt.properties.gs1_where
              : "Missing location"),
          when:
            typeof evt.properties.timestamp === "string" &&
            evt.properties.timestamp
              ? evt.properties.timestamp.slice(0, 10)
              : "Missing date",
          who: org ?? "Missing org",
        };
      });
  }, [nodes, edges, nodeById]);

  const masterNodes = useMemo(
    () =>
      nodes.filter((n) =>
        ["Organization", "Facility", "Material", "Product"].includes(n.node_type),
      ),
    [nodes],
  );

  return (
    <aside className="audit-overlay-panel" aria-label="Traceability Audit & Gaps">
      <div className="map-overlay-header">
        <div className="map-overlay-title">
          <Database size={15} color="var(--accent-primary)" />
          <span>Traceability & Data Gaps</span>
          <span
            className={`pill-badge ${
              (stats?.completeness_score_pct ?? 100) >= 90
                ? "pill-verified"
                : "pill-inferred"
            }`}
          >
            {stats?.completeness_score_pct ?? 100}% complete
          </span>
        </div>

        <button
          type="button"
          className="btn btn-icon"
          onClick={onClose}
          title="Close panel"
        >
          <X size={15} />
        </button>
      </div>

      {/* Summary KPI strip */}
      <div className="audit-kpi-strip">
        <div className="audit-kpi">
          <span className="audit-kpi-val">{stats?.master_count ?? masterNodes.length}</span>
          <span className="audit-kpi-label">Entities</span>
        </div>
        <div className="audit-kpi">
          <span className="audit-kpi-val">{stats?.event_count ?? eventRows.length}</span>
          <span className="audit-kpi-label">Operations</span>
        </div>
        <div className="audit-kpi">
          <span className="audit-kpi-val">{stats?.mapped_facility_count ?? 0}</span>
          <span className="audit-kpi-label">Mapped Sites</span>
        </div>
        <div className="audit-kpi">
          <span
            className="audit-kpi-val"
            style={{
              color: gaps.length > 0 ? "var(--state-inferred)" : "var(--state-verified)",
            }}
          >
            {gaps.length}
          </span>
          <span className="audit-kpi-label">Gaps</span>
        </div>
      </div>

      {/* Sub-tabs */}
      <div className="map-overlay-controls">
        <div className="filter-strip">
          <button
            type="button"
            className={`filter-chip ${tab === "gaps" ? "active" : ""}`}
            onClick={() => setTab("gaps")}
          >
            <AlertTriangle size={12} color="var(--state-inferred)" />
            <span>Visibility Gaps ({gaps.length})</span>
          </button>
          <button
            type="button"
            className={`filter-chip ${tab === "events" ? "active" : ""}`}
            onClick={() => setTab("events")}
          >
            <Layers size={12} color="var(--node-activity)" />
            <span>Operations Log ({eventRows.length})</span>
          </button>
          <button
            type="button"
            className={`filter-chip ${tab === "master" ? "active" : ""}`}
            onClick={() => setTab("master")}
          >
            <Database size={12} color="var(--node-facility)" />
            <span>Network Registry ({masterNodes.length})</span>
          </button>
        </div>
      </div>

      <div className="drawer-body">
        {tab === "gaps" && (
          <>
            {gaps.length === 0 ? (
              <div className="section-card" style={{ textAlign: "center", padding: 20 }}>
                <CheckCircle2 size={22} color="var(--state-verified)" />
                <div style={{ marginTop: 8, fontSize: 13, fontWeight: 600 }}>
                  Full Operational Visibility Verified
                </div>
                <div style={{ marginTop: 4, fontSize: 12, color: "var(--text-muted)" }}>
                  All visible facilities, partners, and operational events have complete locations, timestamps, and actors.
                </div>
              </div>
            ) : (
              gaps.map((gap, i) => {
                const targetNode = nodeById.get(gap.entity_id);
                return (
                  <button
                    key={`${gap.entity_id}-${gap.gap_type}-${i}`}
                    type="button"
                    className="connection-btn"
                    style={{ alignItems: "flex-start", flexDirection: "column", gap: 5 }}
                    disabled={!targetNode}
                    onClick={() => targetNode && onSelectNode(targetNode)}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        width: "100%",
                        gap: 8,
                      }}
                    >
                      <span className="connection-name">{gap.entity_label}</span>
                      <div style={{ display: "flex", gap: 4 }}>
                        {gap.missing_dimensions.map((dim) => (
                          <span key={dim} className="pill-badge pill-inferred">
                            {dim}
                          </span>
                        ))}
                        <span className="pill-badge">{gap.entity_type}</span>
                      </div>
                    </div>
                    <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                      {gap.message}
                    </span>
                  </button>
                );
              })
            )}
          </>
        )}

        {tab === "events" && (
          <>
            {eventRows.map(({ node, why, what, where, when, who }) => (
              <button
                key={node.id}
                type="button"
                className="connection-btn"
                style={{ flexDirection: "column", alignItems: "stretch", gap: 6 }}
                onClick={() => onSelectNode(node)}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                  }}
                >
                  <span className="connection-name">{formatOperationalNodeLabel(node)}</span>
                  <span className="pill-badge">{why}</span>
                </div>
                <div className="gs1-mini-grid">
                  <span><strong>Item:</strong> {what}</span>
                  <span><strong>Site:</strong> {where}</span>
                  <span><strong>Date:</strong> {when}</span>
                  <span><strong>Partner:</strong> {who}</span>
                </div>
              </button>
            ))}
          </>
        )}

        {tab === "master" && (
          <>
            {masterNodes.map((n) => (
              <button
                key={n.id}
                type="button"
                className="connection-btn"
                onClick={() => onSelectNode(n)}
              >
                <div className="connection-meta">
                  <span
                    className="dot"
                    style={{ backgroundColor: NODE_META[n.node_type].color }}
                  />
                  <span className="connection-name">{formatOperationalNodeLabel(n)}</span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  {(n.node_type === "Facility" || n.coordinates !== null) && (
                    <span
                      className={`pill-badge ${
                        n.coordinates ? "pill-verified" : "pill-inferred"
                      }`}
                    >
                      {n.coordinates ? "Mapped" : "No Coords"}
                    </span>
                  )}
                  <span className="connection-rel">{n.node_type}</span>
                </div>
              </button>
            ))}
          </>
        )}
      </div>
    </aside>
  );
}
