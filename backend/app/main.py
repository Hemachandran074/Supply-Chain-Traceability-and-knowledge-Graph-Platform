from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from neo4j.exceptions import ServiceUnavailable, SessionExpired

from app.api.routes import router as graph_router
from app.api.chat_routes import router as chat_router
from app.config import get_settings
from app.db.neo4j_client import Neo4jClient
from app.domain.models import (
    ActivityType,
    CompletenessStatus,
    ConfidenceLevel,
    EdgeType,
    NodeType,
)


def create_app() -> FastAPI:
    settings = get_settings()
    neo4j_client = Neo4jClient(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.neo4j = neo4j_client
        try:
            neo4j_client.verify_connection()
            neo4j_client.init_schema()
        except Exception as exc:
            app.state.neo4j_startup_error = str(exc)
        else:
            app.state.neo4j_startup_error = None
        yield
        neo4j_client.close()

    app = FastAPI(
        title="SupplyChainKG API",
        version="0.1.0",
        description="Hybrid supply-chain knowledge graph backend (FastAPI + Neo4j)",
        lifespan=lifespan,
    )

    allow_all = "*" in settings.cors_origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if allow_all else settings.cors_origins,
        allow_origin_regex=None if allow_all else (settings.cors_origin_regex or None),
        allow_credentials=not allow_all,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(graph_router)
    app.include_router(chat_router)

    @app.exception_handler(ServiceUnavailable)
    @app.exception_handler(SessionExpired)
    def neo4j_unavailable_handler(
        _request: Request, exc: Exception
    ) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={
                "detail": (
                    "Neo4j database connection timed out or is currently unreachable. "
                    f"Please retry or verify the AuraDB instance is running. ({exc})"
                )
            },
        )

    @app.get("/api/health")
    def health() -> dict[str, object]:
        try:
            status = neo4j_client.verify_connection()
            return {
                "status": "ok",
                "neo4j": status,
            }
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Neo4j connection failed: {exc}",
            ) from exc

    @app.get("/api/schema")
    def schema_metadata() -> dict[str, object]:
        return {
            "node_types": [item.value for item in NodeType],
            "activity_types": [item.value for item in ActivityType],
            "edge_types": [item.value for item in EdgeType],
            "confidence_levels": [item.value for item in ConfidenceLevel],
            "completeness_statuses": [item.value for item in CompletenessStatus],
        }

    return app


app = create_app()
