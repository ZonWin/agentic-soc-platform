# ASP 系统部署指引

**适用范围：** Agentic SOC Platform 本地、测试、准生产部署  
**当前代码基线：** Python 3.13+，Django 6，Redis Stream，SQLite，本地/外部 SIRP，LLM 插件  
**说明：** 本文档面向 ASP 系统部署。AiLPHA 接入部署只作为可选 sidecar 说明，详细测试见 `AiLPHA对接功能测试文档.md`。

## 1. 部署架构

ASP 运行时由以下组件组成：

```text
ASP Django / ASGI 服务
        ↓
后台服务 MainMonitor
        ↓
ModuleEngine / PlaybookLoader / Case Analysis Queue
        ↓
Redis Stack
        ↓
MODULES/* 消费 Redis Stream
        ↓
SIRP API 创建 Alert / Case / Artifact
        ↓
LLM 插件生成 AI 调查报告
```

核心路径：

```text
ASP/settings.py
manage.py
Lib/monitor.py
Lib/moduleengine.py
MODULES/
PLUGINS/
Docker/RedisStack/docker-compose.yml
Docker/DB/db.sqlite3
Docker/Log/django.log
```

## 2. 环境要求

基础环境：

- Python 3.13 或更高版本；
- Redis Stack；
- 可访问 SIRP/Nocoly 服务；
- 可访问 LLM OpenAI-compatible API 或本地模型服务；
- Windows PowerShell、Linux shell 均可运行，本文以 PowerShell 为主。

端口建议：

| 服务 | 默认端口 | 说明 |
|---|---:|---|
| ASP Django/ASGI | `7000` | 可按需调整 |
| Redis | `6379` | Redis Stream / Cache |
| RedisInsight | `8001` | Redis Stack 管理页面 |
| SIRP/Nocoly | `8880` 示例 | 以实际部署为准 |

## 3. 获取代码

进入项目目录：

```powershell
cd C:\Users\vms\Documents\Projects\agentic-soc-platform
```

如从 Git 拉取：

```powershell
git clone <repo-url>
cd agentic-soc-platform
```

## 4. Python 依赖安装

推荐使用项目已有 `uv.lock`：

```powershell
uv sync
```

若不用 `uv`，可使用虚拟环境和 pip：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -e .
```

确认 Python 可用：

```powershell
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m compileall -q ASP Core Lib PLUGINS MODULES
```

## 5. 启动 Redis Stack

项目提供 Redis Stack compose：

```powershell
cd Docker\RedisStack
docker compose up -d
cd ..\..
```

默认密码：

```text
redis-stack-password-for-agentic-soc-platform
```

本机部署时，建议将 Redis 配置写成：

```python
REDIS_URL = "redis://:redis-stack-password-for-agentic-soc-platform@127.0.0.1:6379/"
REDIS_STREAM_MAX_LENGTH = 10000
REDIS_MAX_CONNECTIONS = 10
```

检查 Redis：

```powershell
docker ps
```

RedisInsight：

```text
http://127.0.0.1:8001
```

## 6. 准备配置文件

项目中真实 `CONFIG.py` 被 `.gitignore` 忽略，不应提交。

### 6.1 Redis 配置

必须配置。`ASP/settings.py` 在启动时会导入 `PLUGINS.Redis.CONFIG`。

```powershell
Copy-Item PLUGINS\Redis\CONFIG.example.py PLUGINS\Redis\CONFIG.py
```

按实际 Redis 地址修改：

```python
REDIS_URL = "redis://:redis-stack-password-for-agentic-soc-platform@127.0.0.1:6379/"
```

### 6.2 SIRP 配置

模块落库和 AI 分析依赖 SIRP API。

```powershell
Copy-Item PLUGINS\SIRP\CONFIG.example.py PLUGINS\SIRP\CONFIG.py
```

修改：

```python
SIRP_URL = "http://<sirp-host>:<port>"
SIRP_APPKEY = "<appkey>"
SIRP_SIGN = "<sign>"
SIRP_NOTICE_WEBHOOK = "http://<sirp-host>:<port>/api/workflow/hooks/<hook-id>"
```

如使用本地 Nocoly/SIRP，需要先导入：

```text
Docker/SIRP/SIRP.mdy
```

### 6.3 LLM 配置

AI 分析依赖 LLM 配置。

```powershell
Copy-Item PLUGINS\LLM\CONFIG.example.py PLUGINS\LLM\CONFIG.py
```

按实际模型服务修改 `LLM_CONFIGS`，至少保证常用标签可用：

```text
fast
cheap
powerful
function_calling
structured_output
```

### 6.4 其他插件配置

按需复制：

```powershell
Copy-Item PLUGINS\ELK\CONFIG.example.py PLUGINS\ELK\CONFIG.py
Copy-Item PLUGINS\Splunk\CONFIG.example.py PLUGINS\Splunk\CONFIG.py
Copy-Item PLUGINS\AlienVaultOTX\CONFIG.example.py PLUGINS\AlienVaultOTX\CONFIG.py
```

AiLPHA 接入可选配置：

```powershell
Copy-Item PLUGINS\AiLPHA\CONFIG.production.example.py PLUGINS\AiLPHA\CONFIG.py
```

生产密钥建议用环境变量：

```powershell
$env:AILPHA_BASE_URL = "https://<ailpha-host>"
$env:AILPHA_API_KEY = "<api-key>"
```

## 7. 数据库准备

项目默认使用 SQLite：

```text
Docker/DB/db.sqlite3
```

首次部署或清库后执行：

```powershell
.\.venv\Scripts\python.exe manage.py migrate
```

如需要 Django admin：

```powershell
.\.venv\Scripts\python.exe manage.py createsuperuser
```

## 8. 启动 ASP

### 8.1 开发/测试启动

推荐使用 `--noreload`，避免 Django autoreload 导致后台服务重复启动：

```powershell
.\.venv\Scripts\python.exe manage.py runserver 0.0.0.0:7000 --noreload
```

`manage.py runserver` 在 `--noreload` 或真实 worker 进程中会设置：

```text
ASP_START_BACKGROUND_SERVICES=1
ASP_BACKGROUND_SERVICES_SOURCE=manage.py runserver
```

后台服务包括：

- Playbook pending 订阅；
- Case analysis scheduler；
- Case analysis queue worker；
- ModuleEngine；
- `MODULES/*.py` Stream 消费模块。

### 8.2 ASGI/Uvicorn 启动

使用 Uvicorn 时需手动开启后台服务环境变量：

```powershell
$env:ASP_START_BACKGROUND_SERVICES = "1"
$env:ASP_BACKGROUND_SERVICES_SOURCE = "uvicorn"
.\.venv\Scripts\uvicorn.exe ASP.asgi:application --host 0.0.0.0 --port 7000
```

也可参考：

```text
Docker/Uvicorn/uvicorn.toml
```

## 9. 启动后检查

### 9.1 Django 检查

```powershell
.\.venv\Scripts\python.exe manage.py check
```

### 9.2 日志检查

```text
Docker/Log/django.log
```

重点观察：

```text
RedisStreamAPI init finished.
Bootstrapping background services
Background services started.
Loaded <n> modules from 'MODULES' directory
```

### 9.3 Redis 检查

可在 RedisInsight 中查看 Stream：

```text
CASE_ANALYSIS_QUEUE
AiLPHA-Merge-Alarm
其他 MODULES 同名 Stream
```

## 10. AiLPHA Sidecar 可选启动

仅用于 AiLPHA C-lite 接入。

预检：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --preflight-only --json
```

fixture dry-run：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --json
```

生产只读 dry-run：

```powershell
.\.venv\Scripts\python.exe -m PLUGINS.AiLPHA.poller --once --dry-run --save-samples-dir DATA\ailpha_samples --json
```

真实投递 Redis 前必须确认：

```text
writeback.enabled=false
writeback.status_update_enabled=false
polling.max_alerts_per_run<=10
```

## 11. 生产部署建议

生产/准生产环境建议：

- 使用固定 `SECRET_KEY` 环境变量；
- 使用服务管理器托管 ASP 和 AiLPHA sidecar；
- Redis 使用持久化卷；
- SIRP/Nocoly 使用正式数据库和备份；
- `Docker/DB/db.sqlite3` 仅用于轻量或测试部署；
- 所有 `CONFIG.py` 只存在于服务器本地；
- `DATA/ailpha_samples/` 不入库；
- Redis、SIRP、LLM、AiLPHA 的密钥统一使用环境变量或密钥管理系统；
- 日志目录定期轮转。

固定 `SECRET_KEY` 示例：

```powershell
$env:SECRET_KEY = "<long-random-secret>"
```

## 12. 常见问题

### 12.1 启动时报 `No module named PLUGINS.Redis.CONFIG`

原因：缺少 Redis 真实配置。

处理：

```powershell
Copy-Item PLUGINS\Redis\CONFIG.example.py PLUGINS\Redis\CONFIG.py
```

并修改 `REDIS_URL`。

### 12.2 Redis 连接失败

检查：

- Redis Stack 是否启动；
- `REDIS_URL` 主机、端口、密码是否正确；
- 本机部署时不要继续使用示例中的 `192.168.241.128`。

### 12.3 后台服务没有启动

检查启动方式：

- `manage.py runserver` 建议加 `--noreload`；
- `uvicorn` 需要设置 `ASP_START_BACKGROUND_SERVICES=1`。

### 12.4 Module 没消费消息

检查：

- `MODULES/<模块名>.py` 文件名是否和 Redis Stream 名称一致；
- Redis Stream 是否有消息；
- `Docker/Log/django.log` 是否有模块加载异常；
- 对应插件配置是否缺失。

### 12.5 AI 分析未执行

检查：

- Case 是否调用 `Case.mark_analysis_requested`；
- `CASE_ANALYSIS_QUEUE` 是否有消息；
- LLM 配置是否可用；
- SIRP Case row id 是否有效。
