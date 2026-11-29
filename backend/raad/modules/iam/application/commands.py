"""IAM application commands (Backend LLD §4.2 "intent DTOs"). Immutable request objects
describing what the caller wants done. Admin/self-service commands carry the calling
`Principal` as `actor`, matching the LLD's own contract-skeleton shape exactly (`Command
StartTrip { trip_id, driver_id, actor: Principal }`). Login/refresh/logout are
credential/token-based instead — there's no authenticated actor yet at that point (that's the
point of `LoginCommand`), and refresh/logout are identified purely by the presented token.
"""

from __future__ import annotations

from dataclasses import dataclass

from raad.core.tenancy.principal import Principal, Role


@dataclass(frozen=True)
class InviteUserCommand:
    organization_id: str | None
    role: Role
    email: str | None
    phone: str | None
    full_name: str
    actor: Principal


@dataclass(frozen=True)
class CreateUserWithTemporaryPasswordCommand:
    """ADR-0017/ADR-0003 Extension: generates and hands off a one-time credential, rather than
    the plain `invite`/no-password flow `InviteUserCommand` covers. Used by the two new
    cross-context provisioning ports (`organization`'s Org Admin onboarding,
    `transport_ops`'s Parent/Driver registration) — `iam` itself has no knowledge of either
    caller, matching ADR-0003's "from `iam`'s perspective this is just 'create a user'"
    framing."""

    organization_id: str | None
    role: Role
    email: str | None
    phone: str | None
    full_name: str
    actor: Principal
    initial_password: str | None = None


@dataclass(frozen=True)
class ActivateUserCommand:
    user_id: str
    actor: Principal


@dataclass(frozen=True)
class DisableUserCommand:
    user_id: str
    actor: Principal


@dataclass(frozen=True)
class ChangePasswordCommand:
    user_id: str
    new_plain_password: str
    actor: Principal
    current_plain_password: str | None = None


@dataclass(frozen=True)
class ResetPasswordToTemporaryCommand:
    """ADR-0017 Amendment: administrator-initiated regeneration for an *existing* user who has
    lost their temporary (or any) password — as opposed to `CreateUserWithTemporaryPasswordCommand`,
    which only ever applies to a brand-new invite. No `new_plain_password` field: the password
    itself is generated server-side (`_generate_temporary_password`), never chosen by the
    admin calling this."""

    user_id: str
    actor: Principal


@dataclass(frozen=True)
class EnableMfaCommand:
    user_id: str
    actor: Principal


@dataclass(frozen=True)
class DisableMfaCommand:
    user_id: str
    actor: Principal


@dataclass(frozen=True)
class UpdateLinkedUserProfileCommand:
    user_id: str
    full_name: str | None = None
    phone: str | None = None
    update_phone: bool = False
    email: str | None = None
    update_email: bool = False
    raise_on_conflict: bool = False
    expected_role: Role | None = None
    actor: Principal | None = None


@dataclass(frozen=True)
class LoginCommand:
    email: str | None
    phone: str | None
    plain_password: str
    #: ADR-0019: extracted by the router from the raw HTTP request (`User-Agent` header, the
    #: same `x-real-ip`-then-`request.client.host` idiom `RateLimitMiddleware` already
    #: establishes) — never resolved here, keeping this application layer framework-free.
    user_agent: str | None = None
    ip_address: str | None = None


@dataclass(frozen=True)
class RefreshAccessTokenCommand:
    refresh_token: str
    #: ADR-0019: see `LoginCommand`'s identical fields — refresh also issues a new
    #: `RefreshToken` (rotation), so the same session-cap enforcement and device capture apply.
    user_agent: str | None = None
    ip_address: str | None = None


@dataclass(frozen=True)
class LogoutCommand:
    refresh_token: str


@dataclass(frozen=True)
class RevokeSessionCommand:
    """ADR-0019: `DELETE /auth/sessions/{id}`. `user_id` is always the caller's own — the
    application service verifies the target `RefreshToken.user_id` matches it before revoking,
    raising `NotFoundError` (never `AuthorizationError`) on any mismatch, the same 404-over-403
    posture this codebase already uses everywhere else for "don't confirm existence of another
    principal's data"."""

    user_id: str
    session_id: str


@dataclass(frozen=True)
class GrantRolePermissionCommand:
    """Backs the RBAC permission matrix's documented "editable by Founder... without code
    change" requirement (Database Design §4.4). No approved HTTP route exists for this yet
    (API Contracts documents no `/admin/roles` or similar surface) — reachable at the
    application layer only, the same "use-case exists, no approved endpoint yet" posture
    `billing.application.commands.OpenOrganizationSubscriptionCommand` already establishes.
    Enforcement of "only Founder may call this" belongs to whichever future route wires it, via
    `require_permission` itself — not re-implemented here."""

    role: Role
    permission: str
    actor: Principal


@dataclass(frozen=True)
class RevokeRolePermissionCommand:
    role: Role
    permission: str
    actor: Principal
