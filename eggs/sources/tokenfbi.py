import html
import re

from ..kinds import infer_kind
from ..models import Deal
from ..net import get_text

CARD_RE = re.compile(r'<article class="card[^"]*"([^>]*)>(.*?)</article>', re.S)
SLUG_RE = re.compile(r'href="/intel/([^/"]+)/"')
NAME_RE = re.compile(r'<h3 class="c-name">.*?<a[^>]*>(.*?)</a>', re.S)
QUOTA_RE = re.compile(r'<div class="c-quota">(.*?)</div>', re.S)
TAG_RE = re.compile(r'<span class="free-tag">(.*?)</span>', re.S)


def _text(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def fetch(cfg: dict) -> list[Deal]:
    """Token FBI 情报库：静态 HTML，卡片带 /intel/{slug}/，新 slug 即新条目。链接指向情报页，不走它的推广跳转。"""
    raw = get_text(cfg.get("url", "https://token-fbi.com/"), timeout=25)
    deals: list[Deal] = []
    for _attrs, body in CARD_RE.findall(raw):
        slug_m = SLUG_RE.search(body)
        name_m = NAME_RE.search(body)
        quota_m = QUOTA_RE.search(body)
        if not (slug_m and name_m and quota_m):
            continue
        slug = slug_m.group(1)
        name = _text(name_m.group(1))
        quota = _text(quota_m.group(1))
        if not quota:
            continue
        tag = _text(TAG_RE.search(body).group(1)) if TAG_RE.search(body) else ""
        deals.append(Deal(
            source="tokenfbi",
            platform="Token FBI",
            title=f"{name}｜{tag}" if tag else name,
            benefit=quota,
            condition="见情报详情页，多数免绑卡；以官方活动页为准",
            deadline="",
            url=f"https://token-fbi.com/intel/{slug}/",
            confidence="待核实",
            kind=infer_kind(f"{name} {tag}", quota),
            promo_key=f"tokenfbi:{slug}",
        ))
    return deals
