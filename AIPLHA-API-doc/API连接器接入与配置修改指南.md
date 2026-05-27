# API 连接器接入与配置修改指南

**日期：** 2026-05-27  
**适用范围：** 后续在 Agentic SOC Platform 中以旁挂方式接入 API 型安全平台，例如 SIEM、EDR、NDR、威胁情报平台、资产平台等。  
**前提：** 当前项目已提供 `PLUGINS/AlertConnector` 作为通用告警接入骨架。

## 1. 设计原则

后续接入新平台时，应优先遵循以下原则：

- 不修改 ASP 现有核心源码；
- 不改 `PLUGINS/SIRP`、`PLUGINS/SIEM`、`Lib` 等已有框架逻辑；
- 新平台新增独立插件目录，例如 `PLUGINS/VendorX`；
- 通过 `BaseAlertConnector` 实现通用接入契约；
- 首版默认只读；
- 外部写操作必须显式配置开启；
- 告警状态修改必须与备注回写分开控制；
- 所有轮询、筛选、限流、dry-run 都必须配置化；
- API Key、Token、Secret 不入库，不硬编码。

## 2. 推荐目录结构

以接入新平台 `VendorX` 为例：

```text
PLUGINS/
  VendorX/
    __init__.py
    CONFIG.example.py
    client.py
    connector.py
    mapper.py
    poller.py
    writer.py
    tools.py

MODULES/
  VendorX-Alert.py
```

可选：

```text
tests/
  fixtures/
    vendorx_alert_list.json
    vendorx_alert_detail.json
```

文件职责：

| 文件 | 职责 |
|---|---|
| `CONFIG.example.py` | 配置样例，不存真实密钥 |
| `client.py` | API 请求封装 |
| `connector.py` | 实现 `BaseAlertConnector` |
| `mapper.py` | 源字段到 `NormalizedAlert` 的映射 |
| `poller.py` | sidecar 拉取入口 |
| `writer.py` | 备注回写、状态修改等外部写操作 |
| `tools.py` | 日志、资产、情报、工单等调查工具 |
| `MODULES/VendorX-Alert.py` | ASP Redis Stream 消费模块 |

## 3. 必须实现的 Connector 方法

所有 API 型告警源必须实现：

```python
from PLUGINS.AlertConnector.base import BaseAlertConnector


class VendorXConnector(BaseAlertConnector):
    connector_name = "vendorx"
    source_system = "VendorX"

    def list_alerts(self, window):
        ...

    def get_alert_detail(self, ref):
        ...

    def normalize_alert(self, detail):
        ...
```

### 3.1 list_alerts

职责：

- 调用告警列表 API；
- 执行分页；
- 按配置筛选等级、状态、时间窗口；
- 返回 `SourceAlertRef` 列表。

返回对象至少应包含：

```python
SourceAlertRef(
    connector_name="vendorx",
    source_system="VendorX",
    source_alert_type="VendorX-Alert",
    source_alert_id="source-alert-id",
    dedup_key="stable-dedup-key",
    observed_start="...",
    observed_end="...",
    severity="High",
    status="New",
    raw_ref=item,
)
```

`dedup_key` 要稳定，推荐优先级：

1. 平台唯一告警 ID；
2. 平台唯一告警 ID + 聚合窗口；
3. 规则 ID + 关键实体 + 时间窗口；
4. 不建议只使用告警标题或时间戳。

### 3.2 get_alert_detail

职责：

- 根据 `SourceAlertRef` 拉取完整详情；
- 返回原始详情字典；
- 不在这里做复杂映射；
- 不在这里写状态库。

### 3.3 normalize_alert

职责：

- 将源平台详情映射为 `NormalizedAlert`；
- 尽量保留原始详情到 `raw_detail`；
- 提取 IOC、资产、源目地址、攻击技战术等结构化字段；
- 生成可读的 `title` 和 `description`；
- 添加用于 ASP 展示和后续检索的 `labels`。

示例：

```python
NormalizedAlert(
    connector_name="vendorx",
    source_system="VendorX",
    source_alert_type="VendorX-Alert",
    source_alert_id=detail["id"],
    dedup_key=dedup_key,
    title=detail["name"],
    severity=detail.get("severity"),
    status=detail.get("status"),
    description=detail.get("description"),
    first_seen_time=detail.get("first_seen"),
    last_seen_time=detail.get("last_seen"),
    src_ip=detail.get("src_ip"),
    dest_ip=detail.get("dest_ip"),
    iocs=[...],
    assets=[...],
    raw_detail=detail,
)
```

## 4. 可选但推荐实现的方法

### 4.1 write_analysis_note

用于弱回写：

- AI 研判摘要；
- 关键证据；
- 建议动作；
- ASP 详情 URL。

默认配置应关闭：

```python
"writeback": {
    "enabled": False,
    "dry_run": True
}
```

### 4.2 update_alert_status

用于正式修改源平台告警状态。

要求：

- 默认不启用；
- 必须独立开关；
- 必须记录操作者和原因；
- 必须支持 dry-run；
- 不允许被 AI 自动调用直接处置；
- 建议只在人工确认后触发。

默认配置：

```python
"writeback": {
    "status_update_enabled": False
}
```

## 5. CONFIG.example.py 配置模板

新平台插件应提供 `CONFIG.example.py`，结构建议如下：

```python
VENDORX_CONFIG = {
    "base_url": "https://vendorx.example.com",
    "api_key": "",
    "token": "",
    "verify_ssl": True,
    "timeout_seconds": 20,

    "polling": {
        "enabled": True,
        "interval_seconds": 300,
        "lookback_minutes": 10,
        "max_alerts_per_run": 50,
        "page_size": 50,
        "order_by": "",
        "severities": ["High", "Medium"],
        "statuses": ["new", "open"],
        "condition": "",
        "dry_run": True,
    },

    "publish": {
        "enabled": True,
        "stream_name": "VendorX-Alert",
        "dry_run": True,
    },

    "writeback": {
        "enabled": False,
        "status_update_enabled": False,
        "source_name": "ASP-AI",
        "detail_url_template": "https://asp.example.com/cases/{case_id}",
        "note_prefix": "[ASP AI辅助研判]",
        "max_note_length": 3000,
        "dry_run": True,
    },

    "state": {
        "sqlite_path": "Docker/DB/vendorx_connector_state.sqlite3",
    },
}
```

要求：

- `CONFIG.example.py` 可以入库；
- 真实 `CONFIG.py` 不入库；
- 敏感字段应支持环境变量覆盖；
- `severities` 和 `statuses` 必须配置化；
- `writeback.enabled` 和 `status_update_enabled` 必须分开。

## 6. 环境变量覆盖建议

建议每个插件支持：

```text
VENDORX_BASE_URL
VENDORX_API_KEY
VENDORX_TOKEN
VENDORX_VERIFY_SSL
VENDORX_POLL_INTERVAL_SECONDS
VENDORX_POLL_SEVERITIES
VENDORX_POLL_STATUSES
VENDORX_WRITEBACK_ENABLED
VENDORX_STATUS_UPDATE_ENABLED
VENDORX_DRY_RUN
```

列表型环境变量建议用英文逗号分隔：

```text
VENDORX_POLL_SEVERITIES=High,Medium
```

## 7. Client 开发规范

`client.py` 应只负责 API 调用，不做业务状态管理。

建议包含：

```python
class VendorXClient:
    def list_alerts(...):
        ...

    def get_alert_detail(...):
        ...

    def write_note(...):
        ...

    def update_status(...):
        ...
```

必须处理：

- URL 拼接；
- 认证头；
- 超时；
- TLS 校验；
- 分页；
- HTTP 错误；
- 平台业务错误码；
- JSON 解析；
- 请求日志脱敏。

不要在日志里打印：

- API Key；
- Token；
- Cookie；
- Authorization；
- 原始密码；
- 敏感请求体。

## 8. Mapper 开发规范

`mapper.py` 应负责源平台字段到通用字段的转换。

必须处理：

- 字段缺失；
- 字段类型不稳定；
- 数组和字符串兼容；
- 时间字段格式不一致；
- 风险等级映射；
- 状态映射；
- IOC 提取；
- Artifact 候选字段提取。

建议提供：

```python
def build_dedup_key(raw: dict) -> str:
    ...

def map_ref(raw: dict) -> SourceAlertRef:
    ...

def map_alert(detail: dict) -> NormalizedAlert:
    ...
```

## 9. Poller 开发规范

`poller.py` 是 sidecar 入口。

必须支持：

```text
--once
--dry-run
--config
--start-time
--end-time
--max-alerts
```

推荐运行方式：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.VendorX.poller --once --dry-run
```

首版生产接入必须先 dry-run：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.VendorX.poller --once --dry-run --max-alerts 5
```

## 10. Writer 开发规范

`writer.py` 必须严格区分：

```text
备注/URL 弱回写
正式状态修改
```

建议函数：

```python
def format_analysis_note(result: AnalysisWriteback, max_length: int) -> str:
    ...

def write_analysis_note(result: AnalysisWriteback) -> WritebackResult:
    ...

def update_alert_status(request: StatusUpdateRequest) -> WritebackResult:
    ...
```

状态修改必须检查：

```text
writeback.enabled == True
writeback.status_update_enabled == True
dry_run == False
operator 不为空
reason 不为空
```

不满足条件时直接拒绝。

## 11. Tools 开发规范

`tools.py` 用于后续 Agent 调查能力，不建议首版就全部注册到 MCP。

常见工具：

```text
search_related_alerts
search_logs
aggregate_logs
get_asset
query_ioc
list_orders
create_order
```

工具必须限制：

- 最大时间窗口；
- 最大返回条数；
- 最大字段数量；
- 查询超时；
- 是否允许原始日志全文返回。

## 12. MODULES 消费模块规范

每个新 Connector 通常需要一个消费模块：

```text
MODULES/VendorX-Alert.py
```

模块名应与 Redis Stream 名称保持一致。

职责：

- 读取 `NormalizedAlert`；
- 转换为 ASP `AlertModel`；
- 提取 Artifact；
- 生成 `correlation_uid`；
- 创建或更新 Case；
- 触发 `Case.mark_analysis_requested`。

不建议在 Module 中直接做：

- 外部 API 拉取；
- 大量日志查询；
- 外部状态修改；
- 自动处置。

这些逻辑应留在插件或 sidecar 中。

## 13. 测试要求

每个新 Connector 至少准备：

```text
tests/fixtures/vendorx_alert_list.json
tests/fixtures/vendorx_alert_detail.json
```

最低验证：

```text
1. JSON fixture 可解析；
2. list_alerts 能生成 SourceAlertRef；
3. get_alert_detail 能返回详情；
4. normalize_alert 能生成 NormalizedAlert；
5. dry-run 不写 Redis、不写外部系统；
6. 非 dry-run + fake publisher 能写入状态库；
7. 第二轮同告警会 skipped；
8. 状态修改开关默认关闭。
```

推荐命令：

```powershell
.\.venv\Scripts\python.exe -m compileall -q PLUGINS\VendorX
```

## 14. 生产接入检查清单

生产首次接入必须确认：

- `dry_run=true`；
- `writeback.enabled=false`；
- `status_update_enabled=false`；
- `max_alerts_per_run<=10`；
- 只拉取短时间窗口；
- 只拉取配置指定等级；
- API Key 权限最小化；
- 日志不打印密钥；
- 不改变源平台数据；
- 人工检查拉取结果；
- 人工检查 ASP 侧 Alert/Case；
- 再逐步开启真实投递；
- 最后才测试弱回写。

## 15. 常见接入差异处理

### 15.1 平台没有详情接口

如果平台列表接口已包含完整字段：

- `get_alert_detail(ref)` 可以直接返回 `ref.raw_ref`；
- 仍建议保留该方法，保持契约一致。

### 15.2 平台只有推送没有拉取

可复用 `NormalizedAlert` 和 `publisher.py`：

- Webhook 接收源平台推送；
- 映射为 `NormalizedAlert`；
- 投递 Redis Stream；
- 状态库仍可用于去重。

### 15.3 平台状态枚举复杂

不要直接映射为 ASP 状态。

建议：

- 原始状态保留在 `NormalizedAlert.status`；
- ASP 内部状态独立处理；
- `update_alert_status` 中维护源平台状态枚举表；
- 状态修改必须人工确认。

### 15.4 平台告警 ID 不稳定

需要构造复合 `dedup_key`：

```text
rule_id + source_entity + target_entity + normalized_time_window
```

并在文档中写清楚去重策略。

## 16. AiLPHA 插件的参考实现方向

AiLPHA 将作为第一个参考实现：

```text
PLUGINS/AiLPHA/client.py
PLUGINS/AiLPHA/mapper.py
PLUGINS/AiLPHA/connector.py
PLUGINS/AiLPHA/poller.py
PLUGINS/AiLPHA/writer.py
PLUGINS/AiLPHA/tools.py
MODULES/AiLPHA-Merge-Alarm.py
```

后续接入其他平台时，优先参考 AiLPHA 插件的结构，但不要复用 AiLPHA 的字段名和接口路径。

