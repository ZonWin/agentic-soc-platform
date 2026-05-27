# AiLPHA 与 ASP C-lite 告警二次研判接入开发方案

**版本：** V0.1  
**日期：** 2026-05-27  
**状态：** 开发前设计稿  
**目标：** 在尽量不修改 Agentic SOC Platform 现有核心源码的前提下，以插件化和旁挂方式接入 AiLPHA，完成告警拉取、AI 二次研判、结果展示与弱回写，并预留后续对接其他 API 型安全平台的能力。

## 1. 总体结论

本项目建议采用 **C-lite 方案**：

```text
通用 AlertConnector 契约
        +
PLUGINS/AiLPHA 具体实现
        +
AiLPHA sidecar/poller 旁挂运行
        +
MODULES/AiLPHA-Merge-Alarm.py 消费模块
        +
ASP 现有 SIRP / Case / AI 分析能力
        +
AiLPHA 弱回写 alarmNotes + url
```

该方案的核心原则是：

- 不改 ASP 现有 `Lib/`、`PLUGINS/SIRP/`、`PLUGINS/SIEM/` 等核心逻辑；
- 以新增插件包和新增模块的方式落地；
- 首版针对 AiLPHA 实现，但抽象出可复用的 API 告警接入契约；
- 首版只回写 AI 辅助研判备注和详情 URL；
- 预留后续人工确认后修改告警状态的接口能力；
- 告警等级、状态、轮询周期、单轮拉取数量、回写开关均配置化；
- 生产环境接入前，可通过样例数据、Mock API 和 dry-run 完成开发验证。

## 2. 建设目标与边界

### 2.1 首版目标

首版目标是跑通以下闭环：

```text
AiLPHA 归并告警 API
        ↓
AiLPHA Connector 拉取和去重
        ↓
标准化告警对象
        ↓
Redis Stream
        ↓
AiLPHA-Merge-Alarm Module
        ↓
ASP Alert / Case / AI 调查报告
        ↓
AiLPHA alarmNotes + url 弱回写
```

### 2.2 明确不做

首版不做：

- 不接收全量原始 Syslog；
- 不重建 SIEM 检测规则引擎；
- 不让 AI 自动将告警改为误报或已处置；
- 不自动封禁 IP、隔离主机、禁用账号；
- 不强行把 AiLPHA 塞进当前 `PLUGINS/SIEM` 的 ELK/Splunk 抽象中；
- 不要求 AiLPHA 提供 Webhook，首版以定时拉取为准。

### 2.3 预留能力

需要预留：

- 新增其他 API 型平台的 Connector，例如 EDR、NDR、其他 SIEM；
- AiLPHA 日志、资产、情报查询工具；
- AiLPHA 工单创建或关联；
- 人工确认后的告警状态修改；
- 后续将 Connector 工具注册为 Agent 可调用工具。

## 3. 推荐目录结构

建议新增以下文件，不修改现有核心文件：

```text
PLUGINS/
  AlertConnector/
    __init__.py
    base.py
    models.py
    state.py
    publisher.py
    runner.py
    CONFIG.example.py

  AiLPHA/
    __init__.py
    CONFIG.example.py
    client.py
    connector.py
    mapper.py
    poller.py
    writer.py
    tools.py

MODULES/
  AiLPHA-Merge-Alarm.py

AIPLHA-API-doc/
  AiLPHA-ASP-C-lite-告警二次研判接入开发方案.md
```

说明：

- `PLUGINS/AlertConnector` 是通用 API 告警接入层。
- `PLUGINS/AiLPHA` 是 AiLPHA 的具体实现。
- `MODULES/AiLPHA-Merge-Alarm.py` 只负责消费 Redis Stream，并落地到 ASP Alert/Case。
- AiLPHA poller 可以作为独立 sidecar 进程运行，不要求嵌入 ASP 主进程。

## 4. 通用 AlertConnector 设计

### 4.1 设计目标

`AlertConnector` 不做成万能 API 编排平台，只抽象安全告警接入的最小通用能力：

```text
list_alerts
get_alert_detail
normalize_alert
publish_alert
write_analysis_note
update_alert_status
```

其中 `update_alert_status` 首版只保留接口，不默认启用。

### 4.2 核心接口建议

`PLUGINS/AlertConnector/base.py` 可定义抽象基类：

```python
class BaseAlertConnector:
    def list_alerts(self, window: PollWindow) -> list[SourceAlertRef]:
        ...

    def get_alert_detail(self, ref: SourceAlertRef) -> dict:
        ...

    def normalize_alert(self, detail: dict) -> NormalizedAlert:
        ...

    def write_analysis_note(self, result: AnalysisWriteback) -> WritebackResult:
        ...

    def update_alert_status(self, request: StatusUpdateRequest) -> WritebackResult:
        ...
```

首版实现时应满足：

- `list_alerts` 只返回候选告警引用和必要摘要；
- `get_alert_detail` 再拉取完整详情；
- `normalize_alert` 输出稳定的 ASP 中间结构；
- `write_analysis_note` 只写备注和详情链接；
- `update_alert_status` 默认抛出 `NotImplementedError` 或受配置开关保护。

### 4.3 通用数据模型

`PLUGINS/AlertConnector/models.py` 建议包含：

```text
SourceAlertRef
  connector_name
  source_system
  source_alert_type
  source_alert_id
  dedup_key
  observed_start
  observed_end
  severity
  status
  raw_ref

NormalizedAlert
  connector_name
  source_system
  source_alert_type
  source_alert_id
  dedup_key
  title
  severity
  status
  description
  first_seen_time
  last_seen_time
  src_ip
  src_port
  dest_ip
  dest_port
  iocs
  assets
  attack_mapping
  raw_detail
  labels

AnalysisWriteback
  connector_name
  source_alert_id
  dedup_key
  summary
  evidence
  recommended_actions
  detail_url
  raw_analysis

StatusUpdateRequest
  connector_name
  source_alert_id
  dedup_key
  target_status
  reason
  operator
  raw_analysis
```

### 4.4 状态存储

`PLUGINS/AlertConnector/state.py` 建议使用轻量 SQLite 保存处理状态，不复用 ASP 主库：

```text
connector_state.sqlite3

processed_alerts
  id
  connector_name
  dedup_key
  source_alert_id
  first_seen_at
  last_seen_at
  detail_hash
  publish_status
  asp_stream_message_id
  asp_alert_id
  asp_case_id
  analysis_status
  writeback_status
  writeback_at
  error_message
```

状态存储职责：

- 去重；
- 记录已投递 Redis Stream 的告警；
- 支持失败重试；
- 支持 dry-run；
- 支持后续回写追踪；
- 避免同一告警反复触发 AI 分析。

### 4.5 Redis Stream 投递

`PLUGINS/AlertConnector/publisher.py` 负责统一投递 Redis Stream。

首版建议：

```text
stream_name = "AiLPHA-Merge-Alarm"
message = NormalizedAlert.model_dump(mode="json")
```

Stream 名称应支持配置，但默认与模块名一致，方便 ASP 的 ModuleEngine 消费。

## 5. AiLPHA 插件设计

### 5.1 AiLPHA Client

`PLUGINS/AiLPHA/client.py` 负责 OpenAPI 请求封装：

- Base URL；
- API Key；
- 超时；
- TLS 校验；
- 重试；
- 分页；
- 错误码处理；
- dry-run 日志；
- 响应结构标准化。

建议封装方法：

```python
class AiLPHAClient:
    def list_merge_alarms(...)
    def get_merge_alarm_detail(...)
    def update_merge_alarm_status(...)
    def query_es_list(...)
    def query_es_agg(...)
    def query_asset(...)
    def query_security_assets(...)
    def query_threat_intelligence(...)
    def list_orders(...)
```

### 5.2 AiLPHA Connector

`PLUGINS/AiLPHA/connector.py` 实现 `BaseAlertConnector`：

```text
AiLPHAConnector.list_alerts
  -> GET /openapi/v2.0/merge-alarms

AiLPHAConnector.get_alert_detail
  -> GET /openapi/v1.0/merge-alarm/detail

AiLPHAConnector.normalize_alert
  -> PLUGINS/AiLPHA/mapper.py

AiLPHAConnector.write_analysis_note
  -> PLUGINS/AiLPHA/writer.py

AiLPHAConnector.update_alert_status
  -> PLUGINS/AiLPHA/writer.py, 默认关闭
```

### 5.3 AiLPHA Mapper

`PLUGINS/AiLPHA/mapper.py` 负责字段映射。

AiLPHA 归并告警到通用告警字段建议如下：

| 通用字段 | AiLPHA 字段候选 | 说明 |
|---|---|---|
| `source_system` | 固定 `AiLPHA` | 来源系统 |
| `source_alert_type` | 固定 `merge_alarm` | 来源类型 |
| `source_alert_id` | `baasAlarmUuid` | 首选唯一标识 |
| `dedup_key` | `baasAlarmUuid` 或 `aggCondition + windowId + eventId` | 去重键 |
| `title` | `alarmName` / `threatName` | 告警标题 |
| `severity` | `threatSeverity` | 风险等级 |
| `status` | `alarmStatus` | 源告警状态 |
| `first_seen_time` | `startTime` | 首次观测 |
| `last_seen_time` | `endTime` | 最后观测 |
| `src_ip` | `srcAddress` | 可能为数组 |
| `src_port` | `srcPort` | 详情字段 |
| `dest_ip` | `destAddress` | 可能为数组 |
| `dest_port` | `destPort` | 详情字段 |
| `event_count` | `eventCount` | 聚合数量 |
| `ioc.value` | `IoC` / `requestDomain` / `destDnsDomain` | 按详情字段提取 |
| `ioc.type` | `IoCType` | IOC 类型 |
| `ioc.level` | `IoCLevel` | IOC 等级 |
| `assets` | `srcHostAssetId` / `destHostAssetId` / `deviceHostAssetId` | 资产 ID |
| `attack_mapping` | `tacticId` / `techniquesId` / `killChain` | ATT&CK / 攻击链 |
| `raw_detail` | 完整详情 JSON | 留存原文 |

映射到 ASP `AlertModel` 时建议：

| ASP AlertModel 字段 | 来源 |
|---|---|
| `title` | 告警名称 + 关键实体 |
| `severity` | `threatSeverity` 映射 |
| `source_uid` | `baasAlarmUuid` |
| `rule_id` | `ruleId` / `modelName` |
| `rule_name` | `alarmName` / `threatName` |
| `src_url` | AiLPHA 告警 URL，如可构造 |
| `raw_data` | 标准化前后 JSON |
| `unmapped` | 不适配 ASP 标准字段的 AiLPHA 扩展字段 |
| `tactic` | `tacticId` 或可读名称 |
| `technique` | `techniquesId` |
| `labels` | `AiLPHA`、等级、类别、IOC、资产等 |

### 5.4 AiLPHA Writer

`PLUGINS/AiLPHA/writer.py` 负责回写。

首版只启用：

```text
write_analysis_note()
  -> alarmNotes
  -> url
```

预留但默认关闭：

```text
update_alert_status()
  -> alarmStatus
```

必须有以下保护：

- `WRITEBACK_ENABLED=false` 默认关闭；
- `STATUS_UPDATE_ENABLED=false` 默认关闭；
- 若 `STATUS_UPDATE_ENABLED=false`，任何状态修改请求直接拒绝；
- 支持 dry-run，只打印将要回写的 payload；
- 回写前记录 source alert id、condition、startTime、endTime；
- 回写失败要记录错误并可重试；
- 回写备注要带明确前缀，例如 `[ASP AI辅助研判]`，避免和人工备注混淆。

备注格式建议：

```text
[ASP AI辅助研判]
结论摘要：...
建议等级：...
置信度：...
关键证据：
1. ...
2. ...
建议动作：
1. ...
2. ...
详情链接：...
生成时间：...
说明：该结论为 AI 辅助研判，不代表自动处置。
```

### 5.5 AiLPHA Tools

`PLUGINS/AiLPHA/tools.py` 用于后续 Agent 调查工具：

- 查询关联告警；
- 查询明细日志；
- 查询聚合统计；
- 查询资产详情；
- 查询威胁情报；
- 查询工单。

首版可以先不注册到 MCP，只作为普通 Python 函数供后续使用。

## 6. 配置设计

`PLUGINS/AiLPHA/CONFIG.example.py` 建议包含：

```python
AILPHA_CONFIG = {
    "base_url": "https://ailpha.example.com",
    "api_key": "",
    "verify_ssl": True,
    "timeout_seconds": 20,
    "connect_type": "ALL",
    "cascade_org_id": "",

    "polling": {
        "enabled": True,
        "interval_seconds": 300,
        "lookback_minutes": 10,
        "max_alerts_per_run": 50,
        "page_size": 50,
        "order_by": "endTime desc",
        "severities": ["High", "Medium"],
        "statuses": ["unprocessed"],
        "condition": "",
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
        "note_prefix": "[ASP AI辅助研判]",
        "max_note_length": 3000,
        "dry_run": True,
    },

    "state": {
        "sqlite_path": "Docker/DB/ailpha_connector_state.sqlite3",
    },
}
```

要求：

- 真实 `CONFIG.py` 不入库；
- 支持环境变量覆盖敏感项，例如 `AILPHA_BASE_URL`、`AILPHA_API_KEY`；
- 告警等级筛选必须配置化；
- 回写和状态修改必须分开配置；
- 生产首次接入时 `dry_run=True`。

## 7. AiLPHA OpenAPI 查找指引

以下为后续开发需要重点查找和验证的 API 条目。

| 优先级 | 场景 | API | 方法 | 代码用途 | 开发注意点 |
|---:|---|---|---|---|---|
| P0 | 拉取归并告警列表 | `/openapi/v2.0/merge-alarms` | GET | `AiLPHAClient.list_merge_alarms` | 支持 `$page`、`$size`、`startTime`、`endTime`、`condition`、`connectType`、`$orderBy`、`apiKey` |
| P0 | 获取归并告警详情 | `/openapi/v1.0/merge-alarm/detail` | GET | `AiLPHAClient.get_merge_alarm_detail` | 入参重点是 `aggCondition`、`windowId`、`apiKey` |
| P1 | 弱回写备注/URL | `/openapi/v2.0/merge-alarms/status` | POST | `AiLPHAWriter.write_analysis_note` | 首版只写 `alarmNotes`、`url`，避免改状态 |
| P1 | 预留状态修改 | `/openapi/v2.0/merge-alarms/status` | POST | `AiLPHAWriter.update_alert_status` | 需要人工确认后启用；必须验证 `alarmStatus` 枚举 |
| P1 | 查询明细日志 | `/openapi/v1.0/es-list-queries` | GET | `tools.search_logs` | 用于按 IOC、IP、时间窗口检索日志 |
| P1 | 聚合统计 | `/openapi/v1.0/es-agg-queries` | GET | `tools.aggregate_logs` | 用于统计源 IP、目的 IP、IOC 命中次数 |
| P2 | 时序统计 | `/openapi/v1.0/es-histograms` 或 `/openapi/v1.0/ck-histograms` | GET/POST | `tools.histogram_logs` | 文档中存在 ES/CK 统计能力，开发时需确认具体参数 |
| P1 | 查询单个资产 | `/openapi/v1.0/asset/{assetId}` | GET | `tools.get_asset` | 告警详情中有资产 ID 时使用 |
| P1 | 查询资产列表 | `/openapi/v1.0/security-assets` | GET | `tools.search_assets` | 可按 IP、关键字、组织、资产重要性查询 |
| P1 | 查询威胁情报 | `/openapi/v1.0/threat-intelligences` | GET | `tools.query_ioc` | 参数重点是 `IoC`、`intelligenceSourceCode`、`size` |
| P2 | 查询安全告警 | `/openapi/v1.0/security-alarms` | GET | `tools.search_security_alarms` | 用于查原始告警或关联告警 |
| P2 | 查询安全事件 | `/openapi/v1.0/security-events` | GET | `tools.search_security_events` | 判断是否已有事件归并或处置 |
| P2 | 查询安全日志 | `/openapi/v1.0/security-logs` | GET | `tools.search_security_logs` | 与 ES 查询能力可能有重叠，联调时择优 |
| P2 | 查询工单 | `/openapi/v1.0/orders` | GET | `tools.list_orders` | 后续闭环时使用 |
| P2 | 创建工单 | `/openapi/v1.0/orders` | POST | `tools.create_order` | 后续人工确认后启用 |
| P2 | 处理工单 | `/openapi/v1.0/orders/deal` | POST | `tools.deal_order` | 非首版能力 |

### 7.1 归并告警列表重点字段

`GET /openapi/v2.0/merge-alarms` 返回字段中重点关注：

```text
baasAlarmUuid
eventId
aggCondition
windowId
alarmName
threatName
threatSeverity
alarmStatus
srcAddress
destAddress
eventCount
startTime
endTime
canDisposalTheAlarm
modelName
subCategory
alarmResults
```

### 7.2 归并告警详情重点字段

`GET /openapi/v1.0/merge-alarm/detail` 返回字段中重点关注：

```text
ruleId
eventId
alarmName
threatName
threatSeverity
srcAddress
srcPort
destAddress
destPort
requestDomain
IoC
IoCType
IoCLevel
srcHostAssetId
destHostAssetId
deviceHostAssetId
tacticId
techniquesId
killChain
message
suggestion
rawPayload
rawEvent
deviceName
deviceCat
deviceSendProductName
```

### 7.3 告警处置接口待联调问题

`POST /openapi/v2.0/merge-alarms/status` 必须在生产接入前小范围验证：

1. 能否只写 `alarmNotes` 和 `url` 而不改变 `alarmStatus`；
2. `alarmNotes` 是追加、覆盖，还是形成一条新处置记录；
3. `condition` 如何精确定位单条归并告警；
4. 是否需要同时提供 `startTime`、`endTime` 才能定位；
5. `url` 是否能在 AiLPHA 前端显示为可点击链接；
6. 备注长度、换行、中文、Markdown 是否有限制；
7. `alarmSource` 是否允许自定义为 `ASP-AI`；
8. `alarmStatus` 合法枚举和业务含义是什么；
9. 批量命中时是否会同时处置多条告警。

## 8. 告警处理流程

### 8.1 Poller 拉取流程

```text
1. 读取配置
2. 计算本轮 startTime / endTime
3. 调用 /openapi/v2.0/merge-alarms
4. 按配置过滤 threatSeverity / alarmStatus / condition
5. 生成 dedup_key
6. 查询本地 state，跳过已处理告警
7. 调用 /openapi/v1.0/merge-alarm/detail
8. 映射为 NormalizedAlert
9. 投递 Redis Stream
10. 写入本地 state
```

### 8.2 Module 消费流程

```text
1. MODULES/AiLPHA-Merge-Alarm.py 读取 Redis Stream
2. 解析 NormalizedAlert
3. 转换为 ASP AlertModel
4. 提取 Artifact
5. 生成 correlation_uid
6. 创建或更新 Case
7. 调用 Case.mark_analysis_requested
8. ASP 现有 AI 分析队列生成 InvestigationReport
```

### 8.3 弱回写流程

首版建议由 sidecar 负责回写，不把回写耦合进 ASP 核心：

```text
1. 查询或接收 ASP Case AI 分析完成结果
2. 组装 AnalysisWriteback
3. 检查 writeback.enabled
4. 检查 status_update_enabled，首版不允许状态修改
5. 调用 /openapi/v2.0/merge-alarms/status
6. 写入 alarmNotes + url
7. 更新本地 writeback_status
```

如果首版暂时不实现自动查询 ASP 分析结果，可先提供手工触发命令：

```text
python -m PLUGINS.AiLPHA.poller writeback --case-id ... --source-alert-id ...
```

## 9. 开发阶段规划

### 阶段 0：设计冻结与样例准备

目标：

- 固化目录结构和接口契约；
- 准备 AiLPHA API 响应样例；
- 不接生产环境。

任务：

- 新增本文档；
- 根据 PDF 整理最小字段样例；
- 准备 `tests/fixtures/ailpha_merge_alarm_list.json`；
- 准备 `tests/fixtures/ailpha_merge_alarm_detail.json`；
- 明确配置项和默认值。

验收：

- 文档评审通过；
- 字段映射表无明显缺项；
- 生产接入前的 dry-run 机制明确。

### 阶段 1：通用 AlertConnector 骨架

目标：

- 建立可复用的 API 告警接入契约。

任务：

- 新增 `PLUGINS/AlertConnector/base.py`；
- 新增 `models.py`；
- 新增 `state.py`；
- 新增 `publisher.py`；
- 新增 `runner.py`；
- 完成 SQLite 去重和状态记录；
- 完成 Redis Stream 投递封装。

验收：

- 使用 fixture 能生成 `NormalizedAlert`；
- 同一 `dedup_key` 不重复投递；
- dry-run 模式不写 Redis、不回写外部系统。

### 阶段 2：AiLPHA Client 与 Mapper

目标：

- 完成 AiLPHA API 封装和字段映射。

任务：

- 新增 `PLUGINS/AiLPHA/client.py`；
- 新增 `mapper.py`；
- 新增 `connector.py`；
- 新增 `CONFIG.example.py`；
- 支持告警等级配置；
- 支持告警状态配置；
- 支持分页和单轮最大数量；
- 支持 Mock 响应和 fixture replay。

验收：

- 不连接生产环境也能跑通样例；
- AiLPHA 列表和详情样例可映射为统一对象；
- 高危/中危等筛选条件可配置。

### 阶段 3：AiLPHA Poller Sidecar

目标：

- 以独立进程运行拉取和投递逻辑。

任务：

- 新增 `PLUGINS/AiLPHA/poller.py`；
- 支持 `--once`；
- 支持 `--dry-run`；
- 支持轮询模式；
- 支持失败重试；
- 支持日志输出；
- 支持生产配置但默认关闭真实回写。

验收：

- fixture 模式下能把告警投递到目标 Stream；
- 失败后不会重复投递；
- dry-run 输出清晰。

### 阶段 4：ASP Module 落地 Alert/Case

目标：

- 使用 ASP 现有 SIRP 模型保存 AiLPHA 告警。

任务：

- 新增 `MODULES/AiLPHA-Merge-Alarm.py`；
- 消费 `AiLPHA-Merge-Alarm` Stream；
- 创建 `AlertModel`；
- 提取 IP、域名、资产、端口、IOC 等 Artifact；
- 生成 `correlation_uid`；
- 创建或更新 `CaseModel`；
- 触发 `Case.mark_analysis_requested`。

验收：

- Stream 中的样例告警能落地为 ASP Alert；
- 多条相同聚合键告警能关联到同一 Case；
- AI 分析调度字段被正确设置。

### 阶段 5：只读生产试接入

目标：

- 在生产环境只读拉取少量告警，不回写。

前置：

- 获得生产 Base URL 和 API Key；
- 配置只拉取有限等级和状态；
- `writeback.enabled=false`；
- `status_update_enabled=false`；
- `max_alerts_per_run` 设置较小，例如 5 或 10。

任务：

- 运行一次 `--once --dry-run`；
- 验证返回字段；
- 运行一次 `--once` 投递 Redis；
- 检查 ASP Alert/Case；
- 人工检查 AI 报告质量。

验收：

- 不改变 AiLPHA 数据；
- 拉取范围符合配置；
- 无重复投递；
- ASP 侧告警内容可读。

### 阶段 6：弱回写 alarmNotes + url

目标：

- 将 AI 辅助研判摘要和详情链接回写 AiLPHA。

任务：

- 新增 `PLUGINS/AiLPHA/writer.py`；
- 实现 `write_analysis_note`；
- 支持 dry-run；
- 支持备注长度裁剪；
- 支持回写失败重试；
- 记录回写状态；
- 联调 `url` 展示效果。

验收：

- 只写备注和链接；
- 不修改正式处置状态；
- 回写内容能在 AiLPHA 告警页面被分析人员理解；
- 回写失败不影响 ASP 内部分析结果。

### 阶段 7：调查工具与状态处置预留

目标：

- 扩展 Agent 调查能力；
- 预留人工确认后的状态修改。

任务：

- 新增 `PLUGINS/AiLPHA/tools.py`；
- 封装 ES 明细查询；
- 封装 ES 聚合查询；
- 封装资产查询；
- 封装威胁情报查询；
- 封装工单查询；
- 实现 `update_alert_status` 但默认关闭；
- 明确人工审批流程。

验收：

- 工具调用有最大时间窗口和返回数量限制；
- 状态修改必须显式开启；
- 状态修改必须记录操作者、原因和原 AI 结论；
- 无人工确认时不能自动处置。

## 10. 测试策略

### 10.1 无生产环境开发测试

由于当前只有生产环境，开发阶段应优先使用：

- fixture replay；
- Mock AiLPHA HTTP 服务；
- dry-run；
- 本地 SQLite 状态库；
- Redis 可选集成测试；
- ASP Module 使用样例 Stream 数据测试。

### 10.2 单元测试重点

- 配置加载；
- 告警等级过滤；
- 告警状态过滤；
- 时间窗口计算；
- 去重键生成；
- AiLPHA 详情映射；
- ASP AlertModel 映射；
- 备注生成；
- 备注长度裁剪；
- 状态修改开关保护。

### 10.3 生产首次接入检查清单

1. `dry_run=true`；
2. `writeback.enabled=false`；
3. `status_update_enabled=false`；
4. `max_alerts_per_run<=10`；
5. 只拉取一个较短时间窗口；
6. 只拉取配置指定等级；
7. 保存原始响应样例；
8. 人工确认不会改变 AiLPHA 数据；
9. 再逐步开启真实投递；
10. 最后才测试弱回写。

## 11. 风险与待确认事项

### 11.1 AiLPHA 侧风险

- 生产环境接口权限不足；
- 归并告警查询量较大；
- `condition` 语法不清晰；
- 处置接口可能批量影响告警；
- `alarmNotes` 可能覆盖人工备注；
- `url` 可能不在前端展示；
- 备注长度可能受限；
- 安全日志查询可能有性能限制。

### 11.2 ASP 侧风险

- ASP 本地运行环境目前未准备好 `.venv`；
- `PLUGINS/LLM/CONFIG.py`、`PLUGINS/Redis/CONFIG.py`、`PLUGINS/SIRP/CONFIG.py` 需要实际配置；
- Redis/SIRP 未启动时，只能做离线映射测试；
- Module 文件名与 Stream 名称要保持一致；
- 后续 ASP 升级时，新增插件包应尽量不依赖内部私有实现。

### 11.3 需要后续确认

- 生产 API Key 权限范围；
- 可测试的组织范围；
- AiLPHA 等级枚举真实值；
- AiLPHA 状态枚举真实值；
- `/merge-alarms/status` 单条定位方式；
- ASP 详情 URL 最终形态；
- AI 结果是否由 ASP 内部页面展示，还是独立验证页面展示。

## 12. 编码原则

后续开发应遵循：

- 新增插件优先，不修改现有核心；
- AiLPHA-first，但 Connector-ready；
- 配置优先，不硬编码等级、状态、地址、密钥；
- 默认只读；
- 默认 dry-run；
- 默认不改告警状态；
- 所有外部写操作必须可审计；
- 所有拉取任务必须限流；
- 所有查询工具必须限制时间窗口和返回数量；
- AI 结论始终标注为辅助研判。

## 13. 推荐首批实现清单

最小可落地版本建议按以下顺序开发：

1. `PLUGINS/AlertConnector/models.py`
2. `PLUGINS/AlertConnector/state.py`
3. `PLUGINS/AlertConnector/publisher.py`
4. `PLUGINS/AiLPHA/CONFIG.example.py`
5. `PLUGINS/AiLPHA/client.py`
6. `PLUGINS/AiLPHA/mapper.py`
7. `PLUGINS/AiLPHA/connector.py`
8. `PLUGINS/AiLPHA/poller.py`
9. `MODULES/AiLPHA-Merge-Alarm.py`
10. `PLUGINS/AiLPHA/writer.py`

其中 1-9 完成后即可跑通只读 PoC；第 10 项用于弱回写。

