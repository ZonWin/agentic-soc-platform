from __future__ import annotations

from abc import ABC, abstractmethod

from PLUGINS.AlertConnector.models import (
    AnalysisWriteback,
    NormalizedAlert,
    PollWindow,
    SourceAlertRef,
    StatusUpdateRequest,
    WritebackResult,
)


class BaseAlertConnector(ABC):
    """Minimal contract for API-driven security alert sources."""

    connector_name: str = "base"
    source_system: str = "unknown"

    @abstractmethod
    def list_alerts(self, window: PollWindow) -> list[SourceAlertRef]:
        """Return candidate alerts for the polling window."""

    @abstractmethod
    def get_alert_detail(self, ref: SourceAlertRef) -> dict:
        """Fetch complete source alert details for one alert reference."""

    @abstractmethod
    def normalize_alert(self, detail: dict) -> NormalizedAlert:
        """Map source-specific alert details to a common alert object."""

    def write_analysis_note(self, result: AnalysisWriteback) -> WritebackResult:
        """Write an AI analysis note back to the source system."""
        raise NotImplementedError(f"{self.connector_name} does not support analysis note writeback.")

    def update_alert_status(self, request: StatusUpdateRequest) -> WritebackResult:
        """Update source alert status after explicit human approval."""
        raise NotImplementedError(f"{self.connector_name} does not support alert status updates.")

