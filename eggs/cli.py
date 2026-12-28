import argparse
import sys
import time
from datetime import datetime, timedelta, timezone

from . import web
from .config import BJ, DEFAULT_CONFIG, LOG_PATH, load_config
from .pipeline import run_cycle, send_digest
from .store import Store


class _Tee:
    """run 模式把输出同时写到终端（可能不存在）和 data/monitor.log。"""

    def __init__(self, stream, log):
        self._stream = stream
        self._log = log

    def write(self, s):
        if self._stream is not None:
            self._stream.write(s)
        self._log.write(s)

    def flush(self):
        if self._stream is not None:
            self._stream.flush()
        self._log.flush()

    def __getattr__(self, name):
        # 让 isatty 等属性透传给真实 stdout（pythonw 下 _stream 为 None）
        return getattr(self._stream, name)


def dump(store: Store, hours: int):
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    rows = store.recent(since)
    print(f"近 {hours} 小时库内 {len(rows)} 条：\n")
    for r in rows:
        flag = "已推" if r["pushed_count"] else ("基线" if r["notified_at"] else "待推")
        print(f"[{flag}] {r['platform']}｜{r['title'][:46]}")
        print(f"        {r['benefit'][:80]}")
        print(f"        截止 {r['deadline'] or '长期'}｜{r['url']}")
    print(f"\n库内总计 {store.conn.execute('SELECT COUNT(*) FROM deals').fetchone()[0]} 条")


def run_forever(cfg: dict, store: Store):
    interval = int((cfg.get("schedule") or {}).get("interval_minutes", 20))
    digest_at = str((cfg.get("schedule") or {}).get("digest_at", "09:30"))
    if digest_at in ("", "off", "none"):
        digest_min = -1  # 多台机器分工时，只让一台发汇总，其余填 off
    else:
        h, m = digest_at.split(":")
        digest_min = int(h) * 60 + int(m)
    if (cfg.get("web") or {}).get("enabled", True):
        web.start_background(cfg, store)
    print(f"[start] 每 {interval} 分钟巡检一次，{'不发每日汇总' if digest_min < 0 else f'每日 {digest_at} 发汇总'}；Ctrl+C 退出")
    while True:
        print(f"[tick] {datetime.now(BJ).strftime('%Y-%m-%d %H:%M:%S')}")
        try:
            run_cycle(cfg, store)
            now = datetime.now(BJ)
            today = now.strftime("%Y-%m-%d")
            now_min = now.hour * 60 + now.minute
            # 只在 09:30~10:30 这一小时窗口补发，避免半夜启动进程时误发
            if digest_min >= 0 and digest_min <= now_min < digest_min + 60 and store.meta_get("last_digest") != today:
                if send_digest(cfg, store):
                    store.meta_set("last_digest", today)
        except Exception as exc:  # noqa: BLE001 常驻进程不能因单轮异常退出
            print(f"[error] 本轮异常: {exc!r}")
        time.sleep(interval * 60)


def bridge(cfg: dict) -> int:
    """在能走代理的本机抓指定源（如 linux.do），推送到服务器面板的库；服务器巡检时补推通知。"""
    import json
    from urllib.request import Request, build_opener, ProxyHandler
    from .sources import SOURCES
    b = cfg.get("bridge") or {}
    url, token = str(b.get("url") or ""), str(b.get("token") or "")
    if not url or not token:
        print("[bridge] 请先在 config.toml [bridge] 填 url 和 token")
        return 1
    src_cfg = cfg.get("sources") or {}
    deals = []
    for name in b.get("sources") or ["linuxdo"]:
        fetch = SOURCES.get(name)
        if not fetch:
            print(f"[bridge] 未知信源 {name}，跳过")
            continue
        try:
            got = fetch(src_cfg.get(name) or {})
            deals.extend(got)
            print(f"[bridge] {name}: 抓到 {len(got)} 条")
        except Exception as exc:  # noqa: BLE001 单源失败不影响其余
            print(f"[bridge] {name} 抓取失败：{exc!r}")
    if not deals:
        print("[bridge] 无数据，跳过上传")
        return 0
    payload = [{f: getattr(d, f) for f in ("source", "platform", "title", "benefit", "condition",
                                           "deadline", "url", "confidence", "kind", "promo_key")} for d in deals]
    req = Request(url + "?token=" + token, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                  headers={"Content-Type": "application/json"}, method="POST")
    opener = build_opener(ProxyHandler({}))  # 自家服务器直连，不走代理
    with opener.open(req, timeout=30) as r:
        print(f"[bridge] 服务器响应: {r.read().decode('utf-8', 'replace')}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="eggs", description="免费 AI 资源（鸡蛋）监控")
    parser.add_argument("cmd", choices=["once", "run", "dump", "web", "bridge"])
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--force-notify", action="store_true", help="忽略首次建基线抑制，强制推送")
    parser.add_argument("--hours", type=int, default=48, help="dump 查看最近多少小时")
    parser.add_argument("--port", type=int, help="web 模式监听端口，默认取 config [web] port")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    store = Store(cfg["paths"]["db"])
    log_file = None
    try:
        if args.cmd == "once":
            run_cycle(cfg, store, force_notify=args.force_notify)
            return 0
        if args.cmd == "dump":
            dump(store, args.hours)
            return 0
        if args.cmd == "web":
            web.serve(cfg, store, args.port).serve_forever()
            return 0
        if args.cmd == "bridge":
            return bridge(cfg)
        log_path = LOG_PATH
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.exists() and log_path.stat().st_size > 5 * 1024 * 1024:
            log_path.replace(log_path.with_name("monitor.log.1"))
        log_file = open(log_path, "a", encoding="utf-8", buffering=1)
        sys.stdout = _Tee(sys.stdout, log_file)
        sys.stderr = _Tee(sys.stderr, log_file)
        run_forever(cfg, store)
        return 0
    finally:
        store.close()
        if log_file:
            log_file.close()
