# AiLPHA 与 ASP C-lite 阶段 4 开发记录

**日期：** 2026-05-27  
**状态：** 阶段 4 已完成模块实现与离线映射验证  
**范围：** 新增 ASP Module 消费 `AiLPHA-Merge-Alarm` Stream，将 `NormalizedAlert` 映射为 ASP SIRP Alert/Case，并触发 Case AI 分析调度；不连接生产 AiLPHA，不做 AiLPHA 回写。

## 1. 本阶段目标

阶段 4 目标：

- 新增 `MODULES/AiLPHA-Merge-Alarm.py`；
- 消费 `AiLPHA-Merge-Alarm` Redis Stream；
- 将阶段 2/3 产出的 `NormalizedAlert` 转为 `AlertModel`；
- 提取 IP、域名、端口、IOC、资产等 Artifact；
- 生成 `correlation_uid`；
- 创建或更新 `CaseModel`；
- 调用 `Case.mark_analysis_requested`；
- 尝试回写阶段 1 SQLite 状态中的 `asp_alert_id`、`asp_case_id`、`analysis_status`。

本阶段安全边界：

- 不调用 AiLPHA 生产 API；
- 不写 AiLPHA `alarmNotes`；
- 不修改 AiLPHA 告警状态；
- 不修改 ASP 核心源码；
- 不改现有 `MODULES/` 模块。

## 2. 已完成文件

新增：

```text
MODULES/AiLPHA-Merge-Alarm.py
tests/test_ailpha_merge_alarm_module.py
AIPLHA-API-doc/AiLPHA-ASP-C-lite-阶段4开发记录.md
```

## 3. 核心设计

### 3.1 Module 入口

文件：

```text
MODULES/AiLPHA-Merge-Alarm.py
```

入口类：

```python
class Module(BaseModule):
    THREAD_NUM = 1

    def run(self):
        raw_alert = self.read_stream_message()
        result = handle_alert_message(raw_alert, module_name=self.module_name)
        return True
```

说明：

- Module 文件名与 Stream 名称保持一致；
- `BaseModule.read_stream_message()` 会读取 `self.module_name` 对应 Stream；
- 因此默认消费 Redis Stream：

```text
AiLPHA-Merge-Alarm
```

### 3.2 离线可测结构

为避免本地缺少 `PLUGINS/Redis/CONFIG.py` 或 `PLUGINS/SIRP/CONFIG.py` 时无法做离线验证，模块采用两层结构：

```text
Module.run()
        ↓
handle_alert_message()
        ↓
parse_normalized_alert()
build_alert_model()
extract_artifacts()
build_case_model()
create_or_update_case()
mark_connector_analysis_linked()
```

其中：

- `build_alert_model`、`extract_artifacts`、`build_case_model` 是纯映射逻辑；
- `Alert.create`、`Case.create`、`Case.update` 等真实 SIRP API 调用只在 `handle_alert_message` / `create_or_update_case` 内部懒加载；
- 本地测试只验证纯映射逻辑，不访问 Redis 或 SIRP。

### 3.3 AlertModel 映射

输入：

```text
PLUGINS.AlertConnector.models.NormalizedAlert
```

关键字段映射：

| AlertModel 字段 | 来源 |
|---|---|
| `title` | `NormalizedAlert.title` |
| `severity` | `NormalizedAlert.severity` 映射为 SIRP `Severity` |
| `status` | 固定 `AlertStatus.NEW` |
| `status_detail` | AiLPHA 源状态 |
| `disposition` | 固定 `Disposition.DETECTED` |
| `action` | 固定 `AlertAction.OBSERVED` |
| `rule_id` | `raw_detail.ruleId`，兜底模块名 |
| `rule_name` | `raw_detail.alarmName` / `raw_detail.threatName` |
| `source_uid` | `source_alert_id` |
| `correlation_uid` | AiLPHA 聚合键生成 |
| `analytic_type` | `AlertAnalyticType.RULE` |
| `analytic_name` | `AiLPHA Merge Alarm` |
| `product_category` | `ProductCategory.SIEM` |
| `product_name` | `AiLPHA` |
| `product_vendor` | `AiLPHA` |
| `product_feature` | `Merge Alarm` |
| `first_seen_time` | `first_seen_time` |
| `last_seen_time` | `last_seen_time` |
| `desc` | 结构化摘要 |
| `data_sources` | `["ailpha.merge_alarm"]` |
| `labels` | AiLPHA labels + 固定标签 |
| `raw_data` | 完整标准化告警 JSON |
| `unmapped` | iocs、assets、attack_mapping、raw_detail 等扩展字段 |
| `tactic` | `kill_chain` / `tactic_id` |
| `technique` | `technique_id` |
| `mitigation` | `raw_detail.suggestion` / `description` |
| `policy_type` | `AlertPolicyType.OTHER` |
| `impact` | severity 映射 |
| `confidence` | severity 映射 |
| `risk_level` | severity 映射 |

### 3.4 Artifact 提取

已提取：

| 来源 | ArtifactType | ArtifactName | ArtifactRole |
|---|---|---|---|
| `src_ip` | `IP_ADDRESS` | `SOURCE_IP` | `ACTOR` |
| `dest_ip` | `IP_ADDRESS` | `DESTINATION_IP` | `TARGET` |
| `src_port` | `PORT` | `SOURCE_PORT` | `ACTOR` |
| `dest_port` | `PORT` | `DESTINATION_PORT` | `TARGET` |
| `iocs[].type=domain` | `URL_STRING` | `DOMAIN` | `RELATED` |
| `iocs[].type=url` | `UNIFORM_RESOURCE_LOCATOR` | `URL` | `RELATED` |
| `iocs[].type=ip` | `IP_ADDRESS` | `REMOTE_IP` | `RELATED` |
| `iocs[].type=hash` | `HASH` | `FILE_HASH` | `RELATED` |
| `assets[].asset_id` | `RESOURCE_UID` | `ASSET_ID` | 按角色映射 |
| `assets[].value` | `RESOURCE` | `HOST` / `DEVICE_NAME` | 按角色映射 |

Artifact 会按：

```text
name + type + role + value
```

做一次本地去重，避免同一 IOC 同时来自 `IoC` 和 `requestDomain` 时重复写入。

### 3.5 correlation_uid 生成

使用：

```python
Correlation.generate_correlation_uid(
    rule_id=module_name,
    time_window="24h",
    keys=["AiLPHA", aggCondition or dedup_key or source_alert_id],
    timestamp=first_seen_time,
)
```

设计意图：

- 优先使用 AiLPHA `aggCondition`；
- 不优先使用 `source_alert_id`，避免同一聚合键下不同告警 ID 被拆成多个 Case；
- 同一 AiLPHA 聚合键在同一 24h 窗口内进入同一个 Case。

### 3.6 Case 创建与更新

新 Case：

```text
title = AiLPHA Investigation: {alert.title}
status = NEW
severity / impact / priority / confidence 由 Alert 继承或映射
category = SIEM
tags = ailpha + merge_alarm + alert labels
correlation_uid = alert_model.correlation_uid
alerts = [saved_alert_row_id]
```

已有 Case：

- 查询 `Case.get_by_correlation_uid(correlation_uid, lazy_load=True)`；
- 若存在，将新 Alert row id 追加到 `alerts`；
- 若新告警 severity 更高，则提升 Case severity / impact / priority；
- 调用 `Case.mark_analysis_requested(row_id, cooldown_minutes=3)`。

### 3.7 状态库回写

当 Alert/Case 落地成功后，模块会尝试：

```text
ConnectorStateStore.mark_analysis_linked(
  connector_name,
  dedup_key,
  asp_alert_id,
  asp_case_id,
  analysis_status="requested"
)
```

说明：

- 状态库路径复用 `PLUGINS/AiLPHA/poller.py::load_config()`；
- 若配置或状态库不可用，只记录 warning，不影响 ASP Alert/Case 落地；
- 该步骤只更新本地 SQLite，不回写 AiLPHA。

## 4. 验证情况

### 4.1 语法编译

命令：

```powershell
.\.venv\Scripts\python.exe -m compileall -q MODULES\AiLPHA-Merge-Alarm.py tests\test_ailpha_merge_alarm_module.py
```

结果：

```text
通过
```

### 4.2 阶段 4 离线映射测试

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_merge_alarm_module.py
```

验证内容：

- fixture detail 可经阶段 2 mapper 生成 `NormalizedAlert`；
- 可构造 `AlertModel`；
- severity `High` 可映射为 `Severity.HIGH`；
- risk level 可映射为 `AlertRiskLevel.HIGH`；
- product category 为 `ProductCategory.SIEM`；
- `source_uid` 等于 AiLPHA `source_alert_id`；
- `correlation_uid` 可生成；
- `raw_data` 包含 IOC；
- Artifact 中包含源 IP、目的 IP、域名 IOC、资产 ID；
- 可构造 `CaseModel`；
- Case priority 可映射为 `CasePriority.HIGH`；
- Case 关联 Alert row id；
- 同一 `aggCondition` 即使 `source_alert_id` / `dedup_key` 变化，也会生成相同 `correlation_uid`。

结果：

```text
通过
```

### 4.3 阶段 2/3 回归

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_connector_fixture.py
.\.venv\Scripts\python.exe tests\test_ailpha_poller_fixture.py
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --json
```

CLI dry-run 结果：

```json
{
  "connector_name": "ailpha",
  "fetched": 1,
  "skipped": 0,
  "published": 1,
  "failed": 0,
  "dry_run": true,
  "errors": []
}
```

结果：

```text
通过
```

## 5. 当前限制

阶段 4 已完成离线映射和模块代码，但以下内容仍需真实环境联调：

- Redis Stream 真实消费；
- SIRP Alert/Case 真实落库；
- `Case.mark_analysis_requested` 实际入队效果；
- 状态库已有记录时的 `asp_alert_id` / `asp_case_id` 更新；
- 多条真实 AiLPHA 归并告警的 Case 聚合效果；
- ASP 页面上的 Alert/Case 字段展示效果。

本阶段没有实现：

- `PLUGINS/AiLPHA/writer.py`；
- AiLPHA `alarmNotes + url` 弱回写；
- AiLPHA 查询工具 `tools.py`；
- 人工确认后的状态修改。

## 6. 与总体方案的对应关系

本阶段对应总体方案中的：

```text
阶段 4：ASP Module 落地 Alert/Case
```

已经满足：

- 新增 `MODULES/AiLPHA-Merge-Alarm.py`；
- 消费目标 Stream 名称与模块名一致；
- 支持 `NormalizedAlert` 到 `AlertModel` 映射；
- 提取 IP、域名、端口、IOC、资产 Artifact；
- 生成 `correlation_uid`；
- 创建或更新 Case；
- 调用 `Case.mark_analysis_requested`；
- 尝试更新本地 Connector 状态库。

## 7. 下一阶段建议

下一阶段建议进入：

```text
阶段 5：只读生产试接入
```

建议执行顺序：

1. 准备 `PLUGINS/AiLPHA/CONFIG.py`；
2. 配置真实 `base_url` 与 `api_key`；
3. 确认 `writeback.enabled=false`；
4. 确认 `writeback.status_update_enabled=false`；
5. 设置 `polling.dry_run=true`；
6. 设置 `polling.max_alerts_per_run<=10`；
7. 设置较短 `lookback_minutes`；
8. 先运行 `--once --dry-run --json`；
9. 保存真实响应样例；
10. 确认字段映射无缺失；
11. 再开启真实 Redis 投递；
12. 启动 ModuleEngine 检查 Alert/Case 落地。

阶段 5 的重点验收：

- AiLPHA 数据只读；
- 不回写 AiLPHA；
- 拉取范围符合配置；
- 无重复投递；
- ASP Alert/Case 字段可读；
- AI 分析调度被正确设置。
