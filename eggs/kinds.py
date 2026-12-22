"""鸡蛋类型词汇：所有来源统一用这套标签，推送、面板、筛选都按它展示。"""
KINDS = ("官方免费", "活动福利", "会员附赠", "中转站", "共享 Key", "其他渠道", "未标注")

_RULES = (
    (("key 放送", "key放送", "共享 key", "共享key", "shared key", "key drop", "key giveaway"), "共享 Key"),
    (("中转", "公益站", "relay", "newapi", "new-api", "镜像站", "聚合", "aggregator"), "中转站"),
    (("会员附赠", "会员赠", "订阅附赠", "订阅", "subscription", "subscribers", "paid plan", "requires a paid", "pro plan"), "会员附赠"),
    (("活动", "限时", "促销", "promo", "trial", "试用", "试跑", "福利", "赠送", "新用户", "新户", "专享", "注册送", "注册即送",
      "登录送", "登录赠", "首开", "公测", "限量", "代金券", "优惠券", "coupon", "new account", "new user", "sign up", "signup",
      "free trial", "one-time", "promotion", "limited-time", "limited time", "startup"), "活动福利"),
    (("官方免费", "免费额度", "免费档", "免费层", "免费资源", "免费模型", "免费 tier", "free tier", "official", "官方",
      "永久免费", "每天", "每日", "every account", "at no charge", "no charge", "for free", "无额度限制", "unlimited", "免费", "free"),
     "官方免费"),
    (("其他渠道",), "其他渠道"),
)


def normalize_kind(label: str) -> str:
    """把来源自带的类型文字归一到词汇表；认不出返回空串。"""
    low = (label or "").strip().lower()
    if not low:
        return ""
    if label.strip() in KINDS:
        return label.strip()
    for words, kind in _RULES:
        if any(w in low for w in words):
            return kind
    return ""


def infer_kind(*texts: str) -> str:
    """从标题/内容文字里推断类型；都没有命中则用列表自带的类型兜底，最后是"未标注"。"""
    joined = " ".join(t for t in texts if t).lower()
    for words, kind in _RULES:
        if any(w in joined for w in words):
            return kind
    return "未标注"


def display_kind(kind: str | None) -> str:
    return kind or "未标注"
