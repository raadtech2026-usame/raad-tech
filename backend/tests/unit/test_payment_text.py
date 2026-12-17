import unittest
from decimal import Decimal

from raad.modules.school_erp.application.payment_text import (
    normalise_somali_phone,
    parse_payment_text,
)


class NormalisePhoneTests(unittest.TestCase):
    def test_every_common_shape_becomes_one(self) -> None:
        for raw in ("0612345678", "061 234 5678", "252612345678", "+252612345678", "00252612345678"):
            self.assertEqual(normalise_somali_phone(raw), "+252612345678", raw)

    def test_not_a_mobile_number(self) -> None:
        for raw in ("12345", "+254712345678", ""):
            self.assertIsNone(normalise_somali_phone(raw), raw)


class ParsePaymentTextTests(unittest.TestCase):
    def test_finds_amount_phone_and_reference(self) -> None:
        p = parse_payment_text("You have received $25.50 from 0612345678. Ref: AB12CD34. Thanks")
        self.assertEqual(p.amount, Decimal("25.50"))
        self.assertEqual(p.currency, "USD")
        self.assertEqual(p.sender_phone, "+252612345678")
        self.assertEqual(p.reference, "AB12CD34")

    def test_amount_after_the_number_and_thousands_separator(self) -> None:
        p = parse_payment_text("Waxaad heshay 1,250 USD 0698765432")
        self.assertEqual((p.amount, p.currency), (Decimal("1250"), "USD"))
        self.assertEqual(p.sender_phone, "+252698765432")

    def test_two_different_amounts_or_numbers_are_never_guessed(self) -> None:
        p = parse_payment_text("Received $10 from 0612345678, balance $90 to 0698765432")
        self.assertIsNone(p.amount)
        self.assertIsNone(p.sender_phone)

    def test_the_same_amount_twice_is_still_one_amount(self) -> None:
        self.assertEqual(parse_payment_text("$10 sent. total $10").amount, Decimal("10"))

    def test_nothing_recognisable(self) -> None:
        p = parse_payment_text("hello")
        self.assertEqual((p.amount, p.currency, p.sender_phone, p.reference), (None,) * 4)


if __name__ == "__main__":
    unittest.main()
