from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any

from PLUGINS.AlertConnector.models import (
    AnalysisWriteback,
    StatusUpdateRequest,
    WritebackResult,
)
from PLUGINS.AlertConnector.state import ConnectorStateStore
from PLUGINS.AiLPHA.client import AiLPHAClient


class AiLPHAWriter:
    """Weak writeback helper for AiLPHA merge alarms."""

    def __init__(self, client: AiLPHAClient, config: dict[str, Any] | None = None):
        self.client = client
        self.config = config or {}

    def write_analysis_note(self, result: AnalysisWriteback) -> WritebackResult:
        writeback_config = self.config.get("writeback", {})
        dry_run = bool(writeback_config.get("dry_run", True) or self.client.dry_run)
        if not writeback_config.get("enabled", False):
            return WritebackResult(
                success=False,
                connector_name=result.connector_name,
                source_alert_id=result.source_alert_id,
                dedup_key=result.dedup_key,
                dry_run=dry_run,
                message="AiLPHA writeback is disabled by config.",
            )

        note = build_analysis_note(result, writeback_config)
        payload = build_note_payload(result, note, writeback_config)
        previous_dry_run = self.client.dry_run
        self.client.dry_run = dry_run
        try:
            response = self._call_update_with_retry(payload, writeback_config)
        except Exception as exc:
            if not dry_run:
                self._mark_writeback_state(result.connector_name, result.dedup_key, success=False, error_message=str(exc))
            return WritebackResult(
                success=False,
                connector_name=result.connector_name,
                source_alert_id=result.source_alert_id,
                dedup_key=result.dedup_key,
                dry_run=dry_run,
                message=str(exc),
            )
        finally:
            self.client.dry_run = previous_dry_run

        if not dry_run:
            self._mark_writeback_state(result.connector_name, result.dedup_key, success=True)
        return WritebackResult(
            success=True,
            connector_name=result.connector_name,
            source_alert_id=result.source_alert_id,
            dedup_key=result.dedup_key,
            dry_run=dry_run,
            message="dry-run: analysis note was not written to AiLPHA" if dry_run else "analysis note written",
            raw_response=response,
        )

    def update_alert_status(self, request: StatusUpdateRequest) -> WritebackResult:
        writeback_config = self.config.get("writeback", {})
        dry_run = bool(writeback_config.get("dry_run", True) or self.client.dry_run)
        if not writeback_config.get("status_update_enabled", False):
            return WritebackResult(
                success=False,
                connector_name=request.connector_name,
                source_alert_id=request.source_alert_id,
                dedup_key=request.dedup_key,
                dry_run=dry_run,
                message="AiLPHA status update is disabled by config.",
            )
        if not writeback_config.get("enabled", False):
            return WritebackResult(
                success=False,
                connector_name=request.connector_name,
                source_alert_id=request.source_alert_id,
                dedup_key=request.dedup_key,
                dry_run=dry_run,
                message="AiLPHA writeback is disabled by config.",
            )

        payload = build_status_payload(request, writeback_config)
        previous_dry_run = self.client.dry_run
        self.client.dry_run = dry_run
        try:
            response = self._call_update_with_retry(payload, writeback_config)
        except Exception as exc:
            return WritebackResult(
                success=False,
                connector_name=request.connector_name,
                source_alert_id=request.source_alert_id,
                dedup_key=request.dedup_key,
                dry_run=dry_run,
                message=str(exc),
            )
        finally:
            self.client.dry_run = previous_dry_run

        return WritebackResult(
            success=True,
            connector_name=request.connector_name,
            source_alert_id=request.source_alert_id,
            dedup_key=request.dedup_key,
            dry_run=dry_run,
            message="dry-run: status was not updated in AiLPHA" if dry_run else "status updated",
            raw_response=response,
        )

    def _call_update_with_retry(self, payload: dict[str, Any], writeback_config: dict[str, Any]) -> dict[str, Any]:
        retry_attempts = max(0, int(writeback_config.get("retry_attempts", 0)))
        retry_delay_seconds = max(0, int(writeback_config.get("retry_delay_seconds", 5)))
        last_exc: Exception | None = None

        for attempt in range(retry_attempts + 1):
            try:
                return self.client.update_merge_alarm_status(payload)
            except Exception as exc:
                last_exc = exc
                if attempt >= retry_attempts:
                    break
                logging.getLogger(__name__).warning(
                    "AiLPHA writeback failed; retrying attempt %s/%s in %s second(s): %s",
                    attempt + 1,
                    retry_attempts,
                    retry_delay_seconds,
                    exc,
                )
                if retry_delay_seconds:
                    time.sleep(retry_delay_seconds)
        assert last_exc is not None
        raise last_exc

    def _mark_writeback_state(
        self,
        connector_name: str,
        dedup_key: str,
        success: bool,
        error_message: str | None = None,
    ) -> None:
        sqlite_path = self.config.get("state", {}).get("sqlite_path")
        if not sqlite_path:
            return
        try:
            ConnectorStateStore(sqlite_path).mark_writeback(
                connector_name=connector_name,
                dedup_key=dedup_key,
                success=success,
                error_message=error_message,
            )
        except Exception as exc:
            logging.getLogger(__name__).warning("Failed to update AiLPHA writeback state: %s", exc)


def build_analysis_note(result: AnalysisWriteback, writeback_config: dict[str, Any]) -> str:
    prefix = writeback_config.get("note_prefix", "[ASP AI-assisted triage]")
    generated_at = result.generated_at or datetime.now().astimezone().isoformat()
    evidence = _numbered_lines(result.evidence) or "None"
    actions = _numbered_lines(result.recommended_actions) or "None"
    detail_url = result.detail_url or "N/A"
    recommended_severity = result.recommended_severity or "N/A"
    confidence = "N/A" if result.confidence is None else str(result.confidence)

    note = "\n".join(
        [
            prefix,
            f"Summary: {result.summary}",
            f"Recommended severity: {recommended_severity}",
            f"Confidence: {confidence}",
            "Key evidence:",
            evidence,
            "Recommended actions:",
            actions,
            f"Detail URL: {detail_url}",
            f"Generated at: {generated_at}",
            "Notice: This is AI-assisted triage output and is not an automatic disposition.",
        ]
    )
    max_length = int(writeback_config.get("max_note_length", 3000))
    return trim_note(note, max_length=max_length)


def build_note_payload(result: AnalysisWriteback, note: str, writeback_config: dict[str, Any]) -> dict[str, Any]:
    raw = result.raw_analysis or {}
    payload = _base_locator_payload(result.source_alert_id, result.dedup_key, raw)
    payload.update(
        {
            "alarmNotes": note,
            "url": result.detail_url or raw.get("url") or "",
            "alarmSource": writeback_config.get("alarm_source", "ASP-AI"),
        }
    )
    return _drop_empty_values(payload)


def build_status_payload(request: StatusUpdateRequest, writeback_config: dict[str, Any]) -> dict[str, Any]:
    raw = request.raw_analysis or {}
    payload = _base_locator_payload(request.source_alert_id, request.dedup_key, raw)
    payload.update(
        {
            "alarmStatus": request.target_status,
            "alarmNotes": request.reason,
            "operator": request.operator or raw.get("operator") or "",
            "alarmSource": writeback_config.get("alarm_source", "ASP-AI"),
        }
    )
    return _drop_empty_values(payload)


def trim_note(note: str, max_length: int = 3000) -> str:
    if max_length <= 0 or len(note) <= max_length:
        return note
    suffix = "\n[truncated]"
    if max_length <= len(suffix):
        return note[:max_length]
    return note[: max_length - len(suffix)].rstrip() + suffix


def _base_locator_payload(source_alert_id: str, dedup_key: str, raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "baasAlarmUuid": source_alert_id,
        "dedupKey": dedup_key,
        "condition": _first_non_empty(raw.get("condition"), raw.get("aggCondition")),
        "aggCondition": raw.get("aggCondition"),
        "windowId": raw.get("windowId"),
        "startTime": raw.get("startTime"),
        "endTime": raw.get("endTime"),
    }


def _numbered_lines(values: list[str]) -> str:
    lines = []
    for index, value in enumerate(values, start=1):
        clean_value = str(value).strip()
        if clean_value:
            lines.append(f"{index}. {clean_value}")
    return "\n".join(lines)


def _first_non_empty(*values: Any) -> str:
    for value in values:
        if value is not None and str(value).strip():
            return str(value)
    return ""


def _drop_empty_values(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if value is not None and value != ""}
