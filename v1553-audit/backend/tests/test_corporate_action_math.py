import unittest
from decimal import Decimal
from qiyun.corporate_action_math import calculate_cash_dividend, calculate_cash_movement, calculate_split_adjustments


class CashMovementCalculationTests(unittest.TestCase):
    def test_deposit_net_cash(self):
        r = calculate_cash_movement(direction="DEPOSIT", principal="1000.00", fee="2.50", current_cash="500")
        self.assertEqual(r.cash_delta, Decimal("997.50"))
        self.assertEqual(r.cash_after, Decimal("1497.50"))

    def test_withdrawal_includes_fee(self):
        r = calculate_cash_movement(direction="WITHDRAWAL", principal="90", fee="10", current_cash="100")
        self.assertEqual(r.cash_delta, Decimal("-100"))
        self.assertEqual(r.cash_after, Decimal("0"))

    def test_withdrawal_over_cash_rejected(self):
        with self.assertRaisesRegex(ValueError, "exceeds available cash"):
            calculate_cash_movement(direction="WITHDRAWAL", principal="90", fee="10.01", current_cash="100")

    def test_invalid_direction_boolean_and_nonfinite_rejected(self):
        for kwargs in (
            dict(direction="TRANSFER", principal="1", fee="0", current_cash="1"),
            dict(direction="DEPOSIT", principal=True, fee="0", current_cash="1"),
            dict(direction="DEPOSIT", principal="NaN", fee="0", current_cash="1"),
        ):
            with self.assertRaises(ValueError):
                calculate_cash_movement(**kwargs)


class DividendCalculationTests(unittest.TestCase):
    def test_gross_withholding_and_net(self):
        r = calculate_cash_dividend(eligible_quantity=100, gross_per_share="0.25", withholding_rate="0.20")
        self.assertEqual(r.gross_amount, Decimal("25.00"))
        self.assertEqual(r.withholding_amount, Decimal("5.0000"))
        self.assertEqual(r.net_amount, Decimal("20.0000"))

    def test_bool_quantity_and_rate_above_one_rejected(self):
        with self.assertRaises(ValueError):
            calculate_cash_dividend(eligible_quantity=True, gross_per_share="1", withholding_rate="0")
        with self.assertRaises(ValueError):
            calculate_cash_dividend(eligible_quantity=100, gross_per_share="1", withholding_rate="1.01")


class SplitCalculationTests(unittest.TestCase):
    def test_two_for_one_split_preserves_cost_basis(self):
        r = calculate_split_adjustments(lots=[{"lot_id":"l1","instrument":"600000.SH","quantity":100,"unit_cost":"12.50"}], numerator=2, denominator=1)
        self.assertEqual(r[0].new_quantity, 200)
        self.assertEqual(r[0].new_unit_cost, Decimal("6.25"))
        self.assertEqual(r[0].total_cost_basis, Decimal("1250.00"))

    def test_reverse_split_preserves_cost_basis(self):
        r = calculate_split_adjustments(lots=[{"lot_id":"l1","instrument":"600000.SH","quantity":200,"unit_cost":"6.25"}], numerator=1, denominator=2)
        self.assertEqual(r[0].new_quantity, 100)
        self.assertEqual(r[0].new_unit_cost, Decimal("12.50"))

    def test_fractional_result_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "fractional"):
            calculate_split_adjustments(lots=[{"lot_id":"l1","instrument":"600000.SH","quantity":101,"unit_cost":"10"}], numerator=3, denominator=2)

    def test_duplicate_lot_and_bool_ratio_rejected(self):
        lot={"lot_id":"l1","instrument":"600000.SH","quantity":100,"unit_cost":"10"}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            calculate_split_adjustments(lots=[lot,lot], numerator=2, denominator=1)
        with self.assertRaises(ValueError):
            calculate_split_adjustments(lots=[lot], numerator=True, denominator=1)

    def test_recurring_unit_cost_keeps_exact_total_basis(self):
        r = calculate_split_adjustments(lots=[{"lot_id":"l1","instrument":"600000.SH","quantity":2,"unit_cost":"10"}], numerator=3, denominator=2)
        self.assertEqual(r[0].new_quantity, 3)
        self.assertEqual(r[0].total_cost_basis, Decimal("20"))
        self.assertGreaterEqual(len(str(r[0].new_unit_cost).split(".")[1]), 45)

    def test_float_money_rejected(self):
        with self.assertRaises(ValueError):
            calculate_cash_movement(direction="DEPOSIT", principal=1.1, fee="0", current_cash="0")

    def test_empty_lots(self):
        self.assertEqual(calculate_split_adjustments(lots=[], numerator=2, denominator=1), ())


if __name__ == "__main__":
    unittest.main()
