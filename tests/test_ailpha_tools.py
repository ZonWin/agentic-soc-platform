from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PLUGINS.AlertConnector.models import StatusUpdateRequest
from PLUGINS.AiLPHA.client import AiLPHAClient
from PLUGINS.AiLPHA.tools import AiLPHAReadOnlyTools, ToolLimitError


class FakeToolClient(AiLPHAClient):
    def __init__(self):
        super().__init__(base_url="", dry_run=True)
        self.calls = []

    def _record(self, name: str, **params):
        self.calls.append((name, params))
        return {"tool": name, "params": params}

    def query_es_list(self, **params):
        return self._record("query_es_list", **params)

    def query_es_agg(self, **params):
        return self._record("query_es_agg", **params)

    def query_es_histogram(self, **params):
        return self._record("query_es_histogram", **params)

    def query_asset(self, asset_id: str, **params):
        return self._record("query_asset", asset_id=asset_id, **params)

    def query_security_assets(self, **params):
        return self._record("query_security_assets", **params)

    def query_threat_intelligence(self, **params):
        return self._record("query_threat_intelligence", **params)

    def list_orders(self, **params):
        return self._record("list_orders", **params)

    def search_security_alarms(self, **params):
        return self._record("search_security_alarms", **params)

    def search_security_events(self, **params):
        return self._record("search_security_events", **params)

    def search_security_logs(self, **params):
        return self._record("search_security_logs", **params)


def build_toolset() -> AiLPHAReadOnlyTools:
    return AiLPHAReadOnlyTools(
        client=FakeToolClient(),
        config={
            "tools": {
                "max_time_window_minutes": 60,
                "max_results": 20,
                "default_page": 1,
                "allow_status_update": False,
            },
            "writeback": {
                "enabled": True,
                "status_update_enabled": False,
                "dry_run": True,
            },
        },
    )


def test_search_logs_caps_size_and_passes_time_window() -> None:
    tools = build_toolset()

    result = tools.search_logs(
        start_time="2026-05-27 10:00:00",
        end_time="2026-05-27 10:30:00",
        query='srcAddress:"10.50.24.60"',
        size=100,
    )

    assert result["tool"] == "query_es_list"
    assert result["params"]["$size"] == 20
    assert result["params"]["startTime"] == "2026-05-27 10:00:00"
    assert result["params"]["endTime"] == "2026-05-27 10:30:00"
    assert result["params"]["query"] == 'srcAddress:"10.50.24.60"'


def test_time_window_limit_blocks_broad_log_queries() -> None:
    tools = build_toolset()

    try:
        tools.search_logs(
            start_time="2026-05-27 10:00:00",
            end_time="2026-05-27 12:01:00",
            query="*",
        )
    except ToolLimitError as exc:
        assert "<= 60 minutes" in str(exc)
    else:
        raise AssertionError("Expected broad log query to be blocked.")


def test_aggregate_and_histogram_use_limited_params() -> None:
    tools = build_toolset()

    aggregate = tools.aggregate_logs(
        start_time="2026-05-27 10:00:00",
        end_time="2026-05-27 10:10:00",
        field="srcAddress",
        size=5,
    )
    histogram = tools.histogram_logs(
        start_time="2026-05-27 10:00:00",
        end_time="2026-05-27 10:10:00",
        interval="1m",
    )

    assert aggregate["tool"] == "query_es_agg"
    assert aggregate["params"]["field"] == "srcAddress"
    assert aggregate["params"]["$size"] == 5
    assert histogram["tool"] == "query_es_histogram"
    assert histogram["params"]["interval"] == "1m"
    assert histogram["params"]["$size"] == 20


def test_asset_ioc_order_and_security_queries() -> None:
    tools = build_toolset()

    assert tools.get_asset("asset-001")["tool"] == "query_asset"
    assert tools.search_assets(ip="10.50.24.60", size=100)["params"]["$size"] == 20
    assert tools.query_ioc("coco.miniast.com")["params"]["IoC"] == "coco.miniast.com"
    assert tools.list_orders(size=3)["params"]["$size"] == 3
    assert tools.search_security_alarms("2026-05-27 10:00:00", "2026-05-27 10:10:00")["tool"] == "search_security_alarms"
    assert tools.search_security_events("2026-05-27 10:00:00", "2026-05-27 10:10:00")["tool"] == "search_security_events"
    assert tools.search_security_logs("2026-05-27 10:00:00", "2026-05-27 10:10:00")["tool"] == "search_security_logs"


def test_tools_status_update_is_disabled_by_default() -> None:
    tools = build_toolset()
    request = StatusUpdateRequest(
        connector_name="ailpha",
        source_system="AiLPHA",
        source_alert_type="merge_alarm",
        source_alert_id="alert-001",
        dedup_key="alert-001",
        target_status="closed",
        reason="Human approved closure.",
        operator="analyst",
    )

    result = tools.update_alert_status(request)

    assert result.success is False
    assert result.dry_run is True
    assert "disabled" in result.message


if __name__ == "__main__":
    test_search_logs_caps_size_and_passes_time_window()
    test_time_window_limit_blocks_broad_log_queries()
    test_aggregate_and_histogram_use_limited_params()
    test_asset_ioc_order_and_security_queries()
    test_tools_status_update_is_disabled_by_default()
