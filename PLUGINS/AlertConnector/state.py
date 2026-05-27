from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from PLUGINS.AlertConnector.models import SourceAlertRef, StateRecord


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ConnectorStateStore:
    """SQLite-backed state store for connector deduplication and retry tracking."""

    def __init__(self, sqlite_path: str | Path):
        self.sqlite_path = Path(sqlite_path)
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.sqlite_path)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _init_db(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS processed_alerts (
                    connector_name TEXT NOT NULL,
                    dedup_key TEXT NOT NULL,
                    source_alert_id TEXT NOT NULL,
                    source_alert_type TEXT,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    detail_hash TEXT,
                    publish_status TEXT,
                    stream_name TEXT,
                    asp_stream_message_id TEXT,
                    asp_alert_id TEXT,
                    asp_case_id TEXT,
                    analysis_status TEXT,
                    writeback_status TEXT,
                    writeback_at TEXT,
                    error_message TEXT,
                    PRIMARY KEY (connector_name, dedup_key)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_processed_alerts_writeback
                ON processed_alerts (connector_name, writeback_status, analysis_status)
                """
            )

    def get(self, connector_name: str, dedup_key: str) -> StateRecord | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT * FROM processed_alerts
                WHERE connector_name = ? AND dedup_key = ?
                """,
                (connector_name, dedup_key),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_model(row)

    def mark_seen(self, ref: SourceAlertRef, detail_hash: str | None = None) -> None:
        now = utc_now_iso()
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO processed_alerts (
                    connector_name,
                    dedup_key,
                    source_alert_id,
                    source_alert_type,
                    first_seen_at,
                    last_seen_at,
                    detail_hash,
                    publish_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(connector_name, dedup_key) DO UPDATE SET
                    source_alert_id = excluded.source_alert_id,
                    source_alert_type = excluded.source_alert_type,
                    last_seen_at = excluded.last_seen_at,
                    detail_hash = COALESCE(excluded.detail_hash, processed_alerts.detail_hash)
                """,
                (
                    ref.connector_name,
                    ref.dedup_key,
                    ref.source_alert_id,
                    ref.source_alert_type,
                    now,
                    now,
                    detail_hash,
                    "seen",
                ),
            )

    def mark_published(
        self,
        ref: SourceAlertRef,
        detail_hash: str,
        stream_name: str,
        message_id: str | None,
    ) -> None:
        now = utc_now_iso()
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO processed_alerts (
                    connector_name,
                    dedup_key,
                    source_alert_id,
                    source_alert_type,
                    first_seen_at,
                    last_seen_at,
                    detail_hash,
                    publish_status,
                    stream_name,
                    asp_stream_message_id,
                    error_message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT(connector_name, dedup_key) DO UPDATE SET
                    source_alert_id = excluded.source_alert_id,
                    source_alert_type = excluded.source_alert_type,
                    last_seen_at = excluded.last_seen_at,
                    detail_hash = excluded.detail_hash,
                    publish_status = excluded.publish_status,
                    stream_name = excluded.stream_name,
                    asp_stream_message_id = excluded.asp_stream_message_id,
                    error_message = NULL
                """,
                (
                    ref.connector_name,
                    ref.dedup_key,
                    ref.source_alert_id,
                    ref.source_alert_type,
                    now,
                    now,
                    detail_hash,
                    "published",
                    stream_name,
                    message_id,
                ),
            )

    def mark_analysis_linked(
        self,
        connector_name: str,
        dedup_key: str,
        asp_alert_id: str | None = None,
        asp_case_id: str | None = None,
        analysis_status: str = "requested",
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE processed_alerts
                SET asp_alert_id = COALESCE(?, asp_alert_id),
                    asp_case_id = COALESCE(?, asp_case_id),
                    analysis_status = ?
                WHERE connector_name = ? AND dedup_key = ?
                """,
                (asp_alert_id, asp_case_id, analysis_status, connector_name, dedup_key),
            )

    def mark_writeback(
        self,
        connector_name: str,
        dedup_key: str,
        success: bool,
        error_message: str | None = None,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE processed_alerts
                SET writeback_status = ?,
                    writeback_at = ?,
                    error_message = ?
                WHERE connector_name = ? AND dedup_key = ?
                """,
                (
                    "written" if success else "failed",
                    utc_now_iso() if success else None,
                    error_message,
                    connector_name,
                    dedup_key,
                ),
            )

    def mark_error(
        self,
        connector_name: str,
        dedup_key: str,
        error_message: str,
        ref: SourceAlertRef | None = None,
    ) -> None:
        now = utc_now_iso()
        source_alert_id = ref.source_alert_id if ref else dedup_key
        source_alert_type = ref.source_alert_type if ref else None
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO processed_alerts (
                    connector_name,
                    dedup_key,
                    source_alert_id,
                    source_alert_type,
                    first_seen_at,
                    last_seen_at,
                    publish_status,
                    error_message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(connector_name, dedup_key) DO UPDATE SET
                    last_seen_at = excluded.last_seen_at,
                    publish_status = excluded.publish_status,
                    error_message = excluded.error_message
                """,
                (
                    connector_name,
                    dedup_key,
                    source_alert_id,
                    source_alert_type,
                    now,
                    now,
                    "failed",
                    error_message,
                ),
            )

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> StateRecord:
        data = dict(row)
        for field_name in ("first_seen_at", "last_seen_at", "writeback_at"):
            value = data.get(field_name)
            if isinstance(value, str) and value:
                data[field_name] = datetime.fromisoformat(value)
        return StateRecord(**data)
