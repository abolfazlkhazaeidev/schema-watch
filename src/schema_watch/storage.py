"""SQLite persistence for registered endpoints and schema snapshots."""

from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator


DEFAULT_DB_PATH = Path("schema_watch.db")


@dataclass(frozen=True)
class EndpointRecord:
    """Stored endpoint metadata and active baseline schema."""

    name: str
    url: str
    baseline_schema: Any
    last_status: str | None
    last_checked_at: str | None
    created_at: str


@dataclass(frozen=True)
class SnapshotRecord:
    """Historical schema capture for a monitored endpoint."""

    id: int
    endpoint_name: str
    schema: Any
    status: str
    diff_summary: list[dict[str, str]] | None
    captured_at: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SchemaStorage:
    """Manages endpoint baselines and historical check snapshots in SQLite."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        if self.db_path.parent and not self.db_path.parent.exists():
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # sqlite3.Connection.__exit__ only commits/rolls back; closing() prevents Windows file locks.
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            with conn:
                yield conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS endpoints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    url TEXT NOT NULL,
                    baseline_schema TEXT NOT NULL,
                    last_status TEXT,
                    last_checked_at TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    endpoint_id INTEGER NOT NULL,
                    schema_json TEXT,
                    status TEXT NOT NULL,
                    diff_summary TEXT,
                    captured_at TEXT NOT NULL,
                    FOREIGN KEY (endpoint_id) REFERENCES endpoints (id) ON DELETE CASCADE
                );
                """
            )

    def register_endpoint(
        self,
        name: str,
        url: str,
        baseline_schema: Any,
    ) -> EndpointRecord:
        """Register a new endpoint and save its initial baseline snapshot."""
        now = _utc_now_iso()
        serialized = json.dumps(baseline_schema, sort_keys=True)

        with self._connect() as conn:
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO endpoints (
                        name, url, baseline_schema, last_status, last_checked_at, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (name, url, serialized, "baseline", now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Endpoint '{name}' is already registered") from exc

            endpoint_id = cursor.lastrowid
            conn.execute(
                """
                INSERT INTO snapshots (endpoint_id, schema_json, status, diff_summary, captured_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (endpoint_id, serialized, "baseline", None, now),
            )

        return EndpointRecord(
            name=name,
            url=url,
            baseline_schema=baseline_schema,
            last_status="baseline",
            last_checked_at=now,
            created_at=now,
        )

    def get_endpoint(self, name: str) -> EndpointRecord | None:
        """Fetch a registered endpoint by name, or return None if missing."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT name, url, baseline_schema, last_status, last_checked_at, created_at
                FROM endpoints
                WHERE name = ?
                """,
                (name,),
            ).fetchone()

        if row is None:
            return None
        return self._row_to_endpoint(row)

    def list_endpoints(self) -> list[EndpointRecord]:
        """Return all registered endpoints ordered by name."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT name, url, baseline_schema, last_status, last_checked_at, created_at
                FROM endpoints
                ORDER BY name ASC
                """
            ).fetchall()

        return [self._row_to_endpoint(row) for row in rows]

    def update_baseline(self, name: str, new_schema: Any) -> None:
        """Replace the active baseline schema for an existing endpoint."""
        serialized = json.dumps(new_schema, sort_keys=True)
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE endpoints SET baseline_schema = ? WHERE name = ?",
                (serialized, name),
            )
            if cursor.rowcount == 0:
                raise KeyError(f"Endpoint '{name}' is not registered")

    def record_snapshot(
        self,
        name: str,
        schema: Any | None,
        status: str,
        diff_summary: list[dict[str, str]] | None = None,
    ) -> None:
        """Append a check snapshot and update the endpoint's latest status."""
        now = _utc_now_iso()
        serialized_schema = (
            json.dumps(schema, sort_keys=True) if schema is not None else None
        )
        serialized_diff = (
            json.dumps(diff_summary) if diff_summary is not None else None
        )

        with self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM endpoints WHERE name = ?",
                (name,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Endpoint '{name}' is not registered")

            endpoint_id = row["id"]
            conn.execute(
                """
                INSERT INTO snapshots (endpoint_id, schema_json, status, diff_summary, captured_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (endpoint_id, serialized_schema, status, serialized_diff, now),
            )
            conn.execute(
                """
                UPDATE endpoints
                SET last_status = ?, last_checked_at = ?
                WHERE id = ?
                """,
                (status, now, endpoint_id),
            )

    def get_history(self, name: str, limit: int = 20) -> list[SnapshotRecord]:
        """Return recent snapshots for an endpoint, newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.id, e.name AS endpoint_name, s.schema_json, s.status,
                       s.diff_summary, s.captured_at
                FROM snapshots s
                JOIN endpoints e ON e.id = s.endpoint_id
                WHERE e.name = ?
                ORDER BY s.id DESC
                LIMIT ?
                """,
                (name, limit),
            ).fetchall()

        return [
            SnapshotRecord(
                id=row["id"],
                endpoint_name=row["endpoint_name"],
                schema=json.loads(row["schema_json"])
                if row["schema_json"] is not None
                else None,
                status=row["status"],
                diff_summary=json.loads(row["diff_summary"])
                if row["diff_summary"] is not None
                else None,
                captured_at=row["captured_at"],
            )
            for row in rows
        ]

    @staticmethod
    def _row_to_endpoint(row: sqlite3.Row) -> EndpointRecord:
        return EndpointRecord(
            name=row["name"],
            url=row["url"],
            baseline_schema=json.loads(row["baseline_schema"]),
            last_status=row["last_status"],
            last_checked_at=row["last_checked_at"],
            created_at=row["created_at"],
        )
