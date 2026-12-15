"""Billing entities (Backend LLD §5.1/§5.2; Database Design §8.1-§8.5). Framework-free — no
SQLAlchemy/Pydantic/FastAPI, no I/O. Behavior methods mutate state, enforce invariants, and
buffer the resulting `DomainEvent`s, matching `transport_ops.domain.entities`'s exact shape
(`Clock` passed in, never called internally).

**Phase 15 scope: all five documented aggregates** (`Plan`, `Subscription`, `Invoice`,
`Payment`) — see `value_objects.py`'s module docstring for the full scope note
and the cross-module-reference/undocumented-enum reasoning shared by all five.

**No LLD aggregate contract skeleton exists for any of these five** (unlike `Trip`/
`DeviceAssignment`, which LLD §5.2 gives worked examples for) — every behavior method below is
built by structural analogy to the closest already-completed precedent in this codebase,
flagged per-method where the precedent is genuinely novel rather than a straightforward mirror.

**Real conflict between two approved documents, resolved and flagged, not silently picked:**
Phase-2 §20.2's payment-workflow sequence diagram narrates "Create Invoice (PENDING)" and, on
failure, "Mark Invoice FAILED" — but Database Design §8.3's `invoices.status` enum has no
`PENDING` or `FAILED` member (`draft,issued,paid,void` only), while §8.4's `payments.status`
enum has both (`pending,processing,paid,failed,expired,refunded`). Read together: the §20.2
narrative is describing the **Payment's** state at those two points, loosely attributed to
"Invoice" in prose. This file's `Invoice.issue()` starts at `ISSUED` (the nearest documented
status meaning "exists, payable" — not `DRAFT`, which implies not-yet-finalized/sent, inconsistent
with an invoice immediately charged against per the same sequence). `Invoice` never reaches a
"failed" status; `Payment.mark_failed()` is where a declined/timeout/cancelled charge is actually
recorded, leaving the invoice `ISSUED` (unpaid, awaiting a further attempt).

**"Retry (new attempt)" (Phase-2 §20.3: `Failed --> Pending: retry (new attempt)`) is modeled as
a brand-new `Payment` row, not a mutation of the failed one.** `payments.idempotency_key` is
globally unique (`ux_payments__idem`, §8.4) and API Contracts §12 documents idempotency as
"a repeat with the **same** key returns the original result" — a retry therefore necessarily
carries a **different** idempotency key, which is a new `Payment.initiate(...)` call (a new row
referencing the same invoice), not a status mutation on the existing one. No `Payment.retry()`
method exists here for that reason — inventing one would either violate the documented
idempotency semantics (reusing the same key) or silently invent a second, undocumented key
regeneration mechanism.

**`SubscriptionStatus.TRIAL` used as the "just opened, not yet paid" starting state — flagged,
not a trial-period business rule.** No document describes free-trial duration, trial-only
features, or trial auto-expiry — none of that is implemented or assumed. `TRIAL` is used purely
as the documented enum's own least-committal non-`ACTIVE` value, because Database Design §8.2
gives no "pending"/"unconfirmed" status a newly-created, not-yet-paid subscription could occupy
instead, and Database Design §8.3's `invoices.subscription_id` is a required (`NOT NULL`) FK —
meaning a `Subscription` row must exist *before* its first `Invoice` can be created at all
(Phase-2 §20.2's own sequence order), so "doesn't exist until paid" is not an available option.

**No "one active subscription per subscriber" invariant is documented** — unlike `Trip`
(one active per vehicle), `StudentAssignment` (one active per student), or `DeviceAssignment`
(one active per device/vehicle), Database Design §8.2 defines no generated-column/partial-unique
constraint for `subscriptions`. None is enforced here; inventing one would be a genuinely new
business rule no document states.

**`invoices.number`'s format is undocumented** (§8.3 gives only "`number UX`" — unique, no
format). `Invoice.issue()` sets it to the invoice's own id string — avoids inventing a
sequential/formatted numbering scheme (e.g. "INV-2026-0001") no document specifies, while still
satisfying the documented uniqueness constraint trivially (ids are already globally unique).
"""

from __future__ import annotations

from datetime import date, datetime

from raad.core.errors.exceptions import DomainError, RuleViolationError
from raad.core.events.base import DomainEvent
from raad.core.time.clock import Clock
from raad.modules.billing.domain import events as billing_events
from raad.modules.billing.domain.value_objects import (
    BillingCycle,
    BillingScope,
    InvoiceId,
    InvoiceStatus,
    Money,
    OrganizationId,
    PaymentId,
    PaymentStatus,
    PlanId,
    PlanStatus,
    SubscriptionId,
    SubscriptionStatus,
)

_PLAN_NAME_MAX_LENGTH = 160  # Database Design §8.1 gives no explicit length (compact
# notation) - mirrors transport_ops.Route.name's identical VARCHAR(160) precedent for an
# analogous short human-readable label with no documented length of its own.
_PROVIDER_MAX_LENGTH = 40  # Database Design §8.4: payments.provider VARCHAR(40)
_PROVIDER_REF_MAX_LENGTH = 120  # §8.4: payments.provider_ref VARCHAR(120)
_MSISDN_MASKED_MAX_LENGTH = 32  # §8.4: payments.msisdn_masked VARCHAR(32)
_FAILURE_REASON_MAX_LENGTH = 255  # ADR-0022: payments.failure_reason VARCHAR(255)
_IDEMPOTENCY_KEY_MAX_LENGTH = 64  # §8.4: payments.idempotency_key CHAR(64)


def _validate_plan_name(name: str) -> None:
    if not name:
        raise DomainError("Plan name must not be empty")
    if len(name) > _PLAN_NAME_MAX_LENGTH:
        raise DomainError(
            f"Plan name must be at most {_PLAN_NAME_MAX_LENGTH} characters: {len(name)}"
        )


def _validate_idempotency_key(idempotency_key: str) -> None:
    if not idempotency_key:
        raise DomainError("Payment idempotency_key must not be empty")
    if len(idempotency_key) > _IDEMPOTENCY_KEY_MAX_LENGTH:
        raise DomainError(
            f"Payment idempotency_key must be at most {_IDEMPOTENCY_KEY_MAX_LENGTH} "
            f"characters: {len(idempotency_key)}"
        )


class _AggregateRoot:
    """Shared "raise and buffer domain events" mechanics (LLD §8.1), duplicated per module
    deliberately — `.claude/rules/backend.md` #1 forbids one module reaching into another's
    internals, and no approved doc calls for a shared-kernel package (identical to every other
    module's own `_AggregateRoot` copy, e.g. `transport_ops.domain.entities._AggregateRoot`)."""

    def __init__(self) -> None:
        self._domain_events: list[DomainEvent] = []

    def _record(self, event: DomainEvent) -> None:
        self._domain_events.append(event)

    def pull_domain_events(self) -> list[DomainEvent]:
        events = self._domain_events
        self._domain_events = []
        return events


class Plan(_AggregateRoot):
    """`plans` (Database Design §8.1): a purchasable subscription plan. Not tenant-owned —
    unlike every `transport_ops` aggregate, §8.1 gives `plans` no `organization_id` column at
    all (plans are platform-level, offered to any organization/parent), so this aggregate
    carries none, the same "don't model a column no approved document defines" discipline every
    other aggregate in this codebase already follows for its own absent fields.
    """

    def __init__(
        self,
        *,
        id: PlanId,
        name: str,
        billing_scope: BillingScope,
        price: Money,
        billing_cycle: BillingCycle,
        vehicle_limit: int | None,
        device_limit: int | None,
        user_limit: int | None,
        status: PlanStatus,
        created_at: datetime,
        updated_at: datetime,
    ) -> None:
        super().__init__()
        _validate_plan_name(name)
        self.id = id
        self.name = name
        self.billing_scope = billing_scope
        self.price = price
        self.billing_cycle = billing_cycle
        #: ADR-0040 §4 — "included buses / devices / users". `vehicle_limit` predates this and
        #: already meant included buses; the two new siblings complete the set. All three stay
        #: `None`-able, which means "unlimited" — the shape `vehicle_limit` already established,
        #: and what an Enterprise tier needs.
        self.vehicle_limit = vehicle_limit
        self.device_limit = device_limit
        self.user_limit = user_limit
        self.status = status
        self.created_at = created_at
        self.updated_at = updated_at

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Plan) and self.id == other.id

    def __hash__(self) -> int:
        return hash(self.id)

    @classmethod
    def create(
        cls,
        *,
        id: PlanId,
        name: str,
        billing_scope: BillingScope,
        price: Money,
        billing_cycle: BillingCycle,
        vehicle_limit: int | None = None,
        device_limit: int | None = None,
        user_limit: int | None = None,
        clock: Clock,
        actor_id: str | None = None,
    ) -> "Plan":
        """No approved document names a creation event or a specific starting status for
        `Plan` — starts `ACTIVE`, the same "no pending/draft status documented, so start at the
        one non-terminal documented value" reasoning `Route.create`/`Driver.register` already
        establish for their own undocumented-richer-lifecycle situations."""
        now = clock.now()
        plan = cls(
            id=id,
            name=name,
            billing_scope=billing_scope,
            price=price,
            billing_cycle=billing_cycle,
            vehicle_limit=vehicle_limit,
            device_limit=device_limit,
            user_limit=user_limit,
            status=PlanStatus.ACTIVE,
            created_at=now,
            updated_at=now,
        )
        plan._record(
            billing_events.plan_created(
                plan_id=str(id),
                name=name,
                billing_scope=billing_scope.value,
                amount=price.amount,
                currency=price.currency,
                billing_cycle=billing_cycle.value,
                vehicle_limit=vehicle_limit,
                device_limit=device_limit,
                user_limit=user_limit,
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )
        return plan

    def update_details(
        self,
        *,
        name: str,
        price: Money,
        vehicle_limit: int | None,
        device_limit: int | None,
        user_limit: int | None,
        clock: Clock,
        actor_id: str | None = None,
    ) -> None:
        """ADR-0040 §4 — the plan catalogue gains a real management surface.

        **Repricing a plan never retro-changes an already-issued invoice.** `Invoice` captures
        its own amount at issue time, so a price change applies from the next billing period
        onward; the alternative — rewriting history on invoices a customer may already have
        paid — is not something a billing system may do silently.

        `billing_scope` and `billing_cycle` are deliberately *not* updatable: both are structural
        (the cycle drives every period date `Subscription.open`/`renew` computes), so changing
        one under a live subscription would silently move its renewal date. A different cycle is
        a different plan row — which is exactly the shape ADR-0040 §4 chose for monthly-vs-annual.
        """
        _validate_plan_name(name)
        self.name = name
        self.price = price
        self.vehicle_limit = vehicle_limit
        self.device_limit = device_limit
        self.user_limit = user_limit
        self.updated_at = clock.now()
        self._record(
            billing_events.plan_updated(
                plan_id=str(self.id),
                name=name,
                amount=price.amount,
                currency=price.currency,
                vehicle_limit=vehicle_limit,
                device_limit=device_limit,
                user_limit=user_limit,
                occurred_at=self.updated_at,
                actor_id=actor_id,
            )
        )

    def activate(self, *, clock: Clock, actor_id: str | None = None) -> None:
        if self.status == PlanStatus.ACTIVE:
            return
        self.status = PlanStatus.ACTIVE
        self.updated_at = clock.now()
        self._record(
            billing_events.plan_activated(
                plan_id=str(self.id), occurred_at=clock.now(), actor_id=actor_id
            )
        )

    def disable(self, *, clock: Clock, actor_id: str | None = None) -> None:
        if self.status == PlanStatus.INACTIVE:
            return
        self.status = PlanStatus.INACTIVE
        self.updated_at = clock.now()
        self._record(
            billing_events.plan_disabled(
                plan_id=str(self.id), occurred_at=clock.now(), actor_id=actor_id
            )
        )


class Subscription(_AggregateRoot):
    """`subscriptions` (Database Design §8.2): governs the `subscription_state` fact
    `core.policies.SubscriptionAccessPolicy` (CR-1) consumes — never reimplemented here, only
    produced. **ADR-0016 (RAAD business model realignment): organization-only** — the former
    polymorphic `subscriber_type`/`subscriber_id` (organization-or-parent) is removed;
    `organization_id` is this aggregate's sole owner, matching "RAAD bills Organizations only."
    """

    def __init__(
        self,
        *,
        id: SubscriptionId,
        organization_id: OrganizationId,
        plan_id: PlanId,
        status: SubscriptionStatus,
        current_period_start: datetime | None,
        current_period_end: datetime | None,
        auto_renew: bool,
        created_at: datetime,
        updated_at: datetime,
        past_due_since: datetime | None = None,
        grace_period_ends_at: datetime | None = None,
        suspended_at: datetime | None = None,
        cancelled_at: datetime | None = None,
        expired_at: datetime | None = None,
    ) -> None:
        super().__init__()
        self.id = id
        self.organization_id = organization_id
        self.plan_id = plan_id
        self.status = status
        self.current_period_start = current_period_start
        self.current_period_end = current_period_end
        self.auto_renew = auto_renew
        self.created_at = created_at
        self.updated_at = updated_at
        #: ADR-0039 lifecycle timestamps. All five default to `None` so every pre-existing
        #: construction site (mappers, fixtures, tests written before ADR-0039) stays valid
        #: unchanged — the same additive-widening posture ADR-0022 used for `PaymentProviderPort`.
        self.past_due_since = past_due_since
        self.grace_period_ends_at = grace_period_ends_at
        self.suspended_at = suspended_at
        self.cancelled_at = cancelled_at
        self.expired_at = expired_at

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Subscription) and self.id == other.id

    def __hash__(self) -> int:
        return hash(self.id)

    @classmethod
    def open(
        cls,
        *,
        id: SubscriptionId,
        organization_id: OrganizationId,
        plan_id: PlanId,
        auto_renew: bool = True,
        clock: Clock,
        actor_id: str | None = None,
    ) -> "Subscription":
        """Starts `TRIAL` — see module docstring for why (not a free-trial business rule, the
        documented enum's own least-committal non-`ACTIVE` starting value)."""
        now = clock.now()
        subscription = cls(
            id=id,
            organization_id=organization_id,
            plan_id=plan_id,
            status=SubscriptionStatus.TRIAL,
            current_period_start=None,
            current_period_end=None,
            auto_renew=auto_renew,
            created_at=now,
            updated_at=now,
        )
        subscription._record(
            billing_events.subscription_opened(
                subscription_id=str(id),
                organization_id=str(organization_id),
                plan_id=str(plan_id),
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )
        return subscription

    def renew(
        self,
        *,
        period_start: datetime,
        period_end: datetime,
        clock: Clock,
        actor_id: str | None = None,
    ) -> None:
        """`SubscriptionRenewed` (Backend LLD §5.4 verbatim) — called after a successful
        payment (Phase-2 §20.2: "Mark Invoice PAID, extend Subscription"). Transitions to
        `ACTIVE` and sets the new period regardless of the prior status — no document
        restricts renewal by prior state, the same "no invented restriction graph" precedent
        `Trip.change_driver` already establishes for its own undocumented restriction question.
        """
        self.status = SubscriptionStatus.ACTIVE
        self.current_period_start = period_start
        self.current_period_end = period_end
        # ADR-0039: renewal clears the delinquency clocks. Leaving `grace_period_ends_at` set
        # would make the very next lifecycle tick suspend an organization that had just paid.
        self.past_due_since = None
        self.grace_period_ends_at = None
        self.suspended_at = None
        self.updated_at = clock.now()
        self._record(
            billing_events.subscription_renewed(
                subscription_id=str(self.id),
                organization_id=str(self.organization_id),
                period_start=period_start.isoformat(),
                period_end=period_end.isoformat(),
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )

    def expire(self, *, clock: Clock, actor_id: str | None = None) -> None:
        """`SubscriptionExpired` (Backend LLD §5.4 verbatim) — one of the two documented CR-1
        re-evaluation events. Idempotent same-state no-op."""
        if self.status == SubscriptionStatus.EXPIRED:
            return
        self.status = SubscriptionStatus.EXPIRED
        self.expired_at = clock.now()  # ADR-0039
        self.updated_at = clock.now()
        self._record(
            billing_events.subscription_expired(
                subscription_id=str(self.id),
                organization_id=str(self.organization_id),
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )

    def suspend(self, *, clock: Clock, actor_id: str | None = None) -> None:
        """Suspends the subscription — the state that actually blocks the whole tenant
        (`core.policies.organization_access.OrganizationAccessPolicy`).

        **This docstring used to end "no caller wires it this phase."** ADR-0039 wires two: the
        `advance_subscription_lifecycle` scheduled job (grace exhausted) and the platform-admin
        suspend route. Idempotent same-state no-op."""
        if self.status == SubscriptionStatus.SUSPENDED:
            return
        self.status = SubscriptionStatus.SUSPENDED
        self.suspended_at = clock.now()  # ADR-0039
        self.updated_at = clock.now()
        self._record(
            billing_events.subscription_suspended(
                subscription_id=str(self.id),
                organization_id=str(self.organization_id),
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )

    def mark_past_due(
        self,
        *,
        grace_period_ends_at: datetime,
        clock: Clock,
        actor_id: str | None = None,
    ) -> None:
        """ADR-0039 §1/§5 — the billing period ended with an unpaid invoice. Starts the
        **automatic** grace window; access is still granted throughout it.

        Idempotent by design, and deliberately so on `grace_period_ends_at` too: a second call
        must **not** push the deadline further out, or a job that ticks every minute would
        renew the grace window forever and an organization would never actually suspend. The
        first call wins; later calls are no-ops."""
        if self.status == SubscriptionStatus.PAST_DUE:
            return
        self.status = SubscriptionStatus.PAST_DUE
        now = clock.now()
        self.past_due_since = now
        self.grace_period_ends_at = grace_period_ends_at
        self.updated_at = now
        self._record(
            billing_events.subscription_past_due(
                subscription_id=str(self.id),
                organization_id=str(self.organization_id),
                grace_period_ends_at=grace_period_ends_at.isoformat(),
                occurred_at=now,
                actor_id=actor_id,
            )
        )

    def extend_grace_period(
        self,
        *,
        grace_period_ends_at: datetime,
        clock: Clock,
        actor_id: str | None = None,
    ) -> None:
        """ADR-0039 §1 — a platform admin deliberately extends grace beyond the automatic
        window (requirement 39G). Moves to `GRACE_PERIOD`, which grants access exactly like
        `PAST_DUE` but records that a human chose it.

        Unlike `mark_past_due` this is **not** same-state idempotent: extending an already-
        extended grace period is a legitimate repeat action (a second reprieve), and each one
        is separately audited. A terminal subscription (`CANCELLED`/`EXPIRED`) cannot be
        extended — reactivate or renew it instead, so the caller can't quietly resurrect a
        closed account through a grace-period edit."""
        if self.status in (
            SubscriptionStatus.CANCELLED,
            SubscriptionStatus.EXPIRED,
        ):
            raise DomainError(
                f"Cannot extend the grace period of a {self.status.value} subscription"
            )
        now = clock.now()
        self.status = SubscriptionStatus.GRACE_PERIOD
        self.grace_period_ends_at = grace_period_ends_at
        if self.past_due_since is None:
            self.past_due_since = now
        self.suspended_at = None
        self.updated_at = now
        self._record(
            billing_events.subscription_grace_period_extended(
                subscription_id=str(self.id),
                organization_id=str(self.organization_id),
                grace_period_ends_at=grace_period_ends_at.isoformat(),
                occurred_at=now,
                actor_id=actor_id,
            )
        )

    def reactivate(self, *, clock: Clock, actor_id: str | None = None) -> None:
        """ADR-0039 §5 — returns a suspended/past-due/grace subscription to `ACTIVE` **without
        moving the billing period**, which is what distinguishes this from `renew`. Used by the
        platform-admin reactivate route (requirement 39G) and by the paid-invoice path when the
        period itself does not advance.

        Deliberately refuses `CANCELLED`/`EXPIRED`: those are terminal, and a closed account
        should come back through a real new subscription or an explicit renewal with a fresh
        period, never through a status flip that would leave `current_period_end` in the past
        and the next lifecycle tick immediately re-suspending it."""
        if self.status == SubscriptionStatus.ACTIVE:
            return
        if self.status in (
            SubscriptionStatus.CANCELLED,
            SubscriptionStatus.EXPIRED,
        ):
            raise DomainError(
                f"Cannot reactivate a {self.status.value} subscription - open a new "
                "subscription or renew with a fresh billing period instead"
            )
        now = clock.now()
        self.status = SubscriptionStatus.ACTIVE
        self.past_due_since = None
        self.grace_period_ends_at = None
        self.suspended_at = None
        self.updated_at = now
        self._record(
            billing_events.subscription_reactivated(
                subscription_id=str(self.id),
                organization_id=str(self.organization_id),
                occurred_at=now,
                actor_id=actor_id,
            )
        )

    def change_plan(
        self, *, new_plan_id: PlanId, clock: Clock, actor_id: str | None = None
    ) -> None:
        """Organization Management phase — moves this subscription onto a different `Plan`
        (which, per ADR-0040 §4's own design, is also how a billing-cycle change happens: cycle
        is immutable per-`Plan` row, so "change cycle" and "change plan" are the same operation).

        **Deliberately does not touch `current_period_start`/`current_period_end`.** The
        already-open period, and every already-issued `Invoice` under it, are historical facts
        that must not retroactively change (Part 26's own "current subscription ≠ historical
        invoice" rule) — this method only repoints which `Plan` governs the *next* invoice.
        `open_organization_subscription`/`advance_subscription_lifecycle` already re-read
        `uow.plans.get(subscription.plan_id)` fresh every time they issue an invoice, so the new
        plan's price/cycle takes effect automatically at the next natural billing point with no
        separate scheduling mechanism needed here.

        Refuses on terminal states, mirroring `reactivate()`'s identical guard: a cancelled/
        expired subscription should come back through a real new subscription, never a plan
        edit on a closed one."""
        if self.status in (
            SubscriptionStatus.CANCELLED,
            SubscriptionStatus.EXPIRED,
        ):
            raise DomainError(
                f"Cannot change the plan of a {self.status.value} subscription - open a new "
                "subscription instead"
            )
        old_plan_id = self.plan_id
        self.plan_id = new_plan_id
        self.updated_at = clock.now()
        self._record(
            billing_events.subscription_plan_changed(
                subscription_id=str(self.id),
                organization_id=str(self.organization_id),
                old_plan_id=str(old_plan_id),
                new_plan_id=str(new_plan_id),
                occurred_at=self.updated_at,
                actor_id=actor_id,
            )
        )

    def cancel(self, *, clock: Clock, actor_id: str | None = None) -> None:
        """Same posture as `suspend` — a documented status value with no documented trigger."""
        if self.status == SubscriptionStatus.CANCELLED:
            return
        self.status = SubscriptionStatus.CANCELLED
        self.cancelled_at = clock.now()  # ADR-0039
        self.updated_at = clock.now()
        self._record(
            billing_events.subscription_cancelled(
                subscription_id=str(self.id),
                organization_id=str(self.organization_id),
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )


class Invoice(_AggregateRoot):
    """`invoices` (Database Design §8.3). See module docstring for the resolved Phase-2
    §20.2-vs-Database-Design-§8.3 conflict (`ISSUED`, not `DRAFT`, at creation; no "failed"
    status) and the undocumented `number` format (set to the invoice's own id)."""

    def __init__(
        self,
        *,
        id: InvoiceId,
        organization_id: OrganizationId,
        subscription_id: SubscriptionId,
        number: str,
        amount: Money,
        period_start: date,
        period_end: date,
        status: InvoiceStatus,
        issued_at: datetime | None,
        due_at: datetime | None,
        paid_at: datetime | None,
        created_at: datetime,
        updated_at: datetime,
    ) -> None:
        super().__init__()
        self.id = id
        self.organization_id = organization_id
        self.subscription_id = subscription_id
        self.number = number
        self.amount = amount
        self.period_start = period_start
        self.period_end = period_end
        self.status = status
        self.issued_at = issued_at
        self.due_at = due_at
        self.paid_at = paid_at
        self.created_at = created_at
        self.updated_at = updated_at

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Invoice) and self.id == other.id

    def __hash__(self) -> int:
        return hash(self.id)

    @classmethod
    def issue(
        cls,
        *,
        id: InvoiceId,
        organization_id: OrganizationId,
        subscription_id: SubscriptionId,
        amount: Money,
        period_start: date,
        period_end: date,
        due_at: datetime | None,
        clock: Clock,
        actor_id: str | None = None,
    ) -> "Invoice":
        now = clock.now()
        invoice = cls(
            id=id,
            organization_id=organization_id,
            subscription_id=subscription_id,
            number=str(id),
            amount=amount,
            period_start=period_start,
            period_end=period_end,
            status=InvoiceStatus.ISSUED,
            issued_at=now,
            due_at=due_at,
            paid_at=None,
            created_at=now,
            updated_at=now,
        )
        invoice._record(
            billing_events.invoice_issued(
                invoice_id=str(id),
                organization_id=str(organization_id),
                subscription_id=str(subscription_id),
                amount=amount.amount,
                currency=amount.currency,
                occurred_at=now,
                actor_id=actor_id,
            )
        )
        # ADR-0063 §1: a free plan's invoice has nothing to collect. Left `ISSUED` it would read
        # as unpaid at period end and lock the organization out over 0.00.
        if amount.amount == 0:
            invoice.mark_paid(clock=clock, actor_id=actor_id)
        return invoice

    def mark_paid(self, *, clock: Clock, actor_id: str | None = None) -> None:
        """Called after a successful `Payment` (Phase-2 §20.2: "Mark Invoice PAID"). Idempotent
        same-state no-op."""
        if self.status == InvoiceStatus.PAID:
            return
        if self.status == InvoiceStatus.VOID:
            # Finance P0.1: a voided invoice was withdrawn; money arriving for it is a refund
            # case, never a reason to bring it back to life as paid.
            raise RuleViolationError(f"Invoice {self.number} is void and cannot be paid.")
        self.status = InvoiceStatus.PAID
        self.paid_at = clock.now()
        self.updated_at = self.paid_at
        self._record(
            billing_events.invoice_paid(
                invoice_id=str(self.id),
                organization_id=str(self.organization_id),
                occurred_at=self.paid_at,
                actor_id=actor_id,
            )
        )

    def void(self, *, clock: Clock, actor_id: str | None = None) -> None:
        """`VOID` is documented (§8.3) but no trigger is described — implemented for
        completeness, same posture as `Subscription.suspend`/`cancel`."""
        if self.status == InvoiceStatus.VOID:
            return
        if self.status == InvoiceStatus.PAID:
            # Finance P0.1: voiding would erase collected money from revenue; a paid invoice
            # needs a credit note or refund instead, neither of which exists yet.
            raise RuleViolationError(
                f"Invoice {self.number} is paid and cannot be voided."
            )
        self.status = InvoiceStatus.VOID
        self.updated_at = clock.now()
        self._record(
            billing_events.invoice_voided(
                invoice_id=str(self.id),
                organization_id=str(self.organization_id),
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )


class Payment(_AggregateRoot):
    """`payments` (Database Design §8.4). **No `+ standard audit cols` line in §8.3's table** —
    unlike `Plan`/`Subscription`/`Invoice`, this table lists exactly its own
    columns (including its own `created_at`/`confirmed_at` pair), the identical situation
    `student_parents`/`device_assignments` already establish elsewhere in this codebase for a
    table whose own timestamp columns already serve the audit purpose (`infra/models.py`'s own
    docstring explains the resulting `UlidPrimaryKeyMixin`-only ORM treatment).
    """

    def __init__(
        self,
        *,
        id: PaymentId,
        organization_id: OrganizationId,
        invoice_id: InvoiceId,
        provider: str,
        provider_ref: str | None,
        msisdn_masked: str | None,
        amount: Money,
        status: PaymentStatus,
        idempotency_key: str,
        created_at: datetime,
        confirmed_at: datetime | None,
        failure_reason: str | None = None,
    ) -> None:
        super().__init__()
        if not provider:
            raise DomainError("Payment provider must not be empty")
        if len(provider) > _PROVIDER_MAX_LENGTH:
            raise DomainError(
                f"Payment provider must be at most {_PROVIDER_MAX_LENGTH} characters: "
                f"{len(provider)}"
            )
        if provider_ref is not None and len(provider_ref) > _PROVIDER_REF_MAX_LENGTH:
            raise DomainError(
                f"Payment provider_ref must be at most {_PROVIDER_REF_MAX_LENGTH} "
                f"characters: {len(provider_ref)}"
            )
        if msisdn_masked is not None and len(msisdn_masked) > _MSISDN_MASKED_MAX_LENGTH:
            raise DomainError(
                f"Payment msisdn_masked must be at most {_MSISDN_MASKED_MAX_LENGTH} "
                f"characters: {len(msisdn_masked)}"
            )
        if failure_reason is not None and len(failure_reason) > _FAILURE_REASON_MAX_LENGTH:
            raise DomainError(
                f"Payment failure_reason must be at most {_FAILURE_REASON_MAX_LENGTH} "
                f"characters: {len(failure_reason)}"
            )
        _validate_idempotency_key(idempotency_key)
        self.id = id
        self.organization_id = organization_id
        self.invoice_id = invoice_id
        self.provider = provider
        self.provider_ref = provider_ref
        self.msisdn_masked = msisdn_masked
        self.amount = amount
        self.status = status
        self.idempotency_key = idempotency_key
        self.created_at = created_at
        self.confirmed_at = confirmed_at
        self.failure_reason = failure_reason

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Payment) and self.id == other.id

    def __hash__(self) -> int:
        return hash(self.id)

    @classmethod
    def initiate(
        cls,
        *,
        id: PaymentId,
        organization_id: OrganizationId,
        invoice_id: InvoiceId,
        provider: str,
        msisdn_masked: str | None,
        amount: Money,
        idempotency_key: str,
        clock: Clock,
        actor_id: str | None = None,
    ) -> "Payment":
        """Starts `PENDING` (Phase-2 §20.3: `[*] --> Pending`). `PaymentInitiated` has no
        approved document naming it — this phase's own choice, flagged, matching the
        established "flagged, not silently assumed" convention every prior phase's own unnamed
        creation events already carry."""
        payment = cls(
            id=id,
            organization_id=organization_id,
            invoice_id=invoice_id,
            provider=provider,
            provider_ref=None,
            msisdn_masked=msisdn_masked,
            amount=amount,
            status=PaymentStatus.PENDING,
            idempotency_key=idempotency_key,
            created_at=clock.now(),
            confirmed_at=None,
        )
        payment._record(
            billing_events.payment_initiated(
                payment_id=str(id),
                organization_id=str(organization_id),
                invoice_id=str(invoice_id),
                provider=provider,
                amount=amount.amount,
                currency=amount.currency,
                occurred_at=payment.created_at,
                actor_id=actor_id,
            )
        )
        return payment

    def mark_processing(self, *, clock: Clock, actor_id: str | None = None) -> None:
        """Phase-2 §20.3: `Pending --> Processing: charge sent to provider`. Illegal-transition
        checking is not implemented (unlike `Trip`'s `RuleViolationError` machine) — no
        document describes Payment transitions as a *guarded* state machine the way Phase-2
        §6.2 explicitly draws one for `Trip`; this mirrors every other undocumented-transition-
        graph aggregate's "freely settable" precedent instead."""
        if self.status == PaymentStatus.PROCESSING:
            return
        self.status = PaymentStatus.PROCESSING
        self._record(
            billing_events.payment_processing(
                payment_id=str(self.id),
                organization_id=str(self.organization_id),
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )

    def mark_paid(
        self,
        *,
        provider_ref: str,
        clock: Clock,
        actor_id: str | None = None,
    ) -> None:
        """`PaymentConfirmed` — API Contracts §13.2 names the wire event `payment.confirmed`
        (dot-notation; this file uses this codebase's own enforced PascalCase convention,
        `.claude/rules/naming.md`, the same translation every prior phase's event catalogue
        entries already apply).

        **ADR-0022: same-state idempotent, mirroring `mark_processing`/`mark_expired`'s existing
        pattern** — every real payment provider retries a webhook delivery until it receives a
        `200`, so a duplicate "paid" callback for an already-`PAID` payment is normal, expected
        traffic, not an error. Without this guard, a replay would re-raise `PaymentConfirmed` and
        the caller (`handle_payment_callback`) would re-advance the subscription's billing period
        a second time — a real bug this ADR closes at its root, not just at the call site."""
        if self.status == PaymentStatus.PAID:
            return
        if len(provider_ref) > _PROVIDER_REF_MAX_LENGTH:
            raise DomainError(
                f"Payment provider_ref must be at most {_PROVIDER_REF_MAX_LENGTH} "
                f"characters: {len(provider_ref)}"
            )
        self.status = PaymentStatus.PAID
        self.provider_ref = provider_ref
        self.confirmed_at = clock.now()
        self._record(
            billing_events.payment_confirmed(
                payment_id=str(self.id),
                organization_id=str(self.organization_id),
                invoice_id=str(self.invoice_id),
                provider_ref=provider_ref,
                occurred_at=self.confirmed_at,
                actor_id=actor_id,
            )
        )

    def flag_for_review(
        self, *, reason: str, clock: Clock, actor_id: str | None = None
    ) -> None:
        """Records that this (paid) payment could not be applied to its invoice — see
        `billing_events.payment_requires_review`. Changes no state; the audit entry is the point."""
        self._record(
            billing_events.payment_requires_review(
                payment_id=str(self.id),
                organization_id=str(self.organization_id),
                invoice_id=str(self.invoice_id),
                reason=reason,
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )

    def mark_failed(
        self, *, clock: Clock, actor_id: str | None = None, reason: str | None = None
    ) -> None:
        """`PaymentFailed` (API Contracts §13.2's `payment.failed`, PascalCase). Phase-2 §20.5
        (D4): a failed payment "never disables live GPS during active trips or safety
        notifications" — this aggregate has no reachable path to tracking/notifications at all,
        so that invariant is upheld by omission (this method touches only `Payment`'s own
        status), not by any check here.

        **ADR-0022: same-state idempotent** (mirrors `mark_paid` above, same replay-safety
        reasoning) **and now records why** — `reason` (e.g. a card decline message from
        `PaymentChargeResult.failure_reason`/`WebhookEvent.failure_reason`) persists to the new
        `failure_reason` column instead of being discarded, closing a real gap: "why did this
        payment fail" previously had no answer anywhere on the aggregate."""
        if self.status == PaymentStatus.FAILED:
            return
        if reason is not None and len(reason) > _FAILURE_REASON_MAX_LENGTH:
            raise DomainError(
                f"Payment failure_reason must be at most {_FAILURE_REASON_MAX_LENGTH} "
                f"characters: {len(reason)}"
            )
        self.status = PaymentStatus.FAILED
        self.failure_reason = reason
        self._record(
            billing_events.payment_failed(
                payment_id=str(self.id),
                organization_id=str(self.organization_id),
                invoice_id=str(self.invoice_id),
                occurred_at=clock.now(),
                actor_id=actor_id,
                failure_reason=reason,
            )
        )

    def mark_expired(self, *, clock: Clock, actor_id: str | None = None) -> None:
        """Phase-2 §20.3: `Pending --> Expired: no action within window`. The "window" itself
        is Scheduler/reconciliation-job behavior with no documented cadence (LLD §11.2 names
        the job, not its timing) — out of this phase's scope per the task's own "Scheduler
        behavior that lacks documented execution details" exclusion; this method exists for the
        documented state transition, but nothing calls it automatically this phase."""
        if self.status == PaymentStatus.EXPIRED:
            return
        self.status = PaymentStatus.EXPIRED
        self._record(
            billing_events.payment_expired(
                payment_id=str(self.id),
                organization_id=str(self.organization_id),
                occurred_at=clock.now(),
                actor_id=actor_id,
            )
        )
