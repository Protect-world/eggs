import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eggs.sources import ai_deals

CST = timezone(timedelta(hours=8))
DETAIL_HTML = (
    '<html><head><script type="application/ld+json">'
    + json.dumps({"@type": "WebPage", "description": "Prime Intellect｜Prime Intellect: INTELLECT-4 (free)："
                  "OpenRouter 免费模型：prompt / completion 价格均为 $0；注册即可用", "sameAs": "https://openrouter.ai/prime-intellect/intellect-4:free"})
    + '</script></head><body><a href="https://github.com/buguoshixc/ai-deals-aggregator">repo</a>'
    '<a href="https://openrouter.ai/prime-intellect/intellect-4:free">官方页</a></body></html>'
)


def item(title, summary, days_ago, did):
    d = (datetime.now(CST) - timedelta(days=days_ago)).isoformat()
    return {"title": title, "summary": summary, "content_text": summary, "date_published": d,
            "url": f"https://buguoshixc.github.io/ai-deals-aggregator/deal/{did}/"}


FEED = json.dumps({"title": "AI 优惠聚合器", "items": [
    item("Prime Intellect: INTELLECT-4 (free)", "首次收录", 2, "259213ed11ec"),
    item("Meta: Muse Ember 1.1 (free)", "不再收录", 3, "a2252176f410"),
    item("Old Corp: Legacy (free)", "首次收录", 60, "000000000000"),
    item("Bad Item No Id", "首次收录", 1, "zzz"),
]})


class AiDealsTest(unittest.TestCase):
    def test_fetch(self):
        def fake_get(url, **kw):
            return FEED if url.endswith("feed.json") else DETAIL_HTML
        with mock.patch.object(ai_deals, "get_text", side_effect=fake_get):
            deals = ai_deals.fetch({"active_days": 30, "detail": True})
        self.assertEqual(len(deals), 1)  # 只留 30 天内的首次收录且有 12hex id
        d = deals[0]
        self.assertEqual(d.promo_key, "ai_deals:259213ed11ec")
        self.assertEqual(d.platform, "Prime Intellect")
        self.assertEqual(d.title, "INTELLECT-4")
        self.assertIn("prompt / completion", d.benefit)
        self.assertEqual(d.url, "https://openrouter.ai/prime-intellect/intellect-4:free")
        self.assertEqual(d.source, "ai_deals")

    def test_detail_failure_falls_back(self):
        def fake_get(url, **kw):
            if url.endswith("feed.json"):
                return FEED
            raise RuntimeError("boom")
        with mock.patch.object(ai_deals, "get_text", side_effect=fake_get):
            deals = ai_deals.fetch({"active_days": 30, "detail": True})
        self.assertEqual(len(deals), 1)
        self.assertIn("deal/259213ed11ec", deals[0].url)  # 兜底用聚合器详情页


class UnpushedBacklogTest(unittest.TestCase):
    def test_backlog_queued_without_source(self):
        import tempfile
        from eggs import pipeline
        from eggs.models import Deal
        from eggs.store import Store
        tmp = tempfile.TemporaryDirectory()
        store = Store(Path(tmp.name) / "t.db")
        try:
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            store.save(Deal(source="linuxdo", platform="L", title="旧帖", benefit="b", condition="c",
                            deadline="", url="https://x/1", confidence="社区", promo_key="linuxdo:1"),
                       state="active", now_iso=now)
            pushed = []
            with mock.patch.object(pipeline, "collect", return_value=[]), \
                 mock.patch.object(pipeline.notify, "push_all", side_effect=lambda c, d, k, n, alerts=None: pushed.extend(d) or True), \
                 mock.patch.object(pipeline.verify, "check", return_value=""):
                cfg = {"cleanup": {"keep_days": 0}, "push": {"max_per_day": 10},
                       "notify": {}, "verify": {"enabled": False}}
                # 无截止日 = 非紧急：run_cycle 不立即推，积压留在待推队列
                pipeline.run_cycle(cfg, store)
                self.assertEqual(pushed, [])
                # 每日日报把积压推出去
                pipeline.send_digest(cfg, store)
            self.assertEqual([d.promo_key for d in pushed], ["linuxdo:1"])
            self.assertIsNotNone(store.get("linuxdo:1")["notified_at"])
        finally:
            store.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
