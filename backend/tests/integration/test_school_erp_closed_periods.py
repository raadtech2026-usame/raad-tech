"""ADR-0065: closed months against real PostgreSQL (partial unique index, reopen history)."""

from __future__ import annotations

import unittest
import uuid

from sqlalchemy import text

from raad.core.audit.writer import AuditWriter
from raad.core.config.settings import get_settings
from raad.core.db.engine import build_engine, build_session_factory
from raad.core.events.outbox import OutboxWriter
from raad.core.ids.generator import UlidGenerator
from raad.core.tenancy.principal import Principal, Role
from raad.core.time.clock import SystemClock
from raad.modules.school_erp.application.services import SchoolErpApplicationService
from raad.modules.school_erp.infra.repositories import SqlAlchemySchoolErpUnitOfWork


def _db_available() -> bool:
    try:
        return bool(get_settings().db.url)
    except Exception:
        return False


@unittest.skipUnless(_db_available(), "RAAD_DB__URL not configured")
class ClosedPeriodRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.engine = build_engine(get_settings().db)
        self.sessions = build_session_factory(self.engine)
        self.org = f"ORGC{uuid.uuid4().hex.upper()}"[:26]
        self.actor = Principal(user_id="admin-1", role=Role.ORG_ADMIN, org_id=self.org)
        self.service = SchoolErpApplicationService(
            clock=SystemClock(), id_generator=UlidGenerator()
        )

    async def asyncTearDown(self) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM erp_closed_periods WHERE organization_id = :o"),
                {"o": self.org},
            )
        await self.engine.dispose()

    def _uow(self) -> SqlAlchemySchoolErpUnitOfWork:
        return SqlAlchemySchoolErpUnitOfWork(self.sessions, OutboxWriter(), AuditWriter())

    async def _close(self):
        return await self.service.close_period(
            organization_id=self.org, period="2026-01", actor=self.actor, uow=self._uow()
        )

    async def _listed(self):
        return await self.service.list_closed_periods(
            organization_id=self.org, actor=self.actor, uow=self._uow()
        )

    async def test_close_reopen_and_close_again(self) -> None:
        await self._close()
        self.assertEqual([str(i.period) for i in await self._listed()], ["2026-01"])

        await self.service.reopen_period(
            organization_id=self.org, period="2026-01", reason="late receipt",
            actor=self.actor, uow=self._uow(),
        )
        self.assertEqual(await self._listed(), [])

        await self._close()
        async with self.engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT reopened_reason FROM erp_closed_periods "
                        "WHERE organization_id = :o ORDER BY closed_at"
                    ),
                    {"o": self.org},
                )
            ).all()
        self.assertEqual([r[0] for r in rows], ["late receipt", None])
