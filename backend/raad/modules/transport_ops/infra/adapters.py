"""External adapters for `transport_ops` — concrete implementations of this module's own
outbound ports that need another module's data (Backend LLD §6.2/§6.3 Anti-Corruption Layer).

**`IamUserProvisioningAdapter`** is the concrete `application.ports.UserProvisioningPort`
(ADR-0003, accepted). It calls `iam`'s own public application-service surface
(`UserApplicationService.create_user_with_temporary_password`) — never `iam`'s repository or ORM
layer — exactly the same dependency-inversion pattern `iam.infra.adapters.
IamPermissionEvaluator` already establishes for the reverse direction (`core` depending on
`iam`). Takes a `uow_factory` rather than a single `IamUnitOfWork` instance so every call gets
its own fresh session, mirroring that same adapter's `uow_factory` shape exactly.
"""

from __future__ import annotations

from typing import Callable

from raad.core.tenancy.principal import Principal, Role
from raad.modules.iam.application.commands import (
    CreateUserWithTemporaryPasswordCommand,
    DisableUserCommand,
    ActivateUserCommand,
    UpdateLinkedUserProfileCommand,
)
from raad.modules.iam.application.ports import IamUnitOfWork
from raad.modules.iam.application.services import UserApplicationService
from raad.modules.transport_ops.application.ports import (
    LinkedUserSummary,
    UserProvisioningPort,
)


class IamUserProvisioningAdapter(UserProvisioningPort):
    def __init__(
        self,
        *,
        user_service: UserApplicationService,
        uow_factory: Callable[[], IamUnitOfWork],
    ) -> None:
        self._user_service = user_service
        self._uow_factory = uow_factory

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
        uow = self._uow_factory()
        command = CreateUserWithTemporaryPasswordCommand(
            organization_id=organization_id,
            role=role,
            email=email,
            phone=phone,
            full_name=full_name,
            actor=actor,
            initial_password=initial_password,
        )
        user_dto, temporary_password = await self._user_service.create_user_with_temporary_password(
            command, uow=uow
        )
        return user_dto.id, temporary_password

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
        uow = self._uow_factory()
        await self._user_service.update_linked_profile(
            UpdateLinkedUserProfileCommand(
                user_id=user_id,
                full_name=full_name,
                phone=phone,
                update_phone=update_phone,
                email=email,
                update_email=update_email,
                raise_on_conflict=raise_on_conflict,
                expected_role=expected_role,
                actor=actor,
            ),
            uow=uow,
        )

    async def get_users_by_ids(self, user_ids: list[str]) -> dict[str, LinkedUserSummary]:
        if not user_ids:
            return {}
        uow = self._uow_factory()
        dtos = await self._user_service.list_users_by_ids(user_ids, uow=uow)
        return {
            uid: LinkedUserSummary(
                id=dto.id,
                role=Role(dto.role.upper()),
                full_name=dto.full_name,
                email=dto.email,
                phone=dto.phone,
                status=dto.status,
            )
            for uid, dto in dtos.items()
        }

    async def disable_user(self, *, user_id: str, actor: Principal) -> None:
        uow = self._uow_factory()
        await self._user_service.disable_user(
            DisableUserCommand(user_id=user_id, actor=actor), uow=uow
        )

    async def activate_user(self, *, user_id: str, actor: Principal) -> None:
        uow = self._uow_factory()
        await self._user_service.activate_user(
            ActivateUserCommand(user_id=user_id, actor=actor), uow=uow
        )
