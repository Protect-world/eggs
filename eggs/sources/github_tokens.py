import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from ..kinds import infer_kind
from ..models import Deal
from ..net import get_text

NS = {"a": "http://www.w3.org/2005/Atom"}


def fetch(cfg: dict) -> list[Deal]:
    """读台账仓库的提交 Atom 源（不走 API，免限流），把每日 daily update 拆成一条'变化'鸡蛋。"""
    repo = cfg.get("repo", "289847729/free-ai-tokens")
    branch = cfg.get("branch", "main")
    raw = get_text(f"https://github.com/{repo}/commits/{branch}.atom", timeout=25)
    root = ET.fromstring(raw)

    now = datetime.now(timezone.utc)
    deals: list[Deal] = []
    for entry in root.findall("a:entry", NS):
        # 提交说明在 content 里是完整的，title 会被截断
        content = entry.findtext("a:content", default="", namespaces=NS) or ""
        msg = html.unescape(re.sub("<[^>]+>", "", content)).strip()
        if "daily update" not in msg.lower():
            continue
        updated = entry.findtext("a:updated", default="", namespaces=NS)
        try:
            created = datetime.fromisoformat(updated.replace("Z", "+00:00"))
        except ValueError:
            continue
        if now - created > timedelta(hours=30):
            continue

        link = entry.find("a:link", NS).get("href")
        day = created.astimezone(timezone.utc).strftime("%Y-%m-%d")
        # 例如 "docs: daily update 2026-12-21 (shrunk: Openference, xKiro; Groq limits cut)"
        detail = msg.split(")", 1)[0].split("(", 1)[-1] if "(" in msg else msg
        deals.append(Deal(
            source="github_tokens",
            platform="GitHub free-ai-tokens 台账",
            title=f"免费池日报更新 {day}",
            benefit=f"今日变化：{detail}",
            condition="台账变更，逐条领取条件见仓库 README",
            deadline="",
            url=link,
            confidence="社区实测",
            kind=infer_kind(msg),
            promo_key=f"github_tokens:{day}",
        ))
    return deals
