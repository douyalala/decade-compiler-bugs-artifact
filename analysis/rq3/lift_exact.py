"""One-sided exact enrichment tests and Benjamini–Yekutieli adjustment."""

from decimal import Decimal
from functools import lru_cache
from math import comb


@lru_cache(maxsize=None)
def _denominator(n, x):
    return comb(n, x)


def _weights(n, x, y):
    """Coefficient j counts x-subsets meeting a fixed y-subset in j reports."""
    low, high = max(0, x + y - n), min(x, y)
    count = comb(y, low) * comb(n - y, x - low)
    weights = [0] * low + [count]
    for j in range(low, high):
        count = count * (x - j) * (y - j) // ((j + 1) * (n - y - x + j + 1))
        weights.append(count)
    assert sum(weights) == _denominator(n, x)
    return weights


def upper_tail(strata):
    """P(sum of overlaps >= observed), conditioning on each stratum's margins.

    Each (k, n, x, y, c) represents n reports with k components each, x
    carrying the token, y assigned the target, and c carrying both. For
    one stratum this is Fisher's exact test with the greater alternative.
    """
    observed = 0
    for k, n, x, y, c in strata:
        if not (k > 0 and n > 0 and max(0, x + y - n) <= c <= min(x, y) <= max(x, y) <= n):
            raise ValueError(f"Invalid stratum: {(k, n, x, y, c)}")
        observed += c
    if observed == 0:
        return Decimal(1)

    # Convolve integer counts before dividing to avoid underflow in small tails.
    poly = [1]
    total = 1
    for _, n, x, y, _ in strata:
        if not x or not y:
            continue  # Overlap is always zero in this stratum.
        counts = _weights(n, x, y)
        total *= _denominator(n, x)
        if poly == [1]:
            poly = counts
            continue
        result = [0] * (len(poly) + len(counts) - 1)
        for i, a in enumerate(counts):
            if a:
                for j, b in enumerate(poly):
                    result[i + j] += a * b
        poly = result
    assert sum(poly) == total
    return Decimal(sum(poly[observed:])) / total


def by(pvalues):
    """Return BY-adjusted p-values in the same order as the input family."""
    m = len(pvalues)
    if not m or any(not 0 <= p <= 1 for p in pvalues):
        raise ValueError("Expected a nonempty family of probabilities")
    factor = m * sum(Decimal(1) / rank for rank in range(1, m + 1))
    order = sorted(range(m), key=pvalues.__getitem__)
    running = Decimal(1)
    adjusted = [running] * m
    for rank in range(m, 0, -1):
        index = order[rank - 1]
        running = min(running, factor * pvalues[index] / rank)
        adjusted[index] = running
    return adjusted
