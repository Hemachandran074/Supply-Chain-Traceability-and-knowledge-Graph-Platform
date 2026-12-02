import { useEffect, useMemo, useRef, useState } from "react";
import {
  LngLatBounds,
  Map as MapLibreMap,
  NavigationControl,
  setWorkerUrl,
  type GeoJSONSource,
  type MapLayerMouseEvent,
} from "maplibre-gl";
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";

setWorkerUrl(maplibreWorkerUrl);
import {
  AlertTriangle,
  Crosshair,
  Map as MapIcon,
  Maximize2,
  Minimize2,
  X,
} from "lucide-react";
import type {
  GraphEdge,
  GraphNode,
  NodeType,
  SelectedEntity,
  ThemeMode,
  TraceResponse,
} from "../domain/types";
import { deriveGeoData } from "./deriveGeoFeatures";

interface MapOverlayPanelProps {
  nodes: GraphNode[];
  edges: GraphEdge[];
  theme: ThemeMode;
  highlightedNodeTypes: Set<NodeType>;
  selected: SelectedEntity | null;
  trace: TraceResponse | null;
  expanded: boolean;
  onToggleExpand: () => void;
  onClose: () => void;
  onSelectNode: (node: GraphNode) => void;
}

const OPENFREEMAP_STYLES: Record<ThemeMode, string> = {
  dark: "https://tiles.openfreemap.org/styles/dark",
  light: "https://tiles.openfreemap.org/styles/positron",
};

export function MapOverlayPanel({
  nodes,
  edges,
  theme,
  highlightedNodeTypes,
  selected,
  trace,
  expanded,
  onToggleExpand,
  onClose,
  onSelectNode,
}: MapOverlayPanelProps) {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const styleLoadedRef = useRef(false);
  const prevThemeRef = useRef<ThemeMode>(theme);

  const [showFacilities, setShowFacilities] = useState(true);
  const [showRoutes, setShowRoutes] = useState(true);
  const [showUnmapped, setShowUnmapped] = useState(true);
  const [mapError, setMapError] = useState<string | null>(null);

  const geoData = useMemo(() => deriveGeoData(nodes, edges), [nodes, edges]);
  const nodeLookup = useMemo(
    () => new Map(nodes.map((n) => [n.id, n])),
    [nodes],
  );
  const nodeLookupRef = useRef(nodeLookup);
  nodeLookupRef.current = nodeLookup;

  const selectedId = selected?.kind === "node" ? selected.node.id : null;
  const tracedIds = useMemo(
    () => new Set(trace ? trace.node_ids : []),
    [trace],
  );

  const facilityGeoJson = useMemo(
    () => ({
      type: "FeatureCollection" as const,
      features: geoData.mappedFacilities.map((fac) => ({
        type: "Feature" as const,
        geometry: {
          type: "Point" as const,
          coordinates: [fac.coordinates!.longitude, fac.coordinates!.latitude],
        },
        properties: {
          id: fac.id,
          label: fac.label,
          node_type: fac.node_type,
          facility_type: String(fac.properties.facility_type ?? fac.properties.role ?? fac.node_type),
          city: String(fac.properties.city ?? ""),
          country: String(fac.properties.country ?? ""),
          confidence: fac.provenance.confidence,
          highlighted:
            fac.id === selectedId ||
            tracedIds.has(fac.id) ||
            highlightedNodeTypes.has(fac.node_type)
              ? 1
              : 0,
        },
      })),
    }),
    [geoData.mappedFacilities, selectedId, tracedIds, highlightedNodeTypes],
  );

  const routeGeoJson = useMemo(
    () => ({
      type: "FeatureCollection" as const,
      features: geoData.routes.map((r) => ({
        type: "Feature" as const,
        geometry: {
          type: "LineString" as const,
          coordinates: [
            [r.origin.coordinates!.longitude, r.origin.coordinates!.latitude],
            [
              r.destination.coordinates!.longitude,
              r.destination.coordinates!.latitude,
            ],
          ],
        },
        properties: {
          id: r.id,
          canonicalNodeId: r.canonicalNodeId,
          label: r.label,
          transportMode: r.transportMode ?? "",
          highlighted:
            r.canonicalNodeId === selectedId ||
            tracedIds.has(r.canonicalNodeId) ||
            (tracedIds.has(r.origin.id) && tracedIds.has(r.destination.id))
              ? 1
              : 0,
        },
      })),
    }),
    [geoData.routes, selectedId, tracedIds],
  );

  const latestMapPropsRef = useRef({
    facilityGeoJson,
    routeGeoJson,
    showFacilities,
    showRoutes,
    theme,
  });
  latestMapPropsRef.current = {
    facilityGeoJson,
    routeGeoJson,
    showFacilities,
    showRoutes,
    theme,
  };

  const syncMapSources = (map: MapLibreMap) => {
    const {
      facilityGeoJson: curFac,
      routeGeoJson: curRoutes,
      showFacilities: visFac,
      showRoutes: visRoutes,
      theme: curTheme,
    } = latestMapPropsRef.current;

    const routeSrc = map.getSource("sc-routes") as GeoJSONSource | undefined;
    const facSrc = map.getSource("sc-facilities") as GeoJSONSource | undefined;

    if (!routeSrc) {
      map.addSource("sc-routes", {
        type: "geojson",
        data: curRoutes,
      });
      map.addLayer({
        id: "sc-routes-line",
        type: "line",
        source: "sc-routes",
        paint: {
          "line-color": [
            "case",
            ["==", ["get", "highlighted"], 1],
            "#a8a5ff",
            "#6965db",
          ],
          "line-width": [
            "case",
            ["==", ["get", "highlighted"], 1],
            3.5,
            2,
          ],
          "line-opacity": 0.85,
          "line-dasharray": [2, 1.5],
        },
      });
    } else {
      routeSrc.setData(curRoutes);
    }

    if (!facSrc) {
      map.addSource("sc-facilities", {
        type: "geojson",
        data: curFac,
      });
      map.addLayer({
        id: "sc-facilities-circle",
        type: "circle",
        source: "sc-facilities",
        paint: {
          "circle-radius": [
            "case",
            ["==", ["get", "highlighted"], 1],
            9,
            6.5,
          ],
          "circle-color": [
            "case",
            ["==", ["get", "highlighted"], 1],
            "#a8a5ff",
            ["==", ["get", "node_type"], "Organization"],
            "#818cf8",
            "#22d3ee",
          ],
          "circle-stroke-width": 2,
          "circle-stroke-color": curTheme === "dark" ? "#121212" : "#ffffff",
        },
      });
      map.addLayer({
        id: "sc-facilities-label",
        type: "symbol",
        source: "sc-facilities",
        layout: {
          "text-field": ["get", "label"],
          "text-size": 11,
          "text-offset": [0, 1.3],
          "text-anchor": "top",
          "text-max-width": 12,
        },
        paint: {
          "text-color": curTheme === "dark" ? "#e3e3e8" : "#1b1b1f",
          "text-halo-color": curTheme === "dark" ? "#121212" : "#ffffff",
          "text-halo-width": 1.4,
        },
      });
    } else {
      facSrc.setData(curFac);
    }

    if (map.getLayer("sc-routes-line")) {
      map.setLayoutProperty(
        "sc-routes-line",
        "visibility",
        visRoutes ? "visible" : "none",
      );
    }
    for (const layerId of ["sc-facilities-circle", "sc-facilities-label"]) {
      if (map.getLayer(layerId)) {
        map.setLayoutProperty(
          layerId,
          "visibility",
          visFac ? "visible" : "none",
        );
      }
    }
  };

  const fitBounds = (map: MapLibreMap) => {
    if (geoData.mappedFacilities.length === 0) return;
    const bounds = new LngLatBounds();
    for (const fac of geoData.mappedFacilities) {
      bounds.extend([fac.coordinates!.longitude, fac.coordinates!.latitude]);
    }
    map.fitBounds(bounds, { padding: 48, maxZoom: 7, duration: 450 });
  };

  // Initialize MapLibre instance
  useEffect(() => {
    if (!mapContainerRef.current) return;

    const map = new MapLibreMap({
      container: mapContainerRef.current,
      style: OPENFREEMAP_STYLES[theme],
      center: [25, 25],
      zoom: 1.4,
    });

    map.addControl(new NavigationControl({ showCompass: false }), "bottom-right");

    map.on("load", () => {
      styleLoadedRef.current = true;
      setMapError(null);
      map.resize();
      syncMapSources(map);
      fitBounds(map);
    });

    map.on("error", (ev) => {
      const msg = ev?.error?.message;
      if (msg) setMapError(msg);
    });

    map.on("click", "sc-facilities-circle", (e: MapLayerMouseEvent) => {
      const feature = e.features?.[0];
      const id = feature?.properties?.id;
      if (typeof id === "string") {
        const node = nodeLookupRef.current.get(id);
        if (node) onSelectNode(node);
      }
    });

    map.on("click", "sc-routes-line", (e: MapLayerMouseEvent) => {
      const feature = e.features?.[0];
      const canonicalId = feature?.properties?.canonicalNodeId;
      if (typeof canonicalId === "string") {
        const node = nodeLookupRef.current.get(canonicalId);
        if (node) onSelectNode(node);
      }
    });

    map.on("mouseenter", "sc-facilities-circle", () => {
      map.getCanvas().style.cursor = "pointer";
    });
    map.on("mouseleave", "sc-facilities-circle", () => {
      map.getCanvas().style.cursor = "";
    });
    map.on("mouseenter", "sc-routes-line", () => {
      map.getCanvas().style.cursor = "pointer";
    });
    map.on("mouseleave", "sc-routes-line", () => {
      map.getCanvas().style.cursor = "";
    });

    const ro = new ResizeObserver(() => {
      map.resize();
    });
    ro.observe(mapContainerRef.current);

    mapRef.current = map;
    return () => {
      ro.disconnect();
      styleLoadedRef.current = false;
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Switch OpenFreeMap style ONLY when theme actually changes after mount
  useEffect(() => {
    if (prevThemeRef.current === theme) return;
    prevThemeRef.current = theme;

    const map = mapRef.current;
    if (!map) return;
    styleLoadedRef.current = false;
    map.setStyle(OPENFREEMAP_STYLES[theme]);
    map.once("style.load", () => {
      styleLoadedRef.current = true;
      syncMapSources(map);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [theme]);

  // Update GeoJSON data and layer visibility smoothly
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleLoadedRef.current) return;
    syncMapSources(map);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [facilityGeoJson, routeGeoJson, showFacilities, showRoutes]);

  // Resize MapLibre canvas when panel expands/collapses
  useEffect(() => {
    const timer = setTimeout(() => {
      mapRef.current?.resize();
    }, 60);
    return () => clearTimeout(timer);
  }, [expanded]);

  return (
    <aside
      className={`map-overlay-panel ${expanded ? "expanded" : ""}`}
      aria-label="Geographic Map Panel"
    >
      <div className="map-overlay-header">
        <div className="map-overlay-title">
          <MapIcon size={15} color="var(--accent-primary)" />
          <span>Geographic Map</span>
          <span className="pill-badge" style={{ textTransform: "none" }}>
            {geoData.mappedFacilities.length} mapped
          </span>
          {geoData.unmappedFacilities.length > 0 && (
            <span className="pill-badge pill-inferred" style={{ textTransform: "none" }}>
              {geoData.unmappedFacilities.length} unmapped
            </span>
          )}
        </div>

        <div className="toolbar-group">
          <button
            type="button"
            className="btn btn-icon"
            onClick={() => mapRef.current && fitBounds(mapRef.current)}
            title="Fit map to facilities"
          >
            <Crosshair size={14} />
          </button>
          <button
            type="button"
            className="btn btn-icon"
            onClick={onToggleExpand}
            title={expanded ? "Restore panel width" : "Expand map panel"}
          >
            {expanded ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
          </button>
          <button
            type="button"
            className="btn btn-icon"
            onClick={onClose}
            title="Close map panel"
          >
            <X size={15} />
          </button>
        </div>
      </div>

      <div className="map-overlay-controls">
        <div className="filter-strip">
          <button
            type="button"
            className={`filter-chip ${showFacilities ? "active" : ""}`}
            onClick={() => setShowFacilities((v) => !v)}
          >
            <span className="dot" style={{ backgroundColor: "#22d3ee" }} />
            <span>Locations ({geoData.mappedFacilities.length})</span>
          </button>
          <button
            type="button"
            className={`filter-chip ${showRoutes ? "active" : ""}`}
            onClick={() => setShowRoutes((v) => !v)}
          >
            <span className="dot" style={{ backgroundColor: "#6965db" }} />
            <span>Routes ({geoData.routes.length})</span>
          </button>
        </div>

        {geoData.unmappedFacilities.length > 0 && (
          <button
            type="button"
            className="filter-chip active"
            onClick={() => setShowUnmapped((v) => !v)}
          >
            <AlertTriangle size={12} color="var(--state-inferred)" />
            <span>{showUnmapped ? "Hide Unmapped" : "Show Unmapped"}</span>
          </button>
        )}
      </div>

      <div className="map-canvas-wrap">
        <div
          ref={mapContainerRef}
          style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}
        />
        {mapError && (
          <div
            className="toast-banner"
            style={{
              bottom: 12,
              color: "var(--state-unknown)",
              maxWidth: "90%",
            }}
          >
            <span>Map error: {mapError}</span>
          </div>
        )}
      </div>

      {showUnmapped && geoData.unmappedFacilities.length > 0 && (
        <div className="map-unmapped-drawer">
          <div className="section-label" style={{ marginBottom: 4 }}>
            <span>Unmapped Facilities (Missing Coordinates)</span>
          </div>
          {geoData.unmappedFacilities.map((fac) => (
            <button
              key={fac.id}
              type="button"
              className="unmapped-chip"
              onClick={() => onSelectNode(fac)}
              title="Click to inspect missing-location facility"
            >
              <AlertTriangle size={11} />
              <span>{fac.label}</span>
            </button>
          ))}
        </div>
      )}
    </aside>
  );
}
