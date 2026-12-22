from datetime import date

# 付费折扣、返现类一律不算鸡蛋（"首购"不作为排除词：很多免费帖里会顺带提到首购价）
BLOCK_WORDS = ("折扣", "五折", "折后", "返现", "优惠码", "拼团", "限时折扣")
# 至少命中一个，才说明是"免费/赠送"（含 $0 / free，兼容英文信息源）
FREE_WORDS = ("免费", "送", "领", "赠", "白嫖", "兑换码", "限免", "新用户", "注册", "积分", "0 元", "0元", "$0", "free",
              "试用", "新客", "礼包", "体验金", "trial")


def check_egg(deal) -> tuple[bool, str]:
    """筛选标准落地：有链接、非付费折扣、明确免费/赠送、未过期。"""
    if not deal.url:
        return False, "无来源链接"
    text = f"{deal.title} {deal.benefit}"
    if any(w in text for w in BLOCK_WORDS):
        return False, "疑似付费折扣"
    if not any(w in text.lower() for w in FREE_WORDS):
        return False, "未体现免费/赠送"
    if deal.deadline and deal.deadline != "长期":
        try:
            if date.fromisoformat(deal.deadline) < date.today():
                return False, f"已过期 {deal.deadline}"
        except ValueError:
            return False, f"截止日格式异常 {deal.deadline}"
    return True, ""
