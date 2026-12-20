"""Cross-module adapter for ADR-0050's bus crew assignments.

`transport_ops` must check that a bus belongs to the same organization as the staff member it
is putting on it, but buses belong to `fleet_device`, and `.claude/rules/backend.md` #3 forbids
reading another module's tables. This adapter asks `fleet_device`'s own application service
instead. It lives in the composition root for the same reason `erp_adapters.py` does: neither
module imports the other.
"""

from __future__ import annotations

from raad.core.di.container import Container
from raad.core.errors.exceptions import DomainError, NotFoundError
from raad.modules.fleet_device.application.ports import FleetDeviceUnitOfWork
from raad.modules.fleet_device.application.queries import GetVehicleByIdQuery
from raad.modules.fleet_device.application.services import VehicleApplicationService
from raad.modules.transport_ops.application.ports import (
    VehicleDirectoryPort,
    VehicleServiceModePort,
    VehicleSummary,
    VehicleSummaryPort,
)


class FleetVehicleDirectoryAdapter(VehicleDirectoryPort):
    """Answers "which organization owns this bus" on an unscoped `fleet_device` Unit of Work.

    Unscoped on purpose: the caller compares the answer with the staff member's organization
    and answers 404 on a mismatch, so a bus in another tenant is indistinguishable from one that
    does not exist. A malformed id is treated the same way.
    """

    def __init__(self, container: Container) -> None:
        self._container = container

    async def organization_of_vehicle(self, vehicle_id: str) -> str | None:
        service: VehicleApplicationService = self._container.resolve(VehicleApplicationService)
        uow: FleetDeviceUnitOfWork = self._container.resolve(FleetDeviceUnitOfWork)
        try:
            vehicle = await service.get_vehicle_by_id(
                GetVehicleByIdQuery(vehicle_id=vehicle_id), uow=uow
            )
        except (NotFoundError, DomainError):
            return None
        return vehicle.organization_id


class FleetVehicleServiceModeAdapter(VehicleServiceModePort):
    """ADR-0070. An unknown or malformed bus is "not daily": the caller's own checks reject it."""

    def __init__(self, container: Container) -> None:
        self._container = container

    async def is_daily_fare(self, vehicle_id: str) -> bool:
        service: VehicleApplicationService = self._container.resolve(VehicleApplicationService)
        uow: FleetDeviceUnitOfWork = self._container.resolve(FleetDeviceUnitOfWork)
        try:
            vehicle = await service.get_vehicle_by_id(
                GetVehicleByIdQuery(vehicle_id=vehicle_id), uow=uow
            )
        except (NotFoundError, DomainError):
            return False
        return vehicle.service_mode == "daily_fare"


class FleetVehicleSummaryAdapter(VehicleSummaryPort):
    """ADR-0061. Unscoped read, then filtered to the caller's organization, so a bus elsewhere
    is simply absent."""

    def __init__(self, container: Container) -> None:
        self._container = container

    async def summaries(
        self, vehicle_ids: list[str], *, organization_id: str
    ) -> dict[str, VehicleSummary]:
        service: VehicleApplicationService = self._container.resolve(VehicleApplicationService)
        result: dict[str, VehicleSummary] = {}
        for vehicle_id in vehicle_ids:
            uow: FleetDeviceUnitOfWork = self._container.resolve(FleetDeviceUnitOfWork)
            try:
                vehicle = await service.get_vehicle_by_id(
                    GetVehicleByIdQuery(vehicle_id=vehicle_id), uow=uow
                )
            except (NotFoundError, DomainError):
                continue
            if vehicle.organization_id == organization_id:
                result[vehicle_id] = VehicleSummary(
                    id=vehicle.id, plate_no=vehicle.plate_no, label=vehicle.label
                )
        return result

    async def organization_summaries(self, *, organization_id: str) -> list[VehicleSummary]:
        """Expose only bus labels/plates for a driver's destination selector, never bus rosters."""
        from raad.modules.fleet_device.application.ports import FleetDeviceUnitOfWork

        uow: FleetDeviceUnitOfWork = self._container.resolve(FleetDeviceUnitOfWork)
        async with uow:
            vehicles = await uow.vehicles.list_all()
        return [
            VehicleSummary(id=str(v.id), plate_no=v.plate_no, label=v.label)
            for v in vehicles
            if str(v.organization_id) == organization_id
        ]
