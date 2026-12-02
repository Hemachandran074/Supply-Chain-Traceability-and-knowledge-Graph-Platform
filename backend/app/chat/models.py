"""Pydantic models for the graph-aware SupplyChainKG conversational chatbot."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


LLMProviderName = Literal[
    "auto",
    "anthropic",
    "gemini",
    "groq",
    "openai",
    "ollama",
    "schema_planner",
]


class ChatTurn(BaseModel):
    """Single message turn in the conversation history."""

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=8000)


class ChatLLMOverride(BaseModel):
    """Optional runtime LLM configuration supplied from the UI session."""

    provider: LLMProviderName = "auto"
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None


class ChatRequest(BaseModel):
    """Natural-language question payload scoped to the active graph view."""

    question: str = Field(..., min_length=1, max_length=2000)
    dataset_id: str | None = None
    selected_node_id: str | None = None
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)
    llm_config: ChatLLMOverride | None = None


class EntityCitation(BaseModel):
    """Graph entity cited in a chatbot answer, clickable to focus in UI."""

    id: str
    label: str
    node_type: str | None = None
    activity_type: str | None = None
    dataset_id: str | None = None


class CypherExecutionTrace(BaseModel):
    """Transparent record of a validated Cypher query executed against Neo4j."""

    purpose: str
    cypher: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    row_count: int = 0
    explain_ok: bool = True
    plan_operators: list[str] = Field(default_factory=list)
    notifications: list[str] = Field(default_factory=list)
    error: str | None = None
    recovered: bool = False
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)


class ChatResponse(BaseModel):
    """Grounded conversational response backed by live Neo4j query execution."""

    answer: str
    dataset_id: str | None = None
    mode: Literal["llm", "schema_planner"] = "llm"
    provider: str | None = None
    model: str | None = None
    fallback_reason: str | None = None
    citations: list[EntityCitation] = Field(default_factory=list)
    highlight_node_ids: list[str] = Field(default_factory=list)
    cypher_queries: list[CypherExecutionTrace] = Field(default_factory=list)
    suggested_followups: list[str] = Field(default_factory=list)
    schema_version: str | None = None


class ChatStatusResponse(BaseModel):
    """Health & capability summary for the SupplyChainKG chat assistant."""

    neo4j_connected: bool
    neo4j_version: str | None = None
    cypher_25_enabled: bool = True
    schema_retrieved_at: str | None = None
    schema_file: str | None = None
    node_labels: list[str] = Field(default_factory=list)
    relationship_types: list[str] = Field(default_factory=list)
    datasets: list[dict[str, Any]] = Field(default_factory=list)
    configured_provider: str | None = None
    configured_model: str | None = None
    available_providers: list[str] = Field(default_factory=list)
