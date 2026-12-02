"""FastAPI routes for the SupplyChainKG graph-aware conversational chatbot."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.chat.models import ChatRequest, ChatResponse, ChatStatusResponse
from app.chat.service import SupplyChainChatService
from app.config import get_settings
from app.db.neo4j_client import Neo4jClient

router = APIRouter(prefix="/api/chat", tags=["chat"])


def _get_chat_service(request: Request) -> SupplyChainChatService:
    svc = getattr(request.app.state, "chat_service", None)
    if svc is None:
        settings = get_settings()
        neo4j_client = getattr(request.app.state, "neo4j", None) or Neo4jClient(settings)
        svc = SupplyChainChatService(neo4j_client, settings)
        request.app.state.chat_service = svc
    return svc


@router.get("/status", response_model=ChatStatusResponse)
def chat_status(request: Request) -> ChatStatusResponse:
    """Inspect Neo4j connectivity, cached/live schema, Cypher 25 status, and LLM providers."""
    return _get_chat_service(request).get_status()


@router.post("/ask", response_model=ChatResponse)
def chat_ask(payload: ChatRequest, request: Request) -> ChatResponse:
    """Answer a natural-language question grounded in the SupplyChainKG Neo4j graph."""
    return _get_chat_service(request).ask(payload)
