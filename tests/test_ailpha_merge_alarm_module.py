from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PLUGINS.AiLPHA.mapper import map_detail_to_normalized_alert
from PLUGINS.SIRP.sirpcoremodel import (
    AlertRiskLevel,
    ArtifactName,
    ArtifactType,
    CasePriority,
    ProductCategory,
    Severity,
)


def load_module():
    path = ROOT / "MODULES" / "AiLPHA-Merge-Alarm.py"
    spec = importlib.util.spec_from_file_location("ailpha_merge_alarm_module", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_normalized_alert():
    detail_path = ROOT / "tests" / "fixtures" / "ailpha_merge_alarm_detail.json"
    detail = json.loads(detail_path.read_text(encoding="utf-8"))
    return map_detail_to_normalized_alert(detail)


def test_build_alert_model_from_normalized_alert() -> None:
    module = load_module()
    alert = load_normalized_alert()

    alert_model = module.build_alert_model(alert)

    assert alert_model.title.startswith("Virut family mining callback activity")
    assert alert_model.severity == Severity.HIGH
    assert alert_model.risk_level == AlertRiskLevel.HIGH
    assert alert_model.product_category == ProductCategory.SIEM
    assert alert_model.source_uid == alert.source_alert_id
    assert alert_model.correlation_uid.startswith("corr-")
    assert "coco.miniast.com" in alert_model.raw_data
    assert alert_model.artifacts is not None
    assert any(artifact.name == ArtifactName.SOURCE_IP and artifact.value == "10.50.24.60" for artifact in alert_model.artifacts)
    assert any(artifact.name == ArtifactName.DESTINATION_IP and artifact.value == "114.242.248.81" for artifact in alert_model.artifacts)
    assert any(artifact.name == ArtifactName.DOMAIN and artifact.value == "coco.miniast.com" for artifact in alert_model.artifacts)
    assert any(artifact.type == ArtifactType.RESOURCE_UID and artifact.value.startswith("asset_") for artifact in alert_model.artifacts)


def test_build_case_model_from_alert_model() -> None:
    module = load_module()
    alert = load_normalized_alert()
    alert_model = module.build_alert_model(alert)

    case_model = module.build_case_model(alert, alert_model, "row-alert-1")

    assert case_model.title.startswith("AiLPHA Investigation")
    assert case_model.severity == Severity.HIGH
    assert case_model.priority == CasePriority.HIGH
    assert case_model.category == ProductCategory.SIEM
    assert case_model.correlation_uid == alert_model.correlation_uid
    assert case_model.alerts == ["row-alert-1"]
    assert "ailpha" in case_model.tags


def test_same_agg_condition_uses_same_correlation_uid() -> None:
    module = load_module()
    alert = load_normalized_alert()
    alert_model_1 = module.build_alert_model(alert)

    alert.source_alert_id = "different-source-alert-id"
    alert.dedup_key = "different-dedup-key"
    alert_model_2 = module.build_alert_model(alert)

    assert alert_model_1.correlation_uid == alert_model_2.correlation_uid


if __name__ == "__main__":
    test_build_alert_model_from_normalized_alert()
    test_build_case_model_from_alert_model()
    test_same_agg_condition_uses_same_correlation_uid()
