from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PLUGINS.AiLPHA.poller import build_poll_window, run_once


def test_build_poll_window_from_config() -> None:
    config = {
        "polling": {
            "lookback_minutes": 15,
            "page_size": 25,
            "order_by": "endTime desc",
            "condition": "alarmStatus='unprocessed'",
            "severities": ["High"],
            "statuses": ["unprocessed"],
        }
    }

    window = build_poll_window(config, now=datetime(2026, 5, 27, 10, 30, 0))

    assert window.start_time == "2026-05-27 10:15:00"
    assert window.end_time == "2026-05-27 10:30:00"
    assert window.page_size == 25
    assert window.filters["severities"] == ["High"]
    assert window.filters["statuses"] == ["unprocessed"]


def test_poller_run_once_fixture_dry_run_does_not_create_state(tmp_path: Path) -> None:
    state_path = tmp_path / "ailpha_connector_state.sqlite3"
    config = {
        "base_url": "",
        "api_key": "",
        "verify_ssl": True,
        "timeout_seconds": 20,
        "connect_type": "ALL",
        "cascade_org_id": "",
        "mock": {
            "fixture_list_path": ROOT / "tests" / "fixtures" / "ailpha_merge_alarm_list.json",
            "fixture_detail_path": ROOT / "tests" / "fixtures" / "ailpha_merge_alarm_detail.json",
        },
        "polling": {
            "lookback_minutes": 10,
            "max_alerts_per_run": 10,
            "page_size": 10,
            "order_by": "endTime desc",
            "severities": ["High", "Medium"],
            "statuses": ["unprocessed"],
            "condition": "",
            "dry_run": True,
        },
        "publish": {
            "stream_name": "AiLPHA-Merge-Alarm",
            "enabled": True,
        },
        "state": {
            "sqlite_path": state_path,
        },
    }

    result = run_once(config, now=datetime(2026, 5, 27, 10, 30, 0))

    assert result.connector_name == "ailpha"
    assert result.fetched == 1
    assert result.published == 1
    assert result.failed == 0
    assert result.dry_run is True
    assert not state_path.exists()


if __name__ == "__main__":
    test_build_poll_window_from_config()
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as temp_dir:
        test_poller_run_once_fixture_dry_run_does_not_create_state(Path(temp_dir))
