from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

from PLUGINS.AlertConnector.models import NormalizedAlert
from PLUGINS.AlertConnector.state import ConnectorStateStore
from PLUGINS.SIRP.correlation import Correlation
from PLUGINS.SIRP.sirpcoremodel import (
    AlertAction,
    AlertAnalyticType,
    AlertModel,
    AlertPolicyType,
    AlertRiskLevel,
    AlertStatus,
    ArtifactModel,
    ArtifactName,
    ArtifactRole,
    ArtifactType,
    CaseModel,
    CasePriority,
    CaseStatus,
    Confidence,
    Disposition,
    Impact,
    ProductCategory,
    Severity,
)

try:
    from Lib.basemodule import BaseModule
except ModuleNotFoundError:
    class BaseModule:  # type: ignore[no-redef]
        THREAD_NUM = 1

        def __init__(self):
            self.logger = logging.getLogger(__name__)

        @property
        def module_name(self) -> str:
            return "AiLPHA-Merge-Alarm"

        def read_stream_message(self) -> dict[str, Any]:
            raise RuntimeError("BaseModule is unavailable in the current offline environment.")


ANALYSIS_COOLDOWN_MINUTES = 3
CORRELATION_WINDOW = "24h"


class Module(BaseModule):
    THREAD_NUM = 1

    def __init__(self):
        super().__init__()

    def run(self):
        raw_alert = self.read_stream_message()
        result = handle_alert_message(raw_alert, module_name=self.module_name)
        self.logger.info(
            "AiLPHA alert processed: alert_row_id=%s case_row_id=%s correlation_uid=%s",
            result["alert_row_id"],
            result["case_row_id"],
            result["correlation_uid"],
        )
        return True


def handle_alert_message(raw_alert: dict[str, Any], module_name: str = "AiLPHA-Merge-Alarm") -> dict[str, str]:
    alert = parse_normalized_alert(raw_alert)
    alert_model = build_alert_model(alert, module_name=module_name)

    from PLUGINS.SIRP.sirpapi import Alert

    saved_alert_row_id = Alert.create(alert_model)
    case_row_id = create_or_update_case(alert, alert_model, saved_alert_row_id)
    mark_connector_analysis_linked(alert, saved_alert_row_id, case_row_id)

    return {
        "alert_row_id": saved_alert_row_id,
        "case_row_id": case_row_id,
        "correlation_uid": alert_model.correlation_uid or "",
    }


def parse_normalized_alert(raw_alert: dict[str, Any]) -> NormalizedAlert:
    return NormalizedAlert(**raw_alert)


def build_alert_model(alert: NormalizedAlert, module_name: str = "AiLPHA-Merge-Alarm") -> AlertModel:
    severity = map_severity(alert.severity)
    event_time = parse_alert_time(alert.first_seen_time or alert.last_seen_time)
    last_seen_time = parse_alert_time(alert.last_seen_time or alert.first_seen_time)
    correlation_uid = build_correlation_uid(alert, module_name, event_time)
    raw_detail = alert.raw_detail or {}
    attack_mapping = alert.attack_mapping

    alert_model = AlertModel(
        title=alert.title,
        severity=severity,
        status=AlertStatus.NEW,
        status_detail=f"Source status: {alert.status or 'unknown'}",
        disposition=Disposition.DETECTED,
        action=AlertAction.OBSERVED,
        rule_id=first_non_empty(raw_detail.get("ruleId"), module_name),
        rule_name=first_non_empty(raw_detail.get("alarmName"), raw_detail.get("threatName"), alert.title),
        source_uid=alert.source_alert_id,
        correlation_uid=correlation_uid,
        analytic_type=AlertAnalyticType.RULE,
        analytic_name="AiLPHA Merge Alarm",
        analytic_desc="AiLPHA merged alarm ingested through the API alert connector.",
        product_category=ProductCategory.SIEM,
        product_name="AiLPHA",
        product_vendor="AiLPHA",
        product_feature="Merge Alarm",
        first_seen_time=event_time,
        last_seen_time=last_seen_time,
        desc=build_alert_description(alert),
        data_sources=["ailpha.merge_alarm"],
        labels=dedupe_strings([*alert.labels, "ailpha", "merge_alarm", f"severity:{alert.severity or 'unknown'}"]),
        raw_data=json.dumps(alert.model_dump(mode="json"), ensure_ascii=False),
        unmapped=json.dumps(build_unmapped(alert), ensure_ascii=False),
        tactic=first_non_empty(
            attack_mapping.kill_chain if attack_mapping else None,
            attack_mapping.tactic_id if attack_mapping else None,
        ),
        technique=attack_mapping.technique_id if attack_mapping else None,
        mitigation=first_non_empty(raw_detail.get("suggestion"), alert.description),
        policy_type=AlertPolicyType.OTHER,
        impact=map_impact(severity),
        confidence=map_confidence(severity),
        risk_level=map_risk_level(severity),
    )

    artifacts = extract_artifacts(alert)
    if artifacts:
        alert_model.artifacts = artifacts
    return alert_model


def create_or_update_case(alert: NormalizedAlert, alert_model: AlertModel, saved_alert_row_id: str) -> str:
    from PLUGINS.SIRP.sirpapi import Case

    existing_case = Case.get_by_correlation_uid(alert_model.correlation_uid, lazy_load=True)
    if existing_case:
        existing_alerts = existing_case.alerts or []
        updated_alerts = existing_alerts
        if saved_alert_row_id not in updated_alerts:
            updated_alerts = [*existing_alerts, saved_alert_row_id]

        update_case = CaseModel(alerts=updated_alerts, row_id=existing_case.row_id)
        if severity_rank(alert_model.severity) > severity_rank(existing_case.severity):
            update_case.severity = alert_model.severity
            update_case.impact = alert_model.impact
            update_case.priority = map_case_priority(alert_model.severity)
        Case.update(update_case)
        Case.mark_analysis_requested(row_id=existing_case.row_id, cooldown_minutes=ANALYSIS_COOLDOWN_MINUTES)
        return existing_case.row_id

    new_case = build_case_model(alert, alert_model, saved_alert_row_id)
    created_case_row_id = Case.create(new_case)
    Case.mark_analysis_requested(row_id=created_case_row_id, cooldown_minutes=ANALYSIS_COOLDOWN_MINUTES)
    return created_case_row_id


def build_case_model(alert: NormalizedAlert, alert_model: AlertModel, saved_alert_row_id: str) -> CaseModel:
    return CaseModel(
        title=f"AiLPHA Investigation: {alert.title}",
        status=CaseStatus.NEW,
        severity=alert_model.severity,
        impact=alert_model.impact,
        priority=map_case_priority(alert_model.severity),
        confidence=alert_model.confidence,
        description=(
            f"AiLPHA merged alarm requires secondary triage. "
            f"Source alert id: {alert.source_alert_id}. "
            f"Summary: {alert.description or alert.title}"
        ),
        category=ProductCategory.SIEM,
        tags=dedupe_strings(["ailpha", "merge_alarm", *(alert.labels or [])]),
        correlation_uid=alert_model.correlation_uid,
        alerts=[saved_alert_row_id],
    )


def mark_connector_analysis_linked(alert: NormalizedAlert, alert_row_id: str, case_row_id: str) -> None:
    try:
        from PLUGINS.AiLPHA.poller import load_config

        config = load_config()
        sqlite_path = config.get("state", {}).get("sqlite_path")
        if not sqlite_path:
            return
        state_store = ConnectorStateStore(sqlite_path)
        state_store.mark_analysis_linked(
            connector_name=alert.connector_name,
            dedup_key=alert.dedup_key,
            asp_alert_id=alert_row_id,
            asp_case_id=case_row_id,
            analysis_status="requested",
        )
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to update AiLPHA connector state: %s", exc)


def extract_artifacts(alert: NormalizedAlert) -> list[ArtifactModel]:
    artifacts: list[ArtifactModel] = []

    for src_ip in as_values(alert.src_ip):
        artifacts.append(
            ArtifactModel(
                type=ArtifactType.IP_ADDRESS,
                role=ArtifactRole.ACTOR,
                value=src_ip,
                name=ArtifactName.SOURCE_IP,
            )
        )
    for dest_ip in as_values(alert.dest_ip):
        artifacts.append(
            ArtifactModel(
                type=ArtifactType.IP_ADDRESS,
                role=ArtifactRole.TARGET,
                value=dest_ip,
                name=ArtifactName.DESTINATION_IP,
            )
        )
    if alert.src_port:
        artifacts.append(
            ArtifactModel(
                type=ArtifactType.PORT,
                role=ArtifactRole.ACTOR,
                value=str(alert.src_port),
                name=ArtifactName.SOURCE_PORT,
            )
        )
    if alert.dest_port:
        artifacts.append(
            ArtifactModel(
                type=ArtifactType.PORT,
                role=ArtifactRole.TARGET,
                value=str(alert.dest_port),
                name=ArtifactName.DESTINATION_PORT,
            )
        )

    for ioc in alert.iocs:
        artifacts.append(
            ArtifactModel(
                type=map_ioc_artifact_type(ioc.type, ioc.value),
                role=ArtifactRole.RELATED,
                value=ioc.value,
                name=map_ioc_artifact_name(ioc.type),
            )
        )

    for asset in alert.assets:
        if asset.asset_id:
            artifacts.append(
                ArtifactModel(
                    type=ArtifactType.RESOURCE_UID,
                    role=map_asset_role(asset.role),
                    value=asset.asset_id,
                    name=ArtifactName.ASSET_ID,
                )
            )
        if asset.value:
            artifacts.append(
                ArtifactModel(
                    type=ArtifactType.RESOURCE,
                    role=map_asset_role(asset.role),
                    value=asset.value,
                    name=ArtifactName.DEVICE_NAME if asset.role == "device" else ArtifactName.HOST,
                )
            )

    return dedupe_artifacts(artifacts)


def build_correlation_uid(alert: NormalizedAlert, module_name: str, event_time: datetime) -> str:
    raw_detail = alert.raw_detail or {}
    primary_key = first_non_empty(raw_detail.get("aggCondition"), alert.dedup_key, alert.source_alert_id)
    keys = [key for key in [alert.source_system, primary_key] if key]
    return Correlation.generate_correlation_uid(
        rule_id=module_name,
        time_window=CORRELATION_WINDOW,
        keys=keys,
        timestamp=event_time,
    )


def build_alert_description(alert: NormalizedAlert) -> str:
    ioc_values = [ioc.value for ioc in alert.iocs]
    parts = [
        f"Title: {alert.title}",
        f"Source alert id: {alert.source_alert_id}",
        f"Status: {alert.status or 'unknown'}",
        f"Severity: {alert.severity or 'unknown'}",
        f"Time window: {alert.first_seen_time or 'unknown'} -> {alert.last_seen_time or 'unknown'}",
        f"Source: {', '.join(as_values(alert.src_ip)) or 'unknown'}",
        f"Destination: {', '.join(as_values(alert.dest_ip)) or 'unknown'}",
        f"IOC: {', '.join(ioc_values) if ioc_values else 'none'}",
    ]
    if alert.description:
        parts.append(f"Description: {alert.description}")
    if alert.original_message and alert.original_message != alert.description:
        parts.append(f"Message: {alert.original_message}")
    return "\n".join(parts)


def build_unmapped(alert: NormalizedAlert) -> dict[str, Any]:
    return {
        "connector_name": alert.connector_name,
        "source_system": alert.source_system,
        "source_alert_type": alert.source_alert_type,
        "dedup_key": alert.dedup_key,
        "event_count": alert.event_count,
        "protocol": alert.protocol,
        "iocs": [ioc.model_dump(mode="json") for ioc in alert.iocs],
        "assets": [asset.model_dump(mode="json") for asset in alert.assets],
        "attack_mapping": alert.attack_mapping.model_dump(mode="json") if alert.attack_mapping else None,
        "raw_detail": alert.raw_detail,
    }


def map_severity(value: str | None) -> Severity:
    normalized = (value or "").strip().lower()
    mapping = {
        "critical": Severity.CRITICAL,
        "crit": Severity.CRITICAL,
        "high": Severity.HIGH,
        "medium": Severity.MEDIUM,
        "mid": Severity.MEDIUM,
        "low": Severity.LOW,
        "info": Severity.INFORMATIONAL,
        "informational": Severity.INFORMATIONAL,
    }
    return mapping.get(normalized, Severity.UNKNOWN)


def map_risk_level(severity: Severity | None) -> AlertRiskLevel:
    mapping = {
        Severity.CRITICAL: AlertRiskLevel.CRITICAL,
        Severity.HIGH: AlertRiskLevel.HIGH,
        Severity.MEDIUM: AlertRiskLevel.MEDIUM,
        Severity.LOW: AlertRiskLevel.LOW,
        Severity.INFORMATIONAL: AlertRiskLevel.INFO,
    }
    return mapping.get(severity, AlertRiskLevel.OTHER)


def map_impact(severity: Severity | None) -> Impact:
    mapping = {
        Severity.CRITICAL: Impact.CRITICAL,
        Severity.HIGH: Impact.HIGH,
        Severity.MEDIUM: Impact.MEDIUM,
        Severity.LOW: Impact.LOW,
        Severity.INFORMATIONAL: Impact.LOW,
    }
    return mapping.get(severity, Impact.UNKNOWN)


def map_confidence(severity: Severity | None) -> Confidence:
    if severity in {Severity.CRITICAL, Severity.HIGH}:
        return Confidence.HIGH
    if severity == Severity.MEDIUM:
        return Confidence.MEDIUM
    if severity in {Severity.LOW, Severity.INFORMATIONAL}:
        return Confidence.LOW
    return Confidence.UNKNOWN


def map_case_priority(severity: Severity | None) -> CasePriority:
    mapping = {
        Severity.CRITICAL: CasePriority.CRITICAL,
        Severity.HIGH: CasePriority.HIGH,
        Severity.MEDIUM: CasePriority.MEDIUM,
        Severity.LOW: CasePriority.LOW,
        Severity.INFORMATIONAL: CasePriority.LOW,
    }
    return mapping.get(severity, CasePriority.UNKNOWN)


def severity_rank(severity: Severity | None) -> int:
    order = {
        Severity.UNKNOWN: 0,
        Severity.INFORMATIONAL: 1,
        Severity.LOW: 2,
        Severity.MEDIUM: 3,
        Severity.HIGH: 4,
        Severity.CRITICAL: 5,
    }
    return order.get(severity or Severity.UNKNOWN, 0)


def map_ioc_artifact_type(ioc_type: str | None, value: str) -> ArtifactType:
    normalized_type = (ioc_type or "").strip().lower()
    normalized_value = value.strip().lower()
    if normalized_type in {"ip", "ipv4", "ipv6"} or is_ip_like(normalized_value):
        return ArtifactType.IP_ADDRESS
    if normalized_type in {"hash", "md5", "sha1", "sha256"}:
        return ArtifactType.HASH
    if normalized_type in {"url", "uri"}:
        return ArtifactType.UNIFORM_RESOURCE_LOCATOR
    if normalized_type in {"domain", "dns"} or "." in normalized_value:
        return ArtifactType.URL_STRING
    return ArtifactType.OTHER


def map_ioc_artifact_name(ioc_type: str | None) -> ArtifactName:
    normalized_type = (ioc_type or "").strip().lower()
    if normalized_type in {"domain", "dns"}:
        return ArtifactName.DOMAIN
    if normalized_type in {"url", "uri"}:
        return ArtifactName.URL
    if normalized_type in {"ip", "ipv4", "ipv6"}:
        return ArtifactName.REMOTE_IP
    if normalized_type in {"hash", "md5", "sha1", "sha256"}:
        return ArtifactName.FILE_HASH
    return ArtifactName.IOC


def map_asset_role(role: str | None) -> ArtifactRole:
    normalized = (role or "").strip().lower()
    if normalized == "src":
        return ArtifactRole.ACTOR
    if normalized == "dest":
        return ArtifactRole.TARGET
    if normalized == "device":
        return ArtifactRole.RELATED
    return ArtifactRole.RELATED


def parse_alert_time(value: str | None) -> datetime:
    if not value:
        return datetime.now().astimezone()
    normalized = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return parsed


def as_values(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        values: list[str] = []
        for item in value:
            values.extend(as_values(item))
        return values
    return [str(value)]


def first_non_empty(*values: Any) -> str:
    for value in values:
        for item in as_values(value):
            if item:
                return item
    return ""


def dedupe_strings(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        clean_value = str(value).strip()
        if clean_value and clean_value not in seen:
            seen.add(clean_value)
            result.append(clean_value)
    return result


def dedupe_artifacts(artifacts: list[ArtifactModel]) -> list[ArtifactModel]:
    result: list[ArtifactModel] = []
    seen: set[tuple[str, str, str, str]] = set()
    for artifact in artifacts:
        key = (
            str(artifact.name or ""),
            str(artifact.type or ""),
            str(artifact.role or ""),
            str(artifact.value or "").strip().lower(),
        )
        if key[3] and key not in seen:
            seen.add(key)
            result.append(artifact)
    return result


def is_ip_like(value: str) -> bool:
    parts = value.split(".")
    if len(parts) != 4:
        return False
    try:
        return all(0 <= int(part) <= 255 for part in parts)
    except ValueError:
        return False
