import time

from . import ai_deals, cybereggs, github_lists, github_tokens, linuxdo, openrouter, rss, tokenfbi

SOURCES = {
    "github_tokens": github_tokens.fetch,
    "linuxdo": linuxdo.fetch,
    "openrouter": openrouter.fetch,
    "tokenfbi": tokenfbi.fetch,
    "cybereggs": cybereggs.fetch,
    "github_lists": github_lists.fetch,
    "ai_deals": ai_deals.fetch,
    "rss": rss.fetch,
}


FAIL_THRESHOLD = 3        # 连续失败达到该次数后进入熔断
MAX_COOLDOWN_MIN = 240    # 熔断冷却上限（分钟）
_breaker: dict[str, dict] = {}


def _cooldown_minutes(fails: int) -> int:
    return min(30 * 2 ** (fails - FAIL_THRESHOLD), MAX_COOLDOWN_MIN)


def collect(cfg: dict) -> list:
    """逐个源抓取；单源失败只记日志，连续失败则熔断退避，不拖垮整轮。"""
    deals = []
    for name, fetch in SOURCES.items():
        source_cfg = cfg.get(name) or {}
        if not source_cfg.get("enabled", False):
            continue
        st = _breaker.setdefault(name, {"fails": 0, "first_fail": 0.0, "skip_until": 0.0, "last_error": ""})
        now = time.monotonic()
        if st["skip_until"] > now:
            left = int((st["skip_until"] - now) / 60) + 1
            print(f"[breaker] {name} 连续失败 {st['fails']} 次，冷却中（约 {left} 分钟），本轮跳过")
            continue
        # 上次成功后不足 interval_minutes 的本轮不抓（减少对风控严格的站点的请求次数）；失败不会刷新 last_ok，下轮照常重试
        min_gap = float(source_cfg.get("interval_minutes", 0)) * 60
        if min_gap and st.get("last_ok") and time.time() - st["last_ok"] < min_gap:
            print(f"[skip] {name} 距上次成功不足 {int(min_gap // 60)} 分钟，本轮跳过")
            continue
        try:
            got = fetch(source_cfg)
            if st["fails"]:
                print(f"[info] {name} 已恢复（此前连续失败 {st['fails']} 次）")
            st.update(fails=0, first_fail=0.0, skip_until=0.0, last_error="",
                      last_ok=time.time(), last_count=len(got))
            print(f"[info] {name}: 抓到 {len(got)} 条")
            deals.extend(got)
        except Exception as exc:  # noqa: BLE001 单个源异常隔离
            st["fails"] += 1
            st["last_error"] = repr(exc)
            st["first_fail"] = st["first_fail"] or now
            if st["fails"] >= FAIL_THRESHOLD:
                cd = _cooldown_minutes(st["fails"])
                st["skip_until"] = now + cd * 60
                print(f"[warn] {name} 连续失败 {st['fails']} 次，熔断 {cd} 分钟：{exc!r}")
            else:
                print(f"[warn] {name} 抓取失败（{st['fails']}/{FAIL_THRESHOLD}）：{exc!r}")
    return deals


def health() -> dict:
    """各源失败/熔断状态与最近一次成功情况，供每日汇总与本地面板使用。"""
    now = time.monotonic()
    return {
        name: {
            "fails": st["fails"],
            "last_error": st["last_error"],
            "down_seconds": int(now - st["first_fail"]) if st["first_fail"] else 0,
            "cooldown_seconds": max(0, int(st["skip_until"] - now)),
            "last_ok": st.get("last_ok", 0.0),
            "last_count": st.get("last_count", 0),
        }
        for name, st in _breaker.items()
    }


def unhealthy(hours: float = 24.0) -> list[dict]:
    """连续失败超过 hours 小时的源，用于每日汇总告警。"""
    now = time.monotonic()
    return [
        {"name": name, "fails": st["fails"], "last_error": st["last_error"],
         "down_hours": round((now - st["first_fail"]) / 3600, 1)}
        for name, st in _breaker.items()
        if st["first_fail"] and now - st["first_fail"] >= hours * 3600
    ]
