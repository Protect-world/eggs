import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eggs import net, pipeline, sources


class BreakerTest(unittest.TestCase):
    def setUp(self):
        sources._breaker.clear()

    def test_breaker_opens_then_resets(self):
        fetch = mock.Mock(side_effect=RuntimeError("boom"))
        cfg = {"boom": {"enabled": True}}
        with mock.patch.dict(sources.SOURCES, {"boom": fetch}):
            for _ in range(3):
                sources.collect(cfg)
            self.assertEqual(fetch.call_count, 3)
            st = sources._breaker["boom"]
            self.assertEqual(st["fails"], 3)
            self.assertGreater(st["skip_until"], time.monotonic())

            sources.collect(cfg)  # 冷却期内不再发请求
            self.assertEqual(fetch.call_count, 3)

            st["skip_until"] = 0
            sources.collect(cfg)
            self.assertEqual(fetch.call_count, 4)
            self.assertEqual(st["fails"], 4)

            st["skip_until"] = 0
            fetch.side_effect = None
            fetch.return_value = []
            sources.collect(cfg)
            self.assertEqual(st["fails"], 0)
            self.assertEqual(st["first_fail"], 0.0)

    def test_health_and_unhealthy(self):
        sources._breaker["x"] = {"fails": 5, "first_fail": time.monotonic() - 25 * 3600, "skip_until": 0, "last_error": "HTTP 403"}
        sources._breaker["y"] = {"fails": 1, "first_fail": time.monotonic() - 3600, "skip_until": 0, "last_error": "x"}
        self.assertEqual([u["name"] for u in sources.unhealthy(24)], ["x"])
        self.assertEqual(sources.health()["x"]["fails"], 5)

    def test_min_interval_skips_until_expired(self):
        fetch = mock.Mock(return_value=[])
        cfg = {"slow": {"enabled": True, "interval_minutes": 60}}
        with mock.patch.dict(sources.SOURCES, {"slow": fetch}):
            sources.collect(cfg)
            self.assertEqual(fetch.call_count, 1)
            sources.collect(cfg)  # 刚成功过，不足 60 分钟：不发请求
            self.assertEqual(fetch.call_count, 1)
            sources._breaker["slow"]["last_ok"] = time.time() - 61 * 60
            sources.collect(cfg)
            self.assertEqual(fetch.call_count, 2)


class ProxyTest(unittest.TestCase):
    def setUp(self):
        net._proxy_state.update(checked_at=0.0, ok=True)

    def test_dead_proxy_detected(self):
        with mock.patch.object(net, "_proxies", return_value={"https": "http://127.0.0.1:9"}):
            self.assertFalse(net.proxy_alive(timeout=0.5))
            self.assertIn("系统代理不可达", net.proxy_note())

    def test_request_falls_back_to_direct(self):
        class Resp:
            status_code = 200
            text = "ok"

        with mock.patch.object(net, "_proxies", return_value={"https": "http://127.0.0.1:7890"}), \
                mock.patch.object(net, "proxy_alive", return_value=True), \
                mock.patch("curl_cffi.requests.get", side_effect=[OSError("refused"), Resp()]) as get:
            self.assertEqual(net.get_text("https://example.com"), "ok")
        self.assertEqual(get.call_count, 2)
        self.assertIsNone(get.call_args_list[1][1]["proxies"])  # 第二次改为直连


class ImpersonateFallbackTest(unittest.TestCase):
    def setUp(self):
        net._proxy_state.update(checked_at=0.0, ok=True)
        net._good_impersonate.clear()

    def test_403_switches_fingerprint_and_remembers_winner(self):
        class Resp:
            def __init__(self, status, text=""):
                self.status_code, self.text = status, text

        url = "https://linux.do/latest.json"
        with mock.patch.object(net, "_proxies", return_value=None), mock.patch.object(net.time, "sleep") as sleep, \
                mock.patch("curl_cffi.requests.get", side_effect=[Resp(403, "<html>Just a moment"), Resp(200, "ok"), Resp(200, "ok")]) as get:
            self.assertEqual(net.get_text(url, impersonates=("safari18_0", "chrome")), "ok")
            self.assertEqual(net.get_text(url, impersonates=("safari18_0", "chrome")), "ok")
        first, second = [c[1]["impersonate"] for c in get.call_args_list[:2]]
        self.assertEqual((first, second), ("safari18_0", "chrome"))
        self.assertEqual(get.call_args_list[2][1]["impersonate"], "chrome")  # 成功过的指纹下次优先
        self.assertEqual(get.call_count, 3)
        sleep.assert_called_once_with(net.CHALLENGE_PAUSE)  # 换指纹前先等一会儿

    def test_all_fingerprints_blocked_raises_403(self):
        class Resp:
            status_code, text = 403, "Just a moment"

        with mock.patch.object(net, "_proxies", return_value=None), mock.patch.object(net.time, "sleep"), \
                mock.patch("curl_cffi.requests.get", return_value=Resp()) as get:
            with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
                net.get_text("https://linux.do/latest.json", impersonates=("safari18_0", "chrome"))
        self.assertEqual(get.call_count, 2)
        self.assertEqual(net._good_impersonate, {})

    def test_non_403_error_does_not_switch(self):
        class Resp:
            status_code, text = 500, "boom"

        with mock.patch.object(net, "_proxies", return_value=None), \
                mock.patch("curl_cffi.requests.get", return_value=Resp()) as get:
            with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
                net.get_text("https://example.com", impersonates=("safari18_0", "chrome"))
        self.assertEqual(get.call_count, 1)


class DigestAlertTest(unittest.TestCase):
    def test_digest_includes_source_alerts(self):
        store = mock.Mock()
        store.list_unpushed.return_value = []
        alert = {"name": "linuxdo", "fails": 9, "last_error": "HTTP 403", "down_hours": 30.2}
        with mock.patch.object(pipeline.sources, "unhealthy", return_value=[alert]), \
                mock.patch.object(pipeline.notify, "push_all", return_value=True) as push:
            self.assertTrue(pipeline.send_digest({"notify": {}}, store))
        alerts = push.call_args[1]["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertIn("linuxdo", alerts[0])

    def test_digest_skips_when_nothing(self):
        store = mock.Mock()
        store.list_unpushed.return_value = []
        with mock.patch.object(pipeline.sources, "unhealthy", return_value=[]), \
                mock.patch.object(pipeline.notify, "push_all") as push:
            self.assertTrue(pipeline.send_digest({"notify": {}}, store))
        push.assert_not_called()


class RenderAlertTest(unittest.TestCase):
    def test_alert_block_rendered(self):
        from eggs import notify
        text = notify.render_text([], "每日汇总", ["linuxdo 已连续失败 30 小时"])
        self.assertIn("信源异常", text)
        html = notify.render_html([], "每日汇总", ["linuxdo 已连续失败 30 小时"])
        self.assertIn("信源异常", html)


if __name__ == "__main__":
    unittest.main()
