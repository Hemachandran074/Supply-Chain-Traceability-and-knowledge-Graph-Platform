import { useState } from "react";
import {
  ArrowDownRight,
  ArrowLeft,
  ArrowRight,
  ArrowUpLeft,
  Building2,
  Check,
  Copy,
  Factory,
  GitBranch,
  Layers,
  MapPin,
  Package,
  Truck,
  X,
} from "lucide-react";
import type {
  GraphEdge,
  GraphNode,
  NodeType,
  SelectedEntity,
  TraceResponse,
} from "../domain/types";
import { NODE_META } from "../domain/types";

interface InspectorDrawerProps {
  selected: SelectedEntity;
  nodes: GraphNode[];
  edges: GraphEdge[];
  trace: TraceResponse | null;
  traceLoading: boolean;
  mapOpen: boolean;
  mapExpanded: boolean;
  onClose: () => void;
  onSelectNode: (node: GraphNode) => void;
  onTrace: (nodeId: string, direction: "upstream" | "downstream" | "both") => void;
  onClearTrace: () => void;
}

function renderNodeIcon(nodeType: NodeType, color: string) {
  const props = { size: 17, color };
  switch (nodeType) {
    case "Organization":
      return <Building2 {...props} />;
    case "Facility":
      return <MapPin {...props} />;
    case "Material":
      return <Layers {...props} />;
    case "Product":
      return <Package {...props} />;
    case "Shipment":
      return <Truck {...props} />;
    case "ActivityEvent":
      return <Factory {...props} />;
  }
}

function confidenceClass(confidence: string): string {
  if (confidence === "verified") return "pill-badge pill-verified";
  if (confidence === "inferred") return "pill-badge pill-inferred";
  return "pill-badge pill-unknown";
}

export function InspectorDrawer({
  selected,
  nodes,
  edges,
  trace,
  traceLoading,
  mapOpen,
  mapExpanded,
  onClose,
  onSelectNode,
  onTrace,
  onClearTrace,
}: InspectorDrawerProps) {
  const [copied, setCopied] = useState(false);

  const entity = selected.kind === "node" ? selected.node : selected.edge;
  const prov = entity.provenance;

  const handleCopyId = async () => {
    try {
      await navigator.clipboard.writeText(entity.id);
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      // ignore clipboard permissions error
    }
  };

  const nodeLookup = new Map(nodes.map((n) => [n.id, n]));

  const connections =
    selected.kind === "node"
      ? edges
          .filter(
            (e) =>
              e.source_id === selected.node.id || e.target_id === selected.node.id,
          )
          .map((e) => {
            const isOutgoing = e.source_id === selected.node.id;
            const peerId = isOutgoing ? e.target_id : e.source_id;
            return {
              edge: e,
              isOutgoing,
              peer: nodeLookup.get(peerId) ?? null,
            };
          })
      : [];

  const propertyEntries = Object.entries(entity.properties).filter(
    ([, v]) => v !== null && v !== undefined && v !== "",
  );

  const badgeColor =
    selected.kind === "node"
      ? NODE_META[selected.node.node_type].color
      : "var(--accent-primary)";
  const badgeTint =
    selected.kind === "node"
      ? NODE_META[selected.node.node_type].tint
      : "var(--accent-soft)";

  const drawerPositionClass = mapOpen
    ? mapExpanded
      ? "inspector-drawer beside-map-expanded"
      : "inspector-drawer beside-map"
    : "inspector-drawer";

  return (
    <aside className={drawerPositionClass} aria-label="Entity inspector">
      <div className="drawer-header">
        <div className="drawer-title-wrap">
          <div
            className="drawer-icon-badge"
            style={{ background: badgeTint }}
          >
            {selected.kind === "node" ? (
              renderNodeIcon(selected.node.node_type, badgeColor)
            ) : (
              <GitBranch size={16} color={badgeColor} />
            )}
          </div>
          <div>
            <h2 className="drawer-title">
              {selected.kind === "node"
                ? selected.node.label
                : selected.edge.label ?? selected.edge.edge_type}
            </h2>
            <p className="drawer-subtitle">
              {selected.kind === "node"
                ? selected.node.activity_type
                  ? `${NODE_META[selected.node.node_type].label} · ${selected.node.activity_type}`
                  : NODE_META[selected.node.node_type].label
                : `Relationship · ${selected.edge.edge_type}`}
            </p>
          </div>
        </div>

        <button
          type="button"
          className="btn btn-icon"
          onClick={onClose}
          aria-label="Close inspector"
        >
          <X size={15} />
        </button>
      </div>

      <div className="drawer-body">
        {/* Provenance & Completeness Badges */}
        <div className="badge-row">
          <span className={confidenceClass(prov.confidence)}>
            {prov.confidence}
          </span>
          <span className="pill-badge">
            {prov.completeness.replace(/_/g, " ")}
          </span>
          {selected.kind === "node" &&
            selected.node.node_type === "Facility" &&
            !selected.node.coordinates && (
              <span className="pill-badge pill-unknown">Unmapped</span>
            )}
        </div>

        {/* Technical Identifier & Source */}
        <div className="section-card">
          <div className="section-label">
            <span>Technical Identifier</span>
            <button
              type="button"
              className="btn"
              style={{ height: 22, padding: "0 7px", fontSize: 11 }}
              onClick={handleCopyId}
            >
              {copied ? <Check size={11} /> : <Copy size={11} />}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
          </div>
          <div className="mono-box">{entity.id}</div>
          <div
            style={{
              marginTop: 8,
              fontSize: 11.5,
              color: "var(--text-muted)",
              display: "flex",
              justifyContent: "space-between",
              gap: 8,
            }}
          >
            <span>Source: {prov.source ?? "Unspecified"}</span>
            {prov.source_row ? <span>Row #{prov.source_row}</span> : null}
          </div>
          {prov.notes && (
            <p
              style={{
                margin: "8px 0 0",
                fontSize: 11.5,
                color: "var(--text-secondary)",
                lineHeight: 1.45,
              }}
            >
              {prov.notes}
            </p>
          )}
        </div>

        {/* Traceability Actions (when a node is selected) */}
        {selected.kind === "node" && (
          <div className="section-card">
            <div className="section-label">
              <span>End-to-End Traceability</span>
              {trace && (
                <button
                  type="button"
                  className="btn"
                  style={{ height: 20, padding: "0 6px", fontSize: 10.5 }}
                  onClick={onClearTrace}
                >
                  Clear
                </button>
              )}
            </div>
            <div className="trace-actions">
              <button
                type="button"
                className="btn"
                disabled={traceLoading}
                onClick={() => onTrace(selected.node.id, "upstream")}
              >
                <ArrowUpLeft size={13} />
                <span>Upstream</span>
              </button>
              <button
                type="button"
                className="btn"
                disabled={traceLoading}
                onClick={() => onTrace(selected.node.id, "downstream")}
              >
                <ArrowDownRight size={13} />
                <span>Downstream</span>
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={traceLoading}
                onClick={() => onTrace(selected.node.id, "both")}
              >
                <GitBranch size={13} />
                <span>Full Chain</span>
              </button>
            </div>
            {trace && trace.root_node_id === selected.node.id && (
              <div
                style={{
                  marginTop: 8,
                  fontSize: 11.5,
                  color: "var(--text-muted)",
                }}
              >
                Highlighted {trace.upstream_node_ids.length} upstream ·{" "}
                {trace.downstream_node_ids.length} downstream entities
              </div>
            )}
          </div>
        )}

        {/* Properties */}
        <div className="section-card">
          <div className="section-label">
            <span>Properties ({propertyEntries.length})</span>
          </div>
          {propertyEntries.length === 0 ? (
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              No extra attributes recorded.
            </div>
          ) : (
            propertyEntries.map(([key, value]) => (
              <div key={key} className="prop-row">
                <span className="prop-key">{key}</span>
                <span className="prop-val">{String(value)}</span>
              </div>
            ))
          )}
        </div>

        {/* Connections */}
        {selected.kind === "node" && (
          <div className="section-card">
            <div className="section-label">
              <span>Connections ({connections.length})</span>
            </div>
            {connections.length === 0 ? (
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                No visible connections under current filters.
              </div>
            ) : (
              connections.map(({ edge, isOutgoing, peer }) => (
                <button
                  key={edge.id}
                  type="button"
                  className="connection-btn"
                  disabled={!peer}
                  onClick={() => peer && onSelectNode(peer)}
                >
                  <div className="connection-meta">
                    {isOutgoing ? (
                      <ArrowRight size={13} color="var(--accent-primary)" />
                    ) : (
                      <ArrowLeft size={13} color="var(--state-verified)" />
                    )}
                    {peer && (
                      <span
                        className="dot"
                        style={{
                          backgroundColor: NODE_META[peer.node_type].color,
                        }}
                      />
                    )}
                    <span className="connection-name">
                      {peer ? peer.label : isOutgoing ? edge.target_id : edge.source_id}
                    </span>
                  </div>
                  <span className="connection-rel">{edge.edge_type}</span>
                </button>
              ))
            )}
          </div>
        )}

        {/* Edge endpoints quick jump */}
        {selected.kind === "edge" && (
          <div className="section-card">
            <div className="section-label">
              <span>Endpoints</span>
            </div>
            {[selected.edge.source_id, selected.edge.target_id].map((id, idx) => {
              const endpoint = nodeLookup.get(id);
              return (
                <button
                  key={id}
                  type="button"
                  className="connection-btn"
                  disabled={!endpoint}
                  onClick={() => endpoint && onSelectNode(endpoint)}
                >
                  <div className="connection-meta">
                    {idx === 0 ? (
                      <ArrowRight size={13} color="var(--text-muted)" />
                    ) : (
                      <ArrowDownRight size={13} color="var(--accent-primary)" />
                    )}
                    <span className="connection-name">
                      {endpoint ? endpoint.label : id}
                    </span>
                  </div>
                  <span className="connection-rel">
                    {idx === 0 ? "SOURCE" : "TARGET"}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </aside>
  );
}
