# GitHub Actions 云端部署

这份部署方式的目标是：

- 不在你的电脑上采集
- 由 GitHub Actions 定时运行
- 飞书多维表格做持久化底座
- 飞书群或私聊做日报和告警

仓库里已经提供了工作流文件：[.github/workflows/commodity-monitor.yml](../.github/workflows/commodity-monitor.yml)。

## 1. 先准备飞书应用

云端运行不再依赖你本机的 `lark-cli auth login`，而是改成应用凭证模式。

你需要在飞书开放平台准备一个应用，并至少处理这几件事：

1. 拿到 `App ID`
2. 拿到 `App Secret`
3. 给应用开通 Base 和 IM 相关权限
4. 把你的多维表格分享给这个应用，确保 bot 身份能读写

建议先在本机验证 bot 是否有权限：

```bash
printf '%s' '你的 App Secret' | lark-cli config init --app-id '你的 App ID' --app-secret-stdin --brand feishu
lark-cli base +table-list --base-token '你的 Base Token' --as bot
```

如果这一步能列出数据表，说明 GitHub Actions 版本也能工作。

## 2. 配 GitHub Secrets

在仓库的 `Settings -> Secrets and variables -> Actions` 里添加这些 Secrets：

- `FEISHU_APP_ID`
- `FEISHU_APP_SECRET`
- `FEISHU_BASE_TOKEN`

如果你还想自动发群消息或私聊，再补：

- `FEISHU_CHAT_ID`
- `FEISHU_USER_ID`

二选一即可：

- 发群消息就配 `FEISHU_CHAT_ID`
- 发私聊就配 `FEISHU_USER_ID`

## 3. 工作流怎么跑

当前工作流已经设了两个 UTC cron：

- `10 9 * * 1-5`，也就是北京时间工作日 `17:10`
- `40 9 * * 1-5`，也就是北京时间工作日 `17:40`

这对应你的主任务 + 自动重试。

每次运行会做这些事：

1. GitHub Actions 拉起全新 Linux runner
2. 安装 Python 依赖和 `lark-cli`
3. 用 `FEISHU_APP_ID + FEISHU_APP_SECRET` 初始化 bot 配置
4. 从飞书 Base 回灌已有 `价格快照`、`风险预警` 和记录 ID
5. 采集当日网页数据
6. 计算风险
7. 把结果回写到飞书 Base
8. 如果配置了 IM，则发送日报和异常告警

## 4. 为什么云端还能算 5 日 / 10 日涨幅

GitHub Actions 每次都是新机器，本地磁盘不会保留。

这版代码已经做了云端适配：

- Base 中的 `价格快照` 被当成长期历史库
- 每次任务启动前，会先从飞书 Base 把历史快照同步回运行时状态
- `风险预警` 表也会被回灌，用来避免同一天重复发送同级别告警

所以即使 runner 是临时的，历史和去重仍然能延续。

## 5. 首次上线建议

推荐第一次这样操作：

1. 手动触发一次 `workflow_dispatch`
2. 检查 Base 里是否已创建这 6 张表：
   - `商品主数据`
   - `价格快照`
   - `风险规则`
   - `风险预警`
   - `日报汇总`
   - `采集日志`
3. 确认当天抓取记录已经写入 `价格快照`
4. 再打开定时调度

## 6. 你平时怎么用

你的日常动作只剩 3 件：

1. 看多维表格里的 `日报汇总` 和 `风险预警`
2. 在飞书群里看日报和告警
3. 用 Aily 读取多维表格做问答

电脑不需要常开，也不需要手动采集。

