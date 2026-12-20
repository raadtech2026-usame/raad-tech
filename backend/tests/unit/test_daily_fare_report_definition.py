"""ADR-0070/0071: the Daily Bus Collection Report builder, driven for real.

The builder had no test of its own, so removing a DTO field (`closed_days`) left it raising
AttributeError in production while every other suite stayed green.
"""

from __future__ import annotations

import unittest
from datetime import date
from types import SimpleNamespace

from raad.core.di.container import Container
from raad.core.di.report_definitions import register_report_definitions
from raad.core.tenancy.principal import Principal, Role
from raad.modules.fleet_device.application.ports import FleetDeviceUnitOfWork
from raad.modules.reporting.application.catalog import ReportCatalog, ReportRequest
from raad.modules.school_erp.application.daily_fares import (
    DailyFareReportDTO,
    DailyFareVehicleReportDTO,
    VehicleDailyFareApplicationService,
)
from raad.modules.school_erp.application.ports import SchoolErpUnitOfWork

BUS_PAID = "01J8Z3K9G6X8YV5T4N2RVEH001"
BUS_BEHIND = "01J8Z3K9G6X8YV5T4N2RVEH002"
BUS_NONE = "01J8Z3K9G6X8YV5T4N2RVEH003"
ADMIN = Principal(user_id="admin-1", role=Role.ORG_ADMIN, org_id="01J8Z3K9G6X8YV5T4N2RORG001")


def _row(vehicle_id: str, expected: str, collected: str, shortfall: str, expense: str, net: str):
    return DailyFareVehicleReportDTO(
        vehicle_id=vehicle_id, currency="USD", expected_amount=expected,
        collected_amount=collected, shortfall_amount=shortfall, expense_amount=expense,
        net_amount=net, expected_days=2, collected_days=1, partial_days=0, missing_days=1,
        off_days=0, days=[],
    )


class _Uow:
    scope = None

    def __init__(self) -> None:
        names = {
            BUS_PAID: SimpleNamespace(id=BUS_PAID, label="Bus A", plate_no="A-1"),
            BUS_BEHIND: SimpleNamespace(id=BUS_BEHIND, label="Bus B", plate_no="B-1"),
            BUS_NONE: SimpleNamespace(id=BUS_NONE, label=None, plate_no="C-1"),
        }

        async def list_by_ids(ids):
            return [names[str(i)] for i in ids if str(i) in names]

        self.vehicles = SimpleNamespace(list_by_ids=list_by_ids)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Service:
    async def report(self, **kwargs):
        rows = [
            _row(BUS_PAID, "20.00", "20.00", "0.00", "5.00", "15.00"),
            _row(BUS_BEHIND, "20.00", "10.00", "10.00", "0.00", "10.00"),
            _row(BUS_NONE, "20.00", "0.00", "20.00", "0.00", "0.00"),
        ]
        wanted = kwargs["vehicle_id"]
        rows = [r for r in rows if wanted in (None, r.vehicle_id)]
        return DailyFareReportDTO(
            start=kwargs["start"], end=kwargs["end"], currency="USD",
            expected_amount="60.00", collected_amount="30.00", shortfall_amount="30.00",
            expense_amount="5.00", net_amount="25.00", missing_days=3, vehicles=rows,
        )


def _build(**request):
    container = Container()
    container.bind_factory(SchoolErpUnitOfWork, lambda: _Uow())
    container.bind_factory(FleetDeviceUnitOfWork, lambda: _Uow())
    container.bind_factory(VehicleDailyFareApplicationService, lambda: _Service())
    catalog = ReportCatalog()
    register_report_definitions(catalog, container)
    definition = catalog.get("org.daily_fares")
    return definition, definition.build(
        ReportRequest(
            principal=ADMIN, organization_id="01J8Z3K9G6X8YV5T4N2RORG001",
            start=date(2026, 12, 1), end=date(2026, 12, 20), **request,
        )
    )


class DailyFareReportDefinitionTests(unittest.IsolatedAsyncioTestCase):
    async def test_lists_every_daily_bus_with_status_expenses_and_profit(self) -> None:
        definition, pending = _build()
        table = await pending
        self.assertIn("status", definition.accepts)
        self.assertEqual(table.headers[1], "Status")
        self.assertEqual([r[0] for r in table.rows], ["Bus A", "Bus B", "C-1"])
        self.assertEqual([r[1] for r in table.rows], ["Paid", "Partial", "Unpaid"])
        self.assertEqual(table.rows[0][-2:], ["5.00", "15.00"])
        self.assertEqual(table.metadata["Profit"], "25.00")

    async def test_status_filter_keeps_only_buses_in_that_state(self) -> None:
        for status, expected in (("paid", ["Bus A"]), ("partial", ["Bus B"]), ("unpaid", ["C-1"])):
            _, pending = _build(status=status)
            table = await pending
            self.assertEqual([r[0] for r in table.rows], expected, status)

    async def test_one_bus_can_be_chosen(self) -> None:
        _, pending = _build(vehicle_id=BUS_BEHIND)
        table = await pending
        self.assertEqual([r[0] for r in table.rows], ["Bus B"])


if __name__ == "__main__":
    unittest.main()
