"""Which of the definitions met so far holds a later line, without looking through all of them."""

from __future__ import annotations

from bisect import bisect_right
from typing import Any


class Holders:
    """Definitions added in line order; the latest one that reaches a given end is found by halving.

    One that ends no later than a newer one can never be the answer again, so it is dropped.
    """

    def __init__(self) -> None:
        self._ends: list[int] = []  # the ends of those kept, negated so that they rise
        self._kept: list[Any] = []

    def add(self, definition: Any) -> None:
        if self._kept and self._kept[-1].line == definition.line and -self._ends[-1] >= definition.end:
            return  # of two on one line, the first that reaches as far speaks
        while self._ends and -self._ends[-1] <= definition.end:
            self._ends.pop()
            self._kept.pop()
        self._ends.append(-definition.end)
        self._kept.append(definition)

    def reaching(self, end: int) -> Any | None:
        """The latest one added whose last line is `end` or later."""
        at = bisect_right(self._ends, -end)
        return self._kept[at - 1] if at else None
