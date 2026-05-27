ALERT_CONNECTOR_CONFIG = {
    "state": {
        "sqlite_path": "Docker/DB/alert_connector_state.sqlite3",
    },
    "publish": {
        "dry_run": True,
        "default_stream_name": "",
    },
    "runner": {
        "max_alerts_per_run": 50,
        "skip_unchanged_alerts": True,
    },
}

