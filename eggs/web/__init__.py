"""本地 Web 面板：只监听 127.0.0.1，看库内鸡蛋与信源健康，手动触发巡检、标记已领/忽略、看日志。

常驻模式（run）后台起线程；也可单独 `python -m eggs web` 运行。页面模板在同目录 page.html。
"""
import contextlib
import json
import sys
import threading
from datetime import datetime
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .. import sources
from ..config import BJ, LOG_PATH
from ..kinds import KINDS
from ..pipeline import CYCLE_LOCK, run_cycle


class _Capture:
    """把 run_cycle 的输出同时写到原 stdout（run 模式下会进 monitor.log）和缓冲区，供接口返回。"""

    def __init__(self, real):
        self._real = real
        self.parts: list[str] = []

    def write(self, s):
        self.parts.append(s)
        if self._real is not None:
            self._real.write(s)

    def flush(self):
        if self._real is not None:
            self._real.flush()


def tail_log(path: Path, lines: int = 200) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]


def _bj(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).astimezone(BJ).strftime("%m-%d %H:%M")
    except ValueError:
        return iso


class Handler(BaseHTTPRequestHandler):
    def __init__(self, cfg: dict, store, *args, **kwargs):
        self.cfg = cfg
        self.store = store
        super().__init__(*args, **kwargs)

    def log_message(self, fmt, *args):  # 不把每个请求都写进 monitor.log
        pass

    def _send(self, status: int, body: str, ctype: str = "application/json; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, status: int = 200):
        self._send(status, json.dumps(obj, ensure_ascii=False))

    def do_GET(self):
        url = urlsplit(self.path)
        qs = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/":
                return self._send(200, PAGE.replace("__KIND_OPTIONS__", "".join(f"<option>{k}</option>" for k in KINDS)),
                                  "text/html; charset=utf-8")
            if url.path == "/api/deals":
                return self._json(self.store.list(
                    qs.get("state", "active"), qs.get("source") or None, qs.get("q") or None, int(qs.get("limit", 200)),
                    kind=qs.get("kind") or None))
            if url.path == "/api/health":
                return self._json(self.health())
            if url.path == "/api/run":
                return self.run_now()
            if url.path == "/api/mark":
                key, state = qs.get("promo_key", ""), qs.get("state", "")
                if not key or state not in ("dismissed", "active"):
                    return self._json({"error": "promo_key 必填，state 只能是 dismissed 或 active"}, 400)
                self.store.set_state(key, state)
                return self._json({"ok": True, "promo_key": key, "state": state})
            if url.path == "/api/logs":
                return self._json({"lines": tail_log(LOG_PATH, min(int(qs.get("lines", 200)), 2000))})
            return self._json({"error": "not found"}, 404)
        except Exception as exc:  # noqa: BLE001 单个接口异常不能拖垮服务
            return self._json({"error": repr(exc)}, 500)

    def health(self) -> dict:
        running = not CYCLE_LOCK.acquire(blocking=False)
        if not running:
            CYCLE_LOCK.release()
        return {
            "sources": sources.health(),
            "counts": self.store.count_by_state(),
            "last_run_at": self.store.meta_get("last_run_at"),
            "last_digest": self.store.meta_get("last_digest"),
            "running": running,
        }

    def run_now(self):
        if not CYCLE_LOCK.acquire(blocking=False):
            return self._json({"error": "巡检进行中，请稍候再试"}, 409)
        try:
            cap = _Capture(sys.stdout)
            with contextlib.redirect_stdout(cap):
                pushed = run_cycle(self.cfg, self.store)
            return self._json({"ok": True, "pushed": pushed, "output": "".join(cap.parts)[-8000:]})
        except Exception as exc:  # noqa: BLE001
            return self._json({"error": repr(exc)}, 500)
        finally:
            CYCLE_LOCK.release()


def serve(cfg: dict, store, port: int | None = None) -> ThreadingHTTPServer:
    port = int(port) if port is not None else int((cfg.get("web") or {}).get("port", 8787))
    httpd = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, cfg, store))
    print(f"[web] 本地面板 http://127.0.0.1:{port}/")
    return httpd


def start_background(cfg: dict, store):
    """常驻模式下后台起服务；端口被占等失败只记日志，不影响巡检。"""
    try:
        httpd = serve(cfg, store)
    except OSError as exc:
        print(f"[warn] 本地面板启动失败（端口被占用？）：{exc!r}")
        return None
    threading.Thread(target=httpd.serve_forever, daemon=True, name="eggs-web").start()
    return httpd


# 面板为零依赖单文件：字体只用系统自带（标题衬线、正文无衬线、日志等宽），离线可用；跟随系统深浅色
PAGE = (Path(__file__).with_name("page.html")).read_text(encoding="utf-8")

