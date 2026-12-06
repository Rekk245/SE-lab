"""Run the Lab 4 integration group with public services and a real SQLite file."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from shared_ledger.auth import AuthService
from shared_ledger.database import Database
from shared_ledger.domain import PermissionDenied, ValidationError
from shared_ledger.membership import MembershipService
from shared_ledger.posting import PostingService
from shared_ledger.query import QueryService
from shared_ledger.settlement import SettlementService
from shared_ledger.workflow import WorkflowService


class LedgerIntegrationLab4Test(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "ledger.sqlite3"
        self.database = Database(self.path)
        auth = AuthService(self.database)
        sessions = {}
        password = "lab4-fixture"
        for name in ("owner", "buyer", "peer"):
            auth.register(name, name, password)
            sessions[name] = auth.login(name, password)
        self.owner = sessions["owner"]
        self.buyer = sessions["buyer"]
        self.peer = sessions["peer"]
        members = MembershipService(self.database, self.owner)
        self.ledger = members.create_ledger("器材组")
        for session in (self.buyer, self.peer):
            invite = members.invite(self.ledger, session.member_code)
            MembershipService(self.database, session).accept(invite)
        self.query = QueryService(self.database, self.owner)
        self.apply = WorkflowService(self.database, self.buyer)
        self.review = WorkflowService(self.database, self.owner)
        self.category = self.query.categories(self.ledger, "OUT")[0]["id"]

    def submit(self, evidence="https://example.com/quote", **overrides):
        fields = dict(
            direction="OUT",
            title="器材",
            amount="10.00",
            category_id=self.category,
            occurred_on="2026-11-11",
            evidence=evidence,
            request_id="apply-1",
        )
        fields.update(overrides)
        return self.apply.submit(self.ledger, **fields)

    def test_split_post_settle_and_read_after_reopen(self):
        transaction = self.submit(
            mode="SPLIT", participants=[self.peer.user_id, self.buyer.user_id]
        )
        self.assertEqual(self.query.detail(transaction)["status"], "APPLICATION")
        self.assertEqual(self.query.summary(self.ledger)["expense"], 0)
        with self.assertRaises(PermissionDenied):
            self.apply.approve(transaction, 1)
        self.review.approve(transaction, 1)
        self.assertEqual(self.query.detail(transaction)["status"], "PURCHASE")
        self.apply.record_payment(transaction, 2, "10.00", self.buyer.user_id)
        self.apply.confirm_used(transaction, 3)
        self.assertEqual(self.query.detail(transaction)["status"], "USED")
        posting = PostingService(self.database, self.owner)
        entry = posting.complete(transaction, 4, "post-1")
        self.assertEqual(posting.complete(transaction, 4, "post-1"), entry)
        self.assertEqual(self.query.detail(transaction)["status"], "COMPLETED")
        self.assertEqual(
            [row["amount_cent"] for row in self.query.detail(transaction)["shares"]],
            [500, 500],
        )
        (debt,) = self.query.obligations(self.ledger)
        self.assertEqual(
            (debt["debtor_id"], debt["creditor_id"], debt["amount_cent"]),
            (self.peer.user_id, self.buyer.user_id, 500),
        )
        settle = SettlementService(self.database, self.owner)
        settlement_args = (debt["id"], debt["version"], "5.00", "2026-11-12", "收妥", "settle-1")
        settlement_id = settle.settle(*settlement_args)
        self.assertEqual(settle.settle(*settlement_args), settlement_id)
        reopened = QueryService(Database(self.path), self.owner)
        self.assertEqual(reopened.obligations(self.ledger), [])
        (closed,) = reopened.obligations(self.ledger, include_closed=True)
        self.assertEqual(closed["settled_cent"], 500)
        totals = reopened.summary(self.ledger, "2026-11")
        self.assertEqual((totals["income"], totals["expense"], totals["net"]), (0, 1000, -1000))
        self.assertEqual(len(reopened.audit_events(self.ledger, action="SETTLE")), 1)

    def test_malformed_quote_rolls_back_and_allows_retry(self):
        malformed = ("https://[", "https://:80", "https://example.com:abc")
        for index, evidence in enumerate(malformed):
            with self.subTest(evidence=evidence):
                with self.assertRaisesRegex(ValidationError, "报价"):
                    self.submit(evidence, request_id=f"quote-{index}")
        self.assertEqual(self.query.transactions(self.ledger), [])
        self.assertEqual(self.query.audit_events(self.ledger, action="SUBMIT"), [])
        transaction = self.submit("https://[::1]:443/quote", request_id="quote-0")
        before = self.query.detail(transaction)
        with self.assertRaisesRegex(ValidationError, "报价"):
            self.apply.edit(
                transaction, before["version"], title="改价", amount="15.00",
                category_id=self.category, occurred_on="2026-11-11",
                evidence="https://[", reason="重新报价",
            )
        self.assertEqual(self.query.detail(transaction), before)
        self.assertEqual(self.query.audit_events(self.ledger, action="EDIT"), [])

    def test_audit_rejects_reversed_dates_and_includes_equal_endpoints(self):
        with self.assertRaisesRegex(ValidationError, "开始日期"):
            self.query.audit_events(self.ledger, start="2026-11-12", end="2026-11-11")
        (event,) = self.query.audit_events(self.ledger, action="CREATE_LEDGER")
        day = event["created_at"][:10]
        self.assertEqual(
            self.query.audit_events(self.ledger, action="CREATE_LEDGER", start=day, end=day),
            [event],
        )
