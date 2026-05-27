# AiLPHA 与 ASP C-lite 阶段 6 开发记录

**日期：** 2026-05-27  
**状态：** 阶段 6 已完成弱回写离线实现与验证  
**范围：** 新增 AiLPHA 弱回写 Writer，实现 AI 研判备注与详情 URL 的 dry-run/真实调用入口、备注裁剪、失败重试、状态修改保护和本地状态库记录；尚未连接生产 AiLPHA。

## 1. 本阶段目标

阶段 6 目标：

- 新增 `PLUGINS/AiLPHA/writer.py`；
- 实现 `write_analysis_note`；
- 只写 `alarmNotes` 与 `url`，不写 `alarmStatus`；
- 支持 dry-run；
- 支持备注长度裁剪；
- 支持回写失败重试；
- 支持回写结果写入本地 SQLite 状态库；
- 实现 `update_alert_status` 但默认关闭；
- 将回写入口接入 `AiLPHAConnector`。

由于生产环境接入仍在申请中，本阶段未做：

- 未访问真实 AiLPHA；
- 未验证 `/openapi/v2.0/merge-alarms/status` 生产行为；
- 未验证 `alarmNotes` 是追加还是覆盖；
- 未验证 `url` 在 AiLPHA 页面上的展示效果；
- 未开启任何状态修改。

## 2. 已完成文件

新增：

```text
PLUGINS/AiLPHA/writer.py
tests/test_ailpha_writer.py
AIPLHA-API-doc/AiLPHA-ASP-C-lite-阶段6开发记录.md
```

修改：

```text
PLUGINS/AiLPHA/__init__.py
PLUGINS/AiLPHA/CONFIG.example.py
PLUGINS/AiLPHA/CONFIG.production.example.py
PLUGINS/AiLPHA/connector.py
```

## 3. 核心设计

### 3.1 AiLPHAWriter

文件：

```text
PLUGINS/AiLPHA/writer.py
```

核心类：

```python
class AiLPHAWriter:
    def write_analysis_note(self, result: AnalysisWriteback) -> WritebackResult:
        ...

    def update_alert_status(self, request: StatusUpdateRequest) -> WritebackResult:
        ...
```

调用底层：

```text
AiLPHAClient.update_merge_alarm_status(payload)
        ↓
POST /openapi/v2.0/merge-alarms/status
```

### 3.2 write_analysis_note

输入模型：

```text
PLUGINS.AlertConnector.models.AnalysisWriteback
```

字段来源：

| payload 字段 | 来源 |
|---|---|
| `baasAlarmUuid` | `source_alert_id` |
| `dedupKey` | `dedup_key` |
| `condition` | `raw_analysis.condition` / `raw_analysis.aggCondition` |
| `aggCondition` | `raw_analysis.aggCondition` |
| `windowId` | `raw_analysis.windowId` |
| `startTime` | `raw_analysis.startTime` |
| `endTime` | `raw_analysis.endTime` |
| `alarmNotes` | 格式化后的 AI 辅助研判备注 |
| `url` | `detail_url` |
| `alarmSource` | `writeback.alarm_source`，默认 `ASP-AI` |

明确不写：

```text
alarmStatus
```

### 3.3 备注格式

默认备注结构：

```text
[ASP AI-assisted triage]
Summary: ...
Recommended severity: ...
Confidence: ...
Key evidence:
1. ...
Recommended actions:
1. ...
Detail URL: ...
Generated at: ...
Notice: This is AI-assisted triage output and is not an automatic disposition.
```

说明：

- 前缀由 `writeback.note_prefix` 配置；
- 最大长度由 `writeback.max_note_length` 配置；
- 超长时保留末尾 `[truncated]`；
- 文案明确说明该结论是 AI 辅助研判，不是自动处置。

### 3.4 dry-run 行为

`writeback.dry_run=True` 或 `client.dry_run=True` 时：

- 不发真实 HTTP 请求；
- 返回将要提交的 payload；
- `WritebackResult.dry_run=True`；
- 不写 SQLite 状态库。

dry-run 响应示例：

```json
{
  "dry_run": true,
  "path": "/openapi/v2.0/merge-alarms/status",
  "payload": {
    "baasAlarmUuid": "...",
    "alarmNotes": "...",
    "url": "...",
    "alarmSource": "ASP-AI"
  }
}
```

### 3.5 失败重试

配置项：

```python
"writeback": {
    "retry_attempts": 0,
    "retry_delay_seconds": 5,
}
```

行为：

- 默认不重试；
- 配置 `retry_attempts > 0` 时，失败后按固定间隔重试；
- 最后一次仍失败时返回 `WritebackResult(success=False)`；
- 非 dry-run 失败会尝试写入本地状态库 `writeback_status=failed`。

### 3.6 状态库记录

非 dry-run 的 `write_analysis_note`：

- 成功后调用 `ConnectorStateStore.mark_writeback(..., success=True)`；
- 失败后调用 `ConnectorStateStore.mark_writeback(..., success=False, error_message=...)`；
- 状态库路径来自 `config.state.sqlite_path`；
- 状态库不可用时只记录 warning，不影响 `WritebackResult` 返回。

dry-run 不写状态库，避免开发验证污染状态。

### 3.7 状态修改保护

`update_alert_status` 已实现但默认被保护：

```python
"writeback": {
    "enabled": False,
    "status_update_enabled": False,
}
```

保护逻辑：

- `status_update_enabled=False` 时直接返回失败；
- 不调用 AiLPHA；
- 不构造真实状态修改请求；
- 即使 `writeback.enabled=True`，只要 `status_update_enabled=False` 仍不可修改状态。

只有未来人工确认流程明确后，才允许显式开启。

### 3.8 Connector 接入

文件：

```text
PLUGINS/AiLPHA/connector.py
```

新增：

```python
self.writer = AiLPHAWriter(client=client, config=self.config)

def write_analysis_note(self, result):
    return self.writer.write_analysis_note(result)

def update_alert_status(self, request):
    return self.writer.update_alert_status(request)
```

因此通用 `BaseAlertConnector` 契约已由 AiLPHA 具体实现完整覆盖。

## 4. 验证情况

### 4.1 语法编译

命令：

```powershell
.\.venv\Scripts\python.exe -m compileall -q PLUGINS\AiLPHA tests\test_ailpha_writer.py
```

结果：

```text
通过
```

### 4.2 Writer 离线测试

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_writer.py
```

验证内容：

- `writeback.enabled=False` 时拒绝写回；
- dry-run 模式下返回 payload；
- note payload 包含 `alarmNotes` 与 `url`；
- note payload 不包含 `alarmStatus`；
- payload 保留 `baasAlarmUuid`、`aggCondition`、`windowId`；
- 备注超长可裁剪；
- `status_update_enabled=False` 时拒绝状态修改；
- `AiLPHAConnector.write_analysis_note` 能正确委托到 Writer；
- 非 dry-run 模拟成功后会将状态库 `writeback_status` 标记为 `written`；
- 临时失败可按配置重试并成功。

结果：

```text
通过
```

### 4.3 阶段 2-5 回归

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_connector_fixture.py
.\.venv\Scripts\python.exe tests\test_ailpha_poller_fixture.py
.\.venv\Scripts\python.exe tests\test_ailpha_merge_alarm_module.py
.\.venv\Scripts\python.exe tests\test_ailpha_production_readonly.py
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --json
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --preflight-only --json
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

预检结果：

```json
{
  "success": true,
  "warnings": []
}
```

## 5. 当前限制

阶段 6 当前是离线实现，仍需生产权限后确认：

1. `/openapi/v2.0/merge-alarms/status` 能否只写 `alarmNotes` 和 `url`；
2. 不传 `alarmStatus` 时是否绝对不会改变源状态；
3. `alarmNotes` 是追加、覆盖，还是形成处置记录；
4. `condition` / `aggCondition` / `windowId` / `startTime` / `endTime` 哪些是必填；
5. `url` 是否在 AiLPHA 前端可点击；
6. 备注长度、换行、英文/中文、特殊字符限制；
7. `alarmSource=ASP-AI` 是否允许；
8. 失败响应格式；
9. 批量命中风险。

## 6. 后续联调建议

生产接入批准后，建议顺序：

1. 保持 `writeback.enabled=false`，先完成阶段 5 只读 dry-run；
2. 确认 ASP Case URL 真实格式；
3. 将一条测试告警的 `AnalysisWriteback` 以 `writeback.enabled=true`、`writeback.dry_run=true` 跑 dry-run；
4. 人工检查 payload；
5. 只对明确测试告警开启一次真实弱回写；
6. 在 AiLPHA 页面确认备注和 URL 展示；
7. 确认状态未变化；
8. 确认 SQLite `writeback_status=written`；
9. 再决定是否接入自动回写触发器。

## 7. 下一阶段建议

下一阶段建议进入：

```text
阶段 7：调查工具与状态处置预留
```

但在生产权限未到位前，也可以先只做只读工具：

- `PLUGINS/AiLPHA/tools.py`；
- ES 明细查询；
- ES 聚合查询；
- 资产查询；
- 威胁情报查询；
- 工单查询；
- 所有工具默认限制时间窗口和返回数量；
- 状态修改继续保持默认关闭。
