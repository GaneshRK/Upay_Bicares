import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "core"))
from repayment_math import build_installment_amounts, fifo_payment_allocations, interest_first_payment_ledger
from datetime import date, timedelta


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

    def test_interest_first_extra_payment_reduces_principal_immediately(self):
        start = date(2026, 12, 5)
        due_dates = [start + timedelta(days=7 * i) for i in range(5)]
        ledger = interest_first_payment_ledger(
            [(1, "967.00", due_dates[0])], due_dates, ["67.00"] * 5, "1000.00",
            principal_components=["200.00"] * 5, as_of=due_dates[0],
        )
        self.assertEqual(ledger['payment_splits'][1]['interest_paid'], "67.00")
        self.assertEqual(ledger['payment_splits'][1]['principal_reduction'], "900.00")
        self.assertEqual(ledger['principal_remaining'], Decimal("100.00"))
        self.assertEqual(ledger['current_outstanding'], Decimal("100.00"))
        next_week = interest_first_payment_ledger(
            [(1, "967.00", due_dates[0])], due_dates, ["67.00"] * 5, "1000.00",
            principal_components=["200.00"] * 5, as_of=due_dates[1],
        )
        self.assertEqual(next_week['current_outstanding'], Decimal("167.00"))
        self.assertEqual(next_week['weekly_installment_amount'], Decimal("167.00"))

    def test_weekly_interest_revisions_only_apply_from_effective_week(self):
        start = date(2026, 1, 6)
        due_dates = [start + timedelta(days=7 * i) for i in range(10)]
        first_eight_rates = [Decimal("175.00"), Decimal("175.00")] + [Decimal("262.00")] * 6
        first_eight_payments = [
            (week + 1, Decimal("500.00"), due_dates[week]) for week in range(8)
        ]
        first_eight = interest_first_payment_ledger(
            first_eight_payments, due_dates, first_eight_rates + [Decimal("262.00")] * 2,
            Decimal("5000.00"), principal_components=[Decimal("500.00")] * 10,
            as_of=due_dates[7],
        )
        splits = first_eight['payment_splits']
        self.assertEqual(splits[1]['interest_paid'], '175.00')
        self.assertEqual(splits[2]['interest_paid'], '175.00')
        self.assertEqual(splits[3]['interest_paid'], '262.00')
        self.assertEqual(splits[3]['principal_reduction'], '238.00')
        self.assertEqual(first_eight['principal_remaining'], Decimal('2922.00'))

        # At week 9 the rate changes again to ₹300. Restore the exact historical
        # per-week interest paid from frozen snapshots, then apply the new rate.
        frozen_interest_paid = [Decimal('0.00')] * 10
        for split in splits.values():
            for period in split['interest_periods']:
                index = int(period['week']) - 1
                frozen_interest_paid[index] += Decimal(period['amount'])
        revised_rates = [Decimal('175.00'), Decimal('175.00')] + [Decimal('262.00')] * 6 + [Decimal('300.00')] * 2
        week_nine = interest_first_payment_ledger(
            [(9, Decimal('500.00'), due_dates[8])], due_dates, revised_rates,
            Decimal('5000.00'), principal_components=[Decimal('500.00')] * 10,
            as_of=due_dates[8], starting_principal_remaining=first_eight['principal_remaining'],
            starting_interest_paid=frozen_interest_paid, frozen_splits=splits,
        )
        self.assertEqual(week_nine['payment_splits'][9]['interest_paid'], '300.00')
        self.assertEqual(week_nine['payment_splits'][9]['principal_reduction'], '200.00')
        self.assertEqual(revised_rates[0], Decimal('175.00'))
        self.assertEqual(revised_rates[1], Decimal('175.00'))
        self.assertTrue(all(rate == Decimal('262.00') for rate in revised_rates[2:8]))
        self.assertEqual(revised_rates[8], Decimal('300.00'))

    def test_next_payment_clears_final_interest_and_remaining_principal(self):
        start = date(2026, 12, 5)
        due_dates = [start + timedelta(days=7 * i) for i in range(5)]
        ledger = interest_first_payment_ledger(
            [(1, "967.00", due_dates[0]), (2, "167.00", due_dates[1])],
            due_dates, ["67.00"] * 5, "1000.00",
            principal_components=["200.00"] * 5, as_of=due_dates[4],
        )
        self.assertEqual(ledger['principal_remaining'], Decimal("0.00"))
        self.assertEqual(ledger['interest_due'], Decimal("0.00"))
        self.assertEqual(ledger['current_outstanding'], Decimal("0.00"))

    def test_partial_payment_is_applied_to_interest_before_principal(self):
        start = date(2026, 12, 5)
        due_dates = [start + timedelta(days=7 * i) for i in range(5)]
        ledger = interest_first_payment_ledger(
            [(1, "165.00", due_dates[0])], due_dates, ["67.00"] * 5, "1000.00",
            principal_components=["200.00"] * 5, as_of=due_dates[1],
        )
        self.assertEqual(ledger['payment_splits'][1]['interest_paid'], "67.00")
        self.assertEqual(ledger['payment_splits'][1]['principal_reduction'], "98.00")
        self.assertEqual(ledger['principal_remaining'], Decimal("902.00"))
        self.assertEqual(ledger['interest_due'], Decimal("67.00"))
        self.assertEqual(ledger['current_outstanding'], Decimal("969.00"))


if __name__ == "__main__":
    unittest.main()
