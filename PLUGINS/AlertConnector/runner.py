from __future__ import annotations

import hashlib
import json

from PLUGINS.AlertConnector.base import BaseAlertConnector
from PLUGINS.AlertConnector.models import PollWindow, RunnerResult
from PLUGINS.AlertConnector.publisher import RedisAlertPublisher
from PLUGINS.AlertConnector.state import ConnectorStateStore


def compute_detail_hash(detail: dict) -> str:
    payload = json.dumps(detail, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ConnectorRunner:
    """Generic single-pass polling runner for alert connectors."""

    def __init__(
        self,
        connector: BaseAlertConnector,
        state_store: ConnectorStateStore,
        publisher: RedisAlertPublisher,
        stream_name: str,
        max_alerts_per_run: int = 50,
        skip_unchanged_alerts: bool = True,
        dry_run: bool = False,
    ):
        self.connector = connector
        self.state_store = state_store
        self.publisher = publisher
        self.stream_name = stream_name
        self.max_alerts_per_run = max_alerts_per_run
        self.skip_unchanged_alerts = skip_unchanged_alerts
        self.dry_run = dry_run
        if self.dry_run:
            self.publisher.dry_run = True

    def run_once(self, window: PollWindow) -> RunnerResult:
        result = RunnerResult(connector_name=self.connector.connector_name, dry_run=self.dry_run)
        refs = self.connector.list_alerts(window)
        result.fetched = len(refs)

        for ref in refs[: self.max_alerts_per_run]:
            try:
                detail = self.connector.get_alert_detail(ref)
                detail_hash = compute_detail_hash(detail)
                existing = self.state_store.get(ref.connector_name, ref.dedup_key)

                if (
                    existing
                    and self.skip_unchanged_alerts
                    and existing.detail_hash == detail_hash
                    and existing.publish_status == "published"
                ):
                    result.skipped += 1
                    continue

                alert = self.connector.normalize_alert(detail)
                publish_result = self.publisher.publish(alert, self.stream_name)

                if publish_result.success:
                    result.published += 1
                    if not self.dry_run and not publish_result.dry_run:
                        self.state_store.mark_published(
                            ref=ref,
                            detail_hash=detail_hash,
                            stream_name=publish_result.stream_name,
                            message_id=publish_result.message_id,
                        )
                else:
                    result.failed += 1
                    result.errors.append(publish_result.message)
                    if not self.dry_run:
                        self.state_store.mark_error(ref.connector_name, ref.dedup_key, publish_result.message)
            except Exception as exc:
                result.failed += 1
                error_message = f"{ref.dedup_key}: {exc}"
                result.errors.append(error_message)
                if not self.dry_run:
                    self.state_store.mark_error(ref.connector_name, ref.dedup_key, str(exc), ref=ref)

        return result
