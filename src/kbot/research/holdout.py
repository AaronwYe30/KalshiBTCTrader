"""Holdout guard (docs/HOLDOUT.md, D-025). Research code gets markets ONLY through `research_split`,
which never returns holdout markets. Holdout evaluation is a separate, explicit path that does
not exist yet: it is added only when the owner starts the one-time evaluation.

A market belongs to a period by its CLOSE time (UTC).
"""
from __future__ import annotations

from datetime import UTC, datetime


def _ms(y, m, d) -> int:
    return int(datetime(y, m, d, tzinfo=UTC).timestamp() * 1000)


RESEARCH_P = (_ms(2026, 9, 23), _ms(2026, 11, 1))   # train/validation before Holdout P
HOLDOUT_P = (_ms(2026, 11, 1), _ms(2026, 11, 29))
RESEARCH_E = (_ms(2026, 11, 29), _ms(2027, 1, 1))   # recordings before Holdout E (D-028: Nov 28 belongs to Holdout P)
HOLDOUT_E = (_ms(2027, 1, 1), _ms(2027, 2, 1))
HOLDOUTS = {"P": HOLDOUT_P, "E": HOLDOUT_E}


class HoldoutViolation(RuntimeError):
    pass


def in_period(close_ms: int, period: tuple[int, int]) -> bool:
    return period[0] <= close_ms < period[1]


def is_holdout(close_ms: int) -> bool:
    return any(in_period(close_ms, p) for p in HOLDOUTS.values())


def assert_not_holdout(close_ms: int, what: str = "data") -> None:
    if is_holdout(close_ms):
        raise HoldoutViolation(f"{what} at close_ms={close_ms} is inside a locked holdout (docs/HOLDOUT.md)")


def research_split(items, close_ms_of, period: tuple[int, int] = RESEARCH_P) -> list:
    """Items whose close time is inside the research period. Raises if the period overlaps a holdout."""
    for h in HOLDOUTS.values():
        if period[0] < h[1] and h[0] < period[1]:
            raise HoldoutViolation("research period overlaps a holdout")
    out = [x for x in items if in_period(close_ms_of(x), period)]
    for x in out:
        assert_not_holdout(close_ms_of(x))
    return out
