import hashlib
from dataclasses import dataclass


@dataclass
class Deal:
    source: str          # 来源模块名，如 github_tokens / linuxdo / openrouter
    platform: str        # 展示用平台名
    title: str
    benefit: str         # 鸡蛋内容：送什么
    condition: str       # 领取条件
    deadline: str        # YYYY-MM-DD 或 ""（长期/未标注）
    url: str
    confidence: str      # 官方 / 社区实测 / 待核实
    kind: str = ""       # 类型：官方免费 / 活动福利 / 会员附赠 / 中转站 / 共享 Key / 其他渠道；空为未标注
    promo_key: str = ""  # 同平台同活动的唯一指纹，用于去重

    def __post_init__(self):
        if not self.promo_key:
            # 没有显式指纹时，用平台 + 标题兜底
            self.promo_key = f"{self.source}:{hashlib.sha1((self.platform + self.title).encode('utf-8')).hexdigest()[:12]}"
