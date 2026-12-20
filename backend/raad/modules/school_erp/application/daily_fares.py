"""Daily-fare buses (ADR-0070): the fare a bus must collect every working day, and the report that
says how much of it arrived.

A bus is either a monthly-students bus (billed through Parent Invoices) or a daily-fare bus
(`fleet_device.Vehicle.service_mode`). For the second kind this service holds only what is
*expected*; what was *collected* stays an ordinary `Income` row of type `daily_vehicle`, so no
figure exists twice. The report compares the two, per bus and per day.

A day is expected when a fare is in force, its weekday is a working day, the bus is not marked off,
and the organization is not closed. A day that is expected and not (fully) collected is shown as
missing: it is never silently dropped.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from raad.core.errors.exceptions import ConflictError, DomainError, NotFoundError
from raad.core.ids.generator import IdGenerator
from raad.core.tenancy.principal import Principal
from raad.core.time.clock import Clock
from raad.modules.school_erp.application.ports import (
    OperatingDaysPort,
    SchoolErpUnitOfWork,
    VehicleServicePort,
)
from raad.modules.school_erp.application.services import (
    _decimal,
    _enforce_own_organization,
    _ensure_open,
    _ensure_single_currency,
)
from raad.modules.school_erp.domain.entities import VehicleDailyFare
from raad.modules.school_erp.domain.value_objects import Money, OrganizationId, VehicleId

_ZERO = Decimal("0.00")
_MAX_REPORT_DAYS = 366
_DEFAULT_CURRENCY = "USD"


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


@dataclass(frozen=True)
class OffDayDTO:
    day: date
    reason: str
    note: str | None


@dataclass(frozen=True)
class DailyFareDTO:
    vehicle_id: str
    currency: str
    daily_fee: str | None  # the fare in force today; None before the first fare starts
    weekdays: list[int]
    effective_from: date | None
    ended_on: date | None
    upcoming_rate: tuple[date, str] | None
    off_days: list[OffDayDTO]


@dataclass(frozen=True)
class DailyFareDayDTO:
    day: date
    #: `collected`, `partial`, `missing`, `off`, `closed`, `not_scheduled`, `upcoming`.
    status: str
    expected: str
    collected: str
    off_reason: str | None = None


@dataclass(frozen=True)
class DailyFareVehicleReportDTO:
    vehicle_id: str
    currency: str
    expected_amount: str
    collected_amount: str
    #: Sum of each day's own shortfall, so one over-collected day never hides a missed one.
    shortfall_amount: str
    expected_days: int
    collected_days: int
    partial_days: int
    missing_days: int
    off_days: int
    closed_days: int
    days: list[DailyFareDayDTO] = field(default_factory=list)


@dataclass(frozen=True)
class DailyFareReportDTO:
    start: date
    end: date
    currency: str | None
    expected_amount: str
    collected_amount: str
    shortfall_amount: str
    missing_days: int
    vehicles: list[DailyFareVehicleReportDTO]


class VehicleDailyFareApplicationService:
    def __init__(
        self,
        *,
        clock: Clock,
        id_generator: IdGenerator,
        operating_days: OperatingDaysPort,
        vehicles: VehicleServicePort,
    ) -> None:
        self._clock = clock
        self._id_generator = id_generator
        self._operating_days = operating_days
        self._vehicles = vehicles

    # ---- writes ---------------------------------------------------------------------------

    async def set_fare(
        self, *, organization_id: str, vehicle_id: str, daily_fee: str, currency: str,
        weekdays: list[int], effective_from: date, actor: Principal, uow: SchoolErpUnitOfWork,
    ) -> DailyFareDTO:
        """Starts a daily fare, or changes it from `effective_from` on. Earlier days keep the
        fare they had."""
        _enforce_own_organization(actor=actor, organization_id=organization_id)
        await self._require_daily_bus(organization_id, vehicle_id)
        fee = Money(amount=_decimal(daily_fee, field="daily_fee"), currency=currency)
        async with uow:
            await self._ensure_not_closed_from(uow, organization_id, effective_from)
            fare = await uow.vehicle_daily_fares.get_by_vehicle(VehicleId(vehicle_id))
            if fare is None:
                fare = VehicleDailyFare.open(
                    id=self._id_generator.new_id(),
                    organization_id=OrganizationId(organization_id),
                    vehicle_id=VehicleId(vehicle_id),
                    daily_fee=fee, weekdays=weekdays, effective_from=effective_from,
                    clock=self._clock, actor_id=actor.user_id,
                )
                uow.vehicle_daily_fares.add(fare)
            else:
                fare.set_rate(
                    daily_fee=fee, weekdays=weekdays, effective_from=effective_from,
                    clock=self._clock, actor_id=actor.user_id,
                )
            uow.record_events(fare.pull_domain_events())
            await uow.commit()
            return self._dto(fare)

    async def mark_off_day(
        self, *, organization_id: str, vehicle_id: str, day: date, reason: str,
        note: str | None, actor: Principal, uow: SchoolErpUnitOfWork,
    ) -> DailyFareDTO:
        _enforce_own_organization(actor=actor, organization_id=organization_id)
        async with uow:
            await _ensure_open(uow, organization_id, day)
            fare = await self._get(uow, vehicle_id)
            fare.mark_off(
                day=day, reason=reason, note=note, clock=self._clock, actor_id=actor.user_id
            )
            uow.record_events(fare.pull_domain_events())
            await uow.commit()
            return self._dto(fare)

    async def clear_off_day(
        self, *, organization_id: str, vehicle_id: str, day: date, actor: Principal,
        uow: SchoolErpUnitOfWork,
    ) -> DailyFareDTO:
        _enforce_own_organization(actor=actor, organization_id=organization_id)
        async with uow:
            await _ensure_open(uow, organization_id, day)
            fare = await self._get(uow, vehicle_id)
            fare.clear_off(day=day, clock=self._clock, actor_id=actor.user_id)
            uow.record_events(fare.pull_domain_events())
            await uow.commit()
            return self._dto(fare)

    async def stop_fare(
        self, *, organization_id: str, vehicle_id: str, ends_on: date, actor: Principal,
        uow: SchoolErpUnitOfWork,
    ) -> DailyFareDTO:
        _enforce_own_organization(actor=actor, organization_id=organization_id)
        async with uow:
            await self._ensure_not_closed_from(uow, organization_id, ends_on + timedelta(days=1))
            fare = await self._get(uow, vehicle_id)
            fare.stop(ends_on=ends_on, clock=self._clock, actor_id=actor.user_id)
            uow.record_events(fare.pull_domain_events())
            await uow.commit()
            return self._dto(fare)

    # ---- reads ----------------------------------------------------------------------------

    async def get_fare(
        self, *, organization_id: str, vehicle_id: str, actor: Principal,
        uow: SchoolErpUnitOfWork,
    ) -> DailyFareDTO:
        _enforce_own_organization(actor=actor, organization_id=organization_id)
        async with uow:
            return self._dto(await self._get(uow, vehicle_id))

    async def list_fares(
        self, *, organization_id: str, actor: Principal, uow: SchoolErpUnitOfWork
    ) -> list[DailyFareDTO]:
        _enforce_own_organization(actor=actor, organization_id=organization_id)
        async with uow:
            return [
                self._dto(f)
                for f in await uow.vehicle_daily_fares.list_all()
                if str(f.organization_id) == organization_id
            ]

    async def report(
        self, *, organization_id: str, start: date, end: date, vehicle_id: str | None,
        include_days: bool, actor: Principal, uow: SchoolErpUnitOfWork,
    ) -> DailyFareReportDTO:
        """Expected against collected for every daily bus, over `start..end` (days after today
        are not yet expected)."""
        _enforce_own_organization(actor=actor, organization_id=organization_id)
        if end < start:
            raise DomainError("The end date is before the start date")
        if (end - start).days + 1 > _MAX_REPORT_DAYS:
            raise DomainError(f"A report covers at most {_MAX_REPORT_DAYS} days")
        today = self._clock.now().date()
        closed = await self._operating_days.closed_days(
            organization_id=organization_id, start=start, end=end
        )
        async with uow:
            fares = [
                f
                for f in await uow.vehicle_daily_fares.list_all()
                if str(f.organization_id) == organization_id
                and (vehicle_id is None or str(f.vehicle_id) == vehicle_id)
            ]
            collected = await uow.income.daily_totals_between(start=start, end=end)
            income_currencies = await uow.income.daily_currencies_between(start=start, end=end)
        currency = _ensure_single_currency(
            {f.currency for f in fares}, income_currencies, figure="The daily-fare report"
        )
        rows = [
            self._vehicle_report(f, start, end, today, closed, collected, include_days)
            for f in fares
        ]
        return DailyFareReportDTO(
            start=start,
            end=end,
            currency=currency or _DEFAULT_CURRENCY,
            expected_amount=_money(sum((Decimal(r.expected_amount) for r in rows), _ZERO)),
            collected_amount=_money(sum((Decimal(r.collected_amount) for r in rows), _ZERO)),
            shortfall_amount=_money(sum((Decimal(r.shortfall_amount) for r in rows), _ZERO)),
            missing_days=sum(r.missing_days + r.partial_days for r in rows),
            vehicles=rows,
        )

    # ---- helpers --------------------------------------------------------------------------

    @staticmethod
    def _vehicle_report(
        fare: VehicleDailyFare, start: date, end: date, today: date, closed: set[date],
        collected: dict[tuple[str, date], Decimal], include_days: bool,
    ) -> DailyFareVehicleReportDTO:
        vid = str(fare.vehicle_id)
        expected_total = collected_total = shortfall = _ZERO
        expected_days = collected_days = partial = missing = off = closed_n = 0
        days: list[DailyFareDayDTO] = []
        day = start
        while day <= end:
            got = collected.get((vid, day), _ZERO)
            collected_total += got
            if day > today:
                status, expected = "upcoming", _ZERO
            elif day in closed:
                status, expected = "closed", _ZERO
                closed_n += 1
            elif day in fare.off_days:
                status, expected = "off", _ZERO
                off += 1
            else:
                expected = fare.expected_on(day)
                if expected == _ZERO:
                    status = "not_scheduled"
                else:
                    expected_days += 1
                    expected_total += expected
                    shortfall += max(expected - got, _ZERO)
                    if got >= expected:
                        status = "collected"
                        collected_days += 1
                    elif got > _ZERO:
                        status = "partial"
                        partial += 1
                    else:
                        status = "missing"
                        missing += 1
            if include_days:
                off_day = fare.off_days.get(day)
                days.append(
                    DailyFareDayDTO(
                        day=day, status=status, expected=_money(expected), collected=_money(got),
                        off_reason=off_day.reason if off_day else None,
                    )
                )
            day += timedelta(days=1)
        return DailyFareVehicleReportDTO(
            vehicle_id=vid, currency=fare.currency, expected_amount=_money(expected_total),
            collected_amount=_money(collected_total), shortfall_amount=_money(shortfall),
            expected_days=expected_days, collected_days=collected_days, partial_days=partial,
            missing_days=missing, off_days=off, closed_days=closed_n, days=days,
        )

    async def _require_daily_bus(self, organization_id: str, vehicle_id: str) -> None:
        mode = await self._vehicles.service_mode(
            organization_id=organization_id, vehicle_id=vehicle_id
        )
        if mode is None:
            raise NotFoundError("Vehicle not found")
        if mode != "daily_fare":
            raise ConflictError(
                "This vehicle is not a daily-fare bus. Change its service mode to daily fare first."
            )

    async def _get(self, uow: SchoolErpUnitOfWork, vehicle_id: str) -> VehicleDailyFare:
        fare = await uow.vehicle_daily_fares.get_by_vehicle(VehicleId(vehicle_id))
        if fare is None:
            raise NotFoundError("This bus has no daily fare yet")
        return fare

    @staticmethod
    async def _ensure_not_closed_from(
        uow: SchoolErpUnitOfWork, organization_id: str, first_day: date
    ) -> None:
        """A change that takes effect from `first_day` also changes every later day, so no month
        from there on may be closed (ADR-0065)."""
        floor = f"{first_day.year:04d}-{first_day.month:02d}"
        hit = sorted(
            str(i.period)
            for i in await uow.closed_periods.list_closed(OrganizationId(organization_id))
            if str(i.period) >= floor
        )
        if hit:
            raise ConflictError(
                f"The books for {', '.join(hit)} are closed. Reopen the month to change them."
            )

    def _dto(self, fare: VehicleDailyFare) -> DailyFareDTO:
        today = self._clock.now().date()
        current = fare.rate_on(today)
        upcoming = next((r for r in fare.rates if r.effective_from > today), None)
        return DailyFareDTO(
            vehicle_id=str(fare.vehicle_id),
            currency=fare.currency,
            daily_fee=_money(current.daily_fee) if current else None,
            weekdays=list(current.weekdays) if current else [],
            effective_from=current.effective_from if current else None,
            ended_on=fare.ended_on,
            upcoming_rate=(upcoming.effective_from, _money(upcoming.daily_fee)) if upcoming else None,
            off_days=[
                OffDayDTO(o.day, o.reason, o.note)
                for o in sorted(fare.off_days.values(), key=lambda o: o.day)
            ],
        )
