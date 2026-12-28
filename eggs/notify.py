import json
import os
import smtplib
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr
from html import escape as esc

from .kinds import display_kind

BJ_OFFSET_HOURS = 8


def apply_email_cfg(cfg: dict, store) -> dict:
    """面板"邮件配置"优先于 config.toml：meta 里每行 = 邮箱+授权码，第一行作发件账号，全部行都是收件人。"""
    raw = store.meta_get("email_cfg") if store else None
    if not raw:
        return cfg
    try:
        rows = [r for r in json.loads(raw) if isinstance(r, dict) and r.get("email")]
    except (json.JSONDecodeError, TypeError):
        return cfg
    if not rows:
        return cfg
    import copy
    cfg = copy.deepcopy(cfg)
    em = cfg.setdefault("notify", {}).setdefault("email", {})
    em["enabled"] = True
    em["user"] = rows[0]["email"]
    em["password"] = rows[0].get("pass") or em.get("password", "")
    em["to"] = [r["email"] for r in rows]
    return cfg


def render_text(items, kind: str, alerts=None) -> str:
    lines = [f"鸡蛋 · {kind}（{len(items)} 条）", ""]
    for d in items:
        lines += [
            f"【{d.platform}】{d.title}",
            f"  类型：{display_kind(d.kind)}　可信度：{d.confidence}",
            f"  鸡蛋内容：{d.benefit}",
            f"  领取条件：{d.condition}",
            f"  截止日期：{d.deadline or '长期/未标注'}",
            f"  链接：{d.url}",
            "",
        ]
    if alerts:
        lines += ["⚠ 信源异常（连续失败超 24 小时）：", *[f"  - {a}" for a in alerts], ""]
    lines.append("—— 鸡蛋监控自动发出，只收录带链接、有明确免费内容的条目")
    return "\n".join(lines)


def render_html(items, kind: str, alerts=None) -> str:
    cards = []
    for d in items:
        cards.append(f"""
        <div style="border:1px solid #e5e7eb;border-radius:8px;padding:12px 14px;margin:0 0 12px;">
          <div style="font-size:15px;font-weight:600;margin-bottom:6px;">{esc(d.platform)} · {esc(d.title)}
            <span style="font-size:12px;font-weight:400;color:#1d4ed8;background:#dbeafe;border-radius:4px;padding:1px 6px;margin-left:6px;">{esc(display_kind(d.kind))}</span></div>
          <div style="font-size:13px;line-height:1.7;color:#111827;">
            <div><b>鸡蛋内容：</b>{esc(d.benefit)}</div>
            <div><b>领取条件：</b>{esc(d.condition)}</div>
            <div><b>截止日期：</b>{esc(d.deadline or '长期/未标注')}　<b>可信度：</b>{esc(d.confidence)}</div>
            <div><a href="{esc(d.url)}" style="color:#2563eb;word-break:break-all;">{esc(d.url)}</a></div>
          </div>
        </div>""")
    alert_block = ""
    if alerts:
        rows = "".join(f'<div style="margin-top:4px;">⚠ {esc(a)}</div>' for a in alerts)
        alert_block = (
            '<div style="border:1px solid #fca5a5;background:#fef2f2;border-radius:8px;'
            'padding:10px 14px;margin:0 0 12px;color:#991b1b;font-size:13px;line-height:1.7;">'
            f'<b>信源异常（连续失败超 24 小时）</b>{rows}</div>'
        )
    return f"""<div style="font-family:-apple-system,'Segoe UI','Microsoft YaHei',sans-serif;max-width:680px;">
      <div style="font-size:16px;font-weight:600;margin-bottom:12px;">鸡蛋 · {esc(kind)}（{len(items)} 条）</div>
      {''.join(cards)}
      {alert_block}
      <div style="font-size:12px;color:#6b7280;">鸡蛋监控自动发出 · 只收录带链接、有明确免费内容的条目</div>
    </div>"""


def send_email(cfg: dict, items, kind: str, now, alerts=None) -> bool:
    ec = (cfg.get("notify") or {}).get("email") or {}
    if not ec.get("enabled"):
        return False
    password = os.environ.get(ec.get("password_env", "EGG_SMTP_PASSWORD"), "") or ec.get("password", "")
    if not password:
        print("[warn] 邮件已启用但没拿到授权码（环境变量未设置），跳过发信")
        return False

    msg = EmailMessage()
    subject = f"[鸡蛋] {kind} · {len(items)} 条"
    if alerts:
        subject += f" · 信源异常 {len(alerts)}"
    msg["Subject"] = f"{subject} · {now.strftime('%m-%d %H:%M')}"
    msg["From"] = formataddr(("鸡蛋监控", ec["user"]))
    msg["To"] = ", ".join(ec["to"])
    msg.set_content(render_text(items, kind, alerts))
    msg.add_alternative(render_html(items, kind, alerts), subtype="html")
    with smtplib.SMTP_SSL(ec["host"], int(ec.get("port", 465)), timeout=25) as smtp:
        smtp.login(ec["user"], password)
        smtp.send_message(msg)
    print(f"[push] 邮件已发 {len(items)} 条 -> {', '.join(ec['to'])}")
    return True


def send_wecom(cfg: dict, items, kind: str, alerts=None) -> bool:
    wc = (cfg.get("notify") or {}).get("wecom") or {}
    if not wc.get("enabled") or not wc.get("webhook"):
        return False
    lines = [f"### 鸡蛋 · {kind}（{len(items)} 条）"]
    for d in items[:8]:
        brief = d.benefit if len(d.benefit) <= 80 else d.benefit[:80] + "…"
        lines.append(
            f"> **{d.platform}**｜{d.title}\n> 类型：{display_kind(d.kind)}｜{brief}\n"
            f"> 截止：{d.deadline or '长期'}｜[查看]({d.url})"
        )
    if len(items) > 8:
        lines.append(f"> 其余 {len(items) - 8} 条见邮件")
    if alerts:
        lines.append("⚠ **信源异常（连续失败超 24 小时）**")
        lines += [f"> ⚠ {a}" for a in alerts]
    body = json.dumps({"msgtype": "markdown", "markdown": {"content": "\n".join(lines)}}).encode("utf-8")
    req = urllib.request.Request(wc["webhook"], data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read()
    print(f"[push] 企微机器人已发 {len(items)} 条")
    return True


def push_all(cfg: dict, items, kind: str, now, alerts=None) -> bool:
    """把同一批条目发到所有启用通道；只要有一个通道成功就算送达。alerts 为信源健康告警，可单独发。"""
    sent = False
    if send_email(cfg, items, kind, now, alerts):
        sent = True
    if send_wecom(cfg, items, kind, alerts):
        sent = True
    if not sent:
        print(f"[warn] 没有可用推送通道，{len(items)} 条待推条目留到下轮：")
        for d in items:
            print(f"        - {d.platform}｜{d.title}")
    return sent
