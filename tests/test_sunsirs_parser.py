from datetime import date, datetime

from commodity_monitor.collectors.ccmn import CCMNCollector
from commodity_monitor.collectors.sunsirs import SunsirsCollector
from commodity_monitor.http_fetchers import HTTPFetcher
from commodity_monitor.models import CommodityConfig, FetchResult


def test_hw_check_cookie_extraction():
    html = '<script>var _0x2 = "abc123";</script>'
    assert HTTPFetcher._extract_hw_check_cookie(html) == "abc123"


def test_sunsirs_reference_lines_are_parsed():
    collector = SunsirsCollector()
    commodity = CommodityConfig(
        code="CU",
        name="1#电解铜",
        unit="元/吨",
        spec="生意社参考价: 铜",
        primary_url="https://cu.100ppi.com/",
        primary_reference_name="铜",
    )
    fetch_result = FetchResult(
        html="""
        <html><body>
        <div>价格快讯</div>
        <div>4月17日，铜参考价为102035.00，与4月1日(96953.33)相比，上涨了5.24%</div>
        <div>4月16日，铜参考价为102398.33，与4月1日(96953.33)相比，上涨了5.62%</div>
        </body></html>
        """,
        url="https://cu.100ppi.com/",
        method="HTTP+HW_CHECK",
        challenge_solved=True,
    )

    snapshots, parser_used = collector.collect(
        commodity=commodity,
        fetch_result=fetch_result,
        today=date(2026, 4, 19),
        fetched_at=datetime(2026, 4, 19, 17, 10, 0),
    )

    assert parser_used == "价格快讯"
    assert len(snapshots) == 2
    assert snapshots[-1].quote_date == date(2026, 4, 17)
    assert snapshots[-1].reference_price == 102035.0


def test_sunsirs_table_fallback_uses_latest_average():
    collector = SunsirsCollector()
    commodity = CommodityConfig(
        code="CU",
        name="1#电解铜",
        unit="元/吨",
        spec="生意社参考价: 铜",
        primary_url="https://cu.100ppi.com/",
        primary_reference_name="铜",
    )
    fetch_result = FetchResult(
        html="""
        <table>
            <tr><th>规格</th><th>品牌/产地</th><th>报价企业</th><th>报价</th><th>发布时间</th></tr>
            <tr><td>1#电解铜</td><td>上海华通</td><td>上海华通有色金</td><td>102010元/吨</td><td>2026-04-17</td></tr>
            <tr><td>1#电解铜</td><td>广东南储</td><td>广东南储有色现</td><td>102150元/吨</td><td>2026-04-17</td></tr>
        </table>
        """,
        url="https://cu.100ppi.com/",
        method="HTTP",
    )

    snapshots, parser_used = collector.collect(
        commodity=commodity,
        fetch_result=fetch_result,
        today=date(2026, 4, 19),
        fetched_at=datetime(2026, 4, 19, 17, 10, 0),
    )

    assert parser_used == "价格表"
    assert len(snapshots) == 1
    assert snapshots[0].quote_date == date(2026, 4, 17)
    assert snapshots[0].reference_price == 102080.0


def test_ccmn_homepage_fallback_is_parsed():
    collector = CCMNCollector()
    commodity = CommodityConfig(
        code="CU",
        name="1#电解铜",
        unit="元/吨",
        spec="长江有色现货",
        primary_url="https://cu.100ppi.com/",
        primary_reference_name="铜",
        backup_url="https://m.ccmn.cn/",
        backup_reference_name="1#铜",
    )
    fetch_result = FetchResult(
        html="""
        <ul class="price-table">
            <a href="/mhangqing/chart/cjxh/test-cu">
                <li>
                    <p>1#铜</p>
                    <p>102,140—102,180</p>
                    <p>102,160</p>
                    <p class="quota_f_down">-330</p>
                </li>
            </a>
        </ul>
        """,
        url="https://m.ccmn.cn/",
        method="HTTP",
    )

    snapshots = collector.collect(
        commodity=commodity,
        fetch_result=fetch_result,
        today=date(2026, 4, 19),
        fetched_at=datetime(2026, 4, 19, 17, 40, 0),
    )

    assert len(snapshots) == 1
    assert snapshots[0].reference_price == 102160.0
    assert snapshots[0].source_url.endswith("/mhangqing/chart/cjxh/test-cu")

