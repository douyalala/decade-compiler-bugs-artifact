"""Check exact tails against exhaustive report-level assignment enumeration."""

import unittest
from decimal import Decimal, localcontext
from itertools import combinations, product

if __package__:
    from .lift_exact import by, upper_tail
else:
    from lift_exact import by, upper_tail


def overlaps(n, x, y):
    return [sum(i < y for i in subset) for subset in combinations(range(n), x)]


class ExactTests(unittest.TestCase):
    def test_single(self):
        for n in range(1, 9):
            for x, y in product(range(n + 1), repeat=2):
                observed = overlaps(n, x, y)
                for c in set(observed):
                    expected = Decimal(sum(j >= c for j in observed)) / len(observed)
                    self.assertEqual(upper_tail([(1, n, x, y, c)]), expected)

    def test_stratified(self):
        for x1, y1, x2, y2 in product(range(5), range(5), range(4), range(4)):
            first = overlaps(4, x1, y1)
            second = overlaps(3, x2, y2)
            sums = [a + b for a, b in product(first, second)]
            for c1, c2 in product(set(first), set(second)):
                expected = Decimal(sum(j >= c1 + c2 for j in sums)) / len(sums)
                strata = [(1, 4, x1, y1, c1), (2, 3, x2, y2, c2)]
                self.assertEqual(upper_tail(strata), expected)

    def test_by(self):
        with localcontext() as ctx:
            ctx.prec = 60
            ps = list(map(Decimal, ["1", "0.01", "0.001", "0.01"]))
            expected = [Decimal(1), Decimal(1) / 36, Decimal(1) / 120, Decimal(1) / 36]
            for p, q in zip(by(ps), expected):
                self.assertLess(abs(p - q), Decimal("1e-56"))
            self.assertEqual(by([Decimal("1e-600"), Decimal(1)])[0], Decimal("3e-600"))


if __name__ == "__main__":
    unittest.main()
