import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eggs import kinds
from eggs.sources import cybereggs, github_lists, rss

ASTRO = ' data-astro-cid-z7qoyrnk'


def card(kind, status, slug, name, quota, type_text, reg="注册：开放注册", models=("<li>Gemini 3.8 Flash</li>",), added="2026-12-21"):
    return (
        f'<article class="card station-card" data-status="{status}" data-type="{kind}" data-added="{added}" '
        f'data-name="{name}" data-platform data-ended="1797811200000"{ASTRO}>'
        f'<div class="card-head"{ASTRO}><h3{ASTRO}><a href="/stations/{slug}/" data-ga-station="{slug}"{ASTRO}>{name}</a></h3>'
        f'<span class="badge badge-active"{ASTRO}>可用</span></div>'
        f'<p class="quota"{ASTRO}><span class="quota-label"{ASTRO}>免费额度</span>'
        f'<span class="quota-amount"{ASTRO}>$20</span><span class="quota-raw"{ASTRO}>{quota}</span></p>'
        f'<ul class="chips"{ASTRO}>{"".join(models)}</ul>'
        f'<div class="card-foot"{ASTRO}><span class="badge badge-type"{ASTRO}>{type_text}</span>'
        f'<span class="muted registration"{ASTRO}>{reg}</span>'
        f'<span class="muted mono added-date"{ASTRO}>收录 <time datetime="{added}"{ASTRO}>{added}</time></span></div></article>'
    )


CYBEREGGS_HTML = (
    "<html><body><main>"
    + card("official", "active", "hive-starter-credits-20261221", "Hive 登录赠 $20 额度免绑卡",
           "用 Google 或 GitHub 登录 Hive 得 $20 starter credits，免绑卡、免 API Key，额度永不过期", "官方免费")
    + card("promo", "active", "xiaomi-mimo-tts-free-20261221", "小米 MiMo V2.5 TTS 三模型限时免费",
           "MiMo-V2.5-TTS 系列三款语音合成模型限时免费，官方未写截止日", "活动福利",
           models=("<li>mimo-v2.5-tts</li>", "<li>mimo-v2.5-tts-voiceclone</li>"))
    + card("relay", "active", "devzero-inference-free-20261219", "DevZero 推理免费档每日 100 次请求",
           "Free 档 $0 平台费、免信用卡：每日 100 次请求", "中转站")
    + card("key", "active", "some-key-drop", "某平台 Key 放送", "共享 Key 直接用", "Key 放送")
    + card("official", "unverified", "scaledown-free-tokens-20261214", "ScaleDown 12 月自助免费试用",
           "12 月自助免费试用", "官方免费", added="2026-12-14")
    + card("official", "active", "fake-official", "伪官方卡片", "额度说明", "中转站")  # 类型属性写官方、文字却是中转站
    + "</main></body></html>"
)


class CybereggsTest(unittest.TestCase):
    def test_parse_keeps_all_active_and_labels_kind(self):
        deals = cybereggs.parse(CYBEREGGS_HTML)
        self.assertEqual([d.promo_key for d in deals], [
            "cybereggs:hive-starter-credits-20261221",
            "cybereggs:xiaomi-mimo-tts-free-20261221",
            "cybereggs:devzero-inference-free-20261219",
            "cybereggs:some-key-drop",
            "cybereggs:fake-official",
        ])
        hive, mimo, relay, keydrop, fake = deals
        self.assertEqual([d.kind for d in deals], ["官方免费", "活动福利", "中转站", "共享 Key", "中转站"])
        self.assertEqual(hive.platform, "赛博鸡蛋")
        self.assertEqual(hive.confidence, "官方")
        self.assertEqual(mimo.confidence, "社区实测")
        self.assertEqual(relay.confidence, "待核实")
        self.assertEqual(hive.url, "https://cybereggs.net/stations/hive-starter-credits-20261221/")
        self.assertIn("$20 starter credits", hive.benefit)
        self.assertIn("注册：开放注册", hive.condition)
        self.assertIn("Gemini 3.8 Flash", hive.condition)
        self.assertIn("mimo-v2.5-tts-voiceclone", mimo.condition)

    def test_unverified_included_when_configured(self):
        deals = cybereggs.parse(CYBEREGGS_HTML, statuses=("active", "unverified"))
        self.assertIn("cybereggs:scaledown-free-tokens-20261214", [d.promo_key for d in deals])
        self.assertEqual(len(deals), 6)

    def test_fetch_uses_config(self):
        cfg = {"url": "https://cybereggs.example/stations/", "statuses": ["active", "unstable"]}
        with mock.patch.object(cybereggs, "get_text", return_value=CYBEREGGS_HTML) as get:
            deals = cybereggs.fetch(cfg)
        self.assertEqual(get.call_args[0][0], "https://cybereggs.example/stations/")
        self.assertEqual(len(deals), 5)


ATOM_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>FreeToken 清单</title>
  <entry>
    <id>tag:github.com,2008:GCM/111</id>
    <updated>{recent_iso}</updated>
    <link rel="alternate" href="https://github.com/AIPMAndy/FreeToken/commit/111"/>
    <title>
        Add WorkBuddy free offer
    </title>
    <content type="html">&lt;p&gt;新增 WorkBuddy &lt;b&gt;免费&lt;/b&gt; 额度说明&lt;/p&gt;</content>
  </entry>
  <entry>
    <id>tag:github.com,2008:GCM/222</id>
    <updated>{old_iso}</updated>
    <link rel="alternate" href="https://github.com/AIPMAndy/FreeToken/commit/222"/>
    <title>Old commit</title>
  </entry>
  <entry>
    <id>tag:github.com,2008:GCM/333</id>
    <updated>{recent_iso}</updated>
    <link rel="alternate" href="https://github.com/AIPMAndy/FreeToken/commit/333"/>
    <title>某中转站 公益站 合集</title>
  </entry>
</feed>"""

RSS_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>公告</title>
  <item>
    <title>新用户注册送 100 万 tokens</title>
    <link>https://example.com/blog/1?x=1&amp;y=2</link>
    <guid isPermaLink="false">blog-1</guid>
    <pubDate>Mon, 21 Dec 2026 08:00:00 GMT</pubDate>
    <description>&lt;p&gt;注册即送，&lt;a href="x"&gt;点击领取&lt;/a&gt;&lt;/p&gt;</description>
  </item>
  <item><title>无链接条目</title></item>
</channel></rss>"""


class RssTest(unittest.TestCase):
    def setUp(self):
        # 用真实当前时间做基准：fetch() 内部按 datetime.now 过滤 hours 窗口，写死日期会随时间失效
        self.now = datetime.now(timezone.utc)
        recent = (self.now - timedelta(hours=5)).isoformat()
        old = (self.now - timedelta(days=10)).isoformat()
        self.atom = ATOM_FEED.format(recent_iso=recent, old_iso=old)
        self.rss_feed = RSS_FEED.replace("Mon, 21 Dec 2026 08:00:00 GMT",
                                         (self.now - timedelta(hours=5)).strftime("%a, %d %b %Y %H:%M:%S GMT"))

    def test_atom_parse_drops_old_and_labels_relay(self):
        deals = rss.parse_feed(self.atom, "FreeToken 清单", self.now, hours=72)
        self.assertEqual(len(deals), 2)  # 过期的旧条目丢掉，中转站条目保留但标明类型
        d = deals[0]
        self.assertEqual(d.source, "rss")
        self.assertEqual(d.platform, "FreeToken 清单")
        self.assertEqual(d.title, "Add WorkBuddy free offer")
        self.assertEqual(d.url, "https://github.com/AIPMAndy/FreeToken/commit/111")
        self.assertEqual(d.promo_key, "rss:FreeToken 清单:tag:github.com,2008:GCM/111")
        self.assertEqual(d.benefit, "新增 WorkBuddy 免费 额度说明")
        self.assertEqual(d.confidence, "待核实")
        self.assertEqual(deals[1].kind, "中转站")
        self.assertEqual(d.kind, "官方免费")  # 标题/正文只说 free offer，归到官方免费

    def test_rss2_parse(self):
        deals = rss.parse_feed(self.rss_feed, "公告", self.now, hours=72)
        self.assertEqual(len(deals), 1)
        self.assertEqual(deals[0].url, "https://example.com/blog/1?x=1&y=2")
        self.assertEqual(deals[0].promo_key, "rss:公告:blog-1")
        self.assertIn("注册即送", deals[0].benefit)
        self.assertNotIn("<a", deals[0].benefit)

    def test_fetch_isolates_single_feed_failure(self):
        cfg = {"feeds": [{"name": "ok", "url": "https://a/feed"}, {"name": "bad", "url": "https://b/feed"}]}
        with mock.patch.object(rss, "get_text", side_effect=[self.atom, OSError("down")]) as get:
            deals = rss.fetch(cfg)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(len(deals), 2)

        with mock.patch.object(rss, "get_text", side_effect=OSError("down")):
            with self.assertRaises(RuntimeError):
                rss.fetch({"feeds": [{"url": "https://b/feed"}]})

    def test_no_feeds_returns_empty(self):
        self.assertEqual(rss.fetch({}), [])


class KindsTest(unittest.TestCase):
    def test_normalize_and_display(self):
        self.assertEqual(kinds.normalize_kind("中转站"), "中转站")
        self.assertEqual(kinds.normalize_kind("Key 放送"), "共享 Key")
        self.assertEqual(kinds.normalize_kind("官方免费"), "官方免费")
        self.assertEqual(kinds.normalize_kind("随便写的"), "")
        self.assertEqual(kinds.display_kind(""), "未标注")
        self.assertEqual(kinds.display_kind("中转站"), "中转站")

    def test_infer_priority(self):
        self.assertEqual(kinds.infer_kind("某平台 共享 key 放送"), "共享 Key")  # 共享 Key 优先于中转站
        self.assertEqual(kinds.infer_kind("XX 中转站 新用户注册送额度"), "中转站")
        self.assertEqual(kinds.infer_kind("小米模型限时免费"), "活动福利")
        self.assertEqual(kinds.infer_kind("ChatGPT Plus 会员附赠 API 额度"), "会员附赠")
        self.assertEqual(kinds.infer_kind("OpenRouter 免费额度模型"), "官方免费")
        self.assertEqual(kinds.infer_kind("随便一个标题"), "未标注")
        self.assertEqual(kinds.infer_kind("新用户注册送 100 万 tokens"), "活动福利")


GH_FREETOKEN = """# FreeToken
一些说明文字。
| 平台 | 类型 | 权益 / 操作指南 | 当前公开说明 | 证据级别 |
| --- | --- | --- | --- | --- |
| 智谱 BigModel | 官方免费 | 新用户注册送 2000 万 tokens | [官网](https://open.bigmodel.cn) | 官方文档 |
| OpenRouter | 活动福利 | 部分模型 `:free` | 见 [openrouter.ai](https://openrouter.ai/models) | 社区实测 |
| 某付费平台 | 付费折扣 | 充值 9 折 | 无 | 无 |
| Together AI | 官方免费 | $1 免费额度，无需信用卡 | https://together.xyz | 已核验 |
| 还没核实的 |  | 注册送 5 美元额度 | 无 | 待核实 |
| 早已结束 | 已失效 | 注册送 100 积分 | 无 | 无 |
| 没有免费 | 无普适免费额度 | 需付费 | 无 | 无 |
"""

GH_EN_LIST = """| Provider | Offer / models | Free quota | Deadline | Status | Verified | Links |
| --- | --- | --- | --- | --- | --- | --- |
| Groq | llama-3.3-70b | free tier, 30 req/min | 2027-01-31 | 🟢 Active | ✅ | [console.groq.com](https://console.groq.com) |
| PaidCorp | discount | 20% off | - | - | - | [paid.example](https://paid.example) |
| 智谱 BigModel | glm-4-flash | 新用户注册送 2000 万 tokens，附更详细的说明 | - | active | ✅ | [open.bigmodel.cn](https://open.bigmodel.cn/glm) |
| MiniMax | m3.1-flash | free period, 5M free tokens | - | ⚫ Ended | ✅ | [minimax.io](https://minimax.io) |
| OldPromo | x | 新用户注册送 100 积分 | 2026-01-01 | 🟢 Active | ✅ | [old.example](https://old.example) |
"""


class GithubListsTest(unittest.TestCase):
    def test_parse_freetoken_table(self):
        deals = github_lists.parse_table(GH_FREETOKEN, "FreeToken", "https://github.com/AIPMAndy/FreeToken")
        by = {d.platform: d for d in deals}
        self.assertEqual(set(by), {"智谱 BigModel", "OpenRouter", "Together AI", "还没核实的"})
        self.assertEqual([d.platform for d in deals], ["智谱 BigModel", "Together AI", "OpenRouter", "还没核实的"])  # 官方免费排前
        self.assertEqual({p: by[p].kind for p in by}, {
            "智谱 BigModel": "官方免费", "OpenRouter": "活动福利", "Together AI": "官方免费", "还没核实的": "活动福利",
        })  # 没写类型的按文字推断
        zhipu = by["智谱 BigModel"]
        self.assertEqual(zhipu.source, "github_lists")
        self.assertEqual(zhipu.benefit, "新用户注册送 2000 万 tokens")
        self.assertEqual(zhipu.url, "https://open.bigmodel.cn")
        self.assertEqual(zhipu.condition, "来源清单：FreeToken；官方文档")
        self.assertEqual(zhipu.confidence, "官方")  # 证据级别写"官方文档"
        self.assertEqual(zhipu.title, "智谱 BigModel 免费额度")  # 类型已单独标注，标题不再重复
        self.assertEqual(by["OpenRouter"].confidence, "社区实测")
        self.assertEqual(by["还没核实的"].confidence, "待核实")
        self.assertEqual(by["Together AI"].url, "https://together.xyz")

    def test_parse_english_table_with_deadline(self):
        deals = github_lists.parse_table(GH_EN_LIST, "free-ai-quota", "https://github.com/x/y")
        self.assertEqual({d.platform for d in deals}, {"Groq", "智谱 BigModel"})  # 折扣 / 已结束 / 截止已过的行都丢掉
        groq = next(d for d in deals if d.platform == "Groq")
        self.assertEqual(groq.deadline, "2027-01-31")
        self.assertIn("free tier", groq.benefit)
        self.assertEqual(groq.kind, "官方免费")
        self.assertEqual(groq.url, "https://console.groq.com")
        self.assertEqual(groq.condition, "来源清单：free-ai-quota；已核验")
        self.assertEqual(groq.confidence, "社区实测")

    def test_second_table_header_and_domain_only_address(self):
        md = ("| 平台 | 免费资源 | 关键限制 |\n|---|---|---|\n| 甲 | 每日免费 100 次 | 无 |\n\n"
              "| 平台 | 地址 | 免费额度 | 亮点 |\n| --- | --- | --- | --- |\n"
              "| 乙 | cloud.example.com | 每天 1 积分 | 免费 |\n")
        deals = github_lists.parse_table(md, "t", "https://github.com/x/y")
        self.assertEqual([d.platform for d in deals], ["甲", "乙"])  # 第二张表的表头行不会被当成数据
        self.assertEqual(deals[1].url, "https://cloud.example.com")  # 只有域名也能补成链接
        self.assertEqual(deals[0].kind, "官方免费")  # 每日免费 = 免费层

    def test_max_rows_prefers_official_free(self):
        rows = [f"| 平台{i} | 活动福利 | 注册送 {i} 积分 | - | - |" for i in range(30)]
        rows += [f"| 官方{i} | 官方免费 | 免费额度 {i} | - | - |" for i in range(5)]
        md = "| 平台 | 类型 | 权益 | 说明 | 证据级别 |\n|---|---|---|---|---|\n" + "\n".join(rows)
        kept = github_lists.parse_table(md, "t", "u", max_rows=10)
        self.assertEqual(len(kept), 10)
        self.assertEqual({d.kind for d in kept[:5]}, {"官方免费"})  # 排在后面的 5 条官方免费优先留下
        self.assertEqual({d.kind for d in kept[5:]}, {"活动福利"})

    def test_no_provider_column(self):
        self.assertEqual(github_lists.parse_table("| a | b |\n|---|---|\n| 1 | 2 |", "t", "u"), [])

    def test_fetch_merges_same_platform_across_lists(self):
        cfg = {"max_rows": 40, "lists": [
            {"name": "FreeToken", "url": "https://raw.githubusercontent.com/a/b/main/README.md"},
            {"name": "free-ai-quota", "url": "https://raw.githubusercontent.com/c/d/main/README.md"},
            {"name": "broken", "url": "https://raw.githubusercontent.com/x/y/main/README.md"},
        ]}
        with mock.patch.object(github_lists, "get_text", side_effect=[GH_FREETOKEN, GH_EN_LIST, RuntimeError("404"), RuntimeError("404")]) as get:
            deals = github_lists.fetch(cfg)
        self.assertEqual(get.call_count, 4)  # broken 清单 main 404 后又试了 master
        merged = {d.platform: d for d in deals}
        self.assertIn("Groq", merged)
        self.assertEqual(merged["智谱 BigModel"].condition, "来源清单：FreeToken；官方文档、free-ai-quota")
        self.assertEqual(merged["智谱 BigModel"].kind, "官方免费")
        self.assertEqual(len(merged), 5)  # 4 + 2 - 1 重复

        with mock.patch.object(github_lists, "get_text", side_effect=RuntimeError("404")):
            with self.assertRaises(RuntimeError):
                github_lists.fetch({"lists": [{"name": "broken", "url": "https://raw.githubusercontent.com/x/y/main/README.md"}]})

    def test_deadline_from_text(self):
        f = github_lists._deadline_in
        self.assertEqual(f("实名认证用户每天免费 1 亿 Token，2026-11-30 23:59（北京时间）结束"), "2026-11-30")
        self.assertEqual(f("截止 2027-01-15 前有效"), "2027-01-15")
        self.assertEqual(f("In the SCNet MaaS promotion (Aug 13 – Nov 10, 2026), users who newly register"), "2026-11-10")
        self.assertEqual(f("free through Nov 30"), "")  # 没写年份不猜
        self.assertEqual(f("长期免费"), "")

    def test_readme_falls_back_to_other_branch(self):
        with mock.patch.object(github_lists, "get_text", side_effect=[RuntimeError("404"), "# ok"]) as get:
            self.assertEqual(github_lists._readme("https://raw.githubusercontent.com/a/b/main/README.md"), "# ok")
        self.assertEqual(get.call_args[0][0], "https://raw.githubusercontent.com/a/b/master/README.md")


class LinuxdoTest(unittest.TestCase):
    def _topic(self, id, title, hours=1, tags=()):
        last = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        return {"id": id, "title": title, "last_posted_at": last, "tags": [{"name": t} for t in tags]}

    def test_fetch_filters_and_uses_safari_fingerprint(self):
        from eggs.sources import linuxdo
        payload = {"topic_list": {"topics": [
            self._topic(1, "智谱 GLM 注册送 2000 万 tokens"),
            self._topic(2, "某中转站 每日免费 100 次", tags=("中转站",)),
            self._topic(3, "霸王茶姬买一送一"),
            self._topic(4, "Kimi 兑换码已失效"),
            self._topic(5, "DeepSeek 额度放送", hours=72),
        ]}}
        with mock.patch.object(linuxdo, "get_json", return_value=payload) as gj:
            deals = linuxdo.fetch({})
        self.assertEqual([d.promo_key for d in deals], ["linuxdo:1"])
        self.assertEqual(gj.call_args[1]["impersonates"], ("safari18_0", "safari17_0", "chrome"))
        self.assertIn("linux.do", gj.call_args[1]["headers"]["Referer"])  # 裸请求头会被 Cloudflare 挑战


if __name__ == "__main__":
    unittest.main()
