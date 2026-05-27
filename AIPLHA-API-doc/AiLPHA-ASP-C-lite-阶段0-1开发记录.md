# AiLPHA 与 ASP C-lite 阶段 0-1 开发记录

**日期：** 2026-05-27  
**状态：** 阶段 0 与阶段 1 已完成  
**范围：** 仅新增通用 API 告警接入骨架和 AiLPHA fixture，不修改 ASP 现有核心源码。

## 1. 本阶段目标

阶段 0 目标：

- 准备 AiLPHA 归并告警列表与详情的开发样例；
- 支持后续在无生产环境接入的情况下进行 mapper、connector、runner 开发；
- 建立 fixture 目录说明。

阶段 1 目标：

- 建立通用 `AlertConnector` 骨架；
- 抽象 API 型安全平台的告警接入契约；
- 提供通用数据模型、SQLite 状态库、Redis Stream 投递器和单轮 runner；
- 为后续 `PLUGINS/AiLPHA` 实现做准备。

## 2. 已完成文件

### 2.1 阶段 0：Fixture

新增：

```text
tests/fixtures/README.md
tests/fixtures/ailpha_merge_alarm_list.json
tests/fixtures/ailpha_merge_alarm_detail.json
```

说明：

- `ailpha_merge_alarm_list.json`：模拟 `GET /openapi/v2.0/merge-alarms` 返回；
- `ailpha_merge_alarm_detail.json`：模拟 `GET /openapi/v1.0/merge-alarm/detail` 返回；
- 样例字段来源于 AiLPHA V5.1 OpenAPI 文档中归并告警列表和详情字段；
- 样例不包含生产数据。

### 2.2 阶段 1：AlertConnector 骨架

新增：

```text
PLUGINS/AlertConnector/__init__.py
PLUGINS/AlertConnector/CONFIG.example.py
PLUGINS/AlertConnector/README.md
PLUGINS/AlertConnector/base.py
PLUGINS/AlertConnector/models.py
PLUGINS/AlertConnector/publisher.py
PLUGINS/AlertConnector/runner.py
PLUGINS/AlertConnector/state.py
```

## 3. 核心设计

### 3.1 BaseAlertConnector

文件：

```text
PLUGINS/AlertConnector/base.py
```

定义最小通用契约：

```text
list_alerts(window)
get_alert_detail(ref)
normalize_alert(detail)
write_analysis_note(result)
update_alert_status(request)
```

设计约定：

- 前三个方法用于只读告警接入；
- `write_analysis_note` 用于弱回写 AI 辅助研判备注和详情 URL；
- `update_alert_status` 用于后续人工确认后的告警状态修改，首版默认不启用。

### 3.2 通用数据模型

文件：

```text
PLUGINS/AlertConnector/models.py
```

已定义模型：

```text
PollWindow
SourceAlertRef
AlertIOC
AlertAsset
AttackMapping
NormalizedAlert
AnalysisWriteback
StatusUpdateRequest
WritebackResult
PublishResult
StateRecord
RunnerResult
```

关键模型说明：

- `SourceAlertRef`：告警列表阶段返回的小对象，用于去重和详情查询；
- `NormalizedAlert`：送入 ASP Redis Stream 的标准化告警对象；
- `AnalysisWriteback`：后续弱回写需要的 AI 分析结果载体；
- `StatusUpdateRequest`：预留状态修改请求；
- `StateRecord`：SQLite 状态库记录模型；
- `RunnerResult`：轮询执行结果。

### 3.3 SQLite 状态库

文件：

```text
PLUGINS/AlertConnector/state.py
```

提供：

```text
ConnectorStateStore.get
ConnectorStateStore.mark_seen
ConnectorStateStore.mark_published
ConnectorStateStore.mark_analysis_linked
ConnectorStateStore.mark_writeback
ConnectorStateStore.mark_error
```

状态表：

```text
processed_alerts
  connector_name
  dedup_key
  source_alert_id
  source_alert_type
  first_seen_at
  last_seen_at
  detail_hash
  publish_status
  stream_name
  asp_stream_message_id
  asp_alert_id
  asp_case_id
  analysis_status
  writeback_status
  writeback_at
  error_message
```

实现细节：

- 使用 `(connector_name, dedup_key)` 作为主键；
- `detail_hash` 用于判断告警详情是否变化；
- Windows 下 SQLite 文件需要主动关闭连接，本阶段已通过 `_connection()` context manager 处理；
- dry-run 模式不写状态，避免测试运行污染状态库。

### 3.4 Redis Stream 投递器

文件：

```text
PLUGINS/AlertConnector/publisher.py
```

提供：

```text
RedisAlertPublisher.publish(alert, stream_name)
```

设计细节：

- 支持 `dry_run=True`；
- dry-run 时不连接 Redis；
- Redis 依赖使用懒加载，避免未配置 `PLUGINS/Redis/CONFIG.py` 时影响通用模块导入；
- 正常投递时调用现有 `PLUGINS.Redis.redis_stream_api.RedisStreamAPI().send_message()`。

### 3.5 通用 Runner

文件：

```text
PLUGINS/AlertConnector/runner.py
```

提供：

```text
ConnectorRunner.run_once(window)
```

执行流程：

```text
connector.list_alerts
        ↓
connector.get_alert_detail
        ↓
compute_detail_hash
        ↓
state_store.get
        ↓
connector.normalize_alert
        ↓
publisher.publish
        ↓
state_store.mark_published
```

去重逻辑：

- 如果已有状态记录；
- 且 `detail_hash` 未变化；
- 且 `publish_status == "published"`；
- 则跳过本次投递。

安全逻辑：

- `ConnectorRunner(dry_run=True)` 会强制 `publisher.dry_run=True`；
- dry-run 成功不会写状态；
- 非 dry-run 但 publisher 返回 `dry_run=True` 也不会写状态。

## 4. 验证情况

### 4.1 环境

虚拟环境：

```text
.venv/Scripts/python.exe
```

验证版本：

```text
Python 3.14.4
pydantic 2.13.4
```

### 4.2 已执行验证

#### 语法编译

命令：

```powershell
.\.venv\Scripts\python.exe -m compileall -q PLUGINS\AlertConnector tests\fixtures
```

结果：

```text
通过
```

#### 基础导入

验证内容：

```python
from PLUGINS.AlertConnector import NormalizedAlert
```

结果：

```text
通过
```

#### Fixture JSON 校验

使用 PowerShell `ConvertFrom-Json` 校验：

```text
ailpha_merge_alarm_list.json
ailpha_merge_alarm_detail.json
```

结果：

```text
通过
```

#### ConnectorRunner dry-run

使用临时 `FixtureConnector` 读取 AiLPHA fixture，执行：

```text
list_alerts -> get_alert_detail -> normalize_alert -> publish dry-run
```

结果：

```json
{
  "connector_name": "fixture",
  "fetched": 1,
  "skipped": 0,
  "published": 1,
  "failed": 0,
  "dry_run": true,
  "errors": []
}
```

#### SQLite 状态库去重

使用假 publisher 模拟真实投递成功，连续运行两轮。

第一轮：

```json
{
  "fetched": 1,
  "published": 1,
  "skipped": 0,
  "failed": 0
}
```

第二轮：

```json
{
  "fetched": 1,
  "published": 0,
  "skipped": 1,
  "failed": 0
}
```

状态记录：

```json
{
  "record_publish_status": "published",
  "record_message_id": "fake-1-0"
}
```

结论：

```text
状态库去重逻辑通过。
```

## 5. 当前限制

本阶段仅完成通用接入骨架，尚未实现：

- `PLUGINS/AiLPHA/client.py`
- `PLUGINS/AiLPHA/mapper.py`
- `PLUGINS/AiLPHA/connector.py`
- `PLUGINS/AiLPHA/poller.py`
- `PLUGINS/AiLPHA/writer.py`
- `MODULES/AiLPHA-Merge-Alarm.py`

因此目前还不能连接 AiLPHA API，也不会向 ASP 生成 Alert/Case。

## 6. 与总体方案的对应关系

本阶段对应总体方案中的：

```text
阶段 0：设计冻结与样例准备
阶段 1：通用 AlertConnector 骨架
```

已经满足：

- 可复用 API 告警接入契约；
- 可配置状态库路径；
- 可 dry-run；
- 可用 fixture 做后续开发；
- 可对接 Redis Stream，但默认不依赖 Redis 配置导入；
- 保持对现有 ASP 核心源码零修改。

## 7. 下一阶段建议

下一阶段建议进入：

```text
阶段 2：AiLPHA Client 与 Mapper
```

建议开发顺序：

1. 新增 `PLUGINS/AiLPHA/CONFIG.example.py`；
2. 新增 `PLUGINS/AiLPHA/client.py`；
3. 新增 `PLUGINS/AiLPHA/mapper.py`；
4. 新增 `PLUGINS/AiLPHA/connector.py`；
5. 用当前 fixture 完成 AiLPHAConnector 的离线测试；
6. 再进入 `poller.py` 和真实 API dry-run。

阶段 2 的重点验收：

- 从 fixture list/detail 生成 `SourceAlertRef`；
- 从 detail 生成 `NormalizedAlert`；
- 支持等级、状态、时间窗口、分页配置；
- 不接生产环境也能完成单元验证。

