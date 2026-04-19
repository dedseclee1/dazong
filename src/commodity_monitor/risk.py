from __future__ import annotations

from datetime import date

from .models import DailySummary, PriceSnapshot, RiskAssessment, ThresholdConfig


def assess_risk(snapshots: list[PriceSnapshot], thresholds: ThresholdConfig) -> RiskAssessment:
    ordered = sorted(snapshots, key=lambda item: item.quote_date)
    latest = ordered[-1]

    if len(ordered) < 2:
        return _build_non_comparable(latest, "历史有效报价不足 2 个")

    previous = ordered[-2]
    if latest.unit != previous.unit:
        return _build_non_comparable(latest, "单位变化，当前数据不可比")
    if latest.spec != previous.spec:
        return _build_non_comparable(latest, "规格口径变化，当前数据不可比")
    if latest.source_name != previous.source_name:
        return _build_non_comparable(latest, "来源切换，当前数据不可比")

    change_1d = _pct_change(latest.reference_price, previous.reference_price)
    change_5d = _change_at_offset(ordered, 5)
    change_10d = _change_at_offset(ordered, 10)
    new_high_60d = _is_new_high(ordered, thresholds.new_high_window)

    reasons: list[str] = []
    level = "正常"

    if change_1d is not None and change_1d >= thresholds.red_daily:
        reasons.append(f"当日涨幅 {change_1d:.2f}% >= {thresholds.red_daily:.2f}%")
    if change_10d is not None and change_10d >= thresholds.red_10d:
        reasons.append(f"10日涨幅 {change_10d:.2f}% >= {thresholds.red_10d:.2f}%")
    if new_high_60d:
        reasons.append(f"创最近 {thresholds.new_high_window} 日新高")

    if reasons:
        level = "红灯"
    else:
        if change_1d is not None and change_1d >= thresholds.yellow_daily:
            reasons.append(f"当日涨幅 {change_1d:.2f}% >= {thresholds.yellow_daily:.2f}%")
        if change_5d is not None and change_5d >= thresholds.yellow_5d:
            reasons.append(f"5日涨幅 {change_5d:.2f}% >= {thresholds.yellow_5d:.2f}%")
        if reasons:
            level = "黄灯"

    if level == "红灯":
        suggestion = "建议今天确认库存、锁价窗口和替代料可用性。"
    elif level == "黄灯":
        suggestion = "建议跟进供应商报价并准备锁价或提前询盘。"
    else:
        suggestion = "建议继续观察，不额外触发采购动作。"

    return RiskAssessment(
        date=latest.quote_date,
        commodity_code=latest.commodity_code,
        commodity_name=latest.commodity_name,
        risk_level=level,
        latest_price=latest.reference_price,
        change_1d=change_1d,
        change_5d=change_5d,
        change_10d=change_10d,
        trigger_reason="；".join(reasons) if reasons else "无风险触发",
        suggestion=suggestion,
        source_name=latest.source_name,
        source_url=latest.source_url,
        comparable=True,
        comparable_issue="",
        latest_snapshot=latest,
    )


def build_daily_summary(
    run_date: date,
    monitored_count: int,
    assessments: list[RiskAssessment],
    failed_items: list[str],
) -> DailySummary:
    red_items = [item for item in assessments if item.risk_level == "红灯"]
    yellow_items = [item for item in assessments if item.risk_level == "黄灯"]
    focus_items = red_items or yellow_items
    focus_text = "、".join(item.commodity_name for item in focus_items[:3]) or "无"

    ai_summary_parts = [
        f"今日共监控 {monitored_count} 个商品，红灯 {len(red_items)} 个，黄灯 {len(yellow_items)} 个。"
    ]
    if focus_items:
        ai_summary_parts.append(
            "重点关注：" + "；".join(
                f"{item.commodity_name} {item.risk_level}，最新价 {item.latest_price:.2f} {item.latest_snapshot.unit}"
                for item in focus_items[:3]
            )
        )
    if failed_items:
        ai_summary_parts.append("数据缺失：" + "、".join(failed_items))
    ai_summary = " ".join(ai_summary_parts)

    lines = [f"# {run_date.isoformat()} 大宗商品价格监控日报"]
    lines.append(f"- 监控商品数：{monitored_count}")
    lines.append(f"- 红灯：{len(red_items)}")
    lines.append(f"- 黄灯：{len(yellow_items)}")
    if focus_items:
        lines.append("- 重点商品：")
        for item in focus_items:
            lines.append(
                f"  - {item.commodity_name} | {item.risk_level} | 最新价 {item.latest_price:.2f} "
                f"{item.latest_snapshot.unit} | 1日 {_fmt_pct(item.change_1d)} | 5日 {_fmt_pct(item.change_5d)}"
            )
    else:
        lines.append("- 今日没有触发黄灯或红灯。")
    if failed_items:
        lines.append("- 数据缺失：")
        for name in failed_items:
            lines.append(f"  - {name}")

    alert_messages = []
    for item in red_items + yellow_items:
        alert_messages.append(
            "\n".join(
                [
                    f"【{item.risk_level}】{item.commodity_name}",
                    f"日期：{item.date.isoformat()}",
                    f"最新价格：{item.latest_price:.2f} {item.latest_snapshot.unit}",
                    f"1日涨幅：{_fmt_pct(item.change_1d)}",
                    f"5日涨幅：{_fmt_pct(item.change_5d)}",
                    f"10日涨幅：{_fmt_pct(item.change_10d)}",
                    f"触发原因：{item.trigger_reason}",
                    f"建议动作：{item.suggestion}",
                    f"来源：{item.source_name} {item.source_url}",
                ]
            )
        )

    return DailySummary(
        date=run_date,
        monitored_count=monitored_count,
        yellow_count=len(yellow_items),
        red_count=len(red_items),
        focus_commodities=focus_text,
        ai_summary=ai_summary,
        daily_message="\n".join(lines),
        alert_messages=alert_messages,
    )


def _build_non_comparable(latest: PriceSnapshot, reason: str) -> RiskAssessment:
    return RiskAssessment(
        date=latest.quote_date,
        commodity_code=latest.commodity_code,
        commodity_name=latest.commodity_name,
        risk_level="不可比",
        latest_price=latest.reference_price,
        change_1d=None,
        change_5d=None,
        change_10d=None,
        trigger_reason=reason,
        suggestion="建议人工确认口径后再判断风险。",
        source_name=latest.source_name,
        source_url=latest.source_url,
        comparable=False,
        comparable_issue=reason,
        latest_snapshot=latest,
    )


def _pct_change(current: float, previous: float) -> float | None:
    if previous == 0:
        return None
    return ((current - previous) / previous) * 100


def _change_at_offset(snapshots: list[PriceSnapshot], offset: int) -> float | None:
    if len(snapshots) <= offset:
        return None
    current = snapshots[-1].reference_price
    previous = snapshots[-1 - offset].reference_price
    return _pct_change(current, previous)


def _is_new_high(snapshots: list[PriceSnapshot], window: int) -> bool:
    if len(snapshots) < window:
        return False
    recent = snapshots[-window:]
    latest = recent[-1].reference_price
    history = recent[:-1]
    return bool(history) and latest > max(item.reference_price for item in history)


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "N/A"
    return f"{value:.2f}%"
