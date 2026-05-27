# AiLPHA 与 ASP C-lite 阶段 2 开发记录

**日期：** 2026-05-27  
**状态：** 阶段 2 已完成离线实现与验证  
**范围：** 新增 AiLPHA 具体 Connector、Client、Mapper 和 fixture 验证，不连接生产 AiLPHA，不修改 ASP 现有核心源码。

## 1. 本阶段目标

阶段 2 目标：

- 完成 `PLUGINS/AiLPHA` 插件目录；
- 封装 AiLPHA 归并告警列表与详情 API；
- 将 AiLPHA 列表样例映射为 `SourceAlertRef`；
- 将 AiLPHA 详情样例映射为 `NormalizedAlert`；
- 支持告警等级、告警状态、分页、单轮最大数量等配置；
- 支持 fixture replay，在无生产环境接入的情况下完成离线验证。

本阶段仍保持只读开发方式：

- 不调用生产 AiLPHA；
- 不回写 `alarmNotes`；
- 不修改告警状态；
- 不创建 ASP Alert/Case；
- 不修改 ASP 现有核心逻辑。

## 2. 已完成文件

新增：

```text
PLUGINS/AiLPHA/__init__.py
PLUGINS/AiLPHA/CONFIG.example.py
PLUGINS/AiLPHA/client.py
PLUGINS/AiLPHA/connector.py
PLUGINS/AiLPHA/mapper.py
tests/test_ailpha_connector_fixture.py
```

## 3. 核心设计

### 3.1 AiLPHA 配置模板

文件：

```text
PLUGINS/AiLPHA/CONFIG.example.py
```

配置分组：

```text
base_url / api_key / verify_ssl / timeout_seconds
mock.fixture_list_path
mock.fixture_detail_path
polling
publish
writeback
state
```

关键默认值：

- `polling.dry_run=True`；
- `writeback.enabled=False`；
- `writeback.status_update_enabled=False`；
- `publish.stream_name="AiLPHA-Merge-Alarm"`；
- fixture 默认指向 `tests/fixtures/ailpha_merge_alarm_list.json` 和 `tests/fixtures/ailpha_merge_alarm_detail.json`。

### 3.2 AiLPHAClient

文件：

```text
PLUGINS/AiLPHA/client.py
```

已封装方法：

```text
list_merge_alarms
get_merge_alarm_detail
update_merge_alarm_status
query_es_list
query_es_agg
query_asset
query_security_assets
query_threat_intelligence
list_orders
```

设计细节：

- 支持 fixture replay；
- 配置了 fixture 时，`list_merge_alarms` 和 `get_merge_alarm_detail` 直接读取本地 JSON；
- 未配置 fixture 时才要求 `base_url`；
- `apiKey` 在真实请求时作为查询参数注入；
- `requests` 使用懒加载，避免当前 `.venv` 未安装 HTTP 依赖时影响离线 fixture 测试；
- `update_merge_alarm_status` 目前仅作为后续 writer 的底层预留能力，`dry_run=True` 时只返回将要提交的 payload。

### 3.3 AiLPHA Mapper

文件：

```text
PLUGINS/AiLPHA/mapper.py
```

已实现映射：

```text
map_list_item_to_ref(item) -> SourceAlertRef
map_detail_to_normalized_alert(detail) -> NormalizedAlert
extract_payload_data(payload)
extract_list_items(payload)
```

列表样例到 `SourceAlertRef` 的关键字段：

| SourceAlertRef 字段 | AiLPHA 字段 |
|---|---|
| `source_system` | 固定 `AiLPHA` |
| `source_alert_type` | 固定 `merge_alarm` |
| `source_alert_id` | `baasAlarmUuid`，兜底 `eventId` |
| `dedup_key` | 优先 `baasAlarmUuid`，兜底 `aggCondition + windowId + eventId` |
| `observed_start` | `startTime` |
| `observed_end` | `endTime` |
| `severity` | `threatSeverity` |
| `status` | `alarmStatus` |
| `raw_ref` | 原始列表项 |

详情样例到 `NormalizedAlert` 的关键字段：

| NormalizedAlert 字段 | AiLPHA 字段 |
|---|---|
| `title` | `alarmName` + 源/目的 IP |
| `severity` | `threatSeverity` |
| `status` | `alarmStatus` |
| `description` | `message`，兜底 `suggestion` |
| `first_seen_time` | `startTime` |
| `last_seen_time` | `endTime` |
| `event_count` | `eventCount` |
| `src_ip` / `dest_ip` | `srcAddress` / `destAddress` |
| `src_port` / `dest_port` | `srcPort` / `destPort` |
| `protocol` | `transProtocol` |
| `iocs` | `IoC`、`requestDomain`、`destDnsDomain` |
| `assets` | `srcHostAssetId`、`destHostAssetId`、`deviceHostAssetId` |
| `attack_mapping` | `tacticId`、`techniquesId`、`killChain` |
| `labels` | `AiLPHA`、类型、等级、状态、模型、分类、IOC 类型 |
| `raw_detail` | 详情 data 原文 |

### 3.4 AiLPHAConnector

文件：

```text
PLUGINS/AiLPHA/connector.py
```

实现 `BaseAlertConnector`：

```text
list_alerts(window)
get_alert_detail(ref)
normalize_alert(detail)
```

`list_alerts` 行为：

- 调用 `AiLPHAClient.list_merge_alarms`；
- 支持 `page_size`；
- 支持 `max_alerts_per_run`；
- 支持 `order_by`；
- 支持 `condition`；
- 支持 `severities` 过滤；
- 支持 `statuses` 过滤；
- 支持多页拉取，达到单轮最大数量后停止。

`get_alert_detail` 行为：

- 从 `SourceAlertRef.raw_ref` 读取 `aggCondition` 和 `windowId`；
- 调用 `AiLPHAClient.get_merge_alarm_detail`；
- 若列表项缺少必要定位字段，则显式抛错，避免误拉详情。

`normalize_alert` 行为：

- 直接委托 `map_detail_to_normalized_alert`；
- 输出阶段 1 已定义的 `NormalizedAlert`。

## 4. 验证情况

### 4.1 语法编译

命令：

```powershell
.\.venv\Scripts\python.exe -m compileall -q PLUGINS\AiLPHA tests\test_ailpha_connector_fixture.py
```

结果：

```text
通过
```

### 4.2 Fixture 映射测试

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_connector_fixture.py
```

验证内容：

- fixture list 可生成 1 条 `SourceAlertRef`；
- `connector_name == "ailpha"`；
- `source_system == "AiLPHA"`；
- `source_alert_type == "merge_alarm"`；
- 等级为 `High`；
- 状态为 `unprocessed`；
- `aggCondition` 能保留在 `raw_ref`；
- fixture detail 可生成 `NormalizedAlert`；
- `src_ip == "10.50.24.60"`；
- `dest_ip == "114.242.248.81"`；
- `event_count == 3`；
- 可提取 IOC `coco.miniast.com`；
- 可提取源资产；
- 可提取 ATT&CK 映射 `TA0011`；
- labels 中包含 `High`。

结果：

```text
通过
```

### 4.3 ConnectorRunner dry-run

使用阶段 1 的通用 runner 串联：

```text
AiLPHAConnector.list_alerts
        ↓
AiLPHAConnector.get_alert_detail
        ↓
AiLPHAConnector.normalize_alert
        ↓
RedisAlertPublisher.publish(dry_run=True)
```

结果：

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

说明：

- dry-run publisher 未连接 Redis；
- dry-run runner 未写入状态库；
- 临时 smoke 状态库已清理。

## 5. 当前限制

阶段 2 已完成 AiLPHA Client 与 Mapper 的离线闭环，但尚未实现：

- `PLUGINS/AiLPHA/poller.py`；
- `PLUGINS/AiLPHA/writer.py`；
- `PLUGINS/AiLPHA/tools.py`；
- `MODULES/AiLPHA-Merge-Alarm.py`；
- 真实 AiLPHA API dry-run；
- Redis Stream 真实投递；
- ASP Alert/Case 落地；
- AI 分析结果自动回写。

当前 `AiLPHAClient` 已预留若干查询方法，但未进行生产接口联调，参数细节仍需根据真实 AiLPHA OpenAPI 响应确认。

## 6. 与总体方案的对应关系

本阶段对应总体方案中的：

```text
阶段 2：AiLPHA Client 与 Mapper
```

已经满足：

- 新增 `PLUGINS/AiLPHA/CONFIG.example.py`；
- 新增 `PLUGINS/AiLPHA/client.py`；
- 新增 `PLUGINS/AiLPHA/mapper.py`；
- 新增 `PLUGINS/AiLPHA/connector.py`；
- 从 fixture list/detail 生成 `SourceAlertRef`；
- 从 fixture detail 生成 `NormalizedAlert`；
- 支持等级、状态、分页、单轮最大数量配置；
- 不连接生产环境也能完成离线验证；
- 可接入阶段 1 `ConnectorRunner` 完成 dry-run 闭环。

## 7. 下一阶段建议

下一阶段建议进入：

```text
阶段 3：AiLPHA Poller Sidecar
```

建议开发顺序：

1. 新增 `PLUGINS/AiLPHA/poller.py`；
2. 支持读取 `PLUGINS/AiLPHA/CONFIG.py`，不存在时回退或提示使用 `CONFIG.example.py`；
3. 支持 `--once`；
4. 支持 `--dry-run`；
5. 支持 fixture replay；
6. 支持按 `lookback_minutes` 计算 `PollWindow`；
7. 接入 `ConnectorStateStore`；
8. 接入 `RedisAlertPublisher`；
9. 输出清晰运行摘要；
10. 再准备真实 API 只读 dry-run。

阶段 3 的重点验收：

- fixture 模式下可通过命令行跑通单轮拉取；
- dry-run 不连接 Redis、不写状态、不回写外部系统；
- 非 dry-run 模式可复用 SQLite 去重；
- 失败告警能记录错误，不影响同批次其他告警；
- 为阶段 4 的 ASP Module 消费 Stream 做好输入准备。
