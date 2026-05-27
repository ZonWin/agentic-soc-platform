from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from PLUGINS.AlertConnector.models import PollWindow, RunnerResult
from PLUGINS.AlertConnector.publisher import RedisAlertPublisher
from PLUGINS.AlertConnector.runner import ConnectorRunner
from PLUGINS.AlertConnector.state import ConnectorStateStore
from PLUGINS.AiLPHA.client import AiLPHAClient
from PLUGINS.AiLPHA.connector import AiLPHAConnector

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_NAME = "AILPHA_CONFIG"
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
DEFAULT_STREAM_NAME = "AiLPHA-Merge-Alarm"


class PreflightError(RuntimeError):
    """Raised when the poller config violates read-only production safety checks."""


class NullStateStore:
    """No-op state store used when poller runs in dry-run mode."""

    def get(self, connector_name: str, dedup_key: str) -> None:
        return None

    def mark_published(self, *args: Any, **kwargs: Any) -> None:
        return None

    def mark_error(self, *args: Any, **kwargs: Any) -> None:
        return None


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load AiLPHA_CONFIG from CONFIG.py, CONFIG.example.py, or a provided path."""

    path = Path(config_path) if config_path else _default_config_path()
    path = _resolve_project_path(path)
    config = _load_python_config(path)
    _apply_env_overrides(config)
    _normalize_config_paths(config)
    return config


def build_poll_window(
    config: dict[str, Any],
    now: datetime | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
) -> PollWindow:
    polling_config = config.get("polling", {})
    end_dt = now or datetime.now()
    end_value = end_time or end_dt.strftime(TIME_FORMAT)

    if start_time:
        start_value = start_time
    else:
        lookback_minutes = int(polling_config.get("lookback_minutes", 10))
        start_value = (end_dt - timedelta(minutes=lookback_minutes)).strftime(TIME_FORMAT)

    page_size = int(polling_config.get("page_size", 50))
    return PollWindow(
        start_time=start_value,
        end_time=end_value,
        page=1,
        page_size=page_size,
        filters={
            "page_size": page_size,
            "order_by": polling_config.get("order_by", "endTime desc"),
            "condition": polling_config.get("condition", ""),
            "severities": polling_config.get("severities", []),
            "statuses": polling_config.get("statuses", []),
        },
    )


def build_runner(
    config: dict[str, Any],
    dry_run_override: bool | None = None,
) -> ConnectorRunner:
    polling_config = config.get("polling", {})
    publish_config = config.get("publish", {})
    effective_dry_run = _effective_dry_run(config, dry_run_override)

    client = AiLPHAClient.from_config(config)
    client.dry_run = effective_dry_run
    connector = AiLPHAConnector(client=client, config=config)

    stream_name = publish_config.get("stream_name") or DEFAULT_STREAM_NAME
    publish_enabled = bool(publish_config.get("enabled", True))
    publisher = RedisAlertPublisher(
        default_stream_name=stream_name,
        dry_run=effective_dry_run or not publish_enabled,
    )

    state_store: ConnectorStateStore | NullStateStore
    if effective_dry_run or not publish_enabled:
        state_store = NullStateStore()
    else:
        state_store = ConnectorStateStore(config["state"]["sqlite_path"])

    return ConnectorRunner(
        connector=connector,
        state_store=state_store,
        publisher=publisher,
        stream_name=stream_name,
        max_alerts_per_run=int(polling_config.get("max_alerts_per_run", 50)),
        skip_unchanged_alerts=bool(polling_config.get("skip_unchanged_alerts", True)),
        dry_run=effective_dry_run or not publish_enabled,
    )


def run_single_pass(
    config: dict[str, Any],
    dry_run_override: bool | None = None,
    now: datetime | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
) -> RunnerResult:
    runner = build_runner(config, dry_run_override=dry_run_override)
    window = build_poll_window(config, now=now, start_time=start_time, end_time=end_time)
    return runner.run_once(window)


def run_once(
    config: dict[str, Any],
    dry_run_override: bool | None = None,
    now: datetime | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
) -> RunnerResult:
    polling_config = config.get("polling", {})
    retry_attempts = max(0, int(polling_config.get("retry_attempts", 0)))
    retry_delay_seconds = max(0, int(polling_config.get("retry_delay_seconds", 5)))

    result = run_single_pass(
        config,
        dry_run_override=dry_run_override,
        now=now,
        start_time=start_time,
        end_time=end_time,
    )
    for attempt in range(1, retry_attempts + 1):
        if result.failed == 0:
            break
        logging.warning(
            "AiLPHA poller pass failed for %s alert(s); retrying attempt %s/%s in %s second(s).",
            result.failed,
            attempt,
            retry_attempts,
            retry_delay_seconds,
        )
        if retry_delay_seconds:
            time.sleep(retry_delay_seconds)
        result = run_single_pass(
            config,
            dry_run_override=dry_run_override,
            now=now,
            start_time=start_time,
            end_time=end_time,
        )
    return result


def poll_forever(
    config: dict[str, Any],
    dry_run_override: bool | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    output_json: bool = False,
) -> None:
    polling_config = config.get("polling", {})
    interval_seconds = max(1, int(polling_config.get("interval_seconds", 300)))

    while True:
        result = run_once(
            config,
            dry_run_override=dry_run_override,
            start_time=start_time,
            end_time=end_time,
        )
        _emit_result(result, output_json=output_json)
        time.sleep(interval_seconds)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(message)s",
    )

    config = load_config(args.config)
    _apply_cli_overrides(config, args)
    try:
        preflight_warnings = run_preflight(config, dry_run_override=args.dry_run)
    except PreflightError as exc:
        if args.json:
            print(json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            logging.error("AiLPHA preflight failed: %s", exc)
        return 2
    for warning in preflight_warnings:
        logging.warning("AiLPHA preflight warning: %s", warning)

    if args.preflight_only:
        if args.json:
            print(json.dumps({"success": True, "warnings": preflight_warnings}, ensure_ascii=False, indent=2))
        else:
            logging.info("AiLPHA preflight passed.")
        return 0

    if not config.get("polling", {}).get("enabled", True):
        logging.warning("AiLPHA polling is disabled by config; exiting.")
        return 0

    if args.loop:
        poll_forever(
            config,
            dry_run_override=args.dry_run,
            start_time=args.start_time,
            end_time=args.end_time,
            output_json=args.json,
        )
        return 0

    result = run_once(
        config,
        dry_run_override=args.dry_run,
        start_time=args.start_time,
        end_time=args.end_time,
    )
    _emit_result(result, output_json=args.json)
    return 0 if result.failed == 0 else 1


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AiLPHA merge-alarm poller sidecar.")
    parser.add_argument("--config", help="Path to AiLPHA CONFIG.py. Defaults to CONFIG.py or CONFIG.example.py.")
    parser.add_argument("--once", action="store_true", help="Run one polling pass. This is the default mode.")
    parser.add_argument("--loop", action="store_true", help="Run continuously using polling.interval_seconds.")
    parser.add_argument("--dry-run", dest="dry_run", action="store_true", help="Force dry-run mode.")
    parser.add_argument("--no-dry-run", dest="dry_run", action="store_false", help="Force real publish mode.")
    parser.add_argument("--fixture-list", help="Override mock.fixture_list_path.")
    parser.add_argument("--fixture-detail", help="Override mock.fixture_detail_path.")
    parser.add_argument("--save-samples-dir", help="Enable response sample capture and write samples under this directory.")
    parser.add_argument("--state-path", help="Override state.sqlite_path.")
    parser.add_argument("--stream-name", help="Override publish.stream_name.")
    parser.add_argument("--lookback-minutes", type=int, help="Override polling.lookback_minutes.")
    parser.add_argument("--max-alerts", type=int, help="Override polling.max_alerts_per_run.")
    parser.add_argument("--page-size", type=int, help="Override polling.page_size.")
    parser.add_argument("--start-time", help="Override poll window start time, e.g. 2026-05-27 10:00:00.")
    parser.add_argument("--end-time", help="Override poll window end time, e.g. 2026-05-27 10:10:00.")
    parser.add_argument("--json", action="store_true", help="Print the run summary as JSON.")
    parser.add_argument("--preflight-only", action="store_true", help="Validate read-only production safety checks and exit.")
    parser.add_argument("--log-level", default="INFO", help="Python logging level.")
    parser.set_defaults(dry_run=None)
    return parser.parse_args(argv)


def _apply_cli_overrides(config: dict[str, Any], args: argparse.Namespace) -> None:
    mock_config = config.setdefault("mock", {})
    sample_capture_config = config.setdefault("sample_capture", {})
    polling_config = config.setdefault("polling", {})
    publish_config = config.setdefault("publish", {})
    state_config = config.setdefault("state", {})

    if args.fixture_list:
        mock_config["fixture_list_path"] = _resolve_project_path(args.fixture_list)
    if args.fixture_detail:
        mock_config["fixture_detail_path"] = _resolve_project_path(args.fixture_detail)
    if args.save_samples_dir:
        sample_capture_config["enabled"] = True
        sample_capture_config["directory"] = _resolve_project_path(args.save_samples_dir)
    if args.state_path:
        state_config["sqlite_path"] = _resolve_project_path(args.state_path)
    if args.stream_name:
        publish_config["stream_name"] = args.stream_name
    if args.lookback_minutes is not None:
        polling_config["lookback_minutes"] = args.lookback_minutes
    if args.max_alerts is not None:
        polling_config["max_alerts_per_run"] = args.max_alerts
    if args.page_size is not None:
        polling_config["page_size"] = args.page_size


def _emit_result(result: RunnerResult, output_json: bool = False) -> None:
    data = result.model_dump(mode="json")
    if output_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return

    logging.info(
        "AiLPHA poller summary: connector=%s fetched=%s skipped=%s published=%s failed=%s dry_run=%s",
        result.connector_name,
        result.fetched,
        result.skipped,
        result.published,
        result.failed,
        result.dry_run,
    )
    if result.errors:
        for error in result.errors:
            logging.error("AiLPHA poller error: %s", error)


def _default_config_path() -> Path:
    config_path = Path(__file__).with_name("CONFIG.py")
    if config_path.exists():
        return config_path
    return Path(__file__).with_name("CONFIG.example.py")


def run_preflight(config: dict[str, Any], dry_run_override: bool | None = None) -> list[str]:
    safety_config = config.get("production_safety", {})
    if not safety_config.get("enabled", True):
        return []

    errors: list[str] = []
    warnings: list[str] = []
    polling_config = config.get("polling", {})
    writeback_config = config.get("writeback", {})

    if safety_config.get("require_writeback_disabled", True) and writeback_config.get("enabled", False):
        errors.append("writeback.enabled must be false for read-only production trial.")

    if safety_config.get("require_status_update_disabled", True) and writeback_config.get("status_update_enabled", False):
        errors.append("writeback.status_update_enabled must be false for read-only production trial.")

    if not _is_fixture_mode(config):
        base_url = str(config.get("base_url") or "").strip()
        api_key = str(config.get("api_key") or "").strip()
        if not base_url or "example.com" in base_url:
            errors.append("base_url must be configured for real AiLPHA API mode.")
        if not api_key:
            errors.append("api_key must be configured for real AiLPHA API mode.")

        max_alerts = int(polling_config.get("max_alerts_per_run", 50))
        max_limit = int(safety_config.get("max_alerts_per_run_limit", 10))
        if max_alerts > max_limit:
            errors.append(f"polling.max_alerts_per_run must be <= {max_limit} for production read-only trial.")

        if not _effective_dry_run(config, dry_run_override):
            warnings.append("poller is not in dry-run mode; this may publish to Redis/ASP but still must not write back to AiLPHA.")

    if errors:
        raise PreflightError("; ".join(errors))
    return warnings


def _load_python_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"AiLPHA config file does not exist: {path}")

    spec = importlib.util.spec_from_file_location("ailpha_runtime_config", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load AiLPHA config file: {path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = getattr(module, CONFIG_NAME, None)
    if not isinstance(config, dict):
        raise ValueError(f"{path} must define dict {CONFIG_NAME}.")
    return copy.deepcopy(config)


def _apply_env_overrides(config: dict[str, Any]) -> None:
    env_map = {
        "AILPHA_BASE_URL": ("base_url", str),
        "AILPHA_API_KEY": ("api_key", str),
        "AILPHA_VERIFY_SSL": ("verify_ssl", _parse_bool),
        "AILPHA_CONNECT_TYPE": ("connect_type", str),
        "AILPHA_CASCADE_ORG_ID": ("cascade_org_id", str),
    }
    for env_name, (key, caster) in env_map.items():
        value = os.getenv(env_name)
        if value is not None:
            config[key] = caster(value)

    polling_config = config.setdefault("polling", {})
    publish_config = config.setdefault("publish", {})
    mock_config = config.setdefault("mock", {})
    sample_capture_config = config.setdefault("sample_capture", {})

    if os.getenv("AILPHA_DRY_RUN") is not None:
        polling_config["dry_run"] = _parse_bool(os.environ["AILPHA_DRY_RUN"])
    if os.getenv("AILPHA_STREAM_NAME"):
        publish_config["stream_name"] = os.environ["AILPHA_STREAM_NAME"]
    if os.getenv("AILPHA_FIXTURE_LIST_PATH"):
        mock_config["fixture_list_path"] = os.environ["AILPHA_FIXTURE_LIST_PATH"]
    if os.getenv("AILPHA_FIXTURE_DETAIL_PATH"):
        mock_config["fixture_detail_path"] = os.environ["AILPHA_FIXTURE_DETAIL_PATH"]
    if os.getenv("AILPHA_SAMPLE_CAPTURE_ENABLED") is not None:
        sample_capture_config["enabled"] = _parse_bool(os.environ["AILPHA_SAMPLE_CAPTURE_ENABLED"])
    if os.getenv("AILPHA_SAMPLE_CAPTURE_DIR"):
        sample_capture_config["directory"] = os.environ["AILPHA_SAMPLE_CAPTURE_DIR"]


def _normalize_config_paths(config: dict[str, Any]) -> None:
    mock_config = config.setdefault("mock", {})
    sample_capture_config = config.setdefault("sample_capture", {})
    state_config = config.setdefault("state", {})
    for key in ("fixture_list_path", "fixture_detail_path"):
        if mock_config.get(key):
            mock_config[key] = _resolve_project_path(mock_config[key])
    if state_config.get("sqlite_path"):
        state_config["sqlite_path"] = _resolve_project_path(state_config["sqlite_path"])
    if sample_capture_config.get("directory"):
        sample_capture_config["directory"] = _resolve_project_path(sample_capture_config["directory"])


def _effective_dry_run(config: dict[str, Any], override: bool | None) -> bool:
    if override is not None:
        return override
    return bool(config.get("polling", {}).get("dry_run", True))


def _is_fixture_mode(config: dict[str, Any]) -> bool:
    mock_config = config.get("mock", {})
    return bool(mock_config.get("fixture_list_path") or mock_config.get("fixture_detail_path"))


def _resolve_project_path(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    return PROJECT_ROOT / candidate


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


if __name__ == "__main__":
    sys.exit(main())
