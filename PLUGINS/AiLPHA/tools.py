from __future__ import annotations

from datetime import datetime
from typing import Any

from PLUGINS.AlertConnector.models import StatusUpdateRequest, WritebackResult
from PLUGINS.AiLPHA.client import AiLPHAClient
from PLUGINS.AiLPHA.writer import AiLPHAWriter


class ToolLimitError(ValueError):
    """Raised when a read-only tool call exceeds configured query limits."""


class AiLPHAReadOnlyTools:
    """Read-only AiLPHA investigation tools with bounded query windows and sizes."""

    def __init__(self, client: AiLPHAClient, config: dict[str, Any] | None = None):
        self.client = client
        self.config = config or {}
        self.tools_config = self.config.get("tools", {})
        self.writer = AiLPHAWriter(client=client, config=self.config)

    def search_logs(
        self,
        start_time: str,
        end_time: str,
        query: str = "",
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        params = self._bounded_query_params(start_time, end_time, size=size, page=page, **filters)
        if query:
            params["query"] = query
        return self.client.query_es_list(**params)

    def aggregate_logs(
        self,
        start_time: str,
        end_time: str,
        field: str,
        query: str = "",
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        params = self._bounded_query_params(start_time, end_time, size=size, page=page, **filters)
        params["field"] = field
        if query:
            params["query"] = query
        return self.client.query_es_agg(**params)

    def histogram_logs(
        self,
        start_time: str,
        end_time: str,
        interval: str = "5m",
        query: str = "",
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        params = self._bounded_query_params(start_time, end_time, size=size, page=page, **filters)
        params["interval"] = interval
        if query:
            params["query"] = query
        return self.client.query_es_histogram(**params)

    def get_asset(self, asset_id: str, **params: Any) -> dict[str, Any]:
        if not asset_id:
            raise ToolLimitError("asset_id is required.")
        return self.client.query_asset(asset_id, **self._drop_empty(params))

    def search_assets(
        self,
        keyword: str = "",
        ip: str = "",
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        params = self._bounded_size_params(size=size, page=page, **filters)
        if keyword:
            params["keyword"] = keyword
        if ip:
            params["ip"] = ip
        return self.client.query_security_assets(**params)

    def query_ioc(
        self,
        ioc: str,
        intelligence_source_code: str = "",
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        if not ioc:
            raise ToolLimitError("ioc is required.")
        params = self._bounded_size_params(size=size, page=page, **filters)
        params["IoC"] = ioc
        if intelligence_source_code:
            params["intelligenceSourceCode"] = intelligence_source_code
        return self.client.query_threat_intelligence(**params)

    def list_orders(
        self,
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        params = self._bounded_size_params(size=size, page=page, **filters)
        return self.client.list_orders(**params)

    def search_security_alarms(
        self,
        start_time: str,
        end_time: str,
        condition: str = "",
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        params = self._bounded_query_params(start_time, end_time, size=size, page=page, **filters)
        if condition:
            params["condition"] = condition
        return self.client.search_security_alarms(**params)

    def search_security_events(
        self,
        start_time: str,
        end_time: str,
        condition: str = "",
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        params = self._bounded_query_params(start_time, end_time, size=size, page=page, **filters)
        if condition:
            params["condition"] = condition
        return self.client.search_security_events(**params)

    def search_security_logs(
        self,
        start_time: str,
        end_time: str,
        condition: str = "",
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        params = self._bounded_query_params(start_time, end_time, size=size, page=page, **filters)
        if condition:
            params["condition"] = condition
        return self.client.search_security_logs(**params)

    def update_alert_status(self, request: StatusUpdateRequest) -> WritebackResult:
        if not self.tools_config.get("allow_status_update", False):
            return WritebackResult(
                success=False,
                connector_name=request.connector_name,
                source_alert_id=request.source_alert_id,
                dedup_key=request.dedup_key,
                dry_run=True,
                message="AiLPHA tools status update is disabled by config.",
            )
        return self.writer.update_alert_status(request)

    def _bounded_query_params(
        self,
        start_time: str,
        end_time: str,
        size: int | None = None,
        page: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        self._validate_time_window(start_time, end_time)
        params = self._bounded_size_params(size=size, page=page, **filters)
        params["startTime"] = start_time
        params["endTime"] = end_time
        return params

    def _bounded_size_params(self, size: int | None = None, page: int | None = None, **filters: Any) -> dict[str, Any]:
        max_results = int(self.tools_config.get("max_results", 50))
        requested_size = max_results if size is None else int(size)
        bounded_size = max(1, min(requested_size, max_results))
        default_page = int(self.tools_config.get("default_page", 1))
        params = self._drop_empty(filters)
        params["$page"] = page or default_page
        params["$size"] = bounded_size
        return params

    def _validate_time_window(self, start_time: str, end_time: str) -> None:
        if not start_time or not end_time:
            raise ToolLimitError("start_time and end_time are required.")
        start_dt = parse_time(start_time)
        end_dt = parse_time(end_time)
        if end_dt < start_dt:
            raise ToolLimitError("end_time must be greater than or equal to start_time.")
        max_minutes = int(self.tools_config.get("max_time_window_minutes", 60))
        actual_minutes = (end_dt - start_dt).total_seconds() / 60
        if actual_minutes > max_minutes:
            raise ToolLimitError(f"time window must be <= {max_minutes} minutes.")

    @staticmethod
    def _drop_empty(params: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in params.items() if value is not None and value != ""}


def parse_time(value: str) -> datetime:
    normalized = value.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        return datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S")


def build_tools(config: dict[str, Any], client: AiLPHAClient | None = None) -> AiLPHAReadOnlyTools:
    return AiLPHAReadOnlyTools(client=client or AiLPHAClient.from_config(config), config=config)
