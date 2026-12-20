"""ADR-0070: a vehicle has a type and exactly one service mode; existing vehicles keep working."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from raad.core.time.clock import Clock
from raad.modules.fleet_device.domain.entities import Vehicle
from raad.modules.fleet_device.domain.value_objects import (
    OrganizationId,
    VehicleId,
    VehicleServiceMode,
    VehicleType,
)


class _Clock(Clock):
    def now(self) -> datetime:
        return datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)


def _register(**kwargs) -> Vehicle:
    return Vehicle.register(
        id=VehicleId("01J8Z3K9G6X8YV5T4N2RVEH001"),
        organization_id=OrganizationId("01J8Z3K9G6X8YV5T4N2R7QW3MD"),
        plate_no="T-100", clock=_Clock(), **kwargs,
    )


class VehicleTypeTests(unittest.TestCase):
    def test_default_is_a_monthly_school_bus(self) -> None:
        vehicle = _register()
        self.assertEqual(vehicle.vehicle_type, VehicleType.SCHOOL_BUS)
        self.assertEqual(vehicle.service_mode, VehicleServiceMode.MONTHLY_STUDENTS)

    def test_registered_event_carries_type_and_mode(self) -> None:
        vehicle = _register(vehicle_type=VehicleType.VAN, service_mode=VehicleServiceMode.DAILY_FARE)
        payload = vehicle.pull_domain_events()[0].payload
        self.assertEqual((payload["vehicle_type"], payload["service_mode"]), ("van", "daily_fare"))

    def test_update_changes_mode_and_leaves_the_rest(self) -> None:
        vehicle = _register(capacity=30)
        vehicle.pull_domain_events()
        vehicle.update_details(
            plate_no=None, label=None, capacity=None, update_label=False, update_capacity=False,
            clock=_Clock(), service_mode=VehicleServiceMode.DAILY_FARE,
        )
        self.assertEqual(vehicle.service_mode, VehicleServiceMode.DAILY_FARE)
        self.assertEqual((vehicle.plate_no, vehicle.capacity), ("T-100", 30))
        self.assertEqual(len(vehicle.pull_domain_events()), 1)

    def test_unchanged_update_records_nothing(self) -> None:
        vehicle = _register()
        vehicle.pull_domain_events()
        vehicle.update_details(
            plate_no=None, label=None, capacity=None, update_label=False, update_capacity=False,
            clock=_Clock(), vehicle_type=VehicleType.SCHOOL_BUS,
        )
        self.assertEqual(vehicle.pull_domain_events(), [])


if __name__ == "__main__":
    unittest.main()
