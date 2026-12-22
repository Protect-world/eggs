from ..models import Deal
from ..net import get_json


def fetch(cfg: dict) -> list[Deal]:
    """OpenRouter 免费模型池：直接读 /models 的定价，输入输出都为 0 即免费，靠新增 diff 抓新模型。"""
    payload = get_json("https://openrouter.ai/api/v1/models")
    models = payload.get("data", [])
    deals: list[Deal] = []
    for m in models:
        pricing = m.get("pricing") or {}
        try:
            is_free = float(pricing.get("prompt", 1)) == 0 and float(pricing.get("completion", 1)) == 0
        except (TypeError, ValueError):
            continue
        if not is_free:
            continue
        mid = m["id"]
        deals.append(Deal(
            source="openrouter",
            platform="OpenRouter",
            title=f"免费模型 {mid}",
            benefit=f"{m.get('name', mid)}：输入/输出均为 $0，:free 档 20 RPM / 50 RPD（累计充值满 $10 后 1000 RPD）",
            condition="注册即可调用，免绑卡",
            deadline="长期",
            url=f"https://openrouter.ai/{mid}",
            confidence="官方",
            kind="官方免费",  # OpenRouter 官方 :free 档
            promo_key=f"openrouter:{mid}",
        ))
    return deals
