import { useState } from "react";
import {
  HelpCircle,
  Maximize2,
  Minus,
  Plus,
  RefreshCw,
  RotateCcw,
  Sparkles,
} from "lucide-react";
import { ALL_NODE_TYPES, NODE_META } from "../domain/types";

interface CanvasControlsProps {
  zoomPercent: number;
  onZoomIn: () => void;
  onZoomOut: () => void;
  onFit: () => void;
  onRelayout: () => void;
  hasActiveFocus: boolean;
  onResetFocus: () => void;
  unmappedCount: number;
  chatOpen: boolean;
  onToggleChat: () => void;
}

export function CanvasControls({
  zoomPercent,
  onZoomIn,
  onZoomOut,
  onFit,
  onRelayout,
  hasActiveFocus,
  onResetFocus,
  unmappedCount,
  chatOpen,
  onToggleChat,
}: CanvasControlsProps) {
  const [legendOpen, setLegendOpen] = useState(false);

  return (
    <>
      {/* Excalidraw-style bottom-left stack: AI chatbot trigger above zoom & canvas controls */}
      <div className="bottom-left-bar">
        <div className="floating-pill chat-launch-pill">
          <button
            type="button"
            className={`btn chat-launch-btn ${chatOpen ? "active" : ""}`}
            onClick={onToggleChat}
            title={
              unmappedCount > 0
                ? `Ask Graph AI (${unmappedCount} unmapped entities)`
                : "Ask Graph AI Assistant"
            }
            aria-expanded={chatOpen}
          >
            <Sparkles size={14} />
            <span>Ask AI</span>
          </button>
        </div>

        <div className="bottom-left-row">
          <div className="floating-pill">
            <button
              type="button"
              className="btn btn-icon"
              onClick={onZoomOut}
              title="Zoom out"
            >
              <Minus size={14} />
            </button>
            <span className="zoom-readout">{zoomPercent}%</span>
            <button
              type="button"
              className="btn btn-icon"
              onClick={onZoomIn}
              title="Zoom in"
            >
              <Plus size={14} />
            </button>
            <div className="divider-v" />
            <button
              type="button"
              className="btn btn-icon"
              onClick={onFit}
              title="Fit graph to screen"
            >
              <Maximize2 size={13} />
            </button>
            <button
              type="button"
              className="btn btn-icon"
              onClick={onRelayout}
              title="Re-arrange node spacing"
            >
              <RefreshCw size={13} />
            </button>
          </div>

          {hasActiveFocus && (
            <div className="floating-pill">
              <button
                type="button"
                className="btn"
                onClick={onResetFocus}
                title="Clear selection and trace highlight"
              >
                <RotateCcw size={13} />
                <span>Clear Focus</span>
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Bottom-right collapsible legend button */}
      <div className="bottom-right-bar">
        {legendOpen && (
          <div className="legend-popover" aria-label="Graph legend">
            <div className="legend-title">Entity Types</div>
            <div className="legend-grid">
              {ALL_NODE_TYPES.map((nt) => (
                <div key={nt} className="legend-item">
                  <span
                    className="dot"
                    style={{ backgroundColor: NODE_META[nt].color }}
                  />
                  <span>{NODE_META[nt].label}</span>
                </div>
              ))}
            </div>
            <div
              style={{
                paddingTop: 6,
                borderTop: "1px solid var(--border-default)",
                fontSize: 11,
                color: "var(--text-muted)",
              }}
            >
              Dashed border = unknown confidence
              {unmappedCount > 0 ? ` · ${unmappedCount} unmapped` : ""}
            </div>
          </div>
        )}

        <div className="floating-pill">
          <button
            type="button"
            className={`btn ${legendOpen ? "active" : ""}`}
            onClick={() => setLegendOpen((v) => !v)}
            title="Toggle entity legend"
          >
            <HelpCircle size={14} />
            <span>Legend</span>
          </button>
        </div>
      </div>
    </>
  );
}
