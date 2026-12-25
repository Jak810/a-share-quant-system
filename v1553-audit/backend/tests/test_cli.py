import contextlib
import io
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from qiyun.cli import main
from qiyun.historical_flags import HistoricalFlagsCsvResolver
from qiyun.market_store import SQLiteMarketStore


UTC8 = timezone(timedelta(hours=8))


class HistoricalFlagsResolverTests(unittest.TestCase):
    def test_reads_explicit_flags_and_fails_closed_for_missing_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "flags.csv"
            path.write_text(
                "code,date,suspended,limit_up,limit_down\n"
                "600000,2026-01-05,false,true,false\n",
                encoding="utf-8",
            )
            resolver = HistoricalFlagsCsvResolver.from_csv(path)
            self.assertEqual(
                resolver("600000", date(2026, 1, 5)),
                {"suspended": False, "limit_up": True, "limit_down": False},
            )
            with self.assertRaisesRegex(ValueError, "缺少可信历史交易标记"):
                resolver("600000", date(2026, 1, 6))

    def test_rejects_duplicate_rows_and_ambiguous_boolean_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "flags.csv"
            header = "code,date,suspended,limit_up,limit_down\n"
            row = "600000,2026-01-05,false,false,false\n"
            path.write_text(header + row + row, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "重复历史交易标记"):
                HistoricalFlagsCsvResolver.from_csv(path)
            path.write_text(header + "600000,2026-01-05,unknown,false,false\n",
                            encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "必须明确"):
                HistoricalFlagsCsvResolver.from_csv(path)


class CliWorkflowTests(unittest.TestCase):
    def _market_csv(self, count=91):
        lines = [
            "code,timestamp,open,high,low,close,volume,amount,source,"
            "adjustment_basis,suspended,limit_up,limit_down"
        ]
        for i in range(count):
            day = date(2026, 1, 1) + timedelta(days=i)
            close = 10 + i * 0.01
            lines.append(
                f"600000,{datetime.combine(day, datetime.min.time(), UTC8).isoformat()},"
                f"{close},{close + 0.1},{close - 0.1},{close},10000,100000,"
                "test-feed,raw,false,false,false"
            )
        return "\n".join(lines) + "\n"

    def test_update_signal_and_walk_forward_backtest_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "bars.csv"
            db_path = root / "market.sqlite"
            csv_path.write_text(self._market_csv(), encoding="utf-8")

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main([
                    "update", "--store", str(db_path), "--csv", str(csv_path),
                    "--source", "test-feed",
                ]), 0)
            update_result = json.loads(output.getvalue())
            self.assertEqual(update_result["inserted_bars"], 91)

            store = SQLiteMarketStore(db_path)
            bars = store.load_bars(
                ("600000",), date(2026, 1, 1), date(2026, 4, 1),
                source="test-feed", adjustment_basis="raw",
            )
            self.assertEqual(len(bars), 91)

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main([
                    "signal", "--store", str(db_path), "--code", "600000",
                    "--source", "test-feed", "--start", "2026-01-01",
                    "--end", "2026-04-01", "--adjustment", "raw",
                ]), 0)
            signal_result = json.loads(output.getvalue())
            self.assertEqual(signal_result["status"], "research_only")
            self.assertEqual(signal_result["plan"]["code"], "600000")

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main([
                    "backtest", "--store", str(db_path), "--code", "600000",
                    "--source", "test-feed", "--start", "2026-01-01",
                    "--end", "2026-04-01", "--train-end", bars[70].timestamp.date().isoformat(),
                    "--validation-end", bars[80].timestamp.date().isoformat(),
                    "--test-end", bars[90].timestamp.date().isoformat(),
                    "--initial-cash", "100000", "--commission-rate", "0.0003",
                    "--minimum-commission", "5", "--sell-tax-rate", "0.0005",
                    "--transfer-rate", "0.00001", "--slippage-bps", "5",
                ]), 0)
            backtest_result = json.loads(output.getvalue())
            self.assertEqual(backtest_result["status"], "research_only")
            self.assertTrue(backtest_result["train"]["equity_curve"])
            self.assertTrue(backtest_result["validation"]["equity_curve"])
            self.assertTrue(backtest_result["test"]["equity_curve"])
            self.assertIn("公司行为", backtest_result["warning"])

    def test_backtest_cli_accepts_dated_fees_and_corporate_action_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "bars.csv"
            db_path = root / "market.sqlite"
            fees_path = root / "fees.json"
            actions_path = root / "corporate-actions.json"
            csv_path.write_text(self._market_csv(), encoding="utf-8")
            fees_path.write_text(json.dumps({
                "schedules": [{
                    "effective_from": "2026-01-01",
                    "effective_to": "2026-04-01",
                    "commission_rate": 0.0003,
                    "minimum_commission_cny": 5,
                    "stamp_duty_sell_rate": 0.0005,
                    "transfer_fee_rate": 0.00001,
                    "slippage_bps": 5,
                }]
            }), encoding="utf-8")
            actions_path.write_text(json.dumps([{
                "action_id": "cli-action-1",
                "code": "600000",
                "effective_date": date(2026, 3, 17).isoformat(),
                "split_numerator": 1,
                "split_denominator": 1,
                "cash_dividend_per_share": 0.10,
                "withholding_rate": 0.10,
                "payable_date": date(2026, 3, 18).isoformat(),
                "source": "verified-test-actions",
            }]), encoding="utf-8")

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main([
                    "update", "--store", str(db_path), "--csv", str(csv_path),
                    "--source", "test-feed",
                ]), 0)

            bars = SQLiteMarketStore(db_path).load_bars(
                ("600000",), date(2026, 1, 1), date(2026, 4, 1),
                source="test-feed", adjustment_basis="raw",
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main([
                    "backtest", "--store", str(db_path), "--code", "600000",
                    "--source", "test-feed", "--start", "2026-01-01",
                    "--end", "2026-04-01", "--train-end",
                    bars[70].timestamp.date().isoformat(), "--validation-end",
                    bars[80].timestamp.date().isoformat(), "--test-end",
                    bars[90].timestamp.date().isoformat(), "--initial-cash", "100000",
                    "--fees-json", str(fees_path),
                    "--corporate-actions-json", str(actions_path),
                ]), 0)
            result = json.loads(output.getvalue())
            self.assertEqual(result["fee_schedule_mode"], "effective_dated")
            self.assertTrue(result["corporate_actions_supplied"])

    def test_historical_signal_rejects_non_point_in_time_adjustment(self):
        # qfq/hfq data may incorporate corporate actions after the requested
        # historical end date. Reject before loading any bars from the store.
        with tempfile.TemporaryDirectory() as tmp:
            error = io.StringIO()
            with contextlib.redirect_stderr(error):
                result = main([
                    "signal", "--store", str(Path(tmp) / "missing.sqlite3"),
                    "--code", "600000", "--source", "test-feed",
                    "--start", "2026-01-01", "--end", "2026-04-01",
                    "--adjustment", "forward",
                ])
            self.assertEqual(result, 2)
            self.assertIn("历史日期信号禁止使用前复权/后复权行情", error.getvalue())

    def test_update_requires_source_for_csv_and_flags_for_akshare(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "market.sqlite")
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors):
                code = main(["update", "--store", db_path, "--csv", "missing.csv"])
            self.assertEqual(code, 2)
            self.assertIn("--source", errors.getvalue())

            errors = io.StringIO()
            with contextlib.redirect_stderr(errors):
                code = main(["update", "--store", db_path, "--akshare"])
            self.assertEqual(code, 2)
            self.assertIn("--flags-csv", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
