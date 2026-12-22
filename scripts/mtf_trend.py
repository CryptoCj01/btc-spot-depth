#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多周期趋势图：1H/4H/1D/1W 价格+EMA20/60+趋势底色+RSI → data/mtf_trend.png"""
import datetime
import os
import sys

sys.path.insert(0, "/Users/cryptolcj/btc-spot-depth")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

import decision as D

cands = ["PingFang SC", "Hiragino Sans GB", "Heiti TC", "Arial Unicode MS"]
have = {f.name for f in font_manager.fontManager.ttflist}
plt.rcParams["font.sans-serif"] = [c for c in cands if c in have]
plt.rcParams["axes.unicode_minus"] = False

CST = datetime.timezone(datetime.timedelta(hours=8))
TF = [("1H", "1h", 300), ("4H", "4h", 400), ("1D", "1d", 365), ("1W", "1w", 260)]
UP, DN, NE = "#2ecc8f", "#ff5c6c", "#f5b942"
data = {}
for name, iv, n in TF:
    ks = D.klines(iv, n)[:-1]
    c = [float(k[4]) for k in ks]
    t = [datetime.datetime.fromtimestamp(k[0] // 1000, CST) for k in ks]
    e20, e60 = D.ema(c, 20), D.ema(c, 60)
    r = D.rsi_last(c)
    e12, e26 = D.ema(c, 12), D.ema(c, 26); dif = [a - b for a, b in zip(e12, e26)]; dea = D.ema(dif, 9)
    m = min(len(c), len(e20), len(e60), len(r))
    data[name] = dict(t=t[-m:], c=c[-m:], e20=e20[-m:], e60=e60[-m:], rsi=r[-m:],
                      ma5=D.sma_last(c, 5)[-1], ma10=D.sma_last(c, 10)[-1], ma20=D.sma_last(c, 20)[-1], ma60=D.sma_last(c, 60)[-1],
                      dif=dif[-1], dea=dea[-1], last_ts=t[-1].strftime("%m-%d %H:%M"))

fig = plt.figure(figsize=(18, 16), facecolor="#12161c")
gs = fig.add_gridspec(8, 1, hspace=0.10, height_ratios=[2.6, 0.9, 2.6, 0.9, 2.6, 0.9, 2.6, 0.9])
rows = [(fig.add_subplot(gs[i * 2]), fig.add_subplot(gs[i * 2 + 1])) for i in range(4)]

for i, (name, iv, n) in enumerate(TF):
    d = data[name]; ax, rx = rows[i]
    ax.set_facecolor("#12161c"); rx.set_facecolor("#12161c")
    bull = [a > b for a, b in zip(d["e20"], d["e60"])]
    lo = min(min(d["c"]), min(d["e20"]), min(d["e60"])) * 0.96
    ax.fill_between(d["t"], d["c"], lo, where=bull, color=UP, alpha=0.10, step="mid")
    ax.fill_between(d["t"], d["c"], lo, where=[not b for b in bull], color=DN, alpha=0.10, step="mid")
    ax.plot(d["t"], d["c"], color="#e8eef3", lw=1.3, label="收盘")
    ax.plot(d["t"], d["e20"], color=UP, lw=1.0, label="EMA20")
    ax.plot(d["t"], d["e60"], color=DN, lw=1.0, label="EMA60")
    px = d["c"][-1]
    st = "多头" if (d["ma5"] > d["ma10"] > d["ma20"] > d["ma60"]) else ("空头" if (d["ma5"] < d["ma10"] < d["ma20"] < d["ma60"]) else "纠缠")
    col = UP if st == "多头" else (DN if st == "空头" else NE)
    macd = "DIF>DEA" if d["dif"] > d["dea"] else "DIF<DEA"
    ax.set_title("%s  现价 %s   均线:%s   MACD:%s   RSI:%.1f   (至 %s)" % (name, format(px, ",.0f"), st, macd, d["rsi"][-1], d["last_ts"]),
                 loc="left", fontsize=12, color=col, fontweight="bold")
    ax.legend(loc="upper left", fontsize=8, ncol=3, framealpha=0.2, labelcolor="#c9d4dd")
    ax.grid(alpha=0.15, color="#3a4552"); ax.tick_params(labelsize=8, colors="#c9d4dd")
    ax.get_yaxis().set_major_formatter(plt.FuncFormatter(lambda v, _: format(int(v), ",")))
    ax.plot([d["t"][-1]], [px], "o", color=NE, ms=5)
    rx.plot(d["t"], d["rsi"], color="#b48ead", lw=1.0)
    rx.axhline(70, color=DN, lw=0.6, ls="--"); rx.axhline(30, color=UP, lw=0.6, ls="--")
    rx.set_ylim(0, 100); rx.tick_params(labelsize=7, colors="#c9d4dd"); rx.grid(alpha=0.12, color="#3a4552")
    rx.fill_between(d["t"], 30, 70, color="#888888", alpha=0.05)

fig.suptitle("BTC/USDT 多周期趋势 · Binance 现货 · 生成于 %s（K 线均用已收盘）" % datetime.datetime.now(CST).strftime("%Y-%m-%d %H:%M"),
             fontsize=14, y=0.995, color="#e8eef3")
out = "/Users/cryptolcj/btc-spot-depth/data/mtf_trend.png"
fig.savefig(out, dpi=110, bbox_inches="tight", facecolor="#12161c")
for k in ("1H", "4H", "1D", "1W"):
    d = data[k]
    print(k, "均线:", d["st"] if "st" in d else "", "", end="")
print()
for k in ("1H", "4H", "1D", "1W"):
    d = data[k]
    st = "多头" if (d["ma5"] > d["ma10"] > d["ma20"] > d["ma60"]) else ("空头" if (d["ma5"] < d["ma10"] < d["ma20"] < d["ma60"]) else "纠缠")
    print(k, st, "| RSI %.1f |" % d["rsi"][-1], "DIF>DEA" if d["dif"] > d["dea"] else "DIF<DEA",
          "| 价", format(d["c"][-1], ",.0f"))
print("图:", out, os.path.getsize(out), "bytes")
