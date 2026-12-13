import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd

from ezquant.jiucaishuo_live import (
    build_jiucaishuo_valuation_board,
    get_jiucaishuo_index_valuations,
    get_jiucaishuo_performance,
    merge_valuation_sources,
    normalize_index_code,
)


class JiucaishuoLiveTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self._cache_dir = Path(self._temp.name)

    def tearDown(self):
        self._temp.cleanup()

    def test_fetches_requested_snapshot_from_categories(self):
        categories = Mock()
        categories.raise_for_status.return_value = None
        categories.json.return_value = {
            "categories": [{"key": "jx"}],
        }
        snapshot = Mock()
        snapshot.raise_for_status.return_value = None
        snapshot.json.return_value = {
            "rows": [{
                "code": "000300.SH",
                "pe": 13.62,
                "pe_pct": 69.44,
                "pb": 1.33,
                "pb_pct": 22.57,
            }],
        }

        with patch(
            "ezquant.jiucaishuo_live.requests.get",
            side_effect=[categories, snapshot],
        ), patch(
            "ezquant.jiucaishuo_live.CACHE_DIR",
            self._cache_dir,
        ), patch(
            "ezquant.jiucaishuo_live.VALUATION_CACHE_PATH",
            self._cache_dir / "valuations.json",
        ):
            result = get_jiucaishuo_index_valuations(["000300.SH"])

        self.assertEqual(result["000300"]["pe_pct"], 69.44)
        self.assertEqual(result["000300"]["pb_pct"], 22.57)

    def test_extracts_latest_drawdown_from_performance_series(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "period": "y10",
            "has_data": True,
            "max_drawdown": -45.6,
            "start": "2016-12-05",
            "end": "2026-12-04",
            "series": [
                {"date": "2026-12-03", "drawdown": -30.0},
                {"date": "2026-12-04", "drawdown": -31.02},
            ],
        }

        with patch(
            "ezquant.jiucaishuo_live.requests.get",
            return_value=response,
        ), patch(
            "ezquant.jiucaishuo_live.CACHE_DIR",
            self._cache_dir,
        ):
            result = get_jiucaishuo_performance("000300.SH")

        self.assertEqual(result["current_drawdown"], -31.02)
        self.assertEqual(result["max_drawdown"], -45.6)

    def test_builds_board_with_source_units_and_period(self):
        board = build_jiucaishuo_valuation_board(
            {"沪深300": "000300.SH"},
            {"沪深300": {"ETF": "510300"}},
            {
                "000300": {
                    "code": "000300.SH",
                    "pe": 13.62,
                    "pe_pct": 69.44,
                    "pb": 1.33,
                    "pb_pct": 22.57,
                    "xilv": 3.1,
                    "roe": 0.0982,
                    "insufficient": True,
                    "start_date": "2024-09-23",
                },
            },
            {
                "000300": {
                    "current_drawdown": -31.02,
                    "start": "2016-12-05",
                    "end": "2026-12-04",
                },
            },
        )
        row = board.iloc[0]

        self.assertEqual(row["PE百分位"], 69.44)
        self.assertEqual(row["股息率"], 3.1)
        self.assertAlmostEqual(row["ROE"], 9.82)
        self.assertEqual(row["估值区间"], "自 2024-09-23")
        self.assertEqual(row["当前回撤"], -31.02)

    def test_normalizes_external_index_code_aliases(self):
        self.assertEqual(normalize_index_code("CSIH30533"), "H30533")
        self.assertEqual(normalize_index_code("H30533.CSI"), "H30533")
        self.assertEqual(normalize_index_code("HKHSTECH"), "HSTECH")
        self.assertEqual(normalize_index_code("HSTECH.HI"), "HSTECH")
        self.assertEqual(normalize_index_code("881003.WI"), "881003")

    def test_falls_back_to_eggroll_for_zero_jiucaishuo_valuation(self):
        index_pool = {"新能源车": "399417.SZ"}
        jiucaishuo = {
            "399417": {
                "code": "399417.SZ",
                "pe": 0,
                "pe_pct": 0,
                "pb": 0,
                "pb_pct": 0,
                "xilv": 0,
                "roe": 0.0806,
                "desc": "极高",
                "update_time": "2026-12-04",
            },
        }
        danjuan = pd.DataFrame([{
            "index_code": "SZ399417",
            "name": "新能源车",
            "PE": 16.004,
            "PB": 2.2667,
            "PE_percentile": 0.0308,
            "PB_percentile": 0.1704,
            "ROE": 0.1416,
            "dividend_yield": 0.021,
            "valuation_status": "low",
            "valuation_date": "12-04",
        }])

        merged = merge_valuation_sources(
            index_pool,
            jiucaishuo,
            danjuan,
            {"新能源车": "SZ399417"},
        )
        board = build_jiucaishuo_valuation_board(
            index_pool,
            {},
            merged,
            {
                "399417": {
                    "current_drawdown": -54.3,
                    "max_drawdown": -64.2,
                    "start": "2016-12-05",
                    "end": "2026-12-04",
                },
            },
        )
        row = board.iloc[0]

        self.assertEqual(row["代码"], "SZ399417")
        self.assertAlmostEqual(row["PE"], 16.004)
        self.assertAlmostEqual(row["PE百分位"], 3.08)
        self.assertAlmostEqual(row["PB百分位"], 17.04)
        self.assertAlmostEqual(row["PE评分"], 9.692)
        self.assertAlmostEqual(row["PB评分"], 8.296)
        # 估值评分 = (PE评分 + PB评分) / 2
        self.assertAlmostEqual(
            row["估值评分"], (9.692 + 8.296) / 2
        )
        self.assertAlmostEqual(row["回撤评分"], 54.3 / 64.2 * 10)
        self.assertEqual(row["估值状态"], "低估")
        self.assertEqual(row["数据来源"], "韭圈儿 + 蛋卷补缺")

    def test_zero_percentile_is_valid_and_drawdown_score_uses_history_max(self):
        board = build_jiucaishuo_valuation_board(
            {"中概互联50": "H30533.CSI"},
            {},
            {
                "H30533": {
                    "code": "H30533.CSI",
                    "pe": 12,
                    "pe_pct": 0,
                    "pb": 1.67,
                    "pb_pct": 0,
                },
            },
            {
                "H30533": {
                    "current_drawdown": -20,
                    "max_drawdown": -50,
                    "start": "2016-12-05",
                    "end": "2026-12-04",
                },
            },
        )

        self.assertEqual(board.iloc[0]["PE评分"], 10)
        self.assertEqual(board.iloc[0]["PB评分"], 10)
        self.assertEqual(board.iloc[0]["估值评分"], 10)
        self.assertEqual(board.iloc[0]["回撤评分"], 4)

    def test_drawdown_score_caps_current_drawdown_at_historical_max(self):
        board = build_jiucaishuo_valuation_board(
            {"中概互联50": "H30533.CSI"},
            {},
            {},
            {
                "H30533": {
                    "current_drawdown": -120,
                    "max_drawdown": -100,
                },
            },
        )

        self.assertEqual(board.iloc[0]["回撤评分"], 10)

    def test_averages_pe_pb_scores_and_classifies(self):
        index_pool = {
            "低分": "LOW",
            "缺回撤": "MISSING",
            "12分": "TWELVE",
            "16分": "SIXTEEN",
            "满分": "MAXIMUM",
        }
        valuations = {
            # PE 1 / PB 2  -> 估值 1.5
            "LOW": {"pe": 1, "pe_pct": 90, "pb": 1, "pb_pct": 80},
            # PE 8 / PB 6  -> 估值 7.0
            "MISSING": {"pe": 1, "pe_pct": 20, "pb": 1, "pb_pct": 40},
            # PE 8 / PB 6  -> 估值 7.0
            "TWELVE": {"pe": 1, "pe_pct": 20, "pb": 1, "pb_pct": 40},
            # PE 10 / PB 8 -> 估值 9.0
            "SIXTEEN": {"pe": 1, "pe_pct": 0, "pb": 1, "pb_pct": 20},
            # PE 10 / PB 10 -> 估值 10.0
            "MAXIMUM": {"pe": 1, "pe_pct": 0, "pb": 1, "pb_pct": 0},
        }
        performances = {
            "LOW": {"current_drawdown": -20, "max_drawdown": -100},
            "TWELVE": {"current_drawdown": -20, "max_drawdown": -50},
            "SIXTEEN": {"current_drawdown": -30, "max_drawdown": -50},
            "MAXIMUM": {"current_drawdown": -50, "max_drawdown": -50},
        }

        board = build_jiucaishuo_valuation_board(
            index_pool,
            {},
            valuations,
            performances,
        )

        self.assertEqual(
            board["指数"].tolist(),
            ["满分", "16分", "12分", "低分", "缺回撤"],
        )
        # 满分：估值 10 + 回撤 10 = 20
        self.assertEqual(board.iloc[0]["估值评分"], 10)
        self.assertEqual(board.iloc[0]["总评分"], 20)
        self.assertEqual(board.iloc[0]["评分档位"], "高性价比")
        # 16分：估值 9 + 回撤 6 = 15
        self.assertAlmostEqual(board.iloc[1]["估值评分"], 9)
        self.assertEqual(board.iloc[1]["总评分"], 15)
        self.assertEqual(board.iloc[1]["评分档位"], "偏高")
        # 12分：估值 7 + 回撤 4 = 11
        self.assertAlmostEqual(board.iloc[2]["估值评分"], 7)
        self.assertEqual(board.iloc[2]["总评分"], 11)
        self.assertEqual(board.iloc[2]["评分档位"], "中等")
        # 低分：估值 1.5 + 回撤 2 = 3.5
        self.assertAlmostEqual(board.iloc[3]["估值评分"], 1.5)
        self.assertEqual(board.iloc[3]["总评分"], 3.5)
        self.assertEqual(board.iloc[3]["评分档位"], "低性价比")
        # 缺回撤：总评分留空
        self.assertAlmostEqual(board.iloc[4]["估值评分"], 7)
        self.assertTrue(pd.isna(board.iloc[4]["总评分"]))
        self.assertTrue(pd.isna(board.iloc[4]["评分档位"]))

    def test_valuation_score_requires_both_pe_and_pb(self):
        board = build_jiucaishuo_valuation_board(
            {"只有PE": "ONLYPE", "都缺": "NONE"},
            {},
            {
                "ONLYPE": {"pe": 1, "pe_pct": 20},
                "NONE": {"pe": 1, "pe_pct": 20},
            },
            {
                "ONLYPE": {"current_drawdown": -20, "max_drawdown": -50},
                "NONE": {"current_drawdown": -20, "max_drawdown": -50},
            },
        ).set_index("指数")

        # PE 有值、PB 缺失 -> 估值评分不按 0 分计算，而是留空
        self.assertAlmostEqual(board.loc["只有PE", "PE评分"], 8)
        self.assertTrue(pd.isna(board.loc["只有PE", "PB评分"]))
        self.assertTrue(pd.isna(board.loc["只有PE", "估值评分"]))
        self.assertTrue(pd.isna(board.loc["只有PE", "总评分"]))

        # 两项都缺 -> 同样留空
        self.assertTrue(pd.isna(board.loc["都缺", "估值评分"]))

    def test_valuation_score_is_capped_at_ten(self):
        board = build_jiucaishuo_valuation_board(
            {"满分": "MAX"},
            {},
            {"MAX": {"pe": 1, "pe_pct": 0, "pb": 1, "pb_pct": 0}},
            {"MAX": {"current_drawdown": -50, "max_drawdown": -50}},
        )

        self.assertEqual(board.iloc[0]["估值评分"], 10)
        self.assertEqual(board.iloc[0]["总评分"], 20)


if __name__ == "__main__":
    unittest.main()
