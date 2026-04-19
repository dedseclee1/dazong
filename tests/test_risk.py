from datetime import date, datetime, timedelta

from commodity_monitor.models import PriceSnapshot, ThresholdConfig
from commodity_monitor.risk import assess_risk


def _snapshot(day_offset: int, price: float, source_name: str = "生意社") -> PriceSnapshot:
    quote_date = date(2026, 4, 17) - timedelta(days=day_offset)
    return PriceSnapshot(
        commodity_code="NI",
        commodity_name="1#镍",
        quote_date=quote_date,
        reference_price=price,
        unit="元/吨",
        source_name=source_name,
        source_url="https://ni.100ppi.com/",
        capture_method="HTTP",
        fetched_at=datetime(2026, 4, 19, 17, 10, 0),
        raw_text=f"{quote_date} {price}",
        spec="生意社参考价: 镍",
    )


def test_yellow_risk_is_triggered_by_5_day_change():
    thresholds = ThresholdConfig(
        yellow_daily=3.0,
        red_daily=5.0,
        yellow_5d=5.0,
        red_10d=8.0,
        new_high_window=60,
    )
    snapshots = [
        _snapshot(7, 135000.0),
        _snapshot(6, 135333.33),
        _snapshot(4, 135016.67),
        _snapshot(3, 138883.33),
        _snapshot(2, 142783.33),
        _snapshot(1, 142900.0),
        _snapshot(0, 144000.0),
    ]

    assessment = assess_risk(snapshots, thresholds)

    assert assessment.risk_level == "黄灯"
    assert assessment.change_5d is not None
    assert assessment.change_5d > 5.0


def test_source_switch_marks_snapshot_as_non_comparable():
    thresholds = ThresholdConfig(
        yellow_daily=3.0,
        red_daily=5.0,
        yellow_5d=5.0,
        red_10d=8.0,
        new_high_window=60,
    )
    snapshots = [
        _snapshot(1, 142900.0, source_name="生意社"),
        _snapshot(0, 144400.0, source_name="长江有色"),
    ]

    assessment = assess_risk(snapshots, thresholds)

    assert assessment.risk_level == "不可比"
    assert "来源切换" in assessment.trigger_reason

