import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qiyun.breadth import calculate_market_breadth, rank_sector_strength
from qiyun.portfolio import pairwise_correlations


class BreadthTests(unittest.TestCase):
    def test_market_breadth_excludes_suspended_and_uses_explicit_limit_flags(self):
        rows = [
            {"code":"A","change_pct":2.0,"amount":100,"suspended":False,"limit_up":True,"limit_down":False},
            {"code":"B","change_pct":-1.0,"amount":50,"suspended":False,"limit_up":False,"limit_down":True},
            {"code":"C","change_pct":0.0,"amount":0,"suspended":False,"limit_up":False,"limit_down":False},
            {"code":"D","change_pct":0.0,"amount":0,"suspended":True,"limit_up":False,"limit_down":False},
        ]
        result = calculate_market_breadth(rows)
        self.assertEqual((result.advancing,result.declining,result.unchanged),(1,1,1))
        self.assertEqual(result.excluded_count,1)
        self.assertEqual(result.limit_up,1)
        self.assertEqual(result.limit_down,1)
        self.assertAlmostEqual(result.top10_amount_share,1.0)

    def test_duplicate_codes_rejected(self):
        row={"code":"A","change_pct":1,"amount":10}
        with self.assertRaises(ValueError): calculate_market_breadth([row,row])

    def test_sector_ranking_relative_strength(self):
        rows=[]
        sectors={}
        for i,v in enumerate((2,3,1,-1,-2,-1)):
            code=f"{i:06d}"
            rows.append({"code":code,"change_pct":v,"amount":100})
            sectors[code]="强势行业" if i<3 else "弱势行业"
        ranked=rank_sector_strength(rows,sectors,market_average_change_pct=0)
        self.assertEqual(ranked[0].sector,"强势行业")
        self.assertGreater(ranked[0].relative_strength_pct,0)


class PortfolioCorrelationTests(unittest.TestCase):
    def test_perfect_positive_correlation_and_warning(self):
        dates=[f"d{i}" for i in range(25)]
        a={d:i/1000 for i,d in enumerate(dates)}
        b={d:2*i/1000 for i,d in enumerate(dates)}
        result=pairwise_correlations({"A":a,"B":b},20)
        self.assertEqual(len(result),1)
        self.assertAlmostEqual(result[0].correlation,1.0)
        self.assertIsNotNone(result[0].warning)

    def test_missing_dates_are_not_filled_with_zero(self):
        a={f"d{i}":i/100 for i in range(10)}
        b={f"d{i}":i/100 for i in range(8)}
        self.assertEqual(pairwise_correlations({"A":a,"B":b},9),())

    def test_zero_variance_pair_is_omitted(self):
        dates=[f"d{i}" for i in range(20)]
        a={d:0.01 for d in dates}
        b={d:i/100 for i,d in enumerate(dates)}
        self.assertEqual(pairwise_correlations({"A":a,"B":b},20),())


if __name__ == '__main__': unittest.main()
