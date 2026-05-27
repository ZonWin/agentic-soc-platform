# AiLPHA 与 ASP C-lite 阶段 5 开发记录

**日期：** 2026-05-27  
**状态：** 阶段 5 已完成只读生产试接入准备与离线验证  
**范围：** 新增生产只读配置模板、poller 预检保护、真实 API 响应样例留存能力和阶段 5 验证；尚未连接真实 AiLPHA 生产环境。

## 1. 本阶段目标

阶段 5 目标：

- 准备生产只读试接入配置模板；
- 确保真实 API 模式下默认不回写 AiLPHA；
- 确保真实 API 模式下拉取数量受控；
- 在请求发出前执行安全预检；
- 支持保存真实 AiLPHA 列表/详情响应样例；
- 确保响应样例目录不入库；
- 在无生产凭据的情况下完成离线验证。

本阶段没有做：

- 未配置真实 `base_url`；
- 未配置真实 `api_key`；
- 未访问生产 AiLPHA；
- 未真实投递 Redis；
- 未启动 ModuleEngine；
- 未回写 `alarmNotes`；
- 未修改 AiLPHA 告警状态。

## 2. 已完成文件

新增：

```text
PLUGINS/AiLPHA/CONFIG.production.example.py
tests/test_ailpha_production_readonly.py
AIPLHA-API-doc/AiLPHA-ASP-C-lite-阶段5开发记录.md
```

修改：

```text
.gitignore
PLUGINS/AiLPHA/CONFIG.example.py
PLUGINS/AiLPHA/client.py
PLUGINS/AiLPHA/poller.py
```

## 3. 核心设计

### 3.1 生产只读配置模板

文件：

```text
PLUGINS/AiLPHA/CONFIG.production.example.py
```

使用方式：

```powershell
Copy-Item PLUGINS\AiLPHA\CONFIG.production.example.py PLUGINS\AiLPHA\CONFIG.py
```

`CONFIG.py` 已被 `.gitignore` 忽略，不应提交。

关键默认值：

```python
"mock": {
    "fixture_list_path": None,
    "fixture_detail_path": None,
},
"polling": {
    "lookback_minutes": 10,
    "max_alerts_per_run": 5,
    "page_size": 5,
    "severities": ["High", "Medium"],
    "statuses": ["unprocessed"],
    "dry_run": True,
},
"writeback": {
    "enabled": False,
    "status_update_enabled": False,
    "dry_run": True,
},
"production_safety": {
    "enabled": True,
    "max_alerts_per_run_limit": 10,
    "require_writeback_disabled": True,
    "require_status_update_disabled": True,
}
```

说明：

- 生产模板默认关闭 fixture；
- 默认真实 API dry-run；
- 单轮最多 5 条；
- 回写关闭；
- 状态修改关闭；
- 样例捕获默认开启，目录为 `DATA/ailpha_samples`。

### 3.2 Git 忽略规则

`.gitignore` 新增：

```text
DATA/ailpha_samples/
```

用途：

- 保存真实 AiLPHA 响应样例；
- 避免生产告警数据误入版本库。

### 3.3 预检保护

文件：

```text
PLUGINS/AiLPHA/poller.py
```

新增：

```python
class PreflightError(RuntimeError)
run_preflight(config, dry_run_override=None)
```

真实 API 模式判断：

```text
mock.fixture_list_path is empty
and
mock.fixture_detail_path is empty
```

真实 API 模式下预检项：

- `base_url` 必须配置；
- `base_url` 不应仍是 example；
- `api_key` 必须配置；
- `polling.max_alerts_per_run <= production_safety.max_alerts_per_run_limit`；
- `writeback.enabled == False`；
- `writeback.status_update_enabled == False`。

如果真实 API 模式下不是 dry-run：

- 不直接阻断；
- 输出 warning；
- 语义是允许后续只读拉取后投递 Redis/ASP，但仍然禁止 AiLPHA 回写。

### 3.4 CLI 新参数

`poller.py` 新增：

```text
--preflight-only
--save-samples-dir
```

示例：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --preflight-only --json
```

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --save-samples-dir DATA\ailpha_samples --json
```

说明：

- `--preflight-only` 只做配置安全检查，不发出 AiLPHA 请求；
- `--save-samples-dir` 会开启响应样例捕获并覆盖保存目录。

### 3.5 环境变量扩展

新增支持：

```text
AILPHA_SAMPLE_CAPTURE_ENABLED
AILPHA_SAMPLE_CAPTURE_DIR
```

已有敏感项仍可通过环境变量注入：

```text
AILPHA_BASE_URL
AILPHA_API_KEY
AILPHA_DRY_RUN
AILPHA_STREAM_NAME
```

推荐生产试接入优先用环境变量注入密钥，避免把密钥写入文件。

### 3.6 响应样例留存

文件：

```text
PLUGINS/AiLPHA/client.py
```

新增配置：

```python
"sample_capture": {
    "enabled": True,
    "directory": "DATA/ailpha_samples",
}
```

捕获范围：

- `list_merge_alarms` 响应；
- `get_merge_alarm_detail` 响应。

保存格式：

```json
{
  "captured_at": "...",
  "metadata": {
    "method": "GET",
    "path": "...",
    "params": {}
  },
  "response": {}
}
```

安全处理：

- 捕获 metadata 不写入 `apiKey`；
- 若参数中出现 `apiKey`、`api_key`、`token`、`authorization`，会替换为 `***REDACTED***`；
- 响应正文仍可能包含生产告警数据，因此目录被 `.gitignore` 忽略。

## 4. 验证情况

### 4.1 语法编译

命令：

```powershell
.\.venv\Scripts\python.exe -m compileall -q PLUGINS\AiLPHA MODULES\AiLPHA-Merge-Alarm.py tests\test_ailpha_connector_fixture.py tests\test_ailpha_poller_fixture.py tests\test_ailpha_merge_alarm_module.py tests\test_ailpha_production_readonly.py
```

结果：

```text
通过
```

### 4.2 阶段 5 离线测试

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_production_readonly.py
```

验证内容：

- fixture 模式下预检通过；
- 真实 API 模式缺少 `base_url` / `api_key` 时预检阻断；
- 真实 API 模式非 dry-run 时输出 warning；
- 响应样例捕获可写文件；
- 捕获 metadata 不包含明文 `apiKey`；
- 真实请求参数仍会带 `apiKey`。

结果：

```text
通过
```

### 4.3 阶段 2/3/4 回归

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_connector_fixture.py
.\.venv\Scripts\python.exe tests\test_ailpha_poller_fixture.py
.\.venv\Scripts\python.exe tests\test_ailpha_merge_alarm_module.py
```

结果：

```text
通过
```

### 4.4 默认 fixture 预检

命令：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --preflight-only --json
```

结果：

```json
{
  "success": true,
  "warnings": []
}
```

### 4.5 生产模板预检

命令：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --config PLUGINS\AiLPHA\CONFIG.production.example.py --preflight-only --json
```

结果：

```json
{
  "success": false,
  "error": "base_url must be configured for real AiLPHA API mode.; api_key must be configured for real AiLPHA API mode."
}
```

结论：

```text
生产模板在未填真实地址和密钥前会被预检阻断，符合预期。
```

### 4.6 默认 fixture dry-run

命令：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --json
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

## 5. 真实生产试接入操作建议

### 5.1 准备配置

复制生产模板：

```powershell
Copy-Item PLUGINS\AiLPHA\CONFIG.production.example.py PLUGINS\AiLPHA\CONFIG.py
```

推荐用环境变量注入敏感项：

```powershell
$env:AILPHA_BASE_URL = "https://ailpha.example.internal"
$env:AILPHA_API_KEY = "<api-key>"
```

保留以下安全项：

```text
polling.dry_run=true
writeback.enabled=false
writeback.status_update_enabled=false
polling.max_alerts_per_run<=10
```

### 5.2 先做预检

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --preflight-only --json
```

预检通过后再进行真实 API dry-run。

### 5.3 真实 API 只读 dry-run

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --save-samples-dir DATA\ailpha_samples --json
```

检查：

- 输出 `failed == 0`；
- `fetched` 不超过配置上限；
- `DATA/ailpha_samples` 生成列表与详情样例；
- 样例字段能被 mapper 正确识别；
- AiLPHA 页面确认没有任何备注或状态变化。

### 5.4 后续真实投递 Redis

只有真实 API dry-run 通过后，才建议进入：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --no-dry-run --json
```

此时仍需保持：

```text
writeback.enabled=false
writeback.status_update_enabled=false
```

该命令可能写入 Redis Stream 和本地 SQLite 状态库，但仍不应写 AiLPHA。

## 6. 当前限制

阶段 5 当前只是完成生产只读试接入准备，尚未完成：

- 真实 AiLPHA 接口连通性验证；
- 真实响应字段差异修正；
- Redis/SIRP 真实联调；
- ModuleEngine 消费真实 Stream；
- ASP 页面字段展示确认；
- AI 报告质量评估。

## 7. 下一步建议

下一步建议在获得生产 `base_url` 与 `api_key` 后，严格按以下顺序执行：

1. `--preflight-only --json`；
2. `--once --dry-run --save-samples-dir DATA\ailpha_samples --json`；
3. 人工检查 `DATA/ailpha_samples`；
4. 如字段与 fixture 不一致，先修 mapper；
5. 再运行 `--once --no-dry-run --json` 投递 Redis；
6. 启动或观察 ModuleEngine；
7. 检查 ASP Alert/Case；
8. 确认 AI 分析调度字段；
9. 仍保持 AiLPHA 回写关闭；
10. 最后才进入阶段 6 弱回写开发。
