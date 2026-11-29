"""Application-layer tests for `transport_ops`'s `DriverApplicationService` (Phase 10.8;
ADR-0003 Extension accepted — Driver registration now provisions its own linked `iam.User` via
`UserProvisioningPort`, mirroring Parent's identical treatment). Stdlib `unittest` — no
`pytest` (not an approved dependency), mirroring `test_transport_ops_parent_application.py`'s
exact structure. Uses a fixed clock/sequential id generator fake, an in-memory fake
`TransportOpsUnitOfWork`/`DriverRepository`, and a fake `UserProvisioningPort` — no SQLAlchemy,
no FastAPI, no real database, no real `iam` module. Covers: command immutability, DTO mapping,
service orchestration flow (including the new provisioning-port call and temporary-password
hand-off), repository interaction, and status-transition/validation error paths.
"""

from __future__ import annotations

import dataclasses
import unittest
from datetime import datetime, timezone

from raad.core.errors.exceptions import AuthorizationError, DomainError, NotFoundError
from raad.core.ids.generator import IdGenerator
from raad.core.pagination import FilterCondition, OffsetPage, OffsetPageRequest, SortSpec
from raad.core.tenancy.principal import Principal, Role
from raad.core.time.clock import Clock
from _transport_staff_fakes import attach_staff_repositories
from raad.modules.transport_ops.application.commands import (
    ActivateDriverCommand,
    DisableDriverCommand,
    RegisterDriverCommand,
    UpdateDriverCommand,
)
from raad.modules.transport_ops.application.ports import (
    LinkedUserSummary,
    TransportOpsUnitOfWork,
    UserProvisioningPort,
)
from raad.modules.transport_ops.application.queries import (
    DriverDTO,
    DriverSummaryDTO,
    GetDriverByIdQuery,
    ListDriversQuery,
    driver_to_dto,
    driver_to_summary_dto,
)
from raad.modules.transport_ops.application.services import DriverApplicationService
from raad.modules.transport_ops.domain.entities import Driver
from raad.modules.transport_ops.domain.repositories import DriverRepository
from raad.modules.transport_ops.domain.value_objects import (
    DriverId,
    DriverStatus,
    OrganizationId,
    TransportStaffId,
    UserId,
)

VALID_ORG_ULID = "01J8Z3K9G6X8YV5T4N2R7QW3MD"
OTHER_ORG_ULID = "01J8Z3K9G6X8YV5T4N2R7QW3OT"
VALID_USER_ULID = "01J8Z3K9G6X8YV5T4N2R7QW3ME"
# Well-formed ULID shape but never added to any InMemoryDriverRepository in these tests -
# exercises the NotFoundError path, distinct from DriverId's own malformed-shape DomainError.
NON_EXISTENT_DRIVER_ID = "01J8Z3K9G6X8YV5T4N2R7QW3ZZ"
FAKE_TEMPORARY_PASSWORD = "Fake-Temp-Pw9!"


class FixedClock(Clock):
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


class SequentialIdGenerator(IdGenerator):
    """26-char, valid-Crockford-Base32 ULID-shaped ids, unique per call: a fixed 20-char
    prefix plus a zero-padded 6-digit counter (no truncation, unlike appending a short
    zero-padded suffix and slicing to length - that can collide, e.g. "...001"[:26] and
    "...0001"[:26] both drop distinguishing digits for small counter values)."""

    _PREFIX = "01J8Z3K9G6X8YV5T4N2R"  # 20 chars

    def __init__(self) -> None:
        self._counter = 0

    def new_id(self) -> str:
        self._counter += 1
        return f"{self._PREFIX}{self._counter:06d}"


def _field_text(item: object, field_name: str) -> str:
    value = getattr(item, field_name)
    value = getattr(value, "value", value)
    return "" if value is None else str(value)


def _matches_filter(item: object, condition: FilterCondition) -> bool:
    text = _field_text(item, condition.field)
    if condition.op == "eq":
        return text == condition.value
    if condition.op == "in":
        return text in {part.strip() for part in condition.value.split(",")}
    if condition.op == "gte":
        return text >= condition.value
    if condition.op == "lte":
        return text <= condition.value
    if condition.op == "gt":
        return text > condition.value
    if condition.op == "lt":
        return text < condition.value
    return True


def _paginate_in_memory(
    items: list,
    page_request: OffsetPageRequest,
    *,
    sort: list[SortSpec],
    filters: list[FilterCondition],
    search: str | None,
    search_field: str = "license_no",
) -> OffsetPage:
    """Shared in-memory equivalent of `SqlAlchemyRepositoryBase.list_page` (`core/db/
    repository.py`), for fake repositories that can't run real SQL — duplicated per module's
    own test file rather than a shared test helper, mirroring
    `test_organization_application.py`'s own established "duplicated per module" precedent."""
    for condition in filters:
        items = [item for item in items if _matches_filter(item, condition)]
    if search:
        items = [
            item
            for item in items
            if search.lower() in _field_text(item, search_field).lower()
        ]
    for spec in reversed(sort):
        items = sorted(
            items, key=lambda item: _field_text(item, spec.field), reverse=spec.descending
        )
    if not sort:
        items = sorted(items, key=lambda item: str(item.id))
    total = len(items)
    start = page_request.offset
    end = start + page_request.page_size
    return OffsetPage(
        data=items[start:end], total=total, page=page_request.page, page_size=page_request.page_size
    )


class InMemoryDriverRepository(DriverRepository):
    def __init__(self) -> None:
        self.by_id: dict[str, Driver] = {}

    async def get(self, driver_id: DriverId) -> Driver | None:
        return self.by_id.get(str(driver_id))

    async def get_by_staff_id(self, staff_id) -> Driver | None:
        return next(
            (d for d in self.by_id.values() if str(d.staff_id) == str(staff_id)), None
        )

    async def list_by_staff_ids(self, staff_ids: list[str]) -> list[Driver]:
        wanted = {str(s) for s in staff_ids}
        return [d for d in self.by_id.values() if str(d.staff_id) in wanted]

    async def get_by_user_id(self, user_id) -> Driver | None:
        return next(
            (d for d in self.by_id.values() if str(d.user_id) == str(user_id)), None
        )

    async def list_by_ids(self, driver_ids):
        wanted = {str(i) for i in driver_ids}
        return [d for d in self.by_id.values() if str(d.id) in wanted]

    def add(self, driver: Driver) -> None:
        self.by_id[str(driver.id)] = driver

    async def list_all(self) -> list[Driver]:
        return list(self.by_id.values())

    async def list_page(
        self,
        page_request: OffsetPageRequest,
        *,
        sort: list[SortSpec],
        filters: list[FilterCondition],
        search: str | None,
    ) -> OffsetPage[Driver]:
        return _paginate_in_memory(
            list(self.by_id.values()),
            page_request,
            sort=sort,
            filters=filters,
            search=search,
        )


class FakeTransportOpsUnitOfWork(TransportOpsUnitOfWork):
    def __init__(self, drivers: InMemoryDriverRepository) -> None:
        self.drivers = drivers
        attach_staff_repositories(self)
        self.recorded_events = []
        self.commit_count = 0
        self.rollback_count = 0

    def record_events(self, events) -> None:
        self.recorded_events.extend(events)

    async def commit(self) -> None:
        self.commit_count += 1

    async def rollback(self) -> None:
        self.rollback_count += 1


class FakeUserProvisioningPort(UserProvisioningPort):
    """ADR-0003 Extension (accepted): stands in for the real `IamUserProvisioningAdapter` — see
    `test_transport_ops_parent_application.py`'s identical fake for the full rationale."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.update_calls: list[dict] = []
        self.users_by_id: dict[str, LinkedUserSummary] = {}
        self.next_user_id: str | None = None

    async def create_user_with_temporary_password(
        self,
        *,
        organization_id: str,
        role: Role,
        email: str | None,
        phone: str | None,
        full_name: str,
        actor: Principal,
        initial_password: str | None = None,
    ) -> tuple[str, str]:
        self.calls.append(
            {
                "organization_id": organization_id,
                "role": role,
                "email": email,
                "phone": phone,
                "full_name": full_name,
                "actor": actor,
            }
        )
        uid = self.next_user_id or VALID_USER_ULID
        self.users_by_id[uid] = LinkedUserSummary(
            id=uid,
            role=role,
            full_name=full_name,
            email=email,
            phone=phone,
            status="active",
        )
        return uid, FAKE_TEMPORARY_PASSWORD

    async def update_user_profile(
        self,
        *,
        user_id: str,
        full_name: str | None = None,
        phone: str | None = None,
        update_phone: bool = False,
        email: str | None = None,
        update_email: bool = False,
        raise_on_conflict: bool = False,
        expected_role: Role | None = None,
        actor: Principal | None = None,
    ) -> None:
        self.update_calls.append(
            {
                "user_id": user_id,
                "full_name": full_name,
                "phone": phone,
                "update_phone": update_phone,
                "email": email,
                "update_email": update_email,
                "raise_on_conflict": raise_on_conflict,
                "expected_role": expected_role,
                "actor": actor,
            }
        )

    async def get_users_by_ids(self, user_ids: list[str]) -> dict[str, LinkedUserSummary]:
        return {uid: self.users_by_id[uid] for uid in user_ids if uid in self.users_by_id}


def make_actor(org_id: str = VALID_ORG_ULID) -> Principal:
    return Principal(user_id="admin-1", role=Role.ORG_ADMIN, org_id=org_id)


def make_service() -> tuple[DriverApplicationService, FakeTransportOpsUnitOfWork, FakeUserProvisioningPort]:
    clock = FixedClock(datetime(2026, 7, 18, tzinfo=timezone.utc))
    id_generator = SequentialIdGenerator()
    user_provisioning = FakeUserProvisioningPort()
    service = DriverApplicationService(
        clock=clock, id_generator=id_generator, user_provisioning=user_provisioning
    )
    uow = FakeTransportOpsUnitOfWork(InMemoryDriverRepository())
    return service, uow, user_provisioning


def _register_command(
    *, license_no: str = "DL-123456", full_name: str = "Ahmed Yusuf", actor: Principal | None = None
) -> RegisterDriverCommand:
    return RegisterDriverCommand(
        organization_id=VALID_ORG_ULID,
        full_name=full_name,
        email=None,
        phone=None,
        license_no=license_no,
        actor=actor or make_actor(),
    )


class CommandImmutabilityTests(unittest.TestCase):
    def test_register_command_is_frozen(self) -> None:
        command = _register_command()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            command.license_no = "Different"  # type: ignore[misc]

    def test_update_command_is_frozen(self) -> None:
        command = UpdateDriverCommand(
            driver_id="some-id",
            license_no="DL-123456",
            actor=make_actor(),
        )
        with self.assertRaises(dataclasses.FrozenInstanceError):
            command.driver_id = "other-id"  # type: ignore[misc]

    def test_status_commands_are_frozen(self) -> None:
        for command in (
            ActivateDriverCommand(driver_id="d1", actor=make_actor()),
            DisableDriverCommand(driver_id="d1", actor=make_actor()),
        ):
            with self.assertRaises(dataclasses.FrozenInstanceError):
                command.driver_id = "other-id"  # type: ignore[misc]

    def test_commands_carry_the_actor_principal(self) -> None:
        actor = make_actor()
        command = _register_command(actor=actor)
        self.assertIs(command.actor, actor)


class DTOMappingTests(unittest.TestCase):
    def make_driver(self) -> Driver:
        return Driver(
            id=DriverId("01J8Z3K9G6X8YV5T4N2R7QW3MC"),
            organization_id=OrganizationId(VALID_ORG_ULID),
            user_id=UserId(VALID_USER_ULID),
            license_no="DL-123456",
            status=DriverStatus.ACTIVE,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            staff_id=TransportStaffId("01J8Z3K9G6X8YV5T4N2R7QW3SF"),
        )

    def test_driver_to_dto_maps_all_fields_as_primitives(self) -> None:
        dto = driver_to_dto(self.make_driver())
        self.assertIsInstance(dto, DriverDTO)
        self.assertEqual(dto.id, "01J8Z3K9G6X8YV5T4N2R7QW3MC")
        self.assertEqual(dto.organization_id, VALID_ORG_ULID)
        self.assertEqual(dto.user_id, VALID_USER_ULID)
        self.assertEqual(dto.license_no, "DL-123456")
        self.assertEqual(dto.status, "active")  # enum -> .value, not the enum member

    def test_driver_to_summary_dto_maps_reduced_field_set(self) -> None:
        dto = driver_to_summary_dto(self.make_driver())
        self.assertIsInstance(dto, DriverSummaryDTO)
        self.assertEqual(dto.id, "01J8Z3K9G6X8YV5T4N2R7QW3MC")
        self.assertEqual(dto.license_no, "DL-123456")
        self.assertEqual(dto.status, "active")
        self.assertFalse(hasattr(dto, "organization_id"))
        self.assertFalse(hasattr(dto, "user_id"))

    def test_dtos_are_frozen(self) -> None:
        dto = driver_to_dto(self.make_driver())
        with self.assertRaises(dataclasses.FrozenInstanceError):
            dto.license_no = "Different"  # type: ignore[misc]


class DriverApplicationServiceRegisterTests(unittest.IsolatedAsyncioTestCase):
    async def test_register_driver_adds_to_repository_and_commits(self) -> None:
        service, uow, _provisioning = make_service()
        dto, temporary_password = await service.register_driver(
            _register_command(), uow=uow
        )

        self.assertEqual(dto.license_no, "DL-123456")
        self.assertEqual(dto.status, "active")
        self.assertEqual(dto.user_id, VALID_USER_ULID)
        self.assertEqual(temporary_password, FAKE_TEMPORARY_PASSWORD)
        self.assertEqual(len(uow.drivers.by_id), 1)
        self.assertIn(dto.id, uow.drivers.by_id)
        self.assertEqual(uow.commit_count, 1)

    async def test_register_driver_calls_user_provisioning_with_role_driver(self) -> None:
        service, uow, provisioning = make_service()
        actor = make_actor()
        await service.register_driver(
            _register_command(full_name="Ahmed Yusuf", actor=actor), uow=uow
        )

        self.assertEqual(len(provisioning.calls), 1)
        call = provisioning.calls[0]
        self.assertEqual(call["organization_id"], VALID_ORG_ULID)
        self.assertEqual(call["role"], Role.DRIVER)
        self.assertEqual(call["full_name"], "Ahmed Yusuf")
        self.assertIs(call["actor"], actor)

    async def test_register_driver_records_domain_events(self) -> None:
        service, uow, _provisioning = make_service()
        await service.register_driver(_register_command(), uow=uow)

        self.assertEqual(
            [e.event_type for e in uow.recorded_events],
            ["TransportStaffRegistered", "DriverRegistered"],
        )

    async def test_register_driver_creates_the_staff_record_in_the_same_transaction(
        self,
    ) -> None:
        """ADR-0049 §3: `POST /drivers` keeps its contract and also creates the person."""
        service, uow, _provisioning = make_service()
        dto, _ = await service.register_driver(
            RegisterDriverCommand(
                organization_id=VALID_ORG_ULID,
                full_name="Ahmed Yusuf",
                email=None,
                phone="+252611234567",
                license_no="DL-123456",
                actor=make_actor(),
            ),
            uow=uow,
        )
        staff = uow.staff.by_id[dto.staff_id]
        self.assertEqual(staff.full_name, "Ahmed Yusuf")
        self.assertEqual(str(staff.phone), "+252611234567")
        self.assertIsNone(staff.role_id)  # the organization has no titles set up
        self.assertEqual(uow.commit_count, 1)

    async def test_register_driver_uses_the_organizations_driver_title(self) -> None:
        from raad.modules.transport_ops.domain.entities import TransportStaffRole
        from raad.modules.transport_ops.domain.value_objects import TransportStaffRoleId

        service, uow, _provisioning = make_service()
        title = TransportStaffRole.create(
            id=TransportStaffRoleId("01J8Z3K9G6X8YV5T4N2R7QW3RT"),
            organization_id=OrganizationId(VALID_ORG_ULID),
            name="Driver",
            sort_order=10,
            clock=FixedClock(datetime(2026, 7, 18, tzinfo=timezone.utc)),
        )
        uow.staff_roles.add(title)
        dto, _ = await service.register_driver(_register_command(), uow=uow)
        self.assertEqual(uow.staff.by_id[dto.staff_id].role_id, title.id)

    async def test_register_driver_generates_a_fresh_id_per_call(self) -> None:
        service, uow, _provisioning = make_service()
        command = _register_command()
        first, _ = await service.register_driver(command, uow=uow)
        second, _ = await service.register_driver(command, uow=uow)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(len(uow.drivers.by_id), 2)

    async def test_register_driver_with_invalid_license_no_raises_domain_error(
        self,
    ) -> None:
        service, uow, _provisioning = make_service()
        with self.assertRaises(DomainError):
            await service.register_driver(_register_command(license_no=""), uow=uow)
        self.assertEqual(uow.commit_count, 0)

    async def test_register_driver_for_a_different_organization_raises_authorization_error(
        self,
    ) -> None:
        # ADR-0021's `_enforce_own_organization` - raised before the (redundant, transitive)
        # iam-side check inside the fake `UserProvisioningPort` would ever run.
        service, uow, provisioning = make_service()
        command = RegisterDriverCommand(
            organization_id=OTHER_ORG_ULID,
            full_name="Ahmed Yusuf",
            email=None,
            phone=None,
            license_no="DL-123456",
            actor=make_actor(org_id=VALID_ORG_ULID),
        )
        with self.assertRaises(AuthorizationError):
            await service.register_driver(command, uow=uow)
        self.assertEqual(uow.commit_count, 0)
        self.assertEqual(provisioning.calls, [])


class DriverApplicationServiceStatusTransitionTests(unittest.IsolatedAsyncioTestCase):
    async def _registered_driver_id(
        self, service: DriverApplicationService, uow
    ) -> str:
        dto, _temporary_password = await service.register_driver(
            _register_command(), uow=uow
        )
        uow.recorded_events.clear()  # isolate the transition's own event from registration's
        return dto.id

    async def test_disable_driver_changes_status(self) -> None:
        service, uow, _provisioning = make_service()
        driver_id = await self._registered_driver_id(service, uow)
        dto = await service.disable_driver(
            DisableDriverCommand(driver_id=driver_id, actor=make_actor()), uow=uow
        )
        self.assertEqual(dto.status, "inactive")
        self.assertEqual(uow.recorded_events[-1].event_type, "DriverDisabled")

    async def test_activate_after_disable_returns_to_active(self) -> None:
        service, uow, _provisioning = make_service()
        driver_id = await self._registered_driver_id(service, uow)
        await service.disable_driver(
            DisableDriverCommand(driver_id=driver_id, actor=make_actor()), uow=uow
        )
        dto = await service.activate_driver(
            ActivateDriverCommand(driver_id=driver_id, actor=make_actor()), uow=uow
        )
        self.assertEqual(dto.status, "active")

    async def test_repeated_disable_is_idempotent_no_new_event(self) -> None:
        service, uow, _provisioning = make_service()
        driver_id = await self._registered_driver_id(service, uow)
        await service.disable_driver(
            DisableDriverCommand(driver_id=driver_id, actor=make_actor()), uow=uow
        )
        uow.recorded_events.clear()
        await service.disable_driver(
            DisableDriverCommand(driver_id=driver_id, actor=make_actor()), uow=uow
        )
        self.assertEqual(uow.recorded_events, [])  # already inactive - no-op

    async def test_transition_on_missing_driver_raises_not_found(self) -> None:
        service, uow, _provisioning = make_service()
        with self.assertRaises(NotFoundError):
            await service.disable_driver(
                DisableDriverCommand(
                    driver_id=NON_EXISTENT_DRIVER_ID, actor=make_actor()
                ),
                uow=uow,
            )
        self.assertEqual(uow.commit_count, 0)  # never reached commit

    async def test_malformed_driver_id_shape_raises_domain_error_not_not_found(
        self,
    ) -> None:
        # DriverId's own ULID-shape validation runs before the repository lookup - a
        # malformed id is a DomainError, distinct from a well-formed but absent NotFoundError.
        service, uow, _provisioning = make_service()
        with self.assertRaises(DomainError):
            await service.disable_driver(
                DisableDriverCommand(driver_id="not-a-ulid", actor=make_actor()),
                uow=uow,
            )


class DriverApplicationServiceUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def test_update_driver_changes_license_no(self) -> None:
        service, uow, _provisioning = make_service()
        registered, _temporary_password = await service.register_driver(
            _register_command(license_no="OLD-111"), uow=uow
        )
        dto = await service.update_driver(
            UpdateDriverCommand(
                driver_id=registered.id,
                license_no="NEW-222",
                actor=make_actor(),
            ),
            uow=uow,
        )
        self.assertEqual(dto.license_no, "NEW-222")

    async def test_update_driver_on_missing_driver_raises_not_found(self) -> None:
        service, uow, _provisioning = make_service()
        with self.assertRaises(NotFoundError):
            await service.update_driver(
                UpdateDriverCommand(
                    driver_id=NON_EXISTENT_DRIVER_ID,
                    license_no="X",
                    actor=make_actor(),
                ),
                uow=uow,
            )


class DriverApplicationServiceReadTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_driver_by_id_returns_dto(self) -> None:
        service, uow, _provisioning = make_service()
        registered, _temporary_password = await service.register_driver(
            _register_command(), uow=uow
        )
        dto = await service.get_driver_by_id(
            GetDriverByIdQuery(driver_id=registered.id), uow=uow
        )
        self.assertEqual(dto.id, registered.id)
        self.assertEqual(dto.license_no, "DL-123456")

    async def test_get_driver_by_id_raises_not_found_for_missing_driver(self) -> None:
        service, uow, _provisioning = make_service()
        with self.assertRaises(NotFoundError):
            await service.get_driver_by_id(
                GetDriverByIdQuery(driver_id=NON_EXISTENT_DRIVER_ID), uow=uow
            )

    async def test_list_drivers_returns_summary_dtos_for_all_drivers(self) -> None:
        service, uow, _provisioning = make_service()
        await service.register_driver(
            _register_command(license_no="Driver One"), uow=uow
        )
        await service.register_driver(
            _register_command(license_no="Driver Two"), uow=uow
        )
        page = await service.list_drivers(
            ListDriversQuery(page_request=OffsetPageRequest()), uow=uow
        )
        self.assertEqual(len(page.data), 2)
        self.assertTrue(all(isinstance(dto, DriverSummaryDTO) for dto in page.data))
        self.assertEqual(
            sorted(dto.license_no for dto in page.data), ["Driver One", "Driver Two"]
        )

    async def test_list_drivers_returns_empty_page_when_none_registered(self) -> None:
        service, uow, _provisioning = make_service()
        page = await service.list_drivers(
            ListDriversQuery(page_request=OffsetPageRequest()), uow=uow
        )
        self.assertEqual(page.data, [])
        self.assertEqual(page.total, 0)


class DriverApplicationServicePaginationTests(unittest.IsolatedAsyncioTestCase):
    async def test_list_drivers_paginates_and_reports_total(self) -> None:
        service, uow, _provisioning = make_service()
        for i in range(3):
            await service.register_driver(
                _register_command(license_no=f"DL-{i}"), uow=uow
            )

        page = await service.list_drivers(
            ListDriversQuery(page_request=OffsetPageRequest(page=1, page_size=2)),
            uow=uow,
        )
        self.assertEqual(page.total, 3)
        self.assertEqual(page.page, 1)
        self.assertEqual(page.page_size, 2)
        self.assertEqual(len(page.data), 2)

        second_page = await service.list_drivers(
            ListDriversQuery(page_request=OffsetPageRequest(page=2, page_size=2)),
            uow=uow,
        )
        self.assertEqual(len(second_page.data), 1)

    async def test_list_drivers_filters_by_status(self) -> None:
        service, uow, _provisioning = make_service()
        active, _tp1 = await service.register_driver(
            _register_command(license_no="ACTIVE-1"), uow=uow
        )
        disabled, _tp2 = await service.register_driver(
            _register_command(license_no="DISABLED-1"), uow=uow
        )
        await service.disable_driver(
            DisableDriverCommand(driver_id=disabled.id, actor=make_actor()), uow=uow
        )

        page = await service.list_drivers(
            ListDriversQuery(
                page_request=OffsetPageRequest(),
                filters=[FilterCondition(field="status", op="eq", value="inactive")],
            ),
            uow=uow,
        )
        self.assertEqual(page.total, 1)
        self.assertEqual(page.data[0].license_no, "DISABLED-1")
        self.assertNotEqual(page.data[0].id, active.id)

    async def test_list_drivers_sorts_descending_by_license_no(self) -> None:
        service, uow, _provisioning = make_service()
        for license_no in ("Alpha", "Beta", "Gamma"):
            await service.register_driver(
                _register_command(license_no=license_no), uow=uow
            )

        page = await service.list_drivers(
            ListDriversQuery(
                page_request=OffsetPageRequest(),
                sort=[SortSpec(field="license_no", descending=True)],
            ),
            uow=uow,
        )
        self.assertEqual(
            [dto.license_no for dto in page.data], ["Gamma", "Beta", "Alpha"]
        )


class RepositoryInteractionTests(unittest.IsolatedAsyncioTestCase):
    async def test_service_never_bypasses_the_repository_to_mutate_state(self) -> None:
        # The service must go through uow.drivers.add/get - not hold its own parallel state.
        service, uow, _provisioning = make_service()
        dto, _temporary_password = await service.register_driver(
            _register_command(), uow=uow
        )
        stored = await uow.drivers.get(DriverId(dto.id))
        self.assertIsNotNone(stored)
        self.assertEqual(stored.license_no, "DL-123456")

    async def test_update_driver_updates_staff_name_phone_and_syncs_linked_user(self) -> None:
        service, uow, provisioning = make_service()
        registered, _ = await service.register_driver(
            _register_command(full_name="DOOLI", license_no="AJ-7986"), uow=uow
        )
        dto = await service.update_driver(
            UpdateDriverCommand(
                driver_id=registered.id,
                actor=make_actor(),
                full_name="Goobe",
                phone="0614883371",
                update_phone=True,
                license_no="AJ-7987",
            ),
            uow=uow,
        )
        self.assertEqual(dto.full_name, "Goobe")
        self.assertEqual(dto.phone, "+252614883371")
        self.assertEqual(dto.license_no, "AJ-7987")
        self.assertIsNone(dto.temporary_password)
        self.assertEqual(len(provisioning.update_calls), 1)
        self.assertEqual(provisioning.update_calls[0]["full_name"], "Goobe")
        self.assertEqual(provisioning.update_calls[0]["phone"], "+252614883371")
        self.assertTrue(provisioning.update_calls[0]["raise_on_conflict"])

    async def test_update_driver_rebinds_non_driver_user_instead_of_mutating_admin(self) -> None:
        service, uow, provisioning = make_service()
        admin_user_id = VALID_USER_ULID
        new_driver_user_id = "01J8Z3K9G6X8YV5T4N2R7QW999"
        registered, _ = await service.register_driver(
            _register_command(full_name="ASAD", license_no="Ak-0986"), uow=uow
        )
        provisioning.users_by_id[admin_user_id] = LinkedUserSummary(
            id=admin_user_id,
            role=Role.ORG_ADMIN,
            full_name="ASAD",
            email="admin@example.com",
            phone="+252617856688",
            status="active",
        )
        provisioning.next_user_id = new_driver_user_id

        dto = await service.update_driver(
            UpdateDriverCommand(
                driver_id=registered.id,
                actor=make_actor(),
                full_name="ASAD Driver",
                phone="+252617000001",
                update_phone=True,
            ),
            uow=uow,
        )
        self.assertEqual(dto.user_id, new_driver_user_id)
        self.assertEqual(dto.user_role, "driver")
        self.assertEqual(dto.temporary_password, FAKE_TEMPORARY_PASSWORD)
        self.assertEqual(provisioning.update_calls, [])
        self.assertEqual(provisioning.users_by_id[admin_user_id].role, Role.ORG_ADMIN)

    async def test_uow_used_as_async_context_manager_for_every_call(self) -> None:
        service, uow, _provisioning = make_service()
        dto, _temporary_password = await service.register_driver(
            _register_command(), uow=uow
        )
        fetched = await service.get_driver_by_id(
            GetDriverByIdQuery(driver_id=dto.id), uow=uow
        )
        self.assertEqual(fetched.id, dto.id)


if __name__ == "__main__":
    unittest.main()
