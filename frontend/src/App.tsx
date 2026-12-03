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
import { GraphCanvas, type GraphCanvasHandle } from "./graph/GraphCanvas";
import { TopBar } from "./components/TopBar";
import { InspectorDrawer } from "./components/InspectorDrawer";
import { UploadModal } from "./components/UploadModal";
import { CanvasControls } from "./components/LegendBar";
import { MapOverlayPanel } from "./map/MapOverlayPanel";
import { AuditPanel } from "./components/AuditPanel";
import { ChatPanel } from "./components/ChatPanel";

export function App() {
  const graphRef = useRef<GraphCanvasHandle | null>(null);

  const [theme, setTheme] = useState<ThemeMode>("dark");
  const [layoutName, setLayoutName] = useState<GraphLayoutName>("dagre-lr");
  const [showEdgeLabels, setShowEdgeLabels] = useState(false);
  const [zoomPercent, setZoomPercent] = useState(100);

  const [mapOpen, setMapOpen] = useState(false);
  const [mapExpanded, setMapExpanded] = useState(false);
  const [auditOpen, setAuditOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);

  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [activeDatasetId, setActiveDatasetId] = useState<string | null>(null);
  const [graphData, setGraphData] = useState<CanonicalGraphResponse | null>(null);

  const [highlightedNodeTypes, setHighlightedNodeTypes] = useState<Set<NodeType>>(
    () => new Set(),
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
    setHighlightedNodeTypes((prev) => {
      const next = new Set(prev);
      if (next.has(nt)) {
        next.delete(nt);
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
    return { nodes: graphData.nodes, edges: graphData.edges };
  }, [graphData]);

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
        highlightedNodeTypes={highlightedNodeTypes}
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
        onToggleAudit={() =>
          setAuditOpen((v) => {
            const next = !v;
            if (next) setChatOpen(false);
            return next;
          })
        }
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
          highlightedNodeTypes={highlightedNodeTypes}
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
                Upload linked Entity &amp; Activity datasets (CSV, Excel, JSON) or
                GS1 EPCIS 2.0 (.jsonld) files to map operational visibility across
                your network.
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
                  Load Laptop Chain Sample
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
          hasActiveFocus={Boolean(
            selected ||
              trace ||
              searchQuery.trim() ||
              highlightedNodeTypes.size > 0,
          )}
          onResetFocus={() => {
            setSelected(null);
            setTrace(null);
            setSearchQuery("");
            setHighlightedNodeTypes(new Set());
          }}
          unmappedCount={graphData?.stats.unmapped_facility_count ?? 0}
          chatOpen={chatOpen}
          onToggleChat={() =>
            setChatOpen((v) => {
              const next = !v;
              if (next) setAuditOpen(false);
              return next;
            })
          }
        />
      )}

      {/* Left-side Floating Graph Intelligence Chatbot */}
      <ChatPanel
        open={chatOpen}
        datasetId={activeDatasetId}
        selectedNodeLabel={selected?.kind === "node" ? selected.node.label : null}
        selectedNodeId={selected?.kind === "node" ? selected.node.id : null}
        onClose={() => setChatOpen(false)}
        onFocusNode={(nodeId) => {
          const target =
            visibleGraph.nodes.find((n) => n.id === nodeId) ??
            graphData?.nodes.find((n) => n.id === nodeId);
          if (target) {
            handleJumpToNode(target);
          } else {
            graphRef.current?.focusNode(nodeId);
          }
        }}
        onHighlightNodes={(nodeIds) => {
          if (nodeIds.length === 0) return;
          const idSet = new Set(nodeIds);
          const edgeIds = visibleGraph.edges
            .filter((e) => idSet.has(e.source_id) && idSet.has(e.target_id))
            .map((e) => e.id);
          setTrace({
            root_node_id: nodeIds[0],
            direction: "both",
            max_depth: 1,
            node_ids: nodeIds,
            edge_ids: edgeIds,
            upstream_node_ids: [],
            downstream_node_ids: [],
          });
          if (nodeIds.length === 1) {
            const single =
              visibleGraph.nodes.find((n) => n.id === nodeIds[0]) ??
              graphData?.nodes.find((n) => n.id === nodeIds[0]);
            if (single) handleJumpToNode(single);
          } else {
            graphRef.current?.fit();
          }
        }}
      />

      {/* Left-side Floating Operational Visibility & Gap Audit Panel */}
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
          highlightedNodeTypes={highlightedNodeTypes}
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
