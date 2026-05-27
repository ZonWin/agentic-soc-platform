# AiLPHA 与 ASP C-lite 阶段 3 开发记录

**日期：** 2026-05-27  
**状态：** 阶段 3 已完成 fixture/dry-run sidecar 实现与验证  
**范围：** 新增 AiLPHA Poller Sidecar，支持命令行单轮拉取、循环轮询、dry-run、fixture replay 和基础失败重试；不连接生产 AiLPHA，不修改 ASP 核心源码。

## 1. 本阶段目标

阶段 3 目标：

- 新增 `PLUGINS/AiLPHA/poller.py`；
- 支持 `--once` 单轮运行；
- 支持 `--loop` 持续轮询；
- 支持 `--dry-run`；
- 支持 fixture replay；
- 支持按 `lookback_minutes` 计算 `PollWindow`；
- 接入 `ConnectorStateStore`；
- 接入 `RedisAlertPublisher`；
- 输出清晰运行摘要；
- 为后续真实 API 只读 dry-run 做准备。

本阶段仍保持安全默认：

- 默认使用 `CONFIG.example.py`；
- 默认使用 fixture；
- 默认 `polling.dry_run=True`；
- dry-run 不连接 Redis；
- dry-run 不写 SQLite 状态库；
- 不做任何 AiLPHA 回写；
- 不修改告警状态。

## 2. 已完成文件

新增：

```text
PLUGINS/AiLPHA/poller.py
tests/test_ailpha_poller_fixture.py
AIPLHA-API-doc/AiLPHA-ASP-C-lite-阶段3开发记录.md
```

修改：

```text
PLUGINS/AiLPHA/CONFIG.example.py
```

新增配置项：

```python
"retry_attempts": 0,
"retry_delay_seconds": 5,
```

## 3. 核心设计

### 3.1 配置加载

文件：

```text
PLUGINS/AiLPHA/poller.py
```

配置加载顺序：

```text
--config 指定路径
        ↓
PLUGINS/AiLPHA/CONFIG.py
        ↓
PLUGINS/AiLPHA/CONFIG.example.py
```

实现细节：

- 使用 `importlib.util.spec_from_file_location` 从文件加载 `AILPHA_CONFIG`；
- 相对路径统一按项目根目录解析；
- 支持环境变量覆盖关键项。

支持的环境变量：

```text
AILPHA_BASE_URL
AILPHA_API_KEY
AILPHA_VERIFY_SSL
AILPHA_CONNECT_TYPE
AILPHA_CASCADE_ORG_ID
AILPHA_DRY_RUN
AILPHA_STREAM_NAME
AILPHA_FIXTURE_LIST_PATH
AILPHA_FIXTURE_DETAIL_PATH
```

### 3.2 PollWindow 计算

`build_poll_window(config)` 根据配置生成阶段 1 通用模型：

```text
PollWindow
  start_time = now - polling.lookback_minutes
  end_time = now
  page_size = polling.page_size
  filters.order_by
  filters.condition
  filters.severities
  filters.statuses
```

时间格式：

```text
YYYY-MM-DD HH:MM:SS
```

命令行可用 `--start-time` 和 `--end-time` 覆盖。

### 3.3 Runner 组装

`build_runner(config)` 组装：

```text
AiLPHAClient
        ↓
AiLPHAConnector
        ↓
ConnectorRunner
        ↓
RedisAlertPublisher
        ↓
ConnectorStateStore 或 NullStateStore
```

安全行为：

- `dry_run=True` 时使用 `NullStateStore`，不创建 SQLite 文件；
- `publish.enabled=False` 时同样进入 dry-run publish 行为；
- 非 dry-run 且 `publish.enabled=True` 时才使用真实 `ConnectorStateStore`；
- `ConnectorRunner` 继续复用阶段 1 的去重与投递逻辑。

### 3.4 命令行入口

入口：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --json
```

主要参数：

```text
--config
--once
--loop
--dry-run
--no-dry-run
--fixture-list
--fixture-detail
--state-path
--stream-name
--lookback-minutes
--max-alerts
--page-size
--start-time
--end-time
--json
--log-level
```

说明：

- 不指定 `--loop` 时默认运行单轮；
- `--once` 作为显式单轮参数保留；
- `--dry-run` 强制 dry-run；
- `--no-dry-run` 用于后续真实投递前的显式切换；
- `--json` 用于脚本化读取运行摘要。

### 3.5 失败重试

支持配置：

```text
polling.retry_attempts
polling.retry_delay_seconds
```

行为：

- 当单轮结果 `failed > 0` 时，按配置进行整轮重试；
- 默认 `retry_attempts=0`，避免开发期因为网络或配置问题产生额外等待；
- 非 dry-run 场景下，已成功投递的告警可由阶段 1 状态库去重，避免重复投递。

## 4. 验证情况

### 4.1 语法编译

命令：

```powershell
.\.venv\Scripts\python.exe -m compileall -q PLUGINS\AiLPHA tests\test_ailpha_connector_fixture.py tests\test_ailpha_poller_fixture.py
```

结果：

```text
通过
```

### 4.2 Connector fixture 回归

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_connector_fixture.py
```

结果：

```text
通过
```

### 4.3 Poller fixture 单元验证

命令：

```powershell
.\.venv\Scripts\python.exe tests\test_ailpha_poller_fixture.py
```

验证内容：

- `lookback_minutes` 可正确计算 `start_time`；
- `page_size`、等级、状态过滤可写入 `PollWindow.filters`；
- fixture/dry-run 模式可跑通 `run_once`；
- dry-run 不创建 SQLite 状态库文件。

结果：

```text
通过
```

### 4.4 CLI dry-run smoke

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

额外检查：

```text
Docker/DB 下未生成 ailpha_connector_state*.sqlite3
```

结论：

```text
fixture/dry-run sidecar 链路通过。
```

## 5. 当前限制

阶段 3 已完成 sidecar 离线运行能力，但尚未实现：

- 真实 AiLPHA API 只读 dry-run；
- Redis Stream 真实投递；
- ASP Module 消费 Stream；
- ASP Alert/Case 落地；
- AI 分析调度；
- `PLUGINS/AiLPHA/writer.py`；
- `PLUGINS/AiLPHA/tools.py`。

当前失败重试为整轮重试，不是单条告警级别的细粒度重试。非 dry-run 依赖阶段 1 状态库减少重复投递风险。

## 6. 与总体方案的对应关系

本阶段对应总体方案中的：

```text
阶段 3：AiLPHA Poller Sidecar
```

已经满足：

- 新增 `PLUGINS/AiLPHA/poller.py`；
- 支持 `--once`；
- 支持 `--dry-run`；
- 支持轮询模式 `--loop`；
- 支持失败重试配置；
- 支持日志与 JSON 摘要输出；
- fixture 模式下能把告警送入 dry-run publisher；
- dry-run 不连接 Redis、不写 SQLite、不回写外部系统。

## 7. 下一阶段建议

下一阶段建议进入：

```text
阶段 4：ASP Module 落地 Alert/Case
```

建议开发顺序：

1. 调研现有 `MODULES/` 的 Redis Stream 消费模式；
2. 调研 `PLUGINS/SIRP` 的 `AlertModel`、`CaseModel` 和 Artifact 处理方式；
3. 新增 `MODULES/AiLPHA-Merge-Alarm.py`；
4. 消费 `AiLPHA-Merge-Alarm` Stream；
5. 将 `NormalizedAlert` 转为 ASP Alert；
6. 提取 IP、域名、端口、IOC、资产等 Artifact；
7. 生成 `correlation_uid`；
8. 创建或更新 Case；
9. 调用现有分析调度入口；
10. 回写阶段 1 SQLite 状态中的 `asp_alert_id`、`asp_case_id` 和 `analysis_status`。

阶段 4 的重点验收：

- 手工写入 Stream 的 AiLPHA 样例能被 Module 消费；
- 样例告警能落地为 ASP Alert；
- 相同聚合键能关联到同一 Case；
- Artifact 提取结果可读；
- AI 分析调度字段被正确设置；
- 不触发任何 AiLPHA 回写。
