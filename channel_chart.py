#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TradingView 风格线性回归通道图：蜡烛 + 成交量 + 回归中轨(虚线) ± k·σ 上下轨。

用法: channel_chart.py [interval] [lookback] [k]
  interval: 1d / 4h / 1h / 1w (默认 1d)
  lookback: 锚定搜索窗口（K 线数，默认 60）
  k:        通道宽度倍数（默认 2 = ±2σ）
锚定：取 lookback 内最高价的那根 K 作为通道起点（下跌段自动从高点锚定；上涨段会自动找低点逻辑同源）。
输出: data/channel_<interval>.png + 通道关键数字打印。
"""
import datetime
import os
import sys

sys.path.insert(0, "/Users/cryptolcj/btc-spot-depth")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle

import decision as D

CST = datetime.timezone(datetime.timedelta(hours=8))
iv = sys.argv[1] if len(sys.argv) > 1 else "1d"
lookback = int(sys.argv[2]) if len(sys.argv) > 2 else 60
k = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0

cands = ["PingFang SC", "Hiragino Sans GB", "Heiti TC", "Arial Unicode MS"]
have = {f.name for f in font_manager.fontManager.ttflist}
plt.rcParams["font.sans-serif"] = [c for c in cands if c in have]
plt.rcParams["axes.unicode_minus"] = False

ks = D.klines(iv, 500)[:-1]                          # 去未收
H = [float(x[2]) for x in ks]; L = [float(x[3]) for x in ks]
C = [float(x[4]) for x in ks]; O = [float(x[1]) for x in ks]
V = [float(x[5]) for x in ks]
T = [datetime.datetime.fromtimestamp(x[0] // 1000, CST) for x in ks]
n = len(C)

# 锚定：lookback 内最高价（下跌起点）；若最高价在窗口末尾（上涨中），改用最低价
w0 = max(0, n - lookback)
peak = max(range(w0, n), key=lambda i: H[i])
if peak >= n - 3:                                    # 高点还在创新高 → 找低点锚定（上升通道）
    peak = min(range(w0, n), key=lambda i: L[i])
m = n - peak
x = list(range(m)); y = C[peak:]
# OLS
mx = sum(x) / m; my = sum(y) / m
sxx = sum((a - mx) ** 2 for a in x); sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
slope = sxy / sxx; inter = my - slope * mx
fit = [inter + slope * a for a in x]
resid = [b - f for b, f in zip(y, fit)]
sd = (sum(r * r for r in resid) / m) ** 0.5
t = T[peak:]
up = [f + k * sd for f in fit]; lo = [f - k * sd for f in fit]
# 今天的位置：0=下轨 1=上轨
pos = (C[-1] - lo[-1]) / (up[-1] - lo[-1])
r2 = 1 - sum(r * r for r in resid) / sum((b - my) ** 2 for b in y)

fig = plt.figure(figsize=(16, 10), facecolor="#0d1117")
gs = fig.add_gridspec(2, 1, hspace=0.05, height_ratios=[3.2, 0.8])
ax = fig.add_subplot(gs[0]); vx = fig.add_subplot(gs[1])
ax.set_facecolor("#0d1117"); vx.set_facecolor("#0d1117")

UP, DN = "#2ecc8f", "#ff5c6c"
bw = 0.62
for i in range(m):
    col = UP if C[peak + i] >= O[peak + i] else DN
    ax.plot([t[i], t[i]], [L[peak + i], H[peak + i]], color=col, lw=0.7, zorder=2)
    body_lo, body_hi = sorted((O[peak + i], C[peak + i]))
    ax.add_patch(Rectangle((t[i] - datetime.timedelta(hours=6), body_lo), datetime.timedelta(hours=12),
                           max(body_hi - body_lo, 1e-9), facecolor=col, edgecolor=col, lw=0.5, zorder=3))
ax.plot(t, fit, color="#e8eef3", lw=1.1, ls="--", label="回归中轨")
ax.plot(t, up, color="#c9d4dd", lw=1.2, label="上轨 +%.1fσ" % k)
ax.plot(t, lo, color="#c9d4dd", lw=1.2, label="下轨 -%.1fσ" % k)
ax.set_title("BTCUSD %s 线性回归通道 · 锚定 %s（%d 根）· 斜率 %+.0f/根 · R²=%.3f · 现价位于通道 %.0f%% 处"
             % (iv, t[0].strftime("%m-%d"), m, slope, r2, pos * 100), loc="left", fontsize=12, color="#e8eef3")
ax.legend(loc="upper right", fontsize=9, framealpha=0.2, labelcolor="#c9d4dd")
ax.grid(alpha=0.15, color="#3a4552"); ax.tick_params(labelsize=8, colors="#c9d4dd")
ax.get_yaxis().set_major_formatter(plt.FuncFormatter(lambda v, _: format(int(v), ",")))
ax.plot([t[-1]], [C[-1]], "o", color="#f5b942", ms=5)
ax.axhline(C[-1], color="#f5b942", lw=0.5, ls=":", alpha=0.7)

cols = [UP if C[peak + i] >= O[peak + i] else DN for i in range(m)]
vx.bar(t, V[peak:], color=cols, alpha=0.55, width=0.8)
vx.tick_params(labelsize=8, colors="#c9d4dd"); vx.grid(alpha=0.1, color="#3a4552")
vx.get_yaxis().set_major_formatter(plt.FuncFormatter(lambda v, _: "%.0f" % (v / 1000) + "K"))

out = "/Users/cryptolcj/btc-spot-depth/data/channel_%s.png" % iv
fig.savefig(out, dpi=110, bbox_inches="tight", facecolor="#0d1117")

mid_today = fit[-1]
print("区间: %s → %s（%d 根）" % (t[0].strftime("%m-%d"), t[-1].strftime("%m-%d"), m))
print("中轨 %s（斜率 %+.0f/%s）| 上轨 %s | 下轨 %s" % (format(round(mid_today), ","), slope, iv, format(round(up[-1]), ","), format(round(lo[-1]), ",")))
print("现价 %s = 通道 %.0f%% 处 | 距上轨 %+.1f%%，距中轨 %+.1f%% | R²=%.3f" % (
    format(C[-1], ",.0f"), pos * 100, (up[-1] / C[-1] - 1) * 100, (mid_today / C[-1] - 1) * 100, r2))
print("图:", out, os.path.getsize(out), "bytes")
