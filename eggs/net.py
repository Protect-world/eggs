import json
import socket
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def _proxies():
    raw = urllib.request.getproxies() or {}
    return {k: v for k, v in raw.items() if k in ("http", "https")} or None


_proxy_state = {"checked_at": 0.0, "ok": True}
CHALLENGE_PAUSE = 2.0  # 遇到 403 验证页后，换指纹重试前的等待秒数
# 各站点最近一次成功的浏览器指纹；Cloudflare 会按指纹决定放行还是下发验证，记住成功的下次先用它
_good_impersonate: dict[str, str] = {}


def _hostport(proxy_url: str):
    try:
        u = urlsplit(proxy_url if "//" in proxy_url else "http://" + proxy_url)
        if not u.hostname:
            return None
        return u.hostname, u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        return None


def proxy_alive(timeout: float = 2.0) -> bool:
    """系统代理配置了但代理软件没开时 TCP 连不通；结果缓存 60 秒，避免每个请求都探测。"""
    proxies = _proxies()
    if not proxies:
        return True
    now = time.monotonic()
    if now - _proxy_state["checked_at"] < 60:
        return _proxy_state["ok"]
    ok = True
    for p in dict.fromkeys(proxies.values()):
        hp = _hostport(p)
        if hp is None:
            continue
        try:
            socket.create_connection(hp, timeout=timeout).close()
        except OSError:
            ok = False
            break
    _proxy_state.update(checked_at=now, ok=ok)
    return ok


def proxy_note() -> str | None:
    """系统代理配置了却连不上时返回提示，供每轮巡检打印一次。"""
    if proxy_alive():
        return None
    return "系统代理不可达（代理软件没开？），本轮改为直连；必须走代理的站点可能失败"


def get_text(url: str, headers: dict | None = None, timeout: int = 20,
             impersonates: tuple[str, ...] = ("chrome",)) -> str:
    """优先用 curl_cffi 伪装浏览器过 Cloudflare；没装该库就退回标准库。
    impersonates 是按顺序尝试的指纹：站点对当前指纹返回 403 时换下一个再试（只换指纹，不处理验证码、不绕登录）。
    代理不可用时自动直连；走代理的请求失败时也会直连重试一次。"""
    try:
        from curl_cffi import requests as creq
    except ImportError:
        creq = None

    proxies = _proxies() if proxy_alive() else None
    if creq is not None:
        host = urlsplit(url).hostname or ""
        order = list(impersonates)
        good = _good_impersonate.get(host)
        if good in order:
            order.remove(good)
            order.insert(0, good)
        status = 0
        for i, imp in enumerate(order):
            try:
                resp = creq.get(url, headers=headers or {}, impersonate=imp, timeout=timeout, proxies=proxies)
            except Exception:
                if proxies is None:
                    raise
                print(f"[net] 代理请求失败，改直连重试：{url}")
                resp = creq.get(url, headers=headers or {}, impersonate=imp, timeout=timeout, proxies=None)
            if resp.status_code < 400:
                _good_impersonate[host] = imp
                return resp.text
            status = resp.status_code
            if status != 403 or i == len(order) - 1:
                break
            # Cloudflare 的挑战有一定随机性，稍等片刻再换指纹重试，成功率高很多
            print(f"[net] {host} 对指纹 {imp} 返回 403，{CHALLENGE_PAUSE:.0f} 秒后换 {order[i + 1]} 重试")
            time.sleep(CHALLENGE_PAUSE)
        raise RuntimeError(f"HTTP {status} {url}")

    req = urllib.request.Request(url, headers={
        "User-Agent": _DEFAULT_UA,
        "Accept-Encoding": "identity",
        **(headers or {}),
    })
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies or {}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError:
        raise  # 站点明确拒绝了，换直连也没用
    except Exception:
        if proxies is None:
            raise
        print(f"[net] 代理请求失败，改直连重试：{url}")
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with direct.open(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")


def get_json(url: str, headers: dict | None = None, timeout: int = 20,
             impersonates: tuple[str, ...] = ("chrome",)):
    merged = {"Accept": "application/json, text/plain, */*", **(headers or {})}
    return json.loads(get_text(url, headers=merged, timeout=timeout, impersonates=impersonates))
