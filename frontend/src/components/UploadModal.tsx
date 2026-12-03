import { useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Layers,
  Upload,
  X,
} from "lucide-react";
import {
  getTemplateDownloadUrl,
  seedSampleDataset,
  uploadDataset,
  uploadLinkedDatasets,
} from "../domain/api";
import type { UploadResponse } from "../domain/types";

interface UploadModalProps {
  onClose: () => void;
  onSuccess: (response: UploadResponse) => void;
}

type UploadMode = "linked" | "combined";

export function UploadModal({ onClose, onSuccess }: UploadModalProps) {
  const combinedRef = useRef<HTMLInputElement | null>(null);
  const masterRef = useRef<HTMLInputElement | null>(null);
  const eventRef = useRef<HTMLInputElement | null>(null);

  const [mode, setMode] = useState<UploadMode>("linked");
  const [combinedFile, setCombinedFile] = useState<File | null>(null);
  const [masterFiles, setMasterFiles] = useState<File[]>([]);
  const [eventFiles, setEventFiles] = useState<File[]>([]);
  const [maxEventRows, setMaxEventRows] = useState(150);

  const [datasetId, setDatasetId] = useState("");
  const [replace, setReplace] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<UploadResponse | null>(null);

  const handleUpload = async () => {
    setLoading(true);
    setError(null);
    try {
      const res =
        mode === "linked"
          ? await uploadLinkedDatasets({
              masterFiles,
              eventFiles,
              datasetId,
              replace,
              maxEventRows,
            })
          : await uploadDataset({
              file: combinedFile!,
              datasetId,
              replace,
            });
      setResult(res);
      onSuccess(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setLoading(false);
    }
  };

  const handleSeed = async (
    sample:
      | "laptop_supply_chain.csv"
      | "ev_battery_supply_chain.csv"
      | "laptop_gs1_linked",
  ) => {
    setLoading(true);
    setError(null);
    try {
      const res = await seedSampleDataset(sample);
      setResult(res);
      onSuccess(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sample");
    } finally {
      setLoading(false);
    }
  };

  const canSubmit =
    mode === "linked"
      ? (masterFiles.length > 0 || eventFiles.length > 0) && !loading
      : Boolean(combinedFile) && !loading;

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="modal-card">
        <div className="modal-header">
          <h3>Ingest Supply Chain Datasets</h3>
          <button
            type="button"
            className="btn btn-icon"
            onClick={onClose}
            aria-label="Close upload modal"
          >
            <X size={15} />
          </button>
        </div>

        <div className="modal-body">
          {/* Mode Toggle: Linked Master+Event vs Single Combined */}
          <div className="filter-strip" style={{ gap: 6 }}>
            <button
              type="button"
              className={`btn ${mode === "linked" ? "active" : "btn-surface"}`}
              style={{ flex: 1 }}
              onClick={() => setMode("linked")}
            >
              <Layers size={13} />
              <span>Linked Entities + Activity Events</span>
            </button>
            <button
              type="button"
              className={`btn ${mode === "combined" ? "active" : "btn-surface"}`}
              style={{ flex: 1 }}
              onClick={() => setMode("combined")}
            >
              <FileSpreadsheet size={13} />
              <span>Single File / EPCIS Upload</span>
            </button>
          </div>

          {mode === "linked" ? (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                <div
                  className="dropzone"
                  style={{ padding: 14 }}
                  onClick={() => masterRef.current?.click()}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault();
                    const dropped = Array.from(e.dataTransfer.files ?? []);
                    if (dropped.length) setMasterFiles(dropped);
                  }}
                >
                  <input
                    ref={masterRef}
                    type="file"
                    multiple
                    accept=".csv,.xlsx,.xls,.json,.jsonl,.jsonld"
                    style={{ display: "none" }}
                    onChange={(e) =>
                      setMasterFiles(Array.from(e.target.files ?? []))
                    }
                  />
                  <FileSpreadsheet size={20} color="var(--node-facility)" />
                  <div style={{ marginTop: 6, fontSize: 12, fontWeight: 600 }}>
                    {masterFiles.length > 0
                      ? `${masterFiles.length} Entity file(s)`
                      : "1. Partners, Sites & Products"}
                  </div>
                  <div style={{ marginTop: 3, fontSize: 11, color: "var(--text-muted)" }}>
                    {masterFiles.length > 0
                      ? masterFiles.map((f) => f.name).join(", ")
                      : "CSV / Excel / JSON (suppliers, sites, SKUs)"}
                  </div>
                </div>

                <div
                  className="dropzone"
                  style={{ padding: 14 }}
                  onClick={() => eventRef.current?.click()}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault();
                    const dropped = Array.from(e.dataTransfer.files ?? []);
                    if (dropped.length) setEventFiles(dropped);
                  }}
                >
                  <input
                    ref={eventRef}
                    type="file"
                    multiple
                    accept=".csv,.xlsx,.xls,.json,.jsonl,.jsonld"
                    style={{ display: "none" }}
                    onChange={(e) =>
                      setEventFiles(Array.from(e.target.files ?? []))
                    }
                  />
                  <Layers size={20} color="var(--node-activity)" />
                  <div style={{ marginTop: 6, fontSize: 12, fontWeight: 600 }}>
                    {eventFiles.length > 0
                      ? `${eventFiles.length} Event file(s)`
                      : "2. Activity & EPCIS Events"}
                  </div>
                  <div style={{ marginTop: 3, fontSize: 11, color: "var(--text-muted)" }}>
                    {eventFiles.length > 0
                      ? eventFiles.map((f) => f.name).join(", ")
                      : "CSV / Excel / JSON / EPCIS 2.0 (.jsonld)"}
                  </div>
                </div>
              </div>

              <div className="field-group">
                <label htmlFor="max-event-rows">
                  Max rows per large Event file (keeps graph responsive)
                </label>
                <select
                  id="max-event-rows"
                  className="select-control"
                  value={maxEventRows}
                  onChange={(e) => setMaxEventRows(Number(e.target.value))}
                >
                  <option value={50}>50 rows per event file</option>
                  <option value={150}>150 rows per event file (Recommended)</option>
                  <option value={300}>300 rows per event file</option>
                  <option value={1000}>1,000 rows per event file</option>
                </select>
              </div>
            </>
          ) : (
            <div
              className="dropzone"
              onClick={() => combinedRef.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const dropped = e.dataTransfer.files?.[0];
                if (dropped) setCombinedFile(dropped);
              }}
            >
              <input
                ref={combinedRef}
                type="file"
                accept=".csv,.xlsx,.xls,.json,.jsonl,.jsonld"
                style={{ display: "none" }}
                onChange={(e) => setCombinedFile(e.target.files?.[0] ?? null)}
              />
              <FileSpreadsheet size={24} color="var(--accent-primary)" />
              <div style={{ marginTop: 8, fontSize: 13, fontWeight: 500 }}>
                {combinedFile
                  ? combinedFile.name
                  : "Click or drop a .csv, .xlsx, .json, .jsonld, or .jsonl file"}
              </div>
              <div style={{ marginTop: 4, fontSize: 11.5, color: "var(--text-muted)" }}>
                Incomplete rows are accepted and flagged in the Gap Audit panel.
              </div>
            </div>
          )}

          <div className="field-group">
            <label htmlFor="dataset-id-input">Dataset ID (optional)</label>
            <input
              id="dataset-id-input"
              type="text"
              className="text-input"
              placeholder="e.g. laptop-gs1-traceability (shared across Master & Event)"
              value={datasetId}
              onChange={(e) => setDatasetId(e.target.value)}
            />
          </div>

          <label
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              fontSize: 12,
              color: "var(--text-secondary)",
              cursor: "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={replace}
              onChange={(e) => setReplace(e.target.checked)}
            />
            <span>
              Replace existing Dataset ID (uncheck to enrich existing Master Data with new Events)
            </span>
          </label>

          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 6,
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {mode === "linked" ? (
                <>
                  <a
                    href={getTemplateDownloadUrl("master")}
                    className="btn btn-surface"
                    style={{ textDecoration: "none", fontSize: 11.5 }}
                  >
                    <Download size={12} />
                    <span>Master CSV</span>
                  </a>
                  <a
                    href={getTemplateDownloadUrl("event")}
                    className="btn btn-surface"
                    style={{ textDecoration: "none", fontSize: 11.5 }}
                  >
                    <Download size={12} />
                    <span>Event CSV</span>
                  </a>
                </>
              ) : (
                <a
                  href={getTemplateDownloadUrl("combined")}
                  className="btn btn-surface"
                  style={{ textDecoration: "none", fontSize: 11.5 }}
                >
                  <Download size={12} />
                  <span>Combined CSV</span>
                </a>
              )}
            </div>

            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-surface"
                disabled={loading}
                onClick={() => handleSeed("laptop_gs1_linked")}
              >
                Load Laptop Chain
              </button>
              <button
                type="button"
                className="btn btn-surface"
                disabled={loading}
                onClick={() => handleSeed("ev_battery_supply_chain.csv")}
              >
                Load EV Sample
              </button>
            </div>
          </div>

          {error && (
            <div
              className="section-card"
              style={{
                color: "var(--state-unknown)",
                fontSize: 12,
                display: "flex",
                alignItems: "center",
                gap: 8,
              }}
            >
              <AlertTriangle size={15} />
              <span>{error}</span>
            </div>
          )}

          {result && (
            <div className="section-card">
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 7,
                  fontSize: 12,
                  fontWeight: 600,
                  color: "var(--state-verified)",
                }}
              >
                <CheckCircle2 size={15} />
                <span>
                  Ingested {result.rows_accepted}/{result.rows_total} rows into{" "}
                  <code>{result.dataset_id}</code> ({result.nodes_upserted} nodes,{" "}
                  {result.edges_upserted} edges · {result.graph.stats.gap_count} gaps flagged)
                </span>
              </div>

              {result.issues.length > 0 && (
                <div className="issues-list" style={{ marginTop: 8 }}>
                  {result.issues.map((issue, idx) => (
                    <div key={idx} style={{ color: "var(--text-secondary)" }}>
                      <strong>
                        Row {issue.row_number} [{issue.severity}]:
                      </strong>{" "}
                      {issue.message}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
            <button type="button" className="btn btn-surface" onClick={onClose}>
              Close
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!canSubmit}
              onClick={handleUpload}
            >
              <Upload size={14} />
              <span>{loading ? "Ingesting..." : "Upload & Build Graph"}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
