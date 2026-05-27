from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class PollWindow(BaseModel):
    """A polling window passed to a connector."""

    start_time: str | None = Field(default=None, description="Source-system start time string.")
    end_time: str | None = Field(default=None, description="Source-system end time string.")
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1)
    filters: dict[str, Any] = Field(default_factory=dict)


class SourceAlertRef(BaseModel):
    """Small source alert reference returned by list_alerts."""

    connector_name: str
    source_system: str
    source_alert_type: str
    source_alert_id: str
    dedup_key: str
    observed_start: str | None = None
    observed_end: str | None = None
    severity: str | None = None
    status: str | None = None
    raw_ref: dict[str, Any] = Field(default_factory=dict)


class AlertIOC(BaseModel):
    value: str
    type: str | None = None
    level: str | None = None
    source: str | None = None


class AlertAsset(BaseModel):
    role: str
    asset_id: str | None = None
    value: str | None = None
    type: str | None = None


class AttackMapping(BaseModel):
    tactic_id: str | None = None
    technique_id: str | None = None
    kill_chain: str | None = None


class NormalizedAlert(BaseModel):
    """Connector-neutral alert payload sent to ASP streams."""

    connector_name: str
    source_system: str
    source_alert_type: str
    source_alert_id: str
    dedup_key: str
    title: str
    severity: str | None = None
    status: str | None = None
    description: str | None = None
    first_seen_time: str | None = None
    last_seen_time: str | None = None
    event_count: int | None = None
    src_ip: str | list[str] | None = None
    src_port: int | str | None = None
    dest_ip: str | list[str] | None = None
    dest_port: int | str | None = None
    protocol: str | None = None
    iocs: list[AlertIOC] = Field(default_factory=list)
    assets: list[AlertAsset] = Field(default_factory=list)
    attack_mapping: AttackMapping | None = None
    labels: list[str] = Field(default_factory=list)
    original_message: str | None = None
    raw_detail: dict[str, Any] = Field(default_factory=dict)


class AnalysisWriteback(BaseModel):
    """AI analysis content to write back to the source system."""

    connector_name: str
    source_system: str
    source_alert_type: str
    source_alert_id: str
    dedup_key: str
    summary: str
    evidence: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    detail_url: str | None = None
    confidence: str | float | None = None
    recommended_severity: str | None = None
    generated_at: str | None = None
    raw_analysis: dict[str, Any] = Field(default_factory=dict)


class StatusUpdateRequest(BaseModel):
    """Explicit source alert status update request."""

    connector_name: str
    source_system: str
    source_alert_type: str
    source_alert_id: str
    dedup_key: str
    target_status: str
    reason: str
    operator: str | None = None
    raw_analysis: dict[str, Any] = Field(default_factory=dict)


class WritebackResult(BaseModel):
    success: bool
    connector_name: str
    source_alert_id: str
    dedup_key: str
    dry_run: bool = False
    message: str = ""
    raw_response: dict[str, Any] | None = None


class PublishResult(BaseModel):
    success: bool
    stream_name: str
    source_alert_id: str
    dedup_key: str
    message_id: str | None = None
    dry_run: bool = False
    message: str = ""


class StateRecord(BaseModel):
    connector_name: str
    dedup_key: str
    source_alert_id: str
    source_alert_type: str | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None
    detail_hash: str | None = None
    publish_status: str | None = None
    stream_name: str | None = None
    asp_stream_message_id: str | None = None
    asp_alert_id: str | None = None
    asp_case_id: str | None = None
    analysis_status: str | None = None
    writeback_status: str | None = None
    writeback_at: datetime | None = None
    error_message: str | None = None


class RunnerResult(BaseModel):
    connector_name: str
    fetched: int = 0
    skipped: int = 0
    published: int = 0
    failed: int = 0
    dry_run: bool = False
    errors: list[str] = Field(default_factory=list)

