from datetime import datetime, timedelta, timezone

from ..kinds import infer_kind
from ..models import Deal
from ..net import get_json

# 标题里出现这些词才算"AI 额度"类帖子；"羊毛"不算强信号，单独出现时还要带 AI 相关词
INCLUDE_WORDS = ("token", "tokens", "api", "额度", "积分", "credits", "credit", "兑换码", "限免", "模型", "glm", "deepseek", "kimi", "qwen", "claude", "gpt", "gemini", "grok", "codex", "cursor")
AI_HINTS = INCLUDE_WORDS + ("ai",)
# 明显是生活类羊毛或广告的排除
NOISE_WORDS = ("机场", "奶茶", "霸王茶姬", "咖啡", "红包", "立减金", "话费", "会员", "游戏", "epic", "外卖", "接码", "esim", "网盘", "联通", "移动", "电信", "京东", "支付", "反代", "测一下")
# 失效、吐槽类帖子不算可领取的鸡蛋
NEGATIVE_WORDS = ("不能", "无法", "失效", "已无", "已结束", "跑路", "暂停", "关闭", "维护了")
# 中转站/付费推广帖一律不要
BLOCK_TAGS = ("高级推广", "中转站", "api中转")
# 实测 linux.do 的 Cloudflare 几乎总对 Chrome 指纹下发验证页，Safari 指纹放行；按顺序尝试，成功过的指纹会被 net 记住
IMPERSONATES = ("safari18_0", "safari17_0", "chrome")
# Cloudflare 按"指纹 + 请求头"整体打分：Safari 指纹配只带 Accept 的裸请求头照样被挑战（实测 4/4），
# 带上浏览器访问该 JSON 时会有的请求头才放行（实测 4/4）
HEADERS = {
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://linux.do/c/welfare/36",
    "X-Requested-With": "XMLHttpRequest",
}


def fetch(cfg: dict) -> list[Deal]:
    """LINUX DO 福利羊毛板块：Discourse 有 JSON 接口，按标题关键词与标签过滤。"""
    url = cfg.get("url", "https://linux.do/c/welfare/36/l/latest.json")
    payload = get_json(url, headers=HEADERS, timeout=15, impersonates=IMPERSONATES)
    topics = payload.get("topic_list", {}).get("topics", [])

    now = datetime.now(timezone.utc)
    deals: list[Deal] = []
    for t in topics:
        title = (t.get("title") or "").strip()
        low = title.lower()
        if not title:
            continue
        tags = {tag.get("name", "") for tag in (t.get("tags") or [])}
        if tags & set(BLOCK_TAGS):
            continue
        if any(w in low for w in NOISE_WORDS):
            continue
        if any(w in low for w in NEGATIVE_WORDS):
            continue
        if not any(w in low for w in INCLUDE_WORDS):
            # 只带“羊毛”没有 AI 线索的（流量卡、生活优惠等）不要
            if "羊毛" not in low or not any(w in low for w in AI_HINTS):
                continue
        # 只看近 48 小时有动静的帖子，老帖被顶上来不算新
        last = t.get("last_posted_at") or t.get("created_at") or ""
        try:
            last_dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
        except ValueError:
            continue
        if now - last_dt > timedelta(hours=48):
            continue

        deals.append(Deal(
            source="linuxdo",
            platform="LINUX DO 福利羊毛",
            title=title,
            benefit="社区帖分享的免费额度/兑换码，具体额度与步骤见原帖首楼",
            condition="按原帖说明领取，通常需注册对应平台；不提供账号密码、不共享 Key",
            deadline="",
            url=f"https://linux.do/t/topic/{t['id']}",
            confidence="社区实测",
            kind=infer_kind(title),
            promo_key=f"linuxdo:{t['id']}",
        ))
    return deals
