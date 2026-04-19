# Commodity Monitor Demo

这是一个面向飞书多维表格的全自动大宗商品价格监控 demo，目标是先跑通：

1. 公开网页抓取
2. 历史快照沉淀
3. 风险分级
4. 飞书 Base 写回
5. 飞书日报和异常提醒

## 能力范围

- 主数据源：生意社商品页
- 备用数据源：长江有色移动站（铜、镍）
- 监控品种：1#电解铜、1#镍、螺纹钢、热轧板卷、铁矿石(澳)
- 结果字段：全部使用中文字段名，和方案保持一致
- 风险规则：
  - 黄灯：当日涨幅 >= 3% 或 5 日涨幅 >= 5%
  - 红灯：当日涨幅 >= 5% 或 10 日涨幅 >= 8% 或创 60 日新高

## 快速开始

```bash
python -m venv .venv
.venv\\Scripts\\activate
python -m pip install -e .[dev]
copy config\\demo.example.toml config\\demo.toml
commodity-monitor run --config config\\demo.toml
```

如果你需要 Playwright 兜底抓取：

```bash
python -m pip install -e .[browser]
python -m playwright install chromium
commodity-monitor run --config config\\demo.toml --allow-playwright
```

## 云端运行

如果你不希望在自己的电脑上采集，直接用 GitHub Actions 方案：

1. 在飞书开放平台准备应用凭证
2. 把 Base 分享给应用 bot
3. 在 GitHub 仓库 Secrets 里配置：
   - `FEISHU_APP_ID`
   - `FEISHU_APP_SECRET`
   - `FEISHU_BASE_TOKEN`
4. 启用工作流 [commodity-monitor.yml](.github/workflows/commodity-monitor.yml)

详细步骤见 [docs/GitHub_Actions_部署.md](docs/GitHub_Actions_部署.md)。

## 稳定部署

如果你更关心长期稳定抓国内网站，建议把执行器放到国内云或香港/新加坡 VPS。

仓库已经补好了：

- [Dockerfile](Dockerfile)
- [.env.example](.env.example)
- [docs/稳定部署到云服务器.md](docs/稳定部署到云服务器.md)

这样你后面可以直接部署到腾讯云、阿里云或其他固定服务器上，不再依赖公共 runner。

## 命令

### 1. 运行采集与分析

```bash
commodity-monitor run --config config\\demo.toml
```

默认会做这些事：

- 采集 5 个品种的价格快讯
- 把抓到的历史快照写入本地 SQLite
- 计算 1 日、5 日、10 日涨幅和风险等级
- 生成日报文本
- 如果启用了飞书配置，则同步写入 Base 并发送日报/告警

### 2. 初始化飞书 Base

先完成 `lark-cli auth login`，然后在配置里打开 `lark.base.enabled=true`。

```bash
commodity-monitor bootstrap-base --config config\\demo.toml
```

这个命令会：

- 创建 Base（如果配置里没有 `base_token` 且允许自动创建）
- 创建 6 张表
- 写入 `商品主数据`
- 写入 `风险规则`

### 3. 只看本地结果

```bash
commodity-monitor run --config config\\demo.toml --no-lark
```

## 本地状态

默认 SQLite 文件在 `data/state.db`，用于保存：

- 历史价格快照
- 连续失败次数
- 告警去重状态
- 飞书记录 ID 映射

这样同一天重复运行时不会重复写快照，也不会重复发送同级别告警。

在 GitHub Actions 这类临时环境里，代码会先从飞书 Base 把历史快照和已发预警同步回来，所以 5 日、10 日涨幅仍然能算。

## 飞书接法

代码层面直接使用 `lark-cli`，避免在项目里硬编码 OpenAPI 调用。

- Base 写入：`lark-cli base +...`
- 消息发送：`lark-cli im +messages-send`

更完整的飞书落地步骤见 [docs/飞书实施说明.md](docs/飞书实施说明.md)。
