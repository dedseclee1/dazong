from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime

from bs4 import BeautifulSoup

from ..models import CommodityConfig, FetchResult, PriceSnapshot

REFERENCE_PATTERN = re.compile(
    r"(?P<month>\d{1,2})月(?P<day>\d{1,2})日，"
    r"(?P<name>.+?)参考价为(?P<price>[\d,]+(?:\.\d+)?)，"
    r"与(?P<base_month>\d{1,2})月(?P<base_day>\d{1,2})日"
    r"\((?P<base_price>[\d,]+(?:\.\d+)?)\)相比，"
    r"(?P<direction>上涨了|下降了)(?P<pct>[\d.]+)%"
)
DATE_PATTERN = re.compile(r"20\d{2}[-/]\d{2}[-/]\d{2}")
PRICE_PATTERN = re.compile(r"([\d,]+(?:\.\d+)?)\s*(元/[^\s|]+|美元/[^\s|]+|元/干吨|元/湿吨)")


class SunsirsCollector:
    source_name = "生意社"

    def collect(
        self,
        commodity: CommodityConfig,
        fetch_result: FetchResult,
        today: date,
        fetched_at: datetime,
    ) -> tuple[list[PriceSnapshot], str]:
        snapshots = self._parse_reference_series(commodity, fetch_result, today, fetched_at)
        if snapshots:
            return snapshots, "价格快讯"

        table_snapshot = self._parse_latest_table_snapshot(commodity, fetch_result, fetched_at)
        if table_snapshot:
            return [table_snapshot], "价格表"

        raise ValueError(f"未在页面中解析到 {commodity.name} 的参考价。")

    def _parse_reference_series(
        self,
        commodity: CommodityConfig,
        fetch_result: FetchResult,
        today: date,
        fetched_at: datetime,
    ) -> list[PriceSnapshot]:
        soup = BeautifulSoup(fetch_result.html, "html.parser")
        lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
        unique_by_date: dict[date, PriceSnapshot] = {}

        for line in lines:
            match = REFERENCE_PATTERN.search(line)
            if not match:
                continue

            name = match.group("name").strip()
            if not self._name_matches(name, commodity.primary_reference_name):
                continue

            quote_date = self._infer_date(
                today=today,
                month=int(match.group("month")),
                day=int(match.group("day")),
            )
            snapshot = PriceSnapshot(
                commodity_code=commodity.code,
                commodity_name=commodity.name,
                quote_date=quote_date,
                reference_price=float(match.group("price").replace(",", "")),
                unit=commodity.unit,
                source_name=self.source_name,
                source_url=fetch_result.url,
                capture_method=fetch_result.method,
                fetched_at=fetched_at,
                raw_text=line,
                spec=commodity.spec,
            )
            unique_by_date[quote_date] = snapshot

        return sorted(unique_by_date.values(), key=lambda item: item.quote_date)

    def _parse_latest_table_snapshot(
        self,
        commodity: CommodityConfig,
        fetch_result: FetchResult,
        fetched_at: datetime,
    ) -> PriceSnapshot | None:
        soup = BeautifulSoup(fetch_result.html, "html.parser")
        candidate_tables = []

        for table in soup.find_all("table"):
            rows = []
            for row in table.find_all("tr"):
                cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"])]
                if cells:
                    rows.append(cells)
            if not rows:
                continue
            header = " | ".join(rows[0])
            if "合约" in header:
                continue
            if "报价" not in header:
                continue
            if "发布时间" in header or "报价提供方" in header or "报价企业" in header:
                candidate_tables.append(rows)

        for rows in candidate_tables:
            snapshots = self._table_rows_to_snapshots(rows, commodity, fetch_result, fetched_at)
            if snapshots:
                return max(snapshots, key=lambda item: item.quote_date)

        return None

    def _table_rows_to_snapshots(
        self,
        rows: list[list[str]],
        commodity: CommodityConfig,
        fetch_result: FetchResult,
        fetched_at: datetime,
    ) -> list[PriceSnapshot]:
        grouped_prices: dict[date, list[tuple[float, str, str]]] = defaultdict(list)

        for row in rows[1:]:
            row_text = " | ".join(row)
            date_match = DATE_PATTERN.search(row_text)
            if not date_match:
                continue
            price_match = PRICE_PATTERN.search(row_text)
            if not price_match:
                continue

            quote_date = date.fromisoformat(date_match.group(0).replace("/", "-"))
            price = float(price_match.group(1).replace(",", ""))
            unit = price_match.group(2)
            grouped_prices[quote_date].append((price, unit, row_text))

        snapshots: list[PriceSnapshot] = []
        for quote_date, values in grouped_prices.items():
            prices = [price for price, _, _ in values]
            units = [unit for _, unit, _ in values]
            raw_text = "\n".join(text for _, _, text in values[:5])
            snapshots.append(
                PriceSnapshot(
                    commodity_code=commodity.code,
                    commodity_name=commodity.name,
                    quote_date=quote_date,
                    reference_price=round(sum(prices) / len(prices), 2),
                    unit=units[0],
                    source_name=self.source_name,
                    source_url=fetch_result.url,
                    capture_method=f"{fetch_result.method}+TABLE",
                    fetched_at=fetched_at,
                    raw_text=raw_text,
                    spec=commodity.spec,
                )
            )
        return snapshots

    @staticmethod
    def _name_matches(parsed_name: str, expected_name: str) -> bool:
        return parsed_name == expected_name or parsed_name in expected_name or expected_name in parsed_name

    @staticmethod
    def _infer_date(today: date, month: int, day: int) -> date:
        year = today.year
        candidate = date(year, month, day)
        if candidate > today:
            candidate = date(year - 1, month, day)
        return candidate

