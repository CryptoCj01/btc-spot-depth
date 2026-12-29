#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BTC 现货六所订单簿采集 + 10 分钟均值聚合。

- 每分钟并行抓六所公开订单簿（无需 key），写到 data/live.json（最新一分钟的汇总）
- 每到整 10 分钟，对刚结束的时段做均值：要求该时段 ≥ MIN_OBS 次观测
- 每所先取时段内共同可见价格范围（各观测范围的交集），再按绝对价格分桶：
  距参考价 ±$500 内 $20 一档，更远 $100 一档；只统计完整落在共同范围内的桶
- 强弱指数 = ±1% 内买单金额 / (买+卖) × 100，50 为均衡；不是上涨概率
- 保留 KEEP_DAYS 天的时段文件，旧的自动清理
用法：python3 collector.py            # 前台循环
      python3 collector.py --once    # 抓一次并写 live.json（调试）
"""
import collections
import datetime
import glob
import json
import logging
import os
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
SLOT_DIR = os.path.join(DATA, "slot")
PROXY = os.environ.get("BTC_DEPTH_PROXY", "http://127.0.0.1:7897")
INTERVAL, SLOT, MIN_OBS, KEEP_DAYS = 60, 600, 8, 7
CST = datetime.timezone(datetime.timedelta(hours=8))
FINE_W, FINE_SPAN, COARSE_W, MAX_SPAN = 20, 500, 100, 5000

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%m-%d %H:%M:%S")
LOG = logging.getLogger("collector")

EXCHANGES = {
    "Binance":  dict(url="https://www.binance.com/api/v3/depth?symbol=BTCUSDT&limit=1000", quote="USDT"),
    "OKX":      dict(url="https://www.okx.com/api/v5/market/books?instId=BTC-USDT&sz=400", quote="USDT"),  # 公开接口 sz 上限 400
    "Bybit":    dict(url="https://api.bybit.com/v5/market/orderbook?category=spot&symbol=BTCUSDT&limit=1000", quote="USDT"),
    "Upbit":    dict(url="https://api.upbit.com/v1/orderbook?markets=USDT-BTC", quote="USDT"),
    "Coinbase": dict(url="https://api.exchange.coinbase.com/products/BTC-USD/book?level=2", quote="USD"),
    "Kraken":   dict(url="https://api.kraken.com/0/public/Depth?pair=XBTUSD&count=500", quote="USD"),
}
LOCK = threading.Lock()


# ---------------------------------------------------------------- HTTP / 解析
def http_get(url, timeout=10):
    """先代理后直连；HTTP 非 2xx 视为失败（--fail）。返回正文。"""
    for proxy in (PROXY, None):
        cmd = ["curl", "-s", "--fail", "-m", str(timeout), "-A", "Mozilla/5.0 btc-depth/1.0"] + (["-x", proxy] if proxy else []) + [url]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 3)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout
        except Exception:
            pass
    raise RuntimeError("http failed: " + url)


def parse(name, body):
    j = json.loads(body)
    if name == "Binance":
        return [(float(p), float(q)) for p, q in j["bids"]], [(float(p), float(q)) for p, q in j["asks"]]
    if name == "OKX":
        d = j["data"][0]
        return [(float(x[0]), float(x[1])) for x in d["bids"]], [(float(x[0]), float(x[1])) for x in d["asks"]]
    if name == "Bybit":
        d = j["result"]
        return [(float(p), float(s)) for p, s in d["b"]], [(float(p), float(s)) for p, s in d["a"]]
    if name == "Upbit":
        units = j[0]["orderbook_units"]
        return ([(float(u["bid_price"]), float(u["bid_size"])) for u in units],
                [(float(u["ask_price"]), float(u["ask_size"])) for u in units])
    if name == "Coinbase":
        return ([(float(b[0]), float(b[1])) for b in j["bids"]], [(float(a[0]), float(a[1])) for a in j["asks"]])
    if name == "Kraken":
        d = next(iter(j["result"].values()))
        return ([(float(x[0]), float(x[1])) for x in d["bids"]], [(float(x[0]), float(x[1])) for x in d["asks"]])
    raise ValueError(name)


def snapshot_one(name):
    """抓一所并归一化。返回 dict 或 {'error': ...}。"""
    t0 = time.time()
    try:
        bids, asks = parse(name, http_get(EXCHANGES[name]["url"]))
        bb, ba = max(p for p, _ in bids), min(p for p, _ in asks)
        mid = (bb + ba) / 2
        # Coinbase 含 $0.01 等垃圾档：裁到 ±10%
        bids = [(p, q) for p, q in bids if p >= mid * 0.90]
        asks = [(p, q) for p, q in asks if p <= mid * 1.10]
        bid_n = sum(p * q for p, q in bids if p >= mid * 0.99)
        ask_n = sum(p * q for p, q in asks if p <= mid * 1.01)
        return dict(ts=time.time(), mid=mid, best_bid=bb, best_ask=ba, bids=bids, asks=asks,
                    lo=min(p for p, _ in bids), hi=max(p for p, _ in asks), levels=len(bids) + len(asks),
                    bid_n1=bid_n, ask_n1=ask_n,
                    strength=bid_n / (bid_n + ask_n) * 100 if bid_n + ask_n else None,
                    ms=int((time.time() - t0) * 1000))
    except Exception as e:  # 单所失败不影响其他
        return dict(ts=time.time(), error="%s: %s" % (type(e).__name__, str(e)[:80]), ms=int((time.time() - t0) * 1000))


def snapshot_all():
    with ThreadPoolExecutor(max_workers=len(EXCHANGES)) as ex:
        return dict(zip(EXCHANGES, ex.map(snapshot_one, EXCHANGES)))


# ---------------------------------------------------------------- 分桶 / 聚合
def bin_of(price, ref):
    """返回 (lo, width)。±FINE_SPAN 内 FINE_W 一档，否则 COARSE_W 一档（绝对价格对齐）。"""
    w = FINE_W if abs(price - ref) <= FINE_SPAN else COARSE_W
    return int(price // w) * w, w


def ref_of(snaps):
    mids = [s["mid"] for s in snaps.values() if "mid" in s]
    return statistics.median(mids) if mids else None


def summarize_live(snaps):
    """最新一分钟：各所摘要 + 六所合并的 $20 档深度梯 + 最大的几堵墙。"""
    ref = ref_of(snaps)
    out = dict(ts=time.time(), time=datetime.datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S"), ref_price=ref,
               exchanges={}, errors={})
    bins = {}
    ex_bins = {}
    for name, s in snaps.items():
        if "error" in s:
            out["errors"][name] = s["error"]
            continue
        out["exchanges"][name] = {k: s[k] for k in ("mid", "best_bid", "best_ask", "lo", "hi", "levels", "bid_n1", "ask_n1", "strength", "ms")}
        eb = {}
        for side, levels in (("bid", s["bids"]), ("ask", s["asks"])):
            for p, q in levels:
                if ref is None or abs(p - ref) > MAX_SPAN:
                    continue
                lo, w = bin_of(p, ref)
                b = bins.setdefault((lo, w), {"bid": 0.0, "ask": 0.0, "n_ex": 0})
                b[side] += p * q
                e = eb.setdefault((lo, w), [0.0, 0.0])
                e[0 if side == "bid" else 1] += p * q
        ex_bins[name] = [[lo, w, round(v[0]), round(v[1])] for (lo, w), v in sorted(eb.items()) if s["lo"] <= lo and s["hi"] >= lo + w]
    rows = []
    for (lo, w), b in bins.items():
        n = sum(1 for name, s in snaps.items() if "lo" in s and s["lo"] <= lo and s["hi"] >= lo + w)
        rows.append([lo, w, round(b["bid"]), round(b["ask"]), n])
    out["bins"] = sorted(rows)
    out["ex_bins"] = ex_bins
    ok = [s for s in snaps.values() if "bid_n1" in s]
    tot_b = sum(s["bid_n1"] for s in ok); tot_a = sum(s["ask_n1"] for s in ok)
    out["strength"] = tot_b / (tot_b + tot_a) * 100 if tot_b + tot_a else None
    return out


def aggregate(obs):
    """obs: list of snapshot dicts（同一时段的每分钟观测）。返回 slot dict 或 None。"""
    obs = [o for o in obs if any("mid" in s for s in o.values())]
    if len(obs) < MIN_OBS:
        return None
    slot_start = int(obs[0][next(iter(obs[0]))]["ts"]) // SLOT * SLOT
    ref = statistics.median([ref_of(o) for o in obs if ref_of(o)])
    ex_out, ex_bins = {}, {}
    for name in EXCHANGES:
        ss = [o[name] for o in obs if name in o and "mid" in o[name]]
        if not ss:
            ex_out[name] = dict(missing=True)
            continue
        lo = max(s["lo"] for s in ss); hi = min(s["hi"] for s in ss)   # 共同可见范围
        acc = {}
        for s in ss:
            for side, levels in (("bid", s["bids"]), ("ask", s["asks"])):
                for p, q in levels:
                    if abs(p - ref) > MAX_SPAN:
                        continue
                    lo_b, w = bin_of(p, ref)
                    a = acc.setdefault((lo_b, w), [0.0, 0.0])
                    a[0 if side == "bid" else 1] += p * q
        ex_bins[name] = {k: [v[0] / len(ss), v[1] / len(ss)] for k, v in acc.items()}
        ex_out[name] = dict(mid_mean=statistics.mean(s["mid"] for s in ss), lo=lo, hi=hi, obs=len(ss),
                            bid_n1=statistics.mean(s["bid_n1"] for s in ss), ask_n1=statistics.mean(s["ask_n1"] for s in ss),
                            strength=statistics.mean(s["strength"] for s in ss if s["strength"] is not None) if any(s["strength"] is not None for s in ss) else None,
                            full_1pct=(lo <= ref * 0.99 and hi >= ref * 1.01),
                            # 每所分桶明细（只保留完整落在共同范围内的桶），供前端按所切换/堆叠
                            bins=[[k[0], k[1], round(v[0]), round(v[1])] for k, v in sorted(ex_bins[name].items()) if lo <= k[0] and hi >= k[0] + k[1]])
    keys = set()
    for d in ex_bins.values():
        keys.update(d)
    present = [name for name, e in ex_out.items() if not e.get("missing")]
    missing = [name for name, e in ex_out.items() if e.get("missing")]
    bins = []
    for (lo, w) in sorted(keys):
        tot_b = tot_a = 0.0; n_ex = 0; partial = False
        for name in present:
            e = ex_out[name]
            if e["lo"] <= lo and e["hi"] >= lo + w:
                v = ex_bins[name].get((lo, w), [0, 0]); tot_b += v[0]; tot_a += v[1]; n_ex += 1
            else:
                partial = True   # 在场的所此桶看不到 → 合计只是可见下限
        if tot_b or tot_a:
            bins.append([lo, w, round(tot_b), round(tot_a), n_ex, int(partial)])
    ok = [ex_out[n] for n in present]
    tb = sum(e["bid_n1"] for e in ok); ta = sum(e["ask_n1"] for e in ok)
    return dict(slot=datetime.datetime.fromtimestamp(slot_start, CST).strftime("%Y%m%d-%H%M"),
                start=datetime.datetime.fromtimestamp(slot_start, CST).strftime("%Y-%m-%d %H:%M"),
                end=datetime.datetime.fromtimestamp(slot_start + SLOT, CST).strftime("%Y-%m-%d %H:%M"),
                n_obs=len(obs), ref_price=round(ref, 1), strength=round(tb / (tb + ta) * 100, 2) if tb + ta else None,
                missing=missing,
                exchanges={k: ({kk: (round(vv, 2) if isinstance(vv, float) else vv) for kk, vv in v.items()}) for k, v in ex_out.items()},
                bins=bins)


def add_delta(slot, prev):
    """相对上一时段的增减：只比较两边都完整可见（partial=0）且覆盖所数相同的同一桶。"""
    pm = {(b[0], b[1]): b for b in (prev or {}).get("bins", []) if not b[5]}
    for b in slot["bins"]:
        p = pm.get((b[0], b[1]))
        b.extend([None, None])
        if p and not b[5] and p[4] == b[4]:
            b[6], b[7] = b[2] - p[2], b[3] - p[3]


# ---------------------------------------------------------------- 存储
def ensure_dirs():
    for d in (DATA, SLOT_DIR):
        os.makedirs(d, exist_ok=True)


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def rebuild_index():
    ids = sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(SLOT_DIR, "*.json")))
    slots = []
    for i in ids:
        try:
            with open(os.path.join(SLOT_DIR, i + ".json"), encoding="utf-8") as f:
                s = json.load(f)
            slots.append(dict(slot=i, start=s["start"], ref=s["ref_price"], strength=s["strength"], n_obs=s["n_obs"],
                              n_ex=sum(1 for e in s["exchanges"].values() if not e.get("missing"))))
        except Exception:
            pass
    write_json(os.path.join(DATA, "index.json"), dict(updated=time.time(), slots=slots))
    return slots


def prune():
    cutoff = time.time() - KEEP_DAYS * 86400
    for p in glob.glob(os.path.join(SLOT_DIR, "*.json")):
        if os.path.getmtime(p) < cutoff:
            os.remove(p)


PUBLISH = os.environ.get("BTC_DEPTH_PUBLISH") == "1"


def publish():
    """把 data/ 推到 GitHub Pages 仓库（publish.sh）。失败只记日志，不影响采集。"""
    try:
        r = subprocess.run(["bash", os.path.join(ROOT, "publish.sh")], capture_output=True, text=True, timeout=90)
        LOG.info("%s", (r.stdout.strip() or r.stderr.strip() or f"publish exit {r.returncode}"))
    except Exception as e:
        LOG.warning("publish error: %s", e)


# ---------------------------------------------------------------- 主循环
def run_loop():
    IMB_HIST = collections.deque(maxlen=30)  # 顶档失衡滚动窗（分钟级）
    ensure_dirs()
    window = []   # 当前时段的观测
    LOG.info("collector started, proxy=%s, %d exchanges", PROXY, len(EXCHANGES))
    while True:
        now = time.time()
        time.sleep(max(0, (int(now // INTERVAL) + 1) * INTERVAL - now))  # 对齐到整分钟
        t = time.time()
        snaps = snapshot_all()
        boundary = int(t) % SLOT < INTERVAL          # 本分钟观测属于新时段的第一个点
        with LOCK:
            if boundary:
                # 先聚合刚结束的时段（不含本分钟），再以本分钟开启新时段
                n_before = len(window)
                slot = aggregate(window)
                window = [snaps]
                if slot:
                    try:
                        prev = None
                        ids = sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(SLOT_DIR, "*.json")))
                        if ids and ids[-1] < slot["slot"]:
                            with open(os.path.join(SLOT_DIR, ids[-1] + ".json"), encoding="utf-8") as f:
                                prev = json.load(f)
                    except Exception:
                        prev = None
                    add_delta(slot, prev)
                    write_json(os.path.join(SLOT_DIR, slot["slot"] + ".json"), slot)
                    rebuild_index(); prune()
                    LOG.info("slot %s written: obs=%d strength=%s bins=%d", slot["slot"], slot["n_obs"],
                             f"{slot['strength']:.1f}" if slot["strength"] is not None else "NA", len(slot["bins"]))
                    # 决策面板：随时段一起刷新并发布（子进程跑，永远用最新代码且崩溃不影响采集）
                    try:
                        r = subprocess.run([sys.executable, os.path.join(ROOT, "decision.py")],
                                           capture_output=True, text=True, timeout=240,
                                           env={**os.environ, "PYTHONPATH": ""})
                        if r.returncode == 0:
                            LOG.info("decision updated: %s", (r.stdout.strip().splitlines() or [""])[0][:60])
                        else:
                            LOG.warning("decision update failed rc=%d: %s", r.returncode, (r.stderr or "")[-200:])
                    except Exception as e:
                        LOG.warning("decision update failed: %s", e)
                    if PUBLISH:
                        publish()
                else:
                    LOG.warning("slot skipped (obs=%d < %d)", n_before, MIN_OBS)
            else:
                window.append(snaps)
            live = summarize_live(snaps)
            if live.get("strength") is not None:
                imb = live["strength"] * 2 - 100
                IMB_HIST.append(imb)
                tail = list(IMB_HIST)[-5:]
                ma5 = sum(tail) / len(tail)
                sign = 1 if imb > 0 else (-1 if imb < 0 else 0)
                streak = 0
                for v in reversed(IMB_HIST):
                    if (v > 0) - (v < 0) == sign:
                        streak += 1
                    else:
                        break
                live["imb"] = {"now": round(imb, 1), "ma5": round(ma5, 1),
                               "streak": streak, "dir": ("+" if sign > 0 else ("-" if sign < 0 else "0"))}
            write_json(os.path.join(DATA, "live.json"), live)
            errs = live["errors"]
            ok = len(live["exchanges"])
            LOG.info("%s ok=%d ref=%s strength=%s%s", live["time"], ok,
                     f"{live['ref_price']:.0f}" if live["ref_price"] else "NA",
                     f"{live['strength']:.1f}" if live["strength"] is not None else "NA",
                     (" errors=" + ",".join(errs)) if errs else "")


if __name__ == "__main__":
    ensure_dirs()
    if "--once" in sys.argv:
        s = snapshot_all()
        write_json(os.path.join(DATA, "live.json"), summarize_live(s))
        print(json.dumps({k: (v.get("error") or f"mid={v['mid']:.0f} strength={v['strength']:.1f}") for k, v in s.items()}, ensure_ascii=False, indent=1))
        rebuild_index()
        sys.exit(0)
    try:
        run_loop()
    except KeyboardInterrupt:
        pass
