"""Application-layer tests for `iam`'s `UserApplicationService`/`AuthApplicationService`.
Stdlib `unittest` — no `pytest`, matching `test_transport_ops_student_application.py`'s
precedent. In-memory fake `IamUnitOfWork`/repositories — no SQLAlchemy, no FastAPI, no real
database. `AuthApplicationService` tests use the real `JwtTokenService`/`Pbkdf2PasswordHasher`
(both stdlib-only, already-shipped concrete implementations) rather than fakes, since the
login/refresh flow's correctness depends on real signing/hashing behavior, not just call
counts.

Covers: command validation, DTO mapping, service orchestration, validator behavior (duplicate
email/phone rejection), and the authentication error paths (wrong password, inactive account,
revoked/expired/reused refresh token).
"""

from __future__ import annotations

import dataclasses
import unittest
from datetime import datetime, timedelta, timezone

from raad.core.config.settings import LockoutSettings
from raad.core.errors.exceptions import (
    AccountLockedError,
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    DomainError,
    NotFoundError,
)
from raad.core.ids.generator import IdGenerator
from raad.core.pagination import (
    FilterCondition,
    OffsetPage,
    OffsetPageRequest,
    SortSpec,
)
from raad.core.security.password_hashing import Pbkdf2PasswordHasher
from raad.core.security.password_policy import PasswordPolicy
from raad.core.security.tokens import JwtTokenService
from raad.core.tenancy.principal import Principal, Role
from raad.core.time.clock import Clock
from raad.modules.iam.application.commands import (
    ActivateUserCommand,
    ChangePasswordCommand,
    CreateUserWithTemporaryPasswordCommand,
    DisableMfaCommand,
    DisableUserCommand,
    EnableMfaCommand,
    InviteUserCommand,
    LoginCommand,
    LogoutCommand,
    RefreshAccessTokenCommand,
    ResetPasswordToTemporaryCommand,
    RevokeSessionCommand,
    UpdateLinkedUserProfileCommand,
)
from raad.modules.iam.application.ports import IamUnitOfWork, SessionCapPort
from raad.modules.iam.application.queries import (
    GetUserByIdQuery,
    ListSessionsQuery,
    ListUsersQuery,
    UserDTO,
)
from raad.modules.iam.application.services import (
    AuthApplicationService,
    UserApplicationService,
)
from raad.modules.iam.domain.entities import RefreshToken, User
from raad.modules.iam.domain.repositories import RefreshTokenRepository, UserRepository
from raad.modules.iam.domain.value_objects import (
    Email,
    OrganizationId,
    PhoneNumber,
    RefreshTokenId,
    UserId,
    UserStatus,
)

VALID_ORG_ULID = "01J8Z3K9G6X8YV5T4N2R7QW3MD"
NON_EXISTENT_USER_ID = "01J8Z3K9G6X8YV5T4N2R7QW3ZZ"


class FixedClock(Clock):
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


class SequentialIdGenerator(IdGenerator):
    _PREFIX = "01J8Z3K9G6X8YV5T4N2R"  # 20 chars

    def __init__(self) -> None:
        self._counter = 0

    def new_id(self) -> str:
        self._counter += 1
        return f"{self._PREFIX}{self._counter:06d}"


class InMemoryUserRepository(UserRepository):
    def __init__(self) -> None:
        self.by_id: dict[str, User] = {}

    async def get(self, user_id: UserId) -> User | None:
        return self.by_id.get(str(user_id))

    async def get_by_email(self, email: Email) -> User | None:
        for user in self.by_id.values():
            if user.email is not None and str(user.email) == str(email):
                return user
        return None

    async def get_by_phone(self, phone: PhoneNumber) -> User | None:
        for user in self.by_id.values():
            if user.phone is not None and str(user.phone) == str(phone):
                return user
        return None

    def add(self, user: User) -> None:
        self.by_id[str(user.id)] = user

    async def list_all(self) -> list[User]:
        return list(self.by_id.values())

    async def list_page(
        self,
        page_request: OffsetPageRequest,
        *,
        sort: list[SortSpec],
        filters: list[FilterCondition],
        search: str | None,
    ) -> OffsetPage[User]:
        items = list(self.by_id.values())
        for condition in filters:
            items = [
                item
                for item in items
                if _field_text(getattr(item, condition.field, None)) == condition.value
                or (
                    condition.op == "in"
                    and _field_text(getattr(item, condition.field, None))
                    in {p.strip() for p in condition.value.split(",")}
                )
            ]
        if search:
            items = [
                item
                for item in items
                if search.lower() in item.full_name.lower()
            ]
        if sort:
            for spec in reversed(sort):
                items = sorted(
                    items,
                    key=lambda item: _field_text(getattr(item, spec.field, None)),
                    reverse=spec.descending,
                )
        else:
            items = sorted(items, key=lambda item: str(item.id))
        total = len(items)
        start = page_request.offset
        end = start + page_request.page_size
        return OffsetPage(
            data=items[start:end],
            total=total,
            page=page_request.page,
            page_size=page_request.page_size,
        )

    async def count_by_status(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for user in self.by_id.values():
            counts[user.status.value] = counts.get(user.status.value, 0) + 1
        return counts

    async def count_last_login_after(self, since) -> int:
        return sum(
            1
            for user in self.by_id.values()
            if user.last_login_at is not None and user.last_login_at >= since
        )

    async def count_created_since(self, since) -> int:
        return sum(1 for user in self.by_id.values() if user.created_at >= since)


def _field_text(value: object) -> str:
    value = getattr(value, "value", value)
    return "" if value is None else str(value)


class InMemoryRefreshTokenRepository(RefreshTokenRepository):
    def __init__(self) -> None:
        self.by_id: dict[str, RefreshToken] = {}

    async def get(self, token_id: RefreshTokenId) -> RefreshToken | None:
        return self.by_id.get(str(token_id))

    async def get_by_token_hash(self, token_hash: str) -> RefreshToken | None:
        for token in self.by_id.values():
            if token.token_hash == token_hash:
                return token
        return None

    async def list_by_user(self, user_id: UserId) -> list[RefreshToken]:
        return [
            token
            for token in self.by_id.values()
            if str(token.user_id) == str(user_id) and not token.is_revoked
        ]

    def add(self, refresh_token: RefreshToken) -> None:
        self.by_id[str(refresh_token.id)] = refresh_token


class FakeSessionCapPort(SessionCapPort):
    """ADR-0019. Defaults to a generous cap so every pre-existing test in this file (written
    before this port existed) keeps passing unmodified; tests exercising the cap itself pass a
    small `max_sessions` explicitly."""

    def __init__(self, max_sessions: int = 100) -> None:
        self._max_sessions = max_sessions

    async def get_max_sessions(self, *, role: Role) -> int:
        return self._max_sessions


class FakeIamUnitOfWork(IamUnitOfWork):
    def __init__(
        self,
        users: InMemoryUserRepository,
        refresh_tokens: InMemoryRefreshTokenRepository,
    ) -> None:
        self.users = users
        self.refresh_tokens = refresh_tokens
        self.recorded_events = []
        self.commit_count = 0
        self.rollback_count = 0

    def record_events(self, events) -> None:
        self.recorded_events.extend(events)

    async def commit(self) -> None:
        self.commit_count += 1

    async def rollback(self) -> None:
        self.rollback_count += 1


def make_actor() -> Principal:
    return Principal(user_id="admin-1", role=Role.FOUNDER, org_id=None)


def make_user_service() -> tuple[UserApplicationService, FakeIamUnitOfWork]:
    policy = PasswordPolicy(
        _PasswordPolicySettingsStub(
            min_length=8,
            require_uppercase=True,
            require_lowercase=True,
            require_digit=True,
            require_special=False,
        )
    )
    service = UserApplicationService(
        clock=FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc)),
        id_generator=SequentialIdGenerator(),
        password_hasher=Pbkdf2PasswordHasher(iterations=1_000),  # cheap for test speed
        password_policy=policy,
    )
    uow = FakeIamUnitOfWork(InMemoryUserRepository(), InMemoryRefreshTokenRepository())
    return service, uow


class _PasswordPolicySettingsStub:
    """Mirrors `core.config.settings.PasswordPolicySettings`'s field shape without importing
    the full `Settings` tree (constructor-friendly, avoids env-var parsing entirely)."""

    def __init__(
        self,
        *,
        min_length: int,
        require_uppercase: bool,
        require_lowercase: bool,
        require_digit: bool,
        require_special: bool,
    ) -> None:
        self.min_length = min_length
        self.require_uppercase = require_uppercase
        self.require_lowercase = require_lowercase
        self.require_digit = require_digit
        self.require_special = require_special


def make_auth_service(
    clock: Clock,
    *,
    lockout_settings: LockoutSettings | None = None,
    session_cap_port: SessionCapPort | None = None,
) -> tuple[AuthApplicationService, FakeIamUnitOfWork, Pbkdf2PasswordHasher]:
    hasher = Pbkdf2PasswordHasher(iterations=1_000)
    token_service = JwtTokenService(
        secret_key="test-secret-key-not-for-production",
        algorithm="HS256",
        access_token_ttl_seconds=900,
        refresh_token_ttl_seconds=1_209_600,
        clock=clock,
    )
    service = AuthApplicationService(
        clock=clock,
        id_generator=SequentialIdGenerator(),
        token_service=token_service,
        password_hasher=hasher,
        session_cap_port=session_cap_port or FakeSessionCapPort(),
        lockout_settings=lockout_settings,
    )
    uow = FakeIamUnitOfWork(InMemoryUserRepository(), InMemoryRefreshTokenRepository())
    return service, uow, hasher


# --- Commands --------------------------------------------------------------------------


class CommandImmutabilityTests(unittest.TestCase):
    def test_invite_command_is_frozen(self) -> None:
        command = InviteUserCommand(
            organization_id=None,
            role=Role.FOUNDER,
            email="a@b.com",
            phone=None,
            full_name="Someone",
            actor=make_actor(),
        )
        with self.assertRaises(dataclasses.FrozenInstanceError):
            command.full_name = "Other"  # type: ignore[misc]

    def test_login_command_is_frozen(self) -> None:
        command = LoginCommand(email="a@b.com", phone=None, plain_password="x")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            command.email = "other@b.com"  # type: ignore[misc]


# --- UserApplicationService: invite / duplicate rejection ---------------------------------


class InviteUserTests(unittest.IsolatedAsyncioTestCase):
    async def test_invite_user_adds_to_repository_and_commits(self) -> None:
        service, uow = make_user_service()
        dto = await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="founder@example.com",
                phone=None,
                full_name="Founder One",
                actor=make_actor(),
            ),
            uow=uow,
        )
        self.assertEqual(dto.status, "invited")
        self.assertEqual(uow.commit_count, 1)
        self.assertIn(dto.id, uow.users.by_id)

    async def test_invite_user_records_user_invited_event(self) -> None:
        service, uow = make_user_service()
        await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="founder@example.com",
                phone=None,
                full_name="Founder One",
                actor=make_actor(),
            ),
            uow=uow,
        )
        self.assertEqual(uow.recorded_events[0].event_type, "UserInvited")

    async def test_duplicate_email_is_rejected(self) -> None:
        """Safety-critical: Database Design §4.3's global email-uniqueness constraint, enforced
        at the application layer via `ensure_email_available` before the domain is even
        touched."""
        service, uow = make_user_service()
        command = InviteUserCommand(
            organization_id=None,
            role=Role.FOUNDER,
            email="dup@example.com",
            phone=None,
            full_name="First",
            actor=make_actor(),
        )
        await service.invite_user(command, uow=uow)

        with self.assertRaises(ConflictError):
            await service.invite_user(
                InviteUserCommand(
                    organization_id=None,
                    role=Role.FOUNDER,
                    email="dup@example.com",
                    phone=None,
                    full_name="Second",
                    actor=make_actor(),
                ),
                uow=uow,
            )
        self.assertEqual(len(uow.users.by_id), 1)  # second invite never persisted

    async def test_duplicate_email_rejected_case_insensitively(self) -> None:
        # Email value object normalizes case (domain test already covers this) - confirm the
        # application-layer duplicate check inherits that normalization end-to-end.
        service, uow = make_user_service()
        await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="Dup@Example.com",
                phone=None,
                full_name="First",
                actor=make_actor(),
            ),
            uow=uow,
        )
        with self.assertRaises(ConflictError):
            await service.invite_user(
                InviteUserCommand(
                    organization_id=None,
                    role=Role.FOUNDER,
                    email="dup@example.com",
                    phone=None,
                    full_name="Second",
                    actor=make_actor(),
                ),
                uow=uow,
            )

    async def test_duplicate_phone_is_rejected(self) -> None:
        service, uow = make_user_service()
        await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email=None,
                phone="+252700000000",
                full_name="First",
                actor=make_actor(),
            ),
            uow=uow,
        )
        with self.assertRaises(ConflictError):
            await service.invite_user(
                InviteUserCommand(
                    organization_id=None,
                    role=Role.FOUNDER,
                    email=None,
                    phone="+252700000000",
                    full_name="Second",
                    actor=make_actor(),
                ),
                uow=uow,
            )

    async def test_different_email_and_phone_both_succeed(self) -> None:
        service, uow = make_user_service()
        await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="a@example.com",
                phone=None,
                full_name="First",
                actor=make_actor(),
            ),
            uow=uow,
        )
        await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="b@example.com",
                phone=None,
                full_name="Second",
                actor=make_actor(),
            ),
            uow=uow,
        )
        self.assertEqual(len(uow.users.by_id), 2)

    async def test_invite_org_scoped_role_without_organization_id_raises_domain_error(
        self,
    ) -> None:
        """Role validation: org-scoped roles (org_admin/driver/parent) require an
        organization_id - the domain's own invariant, reached (not bypassed) by the
        application layer."""
        service, uow = make_user_service()
        with self.assertRaises(DomainError):
            await service.invite_user(
                InviteUserCommand(
                    organization_id=None,
                    role=Role.ORG_ADMIN,
                    email="admin@example.com",
                    phone=None,
                    full_name="Org Admin",
                    actor=make_actor(),
                ),
                uow=uow,
            )
        self.assertEqual(uow.commit_count, 0)

    async def test_invite_staff_role_with_organization_id_raises_domain_error(
        self,
    ) -> None:
        service, uow = make_user_service()
        with self.assertRaises(DomainError):
            await service.invite_user(
                InviteUserCommand(
                    organization_id=VALID_ORG_ULID,
                    role=Role.FOUNDER,
                    email="founder@example.com",
                    phone=None,
                    full_name="Founder",
                    actor=make_actor(),
                ),
                uow=uow,
            )


class UserStatusTransitionApplicationTests(unittest.IsolatedAsyncioTestCase):
    async def _invited_user_id(self, service: UserApplicationService, uow) -> str:
        dto = await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="founder@example.com",
                phone=None,
                full_name="Founder",
                actor=make_actor(),
            ),
            uow=uow,
        )
        uow.recorded_events.clear()
        return dto.id

    async def test_activate_user_changes_status(self) -> None:
        service, uow = make_user_service()
        user_id = await self._invited_user_id(service, uow)
        dto = await service.activate_user(
            ActivateUserCommand(user_id=user_id, actor=make_actor()), uow=uow
        )
        self.assertEqual(dto.status, "active")

    async def test_disable_user_changes_status(self) -> None:
        service, uow = make_user_service()
        user_id = await self._invited_user_id(service, uow)
        await service.activate_user(
            ActivateUserCommand(user_id=user_id, actor=make_actor()), uow=uow
        )
        dto = await service.disable_user(
            DisableUserCommand(user_id=user_id, actor=make_actor()), uow=uow
        )
        self.assertEqual(dto.status, "disabled")

    async def test_transition_on_missing_user_raises_not_found(self) -> None:
        service, uow = make_user_service()
        with self.assertRaises(NotFoundError):
            await service.activate_user(
                ActivateUserCommand(user_id=NON_EXISTENT_USER_ID, actor=make_actor()),
                uow=uow,
            )

    async def test_change_password_enforces_policy(self) -> None:
        service, uow = make_user_service()
        user_id = await self._invited_user_id(service, uow)
        from raad.core.errors.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            await service.change_password(
                ChangePasswordCommand(
                    user_id=user_id, new_plain_password="weak", actor=make_actor()
                ),
                uow=uow,
            )

    async def test_change_password_stores_verifiable_hash(self) -> None:
        service, uow = make_user_service()
        user_id = await self._invited_user_id(service, uow)
        await service.change_password(
            ChangePasswordCommand(
                user_id=user_id, new_plain_password="StrongPass1", actor=make_actor()
            ),
            uow=uow,
        )
        stored = uow.users.by_id[user_id]
        hasher = Pbkdf2PasswordHasher(iterations=1_000)
        self.assertTrue(hasher.verify("StrongPass1", stored.password_hash))

    async def test_voluntary_change_password_requires_correct_current_password(self) -> None:
        from raad.core.errors.exceptions import ValidationError

        service, uow = make_user_service()
        user_id = await self._invited_user_id(service, uow)
        # First change clears the forced temp-password flag (is_password_change_required=False).
        await service.change_password(
            ChangePasswordCommand(
                user_id=user_id, new_plain_password="InitialPass1", actor=make_actor()
            ),
            uow=uow,
        )
        self.assertFalse(uow.users.by_id[user_id].is_password_change_required)

        # Missing current password must be rejected.
        with self.assertRaises(ValidationError):
            await service.change_password(
                ChangePasswordCommand(
                    user_id=user_id, new_plain_password="UpdatedPass1", actor=make_actor()
                ),
                uow=uow,
            )

        # Wrong current password must be rejected.
        with self.assertRaises(AuthenticationError):
            await service.change_password(
                ChangePasswordCommand(
                    user_id=user_id,
                    new_plain_password="UpdatedPass1",
                    current_plain_password="WrongPassword1",
                    actor=make_actor(),
                ),
                uow=uow,
            )

        # Correct current password succeeds and stores the new hash.
        await service.change_password(
            ChangePasswordCommand(
                user_id=user_id,
                new_plain_password="UpdatedPass1",
                current_plain_password="InitialPass1",
                actor=make_actor(),
            ),
            uow=uow,
        )
        hasher = Pbkdf2PasswordHasher(iterations=1_000)
        self.assertTrue(hasher.verify("UpdatedPass1", uow.users.by_id[user_id].password_hash))

    async def test_enable_then_disable_mfa_round_trip(self) -> None:
        service, uow = make_user_service()
        user_id = await self._invited_user_id(service, uow)
        dto = await service.enable_mfa(
            EnableMfaCommand(user_id=user_id, actor=make_actor()), uow=uow
        )
        self.assertTrue(dto.mfa_enabled)
        dto = await service.disable_mfa(
            DisableMfaCommand(user_id=user_id, actor=make_actor()), uow=uow
        )
        self.assertFalse(dto.mfa_enabled)


class GetUserByIdApplicationTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_dto_for_existing_user(self) -> None:
        service, uow = make_user_service()
        dto = await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="founder@example.com",
                phone=None,
                full_name="Founder",
                actor=make_actor(),
            ),
            uow=uow,
        )
        fetched = await service.get_user_by_id(
            GetUserByIdQuery(user_id=dto.id), uow=uow
        )
        self.assertIsInstance(fetched, UserDTO)
        self.assertEqual(fetched.id, dto.id)

    async def test_raises_not_found_for_missing_user(self) -> None:
        service, uow = make_user_service()
        with self.assertRaises(NotFoundError):
            await service.get_user_by_id(
                GetUserByIdQuery(user_id=NON_EXISTENT_USER_ID), uow=uow
            )


# --- AuthApplicationService: login / refresh / logout --------------------------------------


class LoginTests(unittest.IsolatedAsyncioTestCase):
    async def _active_user_with_password(
        self, uow: FakeIamUnitOfWork, hasher: Pbkdf2PasswordHasher, password: str
    ) -> User:
        user = User(
            id=UserId("01J8Z3K9G6X8YV5T4N2R7QW3M1"),
            organization_id=None,
            role=Role.FOUNDER,
            email=Email("login@example.com"),
            phone=None,
            full_name="Login User",
            status=UserStatus.ACTIVE,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            password_hash=hasher.hash(password),
        )
        uow.users.add(user)
        return user

    async def test_login_with_correct_credentials_succeeds(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        await self._active_user_with_password(uow, hasher, "correct-password")

        result = await service.login(
            LoginCommand(
                email="login@example.com", phone=None, plain_password="correct-password"
            ),
            uow=uow,
        )
        self.assertTrue(result.access_token)
        self.assertTrue(result.refresh_token)
        self.assertEqual(result.user.email, "login@example.com")
        self.assertEqual(len(uow.refresh_tokens.by_id), 1)

    async def test_login_with_wrong_password_raises_authentication_error(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        await self._active_user_with_password(uow, hasher, "correct-password")

        with self.assertRaises(AuthenticationError):
            await service.login(
                LoginCommand(
                    email="login@example.com",
                    phone=None,
                    plain_password="wrong-password",
                ),
                uow=uow,
            )
        # Priority 1 Item 3 (account lockout): a wrong password against a *known* account now
        # commits once, to persist the incremented `failed_login_attempts` counter — unlike an
        # unknown identifier, which has no aggregate to persist against
        # (`AccountLockoutApplicationTests.test_unknown_identifier_never_locks_anything_and_
        # commits_nothing` covers that case).
        self.assertEqual(uow.commit_count, 1)

    async def test_login_with_unknown_email_raises_authentication_error(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, _hasher = make_auth_service(clock)

        with self.assertRaises(AuthenticationError):
            await service.login(
                LoginCommand(
                    email="nobody@example.com", phone=None, plain_password="x"
                ),
                uow=uow,
            )

    async def test_login_with_disabled_account_raises_authentication_error(
        self,
    ) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = await self._active_user_with_password(uow, hasher, "correct-password")
        user.status = UserStatus.DISABLED

        with self.assertRaises(AuthenticationError):
            await service.login(
                LoginCommand(
                    email="login@example.com",
                    phone=None,
                    plain_password="correct-password",
                ),
                uow=uow,
            )


class AccountLockoutApplicationTests(unittest.IsolatedAsyncioTestCase):
    """Priority 1 Item 3 (PROJECT_STATUS.md): `AuthApplicationService.login()`'s lockout
    branches. Uses a tight `LockoutSettings(max_failed_attempts=3, ...)` so each test doesn't
    need to loop through the documented default of 5."""

    async def _active_user_with_password(
        self, uow: FakeIamUnitOfWork, hasher: Pbkdf2PasswordHasher, password: str
    ) -> User:
        user = User(
            id=UserId("01J8Z3K9G6X8YV5T4N2R7QW3M5"),
            organization_id=None,
            role=Role.FOUNDER,
            email=Email("lockout@example.com"),
            phone=None,
            full_name="Lockout User",
            status=UserStatus.ACTIVE,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            password_hash=hasher.hash(password),
        )
        uow.users.add(user)
        return user

    async def test_repeated_wrong_password_increments_failed_attempts_and_persists(
        self,
    ) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(
            clock, lockout_settings=LockoutSettings(max_failed_attempts=3)
        )
        user = await self._active_user_with_password(uow, hasher, "correct-password")

        for _ in range(2):
            with self.assertRaises(AuthenticationError):
                await service.login(
                    LoginCommand(
                        email="lockout@example.com",
                        phone=None,
                        plain_password="wrong-password",
                    ),
                    uow=uow,
                )

        self.assertEqual(user.failed_login_attempts, 2)
        self.assertIsNone(user.locked_until)
        # A failed attempt still commits the (updated) User row, unlike the "unknown email"
        # case which has no aggregate to persist against.
        self.assertEqual(uow.commit_count, 2)

    async def test_reaching_threshold_locks_the_account_and_raises_authentication_error(
        self,
    ) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(
            clock, lockout_settings=LockoutSettings(max_failed_attempts=3)
        )
        user = await self._active_user_with_password(uow, hasher, "correct-password")

        for _ in range(3):
            with self.assertRaises(AuthenticationError):
                await service.login(
                    LoginCommand(
                        email="lockout@example.com",
                        phone=None,
                        plain_password="wrong-password",
                    ),
                    uow=uow,
                )

        self.assertEqual(user.failed_login_attempts, 3)
        self.assertIsNotNone(user.locked_until)
        self.assertTrue(user.is_locked(now=clock.now()))

    async def test_locked_account_rejects_even_the_correct_password(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(
            clock, lockout_settings=LockoutSettings(max_failed_attempts=3)
        )
        await self._active_user_with_password(uow, hasher, "correct-password")

        for _ in range(3):
            with self.assertRaises(AuthenticationError):
                await service.login(
                    LoginCommand(
                        email="lockout@example.com",
                        phone=None,
                        plain_password="wrong-password",
                    ),
                    uow=uow,
                )

        with self.assertRaises(AccountLockedError):
            await service.login(
                LoginCommand(
                    email="lockout@example.com",
                    phone=None,
                    plain_password="correct-password",  # the real password - still rejected
                ),
                uow=uow,
            )

    async def test_account_unlocks_once_the_lockout_window_has_elapsed(self) -> None:
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clock = FixedClock(start)
        service, uow, hasher = make_auth_service(
            clock,
            lockout_settings=LockoutSettings(
                max_failed_attempts=3, lockout_duration_minutes=15
            ),
        )
        await self._active_user_with_password(uow, hasher, "correct-password")

        for _ in range(3):
            with self.assertRaises(AuthenticationError):
                await service.login(
                    LoginCommand(
                        email="lockout@example.com",
                        phone=None,
                        plain_password="wrong-password",
                    ),
                    uow=uow,
                )

        # Simulate the lockout window passing by advancing the fixed clock.
        clock._now = start + timedelta(minutes=15, seconds=1)

        result = await service.login(
            LoginCommand(
                email="lockout@example.com",
                phone=None,
                plain_password="correct-password",
            ),
            uow=uow,
        )
        self.assertTrue(result.access_token)

    async def test_successful_login_resets_failed_attempts(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(
            clock, lockout_settings=LockoutSettings(max_failed_attempts=3)
        )
        user = await self._active_user_with_password(uow, hasher, "correct-password")

        for _ in range(2):
            with self.assertRaises(AuthenticationError):
                await service.login(
                    LoginCommand(
                        email="lockout@example.com",
                        phone=None,
                        plain_password="wrong-password",
                    ),
                    uow=uow,
                )
        self.assertEqual(user.failed_login_attempts, 2)

        await service.login(
            LoginCommand(
                email="lockout@example.com",
                phone=None,
                plain_password="correct-password",
            ),
            uow=uow,
        )
        self.assertEqual(user.failed_login_attempts, 0)
        self.assertIsNone(user.locked_until)

    async def test_unknown_identifier_never_locks_anything_and_commits_nothing(
        self,
    ) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, _hasher = make_auth_service(
            clock, lockout_settings=LockoutSettings(max_failed_attempts=3)
        )
        with self.assertRaises(AuthenticationError):
            await service.login(
                LoginCommand(
                    email="nobody@example.com", phone=None, plain_password="x"
                ),
                uow=uow,
            )
        self.assertEqual(uow.commit_count, 0)


class RefreshTokenFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_refresh_rotates_token_and_revokes_the_old_one(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = User(
            id=UserId("01J8Z3K9G6X8YV5T4N2R7QW3M2"),
            organization_id=None,
            role=Role.FOUNDER,
            email=Email("refresh@example.com"),
            phone=None,
            full_name="Refresh User",
            status=UserStatus.ACTIVE,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            password_hash=hasher.hash("pw"),
        )
        uow.users.add(user)
        login_result = await service.login(
            LoginCommand(email="refresh@example.com", phone=None, plain_password="pw"),
            uow=uow,
        )
        old_refresh_token = login_result.refresh_token

        new_result = await service.refresh(
            RefreshAccessTokenCommand(refresh_token=old_refresh_token), uow=uow
        )
        self.assertNotEqual(new_result.refresh_token, old_refresh_token)
        self.assertEqual(len(uow.refresh_tokens.by_id), 2)  # old + new both stored

        # The old token must now be revoked - reusing it must fail.
        with self.assertRaises(AuthenticationError):
            await service.refresh(
                RefreshAccessTokenCommand(refresh_token=old_refresh_token), uow=uow
            )

    async def test_refresh_with_garbage_token_raises_authentication_error(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, _hasher = make_auth_service(clock)
        with self.assertRaises(AuthenticationError):
            await service.refresh(
                RefreshAccessTokenCommand(refresh_token="not-a-real-token"), uow=uow
            )

    async def test_refresh_with_expired_token_raises_authentication_error(self) -> None:
        issue_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clock = FixedClock(issue_time)
        service, uow, hasher = make_auth_service(clock)
        user = User(
            id=UserId("01J8Z3K9G6X8YV5T4N2R7QW3M3"),
            organization_id=None,
            role=Role.FOUNDER,
            email=Email("expiry@example.com"),
            phone=None,
            full_name="Expiry User",
            status=UserStatus.ACTIVE,
            created_at=issue_time,
            updated_at=issue_time,
            password_hash=hasher.hash("pw"),
        )
        uow.users.add(user)
        login_result = await service.login(
            LoginCommand(email="expiry@example.com", phone=None, plain_password="pw"),
            uow=uow,
        )

        # Advance the clock past the refresh token's TTL (14 days) before attempting refresh.
        clock._now = issue_time + timedelta(days=15)
        with self.assertRaises(AuthenticationError):
            await service.refresh(
                RefreshAccessTokenCommand(refresh_token=login_result.refresh_token),
                uow=uow,
            )


def _seed_refresh_token(
    uow: FakeIamUnitOfWork,
    *,
    ordinal: int,
    user_id: UserId,
    issued_at: datetime,
    device_label: str | None = None,
    ip_address: str | None = None,
) -> RefreshToken:
    """ADR-0019 test helper — constructs a `RefreshToken` directly (not via `.issue()`, which
    derives `issued_at` from the clock) so cap-eviction/ordering tests can seed several tokens
    with distinct, explicit `issued_at` values without juggling clock state."""
    token = RefreshToken(
        id=RefreshTokenId(f"01J8Z3K9G6X8YV5T4N2RSESS{ordinal:02d}"),
        user_id=user_id,
        token_hash=f"{ordinal:064x}",
        issued_at=issued_at,
        expires_at=issued_at + timedelta(days=14),
        device_label=device_label,
        ip_address=ip_address,
    )
    uow.refresh_tokens.add(token)
    return token


def _make_active_user(uow: FakeIamUnitOfWork, hasher: Pbkdf2PasswordHasher) -> User:
    user = User(
        id=UserId("01J8Z3K9G6X8YV5T4N2R7QW3S1"),
        organization_id=None,
        role=Role.FOUNDER,
        email=Email("sessions@example.com"),
        phone=None,
        full_name="Sessions User",
        status=UserStatus.ACTIVE,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        password_hash=hasher.hash("pw"),
    )
    uow.users.add(user)
    return user


class SessionCapEnforcementTests(unittest.IsolatedAsyncioTestCase):
    """ADR-0019 Decisions #1/#2: `SessionLimitPolicy` + revoke-oldest, exercised through the
    real enforcement point (`AuthApplicationService.login`/`refresh`), not the policy in
    isolation (that's `test_session_limit_policy.py`'s job)."""

    async def test_login_under_cap_does_not_evict_anything(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(
            clock, session_cap_port=FakeSessionCapPort(max_sessions=3)
        )
        user = _make_active_user(uow, hasher)
        _seed_refresh_token(
            uow, ordinal=1, user_id=user.id, issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
        )

        await service.login(
            LoginCommand(email="sessions@example.com", phone=None, plain_password="pw"),
            uow=uow,
        )

        active = [t for t in uow.refresh_tokens.by_id.values() if not t.is_revoked]
        self.assertEqual(len(active), 2)  # the seeded one + the new one, cap is 3

    async def test_login_exceeding_cap_evicts_the_oldest_session_only(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(
            clock, session_cap_port=FakeSessionCapPort(max_sessions=2)
        )
        user = _make_active_user(uow, hasher)
        oldest = _seed_refresh_token(
            uow, ordinal=1, user_id=user.id, issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
        )
        newer = _seed_refresh_token(
            uow, ordinal=2, user_id=user.id, issued_at=datetime(2026, 1, 5, tzinfo=timezone.utc)
        )

        await service.login(
            LoginCommand(email="sessions@example.com", phone=None, plain_password="pw"),
            uow=uow,
        )

        self.assertTrue(oldest.is_revoked)
        self.assertFalse(newer.is_revoked)
        active = [t for t in uow.refresh_tokens.by_id.values() if not t.is_revoked]
        self.assertEqual(len(active), 2)  # newer + the brand-new one, back at the cap

    async def test_login_at_cap_of_one_evicts_the_only_existing_session(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(
            clock, session_cap_port=FakeSessionCapPort(max_sessions=1)
        )
        user = _make_active_user(uow, hasher)
        only_existing = _seed_refresh_token(
            uow, ordinal=1, user_id=user.id, issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
        )

        await service.login(
            LoginCommand(email="sessions@example.com", phone=None, plain_password="pw"),
            uow=uow,
        )

        self.assertTrue(only_existing.is_revoked)
        active = [t for t in uow.refresh_tokens.by_id.values() if not t.is_revoked]
        self.assertEqual(len(active), 1)

    async def test_refresh_rotation_does_not_spuriously_count_against_the_cap(self) -> None:
        """The token being rotated is excluded from the active count — an ordinary refresh is a
        1:1 replacement, not a net-new session, and must not evict an unrelated session."""
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(
            clock, session_cap_port=FakeSessionCapPort(max_sessions=2)
        )
        user = _make_active_user(uow, hasher)
        other_session = _seed_refresh_token(
            uow, ordinal=1, user_id=user.id, issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
        )
        login_result = await service.login(
            LoginCommand(email="sessions@example.com", phone=None, plain_password="pw"),
            uow=uow,
        )

        await service.refresh(
            RefreshAccessTokenCommand(refresh_token=login_result.refresh_token), uow=uow
        )

        self.assertFalse(other_session.is_revoked)

    async def test_refresh_exceeding_cap_evicts_the_oldest_other_session(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(
            clock, session_cap_port=FakeSessionCapPort(max_sessions=2)
        )
        user = _make_active_user(uow, hasher)
        oldest_other = _seed_refresh_token(
            uow, ordinal=1, user_id=user.id, issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
        )
        login_result = await service.login(
            LoginCommand(email="sessions@example.com", phone=None, plain_password="pw"),
            uow=uow,
        )
        # A second, unrelated pre-existing session pushes the account to 3 total once the
        # about-to-be-issued refresh token is counted.
        another_other = _seed_refresh_token(
            uow, ordinal=2, user_id=user.id, issued_at=datetime(2026, 1, 6, tzinfo=timezone.utc)
        )

        await service.refresh(
            RefreshAccessTokenCommand(refresh_token=login_result.refresh_token), uow=uow
        )

        self.assertTrue(oldest_other.is_revoked)
        self.assertFalse(another_other.is_revoked)


class SuspiciousLoginTests(unittest.IsolatedAsyncioTestCase):
    """ADR-0019 Decision #6: visibility-only signal, no automated block."""

    async def test_first_ever_login_is_not_flagged_suspicious(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = _make_active_user(uow, hasher)

        await service.login(
            LoginCommand(
                email="sessions@example.com",
                phone=None,
                plain_password="pw",
                user_agent="Mozilla/5.0 (Windows NT 10.0) Chrome/120.0",
                ip_address="203.0.113.10",
            ),
            uow=uow,
        )

        event_types = [e.event_type for e in uow.recorded_events]
        self.assertNotIn("SuspiciousLoginDetected", event_types)

    async def test_login_from_an_unrecognized_device_is_flagged(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = _make_active_user(uow, hasher)
        _seed_refresh_token(
            uow,
            ordinal=1,
            user_id=user.id,
            issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            device_label="Chrome on Windows",
            ip_address="203.0.113.10",
        )

        await service.login(
            LoginCommand(
                email="sessions@example.com",
                phone=None,
                plain_password="pw",
                user_agent="Mozilla/5.0 (iPhone) Safari/604.1 Version/17.0",
                ip_address="198.51.100.5",
            ),
            uow=uow,
        )

        event_types = [e.event_type for e in uow.recorded_events]
        self.assertIn("SuspiciousLoginDetected", event_types)

    async def test_login_from_a_recognized_device_is_not_flagged(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = _make_active_user(uow, hasher)
        _seed_refresh_token(
            uow,
            ordinal=1,
            user_id=user.id,
            issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            device_label="Chrome on Windows",
            ip_address="203.0.113.10",
        )

        await service.login(
            LoginCommand(
                email="sessions@example.com",
                phone=None,
                plain_password="pw",
                user_agent="Mozilla/5.0 (Windows NT 10.0) Chrome/120.0",
                ip_address="203.0.113.10",
            ),
            uow=uow,
        )

        event_types = [e.event_type for e in uow.recorded_events]
        self.assertNotIn("SuspiciousLoginDetected", event_types)


class SessionSelfServiceTests(unittest.IsolatedAsyncioTestCase):
    """ADR-0019 Decision #5: `GET`/`DELETE /auth/sessions`."""

    async def test_list_sessions_returns_only_the_callers_own_active_sessions_newest_first(
        self,
    ) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = _make_active_user(uow, hasher)
        other_user_id = UserId("01J8Z3K9G6X8YV5T4N2R7QW3S2")
        older = _seed_refresh_token(
            uow, ordinal=1, user_id=user.id, issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
        )
        newer = _seed_refresh_token(
            uow, ordinal=2, user_id=user.id, issued_at=datetime(2026, 1, 5, tzinfo=timezone.utc)
        )
        _seed_refresh_token(
            uow,
            ordinal=3,
            user_id=other_user_id,
            issued_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
        )

        sessions = await service.list_sessions(
            ListSessionsQuery(user_id=str(user.id)), uow=uow
        )

        self.assertEqual([s.id for s in sessions], [str(newer.id), str(older.id)])

    async def test_revoke_session_revokes_the_targeted_token(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = _make_active_user(uow, hasher)
        token = _seed_refresh_token(
            uow, ordinal=1, user_id=user.id, issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
        )

        await service.revoke_session(
            RevokeSessionCommand(user_id=str(user.id), session_id=str(token.id)), uow=uow
        )

        self.assertTrue(token.is_revoked)

    async def test_revoke_session_raises_not_found_for_another_users_session(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = _make_active_user(uow, hasher)
        other_user_id = UserId("01J8Z3K9G6X8YV5T4N2R7QW3S3")
        other_users_token = _seed_refresh_token(
            uow,
            ordinal=1,
            user_id=other_user_id,
            issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

        with self.assertRaises(NotFoundError):
            await service.revoke_session(
                RevokeSessionCommand(
                    user_id=str(user.id), session_id=str(other_users_token.id)
                ),
                uow=uow,
            )
        self.assertFalse(other_users_token.is_revoked)

    async def test_revoke_session_raises_not_found_for_unknown_session(self) -> None:
        clock = FixedClock(datetime(2026, 1, 10, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = _make_active_user(uow, hasher)

        with self.assertRaises(NotFoundError):
            await service.revoke_session(
                RevokeSessionCommand(
                    user_id=str(user.id),
                    session_id="01J8Z3K9G6X8YV5T4N2R7QW3ZZ",
                ),
                uow=uow,
            )


class LogoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_logout_revokes_the_presented_token(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, hasher = make_auth_service(clock)
        user = User(
            id=UserId("01J8Z3K9G6X8YV5T4N2R7QW3M4"),
            organization_id=None,
            role=Role.FOUNDER,
            email=Email("logout@example.com"),
            phone=None,
            full_name="Logout User",
            status=UserStatus.ACTIVE,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            password_hash=hasher.hash("pw"),
        )
        uow.users.add(user)
        login_result = await service.login(
            LoginCommand(email="logout@example.com", phone=None, plain_password="pw"),
            uow=uow,
        )

        await service.logout(
            LogoutCommand(refresh_token=login_result.refresh_token), uow=uow
        )

        with self.assertRaises(AuthenticationError):
            await service.refresh(
                RefreshAccessTokenCommand(refresh_token=login_result.refresh_token),
                uow=uow,
            )

    async def test_logout_with_unknown_token_is_a_no_op_not_an_error(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        service, uow, _hasher = make_auth_service(clock)
        await service.logout(
            LogoutCommand(refresh_token="unknown-token"), uow=uow
        )  # no raise


class ListUsersPaginationApplicationTests(unittest.IsolatedAsyncioTestCase):
    async def test_list_users_paginates_and_reports_total(self) -> None:
        service, uow = make_user_service()
        for i in range(3):
            await service.invite_user(
                InviteUserCommand(
                    organization_id=None,
                    role=Role.FOUNDER,
                    email=f"user{i}@example.com",
                    phone=None,
                    full_name=f"User {i}",
                    actor=make_actor(),
                ),
                uow=uow,
            )

        page = await service.list_users(
            ListUsersQuery(page_request=OffsetPageRequest(page=1, page_size=2)), uow=uow
        )
        self.assertEqual(page.total, 3)
        self.assertEqual(len(page.data), 2)

    async def test_list_users_filters_by_role(self) -> None:
        service, uow = make_user_service()
        await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="founder@example.com",
                phone=None,
                full_name="Founder One",
                actor=make_actor(),
            ),
            uow=uow,
        )
        await service.invite_user(
            InviteUserCommand(
                organization_id=VALID_ORG_ULID,
                role=Role.ORG_ADMIN,
                email="admin@example.com",
                phone=None,
                full_name="Admin One",
                actor=make_actor(),
            ),
            uow=uow,
        )

        page = await service.list_users(
            ListUsersQuery(
                page_request=OffsetPageRequest(),
                filters=[FilterCondition(field="role", op="eq", value="FOUNDER")],
            ),
            uow=uow,
        )
        self.assertEqual(page.total, 1)
        self.assertEqual(page.data[0].full_name, "Founder One")


class UserStatsApplicationTests(unittest.IsolatedAsyncioTestCase):
    """ADR-0020: `get_user_stats`, backing `platform_audit.PlatformStatsApplicationService`."""

    async def test_reports_total_status_breakdown_mau_and_created_today(self) -> None:
        service, uow = make_user_service()
        active_recent = await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="active-recent@example.com",
                phone=None,
                full_name="Active Recent",
                actor=make_actor(),
            ),
            uow=uow,
        )
        active_stale = await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="active-stale@example.com",
                phone=None,
                full_name="Active Stale",
                actor=make_actor(),
            ),
            uow=uow,
        )
        await service.invite_user(
            InviteUserCommand(
                organization_id=None,
                role=Role.FOUNDER,
                email="never-logged-in@example.com",
                phone=None,
                full_name="Never Logged In",
                actor=make_actor(),
            ),
            uow=uow,
        )
        # Test-only direct mutation of the fake repository's stored aggregates — the same
        # shortcut `LoginTests`/`AccountLockoutApplicationTests` already use elsewhere in this
        # file (e.g. `user.status = UserStatus.DISABLED`) rather than driving a full login flow
        # just to set `last_login_at`.
        uow.users.by_id[active_recent.id].last_login_at = datetime(
            2026, 1, 20, tzinfo=timezone.utc
        )
        uow.users.by_id[active_stale.id].last_login_at = datetime(
            2025, 11, 1, tzinfo=timezone.utc
        )

        stats = await service.get_user_stats(
            since_today=datetime(2026, 1, 1, tzinfo=timezone.utc),
            mau_since=datetime(2025, 12, 1, tzinfo=timezone.utc),
            uow=uow,
        )

        self.assertEqual(stats.total, 3)
        self.assertEqual(stats.by_status, {"invited": 3})
        self.assertEqual(stats.monthly_active, 1)  # only active_recent is within mau_since
        self.assertEqual(stats.created_today, 3)  # all invited "now" in this fixed-clock test


def make_org_admin_actor(org_id: str = VALID_ORG_ULID) -> Principal:
    return Principal(user_id="org-admin-1", role=Role.ORG_ADMIN, org_id=org_id)


class CreateUserWithTemporaryPasswordTests(unittest.IsolatedAsyncioTestCase):
    """ADR-0017/ADR-0003 Extension: `UserApplicationService.
    create_user_with_temporary_password` — the primitive both new cross-context provisioning
    ports (organization onboarding, Parent/Driver registration) call."""

    async def test_creates_an_active_user_with_forced_password_change(self) -> None:
        service, uow = make_user_service()
        dto, temporary_password = await service.create_user_with_temporary_password(
            CreateUserWithTemporaryPasswordCommand(
                organization_id=VALID_ORG_ULID,
                role=Role.PARENT,
                email="parent@example.com",
                phone=None,
                full_name="Fatima Hassan",
                actor=make_org_admin_actor(),
            ),
            uow=uow,
        )
        self.assertEqual(dto.status, "active")
        self.assertTrue(dto.is_password_change_required)
        self.assertTrue(temporary_password)
        self.assertEqual(uow.commit_count, 1)

    async def test_temporary_password_actually_authenticates(self) -> None:
        """The generated plaintext password must be the *real* credential — hashed and stored
        such that logging in with it succeeds, not just a cosmetic return value."""
        service, uow = make_user_service()
        dto, temporary_password = await service.create_user_with_temporary_password(
            CreateUserWithTemporaryPasswordCommand(
                organization_id=VALID_ORG_ULID,
                role=Role.DRIVER,
                email="driver@example.com",
                phone=None,
                full_name="Ahmed Yusuf",
                actor=make_org_admin_actor(),
            ),
            uow=uow,
        )
        stored = await uow.users.get(UserId(dto.id))
        self.assertIsNotNone(stored)
        hasher = Pbkdf2PasswordHasher(iterations=1_000)
        self.assertTrue(hasher.verify(temporary_password, stored.password_hash))

    async def test_records_three_events_invited_temp_password_set_activated(self) -> None:
        service, uow = make_user_service()
        await service.create_user_with_temporary_password(
            CreateUserWithTemporaryPasswordCommand(
                organization_id=VALID_ORG_ULID,
                role=Role.PARENT,
                email="parent2@example.com",
                phone=None,
                full_name="Fatima Hassan",
                actor=make_org_admin_actor(),
            ),
            uow=uow,
        )
        event_types = [e.event_type for e in uow.recorded_events]
        self.assertEqual(
            event_types, ["UserInvited", "UserTemporaryPasswordSet", "UserActivated"]
        )

    async def test_org_admin_may_create_parent_driver_or_org_admin(self) -> None:
        service, uow = make_user_service()
        for role in (Role.PARENT, Role.DRIVER, Role.ORG_ADMIN):
            dto, _password = await service.create_user_with_temporary_password(
                CreateUserWithTemporaryPasswordCommand(
                    organization_id=VALID_ORG_ULID,
                    role=role,
                    email=f"{role.value.lower()}@example.com",
                    phone=None,
                    full_name="Someone",
                    actor=make_org_admin_actor(),
                ),
                uow=uow,
            )
            self.assertEqual(dto.role, role.value)

    async def test_org_admin_cannot_create_a_platform_staff_role(self) -> None:
        service, uow = make_user_service()
        with self.assertRaises(AuthorizationError):
            await service.create_user_with_temporary_password(
                CreateUserWithTemporaryPasswordCommand(
                    organization_id=VALID_ORG_ULID,
                    role=Role.SUPPORT_STAFF,
                    email="staff@example.com",
                    phone=None,
                    full_name="Someone",
                    actor=make_org_admin_actor(),
                ),
                uow=uow,
            )
        self.assertEqual(uow.commit_count, 0)

    async def test_org_admin_cannot_create_a_user_for_another_organization(self) -> None:
        service, uow = make_user_service()
        other_org = "01J8Z3K9G6X8YV5T4N2R7QW3AA"
        with self.assertRaises(AuthorizationError):
            await service.create_user_with_temporary_password(
                CreateUserWithTemporaryPasswordCommand(
                    organization_id=other_org,
                    role=Role.PARENT,
                    email="parent3@example.com",
                    phone=None,
                    full_name="Someone",
                    actor=make_org_admin_actor(org_id=VALID_ORG_ULID),
                ),
                uow=uow,
            )
        self.assertEqual(uow.commit_count, 0)

    async def test_founder_is_unrestricted_by_the_new_org_admin_scope_check(self) -> None:
        """`_enforce_creation_scope` applies only to an `org_admin` actor — Founder's existing,
        unrestricted invite latitude (used for RAAD-staff account creation generally) must be
        completely unaffected by this ADR."""
        service, uow = make_user_service()
        dto, _password = await service.create_user_with_temporary_password(
            CreateUserWithTemporaryPasswordCommand(
                organization_id=None,
                role=Role.REGIONAL_MANAGER,
                email="regional@example.com",
                phone=None,
                full_name="Someone",
                actor=make_actor(),  # Role.FOUNDER
            ),
            uow=uow,
        )
        self.assertEqual(dto.role, "REGIONAL_MANAGER")


class InviteUserScopeEnforcementTests(unittest.IsolatedAsyncioTestCase):
    """The same `_enforce_creation_scope` restriction also guards the pre-existing
    `invite_user`/`InviteUserCommand` path — an `org_admin` gaining `iam.users.create`
    (ADR-0017's RBAC grant) must not be able to invite an out-of-scope role/organization via
    the plain invite flow either."""

    async def test_org_admin_invite_outside_own_org_is_rejected(self) -> None:
        service, uow = make_user_service()
        other_org = "01J8Z3K9G6X8YV5T4N2R7QW3AA"
        with self.assertRaises(AuthorizationError):
            await service.invite_user(
                InviteUserCommand(
                    organization_id=other_org,
                    role=Role.PARENT,
                    email="parent@example.com",
                    phone=None,
                    full_name="Someone",
                    actor=make_org_admin_actor(org_id=VALID_ORG_ULID),
                ),
                uow=uow,
            )

    async def test_org_admin_invite_of_founder_role_is_rejected(self) -> None:
        service, uow = make_user_service()
        with self.assertRaises(AuthorizationError):
            await service.invite_user(
                InviteUserCommand(
                    organization_id=VALID_ORG_ULID,
                    role=Role.FOUNDER,
                    email="wannabe-founder@example.com",
                    phone=None,
                    full_name="Someone",
                    actor=make_org_admin_actor(),
                ),
                uow=uow,
            )


class ResetPasswordToTemporaryTests(unittest.IsolatedAsyncioTestCase):
    """ADR-0017 Amendment: administrator-initiated regeneration for an *existing* user —
    `POST /users/{user_id}/reset-password`'s underlying use-case."""

    async def test_generates_new_temporary_password_and_forces_change(self) -> None:
        service, uow = make_user_service()
        created_dto, _old_password = await service.create_user_with_temporary_password(
            CreateUserWithTemporaryPasswordCommand(
                organization_id=VALID_ORG_ULID,
                role=Role.ORG_ADMIN,
                email="org-admin@example.com",
                phone=None,
                full_name="Amina Warsame",
                actor=make_actor(),
            ),
            uow=uow,
        )

        dto, new_password = await service.reset_password_to_temporary(
            ResetPasswordToTemporaryCommand(user_id=created_dto.id, actor=make_actor()),
            uow=uow,
        )
        self.assertEqual(dto.id, created_dto.id)
        self.assertTrue(dto.is_password_change_required)
        self.assertTrue(new_password)

    async def test_new_password_authenticates_and_old_one_no_longer_does(self) -> None:
        service, uow = make_user_service()
        created_dto, old_password = await service.create_user_with_temporary_password(
            CreateUserWithTemporaryPasswordCommand(
                organization_id=VALID_ORG_ULID,
                role=Role.ORG_ADMIN,
                email="org-admin2@example.com",
                phone=None,
                full_name="Amina Warsame",
                actor=make_actor(),
            ),
            uow=uow,
        )
        _dto, new_password = await service.reset_password_to_temporary(
            ResetPasswordToTemporaryCommand(user_id=created_dto.id, actor=make_actor()),
            uow=uow,
        )
        stored = await uow.users.get(UserId(created_dto.id))
        hasher = Pbkdf2PasswordHasher(iterations=1_000)
        self.assertTrue(hasher.verify(new_password, stored.password_hash))
        self.assertFalse(hasher.verify(old_password, stored.password_hash))

    async def test_revokes_every_existing_refresh_token_for_the_user(self) -> None:
        service, uow = make_user_service()
        created_dto, _password = await service.create_user_with_temporary_password(
            CreateUserWithTemporaryPasswordCommand(
                organization_id=VALID_ORG_ULID,
                role=Role.ORG_ADMIN,
                email="org-admin3@example.com",
                phone=None,
                full_name="Amina Warsame",
                actor=make_actor(),
            ),
            uow=uow,
        )
        # A token "already issued and committed earlier" - drain its own RefreshTokenIssued
        # event immediately, exactly as it would already be pulled/recorded by whatever earlier
        # login call actually created it.
        token = RefreshToken.issue(
            id=RefreshTokenId("01J8Z3K9G6X8YV5T4N2R7QW3TK"),
            user_id=UserId(created_dto.id),
            token_hash="a" * 64,
            expires_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
            clock=FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc)),
        )
        token.pull_domain_events()
        uow.refresh_tokens.add(token)

        await service.reset_password_to_temporary(
            ResetPasswordToTemporaryCommand(user_id=created_dto.id, actor=make_actor()),
            uow=uow,
        )
        self.assertTrue(token.is_revoked)

    async def test_raises_not_found_for_unknown_user(self) -> None:
        service, uow = make_user_service()
        with self.assertRaises(NotFoundError):
            await service.reset_password_to_temporary(
                ResetPasswordToTemporaryCommand(
                    user_id=NON_EXISTENT_USER_ID, actor=make_actor()
                ),
                uow=uow,
            )

    async def test_records_temporary_password_set_and_refresh_token_revoked_events(
        self,
    ) -> None:
        service, uow = make_user_service()
        created_dto, _password = await service.create_user_with_temporary_password(
            CreateUserWithTemporaryPasswordCommand(
                organization_id=VALID_ORG_ULID,
                role=Role.ORG_ADMIN,
                email="org-admin4@example.com",
                phone=None,
                full_name="Amina Warsame",
                actor=make_actor(),
            ),
            uow=uow,
        )
        token = RefreshToken.issue(
            id=RefreshTokenId("01J8Z3K9G6X8YV5T4N2R7QW3TM"),
            user_id=UserId(created_dto.id),
            token_hash="b" * 64,
            expires_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
            clock=FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc)),
        )
        token.pull_domain_events()
        uow.refresh_tokens.add(token)
        uow.recorded_events.clear()

        await service.reset_password_to_temporary(
            ResetPasswordToTemporaryCommand(user_id=created_dto.id, actor=make_actor()),
            uow=uow,
        )
        event_types = [e.event_type for e in uow.recorded_events]
        self.assertEqual(event_types, ["UserTemporaryPasswordSet", "RefreshTokenRevoked"])


class DriverLoginPhoneAndProfileSyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_accepts_local_and_spaced_somali_phone_formats(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        auth_service, auth_uow, hasher = make_auth_service(clock)
        driver_user = User(
            id=UserId("01J8Z3K9G6X8YV5T4N2R7QW3D1"),
            organization_id=OrganizationId(VALID_ORG_ULID),
            role=Role.DRIVER,
            email=None,
            phone=PhoneNumber("+252615123456"),
            full_name="Asad Cali",
            status=UserStatus.ACTIVE,
            created_at=clock.now(),
            updated_at=clock.now(),
            password_hash=hasher.hash("driver-secret-pw"),
        )
        auth_uow.users.add(driver_user)
        for identifier in ("0615123456", "615123456", "252615123456", "+252 615 123 456"):
            res = await auth_service.login(
                LoginCommand(email=None, phone=identifier, plain_password="driver-secret-pw"),
                uow=auth_uow,
            )
            self.assertEqual(res.user.id, str(driver_user.id))

    async def test_login_malformed_identifier_raises_authentication_error(self) -> None:
        clock = FixedClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        auth_service, uow, _hasher = make_auth_service(clock)
        with self.assertRaises(AuthenticationError):
            await auth_service.login(
                LoginCommand(email="not-an-email", phone=None, plain_password="anything"),
                uow=uow,
            )

    async def test_update_linked_profile_syncs_name_and_phone(self) -> None:
        user_service, uow = make_user_service()
        created_dto, _pw = await user_service.create_user_with_temporary_password(
            CreateUserWithTemporaryPasswordCommand(
                organization_id=VALID_ORG_ULID,
                role=Role.DRIVER,
                email=None,
                phone="+252615000001",
                full_name="Old Name",
                actor=make_actor(),
            ),
            uow=uow,
        )
        updated = await user_service.update_linked_profile(
            UpdateLinkedUserProfileCommand(
                user_id=created_dto.id,
                full_name="Asad Maxamed",
                phone="0615999888",
                update_phone=True,
                actor=make_actor(),
            ),
            uow=uow,
        )
        self.assertIsNotNone(updated)
        assert updated is not None
        self.assertEqual(updated.full_name, "Asad Maxamed")
        self.assertEqual(updated.phone, "+252615999888")


if __name__ == "__main__":
    unittest.main()
