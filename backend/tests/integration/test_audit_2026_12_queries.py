"""ADR-0063 - the two new queries, run against real PostgreSQL."""

from __future__ import annotations

import os
import unittest
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from raad.modules.billing.domain.value_objects import SubscriptionId
from raad.modules.billing.infra.repositories import SqlAlchemyInvoiceRepository
from raad.modules.transport_ops.infra.repositories import SqlAlchemyTripRepository

_URL = os.environ.get("RAAD_DB__URL", "")


@unittest.skipUnless(_URL, "RAAD_DB__URL not set")
class AuditFixQueryTests(unittest.IsolatedAsyncioTestCase):
    async def test_both_queries_execute(self) -> None:
        engine = create_async_engine(_URL)
        try:
            async with AsyncSession(engine) as session:
                unpaid = await SqlAlchemyInvoiceRepository(session).has_unpaid_for_subscription(
                    SubscriptionId("01ARZ3NDEKTSV4RRFFQ69G5FAV")
                )
                trips = await SqlAlchemyTripRepository(session).list_open_started_before(
                    datetime(2000, 1, 1)
                )
        finally:
            await engine.dispose()
        self.assertFalse(unpaid)
        self.assertEqual(trips, [])


if __name__ == "__main__":
    unittest.main()
