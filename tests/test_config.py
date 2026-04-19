from commodity_monitor.config import load_config


def test_env_overrides_lark_settings(monkeypatch, tmp_path):
    config_path = tmp_path / "demo.toml"
    config_path.write_text(
        """
        [app]
        timezone = "Asia/Shanghai"
        state_db = "data/state.db"

        [thresholds]
        yellow_daily = 3.0
        red_daily = 5.0
        yellow_5d = 5.0
        red_10d = 8.0
        new_high_window = 60

        [lark]
        profile = ""

        [lark.base]
        enabled = false
        base_token = ""
        identity = "user"

        [lark.im]
        enabled = false
        chat_id = ""
        user_id = ""
        identity = "user"

        [[commodities]]
        code = "CU"
        name = "1#电解铜"
        unit = "元/吨"
        spec = "test"
        primary_url = "https://cu.100ppi.com/"
        primary_reference_name = "铜"
        enabled = true
        """,
        encoding="utf-8",
    )

    monkeypatch.setenv("CM_BASE_ENABLED", "true")
    monkeypatch.setenv("CM_BASE_TOKEN", "base_test")
    monkeypatch.setenv("CM_BASE_IDENTITY", "bot")
    monkeypatch.setenv("CM_LARK_PROFILE", "ci-bot")
    monkeypatch.setenv("CM_IM_ENABLED", "true")
    monkeypatch.setenv("CM_IM_CHAT_ID", "oc_test")

    config = load_config(config_path)

    assert config.lark.base.enabled is True
    assert config.lark.base.base_token == "base_test"
    assert config.lark.base.identity == "bot"
    assert config.lark.profile == "ci-bot"
    assert config.lark.im.enabled is True
    assert config.lark.im.chat_id == "oc_test"
