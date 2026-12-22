"""项目级路径、时区与配置加载，供 cli / pipeline / web 共用。"""
import tomllib
from datetime import timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BJ = timezone(timedelta(hours=8))
DEFAULT_CONFIG = ROOT / "config.toml"
LOG_PATH = ROOT / "data" / "monitor.log"


def load_config(path: str | Path = DEFAULT_CONFIG) -> dict:
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    db = cfg.get("paths", {}).get("db", "data/eggs.db")
    if not Path(db).is_absolute():
        cfg.setdefault("paths", {})["db"] = str((ROOT / db).resolve())
    return cfg
