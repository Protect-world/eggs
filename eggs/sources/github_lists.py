"""GitHub 免费额度清单汇总：读各清单 README 的 Markdown 表格，按平台去重合并，只保留带免费信号的行。

提炼策略：表头按关键词识别"平台 / 类型 / 权益 / 证据 / 截止 / 链接"列；没有免费信号或像付费折扣的行丢弃；
同一平台在多份清单里出现时合并成一条，来源清单都记在领取条件里；每份清单最多收 max_rows 行。
"""
import html
import re
from datetime import date

from ..kinds import infer_kind, normalize_kind
from ..models import Deal
from ..net import get_text
from ..rules import BLOCK_WORDS, FREE_WORDS

LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
URL_RE = re.compile(r"https?://[^\s<>()\"'`]+")
DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")
PROVIDER_KEYS = ("平台", "供应商", "provider", "name", "项目", "platform", "服务商")
KIND_KEYS = ("类型", "type")
BENEFIT_KEYS = ("权益", "免费额度", "free quota", "offer", "额度", "说明", "benefit", "models", "亮点")
EVIDENCE_KEYS = ("证据级别", "verified", "核验", "status", "状态")
DEADLINE_KEYS = ("deadline", "截止")
LINK_KEYS = ("地址", "links", "链接", "url", "仓库", "网站")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _md_text(cell: str) -> str:
    """去掉 Markdown 语法只留文字：链接留锚文本，去掉加粗/斜体/代码标记。"""
    cell = LINK_RE.sub(r"\1", cell)
    cell = re.sub(r"`([^`]*)`", r"\1", cell)
    cell = re.sub(r"[*_]{1,3}", "", cell)
    return html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()


def _first_url(cell: str) -> str:
    m = LINK_RE.search(cell)
    url = m.group(2) if m else (URL_RE.search(cell).group(0).rstrip(".,;") if URL_RE.search(cell) else "")
    return url if url.startswith("http") else ""


DOMAIN_RE = re.compile(r"\b((?:[\w-]+\.)+(?:com|cn|ai|io|net|org|dev|app|co|top|xyz))\b")


def _domain_url(cell: str) -> str:
    """地址列只写了域名（没写 https://）时补成链接。"""
    m = DOMAIN_RE.search(cell)
    return f"https://{m.group(1)}" if m else ""


def _repo_url(raw_url: str) -> str:
    """地址列什么链接都没有时，退回到清单所在的 GitHub 仓库页（比 raw 地址好点）。"""
    m = re.search(r"githubusercontent\.com/([^/]+)/([^/]+)/(?:main|master)/", raw_url)
    return f"https://github.com/{m.group(1)}/{m.group(2)}" if m else ""


MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
CN_DL_RE = re.compile(r"(?:截止|结束|到期)[^。；;]{0,8}?(20\d{2})-(\d{1,2})-(\d{1,2})|(20\d{2})-(\d{1,2})-(\d{1,2})[^。；;]{0,12}?(?:截止|结束|到期)")
EN_DL_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})\b", re.I)


def _deadline_in(text: str) -> str:
    """从权益说明文字里抠截止日（"2026-11-30 结束"、"截止 2026-11-30"、"Nov 10, 2026"），抠不到返回空。"""
    m = CN_DL_RE.search(text)
    if m:
        y, mo, d = m.group(1, 2, 3) if m.group(1) else m.group(4, 5, 6)
    else:
        m = EN_DL_RE.search(text)
        if not m:
            return ""
        y, mo, d = m.group(3), MONTHS[m.group(1).lower()], m.group(2)
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def _pick(header: list[str], keys: tuple) -> int | None:
    for k in keys:  # 按优先级找列
        for i, h in enumerate(header):
            if k in h:
                return i
    return None


def _slug(provider: str) -> str:
    return re.sub(r"[\s\-_·.（）()【】\[\]]+", "", provider).lower()


def _confidence(evidence: str) -> str:
    """清单自带的证据级别 -> 可信度：官方文档 > 社区核验 > 待核实。"""
    low = (evidence or "").strip().lower()
    if not low or low in ("-", "无", "待核实", "unverified", "❓", "未核验"):
        return "待核实"
    return "官方" if "官方" in low else "社区实测"


COLS = (("provider", PROVIDER_KEYS), ("kind", KIND_KEYS), ("benefit", BENEFIT_KEYS),
        ("evidence", EVIDENCE_KEYS), ("status", ("status", "状态")), ("deadline", DEADLINE_KEYS), ("link", LINK_KEYS))
HEADER_WORDS = ("平台", "provider", "name", "项目", "platform", "服务商")
# 清单里标明已结束 / 没有普遍免费额度的行不要
DEAD_WORDS = ("ended", "expired", "inactive", "discontinued", "已失效", "已结束", "已过期", "no longer",
              "无普适免费额度", "coming soon")
# 行数超上限时优先保留的顺序：官方免费 > 活动福利 > 会员附赠 > 未标注 > 其他渠道 > 中转站 > 共享 Key
KIND_PRIORITY = {k: i for i, k in enumerate(("官方免费", "活动福利", "会员附赠", "未标注", "其他渠道", "中转站", "共享 Key"))}
SEP_RE = re.compile(r"^\|?\s*:?-{2,}")


def _tables(md: str):
    """把 README 里每一张 Markdown 表切出来：连续的 | 行为一张表，表头 + |---| 分隔线 + 数据行。"""
    block: list[str] = []
    for line in [*md.splitlines(), ""]:
        if line.strip().startswith("|"):
            block.append(line)
        elif block:
            yield block
            block = []


def parse_table(md: str, list_name: str, list_url: str, default_kind: str = "", max_rows: int = 40) -> list[Deal]:
    deals: list[Deal] = []
    for block in _tables(md):
        if len(block) < 3 or not SEP_RE.match(block[1].strip()):
            continue
        header = [_md_text(c).lower() for c in _cells(block[0])]
        col = {name: _pick(header, keys) for name, keys in COLS}
        if col["provider"] is None:
            continue  # 没有平台列的表（例如目录、统计表）直接跳过
        for line in block[2:]:
            cells = _cells(line)
            if len(cells) <= col["provider"]:
                continue
            provider = _md_text(cells[col["provider"]])
            row_text = " ".join(_md_text(c) for c in cells)
            low = row_text.lower()
            # 提炼：必须有免费信号，且不像付费折扣；表头样的行也丢掉
            if not provider or provider.lower() in HEADER_WORDS:
                continue
            if not any(w in low for w in FREE_WORDS) or any(w in low for w in BLOCK_WORDS):
                continue

            def text(key: str) -> str:
                i = col[key]
                return _md_text(cells[i]) if i is not None and i < len(cells) else ""

            raw_type, status = text("kind"), text("status")
            if any(w in f"{raw_type} {status}".lower() for w in DEAD_WORDS):
                continue
            benefit = text("benefit") or max((_md_text(c) for c in cells if _md_text(c)), key=len, default="")
            evidence, deadline_text = text("evidence"), text("deadline")
            deadline_m = DATE_RE.search(deadline_text)
            deadline_iso = deadline_m.group(0) if deadline_m else _deadline_in(benefit)  # 截止列没写就从文字里抠
            if deadline_iso and deadline_iso < date.today().isoformat():
                continue  # 已经过了截止日
            link_cell = cells[col["link"]] if col["link"] is not None and col["link"] < len(cells) else line
            url = _first_url(link_cell) or _domain_url(link_cell) or _repo_url(list_url) or list_url
            kind = normalize_kind(raw_type) or normalize_kind(default_kind) or infer_kind(raw_type, provider, benefit)
            note = {"✅": "已核验", "✔": "已核验", "yes": "已核验", "verified": "已核验"}.get(evidence.strip().lower(), evidence)
            if DATE_RE.fullmatch(evidence):
                note = f"核验 {evidence}"
            condition = f"来源清单：{list_name}" + (f"；{note}" if note else "")
            deals.append(Deal(
                source="github_lists",
                platform=provider,
                title=f"{provider} 免费额度" + (f"（{raw_type}）" if raw_type and not normalize_kind(raw_type) else ""),
                benefit=benefit or "免费额度说明见清单",
                condition=condition,
                deadline=deadline_iso,
                url=url,
                confidence=_confidence(evidence),
                kind=kind,
                promo_key=f"github_lists:{_slug(provider)}",
            ))
    # 数据多时提炼：按类型优先级稳定排序后截断，保证官方免费/活动福利先留下
    deals.sort(key=lambda d: KIND_PRIORITY.get(d.kind, 3))
    return deals[:max_rows]


def _readme(url: str) -> str:
    """raw.githubusercontent 的 main/master 分支名不确定，一边 404 就换另一边。"""
    try:
        return get_text(url, timeout=25)
    except RuntimeError:
        alt = url.replace("/main/", "/master/") if "/main/" in url else url.replace("/master/", "/main/")
        if alt == url:
            raise
        return get_text(alt, timeout=25)


def fetch(cfg: dict) -> list[Deal]:
    lists = cfg.get("lists") or []
    if not lists:
        return []
    max_rows = int(cfg.get("max_rows", 40))
    merged: dict[str, Deal] = {}
    errors: list[str] = []
    for item in lists:
        name = (item.get("name") or item.get("url", "list")).strip()
        try:
            got = parse_table(_readme(item["url"]), name, item["url"], item.get("kind", ""), max_rows)
            print(f"[info] github_lists:{name}: 提炼出 {len(got)} 条")
        except Exception as exc:  # noqa: BLE001 单份清单异常隔离
            errors.append(f"{name}: {exc!r}")
            print(f"[warn] github_lists:{name} 抓取失败：{exc!r}")
            continue
        for d in got:
            old = merged.get(d.promo_key)
            if old is None:
                merged[d.promo_key] = d
                continue
            # 同一平台多份清单都有：合并来源，类型/链接空缺互补
            if name not in old.condition:
                old.condition += f"、{name}"
            if old.kind == "未标注" and d.kind != "未标注":
                old.kind = d.kind
            if old.confidence == "待核实" and d.confidence != "待核实":
                old.url, old.confidence = d.url, d.confidence
    if errors and len(errors) == len(lists):
        raise RuntimeError("; ".join(errors))
    return list(merged.values())
