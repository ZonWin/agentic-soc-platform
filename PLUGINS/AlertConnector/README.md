# AlertConnector

`AlertConnector` is the generic API alert ingestion layer for ASP sidecar integrations.

It intentionally stays small. A concrete connector only needs to implement:

```text
list_alerts()
get_alert_detail()
normalize_alert()
write_analysis_note()
update_alert_status()
```

The first three methods are required for read-only ingestion. `write_analysis_note()` is used for
weak writeback such as AI analysis notes and detail URLs. `update_alert_status()` is reserved for
explicit human-approved source alert status changes and should stay disabled by default in concrete
connectors.

## Main Files

- `base.py`: abstract connector contract.
- `models.py`: connector-neutral Pydantic models.
- `state.py`: SQLite state store for deduplication, retry tracking, and writeback status.
- `publisher.py`: Redis Stream publisher with dry-run support.
- `runner.py`: generic single-pass polling runner.
- `CONFIG.example.py`: default configuration shape.

## Safety Defaults

- Runner dry-run forces publisher dry-run.
- Redis Stream dependencies are imported lazily by `publisher.py`, so missing Redis configuration
  does not break imports of the generic package.
- Source alert status updates are part of the interface but are not implemented by the base class.

