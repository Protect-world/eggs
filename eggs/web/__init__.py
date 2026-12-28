"""本地 Web 面板：只监听 127.0.0.1，看库内鸡蛋与信源健康，手动触发巡检、标记已领/忽略、看日志。

常驻模式（run）后台起线程；也可单独 `python -m eggs web` 运行。页面模板在同目录 page.html。
"""
import contextlib
import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .. import notify, sources
from ..config import BJ, LOG_PATH
from ..kinds import KINDS
from ..models import Deal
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

    def _send(self, status: int, body: str, ctype: str = "application/json; charset=utf-8", extra_headers=()):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra_headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _token(self) -> str:
        return str((self.cfg.get("web") or {}).get("token") or "")

    def _authorized(self, qs: dict) -> bool:
        """token 走查询参数或 Cookie 均可；未配置 token 时（本机模式）直接放行。"""
        want = self._token()
        if not want:
            return True
        if qs.get("token") == want:
            return True
        from http.cookies import SimpleCookie
        ck = SimpleCookie(self.headers.get("Cookie", ""))
        return ck.get("eggs_token") is not None and ck["eggs_token"].value == want

    def _json(self, obj, status: int = 200):
        self._send(status, json.dumps(obj, ensure_ascii=False))

    def do_GET(self):
        url = urlsplit(self.path)
        qs = {k: v[0] for k, v in parse_qs(url.query).items()}
        if not self._authorized(qs):
            return self._send(401, "401 未授权：请在地址后带上 ?token=访问令牌", "text/plain; charset=utf-8")
        try:
            if url.path == "/":
                page = PAGE.replace("__KIND_OPTIONS__", "".join(f"<option>{k}</option>" for k in KINDS))
                headers = [("Set-Cookie", f"eggs_token={self._token()}; Path=/; SameSite=Lax")] if self._token() else []
                return self._send(200, page, "text/html; charset=utf-8", headers)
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
            if url.path == "/api/source":
                name = qs.get("name", "")
                if name not in sources.SOURCES:
                    return self._json({"error": f"未知信源：{name}"}, 400)
                off = {n for n in (self.store.meta_get("sources_off") or "").split(",") if n}
                if qs.get("enabled", "1") in ("0", "false"):
                    off.add(name)
                else:
                    off.discard(name)
                self.store.meta_set("sources_off", ",".join(sorted(off)))
                print(f"[off] 面板{'关闭' if name in off else '开启'}了 {name} 的巡检")
                return self._json({"ok": True, "disabled": sorted(off)})
            if url.path == "/api/logs":
                return self._json({"lines": tail_log(LOG_PATH, min(int(qs.get("lines", 200)), 2000))})
            if url.path == "/api/email":
                return self._json(self.email_view())
            return self._json({"error": "not found"}, 404)
        except Exception as exc:  # noqa: BLE001 单个接口异常不能拖垮服务
            return self._json({"error": repr(exc)}, 500)

    def email_view(self) -> dict:
        """当前生效的邮件行：库里存过就用库里的，否则从 config.toml 推导（授权码不回显，只回是否已设置）。"""
        raw = self.store.meta_get("email_cfg")
        rows = []
        if raw:
            try:
                rows = json.loads(raw)
            except json.JSONDecodeError:
                rows = []
        if not rows:
            em = (self.cfg.get("notify") or {}).get("email") or {}
            seen = []
            for e in [em.get("user", "")] + list(em.get("to") or []):
                if e and e not in seen:
                    seen.append(e)
            rows = [{"email": e, "pass": ""} for e in seen]
        return {"rows": [{"email": r.get("email", ""), "has_pass": bool(r.get("pass"))} for r in rows if r.get("email")],
                "managed": bool(raw)}

    def save_email(self, body: bytes):
        try:
            incoming = json.loads(body).get("rows", [])
        except (json.JSONDecodeError, AttributeError):
            return self._json({"error": "body 需为 {rows:[{email,pass}]}"}, 400)
        old = {}
        try:
            for r in json.loads(self.store.meta_get("email_cfg") or "[]"):
                if r.get("email"):
                    old[r["email"]] = r.get("pass", "")
        except json.JSONDecodeError:
            pass
        em_cfg = (self.cfg.get("notify") or {}).get("email") or {}
        if not old.get(em_cfg.get("user", "")) and em_cfg.get("user"):
            import os
            old[em_cfg["user"]] = os.environ.get(em_cfg.get("password_env", "EGG_SMTP_PASSWORD"), "") or em_cfg.get("password", "")
        rows, seen = [], set()
        for r in incoming:
            email = str(r.get("email", "")).strip()
            if not email or "@" not in email or email in seen:
                continue
            seen.add(email)
            pw = str(r.get("pass", "")).strip() or old.get(email, "")
            rows.append({"email": email, "pass": pw})
        if not rows:
            return self._json({"error": "至少需要一个有效邮箱"}, 400)
        self.store.meta_set("email_cfg", json.dumps(rows, ensure_ascii=False))
        print(f"[email] 面板更新邮件配置：发件 {rows[0]['email']}，收件 {len(rows)} 个")
        return self._json({"ok": True, "rows": self.email_view()["rows"]})

    def test_email(self):
        cfg = notify.apply_email_cfg(self.cfg, self.store)
        try:
            ok = notify.send_email(cfg, [], "配置测试（收到即通）", datetime.now(BJ))
            return self._json({"ok": ok, "msg": "已发送，请查收" if ok else "发送失败：检查授权码/SMTP 设置"})
        except Exception as exc:  # noqa: BLE001
            return self._json({"ok": False, "msg": f"发送失败：{exc!r}"})

    def do_POST(self):
        """POST /api/ingest：本机桥接推送；/api/email 保存邮件配置；/api/email/test 发测试邮件。"""
        url = urlsplit(self.path)
        qs = {k: v[0] for k, v in parse_qs(url.query).items()}
        if not self._authorized(qs):
            return self._json({"error": "未授权"}, 401)
        if url.path == "/api/email/test":
            return self.test_email()
        if url.path not in ("/api/ingest", "/api/email"):
            return self._json({"error": "not found"}, 404)
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n > 1024 * 1024:
                return self._json({"error": "body 过大"}, 413)
            body = self.rfile.read(n)
            if url.path == "/api/email":
                return self.save_email(body)
            items = json.loads(body)
            if not isinstance(items, list):
                return self._json({"error": "body 需为 JSON 数组"}, 400)
            now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
            saved = 0
            for it in items:
                deal = Deal(**{k: str(it.get(k) or "") for k in
                               ("source", "platform", "title", "benefit", "condition", "deadline", "url", "confidence", "kind", "promo_key")})
                if not deal.promo_key or not deal.url:
                    continue
                self.store.save(deal, state="active", now_iso=now_iso)
                saved += 1
            print(f"[ingest] 收到 {len(items)} 条，入库 {saved} 条（来源 {sorted({str(i.get('source')) for i in items})}）")
            return self._json({"ok": True, "saved": saved})
        except Exception as exc:  # noqa: BLE001
            return self._json({"error": repr(exc)}, 500)

    def health(self) -> dict:
        running = not CYCLE_LOCK.acquire(blocking=False)
        if not running:
            CYCLE_LOCK.release()
        src_cfg = self.cfg.get("sources") or {}
        # 今日已推送条数：与 pipeline 的每日额度同口径，按北京时间自然日
        day_start = datetime.now(BJ).replace(hour=0, minute=0, second=0, microsecond=0)
        return {
            "sources": sources.health(),
            "configured": [n for n in sources.SOURCES if (src_cfg.get(n) or {}).get("enabled", False)],
            "disabled": sorted(n for n in (self.store.meta_get("sources_off") or "").split(",") if n),
            "counts": self.store.count_by_state(),
            "pushed_today": self.store.pushed_between(
                day_start.astimezone(timezone.utc).isoformat(timespec="seconds"),
                (day_start + timedelta(days=1)).astimezone(timezone.utc).isoformat(timespec="seconds")),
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
    web_cfg = cfg.get("web") or {}
    port = int(port) if port is not None else int(web_cfg.get("port", 8787))
    host = str(web_cfg.get("host", "127.0.0.1"))
    httpd = ThreadingHTTPServer((host, port), partial(Handler, cfg, store))
    shown = "本机" if host == "127.0.0.1" else host
    print(f"[web] 本地面板 http://127.0.0.1:{port}/（监听 {shown}{'，需 token 访问' if web_cfg.get('token') else ''}）")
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

