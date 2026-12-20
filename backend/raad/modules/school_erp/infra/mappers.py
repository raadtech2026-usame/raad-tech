"""ORM <-> Domain mappers for `school_erp` (Backend LLD §7.1 "aggregate-in/aggregate-out").

Mappers own **every** conversion between SQLAlchemy rows and domain objects — repositories never
construct or read ORM columns directly outside calling these functions. Mirrors
`billing.infra.mappers`'s `existing=` in-place-update pattern exactly, including reusing its
`_to_naive_utc` fix (`SystemClock` returns tz-aware datetimes; every `DateTime(timezone=False)`
column needs naive ones).

**`_to_naive_utc` is applied to every datetime field on every mapper here, not only the one that
would first crash.** That is a permanent lesson this codebase already paid for once
(`model_to_user` missed three of four fields even after the fourth was fixed and understood).

**Amounts round-trip as `Decimal`.** `DECIMAL(12,2)` comes back from asyncpg as a `Decimal`
already, so `_money_in` only normalises the rare `None`/int case; nothing here ever casts through
`float`.
"""

from __future__ import annotations

import json

from datetime import date, datetime
from decimal import Decimal

from raad.modules.school_erp.domain.entities import (
    ClosedPeriod,
    DailyFareOffDay,
    DailyFareRate,
    PaymentNotice,
    VehicleDailyFare,
    Expense,
    FeePlan,
    FinancialCategory,
    Income,
    ParentBillingProfile,
    ParentInvoice,
    ParentInvoiceLine,
    ParentPayment,
    ParentPaymentAllocation,
    StudentBillingProfile,
    StudentInvoice,
    StudentPayment,
)
from raad.modules.school_erp.domain.value_objects import (
    BillingPeriod,
    CategoryKind,
    CategoryStatus,
    DriverId,
    ExpenseId,
    FeePlanId,
    FeePlanStatus,
    FinancialCategoryId,
    IncomeId,
    IncomeType,
    Money,
    OrganizationId,
    ParentBillingProfileId,
    ParentBillingProfileStatus,
    ParentId,
    ParentInvoiceId,
    ParentInvoiceLineId,
    ParentInvoiceStatus,
    ParentPaymentAllocationId,
    ParentPaymentId,
    RouteId,
    StudentBillingProfileId,
    StudentId,
    StudentInvoiceId,
    StudentInvoiceStatus,
    StudentPaymentId,
    StudentPaymentMethod,
    VehicleId,
)
from raad.modules.school_erp.infra.models import (
    ClosedPeriodModel,
    VehicleDailyFareModel,
    PaymentNoticeModel,
    ExpenseModel,
    FeePlanModel,
    FinancialCategoryModel,
    IncomeModel,
    ParentBillingProfileModel,
    ParentInvoiceLineModel,
    ParentInvoiceModel,
    ParentPaymentAllocationModel,
    ParentPaymentModel,
    StudentBillingProfileModel,
    StudentInvoiceModel,
    StudentPaymentModel,
)

_ZERO = Decimal("0.00")


def _char(value: str | None) -> str | None:
    """Strips PostgreSQL's `CHAR(n)` blank padding.

    A permanent rule in this codebase (CLAUDE.md, Permanent Engineering Lessons): PostgreSQL
    blank-pads `CHAR(n)` on `SELECT`, unlike `VARCHAR`, and the domain layer must never see the
    padding artifact. `billing.model_to_payment` already strips `payments.idempotency_key` for
    the same reason.

    It matters more here than it looks. Every cross-module id on these tables is `CHAR(26)`, and
    a padded `vehicle_id` silently breaks three things at once: the `GROUP BY vehicle_id` behind
    the Vehicle Financial Overview splits one bus into two rows, the invoice-to-expense join in
    `get_vehicle_financial_overview` stops matching, and any comparison against an unpadded id
    handed over by `fleet_device` fails. Caught by
    `tests/integration/test_school_erp_repository.py`, which is exactly the class of defect a
    fake-backed unit test cannot see.
    """
    return value.rstrip() if value is not None else None



def _to_naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=None) if value.tzinfo is not None else value


def _dec(value: object) -> Decimal:
    """Normalises whatever the driver hands back into an exact two-place `Decimal`. Never routes
    through `float` — that is the whole reason this module uses `Decimal` at all."""
    if value is None:
        return _ZERO
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"))
    return Decimal(str(value)).quantize(Decimal("0.01"))


# --------------------------------------------------------------------------------------------
# FinancialCategory
# --------------------------------------------------------------------------------------------


def financial_category_to_model(
    category: FinancialCategory, *, existing: FinancialCategoryModel | None = None
) -> FinancialCategoryModel:
    model = (
        existing if existing is not None else FinancialCategoryModel(id=str(category.id))
    )
    model.organization_id = str(category.organization_id)
    model.name = category.name
    model.kind = category.kind.value
    model.parent_category_id = (
        str(category.parent_category_id) if category.parent_category_id else None
    )
    model.description = category.description
    model.status = category.status.value
    model.created_at = _to_naive_utc(category.created_at)
    model.updated_at = _to_naive_utc(category.updated_at)
    return model


def model_to_financial_category(model: FinancialCategoryModel) -> FinancialCategory:
    return FinancialCategory(
        id=FinancialCategoryId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        name=model.name,
        kind=CategoryKind(model.kind),
        parent_category_id=(
            FinancialCategoryId(_char(model.parent_category_id)) if model.parent_category_id else None
        ),
        description=model.description,
        status=CategoryStatus(model.status),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


# --------------------------------------------------------------------------------------------
# FeePlan
# --------------------------------------------------------------------------------------------


def fee_plan_to_model(
    fee_plan: FeePlan, *, existing: FeePlanModel | None = None
) -> FeePlanModel:
    model = existing if existing is not None else FeePlanModel(id=str(fee_plan.id))
    model.organization_id = str(fee_plan.organization_id)
    model.name = fee_plan.name
    model.amount = fee_plan.amount.amount
    model.currency = fee_plan.amount.currency
    model.default_discount_amount = fee_plan.default_discount_amount
    model.description = fee_plan.description
    model.status = fee_plan.status.value
    model.created_at = _to_naive_utc(fee_plan.created_at)
    model.updated_at = _to_naive_utc(fee_plan.updated_at)
    return model


def model_to_fee_plan(model: FeePlanModel) -> FeePlan:
    return FeePlan(
        id=FeePlanId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        name=model.name,
        amount=Money(amount=_dec(model.amount), currency=_char(model.currency)),
        default_discount_amount=_dec(model.default_discount_amount),
        description=model.description,
        status=FeePlanStatus(model.status),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


# --------------------------------------------------------------------------------------------
# StudentInvoice
# --------------------------------------------------------------------------------------------


def student_invoice_to_model(
    invoice: StudentInvoice, *, existing: StudentInvoiceModel | None = None
) -> StudentInvoiceModel:
    model = existing if existing is not None else StudentInvoiceModel(id=str(invoice.id))
    model.organization_id = str(invoice.organization_id)
    model.student_id = str(invoice.student_id)
    model.fee_plan_id = str(invoice.fee_plan_id) if invoice.fee_plan_id else None
    model.period = str(invoice.period)
    model.amount = invoice.amount.amount
    model.currency = invoice.amount.currency
    model.discount_amount = invoice.discount_amount
    model.amount_paid = invoice.amount_paid
    model.due_date = invoice.due_date
    model.status = invoice.status.value
    model.route_id = str(invoice.route_id) if invoice.route_id else None
    model.vehicle_id = str(invoice.vehicle_id) if invoice.vehicle_id else None
    model.driver_id = str(invoice.driver_id) if invoice.driver_id else None
    model.notes = invoice.notes
    model.issued_at = _to_naive_utc(invoice.issued_at)
    model.paid_at = _to_naive_utc(invoice.paid_at)
    model.created_at = _to_naive_utc(invoice.created_at)
    model.updated_at = _to_naive_utc(invoice.updated_at)
    return model


def model_to_student_invoice(model: StudentInvoiceModel) -> StudentInvoice:
    return StudentInvoice(
        id=StudentInvoiceId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        student_id=StudentId(_char(model.student_id)),
        fee_plan_id=FeePlanId(_char(model.fee_plan_id)) if model.fee_plan_id else None,
        period=BillingPeriod(_char(model.period)),
        amount=Money(amount=_dec(model.amount), currency=_char(model.currency)),
        discount_amount=_dec(model.discount_amount),
        amount_paid=_dec(model.amount_paid),
        due_date=model.due_date,
        status=StudentInvoiceStatus(model.status),
        route_id=RouteId(_char(model.route_id)) if model.route_id else None,
        vehicle_id=VehicleId(_char(model.vehicle_id)) if model.vehicle_id else None,
        driver_id=DriverId(_char(model.driver_id)) if model.driver_id else None,
        notes=model.notes,
        issued_at=model.issued_at,
        paid_at=model.paid_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


# --------------------------------------------------------------------------------------------
# StudentPayment
# --------------------------------------------------------------------------------------------


def student_payment_to_model(
    payment: StudentPayment, *, existing: StudentPaymentModel | None = None
) -> StudentPaymentModel:
    model = existing if existing is not None else StudentPaymentModel(id=str(payment.id))
    model.organization_id = str(payment.organization_id)
    model.invoice_id = str(payment.invoice_id)
    model.student_id = str(payment.student_id)
    model.amount = payment.amount.amount
    model.currency = payment.amount.currency
    model.method = payment.method.value
    model.reference = payment.reference
    model.received_on = payment.received_on
    model.notes = payment.notes
    model.is_voided = payment.is_voided
    model.voided_reason = payment.voided_reason
    model.created_at = _to_naive_utc(payment.created_at)
    model.updated_at = _to_naive_utc(payment.updated_at)
    return model


def model_to_student_payment(model: StudentPaymentModel) -> StudentPayment:
    return StudentPayment(
        id=StudentPaymentId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        invoice_id=StudentInvoiceId(_char(model.invoice_id)),
        student_id=StudentId(_char(model.student_id)),
        amount=Money(amount=_dec(model.amount), currency=_char(model.currency)),
        method=StudentPaymentMethod(model.method),
        reference=model.reference,
        received_on=model.received_on,
        notes=model.notes,
        is_voided=model.is_voided,
        voided_reason=model.voided_reason,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


# --------------------------------------------------------------------------------------------
# Income / Expense
# --------------------------------------------------------------------------------------------


def income_to_model(income: Income, *, existing: IncomeModel | None = None) -> IncomeModel:
    model = existing if existing is not None else IncomeModel(id=str(income.id))
    model.organization_id = str(income.organization_id)
    model.category_id = str(income.category_id) if income.category_id else None
    model.amount = income.amount.amount
    model.currency = income.amount.currency
    model.occurred_on = income.occurred_on
    model.description = income.description
    model.reference = income.reference
    model.attachment_url = income.attachment_url
    model.is_voided = income.is_voided
    model.voided_reason = income.voided_reason
    model.income_type = income.income_type.value
    model.vehicle_id = str(income.vehicle_id) if income.vehicle_id else None
    model.created_at = _to_naive_utc(income.created_at)
    model.updated_at = _to_naive_utc(income.updated_at)
    return model


def model_to_income(model: IncomeModel) -> Income:
    return Income(
        id=IncomeId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        category_id=FinancialCategoryId(_char(model.category_id)) if model.category_id else None,
        amount=Money(amount=_dec(model.amount), currency=_char(model.currency)),
        occurred_on=model.occurred_on,
        description=model.description,
        reference=model.reference,
        attachment_url=model.attachment_url,
        is_voided=model.is_voided,
        voided_reason=model.voided_reason,
        created_at=model.created_at,
        updated_at=model.updated_at,
        income_type=IncomeType(model.income_type or IncomeType.OTHER.value),
        vehicle_id=VehicleId(_char(model.vehicle_id)) if model.vehicle_id else None,
    )


def expense_to_model(expense: Expense, *, existing: ExpenseModel | None = None) -> ExpenseModel:
    model = existing if existing is not None else ExpenseModel(id=str(expense.id))
    model.organization_id = str(expense.organization_id)
    model.category_id = str(expense.category_id) if expense.category_id else None
    model.amount = expense.amount.amount
    model.currency = expense.amount.currency
    model.occurred_on = expense.occurred_on
    model.description = expense.description
    model.reference = expense.reference
    model.vehicle_id = str(expense.vehicle_id) if expense.vehicle_id else None
    model.attachment_url = expense.attachment_url
    model.is_voided = expense.is_voided
    model.voided_reason = expense.voided_reason
    model.created_at = _to_naive_utc(expense.created_at)
    model.updated_at = _to_naive_utc(expense.updated_at)
    return model


def model_to_expense(model: ExpenseModel) -> Expense:
    return Expense(
        id=ExpenseId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        category_id=FinancialCategoryId(_char(model.category_id)) if model.category_id else None,
        amount=Money(amount=_dec(model.amount), currency=_char(model.currency)),
        occurred_on=model.occurred_on,
        description=model.description,
        reference=model.reference,
        vehicle_id=VehicleId(_char(model.vehicle_id)) if model.vehicle_id else None,
        attachment_url=model.attachment_url,
        is_voided=model.is_voided,
        voided_reason=model.voided_reason,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


# --------------------------------------------------------------------------------------------
# ParentBillingProfile / ParentInvoice (ADR-0042)
# --------------------------------------------------------------------------------------------


def parent_billing_profile_to_model(
    profile: ParentBillingProfile, *, existing: ParentBillingProfileModel | None = None
) -> ParentBillingProfileModel:
    model = (
        existing if existing is not None else ParentBillingProfileModel(id=str(profile.id))
    )
    model.organization_id = str(profile.organization_id)
    model.parent_id = str(profile.parent_id)
    model.currency = profile.currency
    model.billing_start_period = str(profile.billing_start_period)
    model.due_day = profile.due_day
    model.status = profile.status.value
    model.created_at = _to_naive_utc(profile.created_at)
    model.updated_at = _to_naive_utc(profile.updated_at)
    return model


def model_to_parent_billing_profile(model: ParentBillingProfileModel) -> ParentBillingProfile:
    return ParentBillingProfile(
        id=ParentBillingProfileId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        parent_id=ParentId(_char(model.parent_id)),
        currency=_char(model.currency),
        billing_start_period=BillingPeriod(_char(model.billing_start_period)),
        due_day=model.due_day,
        status=ParentBillingProfileStatus(model.status),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _parent_invoice_line_to_model(
    line: ParentInvoiceLine,
    *,
    parent_invoice_id: str,
    organization_id: str,
    currency: str,
    existing: ParentInvoiceLineModel | None = None,
) -> ParentInvoiceLineModel:
    model = existing if existing is not None else ParentInvoiceLineModel(id=str(line.id))
    model.organization_id = organization_id
    model.parent_invoice_id = parent_invoice_id
    model.student_id = str(line.student_id)
    model.vehicle_id = str(line.vehicle_id) if line.vehicle_id else None
    model.route_id = str(line.route_id) if line.route_id else None
    model.amount = line.amount.amount
    model.amount_paid = line.amount_paid
    return model


def _model_to_parent_invoice_line(model: ParentInvoiceLineModel, *, currency: str) -> ParentInvoiceLine:
    return ParentInvoiceLine(
        id=ParentInvoiceLineId(_char(model.id)),
        student_id=StudentId(_char(model.student_id)),
        amount=Money(amount=_dec(model.amount), currency=currency),
        vehicle_id=VehicleId(_char(model.vehicle_id)) if model.vehicle_id else None,
        route_id=RouteId(_char(model.route_id)) if model.route_id else None,
        amount_paid=_dec(model.amount_paid),
    )


def parent_invoice_to_model(
    invoice: ParentInvoice, *, existing: ParentInvoiceModel | None = None
) -> ParentInvoiceModel:
    """Projects a `ParentInvoice` aggregate (including its lines) onto its ORM row — mirrors
    `route_to_model`'s exact add/update/remove child-collection sync rules (this module's own
    first parent/child aggregate before ADR-0042)."""
    model = existing if existing is not None else ParentInvoiceModel(id=str(invoice.id))
    model.organization_id = str(invoice.organization_id)
    model.parent_id = str(invoice.parent_id)
    model.period = str(invoice.period)
    model.amount = invoice.amount.amount
    model.currency = invoice.amount.currency
    model.amount_paid = invoice.amount_paid
    model.status = invoice.status.value
    model.invoice_date = invoice.invoice_date
    model.due_date = invoice.due_date
    model.notes = invoice.notes
    model.created_at = _to_naive_utc(invoice.created_at)
    model.updated_at = _to_naive_utc(invoice.updated_at)

    existing_rows = {row.id: row for row in model.lines}
    current_ids = {str(line.id) for line in invoice.lines}
    for row_id, row in list(existing_rows.items()):
        if row_id not in current_ids:
            model.lines.remove(row)  # cascade="all, delete-orphan" deletes the orphaned row

    for line in invoice.lines:
        row = existing_rows.get(str(line.id))
        if row is not None:
            _parent_invoice_line_to_model(
                line,
                parent_invoice_id=str(invoice.id),
                organization_id=str(invoice.organization_id),
                currency=invoice.amount.currency,
                existing=row,
            )
        else:
            model.lines.append(
                _parent_invoice_line_to_model(
                    line,
                    parent_invoice_id=str(invoice.id),
                    organization_id=str(invoice.organization_id),
                    currency=invoice.amount.currency,
                )
            )
    return model


def model_to_parent_invoice(model: ParentInvoiceModel) -> ParentInvoice:
    currency = _char(model.currency)
    return ParentInvoice(
        id=ParentInvoiceId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        parent_id=ParentId(_char(model.parent_id)),
        period=BillingPeriod(_char(model.period)),
        amount=Money(amount=_dec(model.amount), currency=currency),
        amount_paid=_dec(model.amount_paid),
        status=ParentInvoiceStatus(model.status),
        invoice_date=model.invoice_date,
        due_date=model.due_date,
        notes=model.notes,
        created_at=model.created_at,
        updated_at=model.updated_at,
        lines=[_model_to_parent_invoice_line(row, currency=currency) for row in model.lines],
    )


# --------------------------------------------------------------------------------------------
# ParentPayment (ADR-0047)
# --------------------------------------------------------------------------------------------


def parent_payment_to_model(
    payment: ParentPayment, *, existing: ParentPaymentModel | None = None
) -> ParentPaymentModel:
    """Allocations are immutable once recorded — a payment is voided as a whole, never
    re-split — so only new allocation rows are ever appended here."""
    model = existing if existing is not None else ParentPaymentModel(id=str(payment.id))
    model.organization_id = str(payment.organization_id)
    model.parent_id = str(payment.parent_id)
    model.parent_invoice_id = str(payment.invoice_id)
    model.amount = payment.amount.amount
    model.currency = payment.amount.currency
    model.method = payment.method.value
    model.reference = payment.reference
    model.received_on = payment.received_on
    model.notes = payment.notes
    model.is_voided = payment.is_voided
    model.voided_reason = payment.voided_reason
    model.idempotency_key = payment.idempotency_key
    model.created_at = _to_naive_utc(payment.created_at)
    model.updated_at = _to_naive_utc(payment.updated_at)

    existing_ids = {row.id for row in model.allocations}
    for allocation in payment.allocations:
        if str(allocation.id) in existing_ids:
            continue
        model.allocations.append(
            ParentPaymentAllocationModel(
                id=str(allocation.id),
                organization_id=str(payment.organization_id),
                parent_payment_id=str(payment.id),
                parent_invoice_line_id=str(allocation.line_id),
                student_id=str(allocation.student_id),
                vehicle_id=str(allocation.vehicle_id) if allocation.vehicle_id else None,
                amount=allocation.amount.amount,
            )
        )
    return model


def model_to_parent_payment(model: ParentPaymentModel) -> ParentPayment:
    currency = _char(model.currency)
    return ParentPayment(
        id=ParentPaymentId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        parent_id=ParentId(_char(model.parent_id)),
        invoice_id=ParentInvoiceId(_char(model.parent_invoice_id)),
        amount=Money(amount=_dec(model.amount), currency=currency),
        method=StudentPaymentMethod(model.method),
        reference=model.reference,
        received_on=model.received_on,
        notes=model.notes,
        is_voided=model.is_voided,
        voided_reason=model.voided_reason,
        idempotency_key=model.idempotency_key,
        created_at=model.created_at,
        updated_at=model.updated_at,
        allocations=[
            ParentPaymentAllocation(
                id=ParentPaymentAllocationId(_char(row.id)),
                line_id=ParentInvoiceLineId(_char(row.parent_invoice_line_id)),
                student_id=StudentId(_char(row.student_id)),
                amount=Money(amount=_dec(row.amount), currency=currency),
                vehicle_id=VehicleId(_char(row.vehicle_id)) if row.vehicle_id else None,
            )
            for row in model.allocations
        ],
    )


# --------------------------------------------------------------------------------------------
# StudentBillingProfile (ADR-0048)
# --------------------------------------------------------------------------------------------


def student_billing_profile_to_model(
    profile: StudentBillingProfile, *, existing: StudentBillingProfileModel | None = None
) -> StudentBillingProfileModel:
    model = (
        existing if existing is not None else StudentBillingProfileModel(id=str(profile.id))
    )
    model.organization_id = str(profile.organization_id)
    model.student_id = str(profile.student_id)
    model.monthly_fee = profile.monthly_fee.amount
    model.currency = profile.monthly_fee.currency
    model.created_at = _to_naive_utc(profile.created_at)
    model.updated_at = _to_naive_utc(profile.updated_at)
    return model


def model_to_student_billing_profile(model: StudentBillingProfileModel) -> StudentBillingProfile:
    return StudentBillingProfile(
        id=StudentBillingProfileId(_char(model.id)),
        organization_id=OrganizationId(_char(model.organization_id)),
        student_id=StudentId(_char(model.student_id)),
        monthly_fee=Money(amount=_dec(model.monthly_fee), currency=_char(model.currency)),
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def closed_period_to_model(
    closed: ClosedPeriod, *, existing: ClosedPeriodModel | None = None
) -> ClosedPeriodModel:
    model = existing if existing is not None else ClosedPeriodModel(id=closed.id)
    model.organization_id = str(closed.organization_id)
    model.period = str(closed.period)
    model.closed_at = _to_naive_utc(closed.closed_at)
    model.reopened_at = _to_naive_utc(closed.reopened_at) if closed.reopened_at else None
    model.reopened_reason = closed.reopened_reason
    return model


def payment_notice_to_model(
    notice: PaymentNotice, *, existing: PaymentNoticeModel | None = None
) -> PaymentNoticeModel:
    model = existing if existing is not None else PaymentNoticeModel(id=notice.id)
    model.organization_id = str(notice.organization_id)
    model.source = notice.source
    model.raw_text = notice.raw_text
    model.dedupe_key = notice.dedupe_key
    model.amount = notice.amount
    model.currency = notice.currency
    model.sender_phone = notice.sender_phone
    model.reference = notice.reference
    model.status = notice.status
    model.reason = notice.reason
    model.parent_id = notice.parent_id
    model.payment_ids_json = json.dumps(notice.payment_ids)
    model.received_at = _to_naive_utc(notice.received_at)
    return model


def model_to_payment_notice(model: PaymentNoticeModel) -> PaymentNotice:
    return PaymentNotice(
        id=_char(model.id),
        organization_id=OrganizationId(_char(model.organization_id)),
        source=model.source,
        raw_text=model.raw_text,
        dedupe_key=model.dedupe_key,
        amount=model.amount,
        currency=_char(model.currency),
        sender_phone=model.sender_phone,
        reference=model.reference,
        status=model.status,
        reason=model.reason,
        parent_id=_char(model.parent_id),
        payment_ids=list(json.loads(model.payment_ids_json or "[]")),
        received_at=model.received_at,
    )


def model_to_closed_period(model: ClosedPeriodModel) -> ClosedPeriod:
    return ClosedPeriod(
        id=_char(model.id),
        organization_id=OrganizationId(_char(model.organization_id)),
        period=BillingPeriod(_char(model.period)),
        closed_at=model.closed_at,
        reopened_at=model.reopened_at,
        reopened_reason=model.reopened_reason,
    )


def vehicle_daily_fare_to_model(
    fare: VehicleDailyFare, *, existing: VehicleDailyFareModel | None = None
) -> VehicleDailyFareModel:
    model = existing if existing is not None else VehicleDailyFareModel(id=fare.id)
    model.organization_id = str(fare.organization_id)
    model.vehicle_id = str(fare.vehicle_id)
    model.currency = fare.currency
    model.rates_json = json.dumps(
        [
            {"from": r.effective_from.isoformat(), "fee": str(r.daily_fee), "days": list(r.weekdays)}
            for r in fare.rates
        ]
    )
    model.off_days_json = json.dumps(
        [
            {"day": o.day.isoformat(), "reason": o.reason, "note": o.note}
            for o in sorted(fare.off_days.values(), key=lambda o: o.day)
        ]
    )
    model.ended_on = fare.ended_on
    model.reminded_through = fare.reminded_through
    return model


def model_to_vehicle_daily_fare(model: VehicleDailyFareModel) -> VehicleDailyFare:
    return VehicleDailyFare(
        id=_char(model.id),
        organization_id=OrganizationId(_char(model.organization_id)),
        vehicle_id=VehicleId(_char(model.vehicle_id)),
        currency=_char(model.currency),
        rates=[
            DailyFareRate(date.fromisoformat(r["from"]), Decimal(r["fee"]), tuple(r["days"]))
            for r in json.loads(model.rates_json or "[]")
        ],
        off_days=[
            DailyFareOffDay(date.fromisoformat(o["day"]), o["reason"], o.get("note"))
            for o in json.loads(model.off_days_json or "[]")
        ],
        ended_on=model.ended_on,
        reminded_through=model.reminded_through,
    )
