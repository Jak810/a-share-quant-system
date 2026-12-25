import tempfile
import unittest
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal
from types import MappingProxyType

from qiyun.models import RiskConfig
from qiyun.risk_policy import RiskPolicySnapshot
from qiyun.risk_revaluation import CentralRiskRevaluationService
from qiyun.risk_controlled_orders import (
    PortfolioSnapshot, PortfolioRiskInputs, RiskControlledOrderCoordinator, snapshot_content_sha256,
)
from qiyun.risk_revaluation import RiskPosition
from qiyun.risk_exposure import Holding, Component
from qiyun.unified_portfolio_risk import LiquidityObservation, CorrelationObservation, UnifiedPortfolioRiskLimits
from qiyun.risk_budget import RiskBudgetLedger


class TestSnapshotVerifier:
    def verify(self, snapshot):
        return snapshot.source_signature == "test-valid-signature"


def make_policy():
    return RiskPolicySnapshot(
        policy_id="PAPER-TEST", version="1.0", status="draft", config=RiskConfig(),
        effective_from=None, approved_by=None, approved_at=None,
        parameter_status=MappingProxyType({"risk_per_trade": "unapproved"}),
        content_sha256="a" * 64,
    )


def make_snapshot(account="acct", now=1_800_000_000, nonce="n-1", signature="test-valid-signature"):
    position = RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 100)
    as_of = datetime.fromtimestamp(now, timezone.utc).date() if isinstance(now, (int, float)) and now == now else datetime(2027, 1, 15, tzinfo=timezone.utc).date()
    inputs = PortfolioRiskInputs(
        holdings=(Holding("600000.SH", "STOCK", Decimal("1000")),),
        etf_components={},
        security_metadata={"600000.SH": Component("600000.SH", Decimal("1"), "银行", ("金融",))},
        liquidity={"600000.SH": LiquidityObservation("600000.SH", Decimal("1000000"), as_of, "test", 20)},
        correlations=(), as_of=as_of,
        limits=UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("1"), max_theme_weight=Decimal("1")),
    )
    item = PortfolioSnapshot(account, "test-source", now, nonce, "100000", (position,), "", signature, inputs)
    return PortfolioSnapshot(item.account_id, item.source_id, item.observed_at, item.nonce,
                             item.account_equity, item.positions, snapshot_content_sha256(item),
                             item.source_signature, inputs)


class RiskControlledOrderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "paper.sqlite3"
        self.budget = RiskBudgetLedger(self.db)
        for scope, key, limit in (("ACCOUNT", "*", 10000), ("ASSET", "STOCK", 9000),
                                  ("STRATEGY", "alpha", 8000)):
            self.budget.configure_limit("acct", scope, key, limit)
        self.service = CentralRiskRevaluationService(make_policy())
        self.coordinator = RiskControlledOrderCoordinator(
            self.db, risk_service=self.service, snapshot_verifier=TestSnapshotVerifier(),
            max_snapshot_age_seconds=30, clock=lambda: 1_800_000_000)
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        self.admission = PaperOrderAdmissionService(self.coordinator, token_secret=b"risk-controlled-tests-secret-32-bytes",
            ttl_seconds=60, clock=lambda: 1_800_000_000)

    def tearDown(self):
        self.tmp.cleanup()

    def create(self, snapshot=None, **kwargs):
        args = dict(account_id="acct", asset_type="STOCK", strategy_id="alpha",
                    reservation_idempotency_key="reserve-1", client_order_id="client-1",
                    instrument="600000.SH", side="BUY", quantity=100,
                    price="10", stop_price="9", snapshot=snapshot or make_snapshot())
        args.update(kwargs)
        authorization = self.admission.admit(**args)
        return self.coordinator.orders.get_order(authorization.order_id)

    def _admission_request(self, snapshot=None):
        return dict(account_id="acct", asset_type="STOCK", strategy_id="alpha",
            reservation_idempotency_key="paper-auth-reserve", client_order_id="paper-auth-client",
            instrument="600000.SH", side="BUY", quantity=100, price="10", stop_price="9",
            snapshot=snapshot or make_snapshot(nonce="paper-auth-nonce"))

    def test_paper_admission_issues_and_atomically_consumes_single_use_authorization(self):
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        admission = PaperOrderAdmissionService(self.coordinator, token_secret=b"P" * 32,
            ttl_seconds=60, clock=lambda: 1_800_000_000,
            risk_manager_authorizer=lambda credential, token: credential == "risk-admin")
        authorization = admission.admit(**self._admission_request())
        self.assertEqual(authorization.environment, "PAPER")
        with self.budget._session() as db:
            self.assertIsNotNone(db.execute("SELECT 1 FROM reservations WHERE reservation_id=?", (authorization.reservation_id,)).fetchone())
            self.assertIsNotNone(db.execute("SELECT 1 FROM lifecycle_orders WHERE order_id=?", (authorization.order_id,)).fetchone())
            self.assertIsNotNone(db.execute("SELECT 1 FROM paper_risk_authorizations WHERE order_id=?", (authorization.order_id,)).fetchone())
        binding = admission.consume(authorization.token, order_id=authorization.order_id, account_id="acct")
        self.assertEqual(binding["environment"], "PAPER")
        self.assertEqual(binding["instrument"], "600000.SH")
        with self.assertRaisesRegex(PermissionError, "已消费"):
            admission.consume(authorization.token, order_id=authorization.order_id, account_id="acct")

    def test_reconciliation_freeze_after_issue_blocks_paper_authorization_consumption(self):
        authorization = self.admission.admit(**self._admission_request())
        with self.budget._session() as db:
            db.execute(
                "INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES('acct',1,'audit mismatch')"
            )
        with self.assertRaisesRegex(PermissionError, "冻结状态"):
            self.admission.consume(
                authorization.token, order_id=authorization.order_id, account_id="acct"
            )
        with self.budget._session() as db:
            row = db.execute(
                "SELECT status FROM paper_risk_authorizations WHERE authorization_id=?",
                (authorization.authorization_id,)
            ).fetchone()
            self.assertEqual(row["status"], "ISSUED")

    def test_risk_freeze_after_issue_blocks_paper_authorization_consumption(self):
        authorization = self.admission.admit(**self._admission_request())
        with self.budget._session() as db:
            db.execute(
                "INSERT INTO risk_control_locks(account_id,locked,reason) VALUES('acct',1,'risk stop')"
            )
        with self.assertRaisesRegex(PermissionError, "冻结状态"):
            self.admission.consume(
                authorization.token, order_id=authorization.order_id, account_id="acct"
            )
        with self.budget._session() as db:
            row = db.execute(
                "SELECT status FROM paper_risk_authorizations WHERE authorization_id=?",
                (authorization.authorization_id,)
            ).fetchone()
            self.assertEqual(row["status"], "ISSUED")

    def test_paper_admission_idempotent_retry_returns_same_token(self):
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        admission = PaperOrderAdmissionService(self.coordinator, token_secret=b"Q" * 32,
            ttl_seconds=60, clock=lambda: 1_800_000_000)
        request = self._admission_request()
        first = admission.admit(**request)
        second = admission.admit(**request)
        self.assertEqual(first.authorization_id, second.authorization_id)
        self.assertEqual(first.token, second.token)
        self.assertEqual(self.budget.get_state("acct", "ACCOUNT", "*").reserved,
                         self.budget.get_reservation(first.reservation_id).amount)

    def test_paper_authorization_cannot_cross_environment_or_account(self):
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        admission = PaperOrderAdmissionService(self.coordinator, token_secret=b"R" * 32,
            clock=lambda: 1_800_000_000)
        authorization = admission.admit(**self._admission_request())
        with self.assertRaisesRegex(PermissionError, "不得用于"):
            admission.consume(authorization.token, order_id=authorization.order_id,
                              account_id="acct", environment="MANUAL_LIVE")
        with self.assertRaisesRegex(PermissionError, "绑定不匹配"):
            admission.consume(authorization.token, order_id=authorization.order_id, account_id="other")
        wrong_key_service = PaperOrderAdmissionService(self.coordinator, token_secret=b"W" * 32,
            clock=lambda: 1_800_000_000)
        with self.assertRaisesRegex(PermissionError, "凭证认证失败"):
            wrong_key_service.consume(authorization.token, order_id=authorization.order_id, account_id="acct")

    def test_expired_paper_authorization_does_not_release_reserved_risk(self):
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        now = [1_800_000_000]
        admission = PaperOrderAdmissionService(self.coordinator, token_secret=b"S" * 32,
            ttl_seconds=5, clock=lambda: now[0])
        authorization = admission.admit(**self._admission_request())
        now[0] += 6
        with self.assertRaisesRegex(PermissionError, "已过期"):
            admission.consume(authorization.token, order_id=authorization.order_id, account_id="acct")
        self.assertGreater(self.budget.get_state("acct", "ACCOUNT", "*").reserved, 0)
        with self.budget._session() as db:
            status = db.execute("SELECT status FROM paper_risk_authorizations WHERE authorization_id=?", (authorization.authorization_id,)).fetchone()[0]
        self.assertEqual(status, "EXPIRED")

    def test_paper_authorization_revoke_requires_independent_risk_manager(self):
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        admission = PaperOrderAdmissionService(self.coordinator, token_secret=b"T" * 32,
            clock=lambda: 1_800_000_000,
            risk_manager_authorizer=lambda credential, token: credential == "risk-admin")
        authorization = admission.admit(**self._admission_request())
        with self.assertRaises(PermissionError):
            admission.revoke(authorization.token, reason="test", risk_manager_credential="strategy")
        admission.revoke(authorization.token, reason="approved risk stop", risk_manager_credential="risk-admin")
        with self.assertRaisesRegex(PermissionError, "已消费、撤销或过期"):
            admission.consume(authorization.token, order_id=authorization.order_id, account_id="acct")
        self.assertGreater(self.budget.get_state("acct", "ACCOUNT", "*").reserved, 0)

    def test_paper_authorization_binding_fields_are_immutable(self):
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        admission = PaperOrderAdmissionService(self.coordinator, token_secret=b"V" * 32,
            clock=lambda: 1_800_000_000)
        authorization = admission.admit(**self._admission_request())
        with self.budget._session() as db:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                db.execute("UPDATE paper_risk_authorizations SET binding_json='{}' WHERE authorization_id=?",
                           (authorization.authorization_id,))

    def test_paper_authorization_issue_failure_rolls_back_order_and_budget(self):
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        admission = PaperOrderAdmissionService(self.coordinator, token_secret=b"U" * 32,
            clock=lambda: 1_800_000_000)
        with self.budget._session() as db:
            db.execute("CREATE TRIGGER fail_paper_auth BEFORE INSERT ON paper_risk_authorizations BEGIN SELECT RAISE(ABORT,'forced authorization failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            admission.admit(**self._admission_request())
        with self.budget._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lifecycle_orders").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 0)
        self.assertEqual(self.budget.get_state("acct", "ACCOUNT", "*").reserved, 0)

    def test_direct_order_creation_without_paper_admission_is_closed(self):
        request = self._admission_request()
        request.pop("reservation_idempotency_key")
        request.pop("client_order_id")
        with self.assertRaisesRegex(PermissionError, "必须经PaperOrderAdmissionService"):
            self.coordinator.create_order(account_id="acct", asset_type="STOCK", strategy_id="alpha",
                reservation_idempotency_key="direct-bypass", client_order_id="direct-bypass",
                instrument="600000.SH", side="BUY", quantity=100, price="10", stop_price="9",
                snapshot=make_snapshot())
        with self.assertRaisesRegex(PermissionError, "身份无效"):
            self.coordinator.create_order(account_id="acct", asset_type="STOCK", strategy_id="alpha",
                reservation_idempotency_key="forged-callback", client_order_id="forged-callback",
                instrument="600000.SH", side="BUY", quantity=100, price="10", stop_price="9",
                snapshot=make_snapshot(nonce="forged-callback"),
                _paper_authorization_issuer=lambda db, binding: None)
        self.assertEqual(self.budget.get_state("acct", "ACCOUNT", "*").reserved, 0)

    def test_atomic_risk_reservation_and_order_creation(self):
        order = self.create()
        self.assertEqual(order.status, "CREATED")
        reservation = self.budget.get_reservation(order.reservation_id)
        self.assertEqual(reservation.status, "OPEN")
        self.assertEqual(reservation.amount, self.budget.get_state("acct", "ACCOUNT", "*").reserved)
        self.assertEqual(reservation.policy_sha256, "a" * 64)

    def test_missing_verifier_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "验证器"):
            RiskControlledOrderCoordinator(self.db, risk_service=self.service,
                                           snapshot_verifier=None, clock=lambda: 1_800_000_000)

    def test_invalid_signature_rejected(self):
        with self.assertRaises(PermissionError):
            self.create(snapshot=make_snapshot(signature="forged"))
        self.assertEqual(self.budget.get_state("acct", "ACCOUNT", "*").reserved, 0)

    def test_stale_snapshot_rejected(self):
        with self.assertRaisesRegex(ValueError, "过期"):
            self.create(snapshot=make_snapshot(now=1_799_999_000))

    def test_modified_snapshot_content_rejected(self):
        snap = make_snapshot()
        altered = PortfolioSnapshot(snap.account_id, snap.source_id, snap.observed_at, snap.nonce,
                                     "200000", snap.positions, snap.content_sha256, snap.source_signature,
                                     snap.portfolio_risk_inputs)
        with self.assertRaisesRegex(ValueError, "哈希"):
            self.create(snapshot=altered)

    def test_nonce_replay_rejected(self):
        snap = make_snapshot()
        self.create(snapshot=snap)
        with self.assertRaisesRegex(PermissionError, "nonce"):
            self.create(snapshot=snap, reservation_idempotency_key="reserve-2", client_order_id="client-2")

    def test_budget_failure_leaves_no_order_or_reservation(self):
        for scope, key in (("ACCOUNT", "*"), ("ASSET", "STOCK"), ("STRATEGY", "alpha")):
            self.budget.configure_limit("acct", scope, key, 1)
        with self.assertRaisesRegex(ValueError, "预算不足"):
            self.create()
        with self.budget._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lifecycle_orders").fetchone()[0], 0)

    def test_idempotent_retry_returns_same_order(self):
        snap = make_snapshot()
        first = self.create(snapshot=snap)
        second = self.create(snapshot=snap)
        self.assertEqual(first.order_id, second.order_id)
        self.assertEqual(self.budget.get_state("acct", "ACCOUNT", "*").reserved,
                         self.budget.get_reservation(first.reservation_id).amount)

    def test_policy_is_bound_to_reservation_and_order(self):
        order = self.create()
        self.assertEqual(order.policy_id, self.service.policy.policy_id)
        self.assertEqual(order.policy_version, self.service.policy.version)
        with self.budget._session() as db:
            evidence = db.execute("SELECT * FROM controlled_order_evidence WHERE order_id=?", (order.order_id,)).fetchone()
            self.assertIsNotNone(evidence)
            self.assertEqual(len(evidence["snapshot_sha256"]), 64)
            self.assertEqual(len(evidence["revaluation_sha256"]), 64)

    def test_non_finite_snapshot_timestamp_rejected(self):
        snap = make_snapshot(now=float("nan"))
        with self.assertRaisesRegex(ValueError, "有限数值"):
            self.create(snapshot=snap)


    def test_missing_portfolio_risk_evidence_fails_closed(self):
        snap = make_snapshot()
        incomplete = PortfolioSnapshot(snap.account_id, snap.source_id, snap.observed_at, snap.nonce,
            snap.account_equity, snap.positions, "", snap.source_signature, None)
        incomplete = PortfolioSnapshot(incomplete.account_id, incomplete.source_id, incomplete.observed_at,
            incomplete.nonce, incomplete.account_equity, incomplete.positions,
            snapshot_content_sha256(incomplete), incomplete.source_signature, None)
        with self.assertRaisesRegex(ValueError, "签名绑定"):
            self.create(snapshot=incomplete)

    def test_position_and_lookthrough_market_value_mismatch_rejected(self):
        snap = make_snapshot()
        inputs = snap.portfolio_risk_inputs
        bad_inputs = PortfolioRiskInputs(
            holdings=(Holding("600000.SH", "STOCK", Decimal("900")),),
            etf_components=inputs.etf_components, security_metadata=inputs.security_metadata,
            liquidity=inputs.liquidity, correlations=inputs.correlations,
            as_of=inputs.as_of, limits=inputs.limits)
        altered = PortfolioSnapshot(snap.account_id, snap.source_id, snap.observed_at, "mismatch",
            snap.account_equity, snap.positions, "", snap.source_signature, bad_inputs)
        altered = PortfolioSnapshot(altered.account_id, altered.source_id, altered.observed_at,
            altered.nonce, altered.account_equity, altered.positions, snapshot_content_sha256(altered),
            altered.source_signature, bad_inputs)
        with self.assertRaisesRegex(ValueError, "持仓快照不一致"):
            self.create(snapshot=altered, reservation_idempotency_key="reserve-mismatch", client_order_id="client-mismatch")

    def test_sector_concentration_breach_blocks_order(self):
        snap = make_snapshot()
        inputs = snap.portfolio_risk_inputs
        bad_limits = UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("0.5"),
            max_theme_weight=Decimal("1"))
        bad_inputs = PortfolioRiskInputs(inputs.holdings, inputs.etf_components,
            inputs.security_metadata, inputs.liquidity, inputs.correlations, inputs.as_of, bad_limits)
        altered = PortfolioSnapshot(snap.account_id, snap.source_id, snap.observed_at, "sector-breach",
            snap.account_equity, snap.positions, "", snap.source_signature, bad_inputs)
        altered = PortfolioSnapshot(altered.account_id, altered.source_id, altered.observed_at,
            altered.nonce, altered.account_equity, altered.positions, snapshot_content_sha256(altered),
            altered.source_signature, bad_inputs)
        with self.assertRaisesRegex(ValueError, "行业"):
            self.create(snapshot=altered, reservation_idempotency_key="reserve-sector", client_order_id="client-sector")

    def test_portfolio_risk_evidence_is_bound_into_order_audit(self):
        order = self.create()
        with self.budget._session() as db:
            row = db.execute("SELECT portfolio_risk_sha256 FROM controlled_order_evidence WHERE order_id=?",
                             (order.order_id,)).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(len(row["portfolio_risk_sha256"]), 64)


    def test_buy_is_checked_against_projected_post_order_sector_weight(self):
        now = 1_800_000_000
        as_of = datetime.fromtimestamp(now, timezone.utc).date()
        positions = (
            RiskPosition("600000.SH", 100, Decimal("10"), Decimal("9"), 100),
            RiskPosition("000001.SZ", 100, Decimal("10"), Decimal("9"), 100),
        )
        inputs = PortfolioRiskInputs(
            holdings=(Holding("600000.SH", "STOCK", Decimal("1000")),
                     Holding("000001.SZ", "STOCK", Decimal("1000"))),
            etf_components={},
            security_metadata={
                "600000.SH": Component("600000.SH", Decimal("1"), "银行", ("金融",)),
                "000001.SZ": Component("000001.SZ", Decimal("1"), "科技", ("科技",)),
            },
            liquidity={
                code: LiquidityObservation(code, Decimal("1000000"), as_of, "test", 20)
                for code in ("600000.SH", "000001.SZ")
            },
            correlations=(CorrelationObservation("600000.SH", "000001.SZ", Decimal("0.2"), 60, as_of),),
            as_of=as_of,
            limits=UnifiedPortfolioRiskLimits(max_sector_weight=Decimal("0.6"),
                max_theme_weight=Decimal("1"), max_correlation_cluster_weight=Decimal("1")),
        )
        snap = PortfolioSnapshot("acct", "test-source", now, "projected-buy", "100000",
                                 positions, "", "test-valid-signature", inputs)
        snap = PortfolioSnapshot(snap.account_id, snap.source_id, snap.observed_at, snap.nonce,
            snap.account_equity, snap.positions, snapshot_content_sha256(snap), snap.source_signature, inputs)
        with self.assertRaisesRegex(ValueError, "订单后统一组合风险闸门.*行业"):
            self.create(snapshot=snap, reservation_idempotency_key="reserve-projected",
                client_order_id="client-projected")

    def test_full_exit_sell_can_leave_valid_zero_invested_exposure(self):
        order = self.create(side="SELL", quantity=100,
            reservation_idempotency_key="reserve-full-exit", client_order_id="client-full-exit")
        self.assertEqual(order.status, "CREATED")

    def test_snapshot_evidence_mutation_during_transaction_is_rejected(self):
        snap = make_snapshot()
        class MutatingVerifier:
            calls = 0
            def verify(self, snapshot):
                self.calls += 1
                if self.calls == 2:
                    snapshot.portfolio_risk_inputs.security_metadata["600000.SH"] = Component(
                        "600000.SH", Decimal("1"), "篡改行业", ("金融",))
                return True
        coordinator = RiskControlledOrderCoordinator(self.db, risk_service=self.service,
            snapshot_verifier=MutatingVerifier(), max_snapshot_age_seconds=30,
            clock=lambda: 1_800_000_000)
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        admission = PaperOrderAdmissionService(coordinator, token_secret=b"mutation-test-secret-32-bytes-long!!",
            clock=lambda: 1_800_000_000)
        with self.assertRaisesRegex(PermissionError, "事务期间发生变化"):
            admission.admit(account_id="acct", asset_type="STOCK", strategy_id="alpha",
                reservation_idempotency_key="reserve-mutation", client_order_id="client-mutation",
                instrument="600000.SH", side="BUY", quantity=100, price="10", stop_price="9",
                snapshot=snap)
        self.assertEqual(self.budget.get_state("acct", "ACCOUNT", "*").reserved, 0)


    def test_v133_evidence_table_gets_additive_v134_migration(self):
        legacy_db = Path(self.tmp.name) / "legacy-v133.sqlite3"
        db = sqlite3.connect(legacy_db)
        try:
            db.execute("CREATE TABLE controlled_order_evidence("
                "order_id TEXT PRIMARY KEY, snapshot_sha256 TEXT NOT NULL, "
                "revaluation_sha256 TEXT NOT NULL, source_id TEXT NOT NULL, "
                "observed_at REAL NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
            db.commit()
        finally:
            db.close()
        RiskControlledOrderCoordinator(legacy_db, risk_service=self.service,
            snapshot_verifier=TestSnapshotVerifier(), clock=lambda: 1_800_000_000)
        db = sqlite3.connect(legacy_db)
        try:
            columns = {row[1] for row in db.execute("PRAGMA table_info(controlled_order_evidence)")}
        finally:
            db.close()
        self.assertIn("portfolio_risk_sha256", columns)

    def test_unknown_order_blocks_new_risk_without_blocking_authoritative_fill_ingestion(self):
        order = self.create()
        self.coordinator.orders.mark_unknown(order.order_id, reason="broker response ambiguous")
        with self.assertRaisesRegex(PermissionError, "UNKNOWN订单"):
            self.create(snapshot=make_snapshot(nonce="n-unknown-followup"),
                        reservation_idempotency_key="reserve-after-unknown",
                        client_order_id="client-after-unknown")
        # The account-wide gate is implemented at order creation. It does not
        # set reconciliation_locks, which would also reject later authenticated
        # fill ingestion needed to resolve the UNKNOWN order.
        with self.coordinator._session() as ctx:
            exists = ctx.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reconciliation_locks'").fetchone()
            lock = (ctx.db.execute("SELECT locked FROM reconciliation_locks WHERE account_id=?", ("acct",)).fetchone()
                    if exists else None)
        self.assertTrue(lock is None or lock["locked"] == 0)

    def test_reconciliation_lock_is_always_present_and_blocks_new_order_creation(self):
        with self.coordinator._session() as ctx:
            table = ctx.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reconciliation_locks'"
            ).fetchone()
            self.assertIsNotNone(table)
            ctx.db.execute(
                "INSERT INTO reconciliation_locks(account_id,locked,reason) VALUES('acct',1,'audit mismatch')"
            )
        with self.assertRaisesRegex(PermissionError, "对账锁定状态"):
            self.create(snapshot=make_snapshot(nonce="reconciliation-locked-order"),
                        reservation_idempotency_key="reconciliation-locked-reserve",
                        client_order_id="reconciliation-locked-client")
        self.assertEqual(self.budget.get_state("acct", "ACCOUNT", "*").reserved, 0)
        with self.budget._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lifecycle_orders").fetchone()[0], 0)

    def test_risk_control_lock_blocks_new_order_creation(self):
        with self.coordinator._session() as ctx:
            ctx.db.execute("INSERT INTO risk_control_locks(account_id,locked,reason) VALUES('acct',1,'test risk breach')")
        with self.assertRaisesRegex(PermissionError, "组合风险控制锁定"):
            self.create(snapshot=make_snapshot(nonce="risk-locked-order"),
                        reservation_idempotency_key="risk-locked-reserve",
                        client_order_id="risk-locked-client")
        self.assertEqual(self.budget.get_state("acct", "ACCOUNT", "*").reserved, 0)

    def test_snapshot_expiring_while_waiting_for_transaction_rejected(self):
        calls = iter((1_800_000_000, 1_800_000_031))
        coordinator = RiskControlledOrderCoordinator(
            self.db, risk_service=self.service, snapshot_verifier=TestSnapshotVerifier(),
            max_snapshot_age_seconds=30, clock=lambda: next(calls))
        snap = make_snapshot(now=1_800_000_000)
        from qiyun.paper_order_admission import PaperOrderAdmissionService
        admission = PaperOrderAdmissionService(coordinator, token_secret=b"expiry-test-secret-32-bytes-long!!!",
            clock=lambda: 1_800_000_000)
        with self.assertRaisesRegex(ValueError, "事务提交前已过期"):
            admission.admit(account_id="acct", asset_type="STOCK", strategy_id="alpha",
                reservation_idempotency_key="reserve-expired", client_order_id="client-expired",
                instrument="600000.SH", side="BUY", quantity=100, price="10", stop_price="9",
                snapshot=snap)
        with self.budget._session() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lifecycle_orders").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
