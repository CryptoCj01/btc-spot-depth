# -*- coding: utf-8 -*-
"""离线检查分桶 / 共同范围 / 强弱指数 / 增减 逻辑：python3 -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import collector as c  # noqa: E402


def snap(mid, bid_levels, ask_levels):
    bids = [(p, q) for p, q in bid_levels]
    asks = [(p, q) for p, q in ask_levels]
    bn = sum(p * q for p, q in bids if p >= mid * 0.99); an = sum(p * q for p, q in asks if p <= mid * 1.01)
    return dict(ts=0, mid=mid, best_bid=max(p for p, _ in bids), best_ask=min(p for p, _ in asks), bids=bids, asks=asks,
                lo=min(p for p, _ in bids), hi=max(p for p, _ in asks), levels=len(bids) + len(asks),
                bid_n1=bn, ask_n1=an, strength=bn / (bn + an) * 100 if bn + an else None, ms=1)


class MetricsTest(unittest.TestCase):
    def test_bin_of(self):
        self.assertEqual(c.bin_of(46650, 46600), (46640, 20))
        self.assertEqual(c.bin_of(46660, 46600), (46660, 20))
        self.assertEqual(c.bin_of(48200, 46600), (48200, 100))   # 超过 ±500 → 100 档

    def test_strength(self):
        s = snap(100, [(99, 1)], [(101, 3)])  # 买 99 / 卖 303 → 24.6
        self.assertAlmostEqual(s["strength"], 99 / (99 + 303) * 100)

    def test_aggregate_common_range_partial_missing(self):
        obs = []
        for i in range(10):
            mid = 1000 + i * 0.1
            # A 所可见 [900,1100]；B 所可见 [990,1022]；Bybit 缺测
            a = snap(mid, [(900, 1), (995, 5), (999, 2)], [(1001, 2), (1010, 4), (1100, 1)])
            b = snap(mid, [(990, 1), (998, 3)], [(1002, 1), (1021, 1)])
            obs.append({"Binance": a, "OKX": b, "Bybit": dict(ts=0, error="x")})
        slot = c.aggregate(obs)
        self.assertEqual(slot["n_obs"], 10)
        self.assertIn("Bybit", slot["missing"])                # 缺测的所
        self.assertIn("Upbit", slot["missing"])                # 观测里根本没有的所同样记缺测
        self.assertNotIn("Binance", slot["missing"])
        self.assertTrue(slot["exchanges"]["Bybit"]["missing"])
        self.assertAlmostEqual(slot["exchanges"]["OKX"]["lo"], 990)
        self.assertAlmostEqual(slot["exchanges"]["OKX"]["hi"], 1021)
        bins = {b[0]: b for b in slot["bins"]}
        # [1000,1020) 卖：A 1001×2+1010×4 = 6042；B 1002×1（1021 落在下一桶）；两所都覆盖 → 完整
        self.assertEqual(bins[1000][3], 6042 + 1002); self.assertEqual((bins[1000][4], bins[1000][5]), (2, 0))
        # [980,1000) 买：A 995×5+999×2 = 6973；B 共同范围 lo=990 看不到整桶 → 只有 A → partial
        self.assertEqual(bins[980][2], 4975 + 1998); self.assertEqual((bins[980][4], bins[980][5]), (1, 1))
        # [900,920) 买：只有 A 覆盖
        self.assertEqual((bins[900][2], bins[900][4], bins[900][5]), (900, 1, 1))
        # [1020,1040) 卖 1021：B hi=1021 < 1040 不覆盖，A 该桶无挂单 → 总额 0 → 不输出
        self.assertNotIn(1020, bins)
        # 整体强弱：(6973+2994) / (6973+2994+6042+1002)
        self.assertAlmostEqual(slot["strength"], (6973 + 2994) / (6973 + 2994 + 6042 + 1002) * 100, places=0)
        # 每所明细只含完整落在其共同范围内的桶：B 只应有 [1000,1020)
        self.assertEqual([b[0] for b in slot["exchanges"]["OKX"]["bins"]], [1000])

    def test_min_obs(self):
        self.assertIsNone(c.aggregate([{"Binance": snap(100, [(99, 1)], [(101, 1)])} for _ in range(7)]))

    def test_delta_only_on_matching_full_bins(self):
        prev = dict(bins=[[1000, 20, 0, 300, 2, 0], [980, 20, 500, 0, 1, 1], [960, 20, 400, 0, 2, 0]])
        cur = dict(bins=[[1000, 20, 0, 350, 2, 0], [980, 20, 520, 0, 1, 1], [960, 20, 450, 0, 1, 0], [940, 20, 100, 0, 2, 0]])
        c.add_delta(cur, prev)
        self.assertEqual(cur["bins"][0][6:], [0, 50])          # 同桶、完整、所数相同 → 有增减
        self.assertEqual(cur["bins"][1][6:], [None, None])     # partial 桶不比
        self.assertEqual(cur["bins"][2][6:], [None, None])     # 覆盖所数变了（2→1）不比
        self.assertEqual(cur["bins"][3][6:], [None, None])     # 上一时段无此桶


if __name__ == "__main__":
    unittest.main()
