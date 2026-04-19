from commodity_monitor.lark_cli import LarkCLI


class DummyLarkCLI(LarkCLI):
    def __init__(self, payload):
        super().__init__(binary="lark-cli")
        self.payload = payload

    def run(self, args):
        return self.payload


def test_list_records_reads_nested_payload_shape():
    cli = DummyLarkCLI(
        {
            "ok": True,
            "data": {
                "data": [["CU_CATHODE_1", "1#电解铜"], ["NI_1", "1#镍"]],
                "fields": ["商品编码", "商品名称"],
                "record_id_list": ["rec_a", "rec_b"],
                "has_more": False,
            },
        }
    )

    records = cli.list_records(
        base_token="base_test",
        table_name="商品主数据",
        identity="bot",
    )

    assert records == [
        {"商品编码": "CU_CATHODE_1", "商品名称": "1#电解铜", "__record_id": "rec_a"},
        {"商品编码": "NI_1", "商品名称": "1#镍", "__record_id": "rec_b"},
    ]
