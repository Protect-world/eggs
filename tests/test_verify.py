import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eggs import pipeline, verify
from eggs.models import Deal
from eggs.store import Store


def make_deal(**kw):
    base = dict(
        source="fake", platform="测试平台", title="注册送 100 万 tokens",
        benefit="新用户 100 万 tokens，有效期 1 年", condition="手机号注册",
        deadline="2027-01-31", url="https://example.com/promo",
        confidence="待核实", promo_key="fake:promo",
    )
    base.update(kw)
    return Deal(**base)


class VerifyCheckTest(unittest.TestCase):
    def test_unreachable_link_annotated(self):
        with mock.patch.object(verify, "get_text", side_effect=OSError("down")):
            self.assertEqual(verify.check(make_deal()), "链接暂不可达")

    def test_page_without_keywords_annotated(self):
        with mock.patch.object(verify, "get_text", return_value="<html>hello world</html>"):
            self.assertEqual(verify.check(make_deal()), "页面未见活动内容")

    def test_page_mentioning_activity_passes(self):
        with mock.patch.object(verify, "get_text", return_value="<title>注册送 100 万 tokens</title>"):
            self.assertEqual(verify.check(make_deal()), "")


class VerifyPipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.cfg = {"push": {"max_per_day": 15}, "notify": {}, "verify": {"enabled": True}}

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_verify_annotates_but_never_blocks_push(self):
        deal = make_deal()
        with mock.patch.object(pipeline, "collect", return_value=[deal]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True):
            pipeline.run_cycle(self.cfg, self.store)  # seed

        fresh = make_deal(promo_key="fake:v1", title="限量 新活动 送 300 万 tokens")  # 限量词 = 紧急，立即推
        with mock.patch.object(pipeline, "collect", return_value=[deal, fresh]), \
                mock.patch.object(pipeline.verify, "check", return_value="链接暂不可达"), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 1)
        pushed = push.call_args[0][1]
        self.assertEqual([d.promo_key for d in pushed], ["fake:v1"])
        self.assertIn("链接暂不可达", pushed[0].confidence)
        self.assertIn("链接暂不可达", self.store.get("fake:v1")["confidence"])

    def test_verify_disabled_skips_check(self):
        deal = make_deal()
        self.cfg["verify"] = {"enabled": False}
        with mock.patch.object(pipeline, "collect", return_value=[deal]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True):
            pipeline.run_cycle(self.cfg, self.store)
        fresh = make_deal(promo_key="fake:v2", title="新活动 送 300 万 tokens")
        with mock.patch.object(pipeline, "collect", return_value=[deal, fresh]), \
                mock.patch.object(pipeline.verify, "check") as check, \
                mock.patch.object(pipeline.notify, "push_all", return_value=True):
            pipeline.run_cycle(self.cfg, self.store)
        check.assert_not_called()


class ExpireTest(unittest.TestCase):
    def test_stale_and_past_deadline_marked_expired(self):
        tmp = tempfile.TemporaryDirectory()
        store = Store(Path(tmp.name) / "t.db")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            store.save(make_deal(promo_key="fake:old"), "active", "2020-01-01T00:00:00+00:00")
            store.save(make_deal(promo_key="fake:past", deadline="2020-02-01"), "active", now)
            store.save(make_deal(promo_key="fake:fresh"), "active", now)

            n = store.expire_stale("2024-01-01T00:00:00+00:00", "2026-12-22")
            self.assertEqual(n, 2)
            self.assertEqual(store.get("fake:old")["state"], "expired")
            self.assertEqual(store.get("fake:past")["state"], "expired")
            self.assertEqual(store.get("fake:fresh")["state"], "active")

            # 源再次抓到同一条，自动恢复 active
            store.save(make_deal(promo_key="fake:old"), "active", now)
            self.assertEqual(store.get("fake:old")["state"], "active")
        finally:
            store.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
