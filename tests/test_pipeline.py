import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eggs import notify, pipeline
from eggs.models import Deal
from eggs.rules import check_egg
from eggs.store import Store


def soon(days=2):
    """距今 days 天的截止日，用于构造"紧急"条目。"""
    return (date.today() + timedelta(days=days)).isoformat()


def make_deal(**kw):
    base = dict(
        source="fake", platform="测试平台", title="注册送 100 万 tokens",
        benefit="新用户 100 万 tokens，有效期 1 年", condition="手机号注册",
        deadline="2027-01-31", url="https://example.com/promo",
        confidence="官方", promo_key="fake:promo",
    )
    base.update(kw)
    return Deal(**base)


class RuleTest(unittest.TestCase):
    def test_keep_normal(self):
        self.assertTrue(check_egg(make_deal())[0])

    def test_drop_discount(self):
        ok, reason = check_egg(make_deal(title="首发五折优惠", benefit="付费套餐 5 折"))
        self.assertFalse(ok)
        self.assertIn("折扣", reason)

    def test_drop_expired(self):
        ok, reason = check_egg(make_deal(deadline="2020-01-01"))
        self.assertFalse(ok)
        self.assertIn("过期", reason)

    def test_drop_without_url(self):
        self.assertFalse(check_egg(make_deal(url=""))[0])

    def test_english_free_signal(self):
        self.assertTrue(check_egg(make_deal(title="Agnes AI Flash 限时 $0", benefit="Flash model at $0"))[0])
        self.assertTrue(check_egg(make_deal(title="New provider added", benefit="Free tier, 50 req/day"))[0])


class CycleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.cfg = {"push": {"max_per_day": 15}, "notify": {}}

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_first_run_seeds_then_only_new_notifies(self):
        deal = make_deal()
        with mock.patch.object(pipeline, "collect", return_value=[deal]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 0)  # 首次只建基线
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 0)  # 同一条不重复推
            push.assert_not_called()

        fresh = make_deal(promo_key="fake:promo2", title="新活动 送 500 万 tokens", deadline=soon())
        with mock.patch.object(pipeline, "collect", return_value=[deal, fresh]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 1)
            pushed = push.call_args[0][1]
            self.assertEqual([d.promo_key for d in pushed], ["fake:promo2"])
            self.assertIsNotNone(self.store.get("fake:promo2")["notified_at"])

    def test_normal_deal_waits_for_digest(self):
        # 默认 deadline 2027-01-31 距今较远 = 非紧急：run_cycle 不推，等日报
        deal = make_deal()
        fresh = make_deal(promo_key="fake:promo5", title="新活动 送 800 万 tokens")
        with mock.patch.object(pipeline, "collect", side_effect=[[deal], [deal, fresh]]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            pipeline.run_cycle(self.cfg, self.store)  # seed
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 0)
            push.assert_not_called()
            self.assertIsNone(self.store.get("fake:promo5")["notified_at"])
            # 日报把它推出去并标记已推
            self.assertTrue(pipeline.send_digest(self.cfg, self.store))
            self.assertEqual([d.promo_key for d in push.call_args[0][1]], ["fake:promo5"])
            self.assertEqual(push.call_args[0][2], "今日羊毛日报")
            self.assertIsNotNone(self.store.get("fake:promo5")["notified_at"])

    def test_limited_quantity_is_urgent(self):
        # 限量类即使截止日很远也立即推
        deal = make_deal()
        with mock.patch.object(pipeline, "collect", return_value=[deal]):
            pipeline.run_cycle(self.cfg, self.store)  # seed
        hot = make_deal(promo_key="fake:promo6", title="限量 500 份 免费领 API Key", deadline="2027-12-31")
        with mock.patch.object(pipeline, "collect", return_value=[deal, hot]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 1)
            self.assertEqual([d.promo_key for d in push.call_args[0][1]], ["fake:promo6"])

    def test_changed_benefit_triggers_change_push(self):
        deal = make_deal()
        with mock.patch.object(pipeline, "collect", return_value=[deal]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True):
            pipeline.run_cycle(self.cfg, self.store)

        changed = make_deal(benefit="新用户 500 万 tokens，即将截止", deadline=soon(1))
        with mock.patch.object(pipeline, "collect", return_value=[changed]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 1)
            push.assert_called_once()

    def test_non_urgent_change_requeued_to_digest(self):
        deal = make_deal(deadline=soon())  # 紧急截止日，保证基线条目先被真正推送过
        with mock.patch.object(pipeline, "collect", return_value=[deal]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True):
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store, force_notify=True), 1)
        changed = make_deal(benefit="新用户 900 万 tokens，加码")  # deadline 远 = 非紧急变更
        with mock.patch.object(pipeline, "collect", return_value=[changed]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 0)
            push.assert_not_called()
            self.assertIsNone(self.store.get("fake:promo")["notified_at"])  # 已回到待推队列
            self.assertTrue(pipeline.send_digest(self.cfg, self.store))
            self.assertEqual([d.promo_key for d in push.call_args[0][1]], ["fake:promo"])

    def test_no_channel_keeps_item_pending(self):
        deal = make_deal()
        with mock.patch.object(pipeline, "collect", return_value=[deal]):
            pipeline.run_cycle(self.cfg, self.store)  # seed
        fresh = make_deal(promo_key="fake:promo3", title="新活动 送 300 万 tokens", deadline=soon())
        with mock.patch.object(pipeline, "collect", return_value=[fresh]):
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 0)  # 没有通道，不记已推
            self.assertIsNone(self.store.get("fake:promo3")["notified_at"])

        # 通道恢复后，上轮没推出去的这条要能补推
        with mock.patch.object(pipeline, "collect", return_value=[fresh]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 1)
            self.assertEqual([d.promo_key for d in push.call_args[0][1]], ["fake:promo3"])

    def test_dismissed_deal_is_ignored_until_restored(self):
        deal = make_deal()
        with mock.patch.object(pipeline, "collect", return_value=[deal]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            pipeline.run_cycle(self.cfg, self.store)  # seed
            self.store.set_state(deal.promo_key, "dismissed")  # 面板上点"已领/忽略"
            changed = make_deal(benefit="改了内容 送 200 万 tokens")
            self.assertEqual(pipeline.run_cycle(self.cfg, self.store), 0)
            push.assert_not_called()
            self.assertEqual(self.store.get(deal.promo_key)["state"], "dismissed")
            self.assertEqual(self.store.list("active"), [])
            self.assertEqual(self.store.list("dismissed")[0]["promo_key"], deal.promo_key)
            self.assertEqual(self.store.recent("1970-01-01T00:00:00"), [])  # 日报也不带它

            self.store.set_state(deal.promo_key, "active")  # 恢复后下一轮照常处理
            pipeline.run_cycle(self.cfg, self.store)
            self.assertEqual(self.store.get(deal.promo_key)["state"], "active")


class RenderTest(unittest.TestCase):
    def test_html_contains_fields(self):
        html = notify.render_html([make_deal()], "新增 1 · 变更 0")
        self.assertIn("注册送 100 万 tokens", html)
        self.assertIn("https://example.com/promo", html)
        self.assertIn("2027-01-31", html)

    def test_kind_label_shown_in_every_channel(self):
        relay = make_deal(kind="中转站", title="某中转站 每日 100 次免费请求")
        plain = make_deal()
        self.assertIn("类型：中转站", notify.render_text([relay], "新增 1"))
        self.assertIn("类型：未标注", notify.render_text([plain], "新增 1"))  # 老数据没标类型也要明确写出来
        html = notify.render_html([relay], "新增 1")
        self.assertIn("中转站", html)
        wc = {"notify": {"wecom": {"enabled": True, "webhook": "https://example.com/hook"}}}
        with mock.patch("urllib.request.urlopen") as ur:
            notify.send_wecom(wc, [relay], "新增 1")
        body = json.loads(ur.call_args[0][0].data)["markdown"]["content"]
        self.assertIn("类型：中转站", body)


class StoreKindTest(unittest.TestCase):
    def test_old_db_without_kind_column_is_migrated(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE deals (promo_key TEXT PRIMARY KEY, source TEXT, platform TEXT, title TEXT, "
                         "benefit TEXT, condition TEXT, deadline TEXT, url TEXT, confidence TEXT, state TEXT, "
                         "first_seen TEXT, last_seen TEXT, notified_at TEXT, pushed_count INTEGER DEFAULT 0)")
            conn.execute("INSERT INTO deals VALUES ('old:1','x','旧平台','旧活动','注册送 10 积分','需注册','','https://e.com/x','官方','active','2026-01-01','2026-01-01',NULL,0)")
            conn.commit()
            conn.close()
            store = Store(path)
            old = store.get("old:1")
            self.assertEqual(old["kind"], "")  # 老库迁移后默认空 = 未标注
            self.assertEqual([r["promo_key"] for r in store.list(kind="未标注")], ["old:1"])
            store.save(make_deal(promo_key="new:relay", kind="共享 Key"), "active", "2026-12-22T00:00:00+00:00")
            self.assertEqual(store.list(kind="共享 Key")[0]["promo_key"], "new:relay")
            self.assertEqual(store.list(kind="中转站"), [])
            store.save(make_deal(promo_key="new:relay", kind="中转站"), "active", "2026-12-22T00:00:00+00:00")  # 再见到时类型可更新
            self.assertEqual(store.get("new:relay")["kind"], "中转站")
            store.close()


if __name__ == "__main__":
    unittest.main()
