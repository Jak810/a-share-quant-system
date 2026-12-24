from support.unsafe_builders import reserve_uncontrolled_for_test, create_paper_order_uncontrolled_for_test
from datetime import datetime, timezone, timedelta
import multiprocessing
import json
from contextlib import closing
from decimal import Decimal
import tempfile
import unittest
from pathlib import Path

from qiyun.unified_fill import UnifiedFillCoordinator
from qiyun.order_lifecycle import OrderLifecycleLedger
from qiyun.execution_evidence import ExecutionReport, execution_report_sha256, execution_report_payload
from qiyun.models import RiskConfig
from qiyun.risk_policy import RiskPolicySnapshot
from qiyun.risk_revaluation import CentralRiskRevaluationService, RiskPosition
from qiyun.risk_controlled_orders import PortfolioSnapshot, PortfolioRiskInputs, snapshot_content_sha256
from qiyun.risk_exposure import Holding, Component
from qiyun.unified_portfolio_risk import LiquidityObservation, CorrelationObservation, UnifiedPortfolioRiskLimits
from types import MappingProxyType
from datetime import date


def make_service():
    policy = RiskPolicySnapshot(policy_id="p", version="1", status="draft", config=RiskConfig(),
        effective_from=None, approved_by=None, approved_at=None,
        parameter_status=MappingProxyType({"risk_per_trade": "unapproved"}), content_sha256="a"*64)
    return CentralRiskRevaluationService(policy)


class AcceptTestSnapshot:
    def verify(self, snapshot):
        return snapshot.source_signature == "test-signature"

class AcceptTestExecutionReport:
    def is_source_authorized(self, account_id, source_id):
        return account_id.startswith("acct") and source_id in {
            "test-execution-source", "broker-execution-stream"
        }

    def verify(self, report):
        return report.source_signature == "test-execution-signature"


class AcceptTestExecutionReportWithReceipt(AcceptTestExecutionReport):
    def verify_with_receipt(self, report):
        import hashlib
        from types import SimpleNamespace
        return SimpleNamespace(
            envelope_sha256=hashlib.sha256(report.signed_envelope).hexdigest(),
            key_id="paper-test-key",
            registry_version=1,
            verified_at=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
        )


def make_execution_report(database, *, account_id, order_id, instrument, side, quantity,
                          price, fees, executed_at, cumulative, fill_id, sequence=None):
    import sqlite3
    if sequence is None:
        with closing(sqlite3.connect(database)) as db:
            prior = db.execute("SELECT source_sequence,cumulative_filled_quantity FROM execution_report_evidence WHERE fill_id=?", (fill_id,)).fetchone()
            sequence = (prior[0] if prior else db.execute(
                "SELECT COALESCE(MAX(source_sequence),0)+1 FROM execution_report_evidence WHERE account_id=? AND source_id=?",
                (account_id, "test-execution-source")).fetchone()[0])
    if 'prior' in locals() and prior:
        cumulative = prior[1]
    report = ExecutionReport(account_id, "test-execution-source", "broker-" + fill_id,
        sequence, cumulative, order_id, instrument, side, quantity, str(price), str(fees),
        executed_at, "nonce-" + fill_id, "", "test-execution-signature")
    return ExecutionReport(**(report.__dict__ | {"content_sha256": execution_report_sha256(report)}))


def risk_inputs(quantity=100, positions=()):
    return dict(instrument="600000.SH", side="BUY", quantity=quantity, price="10", stop_price="9",
                positions=positions, account_equity="100000")


def make_portfolio_inputs(positions, observed_at=None):
    from datetime import datetime, timezone
    observed_at = __import__("time").time() if observed_at is None else observed_at
    as_of = datetime.fromtimestamp(observed_at, timezone.utc).date()
    holdings = tuple(Holding(p.instrument, "STOCK", Decimal(p.quantity) * Decimal(str(p.market_price)))
                     for p in positions)
    metadata = {p.instrument: Component(p.instrument, Decimal("1"), "银行", ("金融",)) for p in positions}
    liquidity = {p.instrument: LiquidityObservation(p.instrument, Decimal("1000000"), as_of, "test", 60)
                 for p in positions}
    correlations = tuple(CorrelationObservation(a.instrument, b.instrument, Decimal("0.2"), 60, as_of)
                        for i, a in enumerate(positions) for b in positions[i + 1:])
    return PortfolioRiskInputs(holdings, {}, metadata, liquidity, correlations, as_of,
                               UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("1"), max_theme_weight=Decimal("1"), max_correlation_cluster_weight=Decimal("1")))

def make_fill_snapshot(account_id="acct", positions=(), nonce="fill-nonce"):
    observed_at = __import__("time").time()
    positions = tuple(positions)
    inputs = make_portfolio_inputs(positions, observed_at)
    snap = PortfolioSnapshot(account_id=account_id, source_id="test-source", observed_at=observed_at,
        nonce=nonce, account_equity="100000", positions=positions, content_sha256="",
        source_signature="test-signature", portfolio_risk_inputs=inputs)
    return PortfolioSnapshot(**(snap.__dict__ | {"content_sha256": snapshot_content_sha256(snap)}))


def _multiprocess_fill_worker(database, order_id, fill_id, fees, observed_at, executed_at_iso, barrier, queue):
    """Each process owns its coordinator and SQLite connections."""
    try:
        coordinator = UnifiedFillCoordinator(database, risk_revaluation_service=make_service(),
            fill_snapshot_verifier=AcceptTestSnapshot(), execution_report_verifier=AcceptTestExecutionReport(), timeout=20)
        positions = (RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 0),)
        portfolio_inputs = make_portfolio_inputs(positions, observed_at)
        snap = PortfolioSnapshot(account_id="acct", source_id="test-source", observed_at=observed_at,
            nonce="mp-nonce-" + fill_id, account_equity="100000", positions=positions, content_sha256="",
            source_signature="test-signature", portfolio_risk_inputs=portfolio_inputs)
        snap = PortfolioSnapshot(**(snap.__dict__ | {"content_sha256": snapshot_content_sha256(snap)}))
        inputs = risk_inputs()
        barrier.wait(timeout=15)
        executed_at = datetime.fromisoformat(executed_at_iso)
        report = make_execution_report(database, account_id="acct", order_id=order_id,
            instrument="600000.SH", side="BUY", quantity=100, price="10", fees=fees,
            executed_at=executed_at, cumulative=100, fill_id=fill_id, sequence=1)
        result = coordinator.post_fill(order_id=order_id, fill_id=fill_id, quantity=100,
            risk_amount="101.3000", price="10", fees=fees,
            executed_at=executed_at, risk_inputs=inputs, fill_snapshot=snap, execution_report=report)
        queue.put(("ok", result))
    except Exception as exc:
        queue.put(("error", type(exc).__name__, str(exc)))


class AcceptTestTerminalReport:
    def verify(self, *, source_id, account_id, message, signature):
        return signature == "test-terminal-signature"


def _multiprocess_terminal_report_worker(database, order_id, barrier, queue):
    try:
        ledger = OrderLifecycleLedger(
            database,
            authoritative_report_verifier=AcceptTestTerminalReport(),
            clock=lambda: datetime.now(timezone.utc).timestamp(),
        )
        barrier.wait(timeout=20)
        result = ledger.apply_authoritative_terminal_report(
            order_id,
            source_id="test-order-status-source",
            source_sequence=1,
            status="CANCELLED",
            cumulative_filled_quantity=0,
            as_of=datetime.now(timezone.utc).isoformat(),
            nonce="terminal-race-nonce",
            signature="test-terminal-signature",
        )
        queue.put(("terminal_ok", result.status))
    except Exception as exc:
        queue.put(("terminal_error", type(exc).__name__, str(exc)))


def _unified_schema_init_worker(database, barrier, queue):
    try:
        barrier.wait(timeout=20)
        coordinator = UnifiedFillCoordinator(
            database, risk_revaluation_service=make_service(),
            fill_snapshot_verifier=AcceptTestSnapshot(),
            execution_report_verifier=AcceptTestExecutionReport(), timeout=30,
        )
        with coordinator._session() as db:
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            triggers = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            )}
        expected_tables = {
            "unified_fill_commits", "risk_control_locks", "risk_control_events",
            "fill_snapshot_nonces", "fill_portfolio_risk_evidence",
            "execution_report_evidence", "execution_report_quarantine", "execution_report_quarantine_resolutions",
            "budget_limits", "lifecycle_orders", "accounting_accounts",
        }
        expected_triggers = {
            "risk_control_events_no_update", "risk_control_events_no_delete",
            "fill_snapshot_nonces_no_update", "fill_snapshot_nonces_no_delete",
            "fill_portfolio_risk_evidence_no_update",
            "fill_portfolio_risk_evidence_no_delete",
            "execution_report_evidence_no_update",
            "execution_report_evidence_no_delete",
            "execution_report_quarantine_no_update",
            "execution_report_quarantine_no_delete",
            "execution_report_quarantine_resolutions_no_update",
            "execution_report_quarantine_resolutions_no_delete",
            "unified_fill_commits_no_update", "unified_fill_commits_no_delete",
        }
        if not expected_tables.issubset(tables) or not expected_triggers.issubset(triggers):
            raise AssertionError("统一成交账本schema或不可变触发器缺失")
        queue.put(("ok",))
    except Exception as exc:
        queue.put(("error", type(exc).__name__, str(exc)))


class UnifiedFillCoordinatorTests(unittest.TestCase):

    def test_unified_coordinator_rejects_per_connection_memory_database(self):
        with self.assertRaisesRegex(ValueError, "内存数据库或SQLite URI"):
            UnifiedFillCoordinator(":memory:", risk_revaluation_service=make_service(),
                fill_snapshot_verifier=AcceptTestSnapshot(),
                execution_report_verifier=AcceptTestExecutionReport())

    def test_unified_coordinator_rejects_sqlite_uri_and_non_path_inputs(self):
        for value in ("file::memory:", "file:shared-memory?mode=memory&cache=shared"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "SQLite URI"):
                UnifiedFillCoordinator(value, risk_revaluation_service=make_service(),
                    fill_snapshot_verifier=AcceptTestSnapshot(),
                    execution_report_verifier=AcceptTestExecutionReport())
        for value in (None, 42, True):
            with self.subTest(value=value), self.assertRaisesRegex(TypeError, "str或Path"):
                UnifiedFillCoordinator(value, risk_revaluation_service=make_service(),
                    fill_snapshot_verifier=AcceptTestSnapshot(),
                    execution_report_verifier=AcceptTestExecutionReport())

    def test_unified_coordinator_canonicalizes_one_shared_database_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            supplied = Path(tmp) / "nested" / ".." / "shared.sqlite3"
            coordinator = UnifiedFillCoordinator(supplied,
                risk_revaluation_service=make_service(),
                fill_snapshot_verifier=AcceptTestSnapshot(),
                execution_report_verifier=AcceptTestExecutionReport())
            expected = str(supplied.resolve())
            self.assertEqual(coordinator.database, expected)
            self.assertEqual(coordinator.budget.database, expected)
            self.assertEqual(coordinator.orders.database, expected)
            self.assertEqual(coordinator.accounting.database, expected)

    def test_quarantine_resolution_receipt_schema_is_append_only_and_idempotent(self):
        import sqlite3
        with self.c._session() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO execution_report_quarantine(
                    fill_id,account_id,order_id,source_id,broker_execution_id,
                    source_sequence,cumulative_filled_quantity,report_sha256,reason
                ) VALUES(?,?,?,?,?,?,?,?,?)""",
                ("receipt-fill", "acct", self.order.order_id, "source", "broker-receipt",
                 9, 100, "a" * 64, "test quarantine"),
            )
            quarantine_id = db.execute(
                "SELECT quarantine_id FROM execution_report_quarantine WHERE fill_id='receipt-fill'"
            ).fetchone()[0]
            db.execute(
                "INSERT INTO unified_fill_commits(fill_id,order_id,payload_sha256,result_json) VALUES(?,?,?,?)",
                ("receipt-fill", self.order.order_id, "b" * 64, "{}"),
            )
            values = (
                "resolution-1", quarantine_id, "receipt-fill", "acct", self.order.order_id,
                "a" * 64, "c" * 64, "d" * 64, "e" * 64, "f" * 64, "RECOVERED_FILL",
            )
            db.execute(
                """INSERT INTO execution_report_quarantine_resolutions(
                    resolution_id,quarantine_id,fill_id,account_id,order_id,report_sha256,
                    authorization_digest,broker_evidence_digest,approval_receipt_digest,
                    ledger_fingerprint,resolution_type
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""", values,
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE"):
                db.execute(
                    """INSERT INTO execution_report_quarantine_resolutions(
                        resolution_id,quarantine_id,fill_id,account_id,order_id,report_sha256,
                        authorization_digest,broker_evidence_digest,approval_receipt_digest,
                        ledger_fingerprint,resolution_type
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    ("resolution-2", quarantine_id, "another-fill", "acct", self.order.order_id,
                     "a" * 64, "c" * 64, "d" * 64, "e" * 64, "f" * 64, "RECOVERED_FILL"),
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute(
                    "UPDATE execution_report_quarantine_resolutions SET report_sha256=? WHERE resolution_id=?",
                    ("0" * 64, "resolution-1"),
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute(
                    "DELETE FROM execution_report_quarantine_resolutions WHERE resolution_id=?",
                    ("resolution-1",),
                )
            db.rollback()


    def test_concurrent_fresh_database_unified_schema_initialization(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "fresh-unified.sqlite3")
            ctx = multiprocessing.get_context("fork")
            workers = 8
            barrier = ctx.Barrier(workers)
            queue = ctx.Queue()
            processes = [
                ctx.Process(target=_unified_schema_init_worker,
                            args=(database, barrier, queue))
                for _ in range(workers)
            ]
            for process in processes:
                process.start()
            results = [queue.get(timeout=60) for _ in processes]
            for process in processes:
                process.join(timeout=60)
                if process.is_alive():
                    process.terminate()
                    process.join()
                    self.fail("并发统一成交schema初始化进程未能退出")
                self.assertEqual(process.exitcode, 0)
            self.assertEqual(results, [("ok",)] * workers)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / 'all.sqlite3')
        self.c = UnifiedFillCoordinator(self.db, risk_revaluation_service=make_service(), fill_snapshot_verifier=AcceptTestSnapshot(), execution_report_verifier=AcceptTestExecutionReport())
        self.c.accounting.open_account('acct', '100000')
        for scope, key in [('ACCOUNT', '*'), ('ASSET', 'STOCK'), ('STRATEGY', 's1')]:
            self.c.budget.configure_limit('acct', scope, key, '1000')
        self.res = reserve_uncontrolled_for_test(self.c.budget, account_id='acct', asset_type='STOCK', strategy_id='s1',
            amount='250', idempotency_key='r1', policy_id='p', policy_version='1', policy_sha256='a'*64)
        self.order = create_paper_order_uncontrolled_for_test(self.c.orders, reservation_id=self.res.reservation_id,
            client_order_id='co1', instrument='600000.SH', side='BUY', quantity=100)
        self.c.orders.acknowledge(self.order.order_id, acknowledgement_id='ack1')
        self.when = datetime(2026, 12, 21, 10, tzinfo=timezone(timedelta(hours=8)))
        self.snapshots = {}

    def tearDown(self):
        self.tmp.cleanup()

    def post(self, **kwargs):
        inputs = kwargs.get("risk_inputs", risk_inputs())
        pre_positions = tuple(inputs.get("positions", ()))
        fill_key = kwargs.get("fill_id", "f1")
        quantity = kwargs.get("quantity", 100)
        order_id = kwargs.get("order_id", self.order.order_id)
        order = self.c.orders.get_order(order_id)
        post_positions = list(pre_positions)
        target = next((p for p in post_positions if p.instrument == order.instrument), None)
        if order.side == "BUY":
            if target:
                post_positions.remove(target)
                post_positions.append(RiskPosition(target.instrument, target.quantity + quantity, target.market_price, target.stop_price, target.sellable_quantity))
            else:
                post_positions.append(RiskPosition(order.instrument, quantity, Decimal("10"), Decimal("9"), 0))
        else:
            if target:
                post_positions.remove(target)
                if target.quantity > quantity:
                    post_positions.append(RiskPosition(target.instrument, target.quantity - quantity, target.market_price, target.stop_price, max(0, target.sellable_quantity - quantity)))
        snapshot = kwargs.pop("fill_snapshot", self.snapshots.setdefault(fill_key, make_fill_snapshot(positions=tuple(post_positions), nonce="nonce-" + fill_key)))
        args = dict(order_id=order_id, fill_id='f1', quantity=quantity,
                    risk_amount='101.3000', price='10', fees='5', executed_at=self.when,
                    risk_inputs=inputs, fill_snapshot=snapshot)
        args.update(kwargs)
        args.setdefault("execution_report", make_execution_report(self.db,
            account_id=order.account_id, order_id=order_id, instrument=order.instrument,
            side=order.side, quantity=quantity, price=args["price"], fees=args["fees"],
            executed_at=args["executed_at"], cumulative=order.filled_quantity + quantity, fill_id=fill_key))
        return self.c.post_fill(**args)

    def test_independent_execution_stream_is_not_blocked_by_order_status_sequence(self):
        import sqlite3
        with sqlite3.connect(self.db) as db:
            db.execute(
                """INSERT INTO lifecycle_authoritative_reports
                   (report_id,order_id,account_id,source_id,source_sequence,status,
                    cumulative_filled_quantity,as_of,nonce,payload_sha256,signature)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                ("status-report-9000", self.order.order_id, "acct",
                 "broker-order-status-stream", 9000, "CANCELLED", 0,
                 self.when.isoformat(), "status-nonce-9000", "a" * 64, "test-signature"))
            db.commit()
        report = make_execution_report(
            self.db, account_id="acct", order_id=self.order.order_id,
            instrument="600000.SH", side="BUY", quantity=100, price="10",
            fees="5", executed_at=self.when, cumulative=100, fill_id="independent-stream-fill",
            sequence=1)
        report = ExecutionReport(**(report.__dict__ | {
            "source_id": "broker-execution-stream",
            "source_sequence": 1,
            "nonce": "execution-stream-nonce-1",
            "content_sha256": "",
        }))
        report = ExecutionReport(**(report.__dict__ | {
            "content_sha256": execution_report_sha256(report)
        }))
        result = self.post(fill_id="independent-stream-fill", execution_report=report)
        self.assertEqual(result["order_status"], "FILLED")
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 100)

    def _make_paper_cash_event(self, *, event_id="cash-1", source_event_id="source-1",
                               event_type="CASH_DEPOSIT", cash_delta="100", terms=None, instrument=None, source_sequence=None):
        from qiyun.accounting_event_contract import AccountingEventEnvelope, DualApprovalEvidence
        now = datetime.now(timezone.utc)
        if terms is None:
            terms = {"principal":"100", "fee":"0"}
        event = AccountingEventEnvelope(
            event_id=event_id, account_id="acct", event_type=event_type,
            source_namespace="test-cash-source", source_event_id=source_event_id,
            currency="CNY", effective_at=now-timedelta(seconds=1), created_at=now,
            source_payload=b'{"source":"signed-test"}', cash_delta=Decimal(cash_delta), source_sequence=source_sequence,
            instrument=instrument, terms=terms, source_signer_key_id="test-key",
            source_signature=b"source-signature")
        approvals = tuple(DualApprovalEvidence(
            approver_id=name, request_sha256=event.canonical_payload_sha256,
            approved_at=now-timedelta(seconds=1), expires_at=now+timedelta(minutes=5),
            nonce=nonce, signature=b"approval-signature")
            for name,nonce in (("reviewer-a","nonce-"+event_id+"-a"),
                               ("reviewer-b","nonce-"+event_id+"-b")))
        return event, approvals

    def _post_paper_cash_event(self, event, approvals):
        return self.c.post_accounting_event(
            event, initiator_id="operator", approvals=approvals,
            approval_verifier=lambda *_: True, source_verifier=lambda *_: True,
            trusted_source_key_ids=frozenset({"test-key"}))

    def test_atomic_cash_event_posting_idempotency_and_audit_replay(self):
        event, approvals = self._make_paper_cash_event()
        result = self._post_paper_cash_event(event, approvals)
        self.assertEqual(result["status"], "POSTED")
        self.assertEqual(result["cash_after"], Decimal("100100"))
        self.assertEqual(self.c.accounting.snapshot("acct").cash, Decimal("100100"))
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")
        replay = self._post_paper_cash_event(event, approvals)
        self.assertEqual(replay["status"], "IDEMPOTENT_REPLAY")
        self.assertEqual(self.c.accounting.snapshot("acct").cash, Decimal("100100"))

    def test_cash_event_nonce_replay_conflict_and_withdrawal_overdraft_are_rejected(self):
        event, approvals = self._make_paper_cash_event()
        self._post_paper_cash_event(event, approvals)
        second, second_approvals = self._make_paper_cash_event(
            event_id="cash-2", source_event_id="source-2", event_type="CASH_WITHDRAWAL",
            cash_delta="-100102", terms={"principal":"100101", "fee":"1"})
        from qiyun.accounting_event_contract import DualApprovalEvidence
        reused = tuple(DualApprovalEvidence(
            approver_id=item.approver_id, request_sha256=second.canonical_payload_sha256,
            approved_at=item.approved_at, expires_at=item.expires_at, nonce=old.nonce,
            signature=item.signature) for item,old in zip(second_approvals,approvals))
        with self.assertRaisesRegex(ValueError,"nonce已被消费"):
            self._post_paper_cash_event(second,reused)
        overdraft, overdraft_approvals = self._make_paper_cash_event(
            event_id="cash-overdraft", source_event_id="source-overdraft",
            event_type="CASH_WITHDRAWAL", cash_delta="-100102",
            terms={"principal":"100101", "fee":"1"})
        with self.assertRaisesRegex(ValueError,"现金为负"):
            self._post_paper_cash_event(overdraft,overdraft_approvals)
        self.assertEqual(self.c.accounting.snapshot("acct").cash,Decimal("100100"))

    def test_cash_event_source_conflict_and_invalid_approval_fail_closed(self):
        event, approvals = self._make_paper_cash_event()
        self._post_paper_cash_event(event,approvals)
        conflict, conflict_approvals = self._make_paper_cash_event(
            event_id="cash-other",source_event_id="source-1",cash_delta="101",
            terms={"principal":"101","fee":"0"})
        with self.assertRaisesRegex(ValueError,"不同内容"):
            self._post_paper_cash_event(conflict,conflict_approvals)
        invalid, invalid_approvals = self._make_paper_cash_event(
            event_id="cash-invalid",source_event_id="source-invalid")
        with self.assertRaisesRegex(PermissionError,"双人审批"):
            self.c.post_accounting_event(invalid,initiator_id="operator",approvals=invalid_approvals,
                approval_verifier=lambda *_: 1,source_verifier=lambda *_: True,
                trusted_source_key_ids=frozenset({"test-key"}))
        self.assertEqual(self.c.accounting.snapshot("acct").cash,Decimal("100100"))

    def test_cash_dividend_requires_exact_current_position_and_audits(self):
        self.post()
        event, approvals = self._make_paper_cash_event(
            event_id="dividend-1",source_event_id="dividend-source-1",
            event_type="CASH_DIVIDEND",cash_delta="200",instrument="600000.SH",
            terms={"eligible_quantity":100,"gross_per_share":"2.5",
                   "gross_amount":"250","withholding_amount":"50","net_amount":"200"})
        result = self._post_paper_cash_event(event,approvals)
        self.assertEqual(result["cash_after"],Decimal("99195"))
        self.assertEqual(self.c.audit_account("acct")["status"],"PASS")
        self.assertEqual(self.c.accounting.snapshot("acct").positions,{"600000.SH":100})

    def test_cash_event_insert_failure_rolls_back_cash_receipt_and_nonces(self):
        import sqlite3
        with sqlite3.connect(self.db) as db:
            db.execute("""CREATE TRIGGER fail_paper_cash_event BEFORE INSERT ON accounting_events
                WHEN NEW.event_type='PAPER_ACCOUNTING_EVENT_POSTED'
                BEGIN SELECT RAISE(ABORT,'injected paper event failure'); END""")
        event, approvals = self._make_paper_cash_event()
        with self.assertRaisesRegex(sqlite3.IntegrityError,"injected paper event failure"):
            self._post_paper_cash_event(event,approvals)
        self.assertEqual(self.c.accounting.snapshot("acct").cash,Decimal("100000"))
        with self.c._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounting_event_posts").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounting_approval_nonces").fetchone()[0],0)
    def _make_paper_cash_event(self, *, event_id="cash-1", source_event_id="source-1",
                               event_type="CASH_DEPOSIT", cash_delta="100", terms=None, instrument=None):
        from qiyun.accounting_event_contract import AccountingEventEnvelope, DualApprovalEvidence
        now = datetime.now(timezone.utc)
        if terms is None:
            terms = {"principal":"100", "fee":"0"}
        event = AccountingEventEnvelope(
            event_id=event_id, account_id="acct", event_type=event_type,
            source_namespace="test-cash-source", source_event_id=source_event_id,
            currency="CNY", effective_at=now-timedelta(seconds=1), created_at=now,
            source_payload=b'{"source":"signed-test"}', cash_delta=Decimal(cash_delta),
            instrument=instrument, terms=terms, source_signer_key_id="test-key",
            source_signature=b"source-signature")
        approvals = tuple(DualApprovalEvidence(
            approver_id=name, request_sha256=event.canonical_payload_sha256,
            approved_at=now-timedelta(seconds=1), expires_at=now+timedelta(minutes=5),
            nonce=nonce, signature=b"approval-signature")
            for name,nonce in (("reviewer-a","nonce-"+event_id+"-a"),
                               ("reviewer-b","nonce-"+event_id+"-b")))
        return event, approvals

    def _post_paper_cash_event(self, event, approvals):
        return self.c.post_accounting_event(event, initiator_id="operator",
            approvals=approvals, approval_verifier=lambda *_: True,
            source_verifier=lambda *_: True, trusted_source_key_ids=frozenset({"test-key"}))

    def test_atomic_cash_event_posting_idempotency_and_audit_replay(self):
        event, approvals = self._make_paper_cash_event()
        result = self._post_paper_cash_event(event, approvals)
        self.assertEqual(result["status"], "POSTED")
        self.assertEqual(result["cash_after"], Decimal("100100"))
        self.assertEqual(self.c.accounting.snapshot("acct").cash, Decimal("100100"))
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")
        replay = self._post_paper_cash_event(event, approvals)
        self.assertEqual(replay["status"], "IDEMPOTENT_REPLAY")
        self.assertEqual(self.c.accounting.snapshot("acct").cash, Decimal("100100"))

    def test_cash_event_nonce_replay_conflict_and_withdrawal_overdraft_are_rejected(self):
        event, approvals = self._make_paper_cash_event()
        self._post_paper_cash_event(event, approvals)
        second, second_approvals = self._make_paper_cash_event(
            event_id="cash-2", source_event_id="source-2", event_type="CASH_WITHDRAWAL",
            cash_delta="-100001", terms={"principal":"100000", "fee":"1"})
        from qiyun.accounting_event_contract import DualApprovalEvidence
        reused = tuple(DualApprovalEvidence(approver_id=item.approver_id,
            request_sha256=second.canonical_payload_sha256, approved_at=item.approved_at,
            expires_at=item.expires_at, nonce=old.nonce, signature=item.signature)
            for item,old in zip(second_approvals,approvals))
        with self.assertRaisesRegex(ValueError,"nonce已被消费"):
            self._post_paper_cash_event(second,reused)
        with self.assertRaisesRegex(ValueError,"现金为负"):
            self._post_paper_cash_event(second,second_approvals)
        self.assertEqual(self.c.accounting.snapshot("acct").cash,Decimal("100100"))

    def test_cash_event_source_conflict_and_invalid_approval_fail_closed(self):
        event, approvals = self._make_paper_cash_event()
        self._post_paper_cash_event(event,approvals)
        conflict, conflict_approvals = self._make_paper_cash_event(
            event_id="cash-other",source_event_id="source-1",cash_delta="101",
            terms={"principal":"101","fee":"0"})
        with self.assertRaisesRegex(ValueError,"不同内容"):
            self._post_paper_cash_event(conflict,conflict_approvals)
        invalid, invalid_approvals = self._make_paper_cash_event(
            event_id="cash-invalid",source_event_id="source-invalid")
        with self.assertRaisesRegex(PermissionError,"双人审批"):
            self.c.post_accounting_event(invalid,initiator_id="operator",approvals=invalid_approvals,
                approval_verifier=lambda *_: 1,source_verifier=lambda *_: True,
                trusted_source_key_ids=frozenset({"test-key"}))
        self.assertEqual(self.c.accounting.snapshot("acct").cash,Decimal("100100"))

    def test_cash_dividend_requires_exact_current_position_and_audits(self):
        self.post()
        event, approvals = self._make_paper_cash_event(event_id="dividend-1",
            source_event_id="dividend-source-1",event_type="CASH_DIVIDEND",cash_delta="200",
            instrument="600000.SH",terms={"eligible_quantity":100,"gross_per_share":"2.5",
            "gross_amount":"250","withholding_amount":"50","net_amount":"200"})
        result = self._post_paper_cash_event(event,approvals)
        self.assertEqual(result["cash_after"],Decimal("99195"))
        self.assertEqual(self.c.audit_account("acct")["status"],"PASS")
        self.assertEqual(self.c.accounting.snapshot("acct").positions,{"600000.SH":100})

    def test_cash_event_insert_failure_rolls_back_cash_receipt_and_nonces(self):
        import sqlite3
        with sqlite3.connect(self.db) as db:
            db.execute("""CREATE TRIGGER fail_paper_cash_event BEFORE INSERT ON accounting_events
                WHEN NEW.event_type='PAPER_ACCOUNTING_EVENT_POSTED'
                BEGIN SELECT RAISE(ABORT,'injected paper event failure'); END""")
        event, approvals = self._make_paper_cash_event()
        with self.assertRaisesRegex(sqlite3.IntegrityError,"injected paper event failure"):
            self._post_paper_cash_event(event,approvals)
        self.assertEqual(self.c.accounting.snapshot("acct").cash,Decimal("100000"))
        with self.c._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounting_event_posts").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounting_approval_nonces").fetchone()[0],0)
    def test_cash_event_source_and_approval_evidence_are_durable_and_append_only(self):
        import sqlite3
        event, approvals = self._make_paper_cash_event()
        self._post_paper_cash_event(event, approvals)
        with self.c._session() as db:
            source = db.execute("SELECT * FROM accounting_event_source_evidence WHERE event_id=?",
                                (event.event_id,)).fetchone()
            self.assertEqual(source["source_payload"], event.source_payload)
            self.assertEqual(source["source_payload_sha256"], event.source_payload_sha256)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounting_approval_nonces WHERE event_id=?",
                                        (event.event_id,)).fetchone()[0], 2)
            with self.assertRaisesRegex(sqlite3.IntegrityError,"immutable"):
                db.execute("UPDATE accounting_event_source_evidence SET signature=? WHERE event_id=?",
                           (b"tamper",event.event_id))
            with self.assertRaisesRegex(sqlite3.IntegrityError,"immutable"):
                db.execute("DELETE FROM accounting_approval_nonces WHERE event_id=?",(event.event_id,))
        self.assertEqual(self.c.audit_account("acct")["status"],"PASS")

    def test_cash_event_source_verifier_must_return_literal_true(self):
        event, approvals = self._make_paper_cash_event()
        with self.assertRaisesRegex(PermissionError,"来源签名"):
            self.c.post_accounting_event(event,initiator_id="operator",approvals=approvals,
                approval_verifier=lambda *_: True,source_verifier=lambda *_: 1,
                trusted_source_key_ids=frozenset({"test-key"}))
        self.assertEqual(self.c.accounting.snapshot("acct").cash,Decimal("100000"))
    def test_cash_event_source_sequence_must_increase_monotonically(self):
        event, approvals = self._make_paper_cash_event(source_sequence=10)
        self._post_paper_cash_event(event, approvals)
        stale, stale_approvals = self._make_paper_cash_event(event_id="cash-stale",
            source_event_id="source-stale", source_sequence=9)
        with self.assertRaisesRegex(ValueError,"严格递增"):
            self._post_paper_cash_event(stale,stale_approvals)
        newer, newer_approvals = self._make_paper_cash_event(event_id="cash-newer",
            source_event_id="source-newer", source_sequence=11)
        self._post_paper_cash_event(newer,newer_approvals)
        self.assertEqual(self.c.accounting.snapshot("acct").cash,Decimal("100200"))

    def test_cash_event_approval_lifetime_is_bounded(self):
        from qiyun.accounting_event_contract import DualApprovalEvidence
        event, approvals = self._make_paper_cash_event()
        long_lived = tuple(DualApprovalEvidence(approver_id=item.approver_id,
            request_sha256=event.canonical_payload_sha256, approved_at=item.approved_at,
            expires_at=item.approved_at+timedelta(minutes=16), nonce=item.nonce,
            signature=item.signature) for item in approvals)
        with self.assertRaisesRegex(PermissionError,"不得超过15分钟"):
            self._post_paper_cash_event(event,long_lived)
        self.assertEqual(self.c.accounting.snapshot("acct").cash,Decimal("100000"))
    def test_atomic_fill_updates_all_books(self):
        result = self.post()
        self.assertEqual(result['order_status'], 'FILLED')
        self.assertEqual(self.c.accounting.snapshot('acct').cash, Decimal('98995'))
        self.assertEqual(self.c.accounting.snapshot('acct').positions, {'600000.SH': 100})
        self.assertEqual(self.c.budget.get_reservation(self.res.reservation_id).committed, Decimal('101.3000'))
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 100)

    def test_terminal_broker_receipt_is_cross_audited_and_tampering_locks_account(self):
        import hashlib
        import sqlite3
        from types import SimpleNamespace
        from qiyun.order_lifecycle import OrderLifecycleLedger

        raw = b"test-only-terminal-ORDERS-envelope"
        verified_at = datetime.now(timezone.utc)
        self.c.orders.request_cancel(self.order.order_id, request_id="terminal-receipt-cancel")

        class ReceiptVerifier:
            def is_source_authorized(self, account_id, source_id):
                return account_id == "acct" and source_id == "test-order-status-source"

            def verify_with_receipt(self, **kwargs):
                return SimpleNamespace(
                    envelope_sha256=hashlib.sha256(raw).hexdigest(),
                    key_id="orders-test-key",
                    registry_version=41,
                    verified_at=verified_at,
                )

        reporting = OrderLifecycleLedger(
            self.db, authoritative_report_verifier=ReceiptVerifier(),
            clock=lambda: datetime.now(timezone.utc).timestamp())
        reporting.apply_authoritative_terminal_report(
            self.order.order_id, source_id="test-order-status-source",
            source_sequence=1, status="CANCELLED", cumulative_filled_quantity=0,
            as_of=verified_at.isoformat(), nonce="terminal-receipt-nonce",
            signature="test-terminal-signature", signed_envelope=raw)
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")

        with sqlite3.connect(self.db) as db:
            db.execute("DROP TRIGGER lifecycle_authoritative_reports_no_update")
            db.execute(
                "UPDATE lifecycle_authoritative_reports SET trust_registry_version=42"
            )
        audit = self.c.audit_account("acct")
        self.assertEqual(audit["status"], "MISMATCH")
        self.assertTrue(audit["locked"])
        self.assertTrue(any("终态券商验签凭据" in item for item in audit["differences"]))

    def test_broker_verification_receipt_is_persisted_and_audited(self):
        from dataclasses import replace
        from datetime import datetime, timezone
        from hashlib import sha256
        from types import SimpleNamespace
        import sqlite3

        raw = b"test-only-signed-broker-envelope"
        verified_at = datetime.now(timezone.utc)

        class ReceiptVerifier(AcceptTestExecutionReport):
            def verify_with_receipt(self, report):
                return SimpleNamespace(
                    envelope_sha256=sha256(raw).hexdigest(),
                    key_id="test-key-7",
                    registry_version=23,
                    verified_at=verified_at,
                )

        self.c.execution_report_verifier = ReceiptVerifier()
        report = make_execution_report(
            self.db, account_id="acct", order_id=self.order.order_id,
            instrument="600000.SH", side="BUY", quantity=100, price="10",
            fees="5", executed_at=self.when, cumulative=100,
            fill_id="receipt-fill")
        report = replace(report, signed_envelope=raw)
        result = self.post(fill_id="receipt-fill", execution_report=report)
        self.assertEqual(result["broker_key_id"], "test-key-7")
        self.assertEqual(result["trust_registry_version"], 23)
        self.assertEqual(result["broker_envelope_sha256"], sha256(raw).hexdigest())

        with self.c._session() as db:
            row = db.execute(
                """SELECT signed_envelope,broker_envelope_sha256,broker_key_id,
                          trust_registry_version,broker_verified_at
                   FROM execution_report_evidence WHERE fill_id=?""",
                ("receipt-fill",),
            ).fetchone()
            self.assertEqual(row["signed_envelope"], raw)
            self.assertEqual(row["broker_key_id"], "test-key-7")
            self.assertEqual(row["trust_registry_version"], 23)
            self.assertEqual(row["broker_verified_at"], verified_at.isoformat())
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")

        # Simulate an attacker who can bypass SQLite triggers and replace the
        # trust version after booking. The independent cross-audit must freeze it.
        with sqlite3.connect(self.db) as db:
            db.execute("DROP TRIGGER execution_report_evidence_no_update")
            db.execute(
                "UPDATE execution_report_evidence SET trust_registry_version=24 WHERE fill_id=?",
                ("receipt-fill",),
            )
        audit = self.c.audit_account("acct")
        self.assertEqual(audit["status"], "MISMATCH")
        self.assertTrue(audit["locked"])
        self.assertTrue(any("验签凭据" in item for item in audit["differences"]))

    def test_exactly_once_and_payload_conflict(self):
        self.post()
        self.post()
        self.assertEqual(self.c.accounting.snapshot('acct').positions['600000.SH'], 100)
        with self.assertRaises(ValueError):
            self.post(price='10.01')

    def test_cash_failure_rolls_back_all_books(self):
        # A valid budget/order but unaffordable accounting fill.
        with self.assertRaises(ValueError):
            self.post(price='2000')
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)
        self.assertEqual(self.c.budget.get_reservation(self.res.reservation_id).remaining, Decimal('250'))
        self.assertEqual(self.c.accounting.snapshot('acct').positions, {})
        with self.c._session() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM unified_fill_commits').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM lifecycle_fills').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM fills').fetchone()[0], 0)

    def test_partial_fill_on_unknown_order_keeps_unknown_and_freezes_new_risk(self):
        account_id = "acct-unknown-partial"
        self.c.accounting.open_account(account_id, "100000")
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "s1")):
            self.c.budget.configure_limit(account_id, scope, key, "1000")
        reservation = reserve_uncontrolled_for_test(
            self.c.budget, account_id=account_id, asset_type="STOCK", strategy_id="s1",
            amount="300", idempotency_key="unknown-partial-reserve",
            policy_id="p", policy_version="1", policy_sha256="a" * 64)
        order = create_paper_order_uncontrolled_for_test(
            self.c.orders, reservation_id=reservation.reservation_id,
            client_order_id="unknown-partial-client", instrument="600000.SH",
            side="BUY", quantity=200)
        self.c.orders.acknowledge(order.order_id, acknowledgement_id="paper-ack")
        self.c.orders.mark_unknown(order.order_id, reason="broker response ambiguous")

        post_positions = (RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 0),)
        snapshot = make_fill_snapshot(account_id, positions=post_positions, nonce="unknown-partial-snapshot")
        inputs = risk_inputs(quantity=100, positions=())
        report = make_execution_report(
            self.db, account_id=account_id, order_id=order.order_id,
            instrument="600000.SH", side="BUY", quantity=100, price="10", fees="5",
            executed_at=self.when, cumulative=100, fill_id="unknown-partial-fill")
        result = self.c.post_fill(
            order_id=order.order_id, fill_id="unknown-partial-fill", quantity=100,
            risk_amount="101.3000", price="10", fees="5", executed_at=self.when,
            risk_inputs=inputs, fill_snapshot=snapshot, execution_report=report)

        self.assertEqual(result["order_status"], "UNKNOWN")
        self.assertEqual(self.c.orders.get_order(order.order_id).filled_quantity, 100)
        state = self.c.budget.get_reservation(reservation.reservation_id)
        self.assertEqual(state.status, "UNKNOWN")
        self.assertGreater(state.remaining, Decimal("0"))
        self.assertEqual(
            self.c.budget.get_state(account_id, "ACCOUNT", "*").reserved, state.remaining)

    def test_authoritative_fill_can_be_recorded_while_order_remains_unknown(self):
        self.c.orders.mark_unknown(self.order.order_id, reason="broker outcome ambiguous")
        result = self.post()
        self.assertEqual(result["order_status"], "FILLED")
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 100)
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {"600000.SH": 100})
        reservation = self.c.budget.get_reservation(self.res.reservation_id)
        self.assertEqual(reservation.status, "COMPLETED")
        self.assertEqual(reservation.committed, Decimal("101.3000"))
        self.assertEqual(reservation.remaining, Decimal("0"))

    def test_partial_fills_commit_budget_and_release_remainder_only_on_completion(self):
        # Replace the starter order with a two-lot order using a fresh reservation.
        self.c.orders.mark_unknown(self.order.order_id, reason='test-reset-not-used')
        # Use a separate account/order to preserve a clean, valid lifecycle.
        self.c.accounting.open_account('acct2', '100000')
        for scope, key in [('ACCOUNT', '*'), ('ASSET', 'STOCK'), ('STRATEGY', 's1')]:
            # Account-level budget already exists for acct; configure acct2 independently.
            self.c.budget.configure_limit('acct2', scope, key, '1000')
        res = reserve_uncontrolled_for_test(self.c.budget, account_id='acct2', asset_type='STOCK', strategy_id='s1',
            amount='300', idempotency_key='r2', policy_id='p', policy_version='1', policy_sha256='a'*64)
        order = create_paper_order_uncontrolled_for_test(self.c.orders, reservation_id=res.reservation_id,
            client_order_id='co2', instrument='600000.SH', side='BUY', quantity=200)
        self.c.orders.acknowledge(order.order_id, acknowledgement_id='ack2')
        first = self.c.post_fill(order_id=order.order_id, fill_id='f2a', quantity=100,
            risk_amount='101.3000', price='10', fees='5', executed_at=self.when, risk_inputs=risk_inputs(),
            fill_snapshot=make_fill_snapshot("acct2", positions=(RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 0),), nonce="acct2-n1"),
            execution_report=make_execution_report(self.db, account_id="acct2", order_id=order.order_id, instrument="600000.SH", side="BUY", quantity=100, price="10", fees="5", executed_at=self.when, cumulative=100, fill_id="f2a"))
        self.assertEqual(first['order_status'], 'PARTIALLY_FILLED')
        self.assertEqual(self.c.budget.get_reservation(res.reservation_id).remaining, Decimal('198.7000'))
        second_positions = (RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 100),)
        second_inputs = risk_inputs(positions=second_positions)
        second = self.c.post_fill(order_id=order.order_id, fill_id='f2b', quantity=100,
            risk_amount='101.3000', price='10', fees='5', executed_at=self.when, risk_inputs=second_inputs,
            fill_snapshot=make_fill_snapshot("acct2", positions=(RiskPosition("600000.SH", 200, Decimal("10"), Decimal("9"), 100),), nonce="acct2-n2"),
            execution_report=make_execution_report(self.db, account_id="acct2", order_id=order.order_id, instrument="600000.SH", side="BUY", quantity=100, price="10", fees="5", executed_at=self.when, cumulative=200, fill_id="f2b"))
        self.assertEqual(second['order_status'], 'FILLED')
        state = self.c.budget.get_reservation(res.reservation_id)
        self.assertEqual(state.committed, Decimal('202.6000'))
        self.assertEqual(state.remaining, Decimal('0'))
        self.assertEqual(self.c.accounting.snapshot('acct2').positions, {'600000.SH': 200})


    def test_partial_fill_during_cancel_pending_preserves_cancel_state_and_releases_only_remainder(self):
        # A cancellation request may be outstanding when an earlier execution
        # report arrives. The fill must be booked, but the cancel remains pending.
        self.c.accounting.open_account("acct-cancel", "100000")
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "s1")):
            self.c.budget.configure_limit("acct-cancel", scope, key, "1000")
        reservation = reserve_uncontrolled_for_test(self.c.budget, 
            account_id="acct-cancel", asset_type="STOCK", strategy_id="s1", amount="300",
            idempotency_key="cancel-race-res", policy_id="p", policy_version="1", policy_sha256="a"*64)
        order = create_paper_order_uncontrolled_for_test(self.c.orders, 
            reservation_id=reservation.reservation_id, client_order_id="cancel-race-client",
            instrument="600000.SH", side="BUY", quantity=200)
        self.c.orders.acknowledge(order.order_id, acknowledgement_id="cancel-race-ack")
        self.c.orders.request_cancel(order.order_id, request_id="cancel-race-1")
        first = self.c.post_fill(order_id=order.order_id, fill_id="cancel-race-fill-1", quantity=100,
            risk_amount="101.3000", price="10", fees="5", executed_at=self.when,
            risk_inputs=risk_inputs(), fill_snapshot=make_fill_snapshot(
                "acct-cancel", positions=(RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 0),),
                nonce="cancel-race-nonce-1"), execution_report=make_execution_report(self.db, account_id="acct-cancel", order_id=order.order_id, instrument="600000.SH", side="BUY", quantity=100, price="10", fees="5", executed_at=self.when, cumulative=100, fill_id="cancel-race-fill-1"))
        self.assertEqual(first["order_status"], "CANCEL_PENDING")
        updated = self.c.orders.get_order(order.order_id)
        self.assertEqual(updated.filled_quantity, 100)
        state = self.c.budget.get_reservation(reservation.reservation_id)
        self.assertEqual(state.committed, Decimal("101.3000"))
        self.assertEqual(state.remaining, Decimal("198.7000"))
        self.assertEqual(state.status, "PARTIALLY_FILLED")

        with self.assertRaises(PermissionError):
            self.c.orders.confirm_cancel(order.order_id, confirmation_id="cancel-race-confirm-1")
        still_pending = self.c.orders.get_order(order.order_id)
        self.assertEqual(still_pending.status, "CANCEL_PENDING")
        self.assertEqual(still_pending.filled_quantity, 100)
        state = self.c.budget.get_reservation(reservation.reservation_id)
        self.assertEqual(state.committed, Decimal("101.3000"))
        self.assertEqual(state.remaining, Decimal("198.7000"))
        self.assertEqual(state.status, "PARTIALLY_FILLED")
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "s1")):
            self.assertEqual(self.c.budget.get_state("acct-cancel", scope, key).reserved, Decimal("198.7000"))
            self.assertEqual(self.c.budget.get_state("acct-cancel", scope, key).committed, Decimal("101.3000"))

    def test_late_fill_after_cancelled_state_quarantines_account(self):
        # Simulate a legacy/imported terminal cancel state. A subsequent fill
        # callback is a contradiction and must lock the account, not vanish.
        with self.c._session() as db:
            db.execute("UPDATE lifecycle_orders SET status='CANCELLED' WHERE order_id=?", (self.order.order_id,))
        with self.assertRaisesRegex(RuntimeError, "迟到成交触发账户对账冻结"):
            self.post(fill_id="late-after-cancel")
        with self.c._session() as db:
            lock = db.execute("SELECT locked,reason FROM reconciliation_locks WHERE account_id='acct'").fetchone()
            event = db.execute("SELECT event_type FROM lifecycle_events WHERE order_id=? AND event_key='late-after-cancel'",
                               (self.order.order_id,)).fetchone()
            quarantined = db.execute("SELECT report_sha256,reason FROM execution_report_quarantine WHERE fill_id='late-after-cancel'").fetchone()
        self.assertIsNotNone(lock)
        self.assertEqual(lock["locked"], 1)
        self.assertIn("迟到成交", lock["reason"])
        self.assertEqual(event["event_type"], "LATE_FILL_AFTER_CANCEL_QUARANTINED")
        self.assertIsNotNone(quarantined)
        self.assertEqual(len(quarantined["report_sha256"]), 64)
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)
        self.assertEqual(self.c.budget.get_reservation(self.res.reservation_id).remaining, Decimal("250"))

    def test_fake_quarantine_resolution_receipt_does_not_clear_audit_lock(self):
        with self.c._session() as db:
            db.execute("UPDATE lifecycle_orders SET status='CANCELLED' WHERE order_id=?",
                       (self.order.order_id,))
        with self.assertRaisesRegex(RuntimeError, "迟到成交触发账户对账冻结"):
            self.post(fill_id="late-receipt-not-enough")
        with self.c._session() as db:
            row = db.execute(
                "SELECT quarantine_id,report_sha256 FROM execution_report_quarantine WHERE fill_id=?",
                ("late-receipt-not-enough",),
            ).fetchone()
            self.assertIsNotNone(row)
            db.execute(
                "INSERT INTO unified_fill_commits(fill_id,order_id,payload_sha256,result_json) VALUES(?,?,?,?)",
                ("late-receipt-not-enough", self.order.order_id, "1" * 64, "{}"),
            )
            db.execute(
                """INSERT INTO execution_report_quarantine_resolutions(
                    resolution_id,quarantine_id,fill_id,account_id,order_id,report_sha256,
                    authorization_digest,broker_evidence_digest,approval_receipt_digest,
                    ledger_fingerprint,resolution_type
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                ("unverified-resolution", row["quarantine_id"], "late-receipt-not-enough",
                 "acct", self.order.order_id, row["report_sha256"], "2" * 64, "3" * 64,
                 "4" * 64, "5" * 64, "RECOVERED_FILL"),
            )
        audit = self.c.audit_account("acct")
        self.assertEqual(audit["status"], "MISMATCH")
        self.assertTrue(audit["locked"])
        self.assertEqual(audit["counts"]["unresolved_quarantine"], 1)
        self.assertTrue(any("未解决的隔离成交证据" in item for item in audit["differences"]))

    def test_fill_rejected_without_post_fill_portfolio_risk_evidence(self):
        snap = make_fill_snapshot(positions=(RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 0),))
        incomplete = PortfolioSnapshot(snap.account_id, snap.source_id, snap.observed_at, "no-portfolio",
            snap.account_equity, snap.positions, "", snap.source_signature, None)
        incomplete = PortfolioSnapshot(incomplete.account_id, incomplete.source_id, incomplete.observed_at,
            incomplete.nonce, incomplete.account_equity, incomplete.positions,
            snapshot_content_sha256(incomplete), incomplete.source_signature, None)
        with self.assertRaisesRegex(ValueError, "缺少完整ETF穿透"):
            self.post(fill_snapshot=incomplete)
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)

    def test_fill_rejected_when_post_fill_snapshot_quantity_does_not_match_accounting(self):
        wrong = make_fill_snapshot(positions=(RiskPosition("600000.SH", 99, Decimal("10"), Decimal("9"), 0),), nonce="wrong-post-qty")
        with self.assertRaisesRegex(ValueError, "成交后快照数量"):
            self.post(fill_snapshot=wrong)
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)

    def test_fill_rejected_when_post_fill_sector_risk_breaches_limit(self):
        snap = make_fill_snapshot(positions=(RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 0),), nonce="sector-breach-fill")
        inputs = snap.portfolio_risk_inputs
        limits = UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("0.5"), max_theme_weight=Decimal("1"), max_correlation_cluster_weight=Decimal("1"))
        bad_inputs = PortfolioRiskInputs(inputs.holdings, inputs.etf_components, inputs.security_metadata,
            inputs.liquidity, inputs.correlations, inputs.as_of, limits)
        altered = PortfolioSnapshot(snap.account_id, snap.source_id, snap.observed_at, snap.nonce,
            snap.account_equity, snap.positions, "", snap.source_signature, bad_inputs)
        altered = PortfolioSnapshot(altered.account_id, altered.source_id, altered.observed_at, altered.nonce,
            altered.account_equity, altered.positions, snapshot_content_sha256(altered),
            altered.source_signature, bad_inputs)
        with self.assertRaisesRegex(ValueError, "成交后统一组合风险闸门"):
            self.post(fill_snapshot=altered)
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)
        with self.c._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM unified_fill_commits").fetchone()[0], 0)
            risk_lock = db.execute("SELECT locked,reason FROM risk_control_locks WHERE account_id='acct'").fetchone()
            self.assertIsNotNone(risk_lock)
            self.assertEqual(risk_lock["locked"], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM risk_control_events WHERE account_id='acct'").fetchone()[0], 1)
        with self.assertRaisesRegex(RuntimeError, "组合风险控制锁定"):
            self.post(fill_id="after-risk-lock")

    def test_full_sell_recomputes_zero_post_fill_portfolio_and_records_fill(self):
        account = "acct-sell"
        self.c.accounting.open_account(account, "100000")
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "s1")):
            self.c.budget.configure_limit(account, scope, key, "1000")
        buy_reservation = reserve_uncontrolled_for_test(self.c.budget, account_id=account, asset_type="STOCK", strategy_id="s1",
            amount="250", idempotency_key="seed-buy-r1", policy_id="p", policy_version="1", policy_sha256="a"*64)
        buy_order = create_paper_order_uncontrolled_for_test(self.c.orders, reservation_id=buy_reservation.reservation_id,
            client_order_id="seed-buy-co1", instrument="600000.SH", side="BUY", quantity=100)
        self.c.orders.acknowledge(buy_order.order_id, acknowledgement_id="seed-buy-ack")
        buy_result = self.c.post_fill(order_id=buy_order.order_id, fill_id="seed-buy-fill", quantity=100,
            risk_amount="101.3000", price="10", fees="1", executed_at=self.when,
            risk_inputs=risk_inputs(positions=()),
            fill_snapshot=make_fill_snapshot(account,
                positions=(RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 0),),
                nonce="seed-buy-post"),
            execution_report=make_execution_report(self.db, account_id=account, order_id=buy_order.order_id,
                instrument="600000.SH", side="BUY", quantity=100, price="10", fees="1",
                executed_at=self.when, cumulative=100, fill_id="seed-buy-fill"))
        self.assertEqual(buy_result["order_status"], "FILLED")
        reservation = reserve_uncontrolled_for_test(self.c.budget, account_id=account, asset_type="STOCK", strategy_id="s1",
            amount="30", idempotency_key="sell-r1", policy_id="p", policy_version="1", policy_sha256="a"*64)
        order = create_paper_order_uncontrolled_for_test(self.c.orders, reservation_id=reservation.reservation_id,
            client_order_id="sell-co1", instrument="600000.SH", side="SELL", quantity=100)
        self.c.orders.acknowledge(order.order_id, acknowledgement_id="sell-ack")
        pre = (RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 100),)
        sell_time = self.when + timedelta(days=1)
        result = self.c.post_fill(order_id=order.order_id, fill_id="sell-fill-1", quantity=100,
            risk_amount="1.3000", price="10", fees="1", executed_at=sell_time,
            risk_inputs=dict(risk_inputs(positions=pre), side="SELL"),
            fill_snapshot=make_fill_snapshot(account, positions=(), nonce="sell-post-empty"),
            execution_report=make_execution_report(self.db, account_id=account, order_id=order.order_id,
                instrument="600000.SH", side="SELL", quantity=100, price="10", fees="1",
                executed_at=sell_time, cumulative=100, fill_id="sell-fill-1"))
        self.assertEqual(result["order_status"], "FILLED")
        self.assertEqual(self.c.accounting.snapshot(account).positions, {})
        self.assertEqual(self.c.accounting.snapshot(account).cash, Decimal("99998"))
        self.assertEqual(self.c.audit_account(account)["status"], "PASS")

    def test_fill_persists_immutable_execution_report_evidence(self):
        self.post()
        with self.c._session() as db:
            row = db.execute("SELECT * FROM execution_report_evidence WHERE fill_id='f1'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["broker_execution_id"], "broker-f1")
            self.assertEqual(row["cumulative_filled_quantity"], 100)
            with self.assertRaisesRegex(Exception, "immutable"):
                db.execute("UPDATE execution_report_evidence SET report_sha256=? WHERE fill_id='f1'", ("0" * 64,))
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")

    def test_execution_report_evidence_timestamp_is_persisted_as_canonical_utc(self):
        self.post()
        with self.c._session() as db:
            row = db.execute(
                "SELECT executed_at FROM execution_report_evidence WHERE fill_id='f1'"
            ).fetchone()
        self.assertEqual(row["executed_at"], "2026-12-21T02:00:00+00:00")

    def test_raw_signed_execution_envelope_is_persisted_and_audited(self):
        import hashlib
        self.c.execution_report_verifier = AcceptTestExecutionReportWithReceipt()
        raw = b'{"exact":"broker-signed-bytes","signature":"fixture"}'
        report = make_execution_report(
            self.db, account_id="acct", order_id=self.order.order_id,
            instrument="600000.SH", side="BUY", quantity=100, price="10",
            fees="5", executed_at=self.when, cumulative=100, fill_id="raw-envelope-fill")
        report = ExecutionReport(**(report.__dict__ | {"signed_envelope": raw}))
        self.post(fill_id="raw-envelope-fill", execution_report=report)
        with self.c._session() as db:
            row = db.execute(
                "SELECT signed_envelope,broker_envelope_sha256 FROM execution_report_evidence WHERE fill_id=?",
                ("raw-envelope-fill",)).fetchone()
            self.assertEqual(row["signed_envelope"], raw)
            self.assertEqual(row["broker_envelope_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")

    def test_raw_signed_execution_envelope_tampering_locks_account(self):
        import hashlib
        self.c.execution_report_verifier = AcceptTestExecutionReportWithReceipt()
        raw = b'{"exact":"original"}'
        report = make_execution_report(
            self.db, account_id="acct", order_id=self.order.order_id,
            instrument="600000.SH", side="BUY", quantity=100, price="10",
            fees="5", executed_at=self.when, cumulative=100, fill_id="tampered-envelope-fill")
        report = ExecutionReport(**(report.__dict__ | {"signed_envelope": raw}))
        self.post(fill_id="tampered-envelope-fill", execution_report=report)
        with self.c._session() as db:
            db.execute("DROP TRIGGER execution_report_evidence_no_update")
            db.execute("UPDATE execution_report_evidence SET signed_envelope=? WHERE fill_id=?",
                       (b'{"exact":"tampered"}', "tampered-envelope-fill"))
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("签名信封完整性" in item for item in result["differences"]))

    def test_execution_identity_metadata_tampering_locks_account(self):
        self.post(fill_id="identity-tamper-fill")
        with self.c._session() as db:
            db.execute("DROP TRIGGER execution_report_evidence_no_update")
            db.execute("UPDATE execution_report_evidence SET source_id=? WHERE fill_id=?",
                       ("substituted-source", "identity-tamper-fill"))
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("执行报告证据缺失或绑定不一致" in item
                            for item in result["differences"]))

    def test_internal_audit_locks_account_when_execution_report_evidence_is_missing(self):
        self.post()
        with self.c._session() as db:
            db.execute("DROP TRIGGER execution_report_evidence_no_delete")
            db.execute("DELETE FROM execution_report_evidence WHERE fill_id='f1'")
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("执行报告证据" in item for item in result["differences"]))

    def test_internal_audit_locks_account_when_reservation_is_unknown(self):
        self.c.budget.mark_unknown(self.res.reservation_id, reason="ambiguous broker outcome")
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("UNKNOWN风险预留" in item for item in result["differences"]))

    def test_internal_audit_locks_account_when_quarantine_evidence_is_unresolved(self):
        import sqlite3
        with self.c._session() as db:
            db.execute(
                """INSERT INTO execution_report_quarantine
                   (fill_id,account_id,order_id,source_id,broker_execution_id,
                    source_sequence,cumulative_filled_quantity,report_sha256,reason)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                ("late-fill-1", "acct", self.order.order_id, "broker-source",
                 "broker-exec-late-1", 17, 100, "b" * 64, "late fill after terminal state"),
            )
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertEqual(result["counts"]["unresolved_quarantine"], 1)
        self.assertTrue(any("未解决的隔离成交证据" in item for item in result["differences"]))

    def test_quarantine_evidence_cannot_be_updated_or_deleted(self):
        import sqlite3
        with self.c._session() as db:
            db.execute(
                """INSERT INTO execution_report_quarantine
                   (fill_id,account_id,order_id,source_id,broker_execution_id,
                    source_sequence,cumulative_filled_quantity,report_sha256,reason)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                ("immutable-late-fill", "acct", self.order.order_id, "broker-source",
                 "broker-exec-immutable", 18, 100, "c" * 64, "immutable evidence test"),
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute(
                    "UPDATE execution_report_quarantine SET reason='overwritten' WHERE fill_id=?",
                    ("immutable-late-fill",),
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute(
                    "DELETE FROM execution_report_quarantine WHERE fill_id=?",
                    ("immutable-late-fill",),
                )
            row = db.execute(
                "SELECT reason,report_sha256 FROM execution_report_quarantine WHERE fill_id=?",
                ("immutable-late-fill",),
            ).fetchone()
            self.assertEqual(row["reason"], "immutable evidence test")
            self.assertEqual(row["report_sha256"], "c" * 64)

    def test_fill_persists_immutable_portfolio_risk_evidence(self):
        self.post()
        with self.c._session() as db:
            row = db.execute("SELECT * FROM fill_portfolio_risk_evidence WHERE fill_id='f1'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["portfolio_risk_valid"], 1)
            with self.assertRaises(Exception):
                db.execute("UPDATE fill_portfolio_risk_evidence SET portfolio_risk_valid=0 WHERE fill_id='f1'")

    def test_internal_audit_passes_across_all_books(self):
        self.post()
        result = self.c.audit_account('acct')
        self.assertEqual(result['status'], 'PASS')
        self.assertFalse(result['locked'])
        self.assertEqual(result['counts']['lifecycle_fills'], 1)
        self.assertEqual(result['counts']['accounting_fills'], 1)

    def test_internal_audit_detects_duplicate_append_only_fill_event(self):
        self.post()
        with self.c._session() as db:
            payload = db.execute(
                "SELECT payload FROM accounting_events WHERE account_id='acct' "
                "AND fill_id='f1' AND event_type='UNIFIED_FILL_POSTED'"
            ).fetchone()["payload"]
            db.execute(
                "INSERT INTO accounting_events(account_id,fill_id,event_type,payload) "
                "VALUES(?,?,?,?)",
                ("acct", "f1", "UNIFIED_FILL_POSTED", payload),
            )
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("重复的不可变会计入账事件" in item for item in result["differences"]))

    def test_internal_audit_detects_append_only_cash_chain_tampering(self):
        self.post()
        with self.c._session() as db:
            db.execute("DROP TRIGGER IF EXISTS accounting_events_no_update")
            row = db.execute(
                "SELECT event_id,payload FROM accounting_events WHERE account_id='acct' "
                "AND fill_id='f1' AND event_type='UNIFIED_FILL_POSTED'"
            ).fetchone()
            payload = json.loads(row["payload"])
            payload["cash_before"] = "1"
            db.execute(
                "UPDATE accounting_events SET payload=? WHERE event_id=?",
                (json.dumps(payload, sort_keys=True), row["event_id"]),
            )
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("现金流水前后衔接" in item for item in result["differences"]))

    def test_internal_audit_detects_initial_cash_and_balance_tampering(self):
        self.post()
        with self.c._session() as db:
            db.execute(
                "UPDATE accounting_accounts SET initial_cash='90000',cash='88995' WHERE account_id='acct'"
            )
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("现金或持仓无法" in item for item in result["differences"]))

    def test_internal_audit_detects_account_cash_tampering_against_receipts(self):
        self.post()
        with self.c._session() as db:
            db.execute("UPDATE accounting_accounts SET cash='90000' WHERE account_id='acct'")
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("现金余额" in item for item in result["differences"]))

    def test_internal_audit_detects_fifo_lot_unit_cost_tampering_against_receipts(self):
        self.post()
        with self.c._session() as db:
            db.execute("UPDATE accounting_lots SET unit_cost='9.99' WHERE account_id='acct'")
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("FIFO批次成本/身份" in item for item in result["differences"]))

    def test_internal_audit_detects_fifo_lot_quantity_tampering_against_receipts(self):
        self.post()
        with self.c._session() as db:
            db.execute("UPDATE accounting_lots SET quantity=99 WHERE account_id='acct'")
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("净持仓" in item for item in result["differences"]))

    def test_internal_audit_detects_account_realized_pnl_tampering(self):
        self.post()
        with self.c._session() as db:
            db.execute(
                "UPDATE accounting_accounts SET realized_pnl='123.45' WHERE account_id='acct'"
            )
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("已实现盈亏" in item for item in result["differences"]))

    def test_internal_audit_detects_per_fill_realized_pnl_tampering(self):
        self.post()
        with self.c._session() as db:
            db.execute("UPDATE accounting_fills SET realized_pnl='123.45' WHERE fill_id='f1'")
            db.execute("UPDATE accounting_accounts SET realized_pnl='123.45' WHERE account_id='acct'")
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("单笔已实现盈亏" in item for item in result["differences"]))

    def test_internal_audit_detects_accounting_price_fee_and_timestamp_tampering(self):
        self.post()
        with self.c._session() as db:
            db.execute(
                "UPDATE accounting_fills SET price='999.99' WHERE fill_id='f1'"
            )
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any(
            "成交价格/费用/执行时间" in item for item in result["differences"]
        ))

    def test_internal_audit_locks_account_when_portfolio_risk_evidence_is_missing(self):
        self.post()
        with self.c._session() as db:
            db.execute("DROP TRIGGER fill_portfolio_risk_evidence_no_delete")
            db.execute("DELETE FROM fill_portfolio_risk_evidence WHERE fill_id='f1'")
        result = self.c.audit_account("acct")
        self.assertEqual(result["status"], "MISMATCH")
        self.assertTrue(result["locked"])
        self.assertTrue(any("组合风险证据缺失" in item for item in result["differences"]))

    def test_internal_audit_mismatch_locks_account_and_blocks_fill(self):
        with self.c._session() as db:
            db.execute("UPDATE budget_limits SET reserved_amount='99' WHERE account_id='acct' AND scope='ACCOUNT'")
        result = self.c.audit_account('acct')
        self.assertEqual(result['status'], 'MISMATCH')
        self.assertTrue(result['locked'])
        with self.assertRaisesRegex(RuntimeError, '一致性审计锁定'):
            self.post()
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)

    def test_restart_preserves_unified_commit(self):
        first = self.post()
        reopened = UnifiedFillCoordinator(self.db, risk_revaluation_service=make_service(), fill_snapshot_verifier=AcceptTestSnapshot(), execution_report_verifier=AcceptTestExecutionReport())
        self.assertEqual(reopened.post_fill(order_id=self.order.order_id, fill_id='f1', quantity=100,
            risk_amount='101.3000', price='10', fees='5', executed_at=self.when, risk_inputs=risk_inputs(),
            fill_snapshot=self.snapshots["f1"], execution_report=make_execution_report(self.db,
                account_id="acct", order_id=self.order.order_id, instrument="600000.SH", side="BUY",
                quantity=100, price="10", fees="5", executed_at=self.when, cumulative=100, fill_id="f1", sequence=1)), first)
        self.assertEqual(reopened.accounting.snapshot('acct').positions, {'600000.SH': 100})

    def test_fill_rejected_without_independent_execution_report(self):
        snapshot = make_fill_snapshot(positions=(RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 0),))
        with self.assertRaisesRegex(PermissionError, "独立来源签名的成交执行报告"):
            self.c.post_fill(order_id=self.order.order_id, fill_id="missing-execution-report", quantity=100,
                risk_amount="101.3000", price="10", fees="5", executed_at=self.when,
                risk_inputs=risk_inputs(), fill_snapshot=snapshot)
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)
        with self.c._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM unified_fill_commits").fetchone()[0], 0)

    def test_fill_rejected_without_central_revaluation_service(self):
        from qiyun.unified_fill import UnifiedFillCoordinator
        unconfigured = UnifiedFillCoordinator(self.db)
        with self.assertRaisesRegex(PermissionError, "中央风险重估服务"):
            unconfigured.post_fill(order_id=self.order.order_id, fill_id="no-risk", quantity=100,
                risk_amount="101.3000", price="10", fees="5", executed_at=self.when,
                risk_inputs=risk_inputs())
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)

    def test_fill_rejected_when_risk_input_does_not_match_order(self):
        wrong = dict(risk_inputs(), instrument="000001.SZ")
        with self.assertRaisesRegex(ValueError, "证券/方向/数量"):
            self.post(risk_inputs=wrong)
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)

    def test_fill_rejected_when_claimed_risk_is_not_recomputed_amount(self):
        with self.assertRaisesRegex(ValueError, "中央风险重估"):
            self.post(risk_amount="1")
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)


    def test_fill_rejected_without_independent_snapshot_verifier(self):
        unverified = UnifiedFillCoordinator(self.db, risk_revaluation_service=make_service(), execution_report_verifier=AcceptTestExecutionReport())
        with self.assertRaisesRegex(PermissionError, "独立验证"):
            unverified.post_fill(order_id=self.order.order_id, fill_id="no-snapshot", quantity=100,
                risk_amount="101.3000", price="10", fees="5", executed_at=self.when,
                risk_inputs=risk_inputs(), fill_snapshot=make_fill_snapshot(nonce="no-verifier"),
                execution_report=make_execution_report(self.db, account_id="acct", order_id=self.order.order_id,
                    instrument="600000.SH", side="BUY", quantity=100, price="10", fees="5",
                    executed_at=self.when, cumulative=100, fill_id="no-snapshot"))
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)

    def test_fill_snapshot_nonce_cannot_be_replayed_for_another_fill(self):
        self.post()
        with self.assertRaisesRegex(ValueError, "nonce 已使用"):
            self.c.post_fill(order_id=self.order.order_id, fill_id="f1-replay", quantity=100,
                risk_amount="101.3000", price="10", fees="5", executed_at=self.when,
                risk_inputs=risk_inputs(), fill_snapshot=self.snapshots["f1"], execution_report=make_execution_report(self.db,
                account_id="acct", order_id=self.order.order_id, instrument="600000.SH", side="BUY",
                quantity=100, price="10", fees="5", executed_at=self.when, cumulative=200, fill_id="f1-replay", sequence=2))
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 100)

    def test_fill_snapshot_account_must_match_order_account(self):
        with self.assertRaisesRegex(ValueError, "账户与订单账户不一致"):
            self.post(fill_snapshot=make_fill_snapshot("other", nonce="wrong-account"))
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)

    def test_fill_snapshot_evidence_is_immutable(self):
        self.post()
        with self.c._session() as db:
            with self.assertRaisesRegex(Exception, "immutable"):
                db.execute("UPDATE fill_snapshot_nonces SET source_id='forged' WHERE fill_id='f1'")

    def _run_multiprocess_fill_race(self, fees_by_worker, fill_ids=None):
        ctx = multiprocessing.get_context("fork")
        barrier = ctx.Barrier(len(fees_by_worker))
        queue = ctx.Queue()
        observed_at = __import__("time").time()
        fill_ids = fill_ids or ["mp-fill-1"] * len(fees_by_worker)
        args = [(self.db, self.order.order_id, fill_id, fees, observed_at,
                 self.when.isoformat(), barrier, queue) for fees, fill_id in zip(fees_by_worker, fill_ids)]
        processes = [ctx.Process(target=_multiprocess_fill_worker, args=a) for a in args]
        for process in processes:
            process.start()
        results = [queue.get(timeout=45) for _ in processes]
        for process in processes:
            process.join(timeout=45)
            if process.is_alive():
                process.terminate(); process.join()
                self.fail("多进程成交竞争进程未能退出")
            self.assertEqual(process.exitcode, 0)
        return results

    def test_multiprocess_same_fill_same_payload_is_exactly_once(self):
        results = self._run_multiprocess_fill_race(["5", "5"])
        self.assertEqual([r[0] for r in results].count("ok"), 2)
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {"600000.SH": 100})
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 100)
        with self.c._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM unified_fill_commits WHERE fill_id='mp-fill-1'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounting_fills WHERE fill_id='mp-fill-1'").fetchone()[0], 1)
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")

    def test_multiprocess_distinct_fill_ids_cannot_overfill_same_order(self):
        results = self._run_multiprocess_fill_race(["5", "5"], ["mp-fill-a", "mp-fill-b"])
        self.assertEqual([r[0] for r in results].count("ok"), 1)
        errors = [r for r in results if r[0] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn(errors[0][2], {"累计成交数量超过订单数量", "订单状态不允许成交入账"})
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {"600000.SH": 100})
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 100)
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")

    def test_multiprocess_same_fill_conflicting_payload_is_rejected(self):
        results = self._run_multiprocess_fill_race(["5", "6"])
        self.assertEqual([r[0] for r in results].count("ok"), 1)
        errors = [r for r in results if r[0] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("幂等冲突", errors[0][2])
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {"600000.SH": 100})
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 100)
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")

    def test_reconciliation_lock_blocks_normal_fill_ingestion(self):
        with self.c._session() as db:
            db.execute(
                """INSERT INTO reconciliation_locks(account_id,locked,reason)
                   VALUES('acct',1,'unresolved broker cumulative-fill mismatch')
                   ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason"""
            )
        with self.assertRaisesRegex(RuntimeError, "一致性审计锁定"):
            self.post()
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {})
        with self.c._session() as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM execution_report_evidence"
            ).fetchone()[0], 0)
            self.assertEqual(db.execute(
                "SELECT locked FROM reconciliation_locks WHERE account_id='acct'"
            ).fetchone()[0], 1)

    def test_reconciliation_lock_blocks_fill_recovery_for_unknown_order(self):
        self.c.orders.mark_unknown(self.order.order_id, reason="ambiguous broker outcome")
        with self.c._session() as db:
            db.execute(
                """INSERT INTO reconciliation_locks(account_id,locked,reason)
                   VALUES('acct',1,'missing authoritative execution evidence')
                   ON CONFLICT(account_id) DO UPDATE SET locked=1,reason=excluded.reason"""
            )
        with self.assertRaisesRegex(RuntimeError, "一致性审计锁定"):
            self.post()
        order = self.c.orders.get_order(self.order.order_id)
        reservation = self.c.budget.get_reservation(self.res.reservation_id)
        self.assertEqual(order.status, "UNKNOWN")
        self.assertEqual(order.filled_quantity, 0)
        self.assertEqual(reservation.status, "UNKNOWN")
        self.assertEqual(reservation.remaining, Decimal("250"))
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {})
        with self.c._session() as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM execution_report_evidence"
            ).fetchone()[0], 0)
            self.assertEqual(db.execute(
                "SELECT locked FROM reconciliation_locks WHERE account_id='acct'"
            ).fetchone()[0], 1)

    def test_verified_late_fill_after_cancel_reholds_uncommitted_risk_budget(self):
        from qiyun.order_lifecycle import OrderLifecycleLedger

        terminal = OrderLifecycleLedger(
            self.db,
            authoritative_report_verifier=AcceptTestTerminalReport(),
            clock=lambda: datetime.now(timezone.utc).timestamp(),
        )
        terminal.apply_authoritative_terminal_report(
            self.order.order_id,
            source_id="test-order-status-source",
            source_sequence=1,
            status="CANCELLED",
            cumulative_filled_quantity=0,
            as_of=datetime.now(timezone.utc).isoformat(),
            nonce="late-fill-terminal-nonce",
            signature="test-terminal-signature",
        )
        # The authenticated fill is preserved in quarantine, not silently
        # booked against a terminal cancel. Its released uncommitted reserve
        # must nevertheless be re-held while the account is frozen.
        with self.assertRaisesRegex(RuntimeError, "已重新冻结未占用风险预算"):
            self.post(fill_id="verified-late-fill-after-cancel")

        # A second, distinct, monotonically sequenced late fill must also be
        # quarantined without re-holding the same order reserve a second time.
        second_report = make_execution_report(
            self.db, account_id="acct", order_id=self.order.order_id,
            instrument="600000.SH", side="BUY", quantity=100, price="10",
            fees="5", executed_at=self.when, cumulative=100,
            fill_id="verified-late-fill-after-cancel-2", sequence=2,
        )
        second_report = ExecutionReport(**(
            second_report.__dict__ | {"signed_envelope": b"broker-signed-late-fill-envelope"}
        ))
        self.c.execution_report_verifier = AcceptTestExecutionReportWithReceipt()
        with self.assertRaisesRegex(RuntimeError, "等待独立对账"):
            self.post(
                fill_id="verified-late-fill-after-cancel-2",
                execution_report=second_report,
            )

        order = self.c.orders.get_order(self.order.order_id)
        reservation = self.c.budget.get_reservation(self.res.reservation_id)
        self.assertEqual(order.status, "CANCELLED")
        self.assertEqual(order.filled_quantity, 0)
        self.assertEqual(reservation.status, "UNKNOWN")
        self.assertEqual(reservation.remaining, Decimal("250"))
        self.assertEqual(reservation.committed, Decimal("0"))
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "s1")):
            self.assertEqual(
                self.c.budget.get_state("acct", scope, key).reserved,
                Decimal("250"),
            )
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {})
        with self.c._session() as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM execution_report_quarantine WHERE fill_id=?",
                ("verified-late-fill-after-cancel",),
            ).fetchone()[0], 1)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM execution_report_quarantine WHERE order_id=?",
                (self.order.order_id,),
            ).fetchone()[0], 2)
            preserved = db.execute(
                "SELECT evidence_payload,evidence_payload_sha256,signed_envelope,signed_envelope_sha256,report_sha256 "
                "FROM execution_report_quarantine WHERE fill_id=?",
                ("verified-late-fill-after-cancel-2",),
            ).fetchone()
            expected_payload = json.dumps(
                execution_report_payload(second_report), sort_keys=True,
                separators=(",", ":"), ensure_ascii=False,
            ).encode("utf-8")
            import hashlib
            self.assertEqual(preserved["evidence_payload"], expected_payload)
            self.assertEqual(preserved["evidence_payload_sha256"], hashlib.sha256(expected_payload).hexdigest())
            self.assertEqual(preserved["report_sha256"], hashlib.sha256(expected_payload).hexdigest())
            self.assertEqual(preserved["signed_envelope"], b"broker-signed-late-fill-envelope")
            self.assertEqual(
                preserved["signed_envelope_sha256"],
                hashlib.sha256(b"broker-signed-late-fill-envelope").hexdigest(),
            )
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM budget_events WHERE event_type='LATE_FILL_QUARANTINE_RISK_REHELD'"
            ).fetchone()[0], 1)
            self.assertEqual(db.execute(
                "SELECT locked FROM reconciliation_locks WHERE account_id='acct'"
            ).fetchone()[0], 1)
            event = db.execute(
                "SELECT payload FROM budget_events WHERE event_type='LATE_FILL_QUARANTINE_RISK_REHELD'"
            ).fetchone()
            self.assertIsNotNone(event)
            self.assertEqual(json.loads(event[0])["reheld_uncommitted_risk"], "250")

    def test_fill_sequence_is_fenced_by_newer_terminal_report(self):
        with self.c._session() as db:
            db.execute(
                """INSERT INTO lifecycle_authoritative_reports(
                    report_id,order_id,account_id,source_id,source_sequence,status,
                    cumulative_filled_quantity,as_of,nonce,payload_sha256,signature
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                ("terminal-report-2", self.order.order_id, "acct",
                 "test-execution-source", 2, "CANCELLED", 0,
                 self.when.isoformat(), "terminal-nonce-2", "a"*64, "test-signature"))
        with self.assertRaises(RuntimeError):
            self.post()
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {})
        with self.c._session() as db:
            self.assertEqual(db.execute(
                "SELECT locked FROM reconciliation_locks WHERE account_id='acct'"
            ).fetchone()[0], 1)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM execution_report_evidence"
            ).fetchone()[0], 0)

    def test_account_audit_detects_cross_stream_source_sequence_reuse(self):
        self.post()
        with self.c._session() as db:
            evidence = db.execute(
                "SELECT source_id,source_sequence,cumulative_filled_quantity FROM execution_report_evidence WHERE order_id=?",
                (self.order.order_id,),
            ).fetchone()
            report_id = "cross-stream-duplicate-sequence"
            payload_sha = "b" * 64
            db.execute(
                """INSERT INTO lifecycle_authoritative_reports(
                    report_id,order_id,account_id,source_id,source_sequence,status,
                    cumulative_filled_quantity,as_of,nonce,payload_sha256,signature
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (report_id, self.order.order_id, "acct", evidence["source_id"],
                 evidence["source_sequence"], "CANCELLED",
                 evidence["cumulative_filled_quantity"], self.when.isoformat(),
                 "cross-stream-terminal-nonce", payload_sha, "test-signature"),
            )
            db.execute(
                """INSERT INTO lifecycle_events(
                    order_id,account_id,event_type,event_key,payload
                ) VALUES(?,?,?,?,?)""",
                (self.order.order_id, "acct", "AUTHORITATIVE_TERMINAL_CONFIRMED",
                 report_id, json.dumps({
                     "status": "CANCELLED", "source_id": evidence["source_id"],
                     "source_sequence": evidence["source_sequence"],
                     "cumulative_filled_quantity": evidence["cumulative_filled_quantity"],
                     "report_sha256": payload_sha,
                 }, sort_keys=True, separators=(",", ":"))),
            )
        audit = self.c.audit_account("acct")
        self.assertEqual(audit["status"], "MISMATCH")
        self.assertTrue(audit["locked"])
        self.assertTrue(any("券商跨报告流序号重复" in item for item in audit["differences"]))

    def test_mismatched_accounting_account_rolls_back(self):
        # Existing order account cannot be silently posted to a different account.
        with self.c._session() as db:
            db.execute('DELETE FROM accounting_accounts WHERE account_id=?', ('acct',))
        with self.assertRaises(KeyError):
            self.post()
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)


    def test_multiprocess_fill_racing_authoritative_cancel_never_leaves_unreconciled_books(self):
        import multiprocessing
        import sqlite3

        observed_at = __import__("time").time()
        ctx = multiprocessing.get_context("fork")
        barrier = ctx.Barrier(2)
        queue = ctx.Queue()
        fill_process = ctx.Process(
            target=_multiprocess_fill_worker,
            args=(
                self.db, self.order.order_id, "terminal-race-fill", "5",
                observed_at, self.when.isoformat(), barrier, queue,
            ),
        )
        terminal_process = ctx.Process(
            target=_multiprocess_terminal_report_worker,
            args=(self.db, self.order.order_id, barrier, queue),
        )
        fill_process.start()
        terminal_process.start()
        results = [queue.get(timeout=40), queue.get(timeout=40)]
        for process in (fill_process, terminal_process):
            process.join(timeout=40)
            if process.is_alive():
                process.terminate()
                process.join()
                self.fail("成交与权威撤单竞争进程未能退出")
            self.assertEqual(process.exitcode, 0)

        order = self.c.orders.get_order(self.order.order_id)
        reservation = self.c.budget.get_reservation(self.res.reservation_id)
        account = self.c.accounting.snapshot("acct")
        with sqlite3.connect(self.db) as db:
            lock = db.execute(
                "SELECT locked FROM reconciliation_locks WHERE account_id='acct'"
            ).fetchone()
            self.assertIsNotNone(lock)
            self.assertEqual(lock[0], 1)
            fill_rows = db.execute(
                "SELECT COUNT(*) FROM lifecycle_fills WHERE order_id=?",
                (self.order.order_id,),
            ).fetchone()[0]
            evidence_rows = db.execute(
                "SELECT COUNT(*) FROM execution_report_evidence WHERE order_id=?",
                (self.order.order_id,),
            ).fetchone()[0]

        self.assertIn(order.status, {"FILLED", "CANCELLED"})
        self.assertEqual(fill_rows, evidence_rows)
        self.assertIn(fill_rows, (0, 1))
        if order.status == "FILLED":
            self.assertEqual(fill_rows, 1)
            self.assertEqual(account.positions, {"600000.SH": 100})
            self.assertEqual(reservation.status, "COMPLETED")
            self.assertEqual(reservation.remaining, Decimal("0"))
            self.assertEqual(reservation.committed, Decimal("101.3000"))
            for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "s1")):
                self.assertEqual(
                    self.c.budget.get_state("acct", scope, key).reserved,
                    Decimal("0"),
                )
            self.assertTrue(any(item[0] == "terminal_error" for item in results))
        else:
            # The cancel won the write-lock race. A subsequently verified fill
            # is quarantined and its released reserve is re-held as UNKNOWN.
            # The account remains locked; zero reserved risk would be unsafe.
            self.assertEqual(fill_rows, 0)
            self.assertEqual(account.positions, {})
            self.assertEqual(reservation.status, "UNKNOWN")
            self.assertEqual(reservation.remaining, Decimal("250"))
            self.assertEqual(reservation.committed, Decimal("0"))
            for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "s1")):
                self.assertEqual(
                    self.c.budget.get_state("acct", scope, key).reserved,
                    Decimal("250"),
                )
            with sqlite3.connect(self.db) as db:
                quarantined = db.execute(
                    "SELECT COUNT(*) FROM execution_report_quarantine WHERE order_id=?",
                    (self.order.order_id,),
                ).fetchone()[0]
                self.assertEqual(quarantined, 1)
            self.assertTrue(any(item[0] == "terminal_ok" for item in results))


    def test_execution_evidence_insert_failure_rolls_back_every_ledger(self):
        import sqlite3
        with sqlite3.connect(self.db) as db:
            db.execute(
                """CREATE TRIGGER fail_execution_evidence_insert
                   BEFORE INSERT ON execution_report_evidence
                   BEGIN SELECT RAISE(ABORT, 'injected execution evidence failure'); END"""
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "injected execution evidence failure"):
            self.post(fill_id="execution-evidence-failure")

        self.assertEqual(self.c.orders.get_order(self.order.order_id).status, "ACKNOWLEDGED")
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)
        held = self.c.budget.get_reservation(self.res.reservation_id)
        self.assertEqual(held.status, "OPEN")
        self.assertEqual(held.remaining, Decimal("250"))
        self.assertEqual(held.committed, Decimal("0"))
        self.assertEqual(self.c.accounting.snapshot("acct").cash, Decimal("100000"))
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {})
        with self.c._session() as db:
            for table in (
                "fills", "lifecycle_fills", "unified_fill_commits",
                "execution_report_evidence", "fill_portfolio_risk_evidence",
                "fill_snapshot_nonces",
            ):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM budget_events WHERE event_type='UNIFIED_FILL_COMMITTED'"
            ).fetchone()[0], 0)

    def test_portfolio_evidence_insert_failure_rolls_back_execution_evidence_and_books(self):
        import sqlite3
        with sqlite3.connect(self.db) as db:
            db.execute(
                """CREATE TRIGGER fail_portfolio_evidence_insert
                   BEFORE INSERT ON fill_portfolio_risk_evidence
                   BEGIN SELECT RAISE(ABORT, 'injected portfolio evidence failure'); END"""
            )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "injected portfolio evidence failure"):
            self.post(fill_id="portfolio-evidence-failure")

        self.assertEqual(self.c.orders.get_order(self.order.order_id).status, "ACKNOWLEDGED")
        self.assertEqual(self.c.orders.get_order(self.order.order_id).filled_quantity, 0)
        held = self.c.budget.get_reservation(self.res.reservation_id)
        self.assertEqual(held.status, "OPEN")
        self.assertEqual(held.remaining, Decimal("250"))
        self.assertEqual(held.committed, Decimal("0"))
        self.assertEqual(self.c.accounting.snapshot("acct").cash, Decimal("100000"))
        self.assertEqual(self.c.accounting.snapshot("acct").positions, {})
        with self.c._session() as db:
            for table in (
                "fills", "lifecycle_fills", "unified_fill_commits",
                "execution_report_evidence", "fill_portfolio_risk_evidence",
                "fill_snapshot_nonces",
            ):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM budget_events WHERE event_type='UNIFIED_FILL_COMMITTED'"
            ).fetchone()[0], 0)


    def test_process_crash_mid_unified_ledger_transaction_recovers_all_books(self):
        import subprocess
        import sys

        script = r'''import os, sqlite3, sys
database, order_id, reservation_id = sys.argv[1:4]
db = sqlite3.connect(database, isolation_level=None, timeout=20)
db.execute("PRAGMA synchronous=FULL")
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE accounting_accounts SET cash='1' WHERE account_id='acct'")
db.execute("UPDATE lifecycle_orders SET filled_quantity=100,status='FILLED' WHERE order_id=?", (order_id,))
db.execute("UPDATE reservations SET remaining='0',committed='101.3000',status='COMPLETED' WHERE reservation_id=?", (reservation_id,))
db.execute("UPDATE budget_limits SET reserved_amount='0',committed_amount='101.3000' WHERE account_id='acct'")
db.execute("INSERT INTO fills(fill_id,reservation_id,risk_amount,payload_sha256) VALUES('crash-uncommitted',?,'101.3',?)", (reservation_id,'a'*64))
db.execute("INSERT INTO lifecycle_fills(fill_id,order_id,quantity,risk_amount,payload_sha256) VALUES('crash-uncommitted',?,100,'101.3',?)", (order_id,'b'*64))
os._exit(73)
'''
        result = subprocess.run(
            [sys.executable, "-c", script, self.db, self.order.order_id, self.res.reservation_id],
            check=False,
        )
        self.assertEqual(result.returncode, 73)

        # Re-open through the real ledger adapters after the child process died
        # with an IMMEDIATE transaction open and before COMMIT.
        order = self.c.orders.get_order(self.order.order_id)
        reservation = self.c.budget.get_reservation(self.res.reservation_id)
        account = self.c.accounting.snapshot("acct")
        self.assertEqual(order.status, "ACKNOWLEDGED")
        self.assertEqual(order.filled_quantity, 0)
        self.assertEqual(reservation.status, "OPEN")
        self.assertEqual(reservation.remaining, Decimal("250"))
        self.assertEqual(reservation.committed, Decimal("0"))
        self.assertEqual(account.cash, Decimal("100000"))
        self.assertEqual(account.positions, {})
        with self.c._session() as db:
            for table in ("fills", "lifecycle_fills", "unified_fill_commits", "execution_report_evidence"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM budget_events WHERE event_type='UNIFIED_FILL_COMMITTED'").fetchone()[0],
                0,
            )
        self.assertEqual(self.c.audit_account("acct")["status"], "PASS")


if __name__ == '__main__':
    unittest.main()
