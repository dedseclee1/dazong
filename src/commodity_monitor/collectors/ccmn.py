from __future__ import annotations

from datetime import date, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..models import CommodityConfig, FetchResult, PriceSnapshot


class CCMNCollector:
    source_name = "长江有色"

    def collect(
        self,
        commodity: CommodityConfig,
        fetch_result: FetchResult,
        today: date,
        fetched_at: datetime,
    ) -> list[PriceSnapshot]:
        soup = BeautifulSoup(fetch_result.html, "html.parser")

        for anchor in soup.select("ul.price-table > a, .price-table > a"):
            cells = [node.get_text(strip=True) for node in anchor.select("li > p")]
            if len(cells) < 4:
                continue

            name, price_range, average_price, change_text = cells[:4]
            if name != (commodity.backup_reference_name or ""):
                continue

            price = float(average_price.replace(",", ""))
            detail_url = urljoin(fetch_result.url, anchor.get("href") or fetch_result.url)
            raw_text = " | ".join(cells[:4])
            return [
                PriceSnapshot(
                    commodity_code=commodity.code,
                    commodity_name=commodity.name,
                    quote_date=today,
                    reference_price=price,
                    unit=commodity.unit,
                    source_name=self.source_name,
                    source_url=detail_url,
                    capture_method=fetch_result.method,
                    fetched_at=fetched_at,
                    raw_text=raw_text,
                    spec=commodity.spec or price_range,
                )
            ]

        raise ValueError(f"未在长江有色首页找到 {commodity.backup_reference_name}。")

