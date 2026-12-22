"""通用 RSS 2.0 / Atom / RSS 1.0 订阅适配器：config 里配 feeds 列表，每条新 item 即一条鸡蛋。

适合接 GitHub 仓库的 commits/releases Atom、官方博客、公告板等任何公开 feed。
"""
import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from ..kinds import infer_kind, normalize_kind
from ..models import Deal
from ..net import get_text

_WS = re.compile(r"\s+")
_TAG = re.compile(r"<[^>]+>")


def _clean(s: str, limit: int = 200) -> str:
    s = _WS.sub(" ", _TAG.sub(" ", s or "")).strip()
    s = html.unescape(s)
    return s if len(s) <= limit else s[:limit] + "…"


def _strip_ns(root):
    # Atom / RSS 1.0 带命名空间，统一去掉后按本地标签名取字段
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.rsplit("}", 1)[1]


def _when(item) -> datetime | None:
    """RSS 用 RFC 822 的 pubDate，Atom 用 ISO 的 published/updated。"""
    for tag in ("pubDate", "published", "updated", "date"):
        v = item.findtext(tag)
        if not v:
            continue
        v = v.strip()
        for parse in (parsedate_to_datetime, datetime.fromisoformat):
            try:
                return parse(v.replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
    return None


def _link(item) -> str:
    if item.tag == "entry":  # Atom：取 alternate 链接
        for l in item.findall("link"):
            if l.get("rel", "alternate") == "alternate" and l.get("href"):
                return l.get("href")
        return ""
    el = item.find("link")
    if el is None:
        return ""
    return (el.text or "").strip() or el.get("url", "")


def _items(root) -> list:
    tag = root.tag.lower()
    if tag == "rss":
        channel = root.find("channel")
        return channel.findall("item") if channel is not None else []
    if tag == "feed":
        return root.findall("entry")
    if tag == "rdf":
        return root.findall("item")
    return list(root.iter("item")) + list(root.iter("entry"))


def parse_feed(raw: str, name: str, now: datetime, hours: int, feed_kind: str = "") -> list[Deal]:
    root = ET.fromstring(raw)
    _strip_ns(root)
    deals: list[Deal] = []
    for item in _items(root):
        title = _clean(item.findtext("title") or "", 120)
        link = _link(item)
        if not title or not link:
            continue
        when = _when(item)
        if when and now - when > timedelta(hours=hours):
            continue
        summary = _clean(item.findtext("description") or item.findtext("summary") or item.findtext("content") or "")
        guid = item.findtext("guid") or item.findtext("id") or link
        deals.append(Deal(
            source="rss",
            platform=name,
            title=title,
            benefit=summary or "订阅源有更新，内容见原文",
            condition="来自 RSS 订阅源，领取方式与真实性以原文为准",
            deadline="",
            url=link,
            confidence="待核实",
            kind=feed_kind or infer_kind(title, summary),
            promo_key=f"rss:{name}:{guid}",
        ))
    return deals


def fetch(cfg: dict) -> list[Deal]:
    """逐个 feed 抓取；单个 feed 失败只记日志，全部失败才向上抛（交给熔断器计数）。"""
    feeds = cfg.get("feeds") or []
    if not feeds:
        return []
    hours = int(cfg.get("hours", 72))
    now = datetime.now(timezone.utc)
    deals: list[Deal] = []
    errors: list[str] = []
    for feed in feeds:
        name = (feed.get("name") or feed.get("url", "feed")).strip()
        try:
            raw = get_text(feed["url"], timeout=25)
            got = parse_feed(raw, name, now, hours, normalize_kind(feed.get("kind", "")))
            print(f"[info] rss:{name}: 抓到 {len(got)} 条")
            deals.extend(got)
        except Exception as exc:  # noqa: BLE001 单个 feed 异常隔离
            errors.append(f"{name}: {exc!r}")
            print(f"[warn] rss:{name} 抓取失败：{exc!r}")
    if errors and len(errors) == len(feeds):
        raise RuntimeError("; ".join(errors))
    return deals
