# -*- coding: utf-8 -*-
"""币本位计算器单测：python3 -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import calc  # noqa: E402

INST = {"ctVal": 100.0, "lotSz": 0.1, "minSz": 0.1, "tiers": [
    {"tier": 1, "minSz": 0, "maxSz": 2000, "mmr": 0.004},
    {"tier": 2, "minSz": 2000.1, "maxSz": 5000, "mmr": 0.005},
    {"tier": 3, "minSz": 5000.1, "maxSz": None, "mmr": 0.0075}]}


class CalcTest(unittest.TestCase):
    def test_tier(self):
        self.assertEqual(calc.tier_for(1500, INST["tiers"])["tier"], 1)
        self.assertEqual(calc.tier_for(2500, INST["tiers"])["tier"], 2)
        self.assertEqual(calc.tier_for(9000, INST["tiers"])["tier"], 3)

    def test_liq_3x_matches_closed_form(self):
        # 1/L 保证金开满时：多单 = E(1+mmr)/(1/L+1)，空单 = E(1−mmr)/(1−1/L)
        E, L, ct = 46000.0, 3, 100.0
        n = 1000; m = ct * n / (E * L)
        self.assertAlmostEqual(calc.liq_price("long", E, n, m, ct, 0.004), E * 1.004 / (1 / 3 + 1), places=6)
        self.assertAlmostEqual(calc.liq_price("short", E, n, m, ct, 0.004), E * 0.996 / (1 - 1 / 3), places=6)
        self.assertAlmostEqual(calc.liq_price("long", E, n, m, ct, 0.004) / E, 0.753, places=3)   # 3x 多单强平 ≈ −24.7%
        self.assertAlmostEqual(calc.liq_price("short", E, n, m, ct, 0.004) / E, 1.494, places=3)  # 3x 空单 ≈ +49.4%

    def test_size_by_risk(self):
        # 每张止损亏损 = 100·|1/E − 1/S|·S；预算 100 USD → 张数向下取 0.1
        E, S = 46493.0, 46122.0
        per = 100 * abs(1 / E - 1 / S) * S
        self.assertAlmostEqual(calc.size_by_risk(E, S, 100, 100, 0.1), int(100 / per / 0.1) * 0.1, places=6)
        self.assertAlmostEqual(calc.size_by_risk(E, S, 100, 100, 0.1) * per, 100, delta=per * 0.1)
        self.assertEqual(calc.size_by_risk(E, E, 100, 100, 0.1), 0)  # 止损=入场 → 无效

    def test_new_position_stop_loss_equals_budget(self):
        p = calc.new_position(46493, 46122, 48745, "long", 10000, 0.01, 3, INST)
        self.assertGreater(p["contracts"], 0)
        self.assertAlmostEqual(p["loss_at_stop_usd"], 100, delta=0.5)            # 止损亏损 ≈ 1% × 10000
        self.assertAlmostEqual(p["effective_lev"], 3.0, places=6)
        self.assertLess(p["liq_price"], p["stop_dist_pct"] * 0 + 46122)           # 强平价远在止损下方
        self.assertGreater(p["rr"], 5)                                            # 46,493→48,745 vs 止损 371

    def test_existing_half_close_moves_liq(self):
        p = calc.existing_position(50000, 1000, "long", 3, 46000, INST)
        self.assertLess(p["pnl_usd"], 0)                                          # 浮亏
        self.assertAlmostEqual(p["effective_lev"], 3.0 * 50000 / 46000, places=6)  # 币本位：保证金是 BTC，按美元算的杠杆随币价变
        self.assertEqual(p["half"]["contracts"], 500)
        self.assertLess(p["half"]["realized_usd"], 0)
        # 亏损时平一半：已实现亏损从保证金扣 → 剩余每张保证金变薄 → 强平价更近（不是更远）
        self.assertGreater(p["half"]["liq_price"], p["liq_price"])
        # 若把保证金补回到原一半（维持原杠杆），强平价与平仓前相同；需补的量 = 已实现亏损
        self.assertAlmostEqual(p["half"]["liq_price_if_margin_topped"], p["liq_price"], places=6)
        self.assertAlmostEqual(p["half"]["top_up_btc"], -p["half"]["realized_usd"] / 46000, places=9)


if __name__ == "__main__":
    unittest.main()
