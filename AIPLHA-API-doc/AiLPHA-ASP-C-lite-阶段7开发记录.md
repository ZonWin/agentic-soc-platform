# AiLPHA 与 ASP C-lite 阶段 7 开发记录

**日期：** 2026-05-27  
**状态：** 阶段 7 已完成只读调查工具与状态处置预留离线实现  
**范围：** 新增 AiLPHA 普通 Python 调查工具层，封装日志、聚合、资产、威胁情报、工单、原始告警/事件/日志查询，并保留状态修改入口但默认关闭；尚未注册为 MCP/Agent 工具，尚未连接生产 AiLPHA。

## 1. 本阶段目标

阶段 7 目标：

- 新增 `PLUGINS/AiLPHA/tools.py`；
- 封装 ES 明细查询；
- 封装 ES 聚合查询；
- 封装 ES 时序统计；
- 封装资产查询；
- 封装威胁情报查询；
- 封装工单查询；
- 封装安全告警、事件、日志查询；
- 所有查询工具限制时间窗口和返回数量；
- 预留 `update_alert_status`，但默认关闭；
- 保持普通 Python 函数形式，供后续 Agent/MCP 适配。

本阶段没有做：

- 未注册 MCP；
- 未给 Agent 暴露工具；
- 未连接真实 AiLPHA；
- 未执行真实 ES / 资产 / 情报查询；
- 未开启状态修改；
- 未创建或处理工单。

## 2. 已完成文件

新增：

```text
PLUGINS/AiLPHA/tools.py
tests/test_ailpha_tools.py
AIPLHA-API-doc/AiLPHA-ASP-C-lite-阶段7开发记录.md
```

修改：

```text
PLUGINS/AiLPHA/__init__.py
PLUGINS/AiLPHA/client.py
PLUGINS/AiLPHA/CONFIG.example.py
PLUGINS/AiLPHA/CONFIG.production.example.py
```

## 3. 核心设计

### 3.1 AiLPHAReadOnlyTools

文件：

```text
PLUGINS/AiLPHA/tools.py
```

核心类：

```python
class AiLPHAReadOnlyTools:
    def search_logs(...)
    def aggregate_logs(...)
    def histogram_logs(...)
    def get_asset(...)
    def search_assets(...)
    def query_ioc(...)
    def list_orders(...)
    def search_security_alarms(...)
    def search_security_events(...)
    def search_security_logs(...)
    def update_alert_status(...)
```

辅助：

```python
class ToolLimitError(ValueError)
build_tools(config, client=None)
parse_time(value)
```

### 3.2 配置项

新增配置：

```python
"tools": {
    "max_time_window_minutes": 60,
    "max_results": 50,
    "default_page": 1,
    "allow_status_update": False,
}
```

说明：

- `max_time_window_minutes`：日志、事件、告警类查询最大时间窗口；
- `max_results`：所有列表类查询最大返回数量；
- `default_page`：默认分页页码；
- `allow_status_update`：工具层状态修改开关，默认关闭。

### 3.3 查询限制

时间窗口限制：

- `search_logs`；
- `aggregate_logs`；
- `histogram_logs`；
- `search_security_alarms`；
- `search_security_events`；
- `search_security_logs`。

这些工具必须传：

```text
start_time
end_time
```

且：

```text
end_time >= start_time
end_time - start_time <= tools.max_time_window_minutes
```

超出限制时抛出：

```text
ToolLimitError
```

返回数量限制：

- 所有列表类查询都会设置 `$page` 与 `$size`；
- 若调用方传入 `size > tools.max_results`，会自动裁剪为 `max_results`；
- 若调用方未传 `size`，默认使用 `max_results`。

### 3.4 封装的 AiLPHA API

`AiLPHAClient` 新增：

```text
query_es_histogram
search_security_alarms
search_security_events
search_security_logs
```

对应 API：

| Client 方法 | API |
|---|---|
| `query_es_list` | `/openapi/v1.0/es-list-queries` |
| `query_es_agg` | `/openapi/v1.0/es-agg-queries` |
| `query_es_histogram` | `/openapi/v1.0/es-histograms` |
| `query_asset` | `/openapi/v1.0/asset/{assetId}` |
| `query_security_assets` | `/openapi/v1.0/security-assets` |
| `query_threat_intelligence` | `/openapi/v1.0/threat-intelligences` |
| `list_orders` | `/openapi/v1.0/orders` |
| `search_security_alarms` | `/openapi/v1.0/security-alarms` |
| `search_security_events` | `/openapi/v1.0/security-events` |
| `search_security_logs` | `/openapi/v1.0/security-logs` |

这些 API 的真实参数仍需生产文档/接口联调确认。当前工具层只负责安全边界、参数透传和统一入口。

### 3.5 状态修改预留

`AiLPHAReadOnlyTools.update_alert_status(request)` 已预留，但默认关闭。

保护条件：

```python
"tools": {
    "allow_status_update": False
}
```

默认行为：

```text
直接返回 WritebackResult(success=False)
不调用 AiLPHA
不修改告警状态
```

即使未来设置 `tools.allow_status_update=True`，仍需通过阶段 6 的双重保护：

```python
"writeback": {
    "enabled": True,
    "status_update_enabled": True
}
```

因此状态修改需要同时显式开启两层开关。

## 4. 验证情况

### 4.1 语法编译

命令：

```powershell
.\.venv\Scripts\python.exe -m compileall -q PLUGINS\AiLPHA tests\test_ailpha_tools.py
```

结果：

```text
通过
```

### 4.2 工具离线测试

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_tools.py
```

验证内容：

- `search_logs` 会传递 `startTime`、`endTime`、`query`；
- `size=100` 会被裁剪为配置上限 `20`；
- 超过 `max_time_window_minutes` 的日志查询会被 `ToolLimitError` 拦截；
- `aggregate_logs` 会调用 `query_es_agg`；
- `histogram_logs` 会调用 `query_es_histogram`；
- `get_asset` 会调用 `query_asset`；
- `search_assets` 会裁剪 `$size`；
- `query_ioc` 会传递 `IoC`；
- `list_orders` 会传递分页和数量限制；
- `search_security_alarms`、`search_security_events`、`search_security_logs` 会调用对应 client 方法；
- `update_alert_status` 默认返回失败，不调用真实状态修改。

结果：

```text
通过
```

### 4.3 阶段 2-6 回归

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_writer.py
.\.venv\Scripts\python.exe tests\test_ailpha_connector_fixture.py
.\.venv\Scripts\python.exe tests\test_ailpha_poller_fixture.py
.\.venv\Scripts\python.exe tests\test_ailpha_merge_alarm_module.py
.\.venv\Scripts\python.exe tests\test_ailpha_production_readonly.py
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --json
```

结果：

```text
通过
```

dry-run poller 结果：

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

## 5. 当前限制

阶段 7 已完成代码层封装，但仍需生产联调确认：

- ES 明细查询参数名；
- ES 聚合查询参数名；
- ES histogram 参数名和 interval 格式；
- `/security-assets` 支持的关键字、IP、组织过滤字段；
- `/threat-intelligences` 的 `IoC` 与 `intelligenceSourceCode` 实际字段名；
- `/orders` 的分页与状态过滤字段；
- `/security-alarms`、`/security-events`、`/security-logs` 与 ES 查询能力的重叠边界；
- 各接口响应大小、超时和权限范围。

当前未实现：

- MCP 工具注册；
- Agent 自动调用工具；
- 工单创建；
- 工单处理；
- 自动状态处置。

## 6. 后续建议

生产只读权限下来后，建议先做只读工具联调：

1. 使用最短时间窗口调用 `search_logs`；
2. 使用已知 IOC 调用 `query_ioc`；
3. 使用已知资产 ID 调用 `get_asset`；
4. 用较小 `size` 调用 `search_assets`；
5. 用测试条件调用 `aggregate_logs`；
6. 根据真实响应更新工具参数名；
7. 固化 2-3 个真实响应样例到本地忽略目录；
8. 再考虑是否把工具注册给 Agent/MCP。

状态修改建议继续保持关闭，直到明确人工审批流程、AiLPHA 状态枚举和单条定位方式。
