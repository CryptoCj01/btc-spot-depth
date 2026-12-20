# BTC 现货挂单分布 · 六所

复刻并重实现 [nisen0808-web/btc-spot-depth](https://github.com/nisen0808-web/btc-spot-depth) 的思路：六家交易所 BTC 现货订单簿的 10 分钟均值可视化。原仓库只开源前端、数据由闭源云端生成；本项目把**采集器 + 聚合器 + 前端**全部做成可本地运行的开源实现。

## 组成

```
collector.py        每分钟并行抓六所公开订单簿 → data/live.json；每 10 分钟聚合均值 → data/slot/<YYYYMMDD-HHMM>.json + data/index.json（保留 7 天）
decision.py         决策面板后端：日线均线/MACD/RSI、费率、4H 摆动结构与 a-b-c、回撤带、MA83 漂移、规则 A/B/C、翻转事件 → data/decision.json（采集器每时段时间刷新）
calc.py             币本位逆势合约（BTC-USD-SWAP）仓位 / 强平 / 平一半 纯函数
index.html          挂单分布页（纯 SVG，无外部依赖、无构建步骤）
decision.html       决策面板 + 计算器页（decision.js）
charts.js / styles.css
tests/              python3 -m unittest discover -s tests（分桶、共同范围、强弱、增减、强平公式）
publish.sh          时段落盘后自动提交并推送（GitHub Pages）
```

## 推送（Hermes cron，no_agent）
- 翻转提醒：每 4 小时（:02）运行 `profiles/qq3/scripts/btc_decision_notify.py`（读 decision.json；事件只含结构级变化：均线排列/MACD/RSI 超卖/费率≤0/规则 A·B·C/回撤区，不含价格穿越关键位；notify_state.json 去重 + 2 小时冷却；采集器停摆 30 分钟报警一次/6h）。
- `BTC 决策面板·日报`：每天 08:05（日线收盘后）发完整摘要，可直接回复追问。

## 运行

线上地址：**https://cryptocj01.github.io/btc-spot-depth/**（每 10 分钟时段落盘后自动推送；CDN 可能有几分钟延迟）

```bash
# 本机已验证的通路：全部走代理 127.0.0.1:7897（Binance/Coinbase 直连被拒；OKX/Kraken/Upbit 直连不稳）
export BTC_DEPTH_PROXY=http://127.0.0.1:7897     # 可选，默认即此值；设为空串则直连
python3 collector.py                              # 前台循环
BTC_DEPTH_PUBLISH=1 python3 collector.py          # 时段落盘后自动 git push（publish.sh）
python3 collector.py --once                       # 抓一次并写 live.json（调试）
python3 -m http.server 8787 --bind 127.0.0.1      # 另开一个终端，浏览器打开 http://127.0.0.1:8787/
```

24×7 运行建议用 launchd（模板 `launchd/com.cryptolcj.btc-depth.plist`，按需改路径后 `launchctl load`）。Hermes 终端里要用 `terminal(background=true)` 而不是 `nohup`。

### 推送到 GitHub 的注意

本机全局 git 配置把 `https://github.com/` 改写到 `gh-proxy.com` 镜像（`url.insteadOf`），镜像主机没有凭据且会拿到 token。本仓库的处理：`publish.sh` 用 `GIT_CONFIG_GLOBAL=/dev/null` 跳过全局改写，凭据和代理用仓库级配置（`credential.https://github.com.helper = !gh auth git-credential`、`http.proxy = 127.0.0.1:7897`），直连 github.com 推送。换机器需重新 `gh auth login` 并重设这两项。

## 数据源（2026-12-20 实测）

| 交易所 | 端点 | 档位 | 备注 |
|---|---|---|---|
| Binance | `www.binance.com/api/v3/depth?limit=1000` | 1000 | `api.binance.com` 返回 451，必须用 `www.` 镜像 + 代理 |
| OKX | `/api/v5/market/books?sz=400` | 400 | 公开接口 sz 上限 400，500 报 `51000` |
| Bybit | `/v5/market/orderbook?limit=1000` | — | **CloudFront 地域封锁**，`api.bytick.com` 同样 403；换代理出口即自动恢复，页面显示为缺测 |
| Upbit | `/v1/orderbook?markets=USDT-BTC` | 仅 30 | 韩国市场常有溢价，合并图里会错位；用按所切换单独看 |
| Coinbase | `/products/BTC-USD/book?level=2` | 全深度 | 旧 `level2` / `ticker/book` 路由已 404；含 $0.01 垃圾档，采集时裁到 ±10% |
| Kraken | `/0/public/Depth?pair=XBTUSD&count=500` | 500 | 返回 `[price, volume, ts]` 三元组 |

## 统计口径（与原仓库一致）

- Binance / OKX / Bybit / Upbit 用 BTC/USDT，Coinbase / Kraken 用 BTC/USD，1 USDT ≈ 1 美元；时间 GMT+8。
- 每到整 10 分钟对**刚结束**的时段做均值，至少 8 次六所同步观测，不够则跳过（不补零、不沿用旧数）。
- 每所先取时段内共同可见价格范围（各观测 `[最低买价, 最高卖价]` 的交集），再按绝对价格分桶：参考价 ±$500 内 $20 一档，更远 $100 一档。只统计**完整落在共同范围内**的桶。
- 参考价 = 六所中间价均值的中位数。强弱指数 = ±1% 内买单金额 / (买 + 卖) × 100，50 为均衡；**不是上涨概率**。
- `partial=1`（页面 ＊）= 在场的所看不全该桶，金额只是可见下限；缺测的所记在 `missing`。
- 增减（Δ）只比较相邻两个时段中**都完整可见且覆盖所数相同**的桶。挂单变化不能区分撤单、成交或改价；挂单均值不能跨时段累加。

## 文件格式

`data/slot/<id>.json`：
```
slot, start, end, n_obs, ref_price, strength, missing[],
exchanges: { name: { mid_mean, lo, hi, obs, bid_n1, ask_n1, strength, full_1pct, bins: [[lo, w, bid, ask], …] } | {missing: true} },
bins: [[lo, w, bid_total, ask_total, n_ex, partial, Δbid, Δask], …]   # Δ 可能为 null
```

## 已知限制

- 依赖代理稳定性；代理挂了 Binance/Coinbase 会缺测，其余所自动回退直连。
- 1000 档 / 400 档在剧烈行情下只覆盖 ±0.3–0.6%，±1% 的强弱指数在该所会被标为不完整（`full_1pct=false`），但强弱指数本身仍按可见部分计算。
- 墙表只看 ±3%；Coinbase 深处的远端大单（如 42,000）多为陈旧挂单，用「全部」范围才能看到。
