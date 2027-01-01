"""ADR-0070: daily-fare buses — what is expected, what arrived, and what is missing."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone
from decimal import Decimal

from raad.core.errors.exceptions import (
    ConflictError,
    DomainError,
    NotFoundError,
    RuleViolationError,
)
from raad.modules.school_erp.application.commands import (
    RecordExpenseCommand,
    RecordIncomeCommand,
    UpdateIncomeCommand,
    VoidIncomeCommand,
)
from raad.modules.school_erp.application.daily_fares import VehicleDailyFareApplicationService
from raad.modules.school_erp.application.ports import VehicleServicePort
from raad.modules.school_erp.domain.entities import ClosedPeriod
from raad.modules.school_erp.domain.value_objects import BillingPeriod, OrganizationId
from test_school_erp_application import (
    ORG,
    FakeSchoolErpUnitOfWork,
    FixedClock,
    SequentialIdGenerator,
    make_service,
    org_admin,
)

BUS = "01J8Z3K9G6X8YV5T4N2RBUS001"
OTHER_BUS = "01J8Z3K9G6X8YV5T4N2RBUS002"
# Wednesday 2026-09-16 is "today"; Sept 1 2026 is a Tuesday.
TODAY = datetime(2026, 9, 16, 8, 0, tzinfo=timezone.utc)
MON_TO_SAT = [0, 1, 2, 3, 4, 5]


class _Vehicles(VehicleServicePort):
    def __init__(self) -> None:
        self.modes = {BUS: "daily_fare", OTHER_BUS: "monthly_students"}

    async def service_mode(self, *, organization_id, vehicle_id):
        return self.modes.get(vehicle_id)


class DailyFareTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.clock = FixedClock(TODAY)
        self.vehicles = _Vehicles()
        self.service = VehicleDailyFareApplicationService(
            clock=self.clock, id_generator=SequentialIdGenerator(),
            vehicles=self.vehicles,
        )
        self.erp = make_service()
        self.uow = FakeSchoolErpUnitOfWork()
        self.actor = org_admin()

    async def _fare(self, fee="10.00", start=date(2026, 9, 1), weekdays=None):
        return await self.service.set_fare(
            organization_id=ORG, vehicle_id=BUS, daily_fee=fee, currency="USD",
            weekdays=MON_TO_SAT if weekdays is None else weekdays, effective_from=start, actor=self.actor, uow=self.uow,
        )

    async def _collect(self, day: date, amount: str, vehicle=BUS):
        return await self.erp.record_income(
            RecordIncomeCommand(
                organization_id=ORG, category_id=None, amount=amount, currency="USD",
                occurred_on=day, description=None, reference=None, actor=self.actor,
                income_type="daily_vehicle", vehicle_id=vehicle,
            ),
            uow=self.uow,
        )

    async def _report(self, start=date(2026, 9, 1), end=date(2026, 9, 16), days=True):
        report = await self.service.report(
            organization_id=ORG, start=start, end=end, vehicle_id=None, include_days=days,
            actor=self.actor, uow=self.uow,
        )
        return report, (report.vehicles[0] if report.vehicles else None)

    async def test_only_a_daily_fare_bus_can_have_a_fare(self) -> None:
        with self.assertRaises(ConflictError):
            await self.service.set_fare(
                organization_id=ORG, vehicle_id=OTHER_BUS, daily_fee="10", currency="USD",
                weekdays=MON_TO_SAT, effective_from=date(2026, 9, 1), actor=self.actor, uow=self.uow,
            )
        with self.assertRaises(NotFoundError):
            await self.service.set_fare(
                organization_id=ORG, vehicle_id="01J8Z3K9G6X8YV5T4N2RNOBUS1", daily_fee="10",
                currency="USD", weekdays=MON_TO_SAT, effective_from=date(2026, 9, 1),
                actor=self.actor, uow=self.uow,
            )

    async def test_fare_must_be_positive_with_a_working_day(self) -> None:
        with self.assertRaises(DomainError):
            await self._fare(fee="0")
        with self.assertRaises(DomainError):
            await self._fare(weekdays=[])
        with self.assertRaises(DomainError):
            await self._fare(weekdays=[7])

    async def test_nothing_collected_means_every_working_day_is_missing(self) -> None:
        await self._fare()
        report, bus = await self._report()
        # Sept 1..16 (Tue..Wed) has 2 Sundays (6th, 13th): 14 working days, up to today.
        self.assertEqual(bus.expected_days, 14)
        self.assertEqual(report.expected_amount, "140.00")
        self.assertEqual(report.collected_amount, "0.00")
        self.assertEqual(report.shortfall_amount, "140.00")
        self.assertEqual(bus.missing_days, 14)
        sunday = next(d for d in bus.days if d.day == date(2026, 9, 6))
        self.assertEqual(sunday.status, "not_scheduled")

    async def test_collected_partial_and_missing_are_told_apart(self) -> None:
        await self._fare()
        await self._collect(date(2026, 9, 1), "10.00")
        await self._collect(date(2026, 9, 2), "4.00")
        _, bus = await self._report()
        status = {d.day: d.status for d in bus.days}
        self.assertEqual(status[date(2026, 9, 1)], "collected")
        self.assertEqual(status[date(2026, 9, 2)], "partial")
        self.assertEqual(status[date(2026, 9, 3)], "missing")
        self.assertEqual((bus.collected_days, bus.partial_days, bus.missing_days), (1, 1, 12))
        self.assertEqual(bus.shortfall_amount, "126.00")

    async def test_an_overpaid_day_never_hides_a_missed_one(self) -> None:
        await self._fare()
        await self._collect(date(2026, 9, 1), "50.00")  # five days' worth on one day
        report, bus = await self._report()
        self.assertEqual(bus.collected_amount, "50.00")
        # 13 other working days still owe 10.00 each.
        self.assertEqual(bus.shortfall_amount, "130.00")
        self.assertEqual(report.shortfall_amount, "130.00")

    async def test_off_days_are_not_expected_and_school_closures_do_not_apply(self) -> None:
        await self._fare()
        await self.service.mark_off_day(
            organization_id=ORG, vehicle_id=BUS, day=date(2026, 9, 3), reason="technical",
            note="Brake repair", actor=self.actor, uow=self.uow,
        )
        report, bus = await self._report()
        status = {d.day: d for d in bus.days}
        self.assertEqual(status[date(2026, 9, 3)].status, "off")
        self.assertEqual(status[date(2026, 9, 3)].off_reason, "technical")
        # 4 September could be a school holiday; a daily bus is still expected to run.
        self.assertEqual(status[date(2026, 9, 4)].status, "missing")
        self.assertEqual((bus.off_days, bus.expected_days), (1, 13))
        self.assertEqual(report.expected_amount, "130.00")

    async def test_clearing_an_off_day_makes_it_expected_again(self) -> None:
        await self._fare()
        await self.service.mark_off_day(
            organization_id=ORG, vehicle_id=BUS, day=date(2026, 9, 3), reason="holiday",
            note=None, actor=self.actor, uow=self.uow,
        )
        await self.service.clear_off_day(
            organization_id=ORG, vehicle_id=BUS, day=date(2026, 9, 3), actor=self.actor, uow=self.uow
        )
        _, bus = await self._report()
        self.assertEqual(bus.expected_days, 14)

    async def test_a_changed_fare_leaves_earlier_days_alone(self) -> None:
        await self._fare("10.00")
        await self._fare("15.00", start=date(2026, 9, 10))
        _, bus = await self._report()
        status = {d.day: d for d in bus.days}
        self.assertEqual(status[date(2026, 9, 9)].expected, "10.00")
        self.assertEqual(status[date(2026, 9, 10)].expected, "15.00")
        # 8 working days before the 10th (1-5,7,8,9) at 10.00 and 6 from the 10th at 15.00.
        self.assertEqual(bus.expected_amount, "170.00")

    async def test_future_days_are_not_yet_expected(self) -> None:
        await self._fare()
        _, bus = await self._report(end=date(2026, 9, 20))
        self.assertEqual(bus.expected_days, 14)
        self.assertEqual({d.status for d in bus.days if d.day > date(2026, 9, 16)}, {"upcoming"})

    async def test_stopping_ends_the_expectation(self) -> None:
        await self._fare()
        await self.service.stop_fare(
            organization_id=ORG, vehicle_id=BUS, ends_on=date(2026, 9, 5), actor=self.actor,
            uow=self.uow,
        )
        _, bus = await self._report()
        self.assertEqual(bus.expected_days, 5)

    async def test_collections_for_another_bus_do_not_count(self) -> None:
        await self._fare()
        await self._collect(date(2026, 9, 1), "10.00", vehicle=OTHER_BUS)
        _, bus = await self._report()
        self.assertEqual(bus.collected_amount, "0.00")

    async def test_a_closed_month_refuses_changes(self) -> None:
        await self._fare()
        self.uow.closed_periods.items.append(
            ClosedPeriod(
                id="01J8Z3K9G6X8YV5T4N2RCLOSED", organization_id=OrganizationId(ORG),
                period=BillingPeriod("2026-08"), closed_at=TODAY,
            )
        )
        # A fare starting in August would rewrite a closed month.
        with self.assertRaises(ConflictError):
            await self._fare(start=date(2026, 8, 20))
        with self.assertRaises(ConflictError):
            await self.service.mark_off_day(
                organization_id=ORG, vehicle_id=BUS, day=date(2026, 8, 20), reason="other",
                note=None, actor=self.actor, uow=self.uow,
            )

    async def _correct(self, income_id: str, day: date, amount: str) -> None:
        await self.erp.update_income(
            UpdateIncomeCommand(
                income_id=income_id, category_id=None, amount=amount, currency="USD",
                occurred_on=day, description=None, reference=None, actor=self.actor,
                income_type="daily_vehicle", vehicle_id=BUS,
            ),
            uow=self.uow,
        )

    async def _undo(self, income_id: str) -> None:
        await self.erp.void_income(
            VoidIncomeCommand(income_id=income_id, reason="Entered by mistake", actor=self.actor),
            uow=self.uow,
        )

    async def test_an_undone_collection_makes_the_day_missing_again(self) -> None:
        await self._fare()
        day = date(2026, 9, 14)
        income = await self._collect(day, "10.00")
        await self._undo(income.id)
        _, row = await self._report(start=day, end=day)
        self.assertEqual((row.days[0].status, row.collected_amount), ("missing", "0.00"))
        self.assertEqual(row.shortfall_amount, "10.00")
        with self.assertRaises(RuleViolationError):  # an undone entry cannot be edited back
            await self._correct(income.id, day, "10.00")
        await self._collect(day, "10.00")  # the right amount can be entered afresh
        _, row = await self._report(start=day, end=day)
        self.assertEqual((row.days[0].status, row.collected_amount), ("collected", "10.00"))

    async def test_a_corrected_collection_moves_the_report(self) -> None:
        await self._fare()
        income = await self._collect(date(2026, 9, 14), "100.00")
        await self._correct(income.id, date(2026, 9, 15), "4.00")
        _, row = await self._report(start=date(2026, 9, 14), end=date(2026, 9, 15))
        self.assertEqual([d.status for d in row.days], ["missing", "partial"])
        self.assertEqual(row.collected_amount, "4.00")

    async def test_a_closed_month_refuses_correcting_or_undoing(self) -> None:
        income = await self._collect(date(2026, 8, 20), "10.00")
        self.uow.closed_periods.items.append(
            ClosedPeriod(
                id="01J8Z3K9G6X8YV5T4N2RCLOSED", organization_id=OrganizationId(ORG),
                period=BillingPeriod("2026-08"), closed_at=TODAY,
            )
        )
        with self.assertRaises(ConflictError):
            await self._undo(income.id)
        with self.assertRaises(ConflictError):  # nor moved out of it
            await self._correct(income.id, date(2026, 9, 14), "10.00")

    async def _expense(self, day: date, amount: str, vehicle=BUS) -> None:
        await self.erp.record_expense(
            RecordExpenseCommand(
                organization_id=ORG, category_id=None, amount=amount, currency="USD",
                occurred_on=day, description=None, reference=None, vehicle_id=vehicle,
                actor=self.actor,
            ),
            uow=self.uow,
        )

    async def test_report_deducts_the_bus_expenses_to_give_profit(self) -> None:
        await self._fare()
        await self._collect(date(2026, 9, 14), "10.00")
        await self._collect(date(2026, 9, 15), "10.00")
        await self._expense(date(2026, 9, 14), "6.50")
        await self._expense(date(2026, 9, 15), "99.00", vehicle=None)  # fleet-wide: not this bus
        report, row = await self._report(start=date(2026, 9, 14), end=date(2026, 9, 15), days=False)
        self.assertEqual(row.expense_amount, "6.50")
        self.assertEqual(row.net_amount, "13.50")
        self.assertEqual((report.expense_amount, report.net_amount), ("6.50", "13.50"))

    async def test_reminder_lists_missing_days_once_and_skips_today(self) -> None:
        await self._fare()
        await self._collect(date(2026, 9, 14), "10.00")  # Monday: fully collected
        due = await self.service.collect_due_reminders(uow_factory=lambda: self.uow)
        self.assertEqual(len(due), 1)
        reminder = due[0]
        # Lookback is 7 days ending yesterday (Tue 15th): 9th..15th, Sunday 13th is not a working day.
        self.assertEqual(
            reminder.missing_days,
            [date(2026, 9, d) for d in (9, 10, 11, 12, 15)],
        )
        self.assertNotIn(date(2026, 9, 16), reminder.missing_days)
        await self.service.mark_reminded(reminder.fare_id, reminder.through, uow=self.uow)
        again = await self.service.collect_due_reminders(uow_factory=lambda: self.uow)
        self.assertEqual(again, [])

    async def test_reminder_ignores_off_days_only(self) -> None:
        await self._fare()
        for d in (9, 10, 11, 12):
            await self.service.mark_off_day(
                organization_id=ORG, vehicle_id=BUS, day=date(2026, 9, d), reason="holiday",
                note=None, actor=self.actor, uow=self.uow,
            )
        due = await self.service.collect_due_reminders(uow_factory=lambda: self.uow)
        self.assertEqual(due[0].missing_days, [date(2026, 9, 14), date(2026, 9, 15)])

    async def test_report_range_is_bounded(self) -> None:
        with self.assertRaises(DomainError):
            await self._report(start=date(2025, 1, 1), end=date(2026, 9, 1))

    async def test_another_organizations_admin_is_refused(self) -> None:
        other = org_admin("01J8Z3K9G6X8YV5T4N2ROTHERZ")
        with self.assertRaises(Exception):
            await self.service.report(
                organization_id=ORG, start=date(2026, 9, 1), end=date(2026, 9, 2),
                vehicle_id=None, include_days=False, actor=other, uow=self.uow,
            )


if __name__ == "__main__":
    unittest.main()
