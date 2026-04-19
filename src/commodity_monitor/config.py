from __future__ import annotations

import os
import tomllib
from pathlib import Path

from .models import AppConfig, BaseConfig, CommodityConfig, IMConfig, LarkConfig, ThresholdConfig


def _resolve_path(base_dir: Path, value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = base_dir / path
    return path.resolve()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_str(name: str, default: str) -> str:
    return os.getenv(name, default)


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw is not None else default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw is not None else default


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path).resolve()
    raw = tomllib.loads(config_path.read_text(encoding="utf-8"))

    app = raw.get("app", {})
    thresholds = raw.get("thresholds", {})
    lark = raw.get("lark", {})
    lark_base = lark.get("base", {})
    lark_im = lark.get("im", {})

    commodities = [
        CommodityConfig(
            code=item["code"],
            name=item["name"],
            unit=item["unit"],
            spec=item.get("spec", ""),
            primary_url=item["primary_url"],
            primary_reference_name=item.get("primary_reference_name", item["name"]),
            backup_url=item.get("backup_url"),
            backup_reference_name=item.get("backup_reference_name"),
            enabled=item.get("enabled", True),
        )
        for item in raw.get("commodities", [])
    ]
    if not commodities:
        raise ValueError("配置文件里至少需要一个 [[commodities]] 条目。")

    return AppConfig(
        timezone=_env_str("CM_TIMEZONE", app.get("timezone", "Asia/Shanghai")),
        state_db=_resolve_path(
            config_path.parent,
            _env_str("CM_STATE_DB", app.get("state_db", "data/state.db")),
        ),
        playwright_after_failures=_env_int(
            "CM_PLAYWRIGHT_AFTER_FAILURES",
            int(app.get("playwright_after_failures", 2)),
        ),
        thresholds=ThresholdConfig(
            yellow_daily=_env_float("CM_YELLOW_DAILY", float(thresholds.get("yellow_daily", 3.0))),
            red_daily=_env_float("CM_RED_DAILY", float(thresholds.get("red_daily", 5.0))),
            yellow_5d=_env_float("CM_YELLOW_5D", float(thresholds.get("yellow_5d", 5.0))),
            red_10d=_env_float("CM_RED_10D", float(thresholds.get("red_10d", 8.0))),
            new_high_window=_env_int(
                "CM_NEW_HIGH_WINDOW",
                int(thresholds.get("new_high_window", 60)),
            ),
        ),
        commodities=commodities,
        lark=LarkConfig(
            base=BaseConfig(
                enabled=_env_bool("CM_BASE_ENABLED", bool(lark_base.get("enabled", False))),
                base_token=_env_str("CM_BASE_TOKEN", str(lark_base.get("base_token", ""))),
                base_name=_env_str(
                    "CM_BASE_NAME",
                    str(lark_base.get("base_name", "大宗商品价格监控 Demo")),
                ),
                folder_token=_env_str("CM_BASE_FOLDER_TOKEN", str(lark_base.get("folder_token", ""))),
                create_if_missing=_env_bool(
                    "CM_BASE_CREATE_IF_MISSING",
                    bool(lark_base.get("create_if_missing", False)),
                ),
                identity=_env_str("CM_BASE_IDENTITY", str(lark_base.get("identity", "user"))),
            ),
            im=IMConfig(
                enabled=_env_bool("CM_IM_ENABLED", bool(lark_im.get("enabled", False))),
                chat_id=_env_str("CM_IM_CHAT_ID", str(lark_im.get("chat_id", ""))),
                user_id=_env_str("CM_IM_USER_ID", str(lark_im.get("user_id", ""))),
                identity=_env_str("CM_IM_IDENTITY", str(lark_im.get("identity", "user"))),
            ),
            profile=_env_str("CM_LARK_PROFILE", str(lark.get("profile", ""))),
        ),
    )
