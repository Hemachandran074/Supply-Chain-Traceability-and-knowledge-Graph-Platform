import {
  AlertTriangle,
  Map as MapIcon,
  Moon,
  Search,
  Sun,
  Tag,
  Trash2,
  Upload,
} from "lucide-react";
import type {
  DatasetSummary,
  GraphLayoutName,
  NodeType,
  ThemeMode,
} from "../domain/types";
import { ALL_NODE_TYPES, NODE_META } from "../domain/types";

interface TopBarProps {
  datasets: DatasetSummary[];
  activeDatasetId: string | null;
  onSelectDataset: (datasetId: string | null) => void;
  onDeleteDataset: (datasetId: string) => void;
  onOpenUpload: () => void;
  highlightedNodeTypes: Set<NodeType>;
  onToggleNodeType: (nodeType: NodeType) => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  layoutName: GraphLayoutName;
  onLayoutChange: (layout: GraphLayoutName) => void;
  showEdgeLabels: boolean;
  onToggleEdgeLabels: () => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  nodeCount: number;
  edgeCount: number;
  gapCount: number;
  auditOpen: boolean;
  onToggleAudit: () => void;
  mapOpen: boolean;
  onToggleMap: () => void;
}

export function TopBar({
  datasets,
  activeDatasetId,
  onSelectDataset,
  onDeleteDataset,
  onOpenUpload,
  highlightedNodeTypes,
  onToggleNodeType,
  searchQuery,
  onSearchChange,
  layoutName,
  onLayoutChange,
  showEdgeLabels,
  onToggleEdgeLabels,
  theme,
  onToggleTheme,
  nodeCount,
  edgeCount,
  gapCount,
  auditOpen,
  onToggleAudit,
  mapOpen,
  onToggleMap,
}: TopBarProps) {
  return (
    <header className="top-bar">
      {/* Top-Left: Upload section */}
      <div className="floating-pill">
        <button
          type="button"
          className="btn btn-surface"
          onClick={onOpenUpload}
          title="Upload CSV or Excel supply chain dataset"
        >
          <Upload size={14} />
          <span>Upload</span>
        </button>

        <select
          className="select-control"
          aria-label="Dataset selector"
          value={activeDatasetId ?? ""}
          onChange={(e) => onSelectDataset(e.target.value || null)}
        >
          <option value="">All ({datasets.length})</option>
          {datasets.map((ds) => (
            <option key={ds.dataset_id} value={ds.dataset_id}>
              {ds.dataset_id} ({ds.node_count}n)
            </option>
          ))}
        </select>

        {activeDatasetId && (
          <button
            type="button"
            className="btn btn-icon"
            onClick={() => onDeleteDataset(activeDatasetId)}
            title={`Delete dataset '${activeDatasetId}' from Neo4j`}
            aria-label={`Delete dataset ${activeDatasetId}`}
            style={{ color: "var(--state-unknown)" }}
          >
            <Trash2 size={14} />
          </button>
        )}
      </div>

      {/* Top-Center: Excalidraw-inspired compact floating toolbar + subtle helper hint */}
      <div className="center-stack">
        <div className="floating-pill top-center-bar">
          <div className="filter-strip" aria-label="Highlight node types">
            {ALL_NODE_TYPES.map((nt) => {
              const meta = NODE_META[nt];
              const isHighlighted = highlightedNodeTypes.has(nt);
              const anyHighlighted = highlightedNodeTypes.size > 0;
              return (
                <button
                  key={nt}
                  type="button"
                  className={`filter-chip ${isHighlighted ? "active" : ""}`}
                  style={
                    anyHighlighted && !isHighlighted
                      ? { opacity: 0.45 }
                      : undefined
                  }
                  onClick={() => onToggleNodeType(nt)}
                  title={
                    isHighlighted
                      ? `Clear ${meta.plural} highlight`
                      : `Highlight ${meta.plural}`
                  }
                >
                  <span
                    className="dot"
                    style={{
                      backgroundColor: meta.color,
                      boxShadow: isHighlighted
                        ? `0 0 0 2px ${meta.color}44`
                        : undefined,
                    }}
                  />
                  <span>{meta.plural}</span>
                </button>
              );
            })}
          </div>

          <div className="divider-v" />

          <div className="toolbar-group">
            <div className="search-box">
              <Search size={13} />
              <input
                type="text"
                className="text-input"
                placeholder="Search..."
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
              />
            </div>

            <select
              className="select-control"
              aria-label="Graph layout"
              value={layoutName}
              onChange={(e) =>
                onLayoutChange(e.target.value as GraphLayoutName)
              }
            >
              <option value="dagre-lr">Flow (L → R)</option>
              <option value="dagre-tb">Flow (Top ↓)</option>
              <option value="cose">Force (Spaced)</option>
              <option value="concentric">Radial</option>
            </select>

            <button
              type="button"
              className={`btn btn-icon ${showEdgeLabels ? "active" : ""}`}
              onClick={onToggleEdgeLabels}
              title={
                showEdgeLabels
                  ? "Hide default edge labels"
                  : "Show all edge labels"
              }
            >
              <Tag size={14} />
            </button>
          </div>

          <div className="divider-v" />

          <span className="counter-badge">
            {nodeCount}n · {edgeCount}e
          </span>
        </div>

        <div className="canvas-hint">
          Click any node or edge to inspect · Hover edge to reveal relationship ·{" "}
          <kbd>Scroll</kbd> to zoom
        </div>
      </div>

      {/* Top-Right: Theme + Gaps Audit + Map Overlay Toggle */}
      <div className="floating-pill">
        <button
          type="button"
          className="btn btn-icon"
          onClick={onToggleTheme}
          title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
          aria-label="Toggle theme"
        >
          {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
        </button>

        <button
          type="button"
          className={`btn ${auditOpen ? "active" : "btn-surface"}`}
          onClick={onToggleAudit}
          title="View Operational Event Log & Visibility Gaps"
          aria-label="Toggle Visibility & Gap Audit"
        >
          <AlertTriangle
            size={13}
            color={gapCount > 0 ? "var(--state-inferred)" : "var(--state-verified)"}
          />
          <span>{gapCount > 0 ? `${gapCount} Gaps` : "Audit"}</span>
        </button>

        <button
          type="button"
          className={`btn ${mapOpen ? "btn-primary" : "btn-surface"}`}
          onClick={onToggleMap}
          title="Open Geographic Map overlay panel"
          aria-label="Toggle Geographic Map"
        >
          <MapIcon size={14} />
          <span>Map</span>
        </button>
      </div>
    </header>
  );
}
