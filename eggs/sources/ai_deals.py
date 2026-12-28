"""AI 优惠聚合器（ai-deals-aggregator）：GitHub Pages 上的每日更新优惠目录。

feed.json 是"变更事件"流（首次收录 / 不再收录），不是全量目录：
- 只取近 active_days 天内的"首次收录"事件，每轮全部返回，保证库里条目的 last_seen 持续刷新；
- 事件本身只有标题和详情页链接，福利详情、领取条件与官方链接在详情页的 JSON-LD 里，
  仅对库里还没有的新条目抓详情页（每天通常只有几条）。
"""
import json
import re
from datetime import datetime, timedelta, timezone

from ..kinds import infer_kind
from ..models import Deal
from ..net import get_text

FEED_URL = "https://buguoshixc.github.io/ai-deals-aggregator/feed.json"
DEAL_ID_RE = re.compile(r"/deal/([a-f0-9]{12})/")
TITLE_RE = re.compile(r"^(?P<platform>[^:：]{2,40}?)\s*[:：]\s*(?P<title>.+?)\s*(?:\((?:free|免费)\))?\s*$")
CST = timezone(timedelta(hours=8))


def _parse_detail(html: str) -> tuple[str, str, str]:
    """从详情页 JSON-LD 提取 (benefit, condition, url)；解析失败返回空由调用方兜底。"""
    for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        try:
            data = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        desc = data.get("description") or ""
        if not desc:
            continue
        # description 形如：平台｜标题：福利详情；限流…；官方未标注免费截止日期
        benefit = desc.split("：", 1)[1] if "：" in desc else desc
        condition = ""
        for part in benefit.split("；"):
            if "注册" in part or "实名" in part or "邀请" in part or "需" in part:
                condition = part
                break
        # 官方链接优先取 sameAs / mentions，其次取正文里第一个非本站外链
        url = ""
        for key in ("sameAs", "mainEntityOfPage"):
            v = data.get(key)
            if isinstance(v, str) and v.startswith("http") and "buguoshixc" not in v:
                url = v
            elif isinstance(v, dict) and str(v.get("@id", "")).startswith("http") and "buguoshixc" not in str(v):
                url = str(v["@id"])
        if not url:
            for href in re.findall(r'href="(https?://[^"]+)"', html):
                if "buguoshixc" not in href and "github.com/buguoshixc" not in href:
                    url = href
                    break
        return benefit[:200], condition[:100], url
    return "", "", ""


def fetch(cfg: dict) -> list[Deal]:
    active_days = int(cfg.get("active_days", 30))
    feed = json.loads(get_text(FEED_URL, timeout=20))
    cutoff = datetime.now(CST) - timedelta(days=active_days)
    deals = []
    for item in feed.get("items", []):
        if (item.get("summary") or item.get("content_text") or "").strip() != "首次收录":
            continue
        m = DEAL_ID_RE.search(item.get("url", ""))
        if not m:
            continue
        try:
            pub = datetime.fromisoformat(item.get("date_published") or item.get("date_modified"))
        except ValueError:
            pub = None
        if pub is None or pub < cutoff:
            continue
        t = TITLE_RE.match(item.get("title", ""))
        platform = t.group("platform").strip() if t else item.get("title", "")[:40]
        title = t.group("title").strip() if t else item.get("title", "")
        key = f"ai_deals:{m.group(1)}"
        benefit, condition, url = "", "", ""
        if cfg.get("detail", True):
            try:
                benefit, condition, url = _parse_detail(get_text(item["url"], timeout=20))
            except Exception:  # noqa: BLE001 详情页失败不拖垮整源，用事件信息兜底
                pass
        deals.append(Deal(
            source="ai_deals", platform=platform, title=title,
            benefit=benefit or f"聚合器收录的免费/优惠条目（{title}）",
            condition=condition or f"来源：AI 优惠聚合器 {pub:%Y-%m-%d} 首次收录",
            deadline="", url=url or item["url"], confidence="待核实",
            kind=infer_kind(platform, title, benefit), promo_key=key,
        ))
    return deals
