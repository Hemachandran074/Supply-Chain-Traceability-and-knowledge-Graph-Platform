import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import cytoscape, { type Core, type LayoutOptions } from "cytoscape";
import cytoscapeDagre from "cytoscape-dagre";
import type {
  GraphEdge,
  GraphLayoutName,
  GraphNode,
  NodeType,
  SelectedEntity,
  ThemeMode,
  TraceResponse,
} from "../domain/types";
import {
  formatOperationalEdgeLabel,
  formatOperationalNodeLabel,
} from "../domain/operationalLabels";
import { NODE_META } from "../domain/types";
import { getNodeIconUri } from "./nodeIcons";

cytoscape.use(cytoscapeDagre);

export interface GraphCanvasHandle {
  zoomIn: () => void;
  zoomOut: () => void;
  fit: () => void;
  runLayout: (layoutName?: GraphLayoutName) => void;
  focusNode: (nodeId: string) => void;
}

interface GraphCanvasProps {
  nodes: GraphNode[];
  edges: GraphEdge[];
  theme: ThemeMode;
  layoutName: GraphLayoutName;
  showEdgeLabels: boolean;
  highlightedNodeTypes: Set<NodeType>;
  selected: SelectedEntity | null;
  trace: TraceResponse | null;
  searchQuery: string;
  onSelect: (entity: SelectedEntity | null) => void;
  onZoomChange?: (zoomPercent: number) => void;
}

function buildLayoutOptions(
  name: GraphLayoutName,
  nodeCount: number,
): LayoutOptions {
  const animate = nodeCount <= 200;
  if (name === "dagre-lr" || name === "dagre-tb") {
    return {
      name: "dagre",
      rankDir: name === "dagre-lr" ? "LR" : "TB",
      nodeSep: nodeCount > 200 ? 45 : 88,
      rankSep: nodeCount > 200 ? 90 : 165,
      edgeSep: 32,
      ranker: "network-simplex",
      padding: 60,
      animate,
      animationDuration: animate ? 300 : 0,
    } as unknown as LayoutOptions;
  }
  if (name === "concentric") {
    return {
      name: "concentric",
      minNodeSpacing: nodeCount > 200 ? 60 : 115,
      padding: 60,
      animate,
      animationDuration: animate ? 300 : 0,
    };
  }
  return {
    name: "cose",
    idealEdgeLength: nodeCount > 200 ? 120 : 220,
    nodeRepulsion: nodeCount > 200 ? 14000 : 34000,
    nodeOverlap: 40,
    componentSpacing: 100,
    edgeElasticity: 120,
    gravity: 0.25,
    numIter: nodeCount > 200 ? 400 : 1200,
    padding: 60,
    animate,
    animationDuration: animate ? 320 : 0,
  } as LayoutOptions;
}

export const GraphCanvas = forwardRef<GraphCanvasHandle, GraphCanvasProps>(
  function GraphCanvas(
    {
      nodes,
      edges,
      theme,
      layoutName,
      showEdgeLabels,
      highlightedNodeTypes,
      selected,
      trace,
      searchQuery,
      onSelect,
      onZoomChange,
    },
    ref,
  ) {
    const containerRef = useRef<HTMLDivElement | null>(null);
    const cyRef = useRef<Core | null>(null);
    const nodesRef = useRef(nodes);
    const edgesRef = useRef(edges);
    nodesRef.current = nodes;
    edgesRef.current = edges;

    useImperativeHandle(ref, () => ({
      zoomIn: () => {
        const cy = cyRef.current;
        if (!cy) return;
        cy.zoom({
          level: Math.min(cy.zoom() * 1.2, 2.8),
          renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 },
        });
      },
      zoomOut: () => {
        const cy = cyRef.current;
        if (!cy) return;
        cy.zoom({
          level: Math.max(cy.zoom() * 0.82, 0.2),
          renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 },
        });
      },
      fit: () => {
        cyRef.current?.fit(undefined, 72);
      },
      runLayout: (override) => {
        const cy = cyRef.current;
        if (!cy || cy.nodes().length === 0) return;
        cy.layout(
          buildLayoutOptions(override ?? layoutName, cy.nodes().length),
        ).run();
      },
      focusNode: (nodeId: string) => {
        const cy = cyRef.current;
        if (!cy) return;
        const target = cy.getElementById(nodeId);
        if (target.length > 0) {
          cy.animate({
            center: { eles: target },
            zoom: Math.max(cy.zoom(), 0.95),
            duration: 280,
          });
        }
      },
    }));

    // Initialize Cytoscape instance once
    useEffect(() => {
      if (!containerRef.current) return;

      const cy = cytoscape({
        container: containerRef.current,
        elements: [],
        minZoom: 0.15,
        maxZoom: 3.0,
        wheelSensitivity: 0.22,
      });

      cy.on("tap", "node", (evt) => {
        const id = evt.target.id();
        const found = nodesRef.current.find((n) => n.id === id);
        if (found) {
          onSelect({ kind: "node", node: found });
        }
      });

      cy.on("tap", "edge", (evt) => {
        const id = evt.target.id();
        const found = edgesRef.current.find((e) => e.id === id);
        if (found) {
          onSelect({ kind: "edge", edge: found });
        }
      });

      cy.on("tap", (evt) => {
        if (evt.target === cy) {
          onSelect(null);
        }
      });

      cy.on("mouseover", "edge", (evt) => {
        evt.target.addClass("hovered-edge");
      });

      cy.on("mouseout", "edge", (evt) => {
        evt.target.removeClass("hovered-edge");
      });

      cy.on("zoom", () => {
        onZoomChange?.(Math.round(cy.zoom() * 100));
      });

      cyRef.current = cy;
      return () => {
        cy.destroy();
        cyRef.current = null;
      };
    }, [onSelect, onZoomChange]);

    // Update theme-dependent stylesheet & edge-label visibility
    useEffect(() => {
      const cy = cyRef.current;
      if (!cy) return;

      const isDark = theme === "dark";
      const nodeFill = isDark ? "#1c1c22" : "#ffffff";
      const edgeColor = isDark ? "#434354" : "#a1a1b5";
      const labelColor = isDark ? "#e3e3e8" : "#1b1b1f";
      const labelBg = isDark ? "#121212" : "#ffffff";
      const edgeLabelColor = isDark ? "#9e9eb0" : "#52525b";
      const accentEdge = isDark ? "#a8a5ff" : "#6965db";
      const selectedGlow = isDark ? "#ffffff" : "#6965db";

      cy.style([
        {
          selector: "node",
          style: {
            "background-color": nodeFill,
            "background-image": "data(iconUri)",
            "background-width": "56%",
            "background-height": "56%",
            "background-fit": "none",
            "border-width": 2,
            "border-color": "data(color)",
            width: 42,
            height: 42,
            label: "data(shortLabel)",
            color: labelColor,
            "font-family": "Inter, -apple-system, sans-serif",
            "font-size": 11,
            "font-weight": 500,
            "text-valign": "bottom",
            "text-halign": "center",
            "text-margin-y": 8,
            "text-wrap": "ellipsis",
            "text-max-width": "108px",
            "text-background-color": labelBg,
            "text-background-opacity": 0.85,
            "text-background-padding": "2px",
            "text-background-shape": "roundrectangle",
            "transition-property": "opacity, border-width, width, height",
            "transition-duration": 150,
          },
        },
        {
          selector: 'node[confidence = "unknown"]',
          style: {
            "border-style": "dashed",
          },
        },
        {
          selector: "edge",
          style: {
            width: 1.5,
            "line-color": edgeColor,
            "target-arrow-color": edgeColor,
            "target-arrow-shape": "triangle",
            "arrow-scale": 0.82,
            "curve-style": "bezier",
            label: showEdgeLabels ? "data(label)" : "",
            color: edgeLabelColor,
            "font-family": "JetBrains Mono, monospace",
            "font-size": 9,
            "text-rotation": "autorotate",
            "text-background-color": labelBg,
            "text-background-opacity": 0.92,
            "text-background-padding": "2px",
            "text-background-shape": "roundrectangle",
            "transition-property": "opacity, line-color, width",
            "transition-duration": 150,
          },
        },
        {
          selector: "edge.hovered-edge",
          style: {
            label: "data(label)",
            width: 2.3,
            "line-color": accentEdge,
            "target-arrow-color": accentEdge,
            color: labelColor,
          },
        },
        {
          selector: ".highlighted",
          style: {
            "border-width": 3,
            width: 48,
            height: 48,
            "overlay-color": "data(color)",
            "overlay-opacity": 0.14,
            "overlay-padding": 6,
          },
        },
        {
          selector: "node.selected-item",
          style: {
            "border-width": 3.5,
            "border-color": selectedGlow,
            width: 50,
            height: 50,
            "overlay-color": "data(color)",
            "overlay-opacity": 0.22,
            "overlay-padding": 8,
          },
        },
        {
          selector: "edge.highlighted, edge.selected-item",
          style: {
            label: "data(label)",
            width: 2.6,
            "line-color": accentEdge,
            "target-arrow-color": accentEdge,
            color: labelColor,
          },
        },
        {
          selector: ".dimmed",
          style: {
            opacity: 0.15,
          },
        },
      ]);
    }, [theme, showEdgeLabels]);

    // Sync nodes and edges & run spacious layout
    useEffect(() => {
      const cy = cyRef.current;
      if (!cy) return;

      const elements = [
        ...nodes.map((node) => ({
          group: "nodes" as const,
          data: {
            id: node.id,
            shortLabel: formatOperationalNodeLabel(node),
            nodeType: node.node_type,
            color: NODE_META[node.node_type].color,
            confidence: node.provenance.confidence,
            iconUri: getNodeIconUri(node.node_type, node.activity_type),
          },
        })),
        ...edges.map((edge) => ({
          group: "edges" as const,
          data: {
            id: edge.id,
            source: edge.source_id,
            target: edge.target_id,
            label: formatOperationalEdgeLabel(edge),
          },
        })),
      ];

      cy.batch(() => {
        cy.elements().remove();
        cy.add(elements);
      });

      if (nodes.length > 0) {
        const layout = cy.layout(buildLayoutOptions(layoutName, nodes.length));
        layout.one("layoutstop", () => {
          onZoomChange?.(Math.round(cy.zoom() * 100));
        });
        layout.run();
      }
    }, [nodes, edges, layoutName, onZoomChange]);

    // Apply selection, trace, and search highlighting without re-running layout
    useEffect(() => {
      const cy = cyRef.current;
      if (!cy) return;

      cy.batch(() => {
        cy.elements().removeClass("highlighted selected-item dimmed");

        const query = searchQuery.trim().toLowerCase();
        if (trace) {
          const traceNodeSet = new Set(trace.node_ids);
          const traceEdgeSet = new Set(trace.edge_ids);
          cy.nodes().forEach((n) => {
            if (n.id() === trace.root_node_id) {
              n.addClass("selected-item");
            } else if (traceNodeSet.has(n.id())) {
              n.addClass("highlighted");
            } else {
              n.addClass("dimmed");
            }
          });
          cy.edges().forEach((e) => {
            if (traceEdgeSet.has(e.id())) {
              e.addClass("highlighted");
            } else {
              e.addClass("dimmed");
            }
          });
          return;
        }

        if (selected) {
          if (selected.kind === "node") {
            const center = cy.getElementById(selected.node.id);
            if (center.length > 0) {
              const neighborhood = center.closedNeighborhood();
              cy.elements().not(neighborhood).addClass("dimmed");
              neighborhood.addClass("highlighted");
              center.removeClass("highlighted").addClass("selected-item");
            }
          } else {
            const edge = cy.getElementById(selected.edge.id);
            if (edge.length > 0) {
              const endpoints = edge.connectedNodes().union(edge);
              cy.elements().not(endpoints).addClass("dimmed");
              edge.connectedNodes().addClass("highlighted");
              edge.addClass("selected-item");
            }
          }
          return;
        }

        if (query || highlightedNodeTypes.size > 0) {
          const matching = cy.nodes().filter((n) => {
            const matchesType =
              highlightedNodeTypes.size === 0 ||
              highlightedNodeTypes.has(n.data("nodeType") as NodeType);
            const matchesQuery =
              !query ||
              String(n.data("shortLabel") ?? "")
                .toLowerCase()
                .includes(query);
            return matchesType && matchesQuery;
          });

          if (matching.length > 0) {
            const connectedEdges = matching.connectedEdges();
            cy.elements().not(matching.union(connectedEdges)).addClass("dimmed");
            matching.addClass("highlighted");
            if (query) {
              connectedEdges.addClass("highlighted");
            }
          } else {
            cy.elements().addClass("dimmed");
          }
        }
      });
    }, [selected, trace, searchQuery, highlightedNodeTypes, nodes, edges]);

    return <div ref={containerRef} className="cytoscape-container" />;
  },
);
