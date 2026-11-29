"""ORM ↔ Domain mappers for `iam` (Backend LLD §7.1 "aggregate-in/aggregate-out"; §17 `db`).
Mappers own **every** conversion between SQLAlchemy rows and domain objects — repositories
(`repositories.py`) never construct or read ORM columns directly outside calling these
functions, and never return an ORM model to a caller.

Role casing: see `models.py`'s module docstring — `Role.value` is upper-case
(`core.tenancy.principal`, Phase 4.3), the approved DB column is lower-case (Database Design
§4.3). `.lower()`/`.upper()` here is the single translation point; every `Role` member's
value is already its snake_case DB form upper-cased (`REGIONAL_MANAGER` ↔ `regional_manager`),
so a plain case-fold round-trips exactly.
"""

from __future__ import annotations

from datetime import datetime, timezone

from raad.core.tenancy.principal import Role
from raad.modules.iam.domain.entities import RefreshToken, User
from raad.modules.iam.domain.value_objects import (
    Email,
    OrganizationId,
    PhoneNumber,
    RefreshTokenId,
    UserId,
    UserStatus,
    normalize_phone_identifier,
)
from raad.modules.iam.infra.models import RefreshTokenModel, UserModel


def _naive(value: datetime | None) -> datetime | None:
    """Strips tzinfo before a domain-computed timestamp crosses into a `DateTime(timezone=
    False)` column (ADR-0002) — the same pattern `core.events.outbox.OutboxWriter.write()`
    already applies to `DomainEvent.occurred_at`. `Clock.now()` (`SystemClock`) and JWT-decoded
    claims are tz-aware in memory; the DB column is naive-UTC-by-convention
    (`core.db.mixins.utcnow`'s own discipline) — without this, inserting e.g.
    `RefreshToken.expires_at` raises `asyncpg.exceptions.DataError` ("can't subtract
    offset-naive and offset-aware datetimes"), caught by this phase's PostgreSQL integration
    tests."""
    return value.replace(tzinfo=None) if value is not None and value.tzinfo else value


def _aware_utc(value: datetime | None) -> datetime | None:
    """The inverse of `_naive` above, applied on the read side. `core.db.mixins.utcnow`'s own
    naive-storage convention is that every stored datetime *is* UTC — so a value read back from
    a `DateTime(timezone=False)` column is re-stamped `tzinfo=timezone.utc` rather than left
    naive, keeping a reloaded domain object's datetime fields directly comparable to a
    `Clock.now()`-derived value (`SystemClock` is tz-aware) without every call site needing to
    know which construction path produced the instance. Regression: `RefreshToken.is_expired`
    (`domain/entities.py`) compares `clock.now() >= self.expires_at` — before this helper
    existed, a `RefreshToken` reloaded via `model_to_refresh_token` carried a naive `expires_at`
    read straight off the model, so every real `POST /auth/refresh` call raised `TypeError:
    can't compare offset-naive and offset-aware datetimes` the moment it checked expiry against
    an actually-persisted token; a freshly-`.issue()`d, never-reloaded token never exercised this
    path, which is why no prior test caught it."""
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def user_to_model(user: User, *, existing: UserModel | None = None) -> UserModel:
    """Projects a `User` aggregate onto its ORM row. If `existing` is given, mutates and
    returns that same instance (so the SQLAlchemy session keeps tracking the one row it
    already knows about, rather than a duplicate) — otherwise constructs a new `UserModel`.
    """
    model = existing if existing is not None else UserModel(id=str(user.id))
    model.organization_id = (
        str(user.organization_id) if user.organization_id is not None else None
    )
    model.role = user.role.value.lower()
    model.email = str(user.email) if user.email is not None else None
    model.phone = str(user.phone) if user.phone is not None else None
    model.password_hash = user.password_hash
    model.full_name = user.full_name
    model.status = user.status.value
    model.mfa_enabled = user.mfa_enabled
    model.last_login_at = _naive(user.last_login_at)
    model.is_password_change_required = user.is_password_change_required
    model.failed_login_attempts = user.failed_login_attempts
    model.locked_until = _naive(user.locked_until)
    model.created_at = _naive(user.created_at)
    model.updated_at = _naive(user.updated_at)
    return model


def model_to_user(model: UserModel) -> User:
    """`_aware_utc` on every reloaded datetime field, mirroring `model_to_refresh_token`'s own
    already-established fix for the identical class of bug: `User.is_locked` (Priority 1 Item
    3, `PROJECT_STATUS.md`) compares `locked_until` directly against `Clock.now()` (tz-aware),
    so a `User` reloaded from this `DateTime(timezone=False)` column previously carried a naive
    `locked_until` and crashed with `TypeError: can't compare offset-naive and offset-aware
    datetimes` the moment an actually-persisted, locked account was checked — caught by
    `tests/integration/test_iam_repository.py`'s live-Postgres lockout round trip, the same way
    the `RefreshToken.is_expired` regression was originally caught (see `_aware_utc`'s own
    docstring). `created_at`/`updated_at`/`last_login_at` get the identical treatment
    preemptively — no call site compares them against `Clock.now()` today, but leaving them
    naive would silently reintroduce this exact bug the moment one did."""
    raw_id = model.id.strip()
    raw_org_id = model.organization_id.strip() if model.organization_id else None
    raw_email = model.email.strip() if model.email else None
    normalized_phone = (
        (normalize_phone_identifier(model.phone) or model.phone.strip())
        if model.phone and model.phone.strip()
        else None
    )
    return User(
        id=UserId(raw_id),
        organization_id=(
            OrganizationId(raw_org_id) if raw_org_id else None
        ),
        role=Role(model.role.strip().upper()),
        email=Email(raw_email) if raw_email else None,
        phone=PhoneNumber(normalized_phone) if normalized_phone else None,
        full_name=model.full_name,
        status=UserStatus(model.status),
        created_at=_aware_utc(model.created_at),
        updated_at=_aware_utc(model.updated_at),
        password_hash=model.password_hash,
        mfa_enabled=model.mfa_enabled,
        last_login_at=_aware_utc(model.last_login_at),
        is_password_change_required=model.is_password_change_required,
        failed_login_attempts=model.failed_login_attempts,
        locked_until=_aware_utc(model.locked_until),
    )


def refresh_token_to_model(
    token: RefreshToken, *, existing: RefreshTokenModel | None = None
) -> RefreshTokenModel:
    model = existing if existing is not None else RefreshTokenModel(id=str(token.id))
    model.user_id = str(token.user_id)
    model.token_hash = token.token_hash
    model.issued_at = _naive(token.issued_at)
    model.expires_at = _naive(token.expires_at)
    model.revoked_at = _naive(token.revoked_at)
    model.user_agent = token.user_agent
    model.ip_address = token.ip_address
    model.device_label = token.device_label
    return model


def model_to_refresh_token(model: RefreshTokenModel) -> RefreshToken:
    return RefreshToken(
        id=RefreshTokenId(model.id.strip()),
        user_id=UserId(model.user_id.strip()),
        token_hash=model.token_hash,
        issued_at=_aware_utc(model.issued_at),
        expires_at=_aware_utc(model.expires_at),
        revoked_at=_aware_utc(model.revoked_at),
        user_agent=model.user_agent,
        ip_address=model.ip_address,
        device_label=model.device_label,
    )
