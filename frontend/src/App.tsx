import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Upload } from "lucide-react";
import {
  deleteDataset,
  fetchDatasets,
  fetchGraph,
  seedSampleDataset,
  traceNode,
} from "./domain/api";
import type {
  CanonicalGraphResponse,
  DatasetSummary,
  GraphLayoutName,
  GraphNode,
  NodeType,
  SelectedEntity,
  ThemeMode,
  TraceResponse,
  UploadResponse,
} from "./domain/types";
import { ALL_NODE_TYPES } from "./domain/types";
import { GraphCanvas, type GraphCanvasHandle } from "./graph/GraphCanvas";
import { TopBar } from "./components/TopBar";
import { InspectorDrawer } from "./components/InspectorDrawer";
import { UploadModal } from "./components/UploadModal";
import { CanvasControls } from "./components/LegendBar";
import { MapOverlayPanel } from "./map/MapOverlayPanel";
import { AuditPanel } from "./components/AuditPanel";

export function App() {
  const graphRef = useRef<GraphCanvasHandle | null>(null);

  const [theme, setTheme] = useState<ThemeMode>("dark");
  const [layoutName, setLayoutName] = useState<GraphLayoutName>("dagre-lr");
  const [showEdgeLabels, setShowEdgeLabels] = useState(false);
  const [zoomPercent, setZoomPercent] = useState(100);

  const [mapOpen, setMapOpen] = useState(false);
  const [mapExpanded, setMapExpanded] = useState(false);
  const [auditOpen, setAuditOpen] = useState(false);

  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [activeDatasetId, setActiveDatasetId] = useState<string | null>(null);
  const [graphData, setGraphData] = useState<CanonicalGraphResponse | null>(null);

  const [activeNodeTypes, setActiveNodeTypes] = useState<Set<NodeType>>(
    () => new Set(ALL_NODE_TYPES),
  );
  const [searchQuery, setSearchQuery] = useState("");
  const [selected, setSelected] = useState<SelectedEntity | null>(null);
  const [trace, setTrace] = useState<TraceResponse | null>(null);
  const [traceLoading, setTraceLoading] = useState(false);

  const [uploadOpen, setUploadOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  const loadWorkspace = useCallback(async (targetDatasetId?: string | null) => {
    setLoading(true);
    setError(null);
    try {
      const dsList = await fetchDatasets();
      setDatasets(dsList);

      const resolvedId =
        targetDatasetId !== undefined
          ? targetDatasetId
          : dsList.length > 0
            ? dsList[0].dataset_id
            : null;
      setActiveDatasetId(resolvedId);

      const graph = await fetchGraph({ datasetId: resolvedId });
      setGraphData(graph);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load supply chain graph",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  const handleSelectDataset = async (datasetId: string | null) => {
    setSelected(null);
    setTrace(null);
    setActiveDatasetId(datasetId);
    setLoading(true);
    setError(null);
    try {
      const graph = await fetchGraph({ datasetId });
      setGraphData(graph);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to switch dataset");
    } finally {
      setLoading(false);
    }
  };

  const handleToggleNodeType = (nt: NodeType) => {
    setActiveNodeTypes((prev) => {
      const next = new Set(prev);
      if (next.has(nt)) {
        if (next.size > 1) next.delete(nt);
      } else {
        next.add(nt);
      }
      return next;
    });
  };

  const visibleGraph = useMemo(() => {
    if (!graphData) {
      return { nodes: [], edges: [] };
    }
    const visibleNodes = graphData.nodes.filter((n) =>
      activeNodeTypes.has(n.node_type),
    );
    const visibleIds = new Set(visibleNodes.map((n) => n.id));
    const visibleEdges = graphData.edges.filter(
      (e) => visibleIds.has(e.source_id) && visibleIds.has(e.target_id),
    );
    return { nodes: visibleNodes, edges: visibleEdges };
  }, [graphData, activeNodeTypes]);

  const handleSelectEntity = useCallback((entity: SelectedEntity | null) => {
    setSelected(entity);
    if (!entity) {
      setTrace(null);
    }
  }, []);

  const handleJumpToNode = useCallback((node: GraphNode) => {
    setSelected({ kind: "node", node });
    setTrace(null);
    graphRef.current?.focusNode(node.id);
  }, []);

  const handleTrace = async (
    nodeId: string,
    direction: "upstream" | "downstream" | "both",
  ) => {
    setTraceLoading(true);
    try {
      const res = await traceNode(nodeId, direction, activeDatasetId);
      setTrace(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Trace query failed");
    } finally {
      setTraceLoading(false);
    }
  };

  const handleUploadSuccess = async (res: UploadResponse) => {
    setSelected(null);
    setTrace(null);
    await loadWorkspace(res.dataset_id);
  };

  const handleDeleteDataset = async (datasetId: string) => {
    if (!window.confirm(`Delete dataset '${datasetId}' from Neo4j?`)) return;
    setSelected(null);
    setTrace(null);
    setLoading(true);
    setError(null);
    try {
      await deleteDataset(datasetId);
      await loadWorkspace(undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete dataset");
      setLoading(false);
    }
  };

  const handleQuickSeed = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await seedSampleDataset("laptop_gs1_linked");
      await loadWorkspace(res.dataset_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to seed sample");
      setLoading(false);
    }
  };

  const isEmpty = !loading && (graphData?.nodes.length ?? 0) === 0;
  const gaps = graphData?.gaps ?? [];

  return (
    <div className="app-shell">
      <TopBar
        datasets={datasets}
        activeDatasetId={activeDatasetId}
        onSelectDataset={(id) => void handleSelectDataset(id)}
        onDeleteDataset={(id) => void handleDeleteDataset(id)}
        onOpenUpload={() => setUploadOpen(true)}
        activeNodeTypes={activeNodeTypes}
        onToggleNodeType={handleToggleNodeType}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        layoutName={layoutName}
        onLayoutChange={setLayoutName}
        showEdgeLabels={showEdgeLabels}
        onToggleEdgeLabels={() => setShowEdgeLabels((v) => !v)}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
        nodeCount={visibleGraph.nodes.length}
        edgeCount={visibleGraph.edges.length}
        gapCount={gaps.length}
        auditOpen={auditOpen}
        onToggleAudit={() => setAuditOpen((v) => !v)}
        mapOpen={mapOpen}
        onToggleMap={() => setMapOpen((v) => !v)}
      />

      {/* Full-bleed background Knowledge Graph canvas */}
      <main className="canvas-stage">
        <GraphCanvas
          ref={graphRef}
          nodes={visibleGraph.nodes}
          edges={visibleGraph.edges}
          theme={theme}
          layoutName={layoutName}
          showEdgeLabels={showEdgeLabels}
          selected={selected}
          trace={trace}
          searchQuery={searchQuery}
          onSelect={handleSelectEntity}
          onZoomChange={setZoomPercent}
        />

        {isEmpty && (
          <div className="center-overlay">
            <div className="empty-card">
              <Upload size={28} color="var(--accent-primary)" />
              <h2>No Supply Chain Data Loaded</h2>
              <p>
                Upload linked Master Data + GS1 Event Data (CSV/Excel) or load
                the sample dataset to trace entities and audit missing gaps.
              </p>
              <div style={{ display: "flex", justifyContent: "center", gap: 10 }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => setUploadOpen(true)}
                >
                  Upload Datasets
                </button>
                <button
                  type="button"
                  className="btn btn-surface"
                  onClick={() => void handleQuickSeed()}
                >
                  Load GS1 Sample
                </button>
              </div>
            </div>
          </div>
        )}
      </main>

      {!isEmpty && (
        <CanvasControls
          zoomPercent={zoomPercent}
          onZoomIn={() => graphRef.current?.zoomIn()}
          onZoomOut={() => graphRef.current?.zoomOut()}
          onFit={() => graphRef.current?.fit()}
          onRelayout={() => graphRef.current?.runLayout()}
          hasActiveFocus={Boolean(selected || trace || searchQuery.trim())}
          onResetFocus={() => {
            setSelected(null);
            setTrace(null);
            setSearchQuery("");
          }}
          unmappedCount={graphData?.stats.unmapped_facility_count ?? 0}
        />
      )}

      {/* Left-side Floating GS1 Traceability & Missing Data Gaps Panel */}
      {auditOpen && (
        <AuditPanel
          nodes={visibleGraph.nodes}
          edges={visibleGraph.edges}
          stats={graphData?.stats ?? null}
          gaps={gaps}
          onClose={() => setAuditOpen(false)}
          onSelectNode={handleJumpToNode}
        />
      )}

      {/* Floating right-side Map Overlay Panel when Map button is clicked */}
      {mapOpen && (
        <MapOverlayPanel
          nodes={visibleGraph.nodes}
          edges={visibleGraph.edges}
          theme={theme}
          selected={selected}
          trace={trace}
          expanded={mapExpanded}
          onToggleExpand={() => setMapExpanded((v) => !v)}
          onClose={() => setMapOpen(false)}
          onSelectNode={handleJumpToNode}
        />
      )}

      {/* Right-side Slide-over Inspector Drawer */}
      {selected && (
        <InspectorDrawer
          selected={selected}
          nodes={visibleGraph.nodes}
          edges={visibleGraph.edges}
          gaps={gaps}
          trace={trace}
          traceLoading={traceLoading}
          mapOpen={mapOpen}
          mapExpanded={mapExpanded}
          onClose={() => {
            setSelected(null);
            setTrace(null);
          }}
          onSelectNode={handleJumpToNode}
          onTrace={(id, dir) => void handleTrace(id, dir)}
          onClearTrace={() => setTrace(null)}
        />
      )}

      {uploadOpen && (
        <UploadModal
          onClose={() => setUploadOpen(false)}
          onSuccess={(res) => void handleUploadSuccess(res)}
        />
      )}

      {(loading || error) && (
        <div
          className="toast-banner"
          style={
            error
              ? { borderColor: "var(--state-unknown)", color: "var(--state-unknown)" }
              : undefined
          }
        >
          <span>{error ? error : "Loading canonical graph from Neo4j..."}</span>
        </div>
      )}
    </div>
  );
}

export default App;
