# biance_smart_money

币安合约跟单（Copy Trading）"聪明钱"带单员数据采集器。每日抓取榜单、收益、回撤、详情，并对重点带单员增量存档逐笔成交/持仓/委托历史。

## 背景

币安只展示当前活跃的带单员组合，组合一旦关闭即从榜单消失且接口拒绝访问（`11012030: portfolio is closed`），存在严重幸存者偏差。本项目通过每日快照自建"现役名单 + 死亡名单"，并趁组合存活期存档其完整交易历史。

## 数据来源（网页端公开接口，无需登录）

- `home-page/query-list`：榜单（ROI/PnL/AUM/最大回撤/胜率/跟随者盈亏/夏普率/逐日ROI曲线）
- `lead-portfolio/detail`：组合详情
- `lead-portfolio/trade-history` / `position-history` / `order-history`：逐笔成交 / 已平仓头寸 / 历史委托

## 使用

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 小规模试跑（2 页榜单 + 5 个组合）
.venv/bin/python -m smartmoney.snapshot --max-pages 2 --max-details 5

# 全量当日快照（约 30-40 分钟，主要耗在全量 detail）
.venv/bin/python -m smartmoney.snapshot
```

需要代理访问 binance.com，代理地址在 `config.toml` 中配置（默认 `http://127.0.0.1:7890`）。

## 定时任务

`run_daily.sh` 每天跑一次。本机通过 launchd LaunchAgent 调度（每天 21:07）：

```bash
# 加载（已在 ~/Library/LaunchAgents/com.biance.smartmoney.daily.plist 配置好）
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.biance.smartmoney.daily.plist

# 卸载
launchctl bootout gui/$(id -u)/com.biance.smartmoney.daily
```

launchd 会在任务错过（如电脑关机）后下次唤醒时补跑；`run_daily.sh` 内部会检查代理连通性，不通则跳过当日。

## 数据库（data/smartmoney.db）

- `traders`：全部出现过的带单员，status=active/closed —— 幸存者偏差研究的核心表
- `leaderboard_daily`：每日榜单快照（7D/90D 两个周期）
- `roi_curve_daily`：逐日 ROI 曲线点
- `trader_detail_daily`：每日组合详情
- `trades` / `positions_closed` / `orders`：watchlist 组合的逐笔成交 / 平仓头寸 / 委托（增量）

watchlist 筛选规则（存活≥30天 或 90D榜前200）见 `config.toml`。
