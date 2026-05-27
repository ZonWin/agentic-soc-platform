# Copy this file to PLUGINS/AiLPHA/CONFIG.py for a production read-only trial.
# Never commit CONFIG.py. It is ignored by the repository.

AILPHA_CONFIG = {
    "base_url": "",
    "api_key": "",
    "verify_ssl": True,
    "timeout_seconds": 20,
    "connect_type": "ALL",
    "cascade_org_id": "",
    "mock": {
        "fixture_list_path": None,
        "fixture_detail_path": None,
    },
    "sample_capture": {
        "enabled": True,
        "directory": "DATA/ailpha_samples",
    },
    "polling": {
        "enabled": True,
        "interval_seconds": 300,
        "lookback_minutes": 10,
        "max_alerts_per_run": 5,
        "page_size": 5,
        "order_by": "endTime desc",
        "severities": ["High", "Medium"],
        "statuses": ["unprocessed"],
        "condition": "",
        "retry_attempts": 0,
        "retry_delay_seconds": 5,
        "dry_run": True,
    },
    "publish": {
        "stream_name": "AiLPHA-Merge-Alarm",
        "enabled": True,
    },
    "writeback": {
        "enabled": False,
        "status_update_enabled": False,
        "alarm_source": "ASP-AI",
        "detail_url_template": "https://asp.example.com/cases/{case_id}",
        "note_prefix": "[ASP AI-assisted triage]",
        "max_note_length": 3000,
        "retry_attempts": 0,
        "retry_delay_seconds": 5,
        "dry_run": True,
    },
    "tools": {
        "max_time_window_minutes": 60,
        "max_results": 50,
        "default_page": 1,
        "allow_status_update": False,
    },
    "state": {
        "sqlite_path": "Docker/DB/ailpha_connector_state.sqlite3",
    },
    "production_safety": {
        "enabled": True,
        "max_alerts_per_run_limit": 10,
        "require_writeback_disabled": True,
        "require_status_update_disabled": True,
    },
}
