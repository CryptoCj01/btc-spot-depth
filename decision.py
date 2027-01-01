#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""决策面板后端：把已验证的规则（均线排列 / MACD / RSI 超卖 / 费率≤0 / 深回撤空单区 / MA83 漂移）
按当前行情算成状态 + 关键位 + 规则化动作，并检测「状态翻转」事件供推送。

用法：python3 decision.py            # 写 data/decision.json 并打印摘要
      python3 decision.py --notify   # 只在事件翻转时打印（给 cron 推送用）
数据：Binance 现货日线 / 4H（www. 镜像 + 代理）、Binance 费率、OKX 合约参数与分层、实时价。
"""
import datetime
import json
import os
import statistics
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
PROXY = os.environ.get("BTC_DEPTH_PROXY", "http://127.0.0.1:7897")
CST = datetime.timezone(datetime.timedelta(hours=8))
OUT = os.path.join(DATA, "decision.json")

# 今天回测得到的参考数字（BTC 日线 2017-08 → 2026-12，口径见 ta-signal-backtest skill）
EDGES = {
    "alignment": {"多头排列": {"ret20": 6.3, "p_up": 59, "ret20_3y": 2.7, "p_up_3y": 53},
                  "空头排列": {"ret20": 1.6, "p_up": 55, "ret20_3y": -0.8, "p_up_3y": 52},
                  "混乱": {"ret20": 1.3, "p_up": 48, "ret20_3y": 0.7, "p_up_3y": 47}},
    "macd": {"DIF>DEA": {"ret20": 3.7, "p_up": 56, "ret20_3y": 2.8, "p_up_3y": 55},
             "DIF<DEA": {"ret20": 1.5, "p_up": 49, "ret20_3y": -0.7, "p_up_3y": 44}},
    "rsi_oversold": {"hit10": 72, "base10": 44, "ret20": 4.4, "base20": 2.9},
    "funding_le0": {"ret7": 2.7, "p_up": 59, "base7": 0.94, "ret7_3y": 1.3},
    "short_zones": {"A": [15, 0.91, -0.71], "B": [15, 1.59, -0.62], "C": [12, 1.96, -0.64], "D": [27, 1.97, -0.19], "E": [33, 2.11, 0.04]},
    "ma83": {"median_days": 48, "iqr": [34, 62], "reclaim10": 100, "ret10": 5.3},
}


# ---------------------------------------------------------------- 工具
def curl(url, t=15):
    for proxy in (PROXY, None):
        cmd = ["curl", "-s", "--fail", "-m", str(t), "-A", "Mozilla/5.0 btc-depth/1.0"] + (["-x", proxy] if proxy else []) + [url]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=t + 3)
            if r.returncode == 0 and r.stdout.strip():
                return json.loads(r.stdout)
        except Exception:
            pass
    raise RuntimeError("http failed: " + url)


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def ema(x, n):
    k = 2 / (n + 1); e = x[0]; out = [e]
    for v in x[1:]:
        e = v * k + e * (1 - k); out.append(e)
    return out


def sma_last(x, n, cnt=1):
    """最近 cnt 个 n 日均值（cnt=2 → [前一个, 当前]）"""
    return [sum(x[i - n + 1:i + 1]) / n for i in range(len(x) - cnt, len(x))]


def rsi_last(x, n=14):
    g = [max(x[i] - x[i - 1], 0) for i in range(1, len(x))]
    l = [max(x[i - 1] - x[i], 0) for i in range(1, len(x))]
    ag = sum(g[:n]) / n; al = sum(l[:n]) / n; out = []
    for i in range(n, len(g)):
        ag = (ag * (n - 1) + g[i]) / n; al = (al * (n - 1) + l[i]) / n
        out.append(100 if al == 0 else 100 - 100 / (1 + ag / al))
    return out  # 对齐 x[n:]


def klines(interval, limit, start_ms=None):
    url = "https://www.binance.com/api/v3/klines?symbol=BTCUSDT&interval=%s&limit=%d" % (interval, limit)
    if start_ms:
        url += "&startTime=%d" % start_ms
    return curl(url, t=25)


def ts_cst(ms):
    return datetime.datetime.fromtimestamp(int(ms) // 1000, CST).strftime("%m-%d %H:%M")


# ---------------------------------------------------------------- 数据
def fetch_market():
    D = klines("1d", 160)
    H4 = klines("4h", 400)
    D, H4 = D[:-1], H4[:-1]                      # 去掉未收
    px = float(curl("https://www.binance.com/api/v3/ticker/24hr?symbol=BTCUSDT")["lastPrice"])
    try:
        okx = float(curl("https://www.okx.com/api/v5/market/ticker?instId=BTC-USD-SWAP")["data"][0]["last"])
    except Exception:
        okx = None
    return D, H4, px, okx


def fetch_funding():
    """全部费率（分页）→ 7 日均值 + 全样本 10%/90% 分位（缓存 24h）"""
    qpath = os.path.join(DATA, "funding_q.json")
    q = read_json(qpath)
    now_ms = int(time.time() * 1000)
    rows = []
    start = 1567296000000
    while True:
        page = curl("https://www.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&limit=1000&startTime=%d" % start, t=25)
        if not isinstance(page, list) or not page:
            break
        rows += page
        start = int(page[-1]["fundingTime"]) + 1
        if len(page) < 1000:
            break
    vals = [float(r["fundingRate"]) for r in rows]
    last7 = vals[-21:]                                  # 7 天 × 3
    mean7 = sum(last7) / len(last7)
    if not q or now_ms - q.get("ts", 0) > 86400000:
        s = sorted(vals); q = {"ts": now_ms, "q10": s[len(s) // 10], "q90": s[len(s) * 9 // 10], "n": len(s)}
        write_json(qpath, q)
    pct = sum(1 for v in vals if v <= mean7) / len(vals) * 100
    return {"mean7": mean7, "pct": pct, "q10": q["q10"], "q90": q["q90"], "n": q["n"], "last": vals[-1]}


def fetch_instrument():
    path = os.path.join(DATA, "instrument.json")
    c = read_json(path)
    if c and time.time() - c.get("ts", 0) < 3600:
        return c
    inst = curl("https://www.okx.com/api/v5/public/instruments?instType=SWAP&instId=BTC-USD-SWAP")["data"][0]
    tiers = curl("https://www.okx.com/api/v5/public/position-tiers?instType=SWAP&instFamily=BTC-USD&tdMode=isolated")["data"]
    c = {"ts": time.time(), "instId": inst["instId"], "ctVal": float(inst["ctVal"]), "ctValCcy": inst["ctValCcy"], "ctType": inst["ctType"],
         "settleCcy": inst["settleCcy"], "minSz": float(inst["minSz"]), "lotSz": float(inst["lotSz"]), "tickSz": float(inst["tickSz"]),
         "tiers": [{"tier": int(t["tier"]), "minSz": float(t["minSz"]), "maxSz": float(t["maxSz"]) if t["maxSz"] else None,
                    "mmr": float(t["mmr"]), "imr": float(t["imr"]), "maxLever": float(t["maxLever"])} for t in tiers[:12]]}
    write_json(path, c)
    return c


# ---------------------------------------------------------------- 结构
def fractals_4h(H4, w=6):
    H = [float(k[2]) for k in H4]; L = [float(k[3]) for k in H4]; t = [k[0] for k in H4]
    piv = []
    for i in range(w, len(H) - w):
        if H[i] == max(H[i - w:i + w + 1]): piv.append((i, "H", H[i]))
        if L[i] == min(L[i - w:i + w + 1]): piv.append((i, "L", L[i]))
    alt = []
    for p in piv:
        if alt and alt[-1][1] == p[1]:
            if (p[1] == "H" and p[2] > alt[-1][2]) or (p[1] == "L" and p[2] < alt[-1][2]): alt[-1] = p
        else:
            alt.append(p)
    return [(ts_cst(t[i]), tp, p) for i, tp, p in alt[-10:]]


def zigzag_daily(C, thr=0.07):
    piv = []; dr = 0; ext = 0
    for i in range(1, len(C)):
        if dr == 0:
            if C[i] > C[ext] * (1 + thr): piv.append((ext, "L")); dr = 1; ext = i
            elif C[i] < C[ext] * (1 - thr): piv.append((ext, "H")); dr = -1; ext = i
        elif dr == 1:
            if C[i] > C[ext]: ext = i
            elif C[i] < C[ext] * (1 - thr): piv.append((ext, "H")); dr = -1; ext = i
        else:
            if C[i] < C[ext]: ext = i
            elif C[i] > C[ext] * (1 + thr): piv.append((ext, "L")); dr = 1; ext = i
    return piv[-4:]


def zones(hi, lo, ref_price=None):
    out = []
    for lab, a, b in (("A", 0.236, 0.382), ("B", 0.382, 0.5), ("C", 0.5, 0.618), ("D", 0.618, 0.786), ("E", 0.786, 1.0)):
        zlo, zhi = lo + a * (hi - lo), lo + b * (hi - lo)
        inside = ref_price is not None and zlo <= ref_price < zhi
        out.append({"zone": lab, "lo": round(zlo), "hi": round(zhi), "inside": inside, "stats": EDGES["short_zones"][lab]})
    return out


# ---------------------------------------------------------------- Wyckoff 日线背景
WY_LICENSE = {"B箱体震荡": "中性：箱体两缘反向短线，中线多空不做",
              "C弹簧确认": "多头优先",
              "破位": "空头优先",
              "D强势初现": "趋势多",
              "区间无效": "空头优先（结构失效）",
              "样本不足": "中性"}


def wyckoff_phase(prev_sup, prev_phase, dh, dl, dc, n, dts):
    """日线 Wyckoff 背景（每日收盘更新一次）。
    近 60 根日线内：SC=最低点，AR=其后 30 根内最高点（阻力线），ST=AR 后最低点（须守住支撑）。
    阶段状态机只用日线收盘价判定：破支撑 3 日内收回→C 弹簧；3 日不回→破位；收上阻力→D 强势初现。
    C/D/破位 的许可在后续运行中保持，直到被对方事件覆盖。"""
    W = 60
    if n < W:
        return {"phase": "样本不足", "license": WY_LICENSE["样本不足"]}
    w0 = n - W
    # 第一优先：旧支撑击穿判定（直接对上一期支撑做，插针低点不参与）
    if prev_sup:
        below_i = None; recovered = None
        for i in range(w0, n):
            if below_i is None and dc[i] < prev_sup * 0.995:
                below_i = i
            if below_i is not None and dc[i] >= prev_sup:
                recovered = i; break
        if below_i is not None:
            held = n - 1 - below_i
            if recovered is None and held >= 3:
                return {"phase": "破位", "license": WY_LICENSE["破位"], "support": round(prev_sup),
                        "note": "旧支撑 %.0f 下方已 %d 日未收回，吸筹假设作废" % (prev_sup, held)}
            if recovered is not None and (recovered - below_i) <= 3:
                return {"phase": "C弹簧确认", "license": WY_LICENSE["C弹簧确认"], "support": round(prev_sup),
                        "spring_date": dts[recovered],
                        "note": "%.0f 下方 %d 日内收回（%s）——最后支撑点" % (prev_sup, recovered - below_i, dts[recovered])}
            if recovered is not None:
                return {"phase": "B箱体重建", "license": WY_LICENSE["B箱体震荡"], "support": round(prev_sup),
                        "note": "旧支撑下方超过 3 日后收回（%s），箱体重建" % dts[recovered]}
            return {"phase": "C弹簧观察", "license": WY_LICENSE["样本不足"], "support": round(prev_sup),
                    "note": "旧支撑 %.0f 下方第 %d 日，未满 3 日观察窗" % (prev_sup, held)}
    # 第二步：区间识别（无击穿时，SC=窗口最低点）
    isc = min(range(w0, max(w0 + 1, n - 3)), key=lambda i: dl[i])   # 排除最近 3 根：近端插针不许重定义支撑
    sc = dl[isc]
    end = min(n - 1, isc + 30)
    if end <= isc + 1:
        return {"phase": "样本不足", "license": WY_LICENSE["样本不足"]}
    iar = max(range(isc + 1, end + 1), key=lambda i: dh[i])
    ar = dh[iar]
    if iar >= n - 1:
        # AR 出现在最新已收 K（如创新高的反弹）——ST 尚无后续 K 可验证，先按区间上沿处理
        return {"phase": "B箱体震荡", "license": WY_LICENSE["B箱体震荡"],
                "support": round(dl[isc]), "resistance": round(dh[iar]),
                "sc_date": dts[isc], "ar_date": dts[iar],
                "sc_price": round(dl[isc]), "ar_price": round(dh[iar]),
                "note": "AR %.0f 出现在最新已收 K——ST 尚无后续 K 验证，箱体上沿以 AR 为准" % dh[iar]}
    st_i = min(range(iar + 1, n), key=lambda i: dl[i])
    st = dl[st_i]
    support, resistance = sc, ar
    base = {"support": round(support), "resistance": round(resistance),
            "sc_date": dts[isc], "ar_date": dts[iar], "st_date": dts[st_i],
            "sc_price": round(sc), "ar_price": round(ar), "st_price": round(st)}
    if not (st > support * 1.01):
        base.update({"phase": "B箱体震荡", "license": WY_LICENSE["B箱体震荡"], "note": "AR 后低点贴近支撑，区间按双底处理"})
        return base
    # 常规状态机（C/D/破位 许可跨日保持）
    state = prev_phase if prev_phase in ("C弹簧确认", "D强势初现", "破位") else "B箱体震荡"
    license_ = WY_LICENSE.get(state, WY_LICENSE["B箱体震荡"])
    below = None
    for i in range(iar + 1, n):
        c = dc[i]
        if c > resistance:
            if state != "D强势初现":
                state = "D强势初现"; license_ = WY_LICENSE["D强势初现"]
            below = None
        elif c < support:
            if below is None:
                below = i
            if i - below >= 3 and state != "破位":
                state = "破位"; license_ = WY_LICENSE["破位"]
        else:
            if below is not None:
                if (i - below) <= 3 and state != "破位":
                    state = "C弹簧确认"; license_ = WY_LICENSE["C弹簧确认"]
                elif state == "破位":
                    state = "B箱体震荡"; license_ = WY_LICENSE["B箱体震荡"]
                below = None
    base.update({"phase": state, "license": license_})
    return base


# ---------------------------------------------------------------- 主计算
def compute():
    D, H4, px, okx = fetch_market()
    dc = [float(k[4]) for k in D]; dh = [float(k[2]) for k in D]; dl = [float(k[3]) for k in D]
    c4 = [float(k[4]) for k in H4]; l4 = [float(k[3]) for k in H4]; h4 = [float(k[2]) for k in H4]
    n = len(dc)
    # --- 日线指标（按最后已收 K；同时给含今价的预收值）
    ma = {k: sma_last(dc, v, 2) for k, v in (("ma5", 5), ("ma10", 10), ("ma20", 20), ("ma60", 60), ("ma83", 83))}
    dcp = dc + [px]                                   # 预收
    map_ = {k: sma_last(dcp, v, 1)[0] for k, v in (("ma5", 5), ("ma10", 10), ("ma20", 20), ("ma60", 60), ("ma83", 83))}
    def align(m):
        if m["ma5"] > m["ma10"] > m["ma20"] > m["ma60"]: return "多头排列"
        if m["ma5"] < m["ma10"] < m["ma20"] < m["ma60"]: return "空头排列"
        return "混乱"
    m_now = {k: v[-1] for k, v in ma.items()}
    alignment, alignment_p = align(m_now), align(map_)
    e12, e26 = ema(dc, 12), ema(dc, 26); dif = [a - b for a, b in zip(e12, e26)]; dea = ema(dif, 9)
    macd_state = "DIF>DEA" if dif[-1] > dea[-1] else "DIF<DEA"
    r = rsi_last(dc)
    rsi = r[-1]
    os_days = [i for i in range(1, len(r)) if r[i - 1] >= 30 > r[i]]
    oversold_active = (len(r) - 1 - os_days[-1]) <= 10 if os_days else False
    fund = fetch_funding()
    # --- 结构
    piv4 = fractals_4h(H4)
    lows = [p for p in piv4 if p[1] == "L"]; highs = [p for p in piv4 if p[1] == "H"]
    last_low = lows[-1] if lows else None; last_high = highs[-1] if highs else None
    # 日线 7% zigzag：最近一个 H = 本段下跌的起点；其后所有 4H 摆动点构成「下跌段」（a-b-c 取前四个，E 区按整段算）
    dz = zigzag_daily(dc)
    big = None
    for i in range(len(dz) - 1):
        if dz[i][1] == "H" and dz[i + 1][1] == "L":
            big = {"hi": dh[dz[i][0]], "lo": dl[dz[i + 1][0]], "hi_date": ts_cst(D[dz[i][0]][0]), "lo_date": ts_cst(D[dz[i + 1][0]][0])}
    dH = [p for p in dz if p[1] == "H"]
    abc = None; full = None
    if dH:
        start_ts = ts_cst(D[dH[-1][0]][0])            # 'MM-DD HH:MM' 字符串比较，跨年会错，忽略
        sw = [p for p in piv4 if p[0] >= start_ts]
        hs = [p for p in sw if p[1] == "H"]; ls = [p for p in sw if p[1] == "L"]
        if hs and ls:
            hi_p = max(hs, key=lambda p: p[2]); lo_p = min(ls, key=lambda p: p[2])
            after = [l for l in ls if l[0] > lo_p[0]]
            full = {"hi": hi_p[2], "lo": lo_p[2], "start": start_ts, "hi_date": hi_p[0], "lo_date": lo_p[0], "swings": sw,
                    "higher_low": ({"price": after[-1][2], "date": after[-1][0]} if after and all(l[2] > lo_p[2] for l in after) else None)}
            if len(sw) >= 4 and [s[1] for s in sw[:4]] == ["H", "L", "H", "L"]:
                H0, L0, H1, L1 = sw[0][2], sw[1][2], sw[2][2], sw[3][2]
                a = H0 - L0; c = H1 - L1
                abc = {"H0": H0, "L0": L0, "H1": H1, "L1": L1, "a": round(a), "b": round(H1 - L0), "c": round(c),
                       "c_over_a": round(c / a, 3) if a else None, "b_over_a": round((H1 - L0) / a, 3) if a else None,
                       "fib": {str(k): round(L1 + k * c) for k in (0.618, 1.0, 1.618)}}
                full["abc"] = abc
    # --- MA83 漂移（价格持平 / 每日涨幅假设 → 追平日）
    def first_day(g):
        for k in range(1, 84):
            old = dc[n - 83 + k:]
            seqp = [px * (1 + g) ** j for j in range(1, k + 1)]
            m = (sum(old) + sum(seqp)) / 83
            if seqp[-1] >= m: return k
        return None
    cross = {("%+.1f%%/日" % (g * 100)): first_day(g) for g in (0, 0.005, 0.01, 0.02)}
    # --- 4H EMA
    e20_4h, e50_4h = ema(c4, 20)[-1], ema(c4, 50)[-1]
    # A：反弹做多 —— 触发 = 最后已收 4H 收盘站上最近确认的摆动高点且在 EMA50 上；回踩前高 / EMA20 进，止损近 3 根 4H 低点下方
    confirm = last_high[2] if last_high else None
    lower_high = confirm
    closed4h_close = c4[-1]; recent4h_low = min(l4[-3:])
    resist = sorted({p[2] for p in highs} | ({full["hi"]} if full else set()))
    A = {"name": "反弹做多（4H 级别）", "confirm_level": round(confirm) if confirm else None, "confirm_date": last_high[0] if last_high else None,
         "ema20_4h": round(e20_4h), "ema50_4h": round(e50_4h), "recent_low": round(recent4h_low), "closed4h_close": round(closed4h_close),
         "resist_above": [round(r) for r in resist if r > px], "entry": None, "stop": None, "t1": None, "t2": None}
    if confirm and closed4h_close >= confirm and closed4h_close > e50_4h:
        entry = max(confirm, e20_4h); stop = min(recent4h_low, entry * 0.995) * 0.997
        t1 = next((r for r in resist if r > entry * 1.005), None); t2 = full["hi"] if full else None
        risk = entry - stop
        A.update({"status": "已触发", "entry": round(entry), "stop": round(stop), "t1": round(t1) if t1 else None, "t2": round(t2) if t2 else None})
        A["rr_t1"] = round((t1 - entry) / risk, 2) if (t1 and risk > 0) else None
        A["rr_t2"] = round((t2 - entry) / risk, 2) if (t2 and risk > 0) else None
    elif closed4h_close < e50_4h:
        A["status"] = "失效（4H 收盘 < EMA50）"
    else:
        A["status"] = ("未触发（等 4H 收盘站上前高 %.0f）" % confirm) if confirm else "无结构"
    # B：日线 MA5 上穿 MA10 的触发价
    s4, s9 = sum(dc[-4:]), sum(dc[-9:])
    cross_px = (s9 * 5 - s4 * 10) / (10 - 5)     # 明日收盘 C 使 (s4+C)/5 > (s9+C)/10
    B = {"name": "日线右侧做多", "ma5": round(m_now["ma5"]), "ma10": round(m_now["ma10"]), "dif": round(dif[-1]),
         "cross_price": round(cross_px), "status": "已触发" if (m_now["ma5"] > m_now["ma10"] and dif[-1] > 0) else "未触发"}
    # C：深回撤区 E 做空（空头排列时）
    C = {"name": "深回撤区 E 做空", "status": "无可用结构"}
    if full:
        zs = zones(full["hi"], full["lo"], px)
        E = zs[-1]
        C.update({"zones": zs, "decline_start": full["start"], "decline_hi": full["hi"], "decline_lo": full["lo"], "higher_low": full.get("higher_low"),
                  "zoneE_lo": E["lo"], "zoneE_hi": E["hi"], "target": round(full["lo"]),
                  "stop": round(E["hi"] * 1.025), "rr": round((E["lo"] - full["lo"]) / (E["hi"] * 1.025 - E["lo"]), 2),
                  "bear_align": alignment == "空头排列"})
        C["status"] = ("在 E 区内" if E["inside"] else "未到 E 区") + ("（空头排列 ✓）" if C["bear_align"] else "（非空头排列 ✗）")
    # --- 结论
    conflict = (alignment == "空头排列" and macd_state == "DIF>DEA") or (alignment == "多头排列" and macd_state == "DIF<DEA")
    if B["status"] == "已触发": verdict = "日线右侧成立：多头排列 + MACD 零轴上，趋势仓可持"
    elif A["status"] == "已触发":
        verdict = "反弹做多规则 A 已触发（4H 收盘 %.0f 站上前高 %.0f）：短线规则——入 %.0f 止 %.0f → T1 %.0f（R:R %s）；但日线 %s + MACD %s%s，趋势仓不做，保护位跟 4H EMA20" % (
            A["closed4h_close"], A["confirm_level"], A["entry"], A["stop"], A["t1"] or 0, A.get("rr_t1"), alignment, macd_state, " = 矛盾态" if conflict else "")
    elif conflict: verdict = "均线与 MACD 矛盾（混乱态）：历史期望最弱，空仓等触发——日线收盘站上 %.0f 反弹成立，4H 收盘跌破 %.0f 反弹失败" % (lower_high or 0, e50_4h)
    elif alignment == "空头排列": verdict = "日线空头排列、MACD 未翻多：反弹按短线对待，不做趋势多；空单只看 E 区 %.0f–%.0f" % (C.get("zoneE_lo") or 0, C.get("zoneE_hi") or 0)
    else: verdict = "状态未给出明确规则，等下一根日线 / 4H 收盘"
    # --- 事件（与上次比较）
    prev = read_json(OUT) or {}
    prev_wy = prev.get("wyckoff") or {}
    wy = wyckoff_phase(prev_wy.get("support"), prev_wy.get("phase"), dh, dl, dc, n, [ts_cst(k[0]) for k in D])
    cur_states = {"alignment": alignment, "macd": macd_state, "oversold": oversold_active, "funding_le0": fund["mean7"] <= 0,
                  "A": A["status"], "B": B["status"], "C": C["status"], "wyckoff": wy["phase"],
                  "zoneE": (C.get("zones") and next((z["zone"] for z in C["zones"] if z["inside"]), None)) or None}
    events = []
    ps = prev.get("states") or {}
    names = {"alignment": "均线排列", "macd": "MACD", "oversold": "RSI 超卖(10日内)", "funding_le0": "费率7日≤0", "A": "规则A", "B": "规则B", "C": "规则C", "wyckoff": "Wyckoff背景", "zoneE": "所在回撤区"}
    for k, v in cur_states.items():
        if k in ps and ps[k] != v:
            events.append("%s：%s → %s" % (names[k], ps[k], v))
    return {"time": datetime.datetime.now(CST).strftime("%Y-%m-%d %H:%M"), "price": px, "okx_swap": okx,
            "daily": {"close_last": dc[-1], "date_last": ts_cst(D[-1][0]), **{k: round(v[-1]) for k, v in ma.items()}, "ma_provisional": {k: round(v) for k, v in map_.items()},
                      "alignment": alignment, "alignment_provisional": alignment_p, "dif": round(dif[-1]), "dea": round(dea[-1]), "macd": macd_state,
                      "rsi": round(rsi, 1), "oversold_active": oversold_active, "high20": max(dh[-20:]), "low20": min(dl[-20:])},
            "funding": {"mean7_pct": round(fund["mean7"] * 100, 4), "pct": round(fund["pct"]), "le0": fund["mean7"] <= 0, "last_pct": round(fund["last"] * 100, 4)},
            "structure": {"pivots4h": piv4, "last_low": last_low, "last_high": last_high, "lower_high": lower_high, "abc": abc, "full_decline": full,
                          "big_leg": big, "zones_full": zones(full["hi"], full["lo"], px) if full else [], "zones_big": zones(big["hi"], big["lo"], px) if big else [],
                          "ema20_4h": round(e20_4h), "ema50_4h": round(e50_4h), "ma83_cross_days": cross},
            "rules": {"A": A, "B": B, "C": C}, "verdict": verdict, "conflict": conflict, "edges": EDGES, "instrument": fetch_instrument(),
            "wyckoff": wy,
            "states": cur_states, "events": events, "prev_time": prev.get("time")}


def summary(dec):
    d, f, s, R = dec["daily"], dec["funding"], dec["structure"], dec["rules"]
    fmt = lambda v: format(int(v), ",") if v else "—"
    L = ["📊 BTC 决策面板 %s  现价 %s" % (dec["time"], fmt(dec["price"])), "结论：" + dec["verdict"]]
    L.append("均线 %s（预收 %s）| MACD %s | RSI %.0f%s | 费率7日 %+.3f%%（%d%% 分位）" % (
        d["alignment"], d["alignment_provisional"], d["macd"], d["rsi"], " 超卖下穿后10日内" if d["oversold_active"] else "", f["mean7_pct"], f["pct"]))
    L.append("关键位：前低高点 %s | 4H EMA50 %s | MA20 %s | MA83 %s（持平追平 %s 天）| 摆动低点 %s" % (
        fmt(s["lower_high"]), fmt(s["ema50_4h"]), fmt(d["ma20"]), fmt(d["ma83"]), s["ma83_cross_days"].get("+0.0%/日"), fmt(s["last_low"][2]) if s["last_low"] else "—"))
    a = R["A"]
    line = "规则A 反弹多：" + a["status"]
    if a.get("entry"):
        line += "  入 %d 止 %d → T1 %s（R:R %s）" % (a["entry"], a["stop"], fmt(a["t1"]), a.get("rr_t1"))
    L.append(line)
    L.append("规则B 日线右侧：%s（明日收盘 > %s 金叉）" % (R["B"]["status"], fmt(R["B"]["cross_price"])))
    c = R["C"]
    line = "规则C E 区做空：" + c["status"]
    if "zoneE_lo" in c:
        line += "  区间 %d–%d 止 %d 标 %d（R:R %.2f，历史胜率 33%%）" % (c["zoneE_lo"], c["zoneE_hi"], c["stop"], c["target"], c["rr"])
    L.append(line)
    w = dec.get("wyckoff") or {}
    if w:
        L.append("背景：Wyckoff %s（箱体 %s–%s）→ 4H 许可：%s%s" % (
            w.get("phase"), fmt(w.get("support")), fmt(w.get("resistance")), w.get("license"), ("；" + w["note"]) if w.get("note") else ""))
    if dec["events"]:
        L.append("⚠️ 翻转：" + "；".join(dec["events"]))
    return "\n".join(L)


if __name__ == "__main__":
    os.makedirs(DATA, exist_ok=True)
    dec = compute()
    write_json(OUT, dec)
    if "--notify" in sys.argv:
        if dec["events"]:
            print(summary(dec))
    else:
        print(summary(dec))
