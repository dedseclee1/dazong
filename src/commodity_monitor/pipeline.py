from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from .collectors.ccmn import CCMNCollector
from .collectors.sunsirs import SunsirsCollector
from .config import load_config
from .http_fetchers import FetchError, HTTPFetcher, PlaywrightFetcher
from .lark_cli import LarkCLI
from .models import AppConfig, CollectionLogItem, CommodityCollectionResult, DailySummary, PriceSnapshot
from .risk import assess_risk, build_daily_summary
from .state import StateStore


class MonitorPipeline:
    def __init__(
        self,
        config: AppConfig,
        *,
        allow_playwright: bool = False,
        disable_lark: bool = False,
    ):
        self.config = config
        self.allow_playwright = allow_playwright
        self.disable_lark = disable_lark
        self.store = StateStore(config.state_db)
        self.http_fetcher = HTTPFetcher()
        self.playwright_fetcher = PlaywrightFetcher() if allow_playwright else None
        self.sunsirs = SunsirsCollector()
        self.ccmn = CCMNCollector()
        self.lark = LarkCLI(profile=config.lark.profile)

    @classmethod
    def from_config_file(
        cls,
        path: str,
        *,
        allow_playwright: bool = False,
        disable_lark: bool = False,
    ) -> "MonitorPipeline":
        return cls(
            load_config(path),
            allow_playwright=allow_playwright,
            disable_lark=disable_lark,
        )

    def bootstrap_base(self) -> str:
        if self.disable_lark or not self.config.lark.base.enabled:
            raise RuntimeError("当前配置未启用飞书 Base。")
        base_token = self.lark.ensure_base(self.config)
        self.lark.ensure_tables(base_token, self.config.lark.base.identity)
        self._hydrate_state_from_base(base_token)
        self._seed_master_data(base_token)
        self._seed_risk_rules(base_token)
        return base_token

    def run(self) -> DailySummary:
        now = datetime.now(ZoneInfo(self.config.timezone))
        batch_id = now.strftime("%Y%m%d%H%M%S")
        base_token = ""

        if not self.disable_lark and self.config.lark.base.enabled:
            base_token = self.lark.ensure_base(self.config)
            self.lark.ensure_tables(base_token, self.config.lark.base.identity)
            self._seed_master_data(base_token)
            self._seed_risk_rules(base_token)
            self._hydrate_state_from_base(base_token)

        results = [self._collect_commodity(item, batch_id, now) for item in self.config.commodities if item.enabled]

        assessments = []
        for commodity in [item for item in self.config.commodities if item.enabled]:
            history = self.store.list_snapshots(commodity.code, limit=max(120, self.config.thresholds.new_high_window + 5))
            if history:
                assessments.append(assess_risk(history, self.config.thresholds))

        failed_items = [item.commodity.name for item in results if not item.latest_snapshot]
        summary = build_daily_summary(
            run_date=now.date(),
            monitored_count=len([item for item in self.config.commodities if item.enabled]),
            assessments=assessments,
            failed_items=failed_items,
        )

        if not self.disable_lark and self.config.lark.base.enabled:
            self._sync_results(base_token, results, assessments, summary)

        if not self.disable_lark and self.config.lark.im.enabled:
            self._send_messages(assessments, summary, now)

        return summary

    def _collect_commodity(self, commodity, batch_id: str, now: datetime) -> CommodityCollectionResult:
        logs: list[CollectionLogItem] = []
        primary_key = f"primary:{commodity.code}"
        backup_key = f"backup:{commodity.code}"
        today = now.date()

        try:
            fetch_result = self.http_fetcher.fetch(commodity.primary_url)
            snapshots, parser_used = self.sunsirs.collect(commodity, fetch_result, today, now)
            self.store.reset_failure(primary_key)
            for snapshot in snapshots:
                self.store.upsert_snapshot(snapshot)
            logs.append(CollectionLogItem(batch_id, commodity.name, "成功", "", False))
            return CommodityCollectionResult(
                commodity=commodity,
                snapshots=snapshots,
                latest_snapshot=max(snapshots, key=lambda item: item.quote_date),
                logs=logs,
                used_backup=False,
                parser_used=parser_used,
            )
        except Exception as exc:
            primary_error = str(exc)
            failure_count = self.store.increment_failure(primary_key, primary_error)

        if (
            self.allow_playwright
            and self.playwright_fetcher is not None
            and failure_count >= self.config.playwright_after_failures
        ):
            try:
                fetch_result = self.playwright_fetcher.fetch(commodity.primary_url)
                snapshots, parser_used = self.sunsirs.collect(commodity, fetch_result, today, now)
                self.store.reset_failure(primary_key)
                for snapshot in snapshots:
                    self.store.upsert_snapshot(snapshot)
                logs.append(CollectionLogItem(batch_id, commodity.name, "成功", "", False))
                return CommodityCollectionResult(
                    commodity=commodity,
                    snapshots=snapshots,
                    latest_snapshot=max(snapshots, key=lambda item: item.quote_date),
                    logs=logs,
                    used_backup=False,
                    parser_used=parser_used,
                )
            except Exception as exc:
                primary_error = f"{primary_error} | Playwright: {exc}"

        if commodity.backup_url and commodity.backup_reference_name:
            try:
                fetch_result = self.http_fetcher.fetch(commodity.backup_url)
                snapshots = self.ccmn.collect(commodity, fetch_result, today, now)
                self.store.reset_failure(backup_key)
                for snapshot in snapshots:
                    self.store.upsert_snapshot(snapshot)
                logs.append(CollectionLogItem(batch_id, commodity.name, "成功", "", True))
                return CommodityCollectionResult(
                    commodity=commodity,
                    snapshots=snapshots,
                    latest_snapshot=snapshots[0],
                    logs=logs,
                    used_backup=True,
                    parser_used="长江有色兜底",
                )
            except Exception as backup_exc:
                backup_error = str(backup_exc)
                self.store.increment_failure(backup_key, backup_error)
                failure_reason = f"主源失败: {primary_error}; 备用源失败: {backup_error}"
            else:
                failure_reason = f"主源失败: {primary_error}"
        else:
            failure_reason = primary_error

        logs.append(CollectionLogItem(batch_id, commodity.name, "失败", failure_reason, False))
        return CommodityCollectionResult(
            commodity=commodity,
            snapshots=[],
            latest_snapshot=None,
            logs=logs,
            used_backup=False,
            parser_used="",
            failure_reason=failure_reason,
        )

    def _sync_results(self, base_token: str, results, assessments, summary: DailySummary) -> None:
        for result in results:
            for snapshot in result.snapshots:
                unique_key = f"{snapshot.commodity_code}|{snapshot.quote_date.isoformat()}"
                record_id = self.store.get_lark_record_id("价格快照", unique_key) or ""
                new_record_id = self.lark.record_upsert(
                    base_token=base_token,
                    table_name="价格快照",
                    identity=self.config.lark.base.identity,
                    record_id=record_id,
                    record={
                        "商品名称": snapshot.commodity_name,
                        "报价日期": snapshot.quote_date.isoformat(),
                        "参考价": snapshot.reference_price,
                        "单位": snapshot.unit,
                        "来源名称": snapshot.source_name,
                        "来源链接": snapshot.source_url,
                        "抓取方式": snapshot.capture_method,
                        "抓取时间": snapshot.fetched_at.isoformat(timespec="seconds"),
                        "原始文本": snapshot.raw_text,
                    },
                )
                if new_record_id:
                    self.store.save_lark_record_id("价格快照", unique_key, new_record_id)

            for log in result.logs:
                unique_key = f"{log.batch_id}|{log.commodity_name}"
                record_id = self.store.get_lark_record_id("采集日志", unique_key) or ""
                new_record_id = self.lark.record_upsert(
                    base_token=base_token,
                    table_name="采集日志",
                    identity=self.config.lark.base.identity,
                    record_id=record_id,
                    record={
                        "任务批次": log.batch_id,
                        "商品名称": log.commodity_name,
                        "执行状态": log.status,
                        "失败原因": log.failure_reason,
                        "是否已切备用源": log.switched_to_backup,
                    },
                )
                if new_record_id:
                    self.store.save_lark_record_id("采集日志", unique_key, new_record_id)

        for assessment in assessments:
            if assessment.risk_level not in {"黄灯", "红灯"}:
                continue
            unique_key = f"{assessment.commodity_code}|{assessment.date.isoformat()}"
            record_id = self.store.get_lark_record_id("风险预警", unique_key) or ""
            new_record_id = self.lark.record_upsert(
                base_token=base_token,
                table_name="风险预警",
                identity=self.config.lark.base.identity,
                record_id=record_id,
                record={
                    "日期": assessment.date.isoformat(),
                    "商品名称": assessment.commodity_name,
                    "风险等级": assessment.risk_level,
                    "最新价格": assessment.latest_price,
                    "1日涨幅": assessment.change_1d or 0,
                    "5日涨幅": assessment.change_5d or 0,
                    "10日涨幅": assessment.change_10d or 0,
                    "触发原因": assessment.trigger_reason,
                    "建议动作": assessment.suggestion,
                },
            )
            if new_record_id:
                self.store.save_lark_record_id("风险预警", unique_key, new_record_id)

        summary_key = summary.date.isoformat()
        record_id = self.store.get_lark_record_id("日报汇总", summary_key) or ""
        new_record_id = self.lark.record_upsert(
            base_token=base_token,
            table_name="日报汇总",
            identity=self.config.lark.base.identity,
            record_id=record_id,
            record={
                "日期": summary.date.isoformat(),
                "监控商品数": summary.monitored_count,
                "黄灯数": summary.yellow_count,
                "红灯数": summary.red_count,
                "重点商品": summary.focus_commodities,
                "AI摘要": summary.ai_summary,
            },
        )
        if new_record_id:
            self.store.save_lark_record_id("日报汇总", summary_key, new_record_id)

    def _hydrate_state_from_base(self, base_token: str) -> None:
        name_to_commodity = {item.name: item for item in self.config.commodities}
        identity = self.config.lark.base.identity

        try:
            snapshot_records = self.lark.list_records(
                base_token=base_token,
                table_name="价格快照",
                identity=identity,
            )
        except Exception:
            snapshot_records = []

        for record in snapshot_records:
            commodity_name = str(record.get("商品名称") or "").strip()
            commodity = name_to_commodity.get(commodity_name)
            quote_date_value = record.get("报价日期")
            if not commodity or not quote_date_value:
                continue
            quote_date = self._parse_date(str(quote_date_value))
            if quote_date is None:
                continue
            fetched_at = self._parse_datetime(str(record.get("抓取时间") or "")) or datetime.combine(
                quote_date,
                time(17, 10),
                tzinfo=ZoneInfo(self.config.timezone),
            )

            snapshot_obj = PriceSnapshot(
                commodity_code=commodity.code,
                commodity_name=commodity.name,
                quote_date=quote_date,
                reference_price=float(record.get("参考价") or 0),
                unit=str(record.get("单位") or commodity.unit),
                source_name=str(record.get("来源名称") or ""),
                source_url=str(record.get("来源链接") or ""),
                capture_method=str(record.get("抓取方式") or ""),
                fetched_at=fetched_at,
                raw_text=str(record.get("原始文本") or ""),
                spec=commodity.spec,
            )
            self.store.upsert_snapshot(snapshot_obj)
            unique_key = f"{commodity.code}|{quote_date.isoformat()}"
            if record.get("__record_id"):
                self.store.save_lark_record_id("价格快照", unique_key, str(record["__record_id"]))

        try:
            alert_records = self.lark.list_records(
                base_token=base_token,
                table_name="风险预警",
                identity=identity,
            )
        except Exception:
            alert_records = []

        for record in alert_records:
            commodity_name = str(record.get("商品名称") or "").strip()
            commodity = name_to_commodity.get(commodity_name)
            risk_level = str(record.get("风险等级") or "").strip()
            date_value = record.get("日期")
            if not commodity or risk_level not in {"黄灯", "红灯"} or not date_value:
                continue
            alert_date = self._parse_date(str(date_value))
            if alert_date is None:
                continue
            self.store.hydrate_alert_sent(
                commodity.code,
                risk_level,
                datetime.combine(alert_date, time.min, tzinfo=ZoneInfo(self.config.timezone)),
            )
            unique_key = f"{commodity.code}|{alert_date.isoformat()}"
            if record.get("__record_id"):
                self.store.save_lark_record_id("风险预警", unique_key, str(record["__record_id"]))

        self._hydrate_generic_record_bindings(base_token, "商品主数据", lambda row: str(row.get("商品编码") or ""))
        self._hydrate_generic_record_bindings(base_token, "风险规则", lambda row: name_to_commodity.get(str(row.get("商品名称") or "").strip(), None).code if name_to_commodity.get(str(row.get("商品名称") or "").strip(), None) else "")
        self._hydrate_generic_record_bindings(base_token, "日报汇总", lambda row: str(row.get("日期") or ""))
        self._hydrate_generic_record_bindings(
            base_token,
            "采集日志",
            lambda row: f"{row.get('任务批次') or ''}|{row.get('商品名称') or ''}",
        )

    def _hydrate_generic_record_bindings(self, base_token: str, table_name: str, key_fn) -> None:
        try:
            records = self.lark.list_records(
                base_token=base_token,
                table_name=table_name,
                identity=self.config.lark.base.identity,
            )
        except Exception:
            return

        for record in records:
            unique_key = str(key_fn(record) or "").strip()
            record_id = str(record.get("__record_id") or "").strip()
            if unique_key and record_id:
                self.store.save_lark_record_id(table_name, unique_key, record_id)

    def _seed_master_data(self, base_token: str) -> None:
        for commodity in self.config.commodities:
            unique_key = commodity.code
            record_id = self.store.get_lark_record_id("商品主数据", unique_key) or ""
            new_record_id = self.lark.record_upsert(
                base_token=base_token,
                table_name="商品主数据",
                identity=self.config.lark.base.identity,
                record_id=record_id,
                record={
                    "商品编码": commodity.code,
                    "商品名称": commodity.name,
                    "主数据源": "生意社",
                    "备用数据源": "长江有色" if commodity.backup_url else "",
                    "页面链接": commodity.primary_url,
                    "规格口径": commodity.spec,
                    "单位": commodity.unit,
                    "是否启用": commodity.enabled,
                },
            )
            if new_record_id:
                self.store.save_lark_record_id("商品主数据", unique_key, new_record_id)

    def _seed_risk_rules(self, base_token: str) -> None:
        thresholds = self.config.thresholds
        for commodity in self.config.commodities:
            unique_key = commodity.code
            record_id = self.store.get_lark_record_id("风险规则", unique_key) or ""
            new_record_id = self.lark.record_upsert(
                base_token=base_token,
                table_name="风险规则",
                identity=self.config.lark.base.identity,
                record_id=record_id,
                record={
                    "商品名称": commodity.name,
                    "黄灯阈值": thresholds.yellow_daily,
                    "红灯阈值": thresholds.red_daily,
                    "近5日阈值": thresholds.yellow_5d,
                    "近10日阈值": thresholds.red_10d,
                },
            )
            if new_record_id:
                self.store.save_lark_record_id("风险规则", unique_key, new_record_id)

    def _send_messages(self, assessments, summary: DailySummary, now: datetime) -> None:
        self.lark.send_message(
            markdown=summary.daily_message,
            chat_id=self.config.lark.im.chat_id,
            user_id=self.config.lark.im.user_id,
            identity=self.config.lark.im.identity,
        )
        ordered_assessments = [item for item in assessments if item.risk_level == "红灯"] + [
            item for item in assessments if item.risk_level == "黄灯"
        ]
        for assessment, message in zip(ordered_assessments, summary.alert_messages):
            if not self.store.should_send_alert(assessment.commodity_code, assessment.risk_level, now):
                continue
            self.lark.send_message(
                markdown=message,
                chat_id=self.config.lark.im.chat_id,
                user_id=self.config.lark.im.user_id,
                identity=self.config.lark.im.identity,
            )
            self.store.mark_alert_sent(assessment.commodity_code, assessment.risk_level, now)

    @staticmethod
    def _parse_date(value: str) -> date | None:
        try:
            return date.fromisoformat(value.replace("/", "-")[:10])
        except ValueError:
            return None

    @staticmethod
    def _parse_datetime(value: str) -> datetime | None:
        if not value:
            return None
        normalized = value.strip().replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(normalized)
        except ValueError:
            return None
