# -*- coding: utf-8 -*-
"""Wyckoff 日线背景状态机单测"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from decision import wyckoff_phase  # noqa: E402


def series(closes, n=70):
    """按收盘构造 high=close+2 / low=close-2 的日线数组"""
    c = [110.0] * n
    for i, v in closes.items():
        c[i] = v
    h = [v + 2 for v in c]; l = [v - 2 for v in c]
    return h, l, c, n, ["d%d" % i for i in range(n)]


class WyckoffTest(unittest.TestCase):
    def base(self, extra, prev_sup=None, prev_phase=None):
        closes = {}
        closes[20] = 96      # SC：低 94
        closes[25] = 136     # AR：高 138
        for i in range(26, 41):
            closes[i] = 105  # ST：低 103，守住支撑
        closes.update(extra)
        return wyckoff_phase(prev_sup, prev_phase, *series(closes))

    def test_range_b(self):
        w = self.base({})
        self.assertEqual(w["phase"], "B箱体震荡")
        self.assertEqual(w["support"], 94)
        self.assertEqual(w["resistance"], 138)
        self.assertIn("中性", w["license"])

    def test_spring_confirmed(self):
        # 收盘跌破旧支撑 95：2 天后收回 → C 弹簧
        w = self.base({50: 93, 51: 94, 52: 103}, prev_sup=95)
        self.assertEqual(w["phase"], "C弹簧确认")
        self.assertEqual(w["license"], "多头优先")

    def test_breakdown(self):
        # 收盘在旧支撑下方 ≥3 日、样本内未收回 → 破位
        extra = dict(zip(range(64, 70), [93, 94, 92, 91, 90, 91]))
        w = self.base(extra, prev_sup=95)
        self.assertEqual(w["phase"], "破位")
        self.assertEqual(w["license"], "空头优先")

    def test_breakdown_then_rebuild(self):
        # 破位超过 3 日后收回 → 不自动重建多头假设，回到中性箱体
        extra = dict(zip(range(50, 54), [93, 94, 92, 91]))
        w = self.base(extra, prev_sup=95)
        self.assertEqual(w["phase"], "B箱体重建")
        self.assertIn("中性", w["license"])

    def test_spring_watch(self):
        # 旧支撑下方未满 3 日 → 观察中
        w = self.base({68: 93, 69: 94}, prev_sup=95)
        self.assertEqual(w["phase"], "C弹簧观察")

    def test_breakout_phase_d(self):
        # 收盘站上阻力线（AR 锚定在 SC 后 30 根内，不受突破 K 影响）→ D
        w = self.base({55: 145})
        self.assertEqual(w["phase"], "D强势初现")
        self.assertEqual(w["license"], "趋势多")

    def test_license_persists_from_prev(self):
        # 上一期 C 弹簧许可：无新破位/突破时保持多头优先
        w = self.base({}, prev_sup=90, prev_phase="C弹簧确认")
        self.assertEqual(w["phase"], "C弹簧确认")
        self.assertEqual(w["license"], "多头优先")


if __name__ == "__main__":
    unittest.main()
