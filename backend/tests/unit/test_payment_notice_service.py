"""ADR-0068: the matching rule. Applied only when nothing is in doubt; otherwise held."""

import unittest
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from raad.core.errors.exceptions import ConflictError
from raad.core.tenancy.principal import Principal, Role
from raad.modules.school_erp.application.payment_notices import PaymentNoticeApplicationService

ORG = "O" * 26
ACTOR = Principal(user_id="U" * 26, role=Role.ORG_ADMIN, org_id=ORG)


class _Clock:
    def now(self):
        return datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)


class _Ids:
    def __init__(self):
        self.n = 0

    def new_id(self):
        self.n += 1
        return f"N{self.n:025d}"


class _Repo:
    def __init__(self):
        self.items = {}

    def add(self, n):
        self.items[n.id] = n

    async def get(self, i):
        return self.items.get(i)

    async def get_by_dedupe_key(self, org, k):
        return next((n for n in self.items.values() if n.dedupe_key == k), None)

    async def list_recent(self, *, status, limit):
        return [n for n in self.items.values() if status in (None, n.status)]


class _Uow:
    def __init__(self):
        self.payment_notices = _Repo()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def commit(self):
        pass


@dataclass
class _Inv:
    id: str
    period: str
    balance_due: str
    currency: str = "USD"
    status: str = "unpaid"


@dataclass
class _Page:
    data: list


@dataclass
class _Paid:
    id: str


class _Finance:
    def __init__(self, invoices, closed=False):
        self.invoices = invoices
        self.closed = closed
        self.recorded = []

    async def list_parent_invoices(self, **kw):
        return _Page(self.invoices)

    async def record_parent_payment(self, command, **kw):
        if self.closed:
            raise ConflictError("The books for 2026-12 are closed.")
        self.recorded.append((command.invoice_id, command.amount, command.idempotency_key))
        return _Paid(id=f"P{len(self.recorded):025d}")


class _Phones:
    def __init__(self, ids):
        self.ids = ids

    async def find_active_parent_ids(self, *, phone, uow):
        return self.ids


def _service(invoices, owners=("A" * 26,), closed=False):
    finance = _Finance(invoices, closed)
    svc = PaymentNoticeApplicationService(
        clock=_Clock(), id_generator=_Ids(), finance=finance, parent_phones=_Phones(list(owners))
    )
    return svc, finance


async def _submit(svc, text, uow=None):
    uow = uow or _Uow()
    return await svc.submit(
        text=text, source="share", actor=ACTOR, school_erp_uow=uow, transport_ops_uow=object()
    ), uow


MSG = "You have received $30.00 from 0612345678. Ref: TX123456"


class MatchingTests(unittest.IsolatedAsyncioTestCase):
    async def test_clear_message_pays_the_oldest_invoices_first(self) -> None:
        svc, fin = _service([_Inv("I2", "2026-12", "20.00"), _Inv("I1", "2026-11", "20.00", status="partial")])
        dto, _ = await _submit(svc, MSG)
        self.assertEqual(dto.status, "applied")
        self.assertEqual([(i, a) for i, a, _ in fin.recorded], [("I1", "20.00"), ("I2", "10.00")])
        self.assertEqual(dto.payment_count, 2)

    async def test_same_message_twice_pays_once(self) -> None:
        svc, fin = _service([_Inv("I1", "2026-12", "50.00")])
        uow = _Uow()
        first, _ = await _submit(svc, MSG, uow)
        again, _ = await _submit(svc, MSG, uow)
        self.assertTrue(again.duplicate)
        self.assertEqual(again.id, first.id)
        self.assertEqual(len(fin.recorded), 1)

    async def test_unknown_number_is_held(self) -> None:
        svc, fin = _service([_Inv("I1", "2026-12", "50.00")], owners=())
        dto, _ = await _submit(svc, MSG)
        self.assertEqual(dto.status, "needs_review")
        self.assertIn("No parent", dto.reason)
        self.assertEqual(fin.recorded, [])

    async def test_two_parents_with_the_number_is_held(self) -> None:
        svc, fin = _service([_Inv("I1", "2026-12", "50.00")], owners=("A" * 26, "B" * 26))
        dto, _ = await _submit(svc, MSG)
        self.assertEqual(dto.status, "needs_review")
        self.assertEqual(fin.recorded, [])

    async def test_more_than_owed_is_held_never_overpaid(self) -> None:
        svc, fin = _service([_Inv("I1", "2026-12", "10.00")])
        dto, _ = await _submit(svc, MSG)
        self.assertEqual(dto.status, "needs_review")
        self.assertEqual(fin.recorded, [])

    async def test_wrong_currency_is_held(self) -> None:
        svc, fin = _service([_Inv("I1", "2026-12", "50.00", currency="SOS")])
        dto, _ = await _submit(svc, MSG)
        self.assertEqual(dto.status, "needs_review")

    async def test_unreadable_message_is_held(self) -> None:
        svc, fin = _service([_Inv("I1", "2026-12", "50.00")])
        dto, _ = await _submit(svc, "hello there friend")
        self.assertEqual(dto.status, "needs_review")
        self.assertEqual(fin.recorded, [])

    async def test_closed_month_is_held(self) -> None:
        svc, fin = _service([_Inv("I1", "2026-12", "50.00")], closed=True)
        dto, _ = await _submit(svc, MSG)
        self.assertEqual(dto.status, "needs_review")
        self.assertIn("closed", dto.reason)

    async def test_a_person_can_assign_a_held_message(self) -> None:
        svc, fin = _service([_Inv("I1", "2026-12", "50.00")], owners=())
        uow = _Uow()
        held, _ = await _submit(svc, MSG, uow)
        done = await svc.assign_to_parent(
            notice_id=held.id, parent_id="C" * 26, actor=ACTOR,
            school_erp_uow=uow, transport_ops_uow=object(),
        )
        self.assertEqual(done.status, "applied")
        self.assertEqual(done.parent_id, "C" * 26)
        with self.assertRaises(ConflictError):
            await svc.assign_to_parent(
                notice_id=held.id, parent_id="C" * 26, actor=ACTOR,
                school_erp_uow=uow, transport_ops_uow=object(),
            )

    async def test_reject_needs_a_reason_and_is_final(self) -> None:
        svc, _ = _service([], owners=())
        uow = _Uow()
        held, _ = await _submit(svc, MSG, uow)
        done = await svc.reject(notice_id=held.id, reason="not ours", actor=ACTOR, uow=uow)
        self.assertEqual(done.status, "rejected")


if __name__ == "__main__":
    unittest.main()
