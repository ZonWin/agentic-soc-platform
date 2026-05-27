from __future__ import annotations

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PLUGINS.AlertConnector.models import PollWindow
from PLUGINS.AiLPHA.client import AiLPHAClient
from PLUGINS.AiLPHA.connector import AiLPHAConnector


def build_connector() -> AiLPHAConnector:
    config = {
        "polling": {
            "page_size": 10,
            "max_alerts_per_run": 10,
            "order_by": "endTime desc",
            "severities": ["High", "Medium"],
            "statuses": ["unprocessed"],
        }
    }
    client = AiLPHAClient(
        base_url="",
        fixture_list_path=ROOT / "tests" / "fixtures" / "ailpha_merge_alarm_list.json",
        fixture_detail_path=ROOT / "tests" / "fixtures" / "ailpha_merge_alarm_detail.json",
    )
    return AiLPHAConnector(client=client, config=config)


def test_fixture_list_to_source_ref() -> None:
    connector = build_connector()
    refs = connector.list_alerts(PollWindow(page_size=10))

    assert len(refs) == 1
    assert refs[0].connector_name == "ailpha"
    assert refs[0].source_system == "AiLPHA"
    assert refs[0].source_alert_type == "merge_alarm"
    assert refs[0].severity == "High"
    assert refs[0].status == "unprocessed"
    assert refs[0].raw_ref["aggCondition"] == "df4393c0affbe6aa"


def test_fixture_detail_to_normalized_alert() -> None:
    connector = build_connector()
    ref = connector.list_alerts(PollWindow(page_size=10))[0]
    detail = connector.get_alert_detail(ref)
    alert = connector.normalize_alert(detail)

    assert alert.connector_name == "ailpha"
    assert alert.source_alert_id == ref.source_alert_id
    assert alert.dedup_key == ref.dedup_key
    assert alert.title.startswith("Virut family mining callback activity")
    assert alert.src_ip == "10.50.24.60"
    assert alert.dest_ip == "114.242.248.81"
    assert alert.event_count == 3
    assert any(ioc.value == "coco.miniast.com" for ioc in alert.iocs)
    assert any(asset.role == "src" for asset in alert.assets)
    assert alert.attack_mapping is not None
    assert alert.attack_mapping.tactic_id == "TA0011"
    assert "High" in alert.labels


if __name__ == "__main__":
    test_fixture_list_to_source_ref()
    test_fixture_detail_to_normalized_alert()
