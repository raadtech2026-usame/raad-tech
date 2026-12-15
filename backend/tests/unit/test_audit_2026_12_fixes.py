"""ADR-0063 - regression tests for the December 2026 audit fixes."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone

from raad.core.errors.exceptions import DomainError
from raad.core.policies.organization_access import is_safety_capability
from raad.core.tenancy.principal import Role
from raad.core.time.clock import Clock
from raad.modules.billing.domain.entities import Invoice, InvoiceStatus
from raad.modules.billing.domain.value_objects import (
    InvoiceId,
    Money,
    OrganizationId,
    SubscriptionId,
)

ULID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
NOW = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)


class _FixedClock(Clock):
    def now(self) -> datetime:
        return NOW


def _issue(amount: float) -> Invoice:
    return Invoice.issue(
        id=InvoiceId(ULID),
        organization_id=OrganizationId(ULID),
        subscription_id=SubscriptionId(ULID),
        amount=Money(amount=amount, currency="USD"),
        period_start=date(2026, 12, 16),
        period_end=date(2027, 1, 16),
        due_at=None,
        clock=_FixedClock(),
    )


class ZeroAmountInvoiceTests(unittest.TestCase):
    def test_free_invoice_is_settled_at_issue(self) -> None:
        self.assertEqual(_issue(0).status, InvoiceStatus.PAID)

    def test_priced_invoice_still_waits_for_payment(self) -> None:
        self.assertEqual(_issue(25).status, InvoiceStatus.ISSUED)


class SafetyRouteTests(unittest.TestCase):
    def assert_open(self, role: Role, method: str, path: str) -> None:
        self.assertTrue(is_safety_capability(role=role, method=method, path=path), path)

    def assert_gated(self, role: Role, method: str, path: str) -> None:
        self.assertFalse(is_safety_capability(role=role, method=method, path=path), path)

    def test_live_safety_stays_open(self) -> None:
        self.assert_open(Role.PARENT, "GET", f"/api/v1/tracking/vehicles/{ULID}/latest")
        self.assert_open(Role.PARENT, "WS", "/ws/tracking")
        self.assert_open(Role.DRIVER, "POST", f"/api/v1/trips/{ULID}/start")
        self.assert_open(Role.DRIVER, "POST", f"/api/v1/trips/{ULID}/end")
        self.assert_open(Role.PARENT, "GET", "/api/v1/notifications")
        self.assert_open(Role.ORG_ADMIN, "POST", f"/api/v1/safety-alerts/{ULID}/acknowledge")

    def test_the_dashboard_still_closes(self) -> None:
        self.assert_gated(Role.ORG_ADMIN, "GET", f"/api/v1/tracking/vehicles/{ULID}/latest")
        self.assert_gated(Role.ORG_ADMIN, "WS", "/ws/tracking")
        self.assert_gated(Role.PARENT, "GET", f"/api/v1/tracking/trips/{ULID}/positions")
        self.assert_gated(Role.ORG_ADMIN, "GET", "/api/v1/students")
        self.assert_gated(Role.DRIVER, "POST", "/api/v1/trips")
        self.assert_gated(Role.PARENT, "POST", f"/api/v1/trips/{ULID}/start")


if __name__ == "__main__":
    unittest.main()
