"""ADR-0068 against real PostgreSQL: the duplicate guard, tenant scope and persisted state."""

from __future__ import annotations

import unittest
import uuid
from datetime import datetime

from sqlalchemy import text

from raad.core.audit.writer import AuditWriter
from raad.core.config.settings import get_settings
from raad.core.db.engine import build_engine, build_session_factory
from raad.core.events.outbox import OutboxWriter
from raad.core.ids.generator import UlidGenerator
from raad.core.tenancy.principal import Principal, Role
from raad.core.time.clock import SystemClock
from raad.modules.school_erp.application.payment_notices import PaymentNoticeApplicationService
from raad.modules.school_erp.infra.repositories import SqlAlchemySchoolErpUnitOfWork


def _db_available() -> bool:
    try:
        return bool(get_settings().db.url)
    except Exception:
        return False


class _NoFinance:
    async def list_parent_invoices(self, **kw):
        raise AssertionError("no parent should be looked up")


class _NoParents:
    async def find_active_parent_ids(self, *, phone, uow):
        return []


@unittest.skipUnless(_db_available(), "RAAD_DB__URL not configured")
class PaymentNoticePersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = build_engine(get_settings().db)
        self.sessions = build_session_factory(self.engine)
        self.org = f"ORGN{uuid.uuid4().hex.upper()}"[:26]
        self.other = f"ORGM{uuid.uuid4().hex.upper()}"[:26]
        self.service = PaymentNoticeApplicationService(
            clock=SystemClock(), id_generator=UlidGenerator(),
            finance=_NoFinance(), parent_phones=_NoParents(),
        )

    async def asyncTearDown(self) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM erp_payment_notices WHERE organization_id IN (:a, :b)"),
                {"a": self.org, "b": self.other},
            )
        await self.engine.dispose()

    def _uow(self, org: str) -> SqlAlchemySchoolErpUnitOfWork:
        return SqlAlchemySchoolErpUnitOfWork(self.sessions, OutboxWriter(), AuditWriter())

    async def _submit(self, org: str, body: str):
        actor = Principal(user_id="admin-1", role=Role.ORG_ADMIN, org_id=org)
        return await self.service.submit(
            text=body, source="share", actor=actor,
            school_erp_uow=self._uow(org), transport_ops_uow=object(),
        )

    async def test_unreadable_message_is_stored_for_review_and_not_stored_twice(self) -> None:
        first = await self._submit(self.org, "You received $30 from 0612345678 Ref: ABCD1234")
        self.assertEqual(first.status, "needs_review")
        self.assertEqual(first.amount, "30.00")
        self.assertEqual(first.sender_phone, "+252612345678")
        again = await self._submit(self.org, "You received $30 from 0612345678 Ref: ABCD1234")
        self.assertTrue(again.duplicate)
        self.assertEqual(again.id, first.id)
        async with self.engine.connect() as conn:
            count = (
                await conn.execute(
                    text("SELECT count(*) FROM erp_payment_notices WHERE organization_id = :o"),
                    {"o": self.org},
                )
            ).scalar_one()
        self.assertEqual(count, 1)

    async def test_the_same_message_in_another_school_is_its_own_record(self) -> None:
        a = await self._submit(self.org, "Received $5 from 0611111111 Ref: SAME0001")
        b = await self._submit(self.other, "Received $5 from 0611111111 Ref: SAME0001")
        self.assertNotEqual(a.id, b.id)
        self.assertFalse(b.duplicate)
