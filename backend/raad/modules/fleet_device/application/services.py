"""Fleet & Device application services (Backend LLD §4.1/§4.3). Thin, orchestration-only
handlers — business rules stay inside the `Vehicle`/`Device`/`DeviceAssignment` aggregates
(`modules/fleet_device/domain`); these services only: resolve/validate pre-conditions, load
aggregates via the repositories bound to `FleetDeviceUnitOfWork`, invoke domain behavior,
record the resulting `DomainEvent`s, commit, and return a DTO — the exact skeleton the LLD's
§4.3 "transaction & event ordering" steps describe, identical to `iam`/`organization`'s
services.

Split into two services by natural API grouping (API Contracts rule #2: `/vehicles` +
`/devices`, both routed to this module) — the same reasoning `organization.application.
services` gives. Assignment use-cases live on `DeviceApplicationService`, matching the LLD
§4.2 skeleton's `DeviceAppService: handle(AssignDeviceToVehicle) / handle(ReassignDevice)`.

**`ChangeVehicleDriver` is deliberately not implemented here.** The LLD §4.2 skeleton lists it
under `DeviceAppService` with the note "NEVER touches device binding (Phase-2 §19)" — but
Phase 2 §19.1 states driver assignment "lives entirely in Transport Operations and is
expressed through trips", and this module owns no driver/trip aggregate to change. The
skeleton line illustrates the decoupling principle (a driver change is a no-op *for this
module*); the actual use-case belongs to `transport_ops` (a later phase). Implementing it
here would require a cross-module reach into trips — forbidden — so it is recorded rather
than built.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from raad.core.errors.exceptions import DomainError, NotFoundError
from raad.core.ids.generator import IdGenerator
from raad.core.pagination import OffsetPage
from raad.core.time.clock import Clock
from raad.core.logging.setup import get_logger
from raad.modules.fleet_device.application.commands import (
    ActivateDeviceCommand,
    ActivateVehicleCommand,
    AllocateDeviceInventoryItemCommand,
    AssignDeviceToVehicleCommand,
    DeactivateVehicleCommand,
    MarkVehicleUnderMaintenanceCommand,
    ReactivateDeviceCommand,
    ReassignDeviceCommand,
    ReceiveDeviceInventoryItemCommand,
    RecordAudioCapabilityCommand,
    RecordAuthKeyHashCommand,
    RecordDeviceSeenCommand,
    RegisterCameraCommand,
    RegisterDeviceCommand,
    RegisterVehicleCommand,
    RetireDeviceCommand,
    SuspendDeviceCommand,
    UnassignDeviceCommand,
    UpdateCameraCommand,
    UpdateDeviceDetailsCommand,
    UpdateVehicleDetailsCommand,
)
from raad.modules.fleet_device.application.ports import (
    CameraSignalReport,
    CameraSignalStatePort,
    FleetDeviceUnitOfWork,
)
from raad.modules.fleet_device.application.queries import (
    DeviceAssignmentDTO,
    DeviceDTO,
    DeviceInventoryItemDTO,
    DeviceStatsDTO,
    GetDeviceByIdQuery,
    GetVehicleByIdQuery,
    ListDevicesQuery,
    ListVehiclesQuery,
    OnlineDeviceAssignmentDTO,
    TrackingStatusDTO,
    VehicleDTO,
    VehicleStatsDTO,
    assignment_to_dto,
    device_to_dto,
    inventory_item_to_dto,
    vehicle_to_dto,
)
from raad.modules.fleet_device.application.validators import (
    ensure_device_has_no_active_assignment,
    ensure_iccid_available,
    ensure_imei_available,
    ensure_inventory_iccid_available,
    ensure_inventory_imei_available,
    ensure_inventory_item_allocatable,
    ensure_inventory_serial_number_available,
    ensure_plate_no_available,
    ensure_same_organization,
    ensure_serial_number_available,
    ensure_terminal_id_available,
    ensure_vehicle_exists,
    ensure_vehicle_has_no_active_device,
)
from raad.modules.fleet_device.domain import events as fleet_events
from raad.modules.fleet_device.domain.entities import (
    Device,
    DeviceAssignment,
    DeviceInventoryItem,
    Vehicle,
)
from raad.modules.fleet_device.domain.value_objects import (
    AssignmentId,
    CameraId,
    DeviceId,
    Iccid,
    Imei,
    InventoryItemId,
    Msisdn,
    OrganizationId,
    SerialNumber,
    TerminalId,
    VehicleId,
    VehicleServiceMode,
    VehicleType,
)

logger = get_logger("raad.fleet_device.application")


def _vehicle_type(value: str | None) -> VehicleType | None:
    if value is None:
        return None
    try:
        return VehicleType(value)
    except ValueError as exc:
        raise DomainError(f"Unknown vehicle type: {value!r}") from exc


def _service_mode(value: str | None) -> VehicleServiceMode | None:
    if value is None:
        return None
    try:
        return VehicleServiceMode(value)
    except ValueError as exc:
        raise DomainError(f"Unknown service mode: {value!r}") from exc


class VehicleApplicationService:
    """Vehicle lifecycle use-cases: register, activate, deactivate, mark-under-maintenance,
    and the `GetVehicleByIdQuery` read path."""

    def __init__(self, *, clock: Clock, id_generator: IdGenerator) -> None:
        self._clock = clock
        self._id_generator = id_generator

    async def register_vehicle(
        self, command: RegisterVehicleCommand, *, uow: FleetDeviceUnitOfWork
    ) -> VehicleDTO:
        async with uow:
            await ensure_plate_no_available(uow, command.plate_no)

            vehicle = Vehicle.register(
                id=VehicleId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                plate_no=command.plate_no,
                label=command.label,
                capacity=command.capacity,
                vehicle_type=_vehicle_type(command.vehicle_type) or VehicleType.SCHOOL_BUS,
                service_mode=_service_mode(command.service_mode)
                or VehicleServiceMode.MONTHLY_STUDENTS,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.vehicles.add(vehicle)
            uow.record_events(vehicle.pull_domain_events())
            await uow.commit()
            return vehicle_to_dto(vehicle)

    async def update_vehicle_details(
        self, command: UpdateVehicleDetailsCommand, *, uow: FleetDeviceUnitOfWork
    ) -> VehicleDTO:
        async with uow:
            vehicle = await self._get_vehicle_or_raise(uow, command.vehicle_id)
            vehicle.update_details(
                plate_no=command.plate_no,
                label=command.label,
                capacity=command.capacity,
                update_label=command.update_label,
                update_capacity=command.update_capacity,
                vehicle_type=_vehicle_type(command.vehicle_type),
                service_mode=_service_mode(command.service_mode),
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(vehicle.pull_domain_events())
            await uow.commit()
            return vehicle_to_dto(vehicle)

    async def activate_vehicle(
        self, command: ActivateVehicleCommand, *, uow: FleetDeviceUnitOfWork
    ) -> VehicleDTO:
        async with uow:
            vehicle = await self._get_vehicle_or_raise(uow, command.vehicle_id)
            vehicle.activate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(vehicle.pull_domain_events())
            await uow.commit()
            return vehicle_to_dto(vehicle)

    async def deactivate_vehicle(
        self, command: DeactivateVehicleCommand, *, uow: FleetDeviceUnitOfWork
    ) -> VehicleDTO:
        async with uow:
            vehicle = await self._get_vehicle_or_raise(uow, command.vehicle_id)
            vehicle.deactivate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(vehicle.pull_domain_events())
            await uow.commit()
            return vehicle_to_dto(vehicle)

    async def mark_vehicle_under_maintenance(
        self, command: MarkVehicleUnderMaintenanceCommand, *, uow: FleetDeviceUnitOfWork
    ) -> VehicleDTO:
        async with uow:
            vehicle = await self._get_vehicle_or_raise(uow, command.vehicle_id)
            vehicle.mark_under_maintenance(
                clock=self._clock, actor_id=command.actor.user_id
            )
            uow.record_events(vehicle.pull_domain_events())
            await uow.commit()
            return vehicle_to_dto(vehicle)

    async def get_vehicle_by_id(
        self, query: GetVehicleByIdQuery, *, uow: FleetDeviceUnitOfWork
    ) -> VehicleDTO:
        """The single-record path only — see `TrackingStatusDTO`'s own docstring for why
        `list_vehicles` deliberately leaves `tracking_status` `None` rather than joining it for
        every row of a page (avoids an N+1 device lookup per page). This is the *only* device-
        derived data an Org Admin session can ever reach (Device Domain Overhaul architecture
        review): a same-module read of this module's own `device_assignments`/`devices` tables
        (not a cross-module reach), never exposing `device_id`/`terminal_id`/any hardware
        identifier — only whether *some* device is actively bound and reporting."""
        async with uow:
            vehicle = await self._get_vehicle_or_raise(uow, query.vehicle_id)
            dto = vehicle_to_dto(vehicle)

            assignment = await uow.device_assignments.active_for_vehicle(vehicle.id)
            if assignment is None:
                return dto

            device = await uow.devices.get(assignment.device_id)
            if device is None:
                return dto

            return replace(
                dto,
                tracking_status=TrackingStatusDTO(last_seen_at=device.last_seen_at),
            )

    async def get_active_device_assignment_for_vehicle(
        self, vehicle_id: str, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceAssignmentDTO | None:
        """ADR-0027 Change 1: resolves "which device is currently assigned to this vehicle" —
        the reverse direction of `DeviceApplicationService.
        get_active_vehicle_assignment_for_device` (ADR-0026). Backs `GET /vehicles/{id}/
        device-assignment`, the read this vehicle-centric operational view (GPS + video from
        one selected vehicle) needs.

        **Deliberately resolves the vehicle first, via the same already-scoped
        `_get_vehicle_or_raise` path `get_vehicle_by_id` above already uses, before ever
        touching `device_assignments`.** `DeviceAssignmentRepository.active_for_vehicle` itself
        applies no tenant/region scope (a real, pre-existing gap recorded in ADR-0027's Context,
        deliberately not fixed here) — every existing caller of that repository method is safe
        only because it's reached through an already-scoped id first, and this method preserves
        that same safety-by-ordering rather than trusting the repository method to scope itself.
        An out-of-scope or nonexistent `vehicle_id` therefore raises `NotFoundError` here, before
        the assignment lookup ever runs.

        Returns `None` (never raises) only for "vehicle exists, in scope, but currently has no
        active device" — the same expected, non-exceptional absence
        `get_active_vehicle_assignment_for_device` already returns `None` for on its own
        symmetric case."""
        async with uow:
            vehicle = await self._get_vehicle_or_raise(uow, vehicle_id)
            assignment = await uow.device_assignments.active_for_vehicle(vehicle.id)
            return assignment_to_dto(assignment) if assignment is not None else None

    async def list_vehicles(
        self, query: ListVehiclesQuery, *, uow: FleetDeviceUnitOfWork
    ) -> OffsetPage[VehicleDTO]:
        """Backs `GET /vehicles`'s paginated/filtered/sorted contract (API Contracts §4.2/§7/
        §8) — pagination/filtering/sorting added under the Tier 2 pagination phase, on top of
        the Backend Stabilization phase's original `list_all`-backed addition (see `domain/
        repositories.py`'s `VehicleRepository.list_all` docstring for why that was previously
        deferred and what unblocked it)."""
        async with uow:
            page = await uow.vehicles.list_page(
                query.page_request,
                sort=query.sort,
                filters=query.filters,
                search=query.search,
            )
            return OffsetPage(
                data=[vehicle_to_dto(v) for v in page.data],
                total=page.total,
                page=page.page,
                page_size=page.page_size,
            )

    async def list_vehicles_by_ids(
        self, vehicle_ids: list[str], *, uow: FleetDeviceUnitOfWork
    ) -> list[VehicleDTO]:
        """ADR-0031 (Fleet Overview read model) — the bulk sibling of `get_vehicle_by_id`, for
        a caller (`tracking.FleetOverviewApplicationService`) that already has a specific set of
        vehicle ids to resolve (the online-device-assignment set) and needs their
        `plate_no`/`label`, never a full paginated listing to filter client-side."""
        async with uow:
            vehicles = await uow.vehicles.list_by_ids([VehicleId(v) for v in vehicle_ids])
            return [vehicle_to_dto(v) for v in vehicles]

    async def get_vehicle_stats(self, *, uow: FleetDeviceUnitOfWork) -> VehicleStatsDTO:
        """ADR-0020: "Total Vehicles" KPI, backing `platform_audit.PlatformStatsApplicationService`."""
        async with uow:
            total = await uow.vehicles.count_total()
            return VehicleStatsDTO(total=total)

    @staticmethod
    async def _get_vehicle_or_raise(
        uow: FleetDeviceUnitOfWork, vehicle_id: str
    ) -> Vehicle:
        vehicle = await uow.vehicles.get(VehicleId(vehicle_id))
        if vehicle is None:
            raise NotFoundError(f"Vehicle {vehicle_id} not found.")
        return vehicle


#: How long an unanswered `0x9003` channel-discovery request waits before it may be sent again
#: (2026-09-17). Ten minutes is far longer than any real `0x1003` reply takes (seconds), so a
#: slow terminal is never double-asked, and short enough that a lost request is retried within
#: one ordinary monitoring glance. Overridden from `WorkerSettings` in `core/di/bootstrap.py`.
DEFAULT_AV_DISCOVERY_RETRY_AFTER = timedelta(minutes=10)


class DeviceApplicationService:
    """Device lifecycle + camera + device↔vehicle assignment use-cases (the LLD §4.2
    `DeviceAppService`), and the `GetDeviceByIdQuery` read path."""

    def __init__(
        self,
        *,
        clock: Clock,
        id_generator: IdGenerator,
        av_attributes_discovery_retry_after: timedelta = DEFAULT_AV_DISCOVERY_RETRY_AFTER,
        camera_signal_states: Callable[[], CameraSignalStatePort | None] | None = None,
    ) -> None:
        """`camera_signal_states` (ADR-0046 §1) is a provider, resolved at call time: the store
        is Redis-backed and bound later in the composition root than this service. Without one,
        every camera's `video_signal` reads `unknown` - the behaviour before ADR-0046."""
        self._clock = clock
        self._id_generator = id_generator
        self._av_attributes_discovery_retry_after = av_attributes_discovery_retry_after
        self._camera_signal_states = camera_signal_states or (lambda: None)

    async def _camera_signal_reports(
        self, device_ids: Sequence[str]
    ) -> dict[str, CameraSignalReport]:
        """Fails open: an unreachable store must never break a device read, it only means the
        camera list is shown as before ADR-0046 (every camera `unknown`)."""
        port = self._camera_signal_states()
        if port is None or not device_ids:
            return {}
        try:
            return await port.get_many(device_ids)
        except Exception as exc:  # noqa: BLE001 - optional read model, see docstring
            logger.warning("camera_signal_state_unavailable", extra={"error": str(exc)})
            return {}

    async def record_video_signal_status(
        self,
        *,
        device_id: str,
        loss_mask: int,
        occlusion_mask: int | None,
        reported_at: datetime,
    ) -> None:
        """ADR-0046 §1: stores the terminal's own latest per-channel video-signal report, which is
        what makes a camera `present` or `absent`. No aggregate changes: this is a live reading of
        the terminal, not a RAAD record."""
        port = self._camera_signal_states()
        if port is None:
            logger.info("camera_signal_state_not_configured", extra={"device_id": device_id})
            return
        await port.save(
            device_id,
            CameraSignalReport(
                loss_mask=loss_mask, occlusion_mask=occlusion_mask, reported_at=reported_at
            ),
        )

    # --- Device lifecycle -------------------------------------------------------------

    async def register_device(
        self, command: RegisterDeviceCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        async with uow:
            terminal_id = TerminalId(command.terminal_id)
            await ensure_terminal_id_available(uow, terminal_id)

            imei = Imei(command.imei) if command.imei is not None else None
            if imei is not None:
                await ensure_imei_available(uow, imei)

            iccid = Iccid(command.iccid) if command.iccid is not None else None
            if iccid is not None:
                await ensure_iccid_available(uow, iccid)

            serial_number = (
                SerialNumber(command.serial_number)
                if command.serial_number is not None
                else None
            )
            if serial_number is not None:
                await ensure_serial_number_available(uow, serial_number)

            device = Device.register(
                id=DeviceId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                terminal_id=terminal_id,
                model=command.model,
                vendor=command.vendor,
                sim_msisdn=(
                    Msisdn(command.sim_msisdn)
                    if command.sim_msisdn is not None
                    else None
                ),
                imei=imei,
                iccid=iccid,
                serial_number=serial_number,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.devices.add(device)
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return device_to_dto(device)

    async def activate_device(
        self, command: ActivateDeviceCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)
            device.activate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return device_to_dto(device)

    async def suspend_device(
        self, command: SuspendDeviceCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)
            device.suspend(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return device_to_dto(device)

    async def reactivate_device(
        self, command: ReactivateDeviceCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)
            device.reactivate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return device_to_dto(device)

    async def retire_device(
        self, command: RetireDeviceCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        """Retire, closing any active assignment in the same transaction — the orchestration
        `Device.retire`'s docstring defers here (the aggregate cannot see its assignment
        rows). Phase 2 §19.2 permits `Assigned → Retired` directly, so the device transitions
        once; the assignment row is closed alongside."""
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)

            active = await uow.device_assignments.active_for_device(device.id)
            if active is not None:
                active.close(clock=self._clock, actor_id=command.actor.user_id)
                uow.record_events(active.pull_domain_events())

            device.retire(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return device_to_dto(device)

    async def update_device_details(
        self, command: UpdateDeviceDetailsCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        """`PATCH /devices/{id}` metadata branch. `terminal_id` gets its own uniqueness check
        and its own dedicated domain event (`Device.update_terminal_id` ->
        `DeviceTerminalIdChanged`) — the one field change here the device-gateway's registry
        projection must react to; everything else (`model`/`vendor`/`sim_msisdn`/`imei`/
        `iccid`) goes through `Device.update_details` -> `DeviceDetailsUpdated`, an audit-trail
        fact no device-plane consumer needs. Both calls are no-ops (record nothing) when their
        respective inputs are unchanged, so a request that only touches one side of this split
        never produces a spurious event for the other."""
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)

            if command.terminal_id is not None:
                new_terminal_id = TerminalId(command.terminal_id)
                if str(new_terminal_id) != str(device.terminal_id):
                    await ensure_terminal_id_available(uow, new_terminal_id)
                    device.update_terminal_id(
                        new_terminal_id=new_terminal_id,
                        clock=self._clock,
                        actor_id=command.actor.user_id,
                    )

            new_imei = Imei(command.imei) if command.imei is not None else None
            if new_imei is not None and (
                device.imei is None or str(new_imei) != str(device.imei)
            ):
                await ensure_imei_available(uow, new_imei)

            new_iccid = Iccid(command.iccid) if command.iccid is not None else None
            if new_iccid is not None and (
                device.iccid is None or str(new_iccid) != str(device.iccid)
            ):
                await ensure_iccid_available(uow, new_iccid)

            new_sim_msisdn = (
                Msisdn(command.sim_msisdn) if command.sim_msisdn is not None else None
            )

            device.update_details(
                model=command.model,
                vendor=command.vendor,
                sim_msisdn=new_sim_msisdn,
                imei=new_imei,
                iccid=new_iccid,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )

            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return device_to_dto(device)

    async def record_device_seen(
        self, command: RecordDeviceSeenCommand, *, uow: FleetDeviceUnitOfWork
    ) -> str | None:
        """`docs/architecture/post-f7-production-readiness-roadmap.md` Phase A item A3 — the
        application-layer entry point `events/subscribers.py`'s `DeviceOnline`/`DeviceOffline`
        processors call. **No-ops (logs, doesn't raise) for an unknown `device_id`** — unlike
        every other method here, which raises `NotFoundError` for a caller that named a specific
        device it expected to exist, a connectivity event for a terminal this backend never
        registered (a stray, decommissioned, or not-yet-provisioned device still reaching the
        device-gateway) is a real, expected occurrence, not an error.

        **Return value widened by ADR-0030** (previously always `None`, no HTTP route calls
        this): returns the device's own `terminal_id` when this call should trigger automatic
        JT/T 1078 channel discovery, `None` otherwise (unknown device, `DeviceOffline`, or
        discovery not due) — the caller (`events/subscribers.py`'s `DeviceConnectivityProcessor`)
        treats `None` as "nothing to publish".

        **When discovery is due changed on 2026-09-17** — `Device.is_av_attributes_discovery_due`:
        still unanswered and never requested, or last requested at least
        `av_attributes_discovery_retry_after` ago. Previously only a never-requested device
        qualified, so one lost request meant no cameras forever. The request timestamp is set in
        the *same* commit as `record_last_seen`, before the caller publishes; a crash in between
        now costs one retry interval rather than discovery for the device's whole life."""
        async with uow:
            device = await uow.devices.get(DeviceId(command.device_id))
            if device is None:
                logger.info(
                    "device_seen_event_for_unknown_device",
                    extra={"device_id": command.device_id},
                )
                return None
            device.record_last_seen(command.seen_at, is_online=command.is_online)
            should_discover = device.is_av_attributes_discovery_due(
                now=command.seen_at, retry_after=self._av_attributes_discovery_retry_after
            )
            if should_discover:
                device.record_av_attributes_requested(command.seen_at)
            await uow.commit()
            return str(device.terminal_id) if should_discover else None

    async def claim_due_av_attributes_discovery(
        self, *, uow: FleetDeviceUnitOfWork, limit: int = 100
    ) -> list[str]:
        """The periodic half of the 2026-09-17 discovery retry, run by the worker scheduler.
        `record_device_seen` alone only retries when a device *reconnects*; a device that stays
        connected for days after its one request was lost would otherwise wait that long for
        cameras. Returns the `terminal_id` of every device a request is now due for, having
        recorded the request time for each in one commit — the caller publishes exactly one
        `0x9003` per returned terminal. Claiming before publishing means a concurrent or repeated
        run finds nothing left to claim until the retry interval has passed again; the worst case
        (this run and a reconnect racing on one device) is one extra request, whose answer is
        applied idempotently."""
        now = self._clock.now()
        claimed: list[str] = []
        async with uow:
            candidate_ids = await uow.devices.list_due_for_av_attributes_discovery(
                requested_before=now - self._av_attributes_discovery_retry_after, limit=limit
            )
            for device_id in candidate_ids:
                device = await uow.devices.get(device_id)
                if device is None or not device.is_av_attributes_discovery_due(
                    now=now, retry_after=self._av_attributes_discovery_retry_after
                ):
                    continue
                device.record_av_attributes_requested(now)
                claimed.append(str(device.terminal_id))
            if claimed:
                await uow.commit()
        return claimed

    async def record_auth_key_hash(
        self, command: RecordAuthKeyHashCommand, *, uow: FleetDeviceUnitOfWork
    ) -> None:
        """ADR-0025 §3 — the application-layer entry point `events/subscribers.py`'s
        `DeviceAuthCodeIssued` processor calls. No-ops for an unknown `device_id`, mirroring
        `record_device_seen`'s identical reasoning: the device-gateway process resolved this
        `device_id` from its own projection at the moment of minting, but that projection can
        race ahead of or fall behind this backend's own view in principle. Returns `None` — no
        HTTP route calls this."""
        async with uow:
            device = await uow.devices.get(DeviceId(command.device_id))
            if device is None:
                logger.info(
                    "auth_code_issued_event_for_unknown_device",
                    extra={"device_id": command.device_id},
                )
                return
            device.record_auth_key_hash(command.auth_key_hash)
            await uow.commit()

    async def record_audio_capability(
        self, command: RecordAudioCapabilityCommand, *, uow: FleetDeviceUnitOfWork
    ) -> None:
        """ADR-0033 — the application-layer entry point `events/subscribers.py`'s
        `DeviceAvAttributesReportedProcessor` calls alongside its existing camera-discovery
        loop. No-ops for an unknown `device_id`, mirroring `record_auth_key_hash`/
        `record_device_seen`'s identical reasoning. Returns `None` — no HTTP route calls this
        yet (`audio_capability` is not exposed on `DeviceDTO` this phase, the same posture
        `av_attributes_requested_at` already has)."""
        async with uow:
            device = await uow.devices.get(DeviceId(command.device_id))
            if device is None:
                logger.info(
                    "audio_capability_reported_for_unknown_device",
                    extra={"device_id": command.device_id},
                )
                return
            device.record_audio_capability(command.audio_capability)
            await uow.commit()

    async def register_camera(
        self, command: RegisterCameraCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)
            device.register_camera(
                id=CameraId(self._id_generator.new_id()),
                channel_no=command.channel_no,
                position=command.position,
                label=command.label,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return device_to_dto(device)

    async def update_camera(
        self, command: UpdateCameraCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)
            device.update_camera(
                camera_id=CameraId(command.camera_id),
                position=command.position,
                label=command.label,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return device_to_dto(device)

    async def get_device_by_id(
        self, query: GetDeviceByIdQuery, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        async with uow:
            device = await self._get_device_or_raise(uow, query.device_id)
        signals = await self._camera_signal_reports([str(device.id)])
        return device_to_dto(device, signals.get(str(device.id)))

    async def get_active_vehicle_assignment_for_device(
        self, device_id: str, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceAssignmentDTO | None:
        """Resolves "which vehicle is this device currently on," the reverse direction of
        `VehicleApplicationService.get_vehicle_by_id`'s own existing `device_assignments.
        active_for_vehicle` embedding (`application/services.py` line ~183) — added for
        ADR-0026 SS3's parent video-access chain (`interfaces/http/policy_guards`), which starts
        from a video route's `device_id`, not a `vehicle_id`. Mirrors `DriverApplicationService.
        get_driver_by_user_id`'s "return `None`, not raise" precedent for an absent, expected,
        non-exceptional resolution (an unassigned device has no vehicle to resolve, a normal
        state, not an error)."""
        async with uow:
            assignment = await uow.device_assignments.active_for_device(DeviceId(device_id))
            return assignment_to_dto(assignment) if assignment is not None else None

    async def list_devices(
        self, query: ListDevicesQuery, *, uow: FleetDeviceUnitOfWork
    ) -> OffsetPage[DeviceDTO]:
        """Backs `GET /devices`'s paginated/filtered/sorted contract (API Contracts §4.2/§7/
        §8)."""
        async with uow:
            page = await uow.devices.list_page(
                query.page_request,
                sort=query.sort,
                filters=query.filters,
                search=query.search,
            )
        signals = await self._camera_signal_reports([str(d.id) for d in page.data])
        return OffsetPage(
            data=[device_to_dto(d, signals.get(str(d.id))) for d in page.data],
            total=page.total,
            page=page.page,
            page_size=page.page_size,
        )

    async def list_online_devices_with_vehicle_assignment(
        self, *, uow: FleetDeviceUnitOfWork
    ) -> list[OnlineDeviceAssignmentDTO]:
        """ADR-0031 (Fleet Overview read model) — backs `tracking`'s new `GET /tracking/
        vehicles/online`. The one query that closes the gap `GET /vehicles`/`GET /devices`
        (list) both deliberately leave open: neither carries an online-device<->vehicle
        association (`VehicleResponse.tracking_status` is `null` on list responses by design,
        to avoid exactly this N+1; `DeviceResponse` has no `vehicle_id` field at all)."""
        async with uow:
            rows = await uow.devices.list_online_with_active_assignment()
            return [
                OnlineDeviceAssignmentDTO(
                    device_id=row.device_id,
                    terminal_id=row.terminal_id,
                    vehicle_id=row.vehicle_id,
                )
                for row in rows
            ]

    async def get_device_stats(self, *, uow: FleetDeviceUnitOfWork) -> DeviceStatsDTO:
        """ADR-0020 §3: "Total/Online/Offline Devices" KPI, backing `platform_audit.
        PlatformStatsApplicationService`."""
        async with uow:
            total = await uow.devices.count_total()
            online = await uow.devices.count_online()
            return DeviceStatsDTO(total=total, online=online, offline=total - online)

    # --- Device ↔ Vehicle assignment ----------------------------------------------------

    async def assign_device_to_vehicle(
        self, command: AssignDeviceToVehicleCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceAssignmentDTO:
        """LLD §4.2 `handle(AssignDeviceToVehicle)`. Both one-active-binding guards run
        before the aggregate work (LLD §5.2's repository-guard placement); the DB's
        generated-column unique indexes (Database Design §5.4) remain the second enforcement
        layer against races."""
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)
            vehicle = await ensure_vehicle_exists(uow, VehicleId(command.vehicle_id))
            ensure_same_organization(device, vehicle)
            await ensure_device_has_no_active_assignment(uow, device.id)
            await ensure_vehicle_has_no_active_device(
                uow, VehicleId(command.vehicle_id)
            )

            assignment = DeviceAssignment.open(
                id=AssignmentId(self._id_generator.new_id()),
                organization_id=device.organization_id,
                device_id=device.id,
                vehicle_id=VehicleId(command.vehicle_id),
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            device.mark_assigned(clock=self._clock)

            uow.device_assignments.add(assignment)
            uow.record_events(assignment.pull_domain_events())
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return assignment_to_dto(assignment)

    async def unassign_device(
        self, command: UnassignDeviceCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceAssignmentDTO:
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)

            assignment = await uow.device_assignments.active_for_device(device.id)
            if assignment is None:
                raise NotFoundError(
                    f"Device {command.device_id} has no active assignment."
                )

            assignment.close(clock=self._clock, actor_id=command.actor.user_id)
            device.mark_unassigned(clock=self._clock)

            uow.record_events(assignment.pull_domain_events())
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return assignment_to_dto(assignment)

    async def reassign_device(
        self, command: ReassignDeviceCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceAssignmentDTO:
        """LLD §4.2 `handle(ReassignDevice)`; Phase 2 §19.2's flow verbatim: close the
        current active assignment, open a new one, emit `DeviceReassigned`. The device stays
        `assigned` throughout (§19.2: `Assigned → Reassigned → Assigned` — a transition, not
        a state change)."""
        async with uow:
            device = await self._get_device_or_raise(uow, command.device_id)
            new_vehicle = await ensure_vehicle_exists(
                uow, VehicleId(command.new_vehicle_id)
            )
            ensure_same_organization(device, new_vehicle)

            old_assignment = await uow.device_assignments.active_for_device(device.id)
            if old_assignment is None:
                raise NotFoundError(
                    f"Device {command.device_id} has no active assignment to reassign "
                    "from — use assign instead."
                )
            await ensure_vehicle_has_no_active_device(
                uow, VehicleId(command.new_vehicle_id)
            )

            old_assignment.close(clock=self._clock, actor_id=command.actor.user_id)
            new_assignment = DeviceAssignment.open(
                id=AssignmentId(self._id_generator.new_id()),
                organization_id=device.organization_id,
                device_id=device.id,
                vehicle_id=VehicleId(command.new_vehicle_id),
                clock=self._clock,
                actor_id=command.actor.user_id,
            )

            uow.device_assignments.add(new_assignment)
            uow.record_events(old_assignment.pull_domain_events())
            uow.record_events(new_assignment.pull_domain_events())
            uow.record_events(
                [
                    fleet_events.device_reassigned(
                        device_id=str(device.id),
                        organization_id=str(device.organization_id),
                        old_vehicle_id=str(old_assignment.vehicle_id),
                        new_vehicle_id=command.new_vehicle_id,
                        old_assignment_id=str(old_assignment.id),
                        new_assignment_id=str(new_assignment.id),
                        occurred_at=self._clock.now(),
                        actor_id=command.actor.user_id,
                    )
                ]
            )
            await uow.commit()
            return assignment_to_dto(new_assignment)

    @staticmethod
    async def _get_device_or_raise(
        uow: FleetDeviceUnitOfWork, device_id: str
    ) -> Device:
        device = await uow.devices.get(DeviceId(device_id))
        if device is None:
            raise NotFoundError(f"Device {device_id} not found.")
        return device


class DeviceInventoryApplicationService:
    """ADR-0018 device-inventory use-cases: `receive`/`allocate`. Its own service class
    (not a method bolted onto `DeviceApplicationService`) — `/device-inventory` is a new REST
    resource, matching this module's own "split into two services by natural API grouping"
    precedent (this class's own module docstring, above)."""

    def __init__(self, *, clock: Clock, id_generator: IdGenerator) -> None:
        self._clock = clock
        self._id_generator = id_generator

    async def receive_device_inventory_item(
        self, command: ReceiveDeviceInventoryItemCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceInventoryItemDTO:
        async with uow:
            serial_number = SerialNumber(command.serial_number)
            await ensure_inventory_serial_number_available(uow, serial_number)

            imei = Imei(command.imei) if command.imei is not None else None
            if imei is not None:
                await ensure_inventory_imei_available(uow, imei)

            iccid = Iccid(command.iccid) if command.iccid is not None else None
            if iccid is not None:
                await ensure_inventory_iccid_available(uow, iccid)

            item = DeviceInventoryItem.receive(
                id=InventoryItemId(self._id_generator.new_id()),
                serial_number=serial_number,
                imei=imei,
                iccid=iccid,
                model=command.model,
                vendor=command.vendor,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.device_inventory.add(item)
            uow.record_events(item.pull_domain_events())
            await uow.commit()
            return inventory_item_to_dto(item)

    async def allocate_device_inventory_item(
        self, command: AllocateDeviceInventoryItemCommand, *, uow: FleetDeviceUnitOfWork
    ) -> DeviceDTO:
        """ADR-0018 §1: transitions the inventory item to `allocated`, then creates the actual
        `devices` row via the *existing* `Device.register()` factory, in the same transaction —
        "allocation to a tenant creates the `devices` row and links back by `inventory_id`",
        applied exactly.

        **Resolved gap (confirmed with user):** ADR-0018's request body is `{organization_id}`
        only, but `Device.register()` requires a non-empty `terminal_id`. Resolved by reusing
        the inventory item's own `serial_number` as the new device's `terminal_id` — grounded in
        ADR-0009/0010/0015: the only currently-integrated vendor (LSZ) has no real JT808
        terminal_id concept, and `serial_number` is already its wire identity."""
        async with uow:
            item = await self._get_inventory_item_or_raise(uow, command.inventory_item_id)
            ensure_inventory_item_allocatable(item)

            terminal_id = TerminalId(str(item.serial_number))
            await ensure_terminal_id_available(uow, terminal_id)
            if item.imei is not None:
                await ensure_imei_available(uow, item.imei)
            if item.iccid is not None:
                await ensure_iccid_available(uow, item.iccid)
            await ensure_serial_number_available(uow, item.serial_number)

            organization_id = OrganizationId(command.organization_id)
            item.allocate(
                organization_id=organization_id,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )

            device = Device.register(
                id=DeviceId(self._id_generator.new_id()),
                organization_id=organization_id,
                terminal_id=terminal_id,
                model=item.model,
                vendor=item.vendor,
                imei=item.imei,
                iccid=item.iccid,
                serial_number=item.serial_number,
                inventory_id=item.id,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.devices.add(device)
            uow.record_events(item.pull_domain_events())
            uow.record_events(device.pull_domain_events())
            await uow.commit()
            return device_to_dto(device)

    @staticmethod
    async def _get_inventory_item_or_raise(
        uow: FleetDeviceUnitOfWork, inventory_item_id: str
    ) -> DeviceInventoryItem:
        item = await uow.device_inventory.get(InventoryItemId(inventory_item_id))
        if item is None:
            raise NotFoundError(f"Device inventory item {inventory_item_id} not found.")
        return item
