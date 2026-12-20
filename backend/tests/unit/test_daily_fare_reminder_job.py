"""ADR-0070: the reminder text and the job that tells Org Admins."""

from __future__ import annotations

import unittest
from datetime import date

from raad.interfaces.workers.daily_fare_reminders import reminder_text
from raad.modules.school_erp.application.daily_fares import MissingFareReminderDTO


def _reminder(days: int) -> MissingFareReminderDTO:
    return MissingFareReminderDTO(
        fare_id="f", organization_id="o", vehicle_id="v", currency="USD",
        missing_days=[date(2026, 9, d) for d in range(1, days + 1)],
        shortfall_amount="30.00", through=date(2026, 9, 15),
    )


class ReminderTextTests(unittest.TestCase):
    def test_names_the_bus_the_days_and_the_amount(self) -> None:
        title, body = reminder_text("Bus 7", _reminder(2))
        self.assertEqual(title, "Daily fare missing: Bus 7")
        self.assertIn("2 days", body)
        self.assertIn("2026-09-01, 2026-09-02", body)
        self.assertIn("30.00 USD", body)

    def test_singular_and_long_lists(self) -> None:
        self.assertIn("1 day ", reminder_text("Bus 7", _reminder(1))[1])
        self.assertIn("and 3 more", reminder_text("Bus 7", _reminder(8))[1])


if __name__ == "__main__":
    unittest.main()
