from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PLUGINS.AlertConnector.models import AnalysisWriteback, SourceAlertRef, StatusUpdateRequest
from PLUGINS.AlertConnector.state import ConnectorStateStore
from PLUGINS.AiLPHA.client import AiLPHAClient
from PLUGINS.AiLPHA.connector import AiLPHAConnector
from PLUGINS.AiLPHA.writer import AiLPHAWriter, build_analysis_note, trim_note


class FakeWritebackClient(AiLPHAClient):
    def __init__(self):
        super().__init__(base_url="", dry_run=False)
        self.payloads = []

    def update_merge_alarm_status(self, payload):
        self.payloads.append(payload)
        return {"success": True, "payload": payload}


class FlakyWritebackClient(AiLPHAClient):
    def __init__(self):
        super().__init__(base_url="", dry_run=False)
        self.calls = 0

    def update_merge_alarm_status(self, payload):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("temporary failure")
        return {"success": True, "payload": payload}


def build_result(summary: str = "Likely malware callback.") -> AnalysisWriteback:
    return AnalysisWriteback(
        connector_name="ailpha",
        source_system="AiLPHA",
        source_alert_type="merge_alarm",
        source_alert_id="alert-001",
        dedup_key="alert-001",
        summary=summary,
        evidence=["Internal host contacted known mining domain.", "IOC matched threat intelligence."],
        recommended_actions=["Isolate host for triage.", "Search IOC across the environment."],
        detail_url="https://asp.example.com/cases/case-001",
        confidence="High",
        recommended_severity="High",
        generated_at="2026-05-27T10:30:00+08:00",
        raw_analysis={
            "aggCondition": "agg-001",
            "windowId": "window-001",
            "startTime": "2026-05-27 10:00:00",
            "endTime": "2026-05-27 10:10:00",
        },
    )


def test_write_analysis_note_disabled_by_default() -> None:
    client = AiLPHAClient(base_url="", dry_run=True)
    writer = AiLPHAWriter(client=client, config={"writeback": {"enabled": False, "dry_run": True}})

    result = writer.write_analysis_note(build_result())

    assert result.success is False
    assert result.dry_run is True
    assert "disabled" in result.message
    assert result.raw_response is None


def test_write_analysis_note_dry_run_payload_has_note_url_and_no_status() -> None:
    client = AiLPHAClient(base_url="", dry_run=True)
    writer = AiLPHAWriter(
        client=client,
        config={
            "writeback": {
                "enabled": True,
                "status_update_enabled": False,
                "alarm_source": "ASP-AI",
                "note_prefix": "[ASP AI-assisted triage]",
                "max_note_length": 3000,
                "dry_run": True,
            }
        },
    )

    result = writer.write_analysis_note(build_result())

    assert result.success is True
    assert result.dry_run is True
    assert result.raw_response is not None
    payload = result.raw_response["payload"]
    assert payload["baasAlarmUuid"] == "alert-001"
    assert payload["aggCondition"] == "agg-001"
    assert payload["windowId"] == "window-001"
    assert payload["alarmSource"] == "ASP-AI"
    assert payload["url"] == "https://asp.example.com/cases/case-001"
    assert "Likely malware callback." in payload["alarmNotes"]
    assert "alarmStatus" not in payload


def test_analysis_note_is_trimmed() -> None:
    result = build_result(summary="A" * 200)
    note = build_analysis_note(
        result,
        {
            "note_prefix": "[ASP AI-assisted triage]",
            "max_note_length": 120,
        },
    )

    assert len(note) <= 120
    assert note.endswith("[truncated]")


def test_status_update_disabled_by_default() -> None:
    client = AiLPHAClient(base_url="", dry_run=True)
    writer = AiLPHAWriter(
        client=client,
        config={
            "writeback": {
                "enabled": True,
                "status_update_enabled": False,
                "dry_run": True,
            }
        },
    )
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

    result = writer.update_alert_status(request)

    assert result.success is False
    assert result.dry_run is True
    assert "disabled" in result.message


def test_connector_delegates_write_analysis_note() -> None:
    client = AiLPHAClient(base_url="", dry_run=True)
    connector = AiLPHAConnector(
        client=client,
        config={
            "writeback": {
                "enabled": True,
                "status_update_enabled": False,
                "dry_run": True,
            }
        },
    )

    result = connector.write_analysis_note(build_result())

    assert result.success is True
    assert result.raw_response is not None


def test_successful_real_writeback_marks_state(tmp_path: Path) -> None:
    state_path = tmp_path / "ailpha_state.sqlite3"
    state_store = ConnectorStateStore(state_path)
    ref = SourceAlertRef(
        connector_name="ailpha",
        source_system="AiLPHA",
        source_alert_type="merge_alarm",
        source_alert_id="alert-001",
        dedup_key="alert-001",
    )
    state_store.mark_published(ref=ref, detail_hash="hash", stream_name="AiLPHA-Merge-Alarm", message_id="1-0")

    writer = AiLPHAWriter(
        client=FakeWritebackClient(),
        config={
            "writeback": {
                "enabled": True,
                "status_update_enabled": False,
                "dry_run": False,
            },
            "state": {
                "sqlite_path": state_path,
            },
        },
    )

    result = writer.write_analysis_note(build_result())
    record = state_store.get("ailpha", "alert-001")

    assert result.success is True
    assert result.dry_run is False
    assert record is not None
    assert record.writeback_status == "written"


def test_writeback_retries_transient_failure() -> None:
    client = FlakyWritebackClient()
    writer = AiLPHAWriter(
        client=client,
        config={
            "writeback": {
                "enabled": True,
                "status_update_enabled": False,
                "dry_run": False,
                "retry_attempts": 1,
                "retry_delay_seconds": 0,
            },
        },
    )

    result = writer.write_analysis_note(build_result())

    assert result.success is True
    assert client.calls == 2


def test_trim_note_handles_small_limit() -> None:
    assert trim_note("abcdef", max_length=3) == "abc"


if __name__ == "__main__":
    test_write_analysis_note_disabled_by_default()
    test_write_analysis_note_dry_run_payload_has_note_url_and_no_status()
    test_analysis_note_is_trimmed()
    test_status_update_disabled_by_default()
    test_connector_delegates_write_analysis_note()
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as temp_dir:
        test_successful_real_writeback_marks_state(Path(temp_dir))
    test_writeback_retries_transient_failure()
    test_trim_note_handles_small_limit()
