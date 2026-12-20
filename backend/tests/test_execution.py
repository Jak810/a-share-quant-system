import sys, unittest
from pathlib import Path
from datetime import date
from decimal import Decimal
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qiyun.execution import FeeSchedule, estimate_cost, t_plus_one_sellable, create_paper_order
from qiyun.models import Position, AuthorizationStage

class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.fees=FeeSchedule(date(2026,1,1),Decimal('0.0003'),Decimal('5'),Decimal('0.0005'),Decimal('0.00001'))
    def test_sell_stamp_duty_only_on_sell(self):
        buy=estimate_cost(Decimal('10000'), 'buy', self.fees)
        sell=estimate_cost(Decimal('10000'), 'sell', self.fees)
        self.assertEqual(buy.stamp_duty, Decimal('0.00'))
        self.assertGreater(sell.stamp_duty, Decimal('0.00'))
    def test_commission_minimum(self):
        self.assertEqual(estimate_cost(Decimal('100'), 'buy', self.fees).commission, Decimal('5.00'))
    def test_t_plus_one_same_day_locked(self):
        p=Position('600000',100,10,10,100)
        self.assertEqual(t_plus_one_sellable(p,date(2026,12,20),date(2026,12,20)),0)
    def test_analysis_cannot_create_order(self):
        with self.assertRaises(PermissionError): create_paper_order('600000','buy',100,Decimal('10'),'test',AuthorizationStage.ANALYSIS)
    def test_guarded_auto_not_supported(self):
        with self.assertRaises(PermissionError): create_paper_order('600000','buy',100,Decimal('10'),'test',AuthorizationStage.GUARDED_AUTO)
    def test_paper_order_not_submitted(self):
        o=create_paper_order('600000','buy',100,Decimal('10'),'paper test',AuthorizationStage.PAPER)
        self.assertEqual(o.status,'PAPER_ONLY_NOT_SUBMITTED')

if __name__ == '__main__': unittest.main()
