# AiLPHA 对接功能测试文档

**适用范围：** AiLPHA 与 ASP C-lite 告警二次研判接入  
**覆盖阶段：** 阶段 0-7  
**当前状态：** 已完成离线 fixture、poller、module、只读生产准备、弱回写 dry-run、只读调查工具测试；生产 AiLPHA 接入待权限审批。

## 1. 测试目标

验证以下闭环能力：

```text
AiLPHA fixture / API
        ↓
AiLPHAClient
        ↓
AiLPHAConnector
        ↓
NormalizedAlert
        ↓
AiLPHA Poller
        ↓
Redis Stream / dry-run publisher
        ↓
MODULES/AiLPHA-Merge-Alarm.py
        ↓
ASP Alert / Case / Artifact 映射
        ↓
AI 分析调度
        ↓
AiLPHA weak writeback dry-run
        ↓
AiLPHA read-only tools
```

重点验证：

- 不接生产环境时 fixture 可跑通；
- dry-run 不写 Redis、不写 AiLPHA、不污染状态库；
- 真实 API 模式有生产安全预检；
- 模块映射出的 Alert/Case/Artifact 字段可用；
- 弱回写只写备注和 URL，不改状态；
- 只读调查工具有时间窗口和数量限制；
- 状态修改默认被双重开关拦截。

## 2. 测试环境要求

基础要求：

- Python 3.13+；
- 已安装项目依赖；
- 当前工作目录为项目根目录；
- Redis/SIRP/AiLPHA 不是所有离线测试的必需项。

推荐命令前缀：

```powershell
cd C:\Users\vms\Documents\Projects\agentic-soc-platform
```

## 3. 测试数据

fixture 文件：

```text
tests/fixtures/ailpha_merge_alarm_list.json
tests/fixtures/ailpha_merge_alarm_detail.json
```

这些样例模拟：

- `GET /openapi/v2.0/merge-alarms`
- `GET /openapi/v1.0/merge-alarm/detail`

样例不包含生产数据。

## 4. 测试命令总览

建议完整离线回归：

```powershell
.\.venv\Scripts\python.exe -m compileall -q PLUGINS\AiLPHA MODULES\AiLPHA-Merge-Alarm.py tests\test_ailpha_connector_fixture.py tests\test_ailpha_poller_fixture.py tests\test_ailpha_merge_alarm_module.py tests\test_ailpha_production_readonly.py tests\test_ailpha_writer.py tests\test_ailpha_tools.py
.\.venv\Scripts\python.exe tests\test_ailpha_connector_fixture.py
.\.venv\Scripts\python.exe tests\test_ailpha_poller_fixture.py
.\.venv\Scripts\python.exe tests\test_ailpha_merge_alarm_module.py
.\.venv\Scripts\python.exe tests\test_ailpha_production_readonly.py
.\.venv\Scripts\python.exe tests\test_ailpha_writer.py
.\.venv\Scripts\python.exe tests\test_ailpha_tools.py
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --preflight-only --json
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --json
```

全部通过后，说明离线接入链路正常。

## 5. 用例 1：AiLPHA Connector fixture 映射

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_connector_fixture.py
```

验证内容：

- list fixture 可生成 1 条 `SourceAlertRef`；
- `connector_name == "ailpha"`；
- `source_system == "AiLPHA"`；
- `source_alert_type == "merge_alarm"`；
- severity 为 `High`；
- status 为 `unprocessed`；
- detail fixture 可生成 `NormalizedAlert`；
- 可提取源 IP、目的 IP、IOC、资产、ATT&CK 映射。

预期结果：

```text
命令退出码为 0，无异常输出。
```

## 6. 用例 2：AiLPHA Poller fixture dry-run

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_poller_fixture.py
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --json
```

预期输出：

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

检查点：

- dry-run 不连接 Redis；
- dry-run 不创建 `Docker/DB/ailpha_connector_state*.sqlite3`；
- 不调用 AiLPHA 外部接口。

## 7. 用例 3：生产只读预检

默认 fixture 配置预检：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --preflight-only --json
```

预期：

```json
{
  "success": true,
  "warnings": []
}
```

生产模板未填密钥时预检：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --config PLUGINS\AiLPHA\CONFIG.production.example.py --preflight-only --json
```

预期：

```json
{
  "success": false,
  "error": "base_url must be configured for real AiLPHA API mode.; api_key must be configured for real AiLPHA API mode."
}
```

说明：

- 未配置真实 `base_url/api_key` 前必须被阻断；
- 生产真实 API 模式下，`max_alerts_per_run` 必须受上限保护；
- `writeback.enabled` 和 `status_update_enabled` 必须关闭。

## 8. 用例 4：生产只读响应样例捕获

前置：

- 生产接入申请已通过；
- 已创建本地 `PLUGINS/AiLPHA/CONFIG.py`；
- 已配置 `AILPHA_BASE_URL` 和 `AILPHA_API_KEY`；
- `writeback.enabled=false`；
- `writeback.status_update_enabled=false`；
- `polling.dry_run=true`。

命令：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --preflight-only --json
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --save-samples-dir DATA\ailpha_samples --json
```

预期：

- 命令成功；
- `failed == 0`；
- `fetched <= polling.max_alerts_per_run`；
- `DATA/ailpha_samples` 下生成 JSON 样例；
- 样例 metadata 不包含明文 `apiKey`；
- AiLPHA 页面无备注和状态变化。

注意：

```text
DATA/ailpha_samples/ 已被 .gitignore 忽略，不应提交。
```

## 9. 用例 5：ASP Module Alert/Case 映射

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_merge_alarm_module.py
```

验证内容：

- `NormalizedAlert` 可构造 `AlertModel`；
- severity `High` 可映射为 `Severity.HIGH`；
- product category 为 `ProductCategory.SIEM`；
- `source_uid` 等于 AiLPHA `source_alert_id`；
- `correlation_uid` 可生成；
- Artifact 包含源 IP、目的 IP、域名 IOC、资产 ID；
- 可构造 `CaseModel`；
- 同一 `aggCondition` 即使 `source_alert_id/dedup_key` 变化，也生成相同 `correlation_uid`。

预期：

```text
命令退出码为 0。
```

真实联调时还需验证：

- Redis Stream 消费；
- SIRP Alert/Case 实际落库；
- `Case.mark_analysis_requested` 实际入队；
- ASP 页面展示。

## 10. 用例 6：弱回写 dry-run

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_writer.py
```

验证内容：

- `writeback.enabled=false` 默认拒绝写回；
- dry-run 返回 payload；
- payload 包含 `alarmNotes` 和 `url`；
- payload 不包含 `alarmStatus`；
- 备注超长会裁剪；
- `status_update_enabled=false` 默认拒绝状态修改；
- 非 dry-run 模拟成功会标记本地状态库为 `written`；
- 临时失败可按配置重试。

预期：

```text
命令退出码为 0。
```

真实联调前必须保持：

```text
writeback.enabled=false
writeback.status_update_enabled=false
```

真实弱回写只允许在人工选择测试告警后开启。

## 11. 用例 7：只读调查工具

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_tools.py
```

验证内容：

- `search_logs` 会传递 `startTime/endTime/query`；
- 返回数量超过上限会被裁剪；
- 超过最大时间窗口会抛出 `ToolLimitError`；
- 聚合、时序、资产、威胁情报、工单、原始告警/事件/日志查询会走对应 client 方法；
- `update_alert_status` 默认关闭。

预期：

```text
命令退出码为 0。
```

生产联调时建议优先只测：

- `get_asset`；
- `query_ioc`；
- 短时间窗口 `search_logs`；
- 小 size 的 `aggregate_logs`。

## 12. 用例 8：真实 Redis 投递与 Module 消费

前置：

- Redis 配置完成；
- SIRP 配置完成；
- ASP 通过 `manage.py runserver --noreload` 或 Uvicorn 启动；
- ModuleEngine 日志显示已加载 `AiLPHA-Merge-Alarm`；
- AiLPHA 只读 dry-run 已通过。

投递命令：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --no-dry-run --json
```

检查 Redis：

```text
AiLPHA-Merge-Alarm
```

检查 SIRP：

- Alert 创建成功；
- Case 创建或更新成功；
- Artifact 创建成功；
- Case 分析调度字段更新；
- `CASE_ANALYSIS_QUEUE` 有分析任务或到达冷却时间后入队。

安全检查：

- AiLPHA 告警状态无变化；
- AiLPHA 无备注新增，除非明确进入阶段 6 真实弱回写联调；
- 本地 SQLite 状态库记录已投递。

## 13. 用例 9：状态修改保护

目标：

确认任何默认配置下都不能自动修改 AiLPHA 告警状态。

检查配置：

```text
tools.allow_status_update=false
writeback.status_update_enabled=false
writeback.enabled=false
```

测试命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_writer.py
.\.venv\Scripts\python.exe tests\test_ailpha_tools.py
```

预期：

- 状态修改请求返回 `success=false`；
- 返回消息包含 `disabled`；
- 不调用真实 AiLPHA。

## 14. 测试通过标准

离线通过标准：

- 所有 `tests/test_ailpha_*.py` 退出码为 0；
- `poller --once --dry-run --json` 返回 `failed=0`；
- dry-run 不生成 Redis 消息；
- dry-run 不生成 AiLPHA 状态变更；
- 不生成未忽略的生产样例文件。

生产只读通过标准：

- `--preflight-only` 通过；
- `--once --dry-run` 通过；
- 真实响应样例已保存；
- mapper 能处理真实字段；
- AiLPHA 无备注和状态变化。

真实投递通过标准：

- Redis Stream 有消息；
- ModuleEngine 成功消费；
- SIRP Alert/Case/Artifact 可见；
- Case AI 分析调度可见；
- 无重复投递；
- AiLPHA 仍无状态变化。

弱回写通过标准：

- 仅测试告警被写入备注和 URL；
- 状态未变化；
- AiLPHA 页面显示可读；
- 本地状态库 `writeback_status=written`；
- 失败时不会影响 ASP 内部分析结果。

## 15. 测试问题记录模板

```text
问题编号：
发现时间：
测试用例：
环境：
命令：
实际结果：
预期结果：
日志/截图：
影响范围：
处理结论：
```
