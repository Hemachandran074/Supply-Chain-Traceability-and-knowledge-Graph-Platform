import { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Crosshair,
  Database,
  Loader2,
  RotateCcw,
  Send,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  X,
} from "lucide-react";
import { askGraphChat, fetchChatStatus } from "../domain/api";
import {
  NODE_META,
  type ChatLLMOverride,
  type ChatResponse,
  type ChatStatusResponse,
  type ChatTurn,
  type EntityCitation,
  type LLMProviderName,
  type NodeType,
} from "../domain/types";

interface ChatEntry {
  id: string;
  role: "user" | "assistant";
  content: string;
  response?: ChatResponse;
  error?: string;
}

interface ChatPanelProps {
  open: boolean;
  datasetId: string | null;
  selectedNodeLabel: string | null;
  selectedNodeId: string | null;
  onClose: () => void;
  onFocusNode: (nodeId: string) => void;
  onHighlightNodes: (nodeIds: string[]) => void;
}

const STARTER_PROMPTS = [
  "Who supplies what in this supply chain?",
  "Trace the end-to-end product journey from sourcing to delivery.",
  "Which facilities have coordinates and which are missing locations?",
  "Audit data completeness, gaps, and unverified confidence scores.",
];

const PROVIDER_OPTIONS: Array<{ value: LLMProviderName; label: string }> = [
  { value: "auto", label: "Auto-detect" },
  { value: "gemini", label: "Google Gemini" },
  { value: "groq", label: "Groq" },
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic Claude" },
  { value: "ollama", label: "Local Ollama" },
  { value: "schema_planner", label: "Cypher 25 Planner (Offline)" },
];

function renderInlineFormatting(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={idx} className="chat-inline-code">
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

function FormattedAnswer({ text }: { text: string }) {
  const blocks = useMemo(() => text.split(/\n{2,}/), [text]);
  return (
    <div className="chat-markdown">
      {blocks.map((block, bIdx) => {
        const lines = block.split("\n").filter((l) => l.trim().length > 0);
        const allBullets =
          lines.length > 0 && lines.every((l) => /^[-*•]\s+/.test(l.trim()));
        if (allBullets) {
          return (
            <ul key={bIdx} className="chat-md-list">
              {lines.map((line, lIdx) => (
                <li key={lIdx}>
                  {renderInlineFormatting(line.trim().replace(/^[-*•]\s+/, ""))}
                </li>
              ))}
            </ul>
          );
        }
        return (
          <div key={bIdx} className="chat-md-block">
            {lines.map((line, lIdx) => {
              const trimmed = line.trim();
              if (/^#{1,3}\s+/.test(trimmed)) {
                return (
                  <div key={lIdx} className="chat-md-heading">
                    {renderInlineFormatting(trimmed.replace(/^#{1,3}\s+/, ""))}
                  </div>
                );
              }
              if (/^[-*•]\s+/.test(trimmed)) {
                return (
                  <div key={lIdx} className="chat-md-bullet-line">
                    <span className="chat-md-dot">•</span>
                    <span>
                      {renderInlineFormatting(trimmed.replace(/^[-*•]\s+/, ""))}
                    </span>
                  </div>
                );
              }
              return (
                <p key={lIdx} className="chat-md-para">
                  {renderInlineFormatting(trimmed)}
                </p>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}

function getEntityColor(nodeType?: string | null): string {
  if (nodeType && nodeType in NODE_META) {
    return NODE_META[nodeType as NodeType].color;
  }
  return "var(--accent-primary)";
}

export function ChatPanel({
  open,
  datasetId,
  selectedNodeLabel,
  selectedNodeId,
  onClose,
  onFocusNode,
  onHighlightNodes,
}: ChatPanelProps) {
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [status, setStatus] = useState<ChatStatusResponse | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [expandedCypher, setExpandedCypher] = useState<Record<string, boolean>>({});
  const [llmOverride, setLlmOverride] = useState<ChatLLMOverride>({
    provider: "auto",
    model: "",
    api_key: "",
  });

  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    fetchChatStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
  }, [open, datasetId]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [entries, sending, open]);

  if (!open) return null;

  const sendQuestion = async (rawQuestion: string) => {
    const q = rawQuestion.trim();
    if (!q || sending) return;

    const userEntry: ChatEntry = {
      id: `u-${Date.now()}`,
      role: "user",
      content: q,
    };

    const history: ChatTurn[] = entries.slice(-6).map((e) => ({
      role: e.role,
      content: e.content,
    }));

    setEntries((prev) => [...prev, userEntry]);
    setInput("");
    setSending(true);

    const activeOverride =
      llmOverride.provider !== "auto" ||
      (llmOverride.api_key && llmOverride.api_key.trim().length > 0) ||
      (llmOverride.model && llmOverride.model.trim().length > 0)
        ? {
            provider: llmOverride.provider,
            model: llmOverride.model?.trim() || null,
            api_key: llmOverride.api_key?.trim() || null,
          }
        : null;

    try {
      const resp = await askGraphChat({
        question: q,
        datasetId,
        selectedNodeId,
        history,
        llmConfig: activeOverride,
      });
      setEntries((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          content: resp.answer,
          response: resp,
        },
      ]);
    } catch (err) {
      setEntries((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "assistant",
          content: "",
          error:
            err instanceof Error
              ? err.message
              : "Failed to query SupplyChainKG knowledge graph.",
        },
      ]);
    } finally {
      setSending(false);
    }
  };

  const handleCitationClick = (c: EntityCitation) => {
    onFocusNode(c.id);
  };

  const latestAssistantFollowups =
    [...entries]
      .reverse()
      .find((e) => e.role === "assistant" && e.response?.suggested_followups?.length)
      ?.response?.suggested_followups ?? [];

  return (
    <aside
      className="chat-overlay-panel"
      aria-label="SupplyChainKG Knowledge Graph AI Chatbot"
    >
      {/* Header */}
      <div className="drawer-header chat-panel-header">
        <div className="drawer-title-wrap">
          <div className="drawer-icon-badge chat-badge-accent">
            <Sparkles size={16} />
          </div>
          <div style={{ minWidth: 0 }}>
            <h3 className="drawer-title">Graph Intelligence Chat</h3>
            <p className="drawer-subtitle chat-subtitle-row">
              <span>
                {datasetId ?? "All Datasets"}
              </span>
            </p>
          </div>
        </div>
        <div className="toolbar-group">
          <button
            type="button"
            className={`btn btn-icon ${settingsOpen ? "active" : ""}`}
            onClick={() => setSettingsOpen((v) => !v)}
            title="LLM & Neo4j Schema Settings"
            aria-label="Chat settings"
          >
            <SlidersHorizontal size={15} />
          </button>
          {entries.length > 0 && (
            <button
              type="button"
              className="btn btn-icon"
              onClick={() => setEntries([])}
              title="Clear conversation"
              aria-label="Clear conversation"
            >
              <RotateCcw size={15} />
            </button>
          )}
          <button
            type="button"
            className="btn btn-icon"
            onClick={onClose}
            title="Close chat"
            aria-label="Close chat"
          >
            <X size={16} />
          </button>
        </div>
      </div>

      {/* Collapsible Schema & LLM Configuration Strip */}
      {settingsOpen && (
        <div className="chat-settings-strip">
          <div className="chat-settings-meta">
            <span>
              <Database size={12} />{" "}
              {status?.neo4j_connected
                ? `Neo4j ${status.neo4j_version ?? ""}`
                : "Neo4j checking..."}
            </span>
            <span>{status?.node_labels?.length ?? 6} labels · {status?.relationship_types?.length ?? 10} rels</span>
          </div>
          <div className="chat-settings-grid">
            <label className="chat-field-label">
              Engine / Provider
              <select
                className="select-control"
                value={llmOverride.provider}
                onChange={(e) =>
                  setLlmOverride((prev) => ({
                    ...prev,
                    provider: e.target.value as LLMProviderName,
                  }))
                }
              >
                {PROVIDER_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="chat-field-label">
              Model (optional)
              <input
                type="text"
                className="text-input"
                placeholder={status?.configured_model ?? "auto default"}
                value={llmOverride.model ?? ""}
                onChange={(e) =>
                  setLlmOverride((prev) => ({ ...prev, model: e.target.value }))
                }
              />
            </label>
          </div>
        </div>
      )}

      {/* Selected Entity Scope Banner */}
      {selectedNodeId && selectedNodeLabel && (
        <div className="chat-context-banner">
          <Crosshair size={12} />
          <span>
            Context focused on <strong>{selectedNodeLabel}</strong>{" "}
            <code>{selectedNodeId}</code>
          </span>
        </div>
      )}

      {/* Scrollable Message Thread */}
      <div className="drawer-body chat-messages-body" ref={scrollRef}>
        {entries.length === 0 ? (
          <div className="chat-empty-state">
            <p className="chat-empty-title">
              Ask natural-language questions about your supply chain graph.
            </p>
            <div className="chat-starter-list">
              {(selectedNodeLabel
                ? [
                    `What is connected upstream and downstream of ${selectedNodeLabel}?`,
                    ...STARTER_PROMPTS.slice(0, 3),
                  ]
                : STARTER_PROMPTS
              ).map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="chat-prompt-chip"
                  onClick={() => void sendQuestion(prompt)}
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          entries.map((entry) => {
            if (entry.role === "user") {
              return (
                <div key={entry.id} className="chat-bubble chat-bubble-user">
                  {entry.content}
                </div>
              );
            }
            const resp = entry.response;
            const isCypherExpanded = Boolean(expandedCypher[entry.id]);

            return (
              <div key={entry.id} className="chat-bubble chat-bubble-assistant">
                {entry.error ? (
                  <div className="chat-error-text">{entry.error}</div>
                ) : (
                  <FormattedAnswer text={entry.content} />
                )}

                {resp?.fallback_reason && (
                  <div className="chat-fallback-note">{resp.fallback_reason}</div>
                )}

                {/* Clickable Grounded Entity Citations */}
                {resp && resp.citations.length > 0 && (
                  <div className="chat-citations-wrap">
                    <div className="chat-citations-head">
                      <span>Referenced Entities ({resp.citations.length})</span>
                      {resp.highlight_node_ids.length > 0 && (
                        <button
                          type="button"
                          className="chat-highlight-all-btn"
                          onClick={() => onHighlightNodes(resp.highlight_node_ids)}
                        >
                          <Crosshair size={11} />
                          Highlight on graph
                        </button>
                      )}
                    </div>
                    <div className="chat-citations-list">
                      {resp.citations.slice(0, 14).map((c) => (
                        <button
                          key={c.id}
                          type="button"
                          className="chat-citation-chip"
                          onClick={() => handleCitationClick(c)}
                          title={`${c.node_type ?? "Entity"} · ${c.id}`}
                        >
                          <span
                            className="dot"
                            style={{ background: getEntityColor(c.node_type) }}
                          />
                          <span>{c.label}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {/* Collapsible Cypher 25 Inspection Drawer */}
                {resp && resp.cypher_queries.length > 0 && (
                  <div className="chat-cypher-box">
                    <button
                      type="button"
                      className="chat-cypher-toggle"
                      onClick={() =>
                        setExpandedCypher((prev) => ({
                          ...prev,
                          [entry.id]: !prev[entry.id],
                        }))
                      }
                    >
                      <span className="chat-cypher-toggle-left">
                        {isCypherExpanded ? (
                          <ChevronDown size={13} />
                        ) : (
                          <ChevronRight size={13} />
                        )}
                        <Terminal size={12} />
                        <span>
                          {resp.cypher_queries.length} Neo4j{" "}
                          {resp.cypher_queries.length === 1 ? "query" : "queries"} ·{" "}
                          {resp.provider === "schema_planner"
                            ? "Cypher 25 Planner"
                            : `${resp.provider ?? "LLM"}`}
                        </span>
                      </span>
                      <span className="chat-explain-badge">EXPLAIN ✓</span>
                    </button>

                    {isCypherExpanded && (
                      <div className="chat-cypher-details">
                        {resp.cypher_queries.map((q, qIdx) => (
                          <div key={qIdx} className="chat-cypher-item">
                            <div className="chat-cypher-meta">
                              <strong>{q.purpose}</strong>
                              <span>
                                {q.row_count} {q.row_count === 1 ? "row" : "rows"}
                                {q.recovered ? " · recovered" : ""}
                              </span>
                            </div>
                            <pre className="chat-cypher-pre">{q.cypher}</pre>
                            {Object.keys(q.parameters).length > 0 && (
                              <div className="chat-cypher-params">
                                Params: <code>{JSON.stringify(q.parameters)}</code>
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}

        {sending && (
          <div className="chat-bubble chat-bubble-assistant chat-loading-row">
            <Loader2 size={14} className="spin" />
            <span>Validating Cypher 25 &amp; querying Neo4j knowledge graph...</span>
          </div>
        )}

        {!sending && entries.length > 0 && latestAssistantFollowups.length > 0 && (
          <div className="chat-followup-row">
            {latestAssistantFollowups.map((q) => (
              <button
                key={q}
                type="button"
                className="chat-followup-chip"
                onClick={() => void sendQuestion(q)}
              >
                {q}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Footer Composer */}
      <form
        className="chat-composer"
        onSubmit={(e) => {
          e.preventDefault();
          void sendQuestion(input);
        }}
      >
        <textarea
          rows={1}
          className="chat-textarea"
          placeholder={`Ask about ${datasetId ?? "your supply chain graph"}...`}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void sendQuestion(input);
            }
          }}
        />
        <button
          type="submit"
          className="btn btn-primary chat-send-btn"
          disabled={sending || !input.trim()}
          title="Send question (Enter)"
          aria-label="Send question"
        >
          {sending ? <Loader2 size={14} className="spin" /> : <Send size={14} />}
        </button>
      </form>
    </aside>
  );
}
