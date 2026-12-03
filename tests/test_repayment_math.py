import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "core"))
from repayment_math import build_installment_amounts, fifo_payment_allocations


class RepaymentMathTests(unittest.TestCase):
    def test_paise_remainder_is_distributed_and_total_is_exact(self):
        amounts = build_installment_amounts("100.00", 3)
        self.assertEqual(amounts, [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")])
        self.assertEqual(sum(amounts), Decimal("100.00"))

    def test_single_payment_spans_multiple_installments(self):
        allocations, credit = fifo_payment_allocations(
            [(1, "200.00")],
            [(11, 1, "45.00"), (12, 2, "45.00"), (13, 3, "45.00"), (14, 4, "45.00"), (15, 5, "45.00")]
        )
        self.assertEqual([row[3] for row in allocations], [
            Decimal("45.00"), Decimal("45.00"), Decimal("45.00"), Decimal("45.00"), Decimal("20.00")
        ])
        self.assertEqual(credit, {})

    def test_multiple_transactions_are_allocated_chronologically(self):
        allocations, credit = fifo_payment_allocations(
            [(1, "30.00"), (2, "40.00")],
            [(11, 1, "50.00"), (12, 2, "50.00")]
        )
        self.assertEqual(allocations, [
            (1, 11, 1, Decimal("30.00")),
            (2, 11, 1, Decimal("20.00")),
            (2, 12, 2, Decimal("20.00")),
        ])
        self.assertEqual(credit, {})

    def test_remainder_is_reported_as_credit(self):
        allocations, credit = fifo_payment_allocations(
            [(1, "120.00")],
            [(11, 1, "50.00"), (12, 2, "50.00")]
        )
        self.assertEqual(sum(row[3] for row in allocations), Decimal("100.00"))
        self.assertEqual(credit, {1: Decimal("20.00")})


if __name__ == "__main__":
    unittest.main()
