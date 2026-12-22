import re

from .net import get_text

_TAG_RE = re.compile(r"<[^>]+>")
_SPLIT_RE = re.compile(r"[\s｜|·,，。:：/()（）\[\]【】\"']+")


def _keywords(deal) -> list[str]:
    parts = _SPLIT_RE.split(f"{deal.title} {deal.benefit}")
    return [p for p in parts if len(p) >= 2][:8]


def check(deal, timeout: int = 10) -> str:
    """推送前抽查：链接是否可达（L1）、页面是否提到活动内容（L2）。
    返回要附加到可信度的说明，空串表示通过；任何失败都不抛出，不阻挡推送。"""
    try:
        body = get_text(deal.url, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 校验失败不影响推送
        print(f"[verify] {deal.platform}｜{deal.title[:30]} 链接不可达: {exc!r}")
        return "链接暂不可达"
    text = _TAG_RE.sub(" ", body)
    kws = _keywords(deal)
    if kws and not any(k in text for k in kws):
        print(f"[verify] {deal.platform}｜{deal.title[:30]} 页面未提及活动关键词（可能是动态页）")
        return "页面未见活动内容"
    return ""
