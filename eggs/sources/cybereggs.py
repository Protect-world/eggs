import html
import re

from ..kinds import infer_kind, normalize_kind
from ..models import Deal
from ..net import get_text

# 赛博鸡蛋（cybereggs.net）渠道目录：每张卡片带 data-type / data-status 等结构化属性，新 slug 即新鸡蛋
ARTICLE_OPEN_RE = re.compile(r'<article([^>]*class="[^"]*\bstation-card\b[^"]*"[^>]*)>', re.S)
ATTR_RE = re.compile(r'(data-[\w-]+)="([^"]*)"')
# 卡片内各字段都带 data-astro-cid 属性，正则要允许 class 与 > 之间有其他属性
HREF_RE = re.compile(r'href="(?:https://cybereggs\.net)?/stations/([^"/?#]+)/"')
NAME_RE = re.compile(r"<h3[^>]*>\s*<a[^>]*>(.*?)</a>", re.S)
QUOTA_RAW_RE = re.compile(r'<span class="quota-raw"[^>]*>(.*?)</span>', re.S)
QUOTA_AMOUNT_RE = re.compile(r'<span class="quota-amount"[^>]*>(.*?)</span>', re.S)
CHIPS_RE = re.compile(r'<ul class="chips"[^>]*>(.*?)</ul>', re.S)
CHIP_RE = re.compile(r"<li[^>]*>(.*?)</li>", re.S)
REG_RE = re.compile(r'<span class="muted registration"[^>]*>(.*?)</span>', re.S)
TYPE_RE = re.compile(r'<span class="badge badge-type"[^>]*>(.*?)</span>', re.S)

CONFIDENCE = {"official": "官方", "promo": "社区实测", "relay": "待核实", "key": "待核实", "other": "待核实"}
# data-type -> 类型词汇
KIND = {"official": "官方免费", "promo": "活动福利", "relay": "中转站", "key": "共享 Key", "other": "其他渠道"}
DEFAULT_STATUSES = ("active",)


def _text(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def parse(raw: str, statuses=DEFAULT_STATUSES) -> list[Deal]:
    deals: list[Deal] = []
    for m in ARTICLE_OPEN_RE.finditer(raw):
        body = raw[m.end():raw.find("</article>", m.end())]
        attrs = dict(ATTR_RE.findall(m.group(1)))
        kind = attrs.get("data-type", "other")
        name = html.unescape(attrs.get("data-name", "")).strip() or _text(NAME_RE.search(body).group(1) if NAME_RE.search(body) else "")
        href = HREF_RE.search(body)
        if not href or not name:
            continue
        if attrs.get("data-status", "") not in statuses:
            continue

        type_text = _text(TYPE_RE.search(body).group(1)) if TYPE_RE.search(body) else ""
        quota_raw = _text(QUOTA_RAW_RE.search(body).group(1)) if QUOTA_RAW_RE.search(body) else ""
        amount = _text(QUOTA_AMOUNT_RE.search(body).group(1)) if QUOTA_AMOUNT_RE.search(body) else ""
        registration = _text(REG_RE.search(body).group(1)) if REG_RE.search(body) else ""
        chips_m = CHIPS_RE.search(body)
        models = [_text(c) for c in CHIP_RE.findall(chips_m.group(1))] if chips_m else []

        # 以目录自带的类型为准（徽章文字 > data-type 属性），都没有才从内容推断
        kind_label = normalize_kind(type_text) or KIND.get(kind, "") or infer_kind(name, quota_raw) or "其他渠道"
        benefit = quota_raw or (f"免费额度 {amount}" if amount else "免费额度见活动页")
        condition = "；".join(p for p in (registration, f"模型：{'、'.join(models[:6])}" if models else "") if p) or "以活动页为准"
        deals.append(Deal(
            source="cybereggs",
            platform="赛博鸡蛋",
            title=name,
            benefit=benefit,
            condition=condition,
            deadline="",
            url=f"https://cybereggs.net/stations/{href.group(1)}/",
            confidence=CONFIDENCE.get(kind, "待核实"),
            kind=kind_label,
            promo_key=f"cybereggs:{href.group(1)}",
        ))
    return deals


def fetch(cfg: dict) -> list[Deal]:
    """赛博鸡蛋渠道目录：静态 HTML，卡片自带类型/状态属性。中转站 / 共享 Key 也收，但类型标注清楚。"""
    raw = get_text(cfg.get("url", "https://cybereggs.net/stations/"), timeout=25)
    statuses = tuple(cfg.get("statuses") or DEFAULT_STATUSES)
    return parse(raw, statuses)
