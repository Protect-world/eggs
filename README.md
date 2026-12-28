# 鸡蛋监控 · Eggs Monitor

> 定时抓取公开的免费 AI 额度信息（"鸡蛋"），按指纹去重判新，只把真正新增 / 变化的条目推送到邮箱或企业微信，并附带一个本地面板。
>
> Periodically crawls public free-AI-quota deals ("eggs"), de-duplicates them by fingerprint, pushes only what is genuinely new or changed to Email / WeCom, and ships with a local web dashboard.

[中文](#中文) | [English](#english)

---

## 中文

- Python ≥ 3.11，**仅用标准库**（`tomllib` / `sqlite3` / `smtplib` / `urllib`），克隆即用
- 可选依赖 `curl_cffi`：仅用于突破 LINUX DO 的 Cloudflare 防护，`pip install curl_cffi`
- 零依赖本地面板：看库内鸡蛋、信源健康、运行日志，手动巡检、标记已领 / 忽略、按状态 / 来源 / 类型筛选

### 目录结构

```
eggs-monitor/
├── config.toml              配置：信源开关、推送通道、巡检间隔、数据清理
├── README.md                本文件（中英双语）
├── docs/
│   └── GETTING_STARTED.md   本地打开步骤 + 项目结构图 + 数据流
├── scripts/
│   ├── eggsctl.vbs          Windows 一键控制：双击启动 / 重启 / 停止（无 python 命令行）
│   └── EggsMonitor.vbs      Windows 静默启动 / 登录自启脚本
├── eggs/                    主程序包
│   ├── __main__.py          `python -m eggs` 入口
│   ├── cli.py               命令行：once / run / dump / web
│   ├── config.py            项目路径、时区、配置加载
│   ├── pipeline.py          主流程：抓取 → 筛选 → 判新/变更 → 过期清理 → 推送 → 记账
│   ├── models.py            Deal 数据模型
│   ├── rules.py             "什么算鸡蛋"筛选规则
│   ├── kinds.py             鸡蛋类型（官方免费 / 活动福利 / 会员附赠 / 中转站 / 共享 Key / 其他渠道）
│   ├── store.py             SQLite 台账：去重、状态、两层自动清理
│   ├── net.py               HTTP 客户端（代理探测、curl_cffi 指纹轮换）
│   ├── notify.py            邮件 HTML / 企业微信机器人
│   ├── verify.py            推送前抽查链接可达性
│   ├── web/                 本地面板
│   │   ├── __init__.py      HTTP 接口（只监听 127.0.0.1）
│   │   └── page.html        面板页面（单文件 HTML/CSS/JS）
│   └── sources/             每个信源一个文件，fetch(cfg) -> list[Deal]
│       ├── cybereggs.py     赛博鸡蛋：免费 Token / API 渠道目录
│       ├── github_lists.py  GitHub 上的免费额度清单汇总（多清单合并）
│       ├── github_tokens.py GitHub free-ai-tokens 每日提交（Atom 源）
│       ├── ai_deals.py      AI 优惠聚合器（GitHub Pages 每日更新的变更事件流）
│       ├── linuxdo.py       LINUX DO 福利羊毛（Cloudflare 防护，best-effort）
│       ├── openrouter.py    OpenRouter 免费模型池
│       ├── rss.py           通用 RSS / Atom 订阅源
│       └── tokenfbi.py      Token FBI 情报库
├── tests/                   单元测试（unittest，55+ 用例）
└── data/                    运行时数据（自动生成，不提交）
    ├── eggs.db              SQLite 数据库
    └── monitor.log          常驻模式日志（>5MB 轮转为 monitor.log.1）
```

### 快速开始

```bash
# 0. 环境：Python ≥ 3.11（无需安装任何依赖）
python --version

# 1. 可选：装 curl_cffi，提高 LINUX DO 抓取成功率
python -m pip install curl_cffi

# 2. 先跑一次，建基线（首次只入库不推送，避免把存量几十条当成新发现）
python -m eggs once

# 3. 看库里有什么
python -m eggs dump --hours 48

# 4. 打开本地面板（默认 http://127.0.0.1:8787/）
python -m eggs web

# 5. 常驻运行：每 20 分钟巡检，每日 09:30 发汇总，同时后台起面板；Ctrl+C 退出
python -m eggs run
```

更详细的步骤（Windows / macOS / Linux、代理、自启）见 [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)。

### 数据存在哪里 / 自动清理

| 文件 | 说明 |
| --- | --- |
| `data/eggs.db` | SQLite 数据库，所有鸡蛋条目；位置由 `config.toml` 的 `[paths] db` 决定 |
| `data/monitor.log` | `run` 模式的运行日志，超过 5 MB 自动轮转为 `monitor.log.1` |

每轮巡检末尾执行两层清理（`[cleanup]`），防止数据库无限变大：

1. **过期标记**（`stale_days = 3`）：超过 3 天没再被任何源抓到、或已过截止日的条目标记为 `expired`，面板"失效"页可见；源再次抓到会自动恢复
2. **物理删除**（`keep_days = 5`）：超过 5 天没再被抓到的条目直接删除；截止日已过 5 天以上的条目无论状态一并删除。用户手动标记"已领 / 忽略"且未过截止日的条目会保留，避免源仍在列出时被当成新鸡蛋重复推送

### 推送通道

**邮件（QQ 邮箱示例）**

1. 手机 QQ 邮箱 → 设置 → 账户 → 开启 `POP3/SMTP 服务`，拿到 16 位授权码（不是 QQ 密码）
2. `config.toml` 的 `[notify.email]`：`enabled = true`，填 `user` 和 `to`
3. 设置环境变量后启动：

```powershell
# Windows PowerShell
$env:EGG_SMTP_PASSWORD = "你的授权码"
```

```bash
# Linux / macOS
export EGG_SMTP_PASSWORD="你的授权码"
```

**企业微信（可选双通道）**：群机器人 webhook 填入 `[notify.wecom]` 并 `enabled = true`。配置任意一个通道即可收到提醒，两个都配会同时发。

验证通道：`python -m eggs once --force-notify` 会跳过"首轮建基线"抑制，把符合条件的新增 / 待推条目发一遍（仅用于测试，正式运行不要加）。

### 判新规则

- `promo_key`：平台 + 活动的唯一指纹（github 提交日期 / linuxdo 帖子 id / openrouter 模型 id / tokenfbi slug 等）
- 首次出现的源只建基线不推送；之后新指纹 = 新增，已存在但 `deadline` / `benefit` / `url` 变化 = 变更（如延期、缩水）
- 没配通道时不标记已推，留到下一轮重试；每日推送上限 `push.max_per_day`（默认 15），按北京时间自然日计
- 已过截止日、付费折扣、无链接的条目直接丢弃
- 推送前抽查链接可达性，只标注可信度，不拦截

### 新增信源

在 `eggs/sources/` 新建一个文件，实现 `fetch(cfg) -> list[Deal]`，然后在 `sources/__init__.py` 注册即可。

### 已知限制

- **LINUX DO**：Cloudflare 风控严，需要代理 + `curl_cffi` 指纹轮换，仍是 best-effort；失败只记日志并熔断，不影响其他源
- **Token FBI** 是聚合站，`confidence` 标"待核实"
- 面板只监听本机 127.0.0.1，不支持远程访问

---

## English

- Python ≥ 3.11, **standard library only** (`tomllib` / `sqlite3` / `smtplib` / `urllib`) — clone and run
- Optional `curl_cffi`: only needed to get past LINUX DO's Cloudflare protection, `pip install curl_cffi`
- Zero-dependency local dashboard: browse deals, source health and logs; trigger a crawl; mark claimed / ignored; filter by state / source / kind

### Project Layout

```
eggs-monitor/
├── config.toml              Config: sources, push channels, schedule, cleanup
├── README.md                This file (Chinese / English)
├── docs/
│   └── GETTING_STARTED.md   Local setup steps + structure diagram + data flow
├── scripts/
│   ├── eggsctl.vbs          Windows one-click control: double-click to start / restart / stop
│   └── EggsMonitor.vbs      Windows silent launcher / autostart script
├── eggs/                    Main package
│   ├── __main__.py          `python -m eggs` entry
│   ├── cli.py               Commands: once / run / dump / web
│   ├── config.py            Project paths, timezone, config loading
│   ├── pipeline.py          Pipeline: fetch -> filter -> detect new/changed -> expire -> push -> bookkeeping
│   ├── models.py            Deal data model
│   ├── rules.py             "What counts as an egg" rules
│   ├── kinds.py             Deal kinds (official free / promo / membership bonus / relay / shared key / other)
│   ├── store.py             SQLite ledger: de-dup, state, two-tier auto cleanup
│   ├── net.py               HTTP client (proxy detection, curl_cffi fingerprint rotation)
│   ├── notify.py            Email HTML / WeCom bot
│   ├── verify.py            Pre-push link reachability check
│   ├── web/                 Local dashboard
│   │   ├── __init__.py      HTTP API (binds to 127.0.0.1 only)
│   │   └── page.html        Dashboard page (single-file HTML/CSS/JS)
│   └── sources/             One file per source, fetch(cfg) -> list[Deal]
│       ├── cybereggs.py     CyberEggs: free token / API channel directory
│       ├── github_lists.py  Free-quota lists on GitHub (merged across lists)
│       ├── github_tokens.py GitHub free-ai-tokens daily commits (Atom feed)
│       ├── ai_deals.py      AI deals aggregator (daily-updated change feed on GitHub Pages)
│       ├── linuxdo.py       LINUX DO welfare board (Cloudflare-protected, best effort)
│       ├── openrouter.py    OpenRouter free model pool
│       ├── rss.py           Generic RSS / Atom feeds
│       └── tokenfbi.py      Token FBI intel directory
├── tests/                   Unit tests (unittest, 55+ cases)
└── data/                    Runtime data (auto-generated, not committed)
    ├── eggs.db              SQLite database
    └── monitor.log          Daemon log (rotates to monitor.log.1 above 5 MB)
```

### Quick Start

```bash
# 0. Requirement: Python >= 3.11 (no dependencies to install)
python --version

# 1. Optional: curl_cffi improves LINUX DO success rate
python -m pip install curl_cffi

# 2. First run builds a baseline (nothing is pushed on the very first run)
python -m eggs once

# 3. Inspect what is in the database
python -m eggs dump --hours 48

# 4. Open the local dashboard (http://127.0.0.1:8787/ by default)
python -m eggs web

# 5. Run as a daemon: crawl every 20 min, daily digest at 09:30, dashboard in the background; Ctrl+C to stop
python -m eggs run
```

Step-by-step instructions (Windows / macOS / Linux, proxy, autostart) are in [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md).

### Where Data Lives / Automatic Cleanup

| File | Description |
| --- | --- |
| `data/eggs.db` | SQLite database with every deal; path is set by `[paths] db` in `config.toml` |
| `data/monitor.log` | Log of `run` mode; rotates to `monitor.log.1` above 5 MB |

Two cleanup tiers run at the end of every crawl (`[cleanup]`), so the database cannot grow forever:

1. **Expire** (`stale_days = 3`): deals not seen by any source for 3 days, or past their deadline, are marked `expired` (visible on the dashboard's "失效" tab). They become active again automatically if a source reports them again.
2. **Purge** (`keep_days = 5`): deals not seen for 5 days are deleted; deals whose deadline passed more than 5 days ago are deleted regardless of state. Deals you marked as claimed / ignored are kept until their deadline passes, so a source that still lists them cannot trigger a duplicate push.

### Push Channels

**Email (QQ Mail example)**

1. QQ Mail app → Settings → Account → enable `POP3/SMTP`, copy the 16-digit authorization code (not your QQ password)
2. In `config.toml` under `[notify.email]`: set `enabled = true`, fill in `user` and `to`
3. Export the code as an environment variable before starting:

```powershell
# Windows PowerShell
$env:EGG_SMTP_PASSWORD = "your-auth-code"
```

```bash
# Linux / macOS
export EGG_SMTP_PASSWORD="your-auth-code"
```

**WeCom (optional second channel)**: paste the group-bot webhook into `[notify.wecom]` and set `enabled = true`. Any configured channel is enough; if both are configured both are used.

To test a channel, `python -m eggs once --force-notify` skips the first-run baseline suppression and pushes everything eligible (testing only — do not use for regular runs).

### De-duplication Rules

- `promo_key`: a unique fingerprint of platform + promotion (GitHub commit date / linuxdo post id / OpenRouter model id / tokenfbi slug, …)
- The first run of each source only builds a baseline; afterwards a new fingerprint = new deal, and a changed `deadline` / `benefit` / `url` = changed deal (extended, shrunk, …)
- Without a channel nothing is marked as pushed, so deals are retried next round; `push.max_per_day` (default 15) is a per-calendar-day quota in Beijing time
- Expired, paid-discount and link-less items are dropped
- Links are spot-checked before pushing; this only annotates confidence and never blocks a push

### Adding a Source

Create a file in `eggs/sources/` implementing `fetch(cfg) -> list[Deal]` and register it in `sources/__init__.py`.

### Known Limitations

- **LINUX DO**: aggressive Cloudflare protection; needs a proxy plus `curl_cffi` fingerprint rotation and is still best effort. Failures are logged and circuit-broken without affecting other sources
- **Token FBI** is an aggregator; its `confidence` is "待核实" (unverified)
- The dashboard binds to 127.0.0.1 only and is not meant for remote access
