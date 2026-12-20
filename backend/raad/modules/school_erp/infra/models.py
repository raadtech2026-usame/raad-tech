"""School ERP ORM models (ADR-0038 §2, ADR-0040 §2). SQLAlchemy is confined to this infra layer —
the domain and application layers never import it (`.claude/rules/backend.md` #2). PostgreSQL
types only (ADR-0002).

**Every table is tenant-owned and carries `organization_id`** (`.claude/rules/database.md` #2), a
plain indexed column and never a database FK — cross-context reference
(`.claude/rules/database.md` #3). That column is also what makes ADR-0021's central
`_apply_scope` work automatically on every read in this module.

**In-context FKs are real; cross-module ids are not.** `erp_student_invoices.fee_plan_id`,
`erp_student_payments.invoice_id` and `erp_financial_categories.parent_category_id` are genuine
`ForeignKey`s (all same-module). `student_id`, `route_id`, `vehicle_id` and `driver_id` are plain
indexed columns — they point at `transport_ops` and `fleet_device` aggregates.

**Money is `NUMERIC(12,2)`, never float** (ADR-0038 §3). The mappers convert to/from `Decimal`;
nothing in this module ever sees a binary float amount.

**Table names are prefixed `erp_`.** `invoices`/`payments` already exist in `billing` for the
RAAD->Organization flow, and ADR-0038 §2 requires the two to stay separate — an unprefixed
`student_invoices` would still read as "the invoices table's sibling" to someone scanning the
schema. The prefix makes the boundary visible in `\\dt` output.
"""

from __future__ import annotations

from datetime import date, datetime, datetime
from decimal import Decimal

from sqlalchemy import (
    CHAR,
    DATE,
    DECIMAL,
    VARCHAR,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy import Enum as SqlEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from raad.core.db.base import Base
from raad.core.db.mixins import AuditedTableMixin

_CATEGORY_KIND_VALUES = ("income", "expense")
_CATEGORY_STATUS_VALUES = ("active", "inactive")
_FEE_PLAN_STATUS_VALUES = ("active", "inactive")
_STUDENT_INVOICE_STATUS_VALUES = (
    "draft",
    "issued",
    "partially_paid",
    "paid",
    "overdue",
    "cancelled",
)
_STUDENT_PAYMENT_METHOD_VALUES = (
    "cash",
    "bank_transfer",
    "mobile_money",
    "cheque",
    "card",
    "other",
)
_PARENT_BILLING_PROFILE_STATUS_VALUES = ("active", "inactive")
_PARENT_INVOICE_STATUS_VALUES = ("unpaid", "partial", "paid", "cancelled")
#: ADR-0047 §6. Its own PostgreSQL type, not a reuse of another enum.
_INCOME_TYPE_VALUES = ("daily_vehicle", "other")
#: Same values as `_STUDENT_PAYMENT_METHOD_VALUES`, but its own type: the two payment tables
#: belong to different workflows and must be free to diverge.
_PARENT_PAYMENT_METHOD_VALUES = _STUDENT_PAYMENT_METHOD_VALUES


class FinancialCategoryModel(AuditedTableMixin, Base):
    __tablename__ = "erp_financial_categories"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    name: Mapped[str] = mapped_column(VARCHAR(160), nullable=False)
    kind: Mapped[str] = mapped_column(
        SqlEnum(*_CATEGORY_KIND_VALUES, name="erp_category_kind"), nullable=False
    )
    parent_category_id: Mapped[str | None] = mapped_column(
        CHAR(26), ForeignKey("erp_financial_categories.id"), nullable=True
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        SqlEnum(*_CATEGORY_STATUS_VALUES, name="erp_category_status"), nullable=False
    )

    __table_args__ = (
        # A school cannot have two active categories with the same name on the same side of the
        # ledger — that is what makes a category picker unambiguous. Scoped by `kind` so
        # "Transport" can legitimately exist as both an income and an expense heading.
        UniqueConstraint(
            "organization_id",
            "kind",
            "name",
            name="ux_erp_financial_categories__org_kind_name",
        ),
        Index("ix_erp_financial_categories__org_kind", "organization_id", "kind"),
    )


class FeePlanModel(AuditedTableMixin, Base):
    __tablename__ = "erp_fee_plans"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    name: Mapped[str] = mapped_column(VARCHAR(160), nullable=False)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    default_discount_amount: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2), nullable=False, default=Decimal("0.00")
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        SqlEnum(*_FEE_PLAN_STATUS_VALUES, name="erp_fee_plan_status"), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="ux_erp_fee_plans__org_name"),
        Index("ix_erp_fee_plans__org_status", "organization_id", "status"),
    )


class StudentInvoiceModel(AuditedTableMixin, Base):
    """One period's transport charge to one student.

    The `student_id + period` unique constraint is the real enforcement behind
    `StudentInvoiceRepository.exists_for_student_period` — the application check catches the
    ordinary case with a clean error, and this index catches the concurrent one. Both are needed:
    a check alone loses a race, an index alone produces an opaque integrity error.
    """

    __tablename__ = "erp_student_invoices"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    student_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    fee_plan_id: Mapped[str | None] = mapped_column(
        CHAR(26), ForeignKey("erp_fee_plans.id"), nullable=True, index=True
    )
    period: Mapped[str] = mapped_column(CHAR(7), nullable=False)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2), nullable=False, default=Decimal("0.00")
    )
    amount_paid: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2), nullable=False, default=Decimal("0.00")
    )
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    due_date: Mapped[date] = mapped_column(DATE, nullable=False)
    status: Mapped[str] = mapped_column(
        SqlEnum(*_STUDENT_INVOICE_STATUS_VALUES, name="erp_student_invoice_status"),
        nullable=False,
    )
    # Transportation context captured at issue time (ADR-0040 §3) — cross-module references,
    # never FK-constrained, and never resolved live: a bill is a historical record.
    route_id: Mapped[str | None] = mapped_column(CHAR(26), nullable=True)
    vehicle_id: Mapped[str | None] = mapped_column(CHAR(26), nullable=True, index=True)
    driver_id: Mapped[str | None] = mapped_column(CHAR(26), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "student_id", "period", name="ux_erp_student_invoices__student_period"
        ),
        # Backs the Vehicle Financial Overview's grouped query and the per-bus report.
        Index(
            "ix_erp_student_invoices__org_vehicle_period",
            "organization_id",
            "vehicle_id",
            "period",
        ),
        # Backs "who has not paid" and the overdue sweep.
        Index(
            "ix_erp_student_invoices__org_status_due",
            "organization_id",
            "status",
            "due_date",
        ),
    )


class StudentPaymentModel(AuditedTableMixin, Base):
    __tablename__ = "erp_student_payments"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    invoice_id: Mapped[str] = mapped_column(
        CHAR(26), ForeignKey("erp_student_invoices.id"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    method: Mapped[str] = mapped_column(
        SqlEnum(*_STUDENT_PAYMENT_METHOD_VALUES, name="erp_student_payment_method"),
        nullable=False,
    )
    reference: Mapped[str | None] = mapped_column(VARCHAR(120), nullable=True)
    received_on: Mapped[date] = mapped_column(DATE, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_voided: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    voided_reason: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)

    __table_args__ = (
        Index(
            "ix_erp_student_payments__org_received",
            "organization_id",
            "received_on",
        ),
    )


class IncomeModel(AuditedTableMixin, Base):
    __tablename__ = "erp_income"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    category_id: Mapped[str | None] = mapped_column(
        CHAR(26), ForeignKey("erp_financial_categories.id"), nullable=True, index=True
    )
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    occurred_on: Mapped[date] = mapped_column(DATE, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    reference: Mapped[str | None] = mapped_column(VARCHAR(120), nullable=True)
    #: Nullable and never populated yet — no upload endpoint or blob store exists (ADR-0040
    #: Consequences). Present so adding one later is additive, not a financial-table migration.
    attachment_url: Mapped[str | None] = mapped_column(VARCHAR(500), nullable=True)
    is_voided: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    voided_reason: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)
    #: ADR-0047 §6: `daily_vehicle` (one bus's collection on one day, `vehicle_id` required by the
    #: domain) or `other`. Existing rows were migrated as `other`.
    income_type: Mapped[str] = mapped_column(
        SqlEnum(*_INCOME_TYPE_VALUES, name="erp_income_type"),
        nullable=False,
        default="other",
        server_default="other",
    )
    #: Cross-module reference to `fleet_device.Vehicle`, never FK-constrained.
    vehicle_id: Mapped[str | None] = mapped_column(CHAR(26), nullable=True)

    __table_args__ = (
        Index("ix_erp_income__org_occurred", "organization_id", "occurred_on"),
        Index("ix_erp_income__org_vehicle", "organization_id", "vehicle_id"),
    )


class ExpenseModel(AuditedTableMixin, Base):
    __tablename__ = "erp_expenses"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    category_id: Mapped[str | None] = mapped_column(
        CHAR(26), ForeignKey("erp_financial_categories.id"), nullable=True, index=True
    )
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    occurred_on: Mapped[date] = mapped_column(DATE, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    reference: Mapped[str | None] = mapped_column(VARCHAR(120), nullable=True)
    #: Optional per-bus cost attribution (fuel, maintenance) — a cross-module reference to
    #: `fleet_device.Vehicle`, indexed so per-vehicle cost is a grouped query.
    vehicle_id: Mapped[str | None] = mapped_column(CHAR(26), nullable=True, index=True)
    attachment_url: Mapped[str | None] = mapped_column(VARCHAR(500), nullable=True)
    is_voided: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    voided_reason: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)

    __table_args__ = (
        Index("ix_erp_expenses__org_occurred", "organization_id", "occurred_on"),
        Index("ix_erp_expenses__org_vehicle", "organization_id", "vehicle_id"),
        Index(
            "ux_erp_expenses__salary_reference",
            "organization_id",
            "reference",
            unique=True,
            postgresql_where=text(
                "reference LIKE 'SALARY-%' AND reference IS NOT NULL AND is_voided = false"
            ),
        ),
    )


# ==================================================================================================
# ParentBillingProfile / ParentInvoice (ADR-0042, 2026-09-11 — supersedes ADR-0041 §1)
# ==================================================================================================
#
# The real Parent-facing billing aggregates. `StudentInvoiceModel`/`StudentPaymentModel`/
# `FeePlanModel` above are unmodified and remain the historical record of the workflow that
# produced them (ADR-0042 decision 2) — nothing below has a foreign key into them.


class ParentBillingProfileModel(AuditedTableMixin, Base):
    """One family's actual recurring transportation charge (ADR-0042 decision 1). At most one
    *active* profile per parent is a business rule, not a schema one — the unique constraint is
    on `(organization_id, parent_id)` unconditionally, so a family's billing is edited in place
    (`ParentBillingProfile.update_fee`) rather than superseded by a second row."""

    __tablename__ = "erp_parent_billing_profiles"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    parent_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    #: Retired by ADR-0048: the fee moved to each student (`erp_student_billing_profiles`).
    #: Kept, nullable, so rows written under ADR-0042 still show what the family was charged;
    #: never read, and never written by new code.
    monthly_fee: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    billing_start_period: Mapped[str] = mapped_column(CHAR(7), nullable=False)
    due_day: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        SqlEnum(*_PARENT_BILLING_PROFILE_STATUS_VALUES, name="erp_parent_billing_profile_status"),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "parent_id",
            name="ux_erp_parent_billing_profiles__org_parent",
        ),
        Index(
            "ix_erp_parent_billing_profiles__org_status", "organization_id", "status"
        ),
    )


class ParentInvoiceModel(AuditedTableMixin, Base):
    """One period's real bill to one parent (ADR-0042 decision 1) — not a grouping, a row.
    `(organization_id, parent_id, period)` is unique, the idempotency guard behind
    `exists_for_parent_period` (an application-level pre-check backed by this real index, the
    same two-layer pattern `ux_erp_student_invoices__student_period` already establishes)."""

    __tablename__ = "erp_parent_invoices"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    parent_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    period: Mapped[str] = mapped_column(CHAR(7), nullable=False)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    amount_paid: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2), nullable=False, default=Decimal("0.00")
    )
    status: Mapped[str] = mapped_column(
        SqlEnum(*_PARENT_INVOICE_STATUS_VALUES, name="erp_parent_invoice_status"),
        nullable=False,
    )
    invoice_date: Mapped[date] = mapped_column(DATE, nullable=False)
    due_date: Mapped[date] = mapped_column(DATE, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Line child rows load eagerly with the invoice (selectin) - the ParentInvoice aggregate
    # owns its lines, mirroring `RouteModel.stops`'s identical parent/child-entity shape exactly.
    lines: Mapped[list["ParentInvoiceLineModel"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        # One *live* invoice per family per period. Partial (ADR-0048): a cancelled invoice no
        # longer blocks the period, so an admin can cancel a wrong bill and generate a corrected
        # one. Unconditional, it made every later run for that period fail on this index.
        Index(
            "ux_erp_parent_invoices__org_parent_period",
            "organization_id",
            "parent_id",
            "period",
            unique=True,
            postgresql_where=text("status <> 'cancelled'"),
        ),
        # Backs "who has not paid" and the Receivables report.
        Index(
            "ix_erp_parent_invoices__org_status_due",
            "organization_id",
            "status",
            "due_date",
        ),
        Index("ix_erp_parent_invoices__org_period", "organization_id", "period"),
    )


class ParentInvoiceLineModel(AuditedTableMixin, Base):
    """One billed child's own share of a `ParentInvoiceModel`'s frozen total, plus the transport
    context captured at generation time — the identical fields `StudentInvoiceModel` already
    carries for the same reason (ADR-0040 §3), now living on the line rather than the invoice
    itself. `vehicle_id` is indexed so the Vehicle Financial Overview's grouped query stays one
    query, not a join fan-out per report load."""

    __tablename__ = "erp_parent_invoice_lines"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    parent_invoice_id: Mapped[str] = mapped_column(
        CHAR(26), ForeignKey("erp_parent_invoices.id"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    vehicle_id: Mapped[str | None] = mapped_column(CHAR(26), nullable=True, index=True)
    route_id: Mapped[str | None] = mapped_column(CHAR(26), nullable=True)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    #: ADR-0047 §2: what has been allocated to this student from real payments. Always kept equal
    #: to the sum of this line's non-voided `erp_parent_payment_allocations`.
    amount_paid: Mapped[Decimal] = mapped_column(
        DECIMAL(12, 2), nullable=False, default=Decimal("0.00"), server_default="0"
    )

    invoice: Mapped[ParentInvoiceModel] = relationship(back_populates="lines")

    __table_args__ = (
        Index(
            "ix_erp_parent_invoice_lines__org_vehicle_period",
            "organization_id",
            "vehicle_id",
        ),
    )


# ==================================================================================================
# ParentPayment (ADR-0047 — amends ADR-0042 §4)
# ==================================================================================================


class ParentPaymentModel(AuditedTableMixin, Base):
    """Money received from a family against one Parent Invoice. `idempotency_key` is a
    `VARCHAR`, not a `CHAR`, deliberately: `CHAR(n)` blank-pads on read (a Permanent Engineering
    Lesson), and a padded key would never match the one the client resends."""

    __tablename__ = "erp_parent_payments"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    parent_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    parent_invoice_id: Mapped[str] = mapped_column(
        CHAR(26), ForeignKey("erp_parent_invoices.id"), nullable=False, index=True
    )
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    method: Mapped[str] = mapped_column(
        SqlEnum(*_PARENT_PAYMENT_METHOD_VALUES, name="erp_parent_payment_method"),
        nullable=False,
    )
    reference: Mapped[str | None] = mapped_column(VARCHAR(120), nullable=True)
    received_on: Mapped[date] = mapped_column(DATE, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_voided: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    voided_reason: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)

    allocations: Mapped[list["ParentPaymentAllocationModel"]] = relationship(
        back_populates="payment",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_erp_parent_payments__org_received", "organization_id", "received_on"),
        Index(
            "ux_erp_parent_payments__org_idempotency_key",
            "organization_id",
            "idempotency_key",
            unique=True,
            postgresql_where="idempotency_key IS NOT NULL",
        ),
    )


class ParentPaymentAllocationModel(AuditedTableMixin, Base):
    """The part of one payment that paid one student's invoice line. `student_id`/`vehicle_id`
    are copied from the line when the payment is recorded (ADR-0047 §5), so per-student and
    per-bus student income are indexed reads that a later bus change cannot rewrite."""

    __tablename__ = "erp_parent_payment_allocations"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    parent_payment_id: Mapped[str] = mapped_column(
        CHAR(26), ForeignKey("erp_parent_payments.id"), nullable=False, index=True
    )
    parent_invoice_line_id: Mapped[str] = mapped_column(
        CHAR(26), ForeignKey("erp_parent_invoice_lines.id"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    vehicle_id: Mapped[str | None] = mapped_column(CHAR(26), nullable=True)
    amount: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)

    payment: Mapped[ParentPaymentModel] = relationship(back_populates="allocations")

    __table_args__ = (
        Index(
            "ix_erp_parent_payment_allocations__org_vehicle",
            "organization_id",
            "vehicle_id",
        ),
    )


class StudentBillingProfileModel(AuditedTableMixin, Base):
    """One student's own recurring monthly fee (ADR-0048) — where a Parent Invoice line's
    amount comes from. One row per `(organization_id, student_id)`, edited in place; the fee
    history lives in `audit_entries` (`StudentBillingFeeSet` carries the previous figure), and
    every invoice already generated keeps its own frozen line amount."""

    __tablename__ = "erp_student_billing_profiles"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    student_id: Mapped[str] = mapped_column(CHAR(26), nullable=False)
    monthly_fee: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "student_id",
            name="ux_erp_student_billing_profiles__org_student",
        ),
        CheckConstraint("monthly_fee >= 0", name="ck_erp_student_billing_profiles__fee"),
    )


class PaymentNoticeModel(AuditedTableMixin, Base):
    __tablename__ = "erp_payment_notices"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False, index=True)
    source: Mapped[str] = mapped_column(VARCHAR(16), nullable=False)
    raw_text: Mapped[str] = mapped_column(VARCHAR(1000), nullable=False)
    # VARCHAR, not CHAR: CHAR(n) blank-pads on read (Permanent Engineering Lesson).
    dedupe_key: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(CHAR(3), nullable=True)
    sender_phone: Mapped[str | None] = mapped_column(VARCHAR(20), nullable=True)
    reference: Mapped[str | None] = mapped_column(VARCHAR(40), nullable=True)
    status: Mapped[str] = mapped_column(VARCHAR(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)
    parent_id: Mapped[str | None] = mapped_column(CHAR(26), nullable=True)
    payment_ids_json: Mapped[str] = mapped_column(VARCHAR(600), nullable=False, default="[]")
    received_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        Index("ux_erp_payment_notices__org_dedupe", "organization_id", "dedupe_key", unique=True),
        Index("ix_erp_payment_notices__org_status", "organization_id", "status"),
    )


class ClosedPeriodModel(AuditedTableMixin, Base):
    __tablename__ = "erp_closed_periods"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False)
    period: Mapped[str] = mapped_column(CHAR(7), nullable=False)
    closed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reopened_reason: Mapped[str | None] = mapped_column(VARCHAR(255), nullable=True)

    __table_args__ = (
        Index(
            "ux_erp_closed_periods__org_period",
            "organization_id",
            "period",
            unique=True,
            postgresql_where=text("reopened_at IS NULL"),
        ),
    )


class VehicleDailyFareModel(AuditedTableMixin, Base):
    """`erp_vehicle_daily_fares` (ADR-0070): one row per daily-fare bus. Rates and off days are
    short, append-mostly lists that are only ever read together with their bus, so they are kept
    as JSON text on the row instead of two child tables."""

    __tablename__ = "erp_vehicle_daily_fares"

    organization_id: Mapped[str] = mapped_column(CHAR(26), nullable=False)
    vehicle_id: Mapped[str] = mapped_column(CHAR(26), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    rates_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    off_days_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    ended_on: Mapped[date | None] = mapped_column(DATE, nullable=True)
    reminded_through: Mapped[date | None] = mapped_column(DATE, nullable=True)

    __table_args__ = (
        Index("ux_erp_vehicle_daily_fares__org_vehicle", "organization_id", "vehicle_id", unique=True),
    )
