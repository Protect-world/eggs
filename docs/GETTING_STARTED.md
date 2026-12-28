# 本地打开步骤与项目结构 · Local Setup & Project Structure

[中文](#中文) | [English](#english)

---

## 中文

### 1. 环境准备

| 项目 | 要求 |
| --- | --- |
| Python | ≥ 3.11（用到 `tomllib`），`python --version` 确认 |
| 依赖 | 无，全部标准库 |
| 可选 | `pip install curl_cffi`，仅用于 LINUX DO 的 Cloudflare 防护 |

首次使用请复制 `config.example.toml` 为 `config.toml` 再修改（真实配置含邮箱等敏感信息，不入库）。
| 网络 | 访问 GitHub / linux.do 等建议配置代理；程序会自动读取系统代理，也可用环境变量 `HTTPS_PROXY` |

### 2. 获取代码并首次运行

```bash
git clone https://github.com/<你的用户名>/eggs-monitor.git
cd eggs-monitor

# 首次巡检：只建基线不推送（避免把存量几十条当成新发现）
python -m eggs once

# 看看库里有什么
python -m eggs dump --hours 48
```

运行后在项目目录下自动生成 `data/eggs.db`（SQLite）。

### 3. 打开本地面板

```bash
python -m eggs web            # 默认 http://127.0.0.1:8787/
python -m eggs web --port 9000  # 换端口
```

浏览器打开后可以：

- 顶部查看各信源状态（最近成功时间、抓到条数、失败 / 冷却状态）与"上次巡检"信息
- 用 **状态 / 来源 / 类型** 三个下拉框和搜索框筛选鸡蛋
- 点击 **已领 / 忽略** 把条目标记为 `dismissed`（不再提醒），可再次点击恢复
- 点击 **立即巡检** 手动触发一轮抓取（会真实请求各信源）
- 底部 **运行日志** 查看最近 200 行日志

面板只监听 `127.0.0.1`，仅本机可访问。

### 4. 常驻运行

```bash
python -m eggs run            # 每 20 分钟巡检，每日 09:30 汇总，后台起面板，日志写入 data/monitor.log
```

**Windows 一键控制**：双击 `scripts/eggsctl.vbs`——没在运行就后台启动并询问是否打开面板；已在运行则弹窗选择「重启 / 停止 / 取消」。脚本会自动找解释器（项目内 `.venv` → `%LocalAppData%\Python\bin` → PATH 里的 `pythonw`）。

**Windows 登录自启**：把 `scripts/EggsMonitor.vbs` 复制到启动文件夹
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\`。
脚本默认调用 PATH 里的 `pythonw`；如果 `pythonw` 不在 PATH，用记事本打开脚本，把 `pythonw` 改成解释器完整路径（如 `C:\Python312\pythonw.exe`）。

**Linux（systemd）**：

```ini
# /etc/systemd/system/eggs.service
[Unit]
Description=eggs free-ai monitor
After=network-online.target

[Service]
WorkingDirectory=/opt/eggs
Environment=EGG_SMTP_PASSWORD=你的授权码
ExecStart=/usr/bin/python3 -m eggs run
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

### 5. 配置一览（`config.toml`）

| 配置段 | 作用 |
| --- | --- |
| `[paths]` | `db`：SQLite 文件位置，相对路径以项目根目录为基准 |
| `[schedule]` | `interval_minutes` 巡检间隔；`digest_at` 每日汇总时间（北京时间） |
| `[push]` | `max_per_day` 每日推送上限 |
| `[web]` | `enabled` 常驻模式是否后台起面板；`port` 端口；`host` 监听地址（默认 127.0.0.1，公网部署改 0.0.0.0）；`token` 访问令牌（公网部署务必设置，页面与接口都要带 `?token=` 或 Cookie） |
| `[notify.email]` / `[notify.wecom]` | 推送通道，密码 / 授权码通过环境变量注入 |
| `[sources.<name>]` | 各信源开关与参数；新增信源在 `eggs/sources/` 加文件并注册 |
| `[verify]` | 推送前是否抽查链接可达性 |
| `[cleanup]` | `stale_days` 过期标记天数；`keep_days` 物理删除天数（0 = 不删除） |

### 6. 项目结构图

```
eggs-monitor/
│
├── config.toml ─────────────── 全部可调参数（信源 / 推送 / 调度 / 清理）
├── scripts/
│   ├── eggsctl.vbs ────────── Windows 一键控制：双击启动 / 重启 / 停止
│   └── EggsMonitor.vbs ─────── Windows 静默启动脚本
├── docs/
│   └── GETTING_STARTED.md ───── 本文档
│
├── eggs/ ────────────────────── 主程序包
│   ├── __main__.py ──────────── python -m eggs 入口
│   ├── cli.py ───────────────── 命令行：once / run / dump / web
│   ├── config.py ────────────── 路径、时区、加载 config.toml
│   │
│   ├── pipeline.py ──────────── ★ 主流程编排（一轮巡检）
│   ├── rules.py ─────────────── 筛选：什么算"鸡蛋"
│   ├── kinds.py ─────────────── 鸡蛋类型定义与推断
│   ├── models.py ────────────── Deal 数据模型（含 promo_key 指纹）
│   ├── verify.py ────────────── 推送前抽查
│   │
│   ├── store.py ─────────────── SQLite 台账（去重 / 状态 / 清理）
│   ├── net.py ───────────────── HTTP 客户端（代理、指纹轮换、熔断）
│   ├── notify.py ────────────── 邮件 / 企业微信推送
│   │
│   ├── web/ ─────────────────── 本地面板
│   │   ├── __init__.py ──────── HTTP 接口（/api/deals /api/health /api/run /api/mark /api/logs）
│   │   └── page.html ────────── 页面（单文件 HTML/CSS/JS）
│   │
│   └── sources/ ─────────────── 信源适配器，统一接口 fetch(cfg) -> list[Deal]
│       ├── cybereggs.py        赛博鸡蛋（渠道目录）
│       ├── github_lists.py     GitHub 免费额度清单（多清单合并）
│       ├── github_tokens.py    GitHub free-ai-tokens
│       ├── linuxdo.py          LINUX DO 福利羊毛
│       ├── openrouter.py       OpenRouter 免费模型
│       ├── rss.py              通用 RSS / Atom
│       └── tokenfbi.py         Token FBI
│
├── tests/ ───────────────────── 单元测试（python -m unittest discover -s tests）
└── data/ ────────────────────── 运行时数据（自动生成，已 gitignore）
    ├── eggs.db
    └── monitor.log
```

### 7. 数据流

```
            ┌──────────── 一轮巡检 pipeline.run_cycle ────────────┐
            │                                                     │
 sources/   │   rules.check_egg      store (SQLite)     notify    │
 各信源 ──▶ │ 抓 Deal ──▶ 筛选 ──▶ 按 promo_key 判新/变更 ──▶ 推送邮件/企微 │
            │                          │                            │
            │                          ├─ 第一层 expire_stale：标记失效 │
            │                          └─ 第二层 purge：物理删除      │
            └─────────────────────────────────────────────────────┘
                                   │
                                   ▼
                        web 面板（读库 / 手动巡检 / 标记已领）
```

- 每个信源只负责"把网页变成一组 `Deal`"，不关心去重和推送
- `promo_key` 是唯一指纹：库里不存在 = 新增；存在但截止日 / 福利 / 链接变了 = 变更
- 面板与巡检共用同一个 `Store`，内部用锁串行化，可同时运行

### 8. 运行测试

```bash
python -m unittest discover -s tests
```

---

## English

### 1. Prerequisites

| Item | Requirement |
| --- | --- |
| Python | ≥ 3.11 (uses `tomllib`); check with `python --version` |
| Dependencies | None — standard library only |
| Optional | `pip install curl_cffi`, only for LINUX DO's Cloudflare protection |

On first use, copy `config.example.toml` to `config.toml` and edit that (real configs hold private info like email credentials and are not tracked).
| Network | A proxy is recommended for GitHub / linux.do; the system proxy is picked up automatically, or set `HTTPS_PROXY` |

### 2. Get the Code and Run Once

```bash
git clone https://github.com/<your-user>/eggs-monitor.git
cd eggs-monitor

# First crawl only builds a baseline (nothing is pushed yet)
python -m eggs once

# Inspect the database
python -m eggs dump --hours 48
```

`data/eggs.db` (SQLite) is created automatically inside the project folder.

### 3. Open the Local Dashboard

```bash
python -m eggs web              # http://127.0.0.1:8787/ by default
python -m eggs web --port 9000  # different port
```

In the browser you can:

- See every source's status (last success, deal count, failing / cooling down) and the last crawl time in the header
- Filter deals with the **State / Source / Kind** dropdowns and the search box
- Click **已领 / 忽略** to mark a deal as `dismissed` (no more reminders); click again to restore
- Click **立即巡检** to trigger a crawl manually (this really requests every source)
- Read the last 200 log lines in the **运行日志** console at the bottom

The dashboard binds to `127.0.0.1` and is only reachable from this machine.

### 4. Run as a Daemon

```bash
python -m eggs run              # crawl every 20 min, daily digest at 09:30, dashboard in background, logs to data/monitor.log
```

**Windows one-click control**: double-click `scripts/eggsctl.vbs` — if eggs is not running it starts it in the background and offers to open the dashboard; if it is running, a dialog offers **Restart / Stop / Cancel**. The script locates the interpreter automatically (`.venv` in the project → `%LocalAppData%\Python\bin` → `pythonw` on PATH).

**Windows autostart**: copy `scripts/EggsMonitor.vbs` into the Startup folder
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\`.
The script calls `pythonw` from PATH; if `pythonw` is not on PATH, open the script in Notepad and replace `pythonw` with the full interpreter path (e.g. `C:\Python312\pythonw.exe`).

**Linux (systemd)**:

```ini
# /etc/systemd/system/eggs.service
[Unit]
Description=eggs free-ai monitor
After=network-online.target

[Service]
WorkingDirectory=/opt/eggs
Environment=EGG_SMTP_PASSWORD=your-auth-code
ExecStart=/usr/bin/python3 -m eggs run
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

### 5. Configuration Reference (`config.toml`)

| Section | Purpose |
| --- | --- |
| `[paths]` | `db`: SQLite file location; relative paths resolve from the project root |
| `[schedule]` | `interval_minutes` crawl interval; `digest_at` daily digest time (Beijing time) |
| `[push]` | `max_per_day` daily push quota |
| `[web]` | `enabled` start the dashboard in daemon mode; `port`; `host` bind address (default 127.0.0.1; use 0.0.0.0 for public deployments); `token` access token (required publicly — every page/API request must carry `?token=` or the cookie) |
| `[notify.email]` / `[notify.wecom]` | push channels; secrets are injected through environment variables |
| `[sources.<name>]` | per-source switches and parameters; add new sources under `eggs/sources/` |
| `[verify]` | spot-check link reachability before pushing |
| `[cleanup]` | `stale_days` days before marking expired; `keep_days` days before deleting (0 = never delete) |

### 6. Project Structure

See the tree in the Chinese section above — the layout is identical; key modules:

| Module | Responsibility |
| --- | --- |
| `cli.py` / `__main__.py` | Command line entry (`once` / `run` / `dump` / `web`) |
| `config.py` | Project paths, timezone, `config.toml` loading |
| `pipeline.py` | One crawl cycle: fetch → filter → detect new/changed → expire/purge → push → bookkeeping |
| `sources/*` | One adapter per source, uniform `fetch(cfg) -> list[Deal]` |
| `rules.py` / `kinds.py` | "What counts as an egg" rules; deal kinds |
| `store.py` | SQLite ledger: de-duplication, state, two-tier cleanup |
| `net.py` / `verify.py` | HTTP client (proxy, fingerprint rotation, circuit breaker); pre-push checks |
| `notify.py` | Email / WeCom delivery |
| `web/` | Local dashboard: HTTP API (`__init__.py`) + page (`page.html`) |
| `tests/` | Unit tests (`python -m unittest discover -s tests`) |
| `data/` | Runtime data (auto-generated, git-ignored) |

### 7. Data Flow

```
            ┌──────────── one crawl cycle: pipeline.run_cycle ───────────┐
            │                                                             │
 sources/   │   rules.check_egg       store (SQLite)        notify       │
 adapters ─▶│  Deal ──▶ filter ──▶ new / changed by promo_key ──▶ Email / WeCom │
            │                           │                                 │
            │                           ├─ tier 1 expire_stale: mark expired │
            │                           └─ tier 2 purge: delete rows       │
            └─────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
                     web dashboard (browse / crawl now / mark claimed)
```

- Each source only turns a page into a list of `Deal`s; it knows nothing about de-duplication or pushing
- `promo_key` is the fingerprint: not in the database = new; present but deadline / benefit / URL changed = changed
- The dashboard and the crawler share one `Store`, serialized by a lock, so they can run together

### 8. Run the Tests

```bash
python -m unittest discover -s tests
```
