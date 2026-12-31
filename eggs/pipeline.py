import threading
from datetime import date, datetime, timedelta, timezone

from . import net, notify, sources, verify
from .config import BJ
from .models import Deal
from .rules import check_egg
from .sources import collect
from .store import Store

# 巡检串行化：常驻循环与本地面板的手动触发不能同时跑，否则会重复推送
CYCLE_LOCK = threading.RLock()

# 命中这些词视为限量/秒杀类，立即推送
URGENT_WORDS = ("限量", "名额", "先到先得", "手慢无", "倒计时")


def is_urgent(deal, today: date, urgent_days: int) -> bool:
    """临期（截止日在 urgent_days 天内）或限量类算紧急，立即推；其余进待推队列等日报。"""
    text = f"{deal.title} {deal.benefit} {deal.condition}"
    if any(w in text for w in URGENT_WORDS):
        return True
    if deal.deadline and deal.deadline != "长期":
        try:
            return (date.fromisoformat(deal.deadline) - today).days <= urgent_days
        except ValueError:
            pass
    return False


def run_cycle(cfg: dict, store: Store, force_notify: bool = False) -> int:
    """一轮完整巡检：抓取 -> 筛选 -> 判新/变更 -> 推送 -> 记账。"""
    with CYCLE_LOCK:
        return _run_cycle(cfg, store, force_notify)


def _run_cycle(cfg: dict, store: Store, force_notify: bool = False) -> int:
    cfg = notify.apply_email_cfg(cfg, store)
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat(timespec="seconds")
    store.meta_set("last_run_at", now_iso)
    note = net.proxy_note()
    if note:
        print(f"[net] {note}")
    src_cfg = cfg.get("sources") or {}
    # 面板上手动关闭的巡检源（持久化在库的 meta 里，重启不丢）
    off = {n for n in (store.meta_get("sources_off") or "").split(",") if n}
    if off:
        src_cfg = {k: ({**v, "enabled": False} if k in off else v) for k, v in src_cfg.items()}
        print(f"[off] 面板已关闭巡检：{'、'.join(sorted(off))}")
    deals = collect(src_cfg)
    # 某个源第一次跑时只建基线不推送，避免把存量几十条全当新发现
    seed_sources = {d.source for d in deals if store.count_source(d.source) == 0}

    pending_new, pending_change = [], []
    for deal in deals:
        ok, reason = check_egg(deal)
        if not ok:
            print(f"[skip] {deal.platform}｜{deal.title[:40]} -> {reason}")
            continue
        existing = store.get(deal.promo_key)
        if existing is not None and existing["state"] == "dismissed":
            continue  # 用户已手动标记已领/忽略，不再提醒也不更新
        if existing is None:
            seed = not force_notify and deal.source in seed_sources
            store.save(deal, state="active", now_iso=now_iso, notified_at=now_iso if seed else None)
            if seed:
                print(f"[seed] {deal.promo_key} 首次入库，仅建基线")
            else:
                pending_new.append(deal)
            continue

        changed = (
            existing["deadline"] != deal.deadline
            or existing["benefit"] != deal.benefit
            or existing["url"] != deal.url
        )
        store.save(deal, state="active", now_iso=now_iso)
        if existing["notified_at"] is None:
            # 上轮没推出去（没配通道或超出当日额度）的，继续排队
            pending_new.append(deal)
        elif changed:
            pending_change.append(deal)

    # 补推积压：库里生效中但从未推成功的条目（本轮抓到的已在上面排队，别重复）
    seen_keys = {d.promo_key for d in deals}
    for r in store.list_unpushed():
        if r["promo_key"] in seen_keys:
            continue
        pending_new.append(Deal(source=r["source"], platform=r["platform"], title=r["title"], benefit=r["benefit"],
                                condition=r["condition"], deadline=r["deadline"], url=r["url"],
                                confidence=r["confidence"], kind=r.get("kind", ""), promo_key=r["promo_key"]))

    cleanup = cfg.get("cleanup") or {}
    stale_days = int(cleanup.get("stale_days", 3))
    keep_days = int(cleanup.get("keep_days", 5))
    today = now.astimezone(BJ).date()
    expired = store.expire_stale((now - timedelta(days=stale_days)).isoformat(timespec="seconds"), today.isoformat())
    if expired:
        print(f"[expire] {expired} 条超过 {stale_days} 天未再出现或已过截止日，标记为失效")
    if keep_days > 0:
        purged = store.purge(
            (now - timedelta(days=keep_days)).isoformat(timespec="seconds"),
            (today - timedelta(days=keep_days)).isoformat(),
        )
        if purged:
            print(f"[purge] {purged} 条超过 {keep_days} 天未再被抓到或已过截止日，已从库中删除")

    pending = pending_new + pending_change
    if not pending:
        print("[ok] 本轮无新增鸡蛋")
        return 0

    # 分级推送：紧急（临期/限量）立即推，非紧急留在待推队列，等每日日报统一发
    urgent_days = int((cfg.get("push") or {}).get("urgent_days", 3))
    today_bj = now.astimezone(BJ).date()
    changed_keys = {d.promo_key for d in pending_change}
    urgent = [d for d in pending if is_urgent(d, today_bj, urgent_days)]
    normal = [d for d in pending if d.promo_key not in {x.promo_key for x in urgent}]
    if normal:
        # 非紧急的新增本来就在待推队列；变更需清掉已推标记重新入队
        store.requeue([d.promo_key for d in normal if d.promo_key in changed_keys])
        print(f"[queue] {len(normal)} 条非紧急，等每日日报统一推送")

    # 每天的推送上限，按北京时间自然日算
    bj_today = now.astimezone(BJ).replace(hour=0, minute=0, second=0, microsecond=0)
    day_start = bj_today.astimezone(timezone.utc).isoformat(timespec="seconds")
    day_end = (bj_today + timedelta(days=1)).astimezone(timezone.utc).isoformat(timespec="seconds")
    quota = int((cfg.get("push") or {}).get("max_per_day", 15))
    room = max(0, quota - store.pushed_between(day_start, day_end))
    urgent.sort(key=lambda d: (d.deadline in ("", "长期"), d.deadline))
    to_push = urgent[:room]
    if len(urgent) > len(to_push):
        print(f"[warn] 今日推送额度只剩 {len(to_push)} 条，其余 {len(urgent) - len(to_push)} 条紧急条目留在库里不推")

    if not to_push:
        return 0
    kind = f"新增 {len(pending_new)} · 变更 {len(pending_change)}"
    if (cfg.get("verify") or {}).get("enabled", True):
        skip_verify = {str(s) for s in (cfg.get("verify") or {}).get("skip_sources") or []}
        for d in to_push:
            if d.source in skip_verify:  # 本机访问不了该源站点时，抽查只会误标"链接不可达"
                continue
            note = verify.check(d)
            if note:
                d.confidence = f"{d.confidence}·{note}"
                store.set_confidence(d.promo_key, d.confidence)
    if notify.push_all(cfg, to_push, kind, now.astimezone(BJ)):
        store.mark_pushed([d.promo_key for d in to_push], now_iso)
        print(f"[done] 已推送 {len(to_push)} 条")
        return len(to_push)
    return 0


def send_digest(cfg: dict, store: Store) -> bool:
    """每日日报：推送待推队列（非紧急的新增/变更）+ 连续失败超 24h 的信源告警。返回 True 表示当天汇总已处理完（含无内容）。"""
    cfg = notify.apply_email_cfg(cfg, store)
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat(timespec="seconds")
    rows = store.list_unpushed()
    alerts = [
        f"{u['name']} 已连续失败 {u['down_hours']} 小时（{u['fails']} 次）：{u['last_error']}"
        for u in sources.unhealthy(24)
    ]
    items = [Deal(source=r["source"], platform=r["platform"], title=r["title"], benefit=r["benefit"],
                  condition=r["condition"], deadline=r["deadline"], url=r["url"],
                  confidence=r["confidence"], kind=r.get("kind", ""), promo_key=r["promo_key"]) for r in rows]
    if items:
        # 日报同样受每日额度约束，先按截止日从近到远排
        bj_today = now.astimezone(BJ).replace(hour=0, minute=0, second=0, microsecond=0)
        day_start = bj_today.astimezone(timezone.utc).isoformat(timespec="seconds")
        day_end = (bj_today + timedelta(days=1)).astimezone(timezone.utc).isoformat(timespec="seconds")
        quota = int((cfg.get("push") or {}).get("max_per_day", 15))
        room = max(0, quota - store.pushed_between(day_start, day_end))
        items.sort(key=lambda d: (d.deadline in ("", "长期"), d.deadline))
        items = items[:room]
    if not items and not alerts:
        print("[digest] 无待推内容，跳过日报")
        return True
    if not notify.push_all(cfg, items, "今日羊毛日报", now.astimezone(BJ), alerts=alerts):
        return False
    if items:
        store.mark_pushed([d.promo_key for d in items], now_iso)
        print(f"[digest] 日报已推送 {len(items)} 条")
    return True
