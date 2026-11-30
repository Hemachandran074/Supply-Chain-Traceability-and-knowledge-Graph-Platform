import { useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Upload,
  X,
} from "lucide-react";
import {
  getTemplateDownloadUrl,
  seedSampleDataset,
  uploadDataset,
} from "../domain/api";
import type { UploadResponse } from "../domain/types";

interface UploadModalProps {
  onClose: () => void;
  onSuccess: (response: UploadResponse) => void;
}

export function UploadModal({ onClose, onSuccess }: UploadModalProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [datasetId, setDatasetId] = useState("");
  const [replace, setReplace] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<UploadResponse | null>(null);

  const handleUpload = async () => {
    if (!selectedFile) return;
    setLoading(true);
    setError(null);
    try {
      const res = await uploadDataset({
        file: selectedFile,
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
    sample: "laptop_supply_chain.csv" | "ev_battery_supply_chain.csv",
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

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="modal-card">
        <div className="modal-header">
          <h3>Upload Supply Chain Dataset</h3>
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
          <div
            className="dropzone"
            onClick={() => fileInputRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const dropped = e.dataTransfer.files?.[0];
              if (dropped) setSelectedFile(dropped);
            }}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,.xlsx,.xls"
              style={{ display: "none" }}
              onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
            />
            <FileSpreadsheet size={24} color="var(--accent-primary)" />
            <div style={{ marginTop: 8, fontSize: 13, fontWeight: 500 }}>
              {selectedFile
                ? selectedFile.name
                : "Click or drop a denormalized .csv / .xlsx file"}
            </div>
            <div
              style={{
                marginTop: 4,
                fontSize: 11.5,
                color: "var(--text-muted)",
              }}
            >
              Each row maps an activity event, facility, actor, material/product, and provenance.
            </div>
          </div>

          <div className="field-group">
            <label htmlFor="dataset-id-input">Dataset ID (optional)</label>
            <input
              id="dataset-id-input"
              type="text"
              className="text-input"
              placeholder="Defaults to filename (e.g. laptop-supply-chain)"
              value={datasetId}
              onChange={(e) => setDatasetId(e.target.value)}
            />
          </div>

          <label
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              fontSize: 12.5,
              color: "var(--text-secondary)",
              cursor: "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={replace}
              onChange={(e) => setReplace(e.target.checked)}
            />
            <span>Replace existing nodes/edges for this Dataset ID</span>
          </label>

          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            <a
              href={getTemplateDownloadUrl()}
              className="btn"
              style={{ textDecoration: "none" }}
            >
              <Download size={13} />
              <span>CSV Template</span>
            </a>

            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="button"
                className="btn"
                disabled={loading}
                onClick={() => handleSeed("laptop_supply_chain.csv")}
              >
                Load Laptop Sample
              </button>
              <button
                type="button"
                className="btn"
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
                borderColor: "var(--state-unknown)",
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
                  fontSize: 12.5,
                  fontWeight: 600,
                  color: "var(--state-verified)",
                }}
              >
                <CheckCircle2 size={15} />
                <span>
                  Ingested {result.rows_accepted}/{result.rows_total} rows into{" "}
                  <code>{result.dataset_id}</code> ({result.nodes_upserted} nodes,{" "}
                  {result.edges_upserted} edges)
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
            <button type="button" className="btn" onClick={onClose}>
              Close
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!selectedFile || loading}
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
