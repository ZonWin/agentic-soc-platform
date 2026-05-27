from __future__ import annotations

import json
from typing import Any

from PLUGINS.AlertConnector.models import (
    AlertAsset,
    AlertIOC,
    AttackMapping,
    NormalizedAlert,
    SourceAlertRef,
)

SOURCE_SYSTEM = "AiLPHA"
SOURCE_ALERT_TYPE = "merge_alarm"


def map_list_item_to_ref(item: dict[str, Any], connector_name: str = "ailpha") -> SourceAlertRef:
    source_alert_id = _source_alert_id(item)
    dedup_key = _dedup_key(item)
    return SourceAlertRef(
        connector_name=connector_name,
        source_system=SOURCE_SYSTEM,
        source_alert_type=SOURCE_ALERT_TYPE,
        source_alert_id=source_alert_id,
        dedup_key=dedup_key,
        observed_start=_to_string(item.get("startTime")),
        observed_end=_to_string(item.get("endTime")),
        severity=_to_string(item.get("threatSeverity")),
        status=_to_string(item.get("alarmStatus")),
        raw_ref=dict(item),
    )


def map_detail_to_normalized_alert(
    detail: dict[str, Any],
    connector_name: str = "ailpha",
) -> NormalizedAlert:
    data = extract_payload_data(detail)
    source_alert_id = _source_alert_id(data)
    dedup_key = _dedup_key(data)
    src_ip = _scalar_or_list(data.get("srcAddress"))
    dest_ip = _scalar_or_list(data.get("destAddress"))

    return NormalizedAlert(
        connector_name=connector_name,
        source_system=SOURCE_SYSTEM,
        source_alert_type=SOURCE_ALERT_TYPE,
        source_alert_id=source_alert_id,
        dedup_key=dedup_key,
        title=_build_title(data),
        severity=_to_string(data.get("threatSeverity")),
        status=_to_string(data.get("alarmStatus")),
        description=_first_non_empty(data.get("message"), data.get("suggestion")),
        first_seen_time=_to_string(data.get("startTime")),
        last_seen_time=_to_string(data.get("endTime")),
        event_count=_to_int(data.get("eventCount")),
        src_ip=src_ip,
        src_port=data.get("srcPort"),
        dest_ip=dest_ip,
        dest_port=data.get("destPort"),
        protocol=_to_string(data.get("transProtocol") or data.get("protocol")),
        iocs=_extract_iocs(data),
        assets=_extract_assets(data),
        attack_mapping=_extract_attack_mapping(data),
        labels=_extract_labels(data),
        original_message=_to_string(data.get("message")),
        raw_detail=data,
    )


def extract_payload_data(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, dict):
        return data
    return payload


def extract_list_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        return [data]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


def _source_alert_id(data: dict[str, Any]) -> str:
    return _first_non_empty(
        data.get("baasAlarmUuid"),
        data.get("eventId"),
        _dedup_key_from_parts(data),
        default="unknown-alert",
    )


def _dedup_key(data: dict[str, Any]) -> str:
    return _first_non_empty(data.get("baasAlarmUuid"), _dedup_key_from_parts(data), default="unknown-alert")


def _dedup_key_from_parts(data: dict[str, Any]) -> str:
    parts = [
        _to_string(data.get("aggCondition")),
        _to_string(data.get("windowId")),
        _to_string(data.get("eventId")),
    ]
    non_empty_parts = [part for part in parts if part]
    return "|".join(non_empty_parts)


def _build_title(data: dict[str, Any]) -> str:
    name = _first_non_empty(data.get("alarmName"), data.get("threatName"), default="AiLPHA merge alarm")
    src = _first_value(data.get("srcAddress"))
    dest = _first_value(data.get("destAddress"))
    if src and dest:
        return f"{name} ({src} -> {dest})"
    return name


def _extract_iocs(data: dict[str, Any]) -> list[AlertIOC]:
    iocs: list[AlertIOC] = []
    for field_name in ("IoC", "requestDomain", "destDnsDomain"):
        for value in _as_list(data.get(field_name)):
            if value and not _ioc_exists(iocs, value):
                iocs.append(
                    AlertIOC(
                        value=value,
                        type=_to_string(data.get("IoCType")) if field_name == "IoC" else _infer_ioc_type(value),
                        level=_to_string(data.get("IoCLevel")),
                        source=field_name,
                    )
                )
    return iocs


def _extract_assets(data: dict[str, Any]) -> list[AlertAsset]:
    mappings = (
        ("src", "srcHostAssetId", "srcAddress"),
        ("dest", "destHostAssetId", "destAddress"),
        ("device", "deviceHostAssetId", "deviceName"),
    )
    assets: list[AlertAsset] = []
    for role, asset_field, value_field in mappings:
        asset_id = _to_string(data.get(asset_field))
        value = _first_value(data.get(value_field))
        if asset_id or value:
            assets.append(AlertAsset(role=role, asset_id=asset_id or None, value=value))
    return assets


def _extract_attack_mapping(data: dict[str, Any]) -> AttackMapping | None:
    tactic_id = _to_string(data.get("tacticId"))
    technique_id = _to_string(data.get("techniquesId"))
    kill_chain = _to_string(data.get("killChain"))
    if not any((tactic_id, technique_id, kill_chain)):
        return None
    return AttackMapping(tactic_id=tactic_id, technique_id=technique_id, kill_chain=kill_chain)


def _extract_labels(data: dict[str, Any]) -> list[str]:
    labels = ["AiLPHA", SOURCE_ALERT_TYPE]
    for value in (
        data.get("threatSeverity"),
        data.get("alarmStatus"),
        data.get("modelName"),
        data.get("subCategory"),
        data.get("IoCType"),
    ):
        labels.extend(_as_list(value))
    return _dedupe_strings(labels)


def _ioc_exists(iocs: list[AlertIOC], value: str) -> bool:
    return any(ioc.value == value for ioc in iocs)


def _infer_ioc_type(value: str) -> str | None:
    if "." in value and not value.replace(".", "").isdigit():
        return "domain"
    if value.replace(".", "").isdigit():
        return "ip"
    return None


def _first_value(value: Any) -> str | None:
    values = _as_list(value)
    return values[0] if values else None


def _scalar_or_list(value: Any) -> str | list[str] | None:
    values = _as_list(value)
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return values


def _as_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            result.extend(_as_list(item))
        return result
    if isinstance(value, tuple | set):
        result = []
        for item in value:
            result.extend(_as_list(item))
        return result
    if isinstance(value, dict):
        return [json.dumps(value, ensure_ascii=False, sort_keys=True)]
    return [str(value)]


def _first_non_empty(*values: Any, default: str | None = None) -> str:
    for value in values:
        first = _first_value(value)
        if first:
            return first
    return default or ""


def _to_string(value: Any) -> str | None:
    first = _first_value(value)
    return first if first != "" else None


def _to_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _dedupe_strings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        clean_value = str(value).strip()
        if clean_value and clean_value not in seen:
            seen.add(clean_value)
            result.append(clean_value)
    return result
