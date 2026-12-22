import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eggs import pipeline
from eggs.models import Deal
from eggs.store import Store


def make_deal(**kw):
    base = dict(
        source="fake", platform="测试平台", title="注册送 100 万 tokens",
        benefit="新用户 100 万 tokens，有效期 1 年", condition="手机号注册",
        deadline="2027-01-31", url="https://example.com/promo",
        confidence="官方", promo_key="fake:promo",
    )
    base.update(kw)
    return Deal(**base)


def iso_days_ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def date_days_ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()


class PurgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_purge_rules(self):
        s, now = self.store, iso_days_ago(0)
        s.save(make_deal(promo_key="k:gone"), "expired", iso_days_ago(6))                 # 超过 keep_days 没抓到：删
        s.save(make_deal(promo_key="k:seen"), "active", now)                               # 仍被抓到：留
        s.save(make_deal(promo_key="k:dismissed"), "dismissed", iso_days_ago(6))           # 用户已处理且未过截止：留
        s.save(make_deal(promo_key="k:dismissed_dead", deadline=date_days_ago(10)), "dismissed", now)  # 截止日早于 keep_days 天前：删
        s.save(make_deal(promo_key="k:longterm", deadline=""), "active", now)              # 长期且仍抓到：留

        self.assertEqual(s.purge(iso_days_ago(5), date_days_ago(5)), 2)
        self.assertEqual({r["promo_key"] for r in s.list(state="all")},
                         {"k:seen", "k:dismissed", "k:longterm"})

    def test_cycle_expires_then_purges_by_config(self):
        s = self.store
        s.save(make_deal(promo_key="k:stale"), "expired", iso_days_ago(30))
        s.save(make_deal(promo_key="k:recent"), "active", iso_days_ago(4))
        with mock.patch.object(pipeline, "collect", return_value=[]):
            pipeline.run_cycle({"cleanup": {"keep_days": 0}}, s)
            self.assertIsNotNone(s.get("k:stale"))  # keep_days = 0 关闭第二层清理
            pipeline.run_cycle({"cleanup": {"stale_days": 3, "keep_days": 5}}, s)
        self.assertIsNone(s.get("k:stale"))
        # 第一层：4 天没抓到 → 先标记失效，还没到 5 天不删
        self.assertEqual(s.get("k:recent")["state"], "expired")


if __name__ == "__main__":
    unittest.main()
