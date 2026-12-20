# -*- coding: utf-8 -*-
"""币本位逆势合约（OKX BTC-USD-SWAP，面值 ctVal 美元 / 张，保证金与盈亏以 BTC 计）的仓位与强平计算。纯函数，无 IO。

记号：E 入场价，S 止损价，T 目标价，P 现价，n 张数，m 保证金(BTC)，L 杠杆，mmr 维持保证金率（按张数分层）。
  多单权益(BTC) = m + ctVal·n·(1/E − 1/P)   空单权益 = m + ctVal·n·(1/P − 1/E)
  维持保证金(BTC) = ctVal·n/P·mmr；逐仓强平：权益 = 维持保证金
  → 多单强平价 = ctVal·n(1+mmr)/(m + ctVal·n/E)   空单强平价 = ctVal·n(1−mmr)/(ctVal·n/E − m)
  按 1/L 保证金开满时化简：多单 = E(1+mmr)/(1/L + 1)，空单 = E(1−mmr)/(1 − 1/L)
"""
import math


def tier_for(n, tiers):
    """tiers: [{'minSz','maxSz'(None=∞),'mmr',...}]，按张数取档"""
    for t in tiers:
        if n >= t["minSz"] and (t.get("maxSz") is None or n <= t["maxSz"]):
            return t
    return tiers[-1]


def liq_price(direction, entry, n, margin_btc, ct_val, mmr):
    face = ct_val * n
    if direction == "long":
        den = margin_btc + face / entry
        return None if den <= 0 else face * (1 + mmr) / den
    den = face / entry - margin_btc
    return None if den <= 0 else face * (1 - mmr) / den


def size_by_risk(entry, stop, risk_usd, ct_val, lot_sz):
    """止损时亏损（USD，按止损价折算）= 风险预算 → 张数（向下取整到 lot_sz）"""
    loss_per_ct = ct_val * abs(1 / entry - 1 / stop) * stop
    if loss_per_ct <= 0:
        return 0.0
    return math.floor(risk_usd / loss_per_ct / lot_sz) * lot_sz


def round_lot(x, lot_sz):
    return math.floor(x / lot_sz) * lot_sz


def new_position(entry, stop, target, direction, equity_usd, risk_pct, lev, inst):
    ct_val, lot_sz, tiers = inst["ctVal"], inst.get("lotSz", 0.1), inst["tiers"]
    risk_usd = equity_usd * risk_pct
    n = size_by_risk(entry, stop, risk_usd, ct_val, lot_sz)
    n = max(n, inst.get("minSz", 0.1)) if n >= inst.get("minSz", 0.1) else 0
    if n <= 0:
        return {"contracts": 0, "note": "风险预算不足 1 张或止损无效"}
    margin_btc = ct_val * n / (entry * lev)
    mmr = tier_for(n, tiers)["mmr"]
    liq = liq_price(direction, entry, n, margin_btc, ct_val, mmr)
    risk_btc = ct_val * n * abs(1 / entry - 1 / stop)
    notional_usd = ct_val * n                                   # 逆势合约：名义 = 面值 × 张数，与价格无关
    return {"contracts": n, "risk_usd": risk_usd, "loss_at_stop_usd": round(risk_btc * stop, 2), "margin_btc": margin_btc, "margin_usd": margin_btc * entry,
            "notional_usd": notional_usd, "effective_lev": notional_usd / (margin_btc * entry),
            "tier": tier_for(n, tiers)["tier"], "mmr": mmr, "liq_price": liq, "liq_dist_pct": (liq / entry - 1) * 100 if liq else None,
            "stop_dist_pct": (stop / entry - 1) * 100, "rr": (abs(1 / target - 1 / entry) / abs(1 / entry - 1 / stop)) if target else None}


def existing_position(entry, n, direction, lev, price, inst, margin_btc=None):
    ct_val, tiers = inst["ctVal"], inst["tiers"]
    m = margin_btc if margin_btc is not None else ct_val * n / (entry * lev)
    mmr = tier_for(n, tiers)["mmr"]
    pnl_btc = ct_val * n * ((1 / entry - 1 / price) if direction == "long" else (1 / price - 1 / entry))
    liq = liq_price(direction, entry, n, m, ct_val, mmr)
    # 平一半（按现价）：已实现盈亏留在保证金里。注意：亏损时平一半，剩余每张保证金变薄 → 强平价反而更近；
    # 若把保证金补回到原来一半（维持原杠杆），强平价与平仓前相同。
    n2 = round_lot(n / 2, inst.get("lotSz", 0.1))
    realized = ct_val * (n - n2) * ((1 / entry - 1 / price) if direction == "long" else (1 / price - 1 / entry))
    m2 = m * (n2 / n) + realized
    liq2 = liq_price(direction, entry, n2, m2, ct_val, tier_for(n2, tiers)["mmr"]) if n2 > 0 else None
    liq2_top = liq_price(direction, entry, n2, m * n2 / n, ct_val, tier_for(n2, tiers)["mmr"]) if n2 > 0 else None
    return {"margin_btc": m, "margin_usd": m * price, "notional_usd": ct_val * n, "effective_lev": (ct_val * n) / (m * price) if m else None,
            "pnl_btc": pnl_btc, "pnl_usd": pnl_btc * price, "pnl_pct_margin": pnl_btc / m * 100 if m else None, "tier": tier_for(n, tiers)["tier"], "mmr": mmr,
            "liq_price": liq, "liq_dist_pct": (liq / price - 1) * 100 if liq else None,
            "half": {"contracts": n2, "realized_usd": realized * price, "margin_btc": m2, "liq_price": liq2, "liq_dist_pct": (liq2 / price - 1) * 100 if liq2 else None,
                     "liq_price_if_margin_topped": liq2_top, "top_up_btc": (m * n2 / n) - m2}}
