"""Helpers behind the nightly stock report email."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone, tzinfo

from .models import Product

SECONDS_PER_DAY = 86_400


@dataclass(frozen=True)
class Movement:
    """A change in stock: negative for sales, positive for restocks."""

    sku: str
    delta: int
    at: float  # unix timestamp


def business_date(timestamp: float, tz: tzinfo = timezone.utc) -> date:
    """Calendar date of `timestamp` on the store's wall clock."""
    return datetime.fromtimestamp(timestamp, tz=tz).date()


def daily_net_movement(movements: list[Movement], tz: tzinfo = timezone.utc) -> dict[date, int]:
    totals: dict[date, int] = defaultdict(int)
    for movement in movements:
        totals[business_date(movement.at, tz)] += movement.delta
    return dict(sorted(totals.items()))


def weekly_totals(daily: list[int]) -> list[int]:
    """Collapse daily numbers into 7-day buckets. The last bucket may be shorter."""
    return [sum(daily[start:start + 7]) for start in range(0, len(daily), 7)]


def fill_rate(shipped: int, ordered: int) -> float:
    """Share of ordered units that actually shipped, between 0 and 1."""
    if ordered == 0:
        return 1.0
    return shipped / ordered


def days_of_cover(quantity: int, movements: list[Movement], now: float, window_days: int = 7) -> float | None:
    """How many days current stock lasts at the sales rate of the last `window_days`."""
    start = now - window_days * SECONDS_PER_DAY
    sold = -sum(m.delta for m in movements if m.delta < 0 and start <= m.at <= now)
    if sold == 0:
        return None
    return quantity / (sold / window_days)


def group_by_tag(products: list[Product], groups: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    """Map each tag to the SKUs carrying it. Pass `groups` to extend an existing mapping."""
    if groups is None:
        groups = {}
    for product in products:
        for tag in product.tags or ["untagged"]:
            groups.setdefault(tag, []).append(product.sku)
    return groups
