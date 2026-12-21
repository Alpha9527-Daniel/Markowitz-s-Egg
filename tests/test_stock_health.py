"""个股诊断：周转/偿债指标 + 行业专属指标窗口。"""
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generators.stock_diagnosis import (
    _health, _industry_group, _report_any, _ttm,
)


def _statements():
    """2025Q3 为最新期的简化三表（单位：元）。"""
    income = pd.DataFrame({
        "报告日": [20250930, 20241231, 20240930],
        "营业总收入": [300.0, 360.0, 270.0],   # TTM = 300+360-270 = 390
        "营业成本": [180.0, 220.0, 165.0],     # TTM = 235
        "利润总额": [75.0, 90.0, 67.5],
        "利息费用": [3.0, 4.0, 3.0],
        "管理费用": [15.0, 18.0, 13.5],
        "研发费用": [9.0, 10.0, 7.5],
        "销售费用": [18.0, 22.0, 16.5],
        "归属于母公司所有者的净利润": [60.0, 72.0, 54.0],
        "投资收益": [6.0, 7.0, 5.0],
        "手续费及佣金净收入": [7.5, 9.0, 6.75],
    })
    balance = pd.DataFrame({
        "报告日": [20250930, 20241231, 20240930],
        "应收账款": [30.0, 28.0, 27.0],       # 均值 28.5
        "存货": [50.0, 48.0, 46.0],           # 均值 48
        "应付账款": [40.0, 38.0, 36.0],       # 均值 38
        "资产总计": [500.0, 480.0, 450.0],    # 均值 475
        "流动资产合计": [200.0, 190.0, 180.0],
        "流动负债合计": [100.0, 96.0, 90.0],
        "短期借款": [20.0, 18.0, 16.0],
        "长期借款": [30.0, 28.0, 26.0],
        "应付债券": [10.0, 10.0, 10.0],
        "一年内到期的非流动负债": [5.0, 4.0, 4.0],
        "所有者权益合计": [250.0, 240.0, 220.0],
        "预收款项": [5.0, 4.0, 4.0],
        "合同负债": [25.0, 22.0, 20.0],
        "固定资产净额": [120.0, 110.0, 100.0],
        "少数股东权益": [25.0, 24.0, 22.0],
        "客户存款(吸收存款)": [300.0, 290.0, 280.0],
        "发放贷款及垫款净额": [210.0, 200.0, 190.0],
        "减:贷款损失准备": [6.0, 5.5, 5.0],
        "负债合计": [250.0, 240.0, 230.0],
    })
    cash = pd.DataFrame({
        "报告日": [20250930, 20241231, 20240930],
        "销售商品、提供劳务收到的现金": [300.0, 380.0, 280.0],
        "购建固定资产、无形资产和其他长期资产所支付的现金": [18.0, 20.0, 15.0],
    })
    abstract = pd.DataFrame({
        "指标": ["经营现金流量净额", "归母净利润"],
        "20251231": [80.0, 80.0],
        "20250930": [60.0, 60.0],
        "20241231": [72.0, 72.0],
        "20240930": [54.0, 54.0],
    })
    return abstract, balance, income, cash


class HelperTest(unittest.TestCase):
    def test_ttm_uses_prior_year_same_period(self):
        s = {"20251231": 400.0, "20250930": 300.0, "20241231": 360.0, "20240930": 270.0}
        self.assertAlmostEqual(_ttm(s, "20250930"), 390.0)
        self.assertAlmostEqual(_ttm(s, "20251231"), 400.0)
        self.assertIsNone(_ttm(s, "20260331"))

    def test_report_any_falls_back_to_combined_column(self):
        df = pd.DataFrame({
            "报告日": [20260930, 20250930],
            "固定资产净额": [float("nan"), float("nan")],
            "固定资产及清理合计": [123.0, 111.0],
        })
        out = _report_any(df, "固定资产净额", "固定资产及清理合计")
        self.assertEqual(out, {"20260930": 123.0, "20250930": 111.0})

    def test_industry_groups(self):
        self.assertEqual(_industry_group("银行"), "bank")
        self.assertEqual(_industry_group("非银金融"), "nonbank")
        self.assertEqual(_industry_group("食品饮料"), "consumer")
        self.assertEqual(_industry_group("房地产"), "realestate")
        self.assertEqual(_industry_group("有色金属"), "cyclical")
        self.assertEqual(_industry_group("公用事业"), "utility")
        self.assertEqual(_industry_group("电力设备"), "tech")
        self.assertEqual(_industry_group("传媒"), "default")
        self.assertEqual(_industry_group(""), "default")


class HealthTest(unittest.TestCase):
    def test_operations_ttm_turnover(self):
        abstract, balance, income, cash = _statements()
        h = _health(abstract, balance, income, cash, {}, industry="食品饮料")
        ops = {x["key"]: x for x in h["operations"]}
        # 应收周转天数 = 均值 28.5 / TTM 390 * 365 ≈ 26.7 天
        self.assertAlmostEqual(ops["arDays"]["value"], 28.5 / 390 * 365, places=1)
        # 存货周转天数 = 均值 48 / TTM 235 * 365 ≈ 74.6 天
        self.assertAlmostEqual(ops["invDays"]["value"], 48 / 235 * 365, places=1)
        # 总资产周转率 = TTM 390 / 均值 475 ≈ 0.82
        self.assertAlmostEqual(ops["taTurn"]["value"], 390 / 475, places=2)
        # 收现比 = TTM 销售收现 300+380-280=400 / 390
        self.assertAlmostEqual(ops["salesCash"]["value"], 400 / 390 * 100, places=1)
        # 流动比率 200/100、有息负债率 (20+30+10+5)/500
        self.assertAlmostEqual(ops["currentRatio"]["value"], 2.0, places=2)
        self.assertAlmostEqual(ops["intDebt"]["value"], 65 / 500 * 100, places=1)
        # 利息保障倍数 = (TTM 利润总额 75+90-67.5=97.5 + TTM 利息 3+4-3=4) / 4
        self.assertAlmostEqual(ops["intCover"]["value"], (97.5 + 4) / 4, places=1)

    def test_food_inventory_not_flagged_red(self):
        abstract, balance, income, cash = _statements()
        h = _health(abstract, balance, income, cash, {}, industry="食品饮料")
        inv = next(x for x in h["operations"] if x["key"] == "invDays")
        self.assertEqual(inv["light"], "na")
        self.assertIn("行业特性", inv["threshold"])

    def test_industry_window_switches_by_industry(self):
        abstract, balance, income, cash = _statements()
        bank = _health(abstract, balance, income, cash, {}, industry="银行")
        self.assertEqual(bank["industry_window"]["group"], "bank")
        self.assertEqual(bank["operations"], [])  # 金融企业不看周转率
        self.assertEqual([x["key"] for x in bank["industry_window"]["items"]],
                         ["ltd", "provisionLoan", "costIncome", "depositLiab", "nonInterest"])
        tech = _health(abstract, balance, income, cash, {}, industry="电子")
        self.assertEqual(tech["industry_window"]["title"], "科技制造 · 研发与周转")
        self.assertIn("rdRate", [x["key"] for x in tech["industry_window"]["items"]])
        consumer = _health(abstract, balance, income, cash, {}, industry="食品饮料")
        self.assertEqual(consumer["industry_window"]["title"], "消费 · 品牌与渠道")

    def test_missing_income_still_safe(self):
        abstract, balance, _, _ = _statements()
        h = _health(abstract, balance, None, None, {}, industry="机械设备")
        self.assertEqual(h["summary"]["level"], "ok")
        for x in h["operations"]:
            if x["value"] is None:
                self.assertEqual(x["text"], "—")


if __name__ == "__main__":
    unittest.main()
