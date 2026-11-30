from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

import certifi
from neo4j import Driver, GraphDatabase, Session, TrustCustomCAs
from neo4j.exceptions import ServiceUnavailable, SessionExpired

from app.config import Settings
from app.domain.models import NodeType


T = TypeVar("T")


SCHEMA_STATEMENTS: list[str] = [
    *(
        f"CREATE CONSTRAINT {nt.value.lower()}_id_unique IF NOT EXISTS "
        f"FOR (n:{nt.value}) REQUIRE n.id IS UNIQUE"
        for nt in NodeType
    ),
    *(
        f"CREATE INDEX {nt.value.lower()}_dataset_idx IF NOT EXISTS "
        f"FOR (n:{nt.value}) ON (n.dataset_id)"
        for nt in NodeType
    ),
    "CREATE INDEX activity_event_type_idx IF NOT EXISTS FOR (n:ActivityEvent) ON (n.activity_type)",
    "CREATE INDEX facility_coords_idx IF NOT EXISTS FOR (n:Facility) ON (n.latitude, n.longitude)",
]


class Neo4jClient:
    """Thin Neo4j driver manager with pool liveness checks and stale-socket recovery."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._driver: Driver | None = None

    @property
    def driver(self) -> Driver:
        if self._driver is None:
            uri = self._settings.neo4j_uri.strip()
            auth = (self._settings.neo4j_username, self._settings.neo4j_password)
            pool_kwargs = {
                "connection_timeout": 15.0,
                "connection_acquisition_timeout": 30.0,
                "max_connection_lifetime": 300,
                "liveness_check_timeout": 30.0,
                "keep_alive": True,
            }
            if uri.startswith("neo4j+s://"):
                # Use certifi's CA bundle explicitly so Windows OpenSSL store quirks
                # do not break valid AuraDB TLS verification.
                self._driver = GraphDatabase.driver(
                    uri.replace("neo4j+s://", "neo4j://", 1),
                    auth=auth,
                    encrypted=True,
                    trusted_certificates=TrustCustomCAs(certifi.where()),
                    **pool_kwargs,
                )
            else:
                self._driver = GraphDatabase.driver(
                    uri,
                    auth=auth,
                    **pool_kwargs,
                )
        return self._driver

    @property
    def database(self) -> str:
        return self._settings.neo4j_database

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
            self._driver = None

    def run_session(self, fn: Callable[[Session], T]) -> T:
        """Execute a Neo4j session callback, resetting the driver pool once on stale sockets."""
        for attempt in range(2):
            try:
                with self.driver.session(database=self.database) as session:
                    return fn(session)
            except (ServiceUnavailable, SessionExpired):
                self.close()
                if attempt == 1:
                    raise
        raise RuntimeError("Unreachable retry loop state")

    def verify_connection(self) -> dict[str, object]:
        def _check(session: Session) -> dict[str, object]:
            result = session.run("RETURN 1 AS ok").single()
            constraints_res = session.run(
                "SHOW CONSTRAINTS YIELD name RETURN count(name) AS count"
            ).single()
            return {
                "connected": bool(result and result["ok"] == 1),
                "database": self.database,
                "constraints_count": int(constraints_res["count"]) if constraints_res else 0,
            }

        return self.run_session(_check)

    def init_schema(self) -> int:
        """Create canonical uniqueness constraints and indexes idempotently."""
        def _apply(session: Session) -> None:
            for stmt in SCHEMA_STATEMENTS:
                session.run(stmt).consume()

        self.run_session(_apply)
        return len(SCHEMA_STATEMENTS)
