import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS deals (
    promo_key     TEXT PRIMARY KEY,
    source        TEXT NOT NULL,
    platform      TEXT NOT NULL,
    title         TEXT NOT NULL,
    benefit       TEXT NOT NULL,
    condition     TEXT NOT NULL,
    deadline      TEXT NOT NULL,
    url           TEXT NOT NULL,
    confidence    TEXT NOT NULL,
    kind          TEXT NOT NULL DEFAULT '', -- 类型：官方免费 / 活动福利 / 会员附赠 / 中转站 / 共享 Key / 其他渠道
    state         TEXT NOT NULL,          -- active / expired / dismissed（用户手动标记已领或忽略）
    first_seen    TEXT NOT NULL,          -- UTC ISO
    last_seen     TEXT NOT NULL,
    notified_at   TEXT,                   -- 已推送时间，NULL 表示待推
    pushed_count  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_deals_source ON deals(source);
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
"""


class Store:
    def __init__(self, db_path: str | Path):
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # 巡检主线程与本地 Web 线程共用一个连接，靠锁串行化
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self.conn.executescript(SCHEMA)
            # 老库升级：kind 列是后加的
            if "kind" not in {r["name"] for r in self.conn.execute("PRAGMA table_info(deals)")}:
                self.conn.execute("ALTER TABLE deals ADD COLUMN kind TEXT NOT NULL DEFAULT ''")
            self.conn.commit()

    def close(self):
        with self._lock:
            self.conn.close()

    def get(self, promo_key: str):
        with self._lock:
            row = self.conn.execute("SELECT * FROM deals WHERE promo_key = ?", (promo_key,)).fetchone()
            return dict(row) if row else None

    def count_source(self, source: str) -> int:
        with self._lock:
            return self.conn.execute("SELECT COUNT(*) FROM deals WHERE source = ?", (source,)).fetchone()[0]

    def save(self, deal, state: str, now_iso: str, notified_at: str | None = None):
        """插入或更新内容字段；已存在的记录保留 first_seen / notified_at / pushed_count / dismissed。"""
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO deals (promo_key, source, platform, title, benefit, condition, deadline,
                                   url, confidence, kind, state, first_seen, last_seen, notified_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(promo_key) DO UPDATE SET
                    platform    = excluded.platform,
                    title       = excluded.title,
                    benefit     = excluded.benefit,
                    condition   = excluded.condition,
                    deadline    = excluded.deadline,
                    url         = excluded.url,
                    confidence  = excluded.confidence,
                    kind        = excluded.kind,
                    state       = CASE WHEN deals.state = 'dismissed' THEN 'dismissed' ELSE excluded.state END,
                    last_seen   = excluded.last_seen
                """,
                (deal.promo_key, deal.source, deal.platform, deal.title, deal.benefit, deal.condition,
                 deal.deadline, deal.url, deal.confidence, getattr(deal, "kind", "") or "", state, now_iso, now_iso,
                 notified_at),
            )
            self.conn.commit()

    def set_confidence(self, promo_key: str, confidence: str):
        """只更新可信度，不动状态（补推积压条目时不能把 expired 改回 active）。"""
        with self._lock:
            self.conn.execute("UPDATE deals SET confidence = ? WHERE promo_key = ?", (confidence, promo_key))
            self.conn.commit()

    def set_state(self, promo_key: str, state: str):
        """用户在本地面板手动标记：dismissed（已领/忽略）或恢复 active。"""
        with self._lock:
            self.conn.execute("UPDATE deals SET state = ? WHERE promo_key = ?", (state, promo_key))
            self.conn.commit()

    def mark_pushed(self, keys: list[str], now_iso: str):
        if not keys:
            return
        with self._lock:
            self.conn.executemany(
                "UPDATE deals SET notified_at = ?, pushed_count = pushed_count + 1 WHERE promo_key = ?",
                [(now_iso, k) for k in keys],
            )
            self.conn.commit()

    def requeue(self, keys: list[str]):
        """非紧急的变更条目清掉 notified_at，回到待推队列，等日报统一发（pushed_count 保留）。"""
        if not keys:
            return
        with self._lock:
            self.conn.executemany(
                "UPDATE deals SET notified_at = NULL WHERE promo_key = ?", [(k,) for k in keys]
            )
            self.conn.commit()

    def pushed_between(self, start_iso: str, end_iso: str) -> int:
        with self._lock:
            # pushed_count > 0 才算真正推送过；首次建基线的 notified_at 不该占每日额度
            return self.conn.execute(
                "SELECT COUNT(*) FROM deals WHERE notified_at >= ? AND notified_at < ? AND pushed_count > 0",
                (start_iso, end_iso),
            ).fetchone()[0]

    def expire_stale(self, cutoff_iso: str, today: str) -> int:
        """超过 cutoff 没再被抓到、或已过截止日的条目标记 expired；源再次抓到会自动恢复 active。"""
        with self._lock:
            cur = self.conn.execute(
                "UPDATE deals SET state = 'expired' WHERE state = 'active' "
                "AND (last_seen < ? OR (deadline NOT IN ('', '长期') AND deadline < ?))",
                (cutoff_iso, today),
            )
            self.conn.commit()
            return cur.rowcount

    def purge(self, before_iso: str, deadline_before: str) -> int:
        """第二层清理：直接删除，防止库无限变大。
        - 非 dismissed 且超过 before_iso 没再被抓到的条目；
        - 截止日早于 deadline_before 的条目（无论状态，含用户已标记的）。
        用户标记 dismissed 且未过截止日的条目保留：源若仍在列出，删掉会被当成新鸡蛋重复推送。"""
        with self._lock:
            cur = self.conn.execute(
                "DELETE FROM deals WHERE (state != 'dismissed' AND last_seen < ?) "
                "OR (deadline NOT IN ('', '长期') AND deadline < ?)",
                (before_iso, deadline_before),
            )
            self.conn.commit()
            return cur.rowcount

    def recent(self, since_iso: str):
        """近期出现过的条目（不含用户手动忽略的），供日报与 dump 使用。"""
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM deals WHERE last_seen >= ? AND state != 'dismissed' "
                "ORDER BY (deadline = '') , deadline, first_seen DESC",
                (since_iso,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list(self, state: str = "active", source: str | None = None, q: str | None = None, limit: int = 200,
             kind: str | None = None):
        """本地面板列表：按状态/来源/类型/关键词筛选。state 传 'all' 不过滤；kind '未标注' 包含空值。"""
        with self._lock:
            sql, args = "SELECT * FROM deals WHERE 1=1", []
            if state and state != "all":
                sql += " AND state = ?"
                args.append(state)
            if source:
                sql += " AND source = ?"
                args.append(source)
            if kind:
                if kind == "未标注":
                    sql += " AND (kind = '' OR kind = ?)"
                else:
                    sql += " AND kind = ?"
                args.append(kind)
            if q:
                like = f"%{q}%"
                sql += " AND (title LIKE ? OR platform LIKE ? OR benefit LIKE ?)"
                args += [like, like, like]
            sql += " ORDER BY (deadline = ''), deadline, first_seen DESC LIMIT ?"
            args.append(int(limit))
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def count_by_state(self) -> dict:
        with self._lock:
            return {r["state"]: r["n"] for r in self.conn.execute("SELECT state, COUNT(*) AS n FROM deals GROUP BY state")}

    def list_unpushed(self):
        """生效中但从未推送成功的条目（源暂时抓不到也能补推，如迁移遗留或信源临时故障）。"""
        with self._lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM deals WHERE state = 'active' AND notified_at IS NULL")]

    def meta_get(self, k: str) -> str | None:
        with self._lock:
            row = self.conn.execute("SELECT v FROM meta WHERE k = ?", (k,)).fetchone()
            return row["v"] if row else None

    def meta_set(self, k: str, v: str):
        with self._lock:
            self.conn.execute(
                "INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
                (k, v),
            )
            self.conn.commit()
