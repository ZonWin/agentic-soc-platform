from __future__ import annotations

from PLUGINS.AlertConnector.models import NormalizedAlert, PublishResult


class RedisAlertPublisher:
    """Publish normalized alerts to ASP Redis Stream."""

    def __init__(self, default_stream_name: str = "", dry_run: bool = False):
        self.default_stream_name = default_stream_name
        self.dry_run = dry_run

    def publish(self, alert: NormalizedAlert, stream_name: str | None = None) -> PublishResult:
        target_stream = stream_name or self.default_stream_name
        if not target_stream:
            target_stream = alert.source_alert_type

        if self.dry_run:
            return PublishResult(
                success=True,
                stream_name=target_stream,
                source_alert_id=alert.source_alert_id,
                dedup_key=alert.dedup_key,
                dry_run=True,
                message="dry-run: alert was not written to Redis Stream",
            )

        try:
            from PLUGINS.Redis.redis_stream_api import RedisStreamAPI

            message_id = RedisStreamAPI().send_message(
                target_stream,
                alert.model_dump(mode="json"),
            )
        except Exception as exc:
            return PublishResult(
                success=False,
                stream_name=target_stream,
                source_alert_id=alert.source_alert_id,
                dedup_key=alert.dedup_key,
                message=str(exc),
            )

        return PublishResult(
            success=message_id is not None,
            stream_name=target_stream,
            source_alert_id=alert.source_alert_id,
            dedup_key=alert.dedup_key,
            message_id=message_id,
            message="published" if message_id is not None else "publish returned no message id",
        )

