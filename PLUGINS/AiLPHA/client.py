from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urljoin


class AiLPHAClient:
    """Small AiLPHA OpenAPI client with optional fixture replay."""

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        verify_ssl: bool = True,
        timeout_seconds: int = 20,
        connect_type: str = "ALL",
        cascade_org_id: str = "",
        session: Any | None = None,
        fixture_list_path: str | Path | None = None,
        fixture_detail_path: str | Path | None = None,
        dry_run: bool = False,
    ):
        self.base_url = base_url.rstrip("/") + "/" if base_url else ""
        self.api_key = api_key
        self.verify_ssl = verify_ssl
        self.timeout_seconds = timeout_seconds
        self.connect_type = connect_type
        self.cascade_org_id = cascade_org_id
        self.session = session
        self.fixture_list_path = Path(fixture_list_path) if fixture_list_path else None
        self.fixture_detail_path = Path(fixture_detail_path) if fixture_detail_path else None
        self.dry_run = dry_run

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "AiLPHAClient":
        mock_config = config.get("mock", {})
        polling_config = config.get("polling", {})
        return cls(
            base_url=config.get("base_url", ""),
            api_key=config.get("api_key", ""),
            verify_ssl=config.get("verify_ssl", True),
            timeout_seconds=config.get("timeout_seconds", 20),
            connect_type=config.get("connect_type", "ALL"),
            cascade_org_id=config.get("cascade_org_id", ""),
            fixture_list_path=mock_config.get("fixture_list_path"),
            fixture_detail_path=mock_config.get("fixture_detail_path"),
            dry_run=polling_config.get("dry_run", False),
        )

    def list_merge_alarms(
        self,
        start_time: str | None = None,
        end_time: str | None = None,
        page: int = 1,
        size: int = 50,
        condition: str = "",
        order_by: str = "endTime desc",
        connect_type: str | None = None,
        cascade_org_id: str | None = None,
    ) -> dict[str, Any]:
        if self.fixture_list_path:
            return self._load_fixture(self.fixture_list_path)

        params: dict[str, Any] = {
            "$page": page,
            "$size": size,
            "$orderBy": order_by,
            "connectType": connect_type or self.connect_type,
        }
        if start_time:
            params["startTime"] = start_time
        if end_time:
            params["endTime"] = end_time
        if condition:
            params["condition"] = condition
        org_id = cascade_org_id if cascade_org_id is not None else self.cascade_org_id
        if org_id:
            params["cascadeOrgId"] = org_id

        return self._request("GET", "/openapi/v2.0/merge-alarms", params=params)

    def get_merge_alarm_detail(
        self,
        agg_condition: str,
        window_id: str,
        source_alert_id: str | None = None,
    ) -> dict[str, Any]:
        if self.fixture_detail_path:
            return self._load_fixture(self.fixture_detail_path)

        params: dict[str, Any] = {
            "aggCondition": agg_condition,
            "windowId": window_id,
        }
        if source_alert_id:
            params["baasAlarmUuid"] = source_alert_id

        return self._request("GET", "/openapi/v1.0/merge-alarm/detail", params=params)

    def update_merge_alarm_status(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.dry_run:
            return {
                "dry_run": True,
                "path": "/openapi/v2.0/merge-alarms/status",
                "payload": payload,
            }
        return self._request("POST", "/openapi/v2.0/merge-alarms/status", json_body=payload)

    def query_es_list(self, **params: Any) -> dict[str, Any]:
        return self._request("GET", "/openapi/v1.0/es-list-queries", params=params)

    def query_es_agg(self, **params: Any) -> dict[str, Any]:
        return self._request("GET", "/openapi/v1.0/es-agg-queries", params=params)

    def query_asset(self, asset_id: str, **params: Any) -> dict[str, Any]:
        return self._request("GET", f"/openapi/v1.0/asset/{asset_id}", params=params)

    def query_security_assets(self, **params: Any) -> dict[str, Any]:
        return self._request("GET", "/openapi/v1.0/security-assets", params=params)

    def query_threat_intelligence(self, **params: Any) -> dict[str, Any]:
        return self._request("GET", "/openapi/v1.0/threat-intelligences", params=params)

    def list_orders(self, **params: Any) -> dict[str, Any]:
        return self._request("GET", "/openapi/v1.0/orders", params=params)

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.base_url:
            raise ValueError("AiLPHA base_url is required when fixture replay is not configured.")

        if self.session is None:
            import requests

            self.session = requests.Session()

        request_params = dict(params or {})
        if self.api_key:
            request_params.setdefault("apiKey", self.api_key)

        url = urljoin(self.base_url, path.lstrip("/"))
        response = self.session.request(
            method=method,
            url=url,
            params=request_params or None,
            json=json_body,
            timeout=self.timeout_seconds,
            verify=self.verify_ssl,
        )
        response.raise_for_status()
        if not response.content:
            return {}
        return response.json()

    @staticmethod
    def _load_fixture(path: Path) -> dict[str, Any]:
        with path.open("r", encoding="utf-8") as fixture_file:
            return json.load(fixture_file)
