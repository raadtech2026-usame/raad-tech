"""HTTP routes for `school_erp` (ADR-0038, ADR-0040), mounted at `/api/v1/school-finance`.

**Prefix choice.** `.claude/rules/api.md` #2 maps one resource router per bounded context and
`.claude/rules/naming.md` requires kebab-case paths. `/school-finance` rather than `/finance`
because `/billing` already carries the RAAD -> Organization money flow and a bare `/finance`
would read as its sibling; the prefix names which of the three financial domains this is.

**None of these routes appears in API Contracts §4.7**, which predates the ERP charter entirely.
They are added under ADR-0038/ADR-0040 and cited here rather than silently — the same posture
`/drivers` and every other post-Phase-3.3 route in this codebase carries.

**`organization_id` is resolved, never trusted.** Every write body accepts an optional
`organization_id`; `_resolve_organization_id` below fills it from the caller's own principal for
an Org Admin and *rejects* a mismatched one. Platform staff must state it explicitly, because
they legitimately act across organizations and there is nothing on their principal to default to.
The application service re-checks it anyway (`_enforce_own_organization`) — two layers, because
this is the write-side IDOR class ADR-0021 documented as not covered by repository scoping.

**Permissions** live under the new `school_erp.*` namespace (ADR-0040 §7). `parent` holds none of
them in this phase: ADR-0038's closing constraint requires parent access to school invoices to be
per-student-ownership scoped, and a role-wide grant here would repeat exactly the stale-grant
exposure ADR-0039 §7 had to clean up.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, status

from raad.core.errors.exceptions import AuthorizationError, ConflictError
from raad.core.pagination import FilterCondition, OffsetPageRequest, SortSpec
from raad.core.security.permissions import Permission
from raad.core.tenancy.principal import Principal, Role
from raad.interfaces.http.deps import (
    get_filter_conditions,
    get_current_user,
    get_offset_page_request,
    get_search_query,
    get_sort_params,
    require_permission,
)
from raad.interfaces.http.pagination import OffsetPageResponse, to_offset_page_response
from raad.modules.school_erp.api.deps import (
    get_daily_fare_service,
    get_payment_notice_service,
    get_parent_finance_service,
    get_school_erp_service,
    get_school_erp_uow,
)
from raad.modules.school_erp.api.schemas import (
    DailyFareDayResponse,
    DailyFareReportResponse,
    DailyFareResponse,
    DailyFareVehicleReportResponse,
    MarkOffDayRequest,
    OffDayResponse,
    SetDailyFareRequest,
    StopDailyFareRequest,
    AssignPaymentNoticeRequest,
    PaymentNoticeResponse,
    RejectPaymentNoticeRequest,
    SubmitPaymentNoticeRequest,
    BulkRecordBusPaymentsRequest,
    BulkRecordBusPaymentsResponse,
    DriverFinanceCurrencyTotalsResponse,
    DriverFinanceRosterResponse,
    DriverFinanceStudentResponse,
    DriverFinanceTotalsResponse,
    SetDriverStudentPaidRequest,
    CancelParentInvoiceRequest,
    ClosedPeriodResponse,
    ClosePeriodRequest,
    ReopenPeriodRequest,
    ExpenseResponse as _ExpenseResponse,
    IncomeResponse as _IncomeResponse,
    MyInvoicesResponse,
    ParentPaymentAllocationResponse,
    ParentPaymentResponse,
    RecordParentPaymentRequest,
    StudentChargeResponse,
    StudentFinanceResponse,
    GenerationFamilyResponse,
    GenerationLineResponse,
    GenerationSkipResponse,
    ParentInvoiceGenerationPreviewResponse,
    ParentStudentFeeResponse,
    ParentStudentFeesResponse,
    SetStudentBillingFeeRequest,
    StudentBillingFeeResponse,
    StudentParentResponse,
    StudentPaymentEntryResponse,
    VehicleFinanceReportResponse,
    VehicleParentIncomeResponse,
    VehicleStudentIncomeResponse,
    VoidParentPaymentRequest,
    CancelStudentInvoiceRequest,
    CreateFeePlanRequest,
    CreateFinancialCategoryRequest,
    CreateOrUpdateParentBillingProfileRequest,
    ExpenseResponse,
    FeePlanResponse,
    FinanceSummaryResponse,
    FinancialCategoryResponse,
    GenerateParentInvoicesRequest,
    GenerateStudentInvoicesRequest,
    IncomeResponse,
    IssueStudentInvoiceRequest,
    ParentBillingProfileResponse,
    ParentChildFinancialResponse,
    ParentFinancialSummaryResponse,
    ParentInvoiceDetailResponse,
    ParentInvoiceLineResponse,
    ParentInvoiceSummaryResponse,
    ProfitAndLossResponse,
    RecordExpenseRequest,
    RecordIncomeRequest,
    RecordStudentPaymentRequest,
    SetParentBillingProfileStatusRequest,
    StudentInvoiceResponse,
    StudentPaymentResponse,
    UpdateFeePlanRequest,
    UpdateFinancialCategoryRequest,
    VehicleFinanceResponse,
    VoidLedgerEntryRequest,
    VoidStudentPaymentRequest,
)
from raad.modules.school_erp.application.commands import (
    ArchiveFeePlanCommand,
    ArchiveFinancialCategoryCommand,
    BulkRecordBusPaymentsCommand,
    CancelParentInvoiceCommand,
    CancelStudentInvoiceCommand,
    CreateFeePlanCommand,
    CreateFinancialCategoryCommand,
    CreateOrUpdateParentBillingProfileCommand,
    GenerateParentInvoicesCommand,
    GenerateStudentInvoicesCommand,
    IssueStudentInvoiceCommand,
    RecordExpenseCommand,
    PaymentAllocationRequest,
    RecordIncomeCommand,
    RecordParentPaymentCommand,
    RecordStudentPaymentCommand,
    SetParentBillingProfileStatusCommand,
    SetStudentBillingFeeCommand,
    UpdateFeePlanCommand,
    UpdateFinancialCategoryCommand,
    UpdateExpenseCommand,
    UpdateIncomeCommand,
    VoidExpenseCommand,
    VoidIncomeCommand,
    VoidParentPaymentCommand,
    VoidStudentPaymentCommand,
)
from raad.modules.school_erp.application.payment_notices import PaymentNoticeApplicationService
from raad.modules.school_erp.application.daily_fares import (
    DailyFareDTO,
    DailyFareReportDTO,
    VehicleDailyFareApplicationService,
)
from raad.modules.school_erp.application.ports import SchoolErpUnitOfWork
from raad.modules.school_erp.application.queries import (
    ExpenseDTO,
    FeePlanDTO,
    FinancialCategoryDTO,
    IncomeDTO,
    ParentBillingProfileDTO,
    ParentFinancialSummaryDTO,
    MyInvoicesDTO,
    ParentInvoiceDetailDTO,
    ParentInvoiceSummaryDTO,
    ParentPaymentDTO,
    StudentFinanceDTO,
    StudentInvoiceDTO,
    StudentPaymentDTO,
    VehicleFinanceReportDTO,
)
from raad.modules.school_erp.application.services import (
    ParentFinanceApplicationService,
    SchoolErpApplicationService,
)
from raad.modules.fleet_device.api.deps import get_fleet_device_uow, get_vehicle_service
from raad.modules.fleet_device.application.ports import FleetDeviceUnitOfWork
from raad.modules.fleet_device.application.queries import GetVehicleByIdQuery
from raad.modules.fleet_device.application.services import VehicleApplicationService
from raad.modules.transport_ops.api.deps import get_transport_ops_uow
from raad.modules.transport_ops.application.ports import TransportOpsUnitOfWork
from raad.modules.transport_ops.api.me_routers import get_self_service
from raad.modules.transport_ops.application.self_service import SelfServiceApplicationService

school_finance_router = APIRouter()

_PLATFORM_ROLES = (
    Role.FOUNDER,
    Role.REGIONAL_MANAGER,
    Role.SUPPORT_STAFF,
    Role.FINANCE_STAFF,
)


def _resolve_organization_id(principal: Principal, supplied: str | None) -> str:
    """The organization a write applies to.

    An Org Admin's own organization is used when the body omits it, and a *mismatched* one is
    rejected outright rather than silently overridden — silently correcting it would hide a
    client bug (or an attempt) that the caller should see.

    Platform staff must state it explicitly: they act across organizations legitimately, so there
    is nothing on their principal to default to, and guessing would be worse than asking.
    """
    if principal.role is Role.ORG_ADMIN:
        own = principal.org_id
        if own is None:
            raise AuthorizationError("Org Admin principal carries no organization")
        if supplied is not None and supplied != own:
            raise AuthorizationError(
                "org_admin may only manage school finance within their own organization."
            )
        return own
    if supplied is None:
        raise AuthorizationError(
            "organization_id is required for platform roles — it cannot be inferred."
        )
    return supplied


# ---- Response mappers ----------------------------------------------------------------------


def _category_response(dto: FinancialCategoryDTO) -> FinancialCategoryResponse:
    return FinancialCategoryResponse(**dto.__dict__)


def _fee_plan_response(dto: FeePlanDTO) -> FeePlanResponse:
    return FeePlanResponse(**dto.__dict__)


def _invoice_response(dto: StudentInvoiceDTO) -> StudentInvoiceResponse:
    return StudentInvoiceResponse(**dto.__dict__)


def _payment_response(dto: StudentPaymentDTO) -> StudentPaymentResponse:
    return StudentPaymentResponse(**dto.__dict__)


def _income_response(dto: IncomeDTO) -> IncomeResponse:
    return IncomeResponse(**dto.__dict__)


def _expense_response(dto: ExpenseDTO) -> ExpenseResponse:
    return ExpenseResponse(**dto.__dict__)


def _parent_financial_summary_response(
    dto: ParentFinancialSummaryDTO,
) -> ParentFinancialSummaryResponse:
    """`dto.children` is a list of `ParentChildFinancialDTO` dataclass instances — unlike every
    other `_xxx_response` helper above, a bare `**dto.__dict__` unpack does not work here:
    Pydantic v2 does not coerce an arbitrary dataclass into a *different* model class on its own,
    so passing one straight through as a `list[ParentChildFinancialResponse]` field raises
    `ValidationError` (`type=model_type`) — the identical "a renderer must coerce what a builder
    hands it" lesson CLAUDE.md's Permanent Engineering Lessons already names for report builders.
    Each row is converted explicitly instead."""
    return ParentFinancialSummaryResponse(
        **{
            **dto.__dict__,
            "children": [ParentChildFinancialResponse(**child.__dict__) for child in dto.children],
        }
    )


# ============================================================================================
# Financial categories
# ============================================================================================


@school_finance_router.get(
    "/categories",
    response_model=OffsetPageResponse[FinancialCategoryResponse],
    status_code=status.HTTP_200_OK,
    summary="List financial categories",
)
async def list_categories(
    principal: Principal = Depends(
        require_permission(Permission("school_erp.categories.list"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    page_request: OffsetPageRequest = Depends(get_offset_page_request),
    sort: list[SortSpec] = Depends(get_sort_params),
    filters: list[FilterCondition] = Depends(get_filter_conditions),
    search: str | None = Depends(get_search_query),
) -> OffsetPageResponse[FinancialCategoryResponse]:
    async with uow:
        page = await uow.financial_categories.list_page(
            page_request, filters=filters, sort=sort, search=search
        )
    from raad.modules.school_erp.application.queries import financial_category_to_dto

    return to_offset_page_response(
        page, lambda c: _category_response(financial_category_to_dto(c))
    )


@school_finance_router.post(
    "/categories",
    response_model=FinancialCategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a financial category",
)
async def create_category(
    body: CreateFinancialCategoryRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.categories.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> FinancialCategoryResponse:
    dto = await service.create_financial_category(
        CreateFinancialCategoryCommand(
            organization_id=_resolve_organization_id(principal, body.organization_id),
            name=body.name,
            kind=body.kind,
            parent_category_id=body.parent_category_id,
            description=body.description,
            actor=principal,
        ),
        uow=uow,
    )
    return _category_response(dto)


@school_finance_router.patch(
    "/categories/{category_id}",
    response_model=FinancialCategoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Rename a financial category",
)
async def update_category(
    category_id: str,
    body: UpdateFinancialCategoryRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.categories.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> FinancialCategoryResponse:
    dto = await service.update_financial_category(
        UpdateFinancialCategoryCommand(
            category_id=category_id,
            name=body.name,
            description=body.description,
            actor=principal,
        ),
        uow=uow,
    )
    return _category_response(dto)


@school_finance_router.post(
    "/categories/{category_id}/archive",
    response_model=FinancialCategoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Archive a financial category",
    description=(
        "Archived, never deleted — historical income and expense rows keep pointing at it, and a "
        "hard delete would orphan them."
    ),
)
async def archive_category(
    category_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.categories.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> FinancialCategoryResponse:
    dto = await service.archive_financial_category(
        ArchiveFinancialCategoryCommand(category_id=category_id, actor=principal), uow=uow
    )
    return _category_response(dto)


# ============================================================================================
# Fee plans
# ============================================================================================


@school_finance_router.get(
    "/fee-plans",
    response_model=OffsetPageResponse[FeePlanResponse],
    status_code=status.HTTP_200_OK,
    summary="List fee plans",
)
async def list_fee_plans(
    principal: Principal = Depends(
        require_permission(Permission("school_erp.fee_plans.list"))
    ),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    page_request: OffsetPageRequest = Depends(get_offset_page_request),
    sort: list[SortSpec] = Depends(get_sort_params),
    filters: list[FilterCondition] = Depends(get_filter_conditions),
    search: str | None = Depends(get_search_query),
) -> OffsetPageResponse[FeePlanResponse]:
    async with uow:
        page = await uow.fee_plans.list_page(
            page_request, filters=filters, sort=sort, search=search
        )
    from raad.modules.school_erp.application.queries import fee_plan_to_dto

    return to_offset_page_response(page, lambda f: _fee_plan_response(fee_plan_to_dto(f)))


@school_finance_router.post(
    "/fee-plans",
    response_model=FeePlanResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a fee plan",
)
async def create_fee_plan(
    body: CreateFeePlanRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.fee_plans.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> FeePlanResponse:
    dto = await service.create_fee_plan(
        CreateFeePlanCommand(
            organization_id=_resolve_organization_id(principal, body.organization_id),
            name=body.name,
            amount=body.amount,
            currency=body.currency,
            default_discount_amount=body.default_discount_amount,
            description=body.description,
            actor=principal,
        ),
        uow=uow,
    )
    return _fee_plan_response(dto)


@school_finance_router.patch(
    "/fee-plans/{fee_plan_id}",
    response_model=FeePlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Update a fee plan",
    description=(
        "Changing a fee plan never retro-changes an already-issued invoice — a `StudentInvoice` "
        "captures its own amount at issue time."
    ),
)
async def update_fee_plan(
    fee_plan_id: str,
    body: UpdateFeePlanRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.fee_plans.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> FeePlanResponse:
    dto = await service.update_fee_plan(
        UpdateFeePlanCommand(
            fee_plan_id=fee_plan_id,
            name=body.name,
            amount=body.amount,
            currency=body.currency,
            default_discount_amount=body.default_discount_amount,
            description=body.description,
            actor=principal,
        ),
        uow=uow,
    )
    return _fee_plan_response(dto)


@school_finance_router.post(
    "/fee-plans/{fee_plan_id}/archive",
    response_model=FeePlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Archive a fee plan",
)
async def archive_fee_plan(
    fee_plan_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.fee_plans.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> FeePlanResponse:
    dto = await service.archive_fee_plan(
        ArchiveFeePlanCommand(fee_plan_id=fee_plan_id, actor=principal), uow=uow
    )
    return _fee_plan_response(dto)


# ============================================================================================
# Student invoices
# ============================================================================================


@school_finance_router.get(
    "/student-invoices",
    response_model=OffsetPageResponse[StudentInvoiceResponse],
    status_code=status.HTTP_200_OK,
    summary="List student invoices",
    description=(
        "Filterable by `status`, `period`, `student_id`, `vehicle_id`, `route_id`, `fee_plan_id` "
        "per §7/§8 — which is what backs both the 'who has not paid' view and the per-bus roster."
    ),
)
async def list_student_invoices(
    principal: Principal = Depends(
        require_permission(Permission("school_erp.student_invoices.list"))
    ),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    page_request: OffsetPageRequest = Depends(get_offset_page_request),
    sort: list[SortSpec] = Depends(get_sort_params),
    filters: list[FilterCondition] = Depends(get_filter_conditions),
    search: str | None = Depends(get_search_query),
) -> OffsetPageResponse[StudentInvoiceResponse]:
    async with uow:
        page = await uow.student_invoices.list_page(
            page_request, filters=filters, sort=sort, search=search
        )
    from raad.modules.school_erp.application.queries import student_invoice_to_dto

    return to_offset_page_response(
        page, lambda i: _invoice_response(student_invoice_to_dto(i))
    )


@school_finance_router.post(
    "/student-invoices",
    response_model=StudentInvoiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Issue a student invoice",
    description=(
        "Captures the student's current route/vehicle/driver at issue time, so the bill stays a "
        "historical record of the transport it was for. Conflicts (409) if the student already "
        "has an invoice for the period."
    ),
)
async def issue_student_invoice(
    body: IssueStudentInvoiceRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.student_invoices.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> StudentInvoiceResponse:
    dto = await service.issue_student_invoice(
        IssueStudentInvoiceCommand(
            organization_id=_resolve_organization_id(principal, body.organization_id),
            student_id=body.student_id,
            period=body.period,
            due_date=body.due_date,
            fee_plan_id=body.fee_plan_id,
            amount=body.amount,
            currency=body.currency,
            discount_amount=body.discount_amount,
            notes=body.notes,
            actor=principal,
        ),
        uow=uow,
    )
    return _invoice_response(dto)


@school_finance_router.post(
    "/student-invoices/generate",
    response_model=list[StudentInvoiceResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Generate student invoices for a period (monthly billing run)",
    description=(
        "Idempotent: students who already have an invoice for the period are skipped rather than "
        "double-charged, so a partially-failed batch can simply be re-run. Returns only the "
        "invoices actually created."
    ),
)
async def generate_student_invoices(
    body: GenerateStudentInvoicesRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.student_invoices.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> list[StudentInvoiceResponse]:
    dtos = await service.generate_student_invoices(
        GenerateStudentInvoicesCommand(
            organization_id=_resolve_organization_id(principal, body.organization_id),
            period=body.period,
            due_date=body.due_date,
            fee_plan_id=body.fee_plan_id,
            student_ids=body.student_ids,
            actor=principal,
        ),
        uow=uow,
    )
    return [_invoice_response(dto) for dto in dtos]


@school_finance_router.post(
    "/student-invoices/{invoice_id}/cancel",
    response_model=StudentInvoiceResponse,
    status_code=status.HTTP_200_OK,
    summary="Cancel (or waive) a student invoice",
)
async def cancel_student_invoice(
    invoice_id: str,
    body: CancelStudentInvoiceRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.student_invoices.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> StudentInvoiceResponse:
    dto = await service.cancel_student_invoice(
        CancelStudentInvoiceCommand(
            invoice_id=invoice_id, reason=body.reason, actor=principal
        ),
        uow=uow,
    )
    return _invoice_response(dto)


@school_finance_router.get(
    "/student-invoices/{invoice_id}/payments",
    response_model=list[StudentPaymentResponse],
    status_code=status.HTTP_200_OK,
    summary="Payments received against one invoice",
)
async def list_invoice_payments(
    invoice_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.student_payments.list"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> list[StudentPaymentResponse]:
    dtos = await service.list_payments_for_invoice(invoice_id=invoice_id, uow=uow)
    return [_payment_response(dto) for dto in dtos]


@school_finance_router.post(
    "/student-invoices/{invoice_id}/payments",
    response_model=StudentPaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record a payment against a student invoice",
    description=(
        "Creates the payment and advances the invoice in one transaction. Partial payments are "
        "supported: paying less than the balance leaves the invoice `partially_paid`."
    ),
)
async def record_student_payment(
    invoice_id: str,
    body: RecordStudentPaymentRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.student_payments.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> StudentPaymentResponse:
    dto = await service.record_student_payment(
        RecordStudentPaymentCommand(
            invoice_id=invoice_id,
            amount=body.amount,
            currency=body.currency,
            method=body.method,
            received_on=body.received_on,
            reference=body.reference,
            notes=body.notes,
            actor=principal,
        ),
        uow=uow,
    )
    return _payment_response(dto)


@school_finance_router.post(
    "/student-payments/{payment_id}/void",
    response_model=StudentPaymentResponse,
    status_code=status.HTTP_200_OK,
    summary="Void a student payment",
    description=(
        "Reverses the payment's effect on its invoice in the same transaction. The payment row "
        "is retained as voided — financial rows are never hard-deleted."
    ),
)
async def void_student_payment(
    payment_id: str,
    body: VoidStudentPaymentRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.student_payments.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> StudentPaymentResponse:
    dto = await service.void_student_payment(
        VoidStudentPaymentCommand(payment_id=payment_id, reason=body.reason, actor=principal),
        uow=uow,
    )
    return _payment_response(dto)


@school_finance_router.get(
    "/student-payments",
    response_model=OffsetPageResponse[StudentPaymentResponse],
    status_code=status.HTTP_200_OK,
    summary="List student payments",
)
async def list_student_payments(
    principal: Principal = Depends(
        require_permission(Permission("school_erp.student_payments.list"))
    ),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    page_request: OffsetPageRequest = Depends(get_offset_page_request),
    sort: list[SortSpec] = Depends(get_sort_params),
    filters: list[FilterCondition] = Depends(get_filter_conditions),
    search: str | None = Depends(get_search_query),
) -> OffsetPageResponse[StudentPaymentResponse]:
    async with uow:
        page = await uow.student_payments.list_page(
            page_request, filters=filters, sort=sort, search=search
        )
    from raad.modules.school_erp.application.queries import student_payment_to_dto

    return to_offset_page_response(
        page, lambda p: _payment_response(student_payment_to_dto(p))
    )


# ============================================================================================
# Income / Expense
# ============================================================================================


@school_finance_router.get(
    "/income",
    response_model=OffsetPageResponse[IncomeResponse],
    status_code=status.HTTP_200_OK,
    summary="List organization income",
)
async def list_income(
    principal: Principal = Depends(require_permission(Permission("school_erp.income.list"))),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    page_request: OffsetPageRequest = Depends(get_offset_page_request),
    sort: list[SortSpec] = Depends(get_sort_params),
    filters: list[FilterCondition] = Depends(get_filter_conditions),
    search: str | None = Depends(get_search_query),
) -> OffsetPageResponse[IncomeResponse]:
    async with uow:
        page = await uow.income.list_page(
            page_request, filters=filters, sort=sort, search=search
        )
    from raad.modules.school_erp.application.queries import income_to_dto

    return to_offset_page_response(page, lambda i: _income_response(income_to_dto(i)))


@school_finance_router.post(
    "/income",
    response_model=IncomeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record organization income",
    description=(
        "Daily bus collections (`income_type=daily_vehicle`, `vehicle_id` required) and any other "
        "income (`other`). Never student fees: those come from recorded parent payments, and "
        "recording one here as well would double-count it."
    ),
)
async def record_income(
    body: RecordIncomeRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.income.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> IncomeResponse:
    dto = await service.record_income(
        RecordIncomeCommand(
            organization_id=_resolve_organization_id(principal, body.organization_id),
            category_id=body.category_id,
            amount=body.amount,
            currency=body.currency,
            occurred_on=body.occurred_on,
            description=body.description,
            reference=body.reference,
            actor=principal,
            income_type=body.income_type,
            vehicle_id=body.vehicle_id,
        ),
        uow=uow,
    )
    return _income_response(dto)


@school_finance_router.patch(
    "/income/{income_id}",
    response_model=IncomeResponse,
    status_code=status.HTTP_200_OK,
    summary="Update an income record",
)
async def update_income(
    income_id: str,
    body: RecordIncomeRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.income.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> IncomeResponse:
    dto = await service.update_income(
        UpdateIncomeCommand(
            income_id=income_id,
            category_id=body.category_id,
            amount=body.amount,
            currency=body.currency,
            occurred_on=body.occurred_on,
            description=body.description,
            reference=body.reference,
            actor=principal,
            income_type=body.income_type,
            vehicle_id=body.vehicle_id,
        ),
        uow=uow,
    )
    return _income_response(dto)


@school_finance_router.post(
    "/income/{income_id}/void",
    response_model=IncomeResponse,
    status_code=status.HTTP_200_OK,
    summary="Void an income record",
)
async def void_income(
    income_id: str,
    body: VoidLedgerEntryRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.income.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> IncomeResponse:
    dto = await service.void_income(
        VoidIncomeCommand(income_id=income_id, reason=body.reason, actor=principal), uow=uow
    )
    return _income_response(dto)


@school_finance_router.get(
    "/expenses",
    response_model=OffsetPageResponse[ExpenseResponse],
    status_code=status.HTTP_200_OK,
    summary="List organization expenses",
)
async def list_expenses(
    principal: Principal = Depends(
        require_permission(Permission("school_erp.expenses.list"))
    ),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    page_request: OffsetPageRequest = Depends(get_offset_page_request),
    sort: list[SortSpec] = Depends(get_sort_params),
    filters: list[FilterCondition] = Depends(get_filter_conditions),
    search: str | None = Depends(get_search_query),
) -> OffsetPageResponse[ExpenseResponse]:
    async with uow:
        page = await uow.expenses.list_page(
            page_request, filters=filters, sort=sort, search=search
        )
    from raad.modules.school_erp.application.queries import expense_to_dto

    return to_offset_page_response(page, lambda e: _expense_response(expense_to_dto(e)))


@school_finance_router.post(
    "/expenses",
    response_model=ExpenseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record an organization expense",
    description=(
        "Optionally attributed to one vehicle (`vehicle_id`), which is what makes per-bus cost "
        "reporting possible alongside per-bus revenue."
    ),
)
async def record_expense(
    body: RecordExpenseRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.expenses.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> ExpenseResponse:
    dto = await service.record_expense(
        RecordExpenseCommand(
            organization_id=_resolve_organization_id(principal, body.organization_id),
            category_id=body.category_id,
            amount=body.amount,
            currency=body.currency,
            occurred_on=body.occurred_on,
            description=body.description,
            reference=body.reference,
            vehicle_id=body.vehicle_id,
            actor=principal,
        ),
        uow=uow,
    )
    return _expense_response(dto)


@school_finance_router.patch(
    "/expenses/{expense_id}",
    response_model=ExpenseResponse,
    status_code=status.HTTP_200_OK,
    summary="Update an expense record",
)
async def update_expense(
    expense_id: str,
    body: RecordExpenseRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.expenses.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> ExpenseResponse:
    dto = await service.update_expense(
        UpdateExpenseCommand(
            expense_id=expense_id,
            category_id=body.category_id,
            amount=body.amount,
            currency=body.currency,
            occurred_on=body.occurred_on,
            description=body.description,
            reference=body.reference,
            vehicle_id=body.vehicle_id,
            actor=principal,
        ),
        uow=uow,
    )
    return _expense_response(dto)


@school_finance_router.post(
    "/expenses/{expense_id}/void",
    response_model=ExpenseResponse,
    status_code=status.HTTP_200_OK,
    summary="Void an expense record",
)
async def void_expense(
    expense_id: str,
    body: VoidLedgerEntryRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.expenses.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> ExpenseResponse:
    dto = await service.void_expense(
        VoidExpenseCommand(expense_id=expense_id, reason=body.reason, actor=principal),
        uow=uow,
    )
    return _expense_response(dto)


# ============================================================================================
# Read models / dashboards
# ============================================================================================


@school_finance_router.get(
    "/summary",
    response_model=FinanceSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Organization finance KPI summary",
    description=(
        "Billed, collected and outstanding across student invoices. Omit `period` for all-time "
        "(what an outstanding-balance view needs); supply `YYYY-MM` for one month."
    ),
)
async def get_finance_summary(
    period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.reports.read"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> FinanceSummaryResponse:
    dto = await service.get_finance_summary(period=period, uow=uow)
    return FinanceSummaryResponse(**dto.__dict__)


@school_finance_router.get(
    "/vehicles",
    response_model=list[VehicleFinanceResponse],
    status_code=status.HTTP_200_OK,
    summary="Vehicle financial overview",
    description=(
        "Per bus, for a window: student income, daily income, other income, total income, "
        "attributed expenses and net, plus billed/outstanding to the bus's students. Use "
        "`start`/`end` (inclusive), or `period` for one month; neither means all time. A "
        "`vehicle_id` of `null` holds student money from invoices generated before the student "
        "had a bus."
    ),
)
async def get_vehicle_financial_overview(
    period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.reports.read"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> list[VehicleFinanceResponse]:
    dtos = await service.get_vehicle_financial_overview(
        period=period, start=start, end=end, uow=uow
    )
    return [VehicleFinanceResponse(**dto.__dict__) for dto in dtos]


@school_finance_router.get(
    "/vehicles/{vehicle_id}/invoices",
    response_model=list[StudentInvoiceResponse],
    status_code=status.HTTP_200_OK,
    summary="Student invoices for one bus (backs the printable bus report)",
)
async def list_vehicle_invoices(
    vehicle_id: str,
    period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.reports.read"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> list[StudentInvoiceResponse]:
    dtos = await service.list_invoices_for_vehicle(
        vehicle_id=vehicle_id, period=period, uow=uow
    )
    return [_invoice_response(dto) for dto in dtos]


@school_finance_router.get(
    "/students/{student_id}/invoices",
    response_model=list[StudentInvoiceResponse],
    status_code=status.HTTP_200_OK,
    summary="One student's invoice history",
)
async def list_student_invoice_history(
    student_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.student_invoices.list"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> list[StudentInvoiceResponse]:
    dtos = await service.list_invoices_for_student(student_id=student_id, uow=uow)
    return [_invoice_response(dto) for dto in dtos]


@school_finance_router.get(
    "/profit-and-loss",
    response_model=ProfitAndLossResponse,
    status_code=status.HTTP_200_OK,
    summary="Profit & loss for a date range",
    description=(
        "Derived from actual recorded transactions only. Student revenue (collected payments) "
        "and other income are reported as separate lines so transport revenue stays "
        "distinguishable, and so a fee mistakenly recorded twice is visible rather than hidden."
    ),
)
async def get_profit_and_loss(
    start: date = Query(...),
    end: date = Query(...),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.reports.read"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> ProfitAndLossResponse:
    dto = await service.get_profit_and_loss(start=start, end=end, uow=uow)
    return ProfitAndLossResponse(**dto.__dict__)


# ==============================================================================================
# ParentBillingProfile / ParentInvoice — real aggregates (ADR-0042, 2026-09-11, supersedes
# ADR-0041 §1's grouped-read-model routes)
# ==============================================================================================
#
# New permission namespace (`school_erp.parent_billing_profiles.*`/`.parent_invoices.*`,
# `a9c73e5f0b8d`): `org_admin` gets list+manage (it is their school's own billing), RAAD staff get
# list-only, `parent` gets neither — the identical role split every other `school_erp.*`
# permission pair already uses. Both Units of Work are resolved explicitly on every route that
# needs a display name — `SchoolErpUnitOfWork` for this module's own aggregates,
# `TransportOpsUnitOfWork` (via `transport_ops.api.deps.get_transport_ops_uow`) purely to resolve
# parent/student names, mirroring every route in this file that predates ADR-0042.


def _parent_financial_summary_response(
    dto: ParentFinancialSummaryDTO,
) -> ParentFinancialSummaryResponse:
    # `dto.children` is a list of `ParentChildFinancialDTO` dataclass instances, not
    # `ParentChildFinancialResponse` — a renderer must coerce what a builder hands it (this
    # codebase's own Permanent Engineering Lesson), so each child is rebuilt explicitly rather
    # than trusting `**dto.__dict__` to already be the right shape one level down.
    return ParentFinancialSummaryResponse(
        **{
            **dto.__dict__,
            "children": [
                ParentChildFinancialResponse(**child.__dict__) for child in dto.children
            ],
        }
    )


@school_finance_router.get(
    "/parents/financial-summaries",
    response_model=list[ParentFinancialSummaryResponse],
    status_code=status.HTTP_200_OK,
    summary="Batch parent financial summaries across multiple parents",
)
async def get_parent_financial_summaries_batch(
    parent_ids: str = Query(..., description="Comma-separated parent IDs"),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_invoices.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[ParentFinancialSummaryResponse]:
    """Batch-fetch family-level financial summaries across multiple parents.

    Resolves family-level balances (total due, paid, outstanding, and per-child status)
    for multiple parents in a single round-trip, eliminating N+1 query waterfalls
    during parent list rendering. Requires `school_erp.parent_invoices.list`.
    """
    ids = [pid.strip() for pid in parent_ids.split(",") if pid.strip()]
    dtos = await service.get_parent_financial_summaries_batch(
        ids, school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
    )
    return [_parent_financial_summary_response(dto) for dto in dtos]


@school_finance_router.get(
    "/parents/{parent_id}/summary",
    response_model=ParentFinancialSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="A parent's family-level financial summary across all their children",
)
async def get_parent_financial_summary(
    parent_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_invoices.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> ParentFinancialSummaryResponse:
    dto = await service.get_parent_financial_summary(
        parent_id, school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
    )
    return _parent_financial_summary_response(dto)


# ---- ParentBillingProfile --------------------------------------------------------------------


def _billing_profile_response(dto: ParentBillingProfileDTO) -> ParentBillingProfileResponse:
    return ParentBillingProfileResponse(**dto.__dict__)


@school_finance_router.get(
    "/parents/{parent_id}/billing-profile",
    response_model=ParentBillingProfileResponse | None,
    status_code=status.HTTP_200_OK,
    summary="A parent's Billing Profile (the actual recurring transportation charge), if any",
)
async def get_parent_billing_profile(
    parent_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_billing_profiles.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> ParentBillingProfileResponse | None:
    dto = await service.get_billing_profile(
        parent_id, school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
    )
    return _billing_profile_response(dto) if dto else None


@school_finance_router.put(
    "/parents/{parent_id}/billing-profile",
    response_model=ParentBillingProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Create or update a parent's Billing Profile (billing account)",
    description=(
        "Whether, from which period, on which due day and in which currency the family is "
        "invoiced (ADR-0048). There is no family fee: each Parent Invoice line is its own "
        "student's fee, set with `PUT /school-finance/students/{student_id}/billing-fee`. "
        "Editing never rewrites an already-generated Parent Invoice."
    ),
)
async def put_parent_billing_profile(
    parent_id: str,
    body: CreateOrUpdateParentBillingProfileRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_billing_profiles.manage"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> ParentBillingProfileResponse:
    organization_id = _resolve_organization_id(principal, body.organization_id)
    dto = await service.create_or_update_billing_profile(
        CreateOrUpdateParentBillingProfileCommand(
            organization_id=organization_id,
            parent_id=parent_id,
            currency=body.currency,
            billing_start_period=body.billing_start_period,
            due_day=body.due_day,
            actor=principal,
        ),
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return _billing_profile_response(dto)


@school_finance_router.patch(
    "/parent-billing-profiles/{billing_profile_id}/status",
    response_model=ParentBillingProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Activate or deactivate a Billing Profile",
    description=(
        "Deactivating stops future monthly generation from picking this family up, without "
        "deleting the profile's own history of what it used to charge — the withdrawn-child/"
        "fee-waiver case."
    ),
)
async def set_parent_billing_profile_status(
    billing_profile_id: str,
    body: SetParentBillingProfileStatusRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_billing_profiles.manage"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> ParentBillingProfileResponse:
    dto = await service.set_billing_profile_status(
        SetParentBillingProfileStatusCommand(
            billing_profile_id=billing_profile_id,
            is_active=body.is_active,
            actor=principal,
        ),
        school_erp_uow=school_erp_uow,
    )
    return _billing_profile_response(dto)


# ---- ParentInvoice -----------------------------------------------------------------------------


def _parent_invoice_summary_response(
    dto: ParentInvoiceSummaryDTO,
) -> ParentInvoiceSummaryResponse:
    return ParentInvoiceSummaryResponse(**dto.__dict__)


def _parent_invoice_detail_response(dto: ParentInvoiceDetailDTO) -> ParentInvoiceDetailResponse:
    return ParentInvoiceDetailResponse(
        **{
            **dto.__dict__,
            "lines": [ParentInvoiceLineResponse(**line.__dict__) for line in dto.lines],
        }
    )


@school_finance_router.get(
    "/parent-invoices/generation-preview",
    response_model=ParentInvoiceGenerationPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="What the monthly run would issue for a period, and who it would leave out",
    description=(
        "Writes nothing. Built by the same plan `POST /parent-invoices/generate` uses: one line "
        "per active child at the child's own fee (ADR-0048), and every family or child left out "
        "with its reason — `no_fee` and `currency_mismatch` need an admin."
    ),
)
async def preview_parent_invoice_generation(
    period: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    organization_id: str | None = Query(default=None),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_invoices.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> ParentInvoiceGenerationPreviewResponse:
    dto = await service.preview_parent_invoice_generation(
        organization_id=_resolve_organization_id(principal, organization_id),
        period=period,
        actor=principal,
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return ParentInvoiceGenerationPreviewResponse(
        organization_id=dto.organization_id,
        period=dto.period,
        families=[
            GenerationFamilyResponse(
                **{
                    **family.__dict__,
                    "lines": [GenerationLineResponse(**line.__dict__) for line in family.lines],
                }
            )
            for family in dto.families
        ],
        skipped=[GenerationSkipResponse(**item.__dict__) for item in dto.skipped],
        totals_by_currency=dto.totals_by_currency,
    )


@school_finance_router.post(
    "/parent-invoices/generate",
    response_model=list[ParentInvoiceDetailResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Generate this period's Parent Invoices for every active Billing Profile",
    description=(
        "The monthly billing run. One line per active child at the child's own fee; the "
        "invoice total is their sum (ADR-0048). Idempotent: a parent already invoiced for the "
        "period is skipped, not double-charged, so re-running a partially-failed batch is safe. "
        "`GET /parent-invoices/generation-preview` shows the same plan without writing it."
    ),
)
async def generate_parent_invoices(
    body: GenerateParentInvoicesRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_invoices.manage"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[ParentInvoiceDetailResponse]:
    organization_id = _resolve_organization_id(principal, body.organization_id)
    dtos = await service.generate_parent_invoices(
        GenerateParentInvoicesCommand(
            organization_id=organization_id, period=body.period, actor=principal
        ),
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return [_parent_invoice_detail_response(dto) for dto in dtos]


@school_finance_router.get(
    "/parent-invoices",
    response_model=OffsetPageResponse[ParentInvoiceSummaryResponse],
    status_code=status.HTTP_200_OK,
    summary="Every Parent Invoice in scope — the primary Finance page listing",
)
async def list_parent_invoices(
    period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    status_filter: str | None = Query(
        default=None, alias="status", pattern="^(unpaid|partial|paid|cancelled)$"
    ),
    parent_id: str | None = Query(default=None),
    vehicle_id: str | None = Query(default=None),
    date_from: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    organization_id: str | None = Query(
        default=None,
        description="Narrows to one organization within the caller's scope (platform staff).",
    ),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_invoices.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
    page_request: OffsetPageRequest = Depends(get_offset_page_request),
) -> OffsetPageResponse[ParentInvoiceSummaryResponse]:
    page = await service.list_parent_invoices(
        page=page_request.page,
        page_size=page_request.page_size,
        period=period,
        status=status_filter,
        parent_id=parent_id,
        vehicle_id=vehicle_id,
        date_from=date_from,
        date_to=date_to,
        organization_id=organization_id,
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return to_offset_page_response(page, _parent_invoice_summary_response)


@school_finance_router.get(
    "/parent-invoices/{invoice_id}",
    response_model=ParentInvoiceDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="One Parent Invoice's own child line items",
)
async def get_parent_invoice_detail(
    invoice_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_invoices.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> ParentInvoiceDetailResponse:
    dto = await service.get_parent_invoice_detail(
        invoice_id, school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
    )
    return _parent_invoice_detail_response(dto)


@school_finance_router.post(
    "/parent-invoices/{invoice_id}/cancel",
    response_model=ParentInvoiceSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Cancel a Parent Invoice (e.g. issued in error)",
    description=(
        "Requires a reason. An invoice that has received payment cannot be cancelled — void its "
        "payments first."
    ),
)
async def cancel_parent_invoice(
    invoice_id: str,
    body: CancelParentInvoiceRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_invoices.manage"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> ParentInvoiceSummaryResponse:
    dto = await service.cancel_parent_invoice(
        CancelParentInvoiceCommand(
            invoice_id=invoice_id, reason=body.reason, actor=principal
        ),
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return _parent_invoice_summary_response(dto)


# ==============================================================================================
# ParentPayment — the payment ledger (ADR-0047, amends ADR-0042 §4)
# ==============================================================================================
#
# `school_erp.parent_payments.{list,manage}` (migration `e5b1c8d2a4f7`): `org_admin` list+manage,
# RAAD staff list only, `parent` nothing — the identical split every other `school_erp.*` pair
# uses.


def parent_payment_response(dto: ParentPaymentDTO) -> ParentPaymentResponse:
    return ParentPaymentResponse(
        **{
            **dto.__dict__,
            "allocations": [
                ParentPaymentAllocationResponse(**allocation.__dict__)
                for allocation in dto.allocations
            ],
        }
    )


@school_finance_router.post(
    "/parent-invoices/bulk-payments",
    response_model=BulkRecordBusPaymentsResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Bulk record payments for all unpaid/partial parent invoices on a bus",
)
async def bulk_record_bus_payments(
    body: BulkRecordBusPaymentsRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_payments.manage"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> BulkRecordBusPaymentsResponse:
    paid_count, total_amount, currency, payments = await service.bulk_record_bus_payments(
        BulkRecordBusPaymentsCommand(
            vehicle_id=body.vehicle_id,
            method=body.method,
            received_on=body.received_on,
            period=body.period,
            reference=body.reference,
            notes=body.notes,
            idempotency_key=body.idempotency_key,
            actor=principal,
        ),
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return BulkRecordBusPaymentsResponse(
        vehicle_id=body.vehicle_id,
        paid_count=paid_count,
        total_amount=f"{total_amount:.2f}",
        currency=currency,
        payments=[parent_payment_response(dto) for dto in payments],
    )


@school_finance_router.post(
    "/parent-invoices/{invoice_id}/payments",
    response_model=ParentPaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record a payment against a Parent Invoice",
    description=(
        "Records money received (method, reference, date) and allocates it to the invoice's "
        "students. Omit `allocations` to split it pro-rata to what each student still owes; to "
        "pay for one student, send only that student. 409 if the invoice is cancelled or already "
        "fully paid; 400 if the currency differs or an allocation exceeds a student's balance."
    ),
)
async def record_parent_payment(
    invoice_id: str,
    body: RecordParentPaymentRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_payments.manage"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> ParentPaymentResponse:
    dto = await service.record_parent_payment(
        RecordParentPaymentCommand(
            invoice_id=invoice_id,
            amount=body.amount,
            currency=body.currency,
            method=body.method,
            received_on=body.received_on,
            reference=body.reference,
            notes=body.notes,
            allocations=(
                tuple(
                    PaymentAllocationRequest(student_id=item.student_id, amount=item.amount)
                    for item in body.allocations
                )
                if body.allocations
                else None
            ),
            idempotency_key=body.idempotency_key,
            actor=principal,
        ),
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return parent_payment_response(dto)


@school_finance_router.get(
    "/parent-invoices/{invoice_id}/payments",
    response_model=list[ParentPaymentResponse],
    status_code=status.HTTP_200_OK,
    summary="Payments recorded against one Parent Invoice, voided ones included",
)
async def list_parent_invoice_payments(
    invoice_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_payments.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[ParentPaymentResponse]:
    dtos = await service.list_invoice_payments(
        invoice_id, school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
    )
    return [parent_payment_response(dto) for dto in dtos]


@school_finance_router.get(
    "/parents/{parent_id}/payments",
    response_model=list[ParentPaymentResponse],
    status_code=status.HTTP_200_OK,
    summary="Every payment a family has made, newest first",
)
async def list_parent_payments(
    parent_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_payments.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[ParentPaymentResponse]:
    dtos = await service.list_parent_payments(
        parent_id, school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
    )
    return [parent_payment_response(dto) for dto in dtos]


@school_finance_router.post(
    "/parent-payments/{payment_id}/void",
    response_model=ParentPaymentResponse,
    status_code=status.HTTP_200_OK,
    summary="Void a payment (reason required) and reverse it on the invoice",
)
async def void_parent_payment(
    payment_id: str,
    body: VoidParentPaymentRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_payments.manage"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> ParentPaymentResponse:
    dto = await service.void_parent_payment(
        VoidParentPaymentCommand(payment_id=payment_id, reason=body.reason, actor=principal),
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return parent_payment_response(dto)


# ==============================================================================================
# Student-level finance and the per-vehicle report (ADR-0047)
# ==============================================================================================


def student_finance_response(dto: StudentFinanceDTO) -> StudentFinanceResponse:
    return StudentFinanceResponse(
        **{
            **dto.__dict__,
            "parents": [StudentParentResponse(**item.__dict__) for item in dto.parents],
            "charges": [StudentChargeResponse(**item.__dict__) for item in dto.charges],
            "payments": [StudentPaymentEntryResponse(**item.__dict__) for item in dto.payments],
            "legacy_invoices": [_invoice_response(item) for item in dto.legacy_invoices],
            "legacy_payments": [_payment_response(item) for item in dto.legacy_payments],
        }
    )


@school_finance_router.get(
    "/students/{student_id}/finance",
    response_model=StudentFinanceResponse,
    status_code=status.HTTP_200_OK,
    summary="One student's financial history: charges, payments and balance",
    description=(
        "The student's own line on every Parent Invoice, the part of each family payment "
        "allocated to them, and the resulting balance. Pre-2026-09-11 per-student invoices are "
        "listed read-only under `legacy_invoices` and never added to the totals."
    ),
)
async def get_student_finance(
    student_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_invoices.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> StudentFinanceResponse:
    dto = await service.get_student_finance(
        student_id, school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
    )
    return student_finance_response(dto)


def _driver_finance_period() -> str:
    today = datetime.now(ZoneInfo("Africa/Mogadishu")).date()
    return today.strftime("%Y-%m")


async def _driver_finance_roster(
    *,
    principal: Principal,
    vehicle_id: str | None,
    self_service: SelfServiceApplicationService,
    service: ParentFinanceApplicationService,
    school_erp_uow: SchoolErpUnitOfWork,
    transport_ops_uow: TransportOpsUnitOfWork,
) -> DriverFinanceRosterResponse:
    if principal.role is not Role.DRIVER:
        raise AuthorizationError("Only drivers can access the driver finance roster.")
    students = await self_service.my_students(
        principal, vehicle_id=vehicle_id, uow=transport_ops_uow
    )
    period = _driver_finance_period()
    rows: list[DriverFinanceStudentResponse] = []
    currency_totals: dict[str, dict[str, Decimal]] = {}
    paid_count = 0
    billable_count = 0
    for student in students:
        assigned_vehicle = student.get("vehicle_id")
        if not assigned_vehicle:
            continue
        finance = await service.get_student_finance(
            student["id"], school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
        )
        charges = [
            charge
            for charge in finance.charges
            if charge.period == period and charge.invoice_status != "cancelled"
        ]
        billed = sum((Decimal(charge.amount) for charge in charges), Decimal("0"))
        paid = sum((Decimal(charge.amount_paid) for charge in charges), Decimal("0"))
        due = sum((Decimal(charge.balance_due) for charge in charges), Decimal("0"))
        currency = charges[0].currency if charges else (
            finance.monthly_fee_currency or finance.currency
        )
        marker = f"DRIVER-PAID:{principal.user_id}:{student['id']}:{period}"
        can_unmark = any(
            payment.period == period
            and payment.reference == marker
            and not payment.is_voided
            for payment in finance.payments
        )
        is_billable = billed > 0
        is_paid = is_billable and due == 0
        if is_billable:
            billable_count += 1
        if is_paid:
            paid_count += 1
        sums = currency_totals.setdefault(
            currency,
            {"billed": Decimal("0"), "paid": Decimal("0"), "due": Decimal("0")},
        )
        sums["billed"] += billed
        sums["paid"] += paid
        sums["due"] += due
        rows.append(
            DriverFinanceStudentResponse(
                student_id=student["id"],
                full_name=student["full_name"],
                vehicle_id=assigned_vehicle,
                vehicle_label=student.get("vehicle_label"),
                parent_name=student.get("parent_name"),
                period=period,
                currency=currency,
                monthly_fee=finance.monthly_fee,
                billed_amount=f"{billed:.2f}",
                paid_amount=f"{paid:.2f}",
                balance_due=f"{due:.2f}",
                invoice_id=charges[0].invoice_id if charges else None,
                is_paid=is_paid,
                can_unmark_paid=can_unmark,
            )
        )
    rows.sort(key=lambda row: row.full_name.casefold())
    count = len(rows)
    return DriverFinanceRosterResponse(
        period=period,
        students=rows,
        totals=DriverFinanceTotalsResponse(
            student_count=count,
            billable_count=billable_count,
            paid_count=paid_count,
            unpaid_count=billable_count - paid_count,
            amounts_by_currency={
                currency: DriverFinanceCurrencyTotalsResponse(
                    billed_amount=f"{values['billed']:.2f}",
                    paid_amount=f"{values['paid']:.2f}",
                    balance_due=f"{values['due']:.2f}",
                )
                for currency, values in currency_totals.items()
            },
        ),
    )


@school_finance_router.get(
    "/driver-roster",
    response_model=DriverFinanceRosterResponse,
    status_code=status.HTTP_200_OK,
    summary="Driver's assigned students and current-period finance",
)
async def get_driver_finance_roster(
    vehicle_id: str | None = Query(default=None),
    principal: Principal = Depends(get_current_user),
    self_service: SelfServiceApplicationService = Depends(get_self_service),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> DriverFinanceRosterResponse:
    return await _driver_finance_roster(
        principal=principal,
        vehicle_id=vehicle_id,
        self_service=self_service,
        service=service,
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )


@school_finance_router.put(
    "/driver-roster/{student_id}/paid",
    response_model=DriverFinanceStudentResponse,
    status_code=status.HTTP_200_OK,
    summary="Record or reverse this driver's current-period student receipt",
)
async def set_driver_student_paid(
    student_id: str,
    body: SetDriverStudentPaidRequest,
    principal: Principal = Depends(get_current_user),
    self_service: SelfServiceApplicationService = Depends(get_self_service),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> DriverFinanceStudentResponse:
    if principal.role is not Role.DRIVER:
        raise AuthorizationError("Only drivers can change the driver finance roster.")
    roster = await self_service.my_students(
        principal, vehicle_id=body.vehicle_id, uow=transport_ops_uow
    )
    if not any(
        item["id"] == student_id and item.get("vehicle_id") == body.vehicle_id
        for item in roster
    ):
        raise AuthorizationError("You can only update finance for a student on your assigned bus.")

    finance = await service.get_student_finance(
        student_id, school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
    )
    period = _driver_finance_period()
    charges = [
        charge
        for charge in finance.charges
        if charge.period == period and charge.invoice_status != "cancelled"
    ]
    if body.paid:
        payable = [charge for charge in charges if Decimal(charge.balance_due) > 0]
        if not charges:
            raise ConflictError("There is no current-period invoice for this student yet.")
        marker = f"DRIVER-PAID:{principal.user_id}:{student_id}:{period}"
        for charge in payable:
            generation = sum(
                1
                for payment in finance.payments
                if payment.invoice_id == charge.invoice_id and payment.reference == marker
            )
            idempotency_key = "driver:" + sha256(
                f"{marker}:{charge.invoice_id}:{generation}".encode("utf-8")
            ).hexdigest()[:56]
            await service.record_parent_payment(
                RecordParentPaymentCommand(
                    invoice_id=charge.invoice_id,
                    amount=charge.balance_due,
                    currency=charge.currency,
                    method="cash",
                    received_on=datetime.now(ZoneInfo("Africa/Mogadishu")).date(),
                    reference=marker,
                    notes="Received and recorded by the student's assigned driver.",
                    allocations=(
                        PaymentAllocationRequest(student_id=student_id, amount=charge.balance_due),
                    ),
                    idempotency_key=idempotency_key,
                    actor=principal,
                ),
                school_erp_uow=school_erp_uow,
                transport_ops_uow=transport_ops_uow,
            )
    else:
        marker = f"DRIVER-PAID:{principal.user_id}:{student_id}:{period}"
        for payment in finance.payments:
            if (
                payment.period == period
                and payment.reference == marker
                and not payment.is_voided
            ):
                await service.void_parent_payment(
                    VoidParentPaymentCommand(
                        payment_id=payment.payment_id,
                        reason="Driver corrected a current-period receipt mark.",
                        actor=principal,
                    ),
                    school_erp_uow=school_erp_uow,
                    transport_ops_uow=transport_ops_uow,
                )

    result = await _driver_finance_roster(
        principal=principal,
        vehicle_id=body.vehicle_id,
        self_service=self_service,
        service=service,
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    row = next((item for item in result.students if item.student_id == student_id), None)
    if row is None:
        raise AuthorizationError("Student is no longer on this bus.")
    return row


@school_finance_router.put(
    "/students/{student_id}/billing-fee",
    response_model=StudentBillingFeeResponse,
    status_code=status.HTTP_200_OK,
    summary="Set a student's own monthly fee",
    description=(
        "Where this student's line on the family's Parent Invoice comes from (ADR-0048). "
        "`0.00` means the student rides free. Future invoices only: an invoice already "
        "generated keeps its frozen line amount."
    ),
)
async def put_student_billing_fee(
    student_id: str,
    body: SetStudentBillingFeeRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_billing_profiles.manage"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> StudentBillingFeeResponse:
    dto = await service.set_student_billing_fee(
        SetStudentBillingFeeCommand(
            student_id=student_id,
            monthly_fee=body.monthly_fee,
            currency=body.currency,
            actor=principal,
        ),
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return StudentBillingFeeResponse(**dto.__dict__)


@school_finance_router.get(
    "/parents/{parent_id}/student-fees",
    response_model=ParentStudentFeesResponse,
    status_code=status.HTTP_200_OK,
    summary="A family's per-student fees and its monthly total",
)
async def get_parent_student_fees(
    parent_id: str,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.parent_billing_profiles.list"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> ParentStudentFeesResponse:
    dto = await service.get_parent_student_fees(
        parent_id, school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow
    )
    return ParentStudentFeesResponse(
        **{
            **dto.__dict__,
            "students": [ParentStudentFeeResponse(**item.__dict__) for item in dto.students],
        }
    )


def vehicle_finance_report_response(dto: VehicleFinanceReportDTO) -> VehicleFinanceReportResponse:
    return VehicleFinanceReportResponse(
        **{
            **dto.__dict__,
            "income_by_student": [
                VehicleStudentIncomeResponse(**item.__dict__) for item in dto.income_by_student
            ],
            "income_by_parent": [
                VehicleParentIncomeResponse(**item.__dict__) for item in dto.income_by_parent
            ],
            "daily_entries": [_IncomeResponse(**item.__dict__) for item in dto.daily_entries],
            "other_entries": [_IncomeResponse(**item.__dict__) for item in dto.other_entries],
            "expense_entries": [
                _ExpenseResponse(**item.__dict__) for item in dto.expense_entries
            ],
        }
    )


@school_finance_router.get(
    "/vehicles/{vehicle_id}/report",
    response_model=VehicleFinanceReportResponse,
    status_code=status.HTTP_200_OK,
    summary="One bus's financial report for a date range",
    description=(
        "Student income (by student and by parent), daily income entries, other income entries, "
        "expenses by category and entry, and net — every figure the sum of the rows listed. "
        "Student money stays on the bus the student rode when the invoice was generated."
    ),
)
async def get_vehicle_finance_report(
    vehicle_id: str,
    start: date = Query(...),
    end: date = Query(...),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.reports.read"))
    ),
    service: ParentFinanceApplicationService = Depends(get_parent_finance_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
    vehicle_service: VehicleApplicationService = Depends(get_vehicle_service),
    fleet_device_uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> VehicleFinanceReportResponse:
    # 404 for a vehicle outside the caller's scope, rather than an all-zero report that would
    # confirm nothing and explain nothing (ADR-0021's 404-over-403 posture).
    await vehicle_service.get_vehicle_by_id(
        GetVehicleByIdQuery(vehicle_id=vehicle_id), uow=fleet_device_uow
    )
    dto = await service.get_vehicle_finance_report(
        vehicle_id,
        start=start,
        end=end,
        school_erp_uow=school_erp_uow,
        transport_ops_uow=transport_ops_uow,
    )
    return vehicle_finance_report_response(dto)


def my_invoices_response(dto: MyInvoicesDTO) -> MyInvoicesResponse:
    """Used by `iam`'s `GET /me/invoices` — built here so the wire shape stays owned by the
    module that owns the data."""
    return MyInvoicesResponse(
        **{
            **dto.__dict__,
            "invoices": [_parent_invoice_detail_response(item) for item in dto.invoices],
            "payments": [parent_payment_response(item) for item in dto.payments],
        }
    )


# ==================================================================================================
# Closed months (ADR-0065)
# ==================================================================================================


# ==================================================================================================
# Payment messages (ADR-0068)
# ==================================================================================================


@school_finance_router.post(
    "/payment-notices",
    response_model=PaymentNoticeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a mobile-money confirmation message",
    description=(
        "Reads the message, finds the one parent who owns the sender's number and, only when the "
        "amount fits what that parent owes, records the payment on their oldest unpaid invoices. "
        "Anything doubtful is kept as `needs_review`. Sending the same message again returns the "
        "first result with `duplicate=true`."
    ),
)
async def submit_payment_notice(
    body: SubmitPaymentNoticeRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.payment_notices.manage"))
    ),
    service: PaymentNoticeApplicationService = Depends(get_payment_notice_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> PaymentNoticeResponse:
    dto = await service.submit(
        text=body.text, source=body.source, actor=principal,
        school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow,
    )
    return PaymentNoticeResponse(**asdict(dto))


@school_finance_router.get(
    "/payment-notices",
    response_model=list[PaymentNoticeResponse],
    summary="List recent payment messages",
)
async def list_payment_notices(
    status_filter: str | None = Query(default=None, alias="status", pattern="^(needs_review|applied|rejected)$"),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.payment_notices.list"))
    ),
    service: PaymentNoticeApplicationService = Depends(get_payment_notice_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> list[PaymentNoticeResponse]:
    items = await service.list_notices(status=status_filter, limit=limit, actor=principal, uow=uow)
    return [PaymentNoticeResponse(**asdict(i)) for i in items]


@school_finance_router.post(
    "/payment-notices/{notice_id}/assign",
    response_model=PaymentNoticeResponse,
    summary="Apply a held message to a parent chosen by a person",
)
async def assign_payment_notice(
    notice_id: str,
    body: AssignPaymentNoticeRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.payment_notices.manage"))
    ),
    service: PaymentNoticeApplicationService = Depends(get_payment_notice_service),
    school_erp_uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
    transport_ops_uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> PaymentNoticeResponse:
    dto = await service.assign_to_parent(
        notice_id=notice_id, parent_id=body.parent_id, actor=principal,
        school_erp_uow=school_erp_uow, transport_ops_uow=transport_ops_uow,
    )
    return PaymentNoticeResponse(**asdict(dto))


@school_finance_router.post(
    "/payment-notices/{notice_id}/reject",
    response_model=PaymentNoticeResponse,
    summary="Mark a held message as not a payment for this school",
)
async def reject_payment_notice(
    notice_id: str,
    body: RejectPaymentNoticeRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.payment_notices.manage"))
    ),
    service: PaymentNoticeApplicationService = Depends(get_payment_notice_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> PaymentNoticeResponse:
    dto = await service.reject(notice_id=notice_id, reason=body.reason, actor=principal, uow=uow)
    return PaymentNoticeResponse(**asdict(dto))


@school_finance_router.get(
    "/closed-periods",
    response_model=list[ClosedPeriodResponse],
    summary="List the months whose books are closed",
)
async def list_closed_periods(
    organization_id: str | None = Query(default=None),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.closed_periods.list"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> list[ClosedPeriodResponse]:
    items = await service.list_closed_periods(
        organization_id=_resolve_organization_id(principal, organization_id),
        actor=principal,
        uow=uow,
    )
    return [ClosedPeriodResponse(period=str(i.period), closed_at=i.closed_at) for i in items]


@school_finance_router.post(
    "/closed-periods",
    response_model=ClosedPeriodResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Close a month's books",
)
async def close_period(
    body: ClosePeriodRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.closed_periods.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> ClosedPeriodResponse:
    item = await service.close_period(
        organization_id=_resolve_organization_id(principal, body.organization_id),
        period=body.period,
        actor=principal,
        uow=uow,
    )
    return ClosedPeriodResponse(period=str(item.period), closed_at=item.closed_at)


@school_finance_router.post(
    "/closed-periods/{period}/reopen",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reopen a closed month",
)
async def reopen_period(
    period: str,
    body: ReopenPeriodRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.closed_periods.manage"))
    ),
    service: SchoolErpApplicationService = Depends(get_school_erp_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> None:
    await service.reopen_period(
        organization_id=_resolve_organization_id(principal, body.organization_id),
        period=period,
        reason=body.reason,
        actor=principal,
        uow=uow,
    )


# ============================================================================================
# Daily-fare buses (ADR-0070)
# ============================================================================================


def _daily_fare_response(dto: DailyFareDTO) -> DailyFareResponse:
    return DailyFareResponse(
        vehicle_id=dto.vehicle_id,
        currency=dto.currency,
        daily_fee=dto.daily_fee,
        weekdays=dto.weekdays,
        effective_from=dto.effective_from,
        ended_on=dto.ended_on,
        upcoming_effective_from=dto.upcoming_rate[0] if dto.upcoming_rate else None,
        upcoming_daily_fee=dto.upcoming_rate[1] if dto.upcoming_rate else None,
        off_days=[OffDayResponse(day=o.day, reason=o.reason, note=o.note) for o in dto.off_days],
    )


def _daily_fare_report_response(dto: DailyFareReportDTO) -> DailyFareReportResponse:
    return DailyFareReportResponse(
        start=dto.start,
        end=dto.end,
        currency=dto.currency,
        expected_amount=dto.expected_amount,
        collected_amount=dto.collected_amount,
        shortfall_amount=dto.shortfall_amount,
        expense_amount=dto.expense_amount,
        net_amount=dto.net_amount,
        missing_days=dto.missing_days,
        vehicles=[
            DailyFareVehicleReportResponse(
                **{k: v for k, v in asdict(v).items() if k != "days"},
                days=[DailyFareDayResponse(**asdict(d)) for d in v.days],
            )
            for v in dto.vehicles
        ],
    )


@school_finance_router.get(
    "/daily-fares/report",
    response_model=DailyFareReportResponse,
    summary="Daily buses: expected against collected, per bus and per day",
)
async def daily_fare_report(
    start: date = Query(),
    end: date = Query(),
    vehicle_id: str | None = Query(default=None),
    include_days: bool = Query(default=False),
    organization_id: str | None = Query(default=None),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.vehicle_daily_fares.list"))
    ),
    service: VehicleDailyFareApplicationService = Depends(get_daily_fare_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> DailyFareReportResponse:
    dto = await service.report(
        organization_id=_resolve_organization_id(principal, organization_id),
        start=start, end=end, vehicle_id=vehicle_id, include_days=include_days,
        actor=principal, uow=uow,
    )
    return _daily_fare_report_response(dto)


@school_finance_router.get(
    "/daily-fares",
    response_model=list[DailyFareResponse],
    summary="List the daily buses and the fare each must collect",
)
async def list_daily_fares(
    organization_id: str | None = Query(default=None),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.vehicle_daily_fares.list"))
    ),
    service: VehicleDailyFareApplicationService = Depends(get_daily_fare_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> list[DailyFareResponse]:
    items = await service.list_fares(
        organization_id=_resolve_organization_id(principal, organization_id),
        actor=principal, uow=uow,
    )
    return [_daily_fare_response(i) for i in items]


@school_finance_router.put(
    "/daily-fares/{vehicle_id}",
    response_model=DailyFareResponse,
    summary="Set a daily bus's fare (applies from the given day; earlier days keep theirs)",
)
async def set_daily_fare(
    vehicle_id: str,
    body: SetDailyFareRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.vehicle_daily_fares.manage"))
    ),
    service: VehicleDailyFareApplicationService = Depends(get_daily_fare_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> DailyFareResponse:
    dto = await service.set_fare(
        organization_id=_resolve_organization_id(principal, body.organization_id),
        vehicle_id=vehicle_id, daily_fee=body.daily_fee, currency=body.currency,
        weekdays=body.weekdays, effective_from=body.effective_from, actor=principal, uow=uow,
    )
    return _daily_fare_response(dto)


@school_finance_router.post(
    "/daily-fares/{vehicle_id}/off-days",
    response_model=DailyFareResponse,
    summary="Mark a day this bus is not expected to collect (breakdown, service, day off)",
)
async def mark_daily_fare_off_day(
    vehicle_id: str,
    body: MarkOffDayRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.vehicle_daily_fares.manage"))
    ),
    service: VehicleDailyFareApplicationService = Depends(get_daily_fare_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> DailyFareResponse:
    dto = await service.mark_off_day(
        organization_id=_resolve_organization_id(principal, body.organization_id),
        vehicle_id=vehicle_id, day=body.day, reason=body.reason, note=body.note,
        actor=principal, uow=uow,
    )
    return _daily_fare_response(dto)


@school_finance_router.delete(
    "/daily-fares/{vehicle_id}/off-days/{day}",
    response_model=DailyFareResponse,
    summary="Make a day expected again",
)
async def clear_daily_fare_off_day(
    vehicle_id: str,
    day: date,
    organization_id: str | None = Query(default=None),
    principal: Principal = Depends(
        require_permission(Permission("school_erp.vehicle_daily_fares.manage"))
    ),
    service: VehicleDailyFareApplicationService = Depends(get_daily_fare_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> DailyFareResponse:
    dto = await service.clear_off_day(
        organization_id=_resolve_organization_id(principal, organization_id),
        vehicle_id=vehicle_id, day=day, actor=principal, uow=uow,
    )
    return _daily_fare_response(dto)


@school_finance_router.post(
    "/daily-fares/{vehicle_id}/stop",
    response_model=DailyFareResponse,
    summary="Stop expecting a fare after a given day",
)
async def stop_daily_fare(
    vehicle_id: str,
    body: StopDailyFareRequest,
    principal: Principal = Depends(
        require_permission(Permission("school_erp.vehicle_daily_fares.manage"))
    ),
    service: VehicleDailyFareApplicationService = Depends(get_daily_fare_service),
    uow: SchoolErpUnitOfWork = Depends(get_school_erp_uow),
) -> DailyFareResponse:
    dto = await service.stop_fare(
        organization_id=_resolve_organization_id(principal, body.organization_id),
        vehicle_id=vehicle_id, ends_on=body.ends_on, actor=principal, uow=uow,
    )
    return _daily_fare_response(dto)
