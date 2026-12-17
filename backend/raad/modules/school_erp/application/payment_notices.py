"""Payment notices: a mobile-money confirmation message in, a recorded payment out (ADR-0068).

The rule is conservative on purpose. A notice is applied automatically only when exactly one active
parent in the organization owns the sender's number, the amount fits inside what that parent still
owes, the currency agrees, and the month is open. Everything else is held for a person: a wrong
automatic payment is worse than a slow one.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from raad.core.errors.exceptions import (
    AuthorizationError,
    ConflictError,
    DomainError,
    NotFoundError,
)
from raad.core.ids.generator import IdGenerator
from raad.core.tenancy.principal import Principal
from raad.core.time.clock import Clock
from raad.modules.school_erp.application.commands import RecordParentPaymentCommand
from raad.modules.school_erp.application.payment_text import parse_payment_text
from raad.modules.school_erp.application.ports import (
    ParentPhoneLookupPort,
    SchoolErpUnitOfWork,
)
from raad.modules.school_erp.domain.entities import PaymentNotice
from raad.modules.school_erp.domain.value_objects import OrganizationId
from raad.modules.transport_ops.application.ports import TransportOpsUnitOfWork

_ZERO = Decimal("0.00")


class _Finance(Protocol):
    async def list_parent_invoices(self, **kwargs): ...
    async def record_parent_payment(self, command, **kwargs): ...


@dataclass(frozen=True)
class PaymentNoticeDTO:
    id: str
    source: str
    raw_text: str
    amount: str | None
    currency: str | None
    sender_phone: str | None
    reference: str | None
    status: str
    reason: str | None
    parent_id: str | None
    payment_count: int
    received_at: datetime
    duplicate: bool = False


def _to_dto(notice: PaymentNotice, *, duplicate: bool = False) -> PaymentNoticeDTO:
    return PaymentNoticeDTO(
        id=notice.id,
        source=notice.source,
        raw_text=notice.raw_text,
        amount=f"{notice.amount:.2f}" if notice.amount is not None else None,
        currency=notice.currency,
        sender_phone=notice.sender_phone,
        reference=notice.reference,
        status=notice.status,
        reason=notice.reason,
        parent_id=notice.parent_id,
        payment_count=len(notice.payment_ids),
        received_at=notice.received_at,
        duplicate=duplicate,
    )


def _own_org(principal: Principal) -> str:
    if principal.org_id is None:
        raise AuthorizationError("Payment messages belong to one organization")
    return str(principal.org_id)


def _dedupe_key(reference: str | None, text: str) -> str:
    basis = f"ref:{reference.upper()}" if reference else "txt:" + " ".join(text.lower().split())
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


class PaymentNoticeApplicationService:
    def __init__(
        self,
        *,
        clock: Clock,
        id_generator: IdGenerator,
        finance: _Finance,
        parent_phones: ParentPhoneLookupPort,
    ) -> None:
        self._clock = clock
        self._ids = id_generator
        self._finance = finance
        self._parent_phones = parent_phones

    async def submit(
        self,
        *,
        text: str,
        source: str,
        actor: Principal,
        school_erp_uow: SchoolErpUnitOfWork,
        transport_ops_uow: TransportOpsUnitOfWork,
    ) -> PaymentNoticeDTO:
        org = _own_org(actor)
        parsed = parse_payment_text(text)
        key = _dedupe_key(parsed.reference, text)
        now = self._clock.now()

        # Every read happens before the first add() (autoflush orders INSERTs by class name).
        async with school_erp_uow:
            existing = await school_erp_uow.payment_notices.get_by_dedupe_key(org, key)
            if existing is not None:
                return _to_dto(existing, duplicate=True)
            notice = PaymentNotice.receive(
                id=self._ids.new_id(), organization_id=OrganizationId(org), source=source,
                raw_text=text, dedupe_key=key, amount=parsed.amount, currency=parsed.currency,
                sender_phone=parsed.sender_phone, reference=parsed.reference, received_at=now,
                clock=self._clock, actor_id=actor.user_id,
            )
            school_erp_uow.payment_notices.add(notice)
            await school_erp_uow.commit()
            notice_id = notice.id

        return await self._match(
            notice_id=notice_id, actor=actor,
            school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow,
        )

    async def list_notices(
        self, *, status: str | None, limit: int, actor: Principal, uow: SchoolErpUnitOfWork
    ) -> list[PaymentNoticeDTO]:
        _own_org(actor)
        async with uow:
            items = await uow.payment_notices.list_recent(status=status, limit=limit)
            return [_to_dto(n) for n in items]

    async def reject(
        self, *, notice_id: str, reason: str | None, actor: Principal, uow: SchoolErpUnitOfWork
    ) -> PaymentNoticeDTO:
        _own_org(actor)
        async with uow:
            notice = await uow.payment_notices.get(notice_id)
            if notice is None:
                raise NotFoundError("Payment message not found.")
            notice.reject(reason=reason, clock=self._clock, actor_id=actor.user_id)
            await uow.commit()
            return _to_dto(notice)

    async def assign_to_parent(
        self,
        *,
        notice_id: str,
        parent_id: str,
        actor: Principal,
        school_erp_uow: SchoolErpUnitOfWork,
        transport_ops_uow: TransportOpsUnitOfWork,
    ) -> PaymentNoticeDTO:
        """A person's decision: apply this notice to that parent's oldest unpaid invoices."""
        _own_org(actor)
        return await self._match(
            notice_id=notice_id, actor=actor, forced_parent_id=parent_id,
            school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow,
        )

    async def _match(
        self,
        *,
        notice_id: str,
        actor: Principal,
        school_erp_uow: SchoolErpUnitOfWork,
        transport_ops_uow: TransportOpsUnitOfWork,
        forced_parent_id: str | None = None,
    ) -> PaymentNoticeDTO:
        async with school_erp_uow:
            notice = await school_erp_uow.payment_notices.get(notice_id)
            if notice is None:
                raise NotFoundError("Payment message not found.")
            if notice.status != "needs_review":
                raise ConflictError("This payment message is already settled")
            amount, currency, phone = notice.amount, notice.currency, notice.sender_phone

        doubt: str | None = None
        parent_id = forced_parent_id
        plan: list[tuple[str, Decimal, str]] = []  # (invoice_id, amount, currency)

        if amount is None or amount <= _ZERO:
            doubt = "No single amount could be read from the message."
        elif parent_id is None:
            if phone is None:
                doubt = "No single sender number could be read from the message."
            else:
                owners = await self._parent_phones.find_active_parent_ids(
                    phone=phone, uow=transport_ops_uow
                )
                if len(owners) == 0:
                    doubt = "No parent has this phone number."
                elif len(owners) > 1:
                    doubt = "More than one parent has this phone number."
                else:
                    parent_id = owners[0]

        if doubt is None and parent_id is not None and amount is not None:
            page = await self._finance.list_parent_invoices(
                page=1, page_size=100, period=None, status=None, parent_id=parent_id,
                organization_id=_own_org(actor),
                school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow,
            )
            open_invoices = sorted(
                (i for i in page.data if i.status in ("unpaid", "partial")),
                key=lambda i: (i.period, i.id),
            )
            currencies = {i.currency for i in open_invoices}
            owed = sum((Decimal(i.balance_due) for i in open_invoices), _ZERO)
            if not open_invoices:
                doubt = "This parent has no unpaid invoice."
            elif len(currencies) > 1 or (currency is not None and currencies != {currency}):
                doubt = "The currency does not match the parent's invoices."
            elif amount > owed:
                doubt = f"The amount is more than the {owed:.2f} this parent owes."
            else:
                remaining = amount
                for inv in open_invoices:
                    if remaining <= _ZERO:
                        break
                    part = min(remaining, Decimal(inv.balance_due))
                    plan.append((inv.id, part, inv.currency))
                    remaining -= part

        paid_ids: list[str] = []
        if doubt is None and plan:
            received_on = self._clock.now().date()
            try:
                for invoice_id, part, cur in plan:
                    payment = await self._finance.record_parent_payment(
                        RecordParentPaymentCommand(
                            invoice_id=invoice_id, amount=f"{part:.2f}", currency=cur,
                            method="mobile_money", received_on=received_on,
                            reference=notice.reference or f"NOTICE-{notice_id}",
                            notes="Recognised from a payment message.",
                            allocations=None,
                            idempotency_key="notice:"
                            + hashlib.sha256(f"{notice_id}:{invoice_id}".encode()).hexdigest()[:56],
                            actor=actor,
                        ),
                        school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow,
                    )
                    paid_ids.append(payment.id)
            except (ConflictError, DomainError) as error:
                # A closed month or a lost race. Anything already recorded stays recorded and is
                # linked below, so nothing is paid twice and nothing is lost.
                doubt = f"Could not record the whole payment: {error}"
                if paid_ids:
                    doubt += " Part of it was already recorded; check the parent's invoices."

        async with school_erp_uow:
            notice = await school_erp_uow.payment_notices.get(notice_id)
            if notice is None:
                raise NotFoundError("Payment message not found.")
            if paid_ids and parent_id is not None and doubt is None:
                notice.apply(
                    parent_id=parent_id, payment_ids=paid_ids, clock=self._clock,
                    actor_id=actor.user_id,
                )
            else:
                notice.hold_for_review(doubt or "Needs a person to decide.")
                if paid_ids:
                    notice.parent_id = parent_id
                    notice.payment_ids = paid_ids
            await school_erp_uow.commit()
            return _to_dto(notice)
