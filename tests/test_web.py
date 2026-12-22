import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eggs import pipeline, web
from eggs.store import Store


def make_deal(**kw):
    from eggs.models import Deal
    base = dict(source="fake", platform="测试平台", title="新用户注册送 100 万 tokens", benefit="注册即送",
                condition="需注册", deadline="2027-01-31", url="https://example.com/promo",
                confidence="官方", promo_key="fake:promo")
    base.update(kw)
    return Deal(**base)


def get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.store = Store(Path(cls.tmp.name) / "t.db")
        cls.store.save(make_deal(), "active", "2026-12-22T00:00:00+00:00")
        cls.store.save(make_deal(promo_key="fake:old", title="过期活动 送 10 积分"), "expired", "2026-12-22T00:00:00+00:00")
        cls.store.set_state("fake:old", "dismissed")
        cls.store.meta_set("last_run_at", "2026-12-22T01:00:00+00:00")
        cls.httpd = web.serve({"web": {}}, cls.store, port=0)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.store.close()
        cls.tmp.cleanup()

    def test_index_html(self):
        with urllib.request.urlopen(self.base + "/", timeout=10) as resp:
            body = resp.read().decode("utf-8")
        self.assertIn("鸡蛋监控", body)
        self.assertIn("/api/run", body)

    def test_deals_filter(self):
        status, rows = get(self.base, "/api/deals")
        self.assertEqual(status, 200)
        self.assertEqual([r["promo_key"] for r in rows], ["fake:promo"])
        status, rows = get(self.base, "/api/deals?state=dismissed")
        self.assertEqual([r["promo_key"] for r in rows], ["fake:old"])
        status, rows = get(self.base, "/api/deals?state=all&q=" + urllib.parse.quote("测试平台"))
        self.assertEqual(len(rows), 2)
        status, rows = get(self.base, "/api/deals?source=nope")
        self.assertEqual(rows, [])

    def test_health(self):
        status, h = get(self.base, "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(h["counts"], {"active": 1, "dismissed": 1})
        self.assertEqual(h["last_run_at"], "2026-12-22T01:00:00+00:00")
        self.assertFalse(h["running"])

    def test_mark_and_validate(self):
        status, body = get(self.base, "/api/mark?promo_key=fake:promo&state=dismissed")
        self.assertEqual((status, body["ok"]), (200, True))
        self.assertEqual(self.store.get("fake:promo")["state"], "dismissed")
        status, _ = get(self.base, "/api/mark?promo_key=fake:promo&state=active")
        self.assertEqual(status, 200)
        status, body = get(self.base, "/api/mark?promo_key=fake:promo&state=deleted")
        self.assertEqual(status, 400)
        self.assertIn("error", body)

    def test_run_now_and_busy(self):
        def fake_cycle(cfg, store, force_notify=False):
            print("[fake] 本轮巡检输出")
            return 2

        with mock.patch.object(web, "run_cycle", side_effect=fake_cycle) as run:
            status, body = get(self.base, "/api/run")
        self.assertEqual(status, 200)
        self.assertEqual(body["pushed"], 2)
        self.assertIn("本轮巡检输出", body["output"])
        self.assertEqual(run.call_count, 1)

        with pipeline.CYCLE_LOCK:  # 主线程正占着巡检锁，面板触发应返回 409
            status, body = get(self.base, "/api/run")
            self.assertEqual(status, 409)
            self.assertIn("error", body)

    def test_logs_and_404(self):
        status, body = get(self.base, "/api/logs?lines=5")
        self.assertEqual(status, 200)
        self.assertIsInstance(body["lines"], list)
        status, _ = get(self.base, "/api/nope")
        self.assertEqual(status, 404)


class WebKindFilterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.store = Store(Path(cls.tmp.name) / "k.db")
        cls.store.save(make_deal(promo_key="k:relay", kind="中转站", title="某中转站 每日 100 次"), "active", "2026-12-22T00:00:00+00:00")
        cls.store.save(make_deal(promo_key="k:blank", kind="", title="没标类型的活动 注册送 5 积分"), "active", "2026-12-22T00:00:00+00:00")
        cls.httpd = web.serve({"web": {}}, cls.store, port=0)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.store.close()
        cls.tmp.cleanup()

    def test_filter_by_kind(self):
        q = urllib.parse.quote
        _, rows = get(self.base, "/api/deals?kind=" + q("中转站"))
        self.assertEqual([r["promo_key"] for r in rows], ["k:relay"])
        self.assertEqual(rows[0]["kind"], "中转站")
        _, rows = get(self.base, "/api/deals?kind=" + q("未标注"))
        self.assertEqual([r["promo_key"] for r in rows], ["k:blank"])  # 空类型归入"未标注"
        _, rows = get(self.base, "/api/deals?kind=" + q("官方免费"))
        self.assertEqual(rows, [])

    def test_index_has_kind_filter(self):
        with urllib.request.urlopen(self.base + "/", timeout=10) as resp:
            body = resp.read().decode("utf-8")
        self.assertIn('id="kind"', body)
        self.assertIn("<option>中转站</option>", body)
        self.assertNotIn("__KIND_OPTIONS__", body)


if __name__ == "__main__":
    unittest.main()
