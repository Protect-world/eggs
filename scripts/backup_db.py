"""eggs 数据库每日备份：sqlite 在线备份 API，保留最近 KEEP 份。服务器上由 cron 调用。"""
import glob
import os
import sqlite3
from datetime import datetime

SRC = os.environ.get("EGG_DB", "/opt/eggs/data/eggs.db")
DST_DIR = os.environ.get("EGG_BACKUP_DIR", "/opt/backups")
KEEP = 14

os.makedirs(DST_DIR, exist_ok=True)
dst = os.path.join(DST_DIR, f"eggs-{datetime.now():%Y%m%d-%H%M}.db")
src = sqlite3.connect(SRC)
dst_conn = sqlite3.connect(dst)
with dst_conn:
    src.backup(dst_conn)
src.close()
dst_conn.close()
os.chmod(dst, 0o600)
old = sorted(glob.glob(os.path.join(DST_DIR, "eggs-*.db")))[:-KEEP]
for f in old:
    os.remove(f)
print(f"backup ok: {dst} (pruned {len(old)})")
