"""Multiple-choice multidimensional knapsack with a serial pre-frost schedule."""
from decimal import Decimal
from functools import lru_cache
from ..vulnerability.scope import LEVELS

FIELDS = ("workers", "water_litres", "electricity_hours", "protective_cover_acres", "budget_inr")


class SearchLimit(Exception):
    pass


def solve(groups, stock, minutes, price, *, serial=False):
    # Unknown capacities allow only tasks that consume none of that resource.
    caps = (minutes, *(Decimal(str(getattr(stock, k) or 0)) for k in FIELDS))
    threshold = Decimal(str(price)) if price is not None else None
    if minutes <= 0 or threshold == 0:
        return ()
    visits = 0

    @lru_cache(maxsize=50000)
    def best(i, left, slots):
        nonlocal visits
        visits += 1
        if visits > 50000:
            raise SearchLimit()
        if not slots or i == len(groups):
            return (0, 0, 0, 0), ()
        score, tasks = best(i+1, left, slots)
        for item in groups[i][1]:
            rest = tuple(a-b for a, b in zip(left, item.usage))
            if min(rest) < 0 or (threshold is not None and caps[-1]-rest[-1] >= threshold):
                continue
            if serial:
                # A completed interval releases its workers, never its materials.
                rest=(rest[0],left[1],*rest[2:])
            child, tail = best(i+1, rest, slots-1)
            rank = list(child)
            rank[LEVELS.index(item.level)] += 1
            rank[-1] -= item.usage[-1]
            if tuple(rank) >= score:
                score, tasks = tuple(rank), (item, *tail)
        return score, tasks

    try:
        return best(0, caps, 50)[1]
    finally:
        best.cache_clear()
