from __future__ import annotations

from typing import Any

from PLUGINS.AlertConnector.base import BaseAlertConnector
from PLUGINS.AlertConnector.models import (
    AnalysisWriteback,
    NormalizedAlert,
    PollWindow,
    SourceAlertRef,
    StatusUpdateRequest,
    WritebackResult,
)
from PLUGINS.AiLPHA.client import AiLPHAClient
from PLUGINS.AiLPHA.mapper import (
    extract_list_items,
    map_detail_to_normalized_alert,
    map_list_item_to_ref,
)
from PLUGINS.AiLPHA.writer import AiLPHAWriter


class AiLPHAConnector(BaseAlertConnector):
    """AiLPHA merge-alarm connector."""

    connector_name = "ailpha"
    source_system = "AiLPHA"

    def __init__(self, client: AiLPHAClient, config: dict[str, Any] | None = None):
        self.client = client
        self.config = config or {}
        self.writer = AiLPHAWriter(client=client, config=self.config)

    def list_alerts(self, window: PollWindow) -> list[SourceAlertRef]:
        polling_config = self.config.get("polling", {})
        page_size = int(window.filters.get("page_size") or polling_config.get("page_size") or window.page_size)
        max_alerts = int(polling_config.get("max_alerts_per_run", 50))
        order_by = window.filters.get("order_by") or polling_config.get("order_by", "endTime desc")
        condition = window.filters.get("condition") or polling_config.get("condition", "")
        severities = window.filters.get("severities", polling_config.get("severities", []))
        statuses = window.filters.get("statuses", polling_config.get("statuses", []))

        refs: list[SourceAlertRef] = []
        page = window.page
        total: int | None = None

        while len(refs) < max_alerts:
            payload = self.client.list_merge_alarms(
                start_time=window.start_time,
                end_time=window.end_time,
                page=page,
                size=page_size,
                condition=condition,
                order_by=order_by,
            )
            items = extract_list_items(payload)
            total = _read_total(payload, total)
            if not items:
                break

            for item in items:
                if not _matches_any(item.get("threatSeverity"), severities):
                    continue
                if not _matches_any(item.get("alarmStatus"), statuses):
                    continue
                refs.append(map_list_item_to_ref(item, self.connector_name))
                if len(refs) >= max_alerts:
                    break

            if len(items) < page_size:
                break
            if total is not None and page * page_size >= total:
                break
            page += 1

        return refs

    def get_alert_detail(self, ref: SourceAlertRef) -> dict[str, Any]:
        agg_condition = _required_ref_value(ref, "aggCondition")
        window_id = _required_ref_value(ref, "windowId")
        return self.client.get_merge_alarm_detail(
            agg_condition=agg_condition,
            window_id=window_id,
            source_alert_id=ref.source_alert_id,
        )

    def normalize_alert(self, detail: dict[str, Any]) -> NormalizedAlert:
        return map_detail_to_normalized_alert(detail, self.connector_name)

    def write_analysis_note(self, result: AnalysisWriteback) -> WritebackResult:
        return self.writer.write_analysis_note(result)

    def update_alert_status(self, request: StatusUpdateRequest) -> WritebackResult:
        return self.writer.update_alert_status(request)


def _required_ref_value(ref: SourceAlertRef, field_name: str) -> str:
    value = ref.raw_ref.get(field_name)
    if value is None or value == "":
        raise ValueError(f"AiLPHA alert ref is missing {field_name}.")
    return str(value)


def _matches_any(value: Any, allowed_values: list[str] | tuple[str, ...] | set[str] | None) -> bool:
    if not allowed_values:
        return True
    source_values = {_normalize_match_value(item) for item in _as_values(value)}
    allowed = {_normalize_match_value(item) for item in allowed_values}
    return bool(source_values & allowed)


def _as_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if item is not None and item != ""]
    return [str(value)]


def _normalize_match_value(value: Any) -> str:
    return str(value).strip().lower()


def _read_total(payload: dict[str, Any], fallback: int | None) -> int | None:
    try:
        return int(payload.get("total"))
    except (TypeError, ValueError, AttributeError):
        return fallback
