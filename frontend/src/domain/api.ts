import type {
  CanonicalGraphResponse,
  ChatLLMOverride,
  ChatResponse,
  ChatStatusResponse,
  ChatTurn,
  DatasetSummary,
  TraceResponse,
  UploadResponse,
} from "./types";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

function apiPath(path: string): string {
  return API_BASE_URL ? `${API_BASE_URL}${path}` : path;
}

function buildApiUrl(path: string): URL {
  if (API_BASE_URL) {
    return new URL(`${API_BASE_URL}${path}`);
  }
  return new URL(path, window.location.origin);
}

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const payload = await res.json();
      if (typeof payload?.detail === "string") {
        message = payload.detail;
      } else if (payload?.detail?.message) {
        message = payload.detail.message;
      }
    } catch {
      // keep default HTTP status message
    }
    throw new Error(message);
  }
  return (await res.json()) as T;
}

export async function fetchDatasets(): Promise<DatasetSummary[]> {
  const res = await fetch(apiPath("/api/datasets"));
  return handleJson<DatasetSummary[]>(res);
}

export async function fetchGraph(params?: {
  datasetId?: string | null;
  nodeTypes?: string[];
}): Promise<CanonicalGraphResponse> {
  const url = buildApiUrl("/api/graph");
  if (params?.datasetId) {
    url.searchParams.set("dataset_id", params.datasetId);
  }
  if (params?.nodeTypes && params.nodeTypes.length > 0) {
    for (const nt of params.nodeTypes) {
      url.searchParams.append("node_type", nt);
    }
  }
  const res = await fetch(url.toString());
  return handleJson<CanonicalGraphResponse>(res);
}

export async function uploadDataset(params: {
  file: File;
  datasetId?: string;
  replace?: boolean;
}): Promise<UploadResponse> {
  const form = new FormData();
  form.append("file", params.file);
  if (params.datasetId?.trim()) {
    form.append("dataset_id", params.datasetId.trim());
  }
  form.append("replace", String(params.replace ?? true));

  const res = await fetch(apiPath("/api/upload"), {
    method: "POST",
    body: form,
  });
  return handleJson<UploadResponse>(res);
}

export async function uploadLinkedDatasets(params: {
  masterFiles?: File[];
  eventFiles?: File[];
  datasetId?: string;
  replace?: boolean;
  maxEventRows?: number;
}): Promise<UploadResponse> {
  const form = new FormData();
  for (const mf of params.masterFiles ?? []) {
    form.append("master_files", mf);
  }
  for (const ef of params.eventFiles ?? []) {
    form.append("event_files", ef);
  }
  if (params.datasetId?.trim()) {
    form.append("dataset_id", params.datasetId.trim());
  }
  form.append("replace", String(params.replace ?? true));
  if (params.maxEventRows) {
    form.append("max_event_rows", String(params.maxEventRows));
  }

  const res = await fetch(apiPath("/api/upload/linked"), {
    method: "POST",
    body: form,
  });
  return handleJson<UploadResponse>(res);
}

export async function seedSampleDataset(
  sampleName:
    | "laptop_supply_chain.csv"
    | "ev_battery_supply_chain.csv"
    | "laptop_gs1_linked",
): Promise<UploadResponse> {
  const url = buildApiUrl("/api/datasets/seed-sample");
  url.searchParams.set("sample_name", sampleName);
  const res = await fetch(url.toString(), { method: "POST" });
  return handleJson<UploadResponse>(res);
}

export async function deleteDataset(datasetId: string): Promise<void> {
  const res = await fetch(apiPath(`/api/datasets/${encodeURIComponent(datasetId)}`), {
    method: "DELETE",
  });
  await handleJson<unknown>(res);
}

export async function traceNode(
  nodeId: string,
  direction: "upstream" | "downstream" | "both",
  datasetId?: string | null,
): Promise<TraceResponse> {
  const url = buildApiUrl(`/api/trace/${encodeURIComponent(nodeId)}`);
  url.searchParams.set("direction", direction);
  if (datasetId) {
    url.searchParams.set("dataset_id", datasetId);
  }
  const res = await fetch(url.toString());
  return handleJson<TraceResponse>(res);
}

export function getTemplateDownloadUrl(
  kind: "combined" | "master" | "event" = "combined",
): string {
  return apiPath(`/api/template?kind=${kind}`);
}

export async function fetchChatStatus(): Promise<ChatStatusResponse> {
  const res = await fetch(apiPath("/api/chat/status"));
  return handleJson<ChatStatusResponse>(res);
}

export async function askGraphChat(params: {
  question: string;
  datasetId?: string | null;
  selectedNodeId?: string | null;
  history?: ChatTurn[];
  llmConfig?: ChatLLMOverride | null;
}): Promise<ChatResponse> {
  const res = await fetch(apiPath("/api/chat/ask"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question: params.question,
      dataset_id: params.datasetId ?? null,
      selected_node_id: params.selectedNodeId ?? null,
      history: params.history ?? [],
      llm_config: params.llmConfig ?? null,
    }),
  });
  return handleJson<ChatResponse>(res);
}
