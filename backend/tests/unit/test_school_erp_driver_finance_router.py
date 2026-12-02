from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from raad.core.errors.exceptions import AuthorizationError
from raad.core.tenancy.principal import Principal, Role
from raad.modules.school_erp.api.routers import _driver_finance_roster


class _SelfService:
    async def my_students(self, principal, *, vehicle_id, uow):
        self.vehicle_id = vehicle_id
        return [
            {
                "id": "student-paid",
                "full_name": "Amina",
                "vehicle_id": "bus-1",
                "vehicle_label": "Bus 1",
                "parent_name": "Halima",
            },
            {
                "id": "student-unpaid",
                "full_name": "Yusuf",
                "vehicle_id": "bus-1",
                "vehicle_label": "Bus 1",
                "parent_name": "Hassan",
            },
        ]


class _FinanceService:
    async def get_student_finance(self, student_id, *, school_erp_uow, transport_ops_uow):
        paid = student_id == "student-paid"
        amount_paid = "25.00" if paid else "10.00"
        balance = "0.00" if paid else "15.00"
        return SimpleNamespace(
            charges=[
                SimpleNamespace(
                    period="2026-12",
                    invoice_status="partial" if not paid else "paid",
                    amount="25.00",
                    amount_paid=amount_paid,
                    balance_due=balance,
                    currency="USD",
                    invoice_id=f"invoice-{student_id}",
                )
            ],
            payments=[],
            monthly_fee="25.00",
            monthly_fee_currency="USD",
            currency="USD",
        )


class DriverFinanceRosterTests(unittest.IsolatedAsyncioTestCase):
    async def test_roster_reports_only_driver_assigned_students_and_reconciled_paid_counts(self):
        service = _FinanceService()
        self_service = _SelfService()
        with patch("raad.modules.school_erp.api.routers._driver_finance_period", return_value="2026-12"):
            result = await _driver_finance_roster(
                principal=Principal(user_id="driver-1", role=Role.DRIVER, org_id="org-1"),
                vehicle_id="bus-1",
                self_service=self_service,
                service=service,
                school_erp_uow=object(),
                transport_ops_uow=object(),
            )

        self.assertEqual(self_service.vehicle_id, "bus-1")
        self.assertEqual([student.student_id for student in result.students], ["student-paid", "student-unpaid"])
        self.assertEqual(
            (result.totals.student_count, result.totals.billable_count, result.totals.paid_count, result.totals.unpaid_count),
            (2, 2, 1, 1),
        )
        self.assertEqual(result.totals.amounts_by_currency["USD"].billed_amount, "50.00")
        self.assertEqual(result.totals.amounts_by_currency["USD"].paid_amount, "35.00")
        self.assertEqual(result.totals.amounts_by_currency["USD"].balance_due, "15.00")

    async def test_non_driver_cannot_read_driver_finance_roster(self):
        with self.assertRaises(AuthorizationError):
            await _driver_finance_roster(
                principal=Principal(user_id="admin", role=Role.ORG_ADMIN, org_id="org-1"),
                vehicle_id=None,
                self_service=_SelfService(),
                service=_FinanceService(),
                school_erp_uow=object(),
                transport_ops_uow=object(),
            )


if __name__ == "__main__":
    unittest.main()
