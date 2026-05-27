from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PLUGINS.AiLPHA.client import AiLPHAClient
from PLUGINS.AiLPHA.poller import PreflightError, run_preflight


class FakeResponse:
    content = b"{}"

    def __init__(self, payload: dict):
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.payload


class FakeSession:
    def __init__(self):
        self.requests = []

    def request(self, **kwargs):
        self.requests.append(kwargs)
        return FakeResponse(
            {
                "$page": 1,
                "$size": 1,
                "total": 0,
                "data": [],
            }
        )


def test_fixture_preflight_passes() -> None:
    config = {
        "base_url": "https://ailpha.example.com",
        "api_key": "",
        "mock": {
            "fixture_list_path": ROOT / "tests" / "fixtures" / "ailpha_merge_alarm_list.json",
            "fixture_detail_path": ROOT / "tests" / "fixtures" / "ailpha_merge_alarm_detail.json",
        },
        "polling": {
            "max_alerts_per_run": 50,
            "dry_run": True,
        },
        "writeback": {
            "enabled": False,
            "status_update_enabled": False,
        },
        "production_safety": {
            "enabled": True,
            "max_alerts_per_run_limit": 10,
            "require_writeback_disabled": True,
            "require_status_update_disabled": True,
        },
    }

    assert run_preflight(config) == []


def test_real_api_preflight_blocks_missing_secret() -> None:
    config = {
        "base_url": "",
        "api_key": "",
        "mock": {
            "fixture_list_path": None,
            "fixture_detail_path": None,
        },
        "polling": {
            "max_alerts_per_run": 5,
            "dry_run": True,
        },
        "writeback": {
            "enabled": False,
            "status_update_enabled": False,
        },
        "production_safety": {
            "enabled": True,
            "max_alerts_per_run_limit": 10,
            "require_writeback_disabled": True,
            "require_status_update_disabled": True,
        },
    }

    try:
        run_preflight(config)
    except PreflightError as exc:
        message = str(exc)
        assert "base_url" in message
        assert "api_key" in message
    else:
        raise AssertionError("Expected real API preflight to block missing base_url/api_key.")


def test_real_api_preflight_warns_when_not_dry_run() -> None:
    config = {
        "base_url": "https://ailpha.local",
        "api_key": "secret",
        "mock": {
            "fixture_list_path": None,
            "fixture_detail_path": None,
        },
        "polling": {
            "max_alerts_per_run": 5,
            "dry_run": False,
        },
        "writeback": {
            "enabled": False,
            "status_update_enabled": False,
        },
        "production_safety": {
            "enabled": True,
            "max_alerts_per_run_limit": 10,
            "require_writeback_disabled": True,
            "require_status_update_disabled": True,
        },
    }

    warnings = run_preflight(config)

    assert len(warnings) == 1
    assert "not in dry-run mode" in warnings[0]


def test_sample_capture_redacts_api_key(tmp_path: Path) -> None:
    session = FakeSession()
    client = AiLPHAClient(
        base_url="https://ailpha.local",
        api_key="secret",
        session=session,
        sample_capture_enabled=True,
        sample_capture_dir=tmp_path,
    )

    client.list_merge_alarms(page=1, size=1)

    sample_files = list(tmp_path.glob("*.json"))
    assert len(sample_files) == 1
    captured = json.loads(sample_files[0].read_text(encoding="utf-8"))
    assert captured["response"]["total"] == 0
    assert "apiKey" not in captured["metadata"]["params"]
    assert session.requests[0]["params"]["apiKey"] == "secret"


if __name__ == "__main__":
    test_fixture_preflight_passes()
    test_real_api_preflight_blocks_missing_secret()
    test_real_api_preflight_warns_when_not_dry_run()

    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as temp_dir:
        test_sample_capture_redacts_api_key(Path(temp_dir))
