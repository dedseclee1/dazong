from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path


@dataclass(frozen=True)
class CommodityConfig:
    code: str
    name: str
    unit: str
    spec: str
    primary_url: str
    primary_reference_name: str
    backup_url: str | None = None
    backup_reference_name: str | None = None
    enabled: bool = True


@dataclass(frozen=True)
class ThresholdConfig:
    yellow_daily: float
    red_daily: float
    yellow_5d: float
    red_10d: float
    new_high_window: int


@dataclass(frozen=True)
class BaseConfig:
    enabled: bool = False
    base_token: str = ""
    base_name: str = "大宗商品价格监控 Demo"
    folder_token: str = ""
    create_if_missing: bool = False
    identity: str = "user"


@dataclass(frozen=True)
class IMConfig:
    enabled: bool = False
    chat_id: str = ""
    user_id: str = ""
    identity: str = "user"


@dataclass(frozen=True)
class LarkConfig:
    base: BaseConfig = field(default_factory=BaseConfig)
    im: IMConfig = field(default_factory=IMConfig)
    profile: str = ""


@dataclass(frozen=True)
class AppConfig:
    timezone: str
    state_db: Path
    playwright_after_failures: int
    thresholds: ThresholdConfig
    commodities: list[CommodityConfig]
    lark: LarkConfig


@dataclass(frozen=True)
class FetchResult:
    html: str
    url: str
    method: str
    challenge_solved: bool = False


@dataclass(frozen=True)
class PriceSnapshot:
    commodity_code: str
    commodity_name: str
    quote_date: date
    reference_price: float
    unit: str
    source_name: str
    source_url: str
    capture_method: str
    fetched_at: datetime
    raw_text: str
    spec: str


@dataclass(frozen=True)
class CollectionLogItem:
    batch_id: str
    commodity_name: str
    status: str
    failure_reason: str
    switched_to_backup: bool


@dataclass(frozen=True)
class CommodityCollectionResult:
    commodity: CommodityConfig
    snapshots: list[PriceSnapshot]
    latest_snapshot: PriceSnapshot | None
    logs: list[CollectionLogItem]
    used_backup: bool = False
    parser_used: str = ""
    failure_reason: str = ""


@dataclass(frozen=True)
class RiskAssessment:
    date: date
    commodity_code: str
    commodity_name: str
    risk_level: str
    latest_price: float
    change_1d: float | None
    change_5d: float | None
    change_10d: float | None
    trigger_reason: str
    suggestion: str
    source_name: str
    source_url: str
    comparable: bool
    comparable_issue: str
    latest_snapshot: PriceSnapshot


@dataclass(frozen=True)
class DailySummary:
    date: date
    monitored_count: int
    yellow_count: int
    red_count: int
    focus_commodities: str
    ai_summary: str
    daily_message: str
    alert_messages: list[str]
