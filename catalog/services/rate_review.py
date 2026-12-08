"""
Daily review of exchange rates (read-only: it never changes data).

For every currency other than the base currency it checks the rates stored
from the base currency:
  * no rate at all                                  -> issue
  * latest rate older than EXCHANGE_RATE_STALE_DAYS -> issue   (default 2)
  * latest vs previous rate differs by more than
    EXCHANGE_RATE_MAX_DAILY_CHANGE                  -> issue   (default 0.05 = 5%)

A large jump is only flagged for human review; the rate is NOT altered.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from catalog.models import Currency, ExchangeRate
from catalog.services.exchange_rates import get_base_currency


@dataclass
class ReviewResult:
    base: str = ""
    checked: int = 0
    issues: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.issues


def review_exchange_rates(base_code=None, *, now=None):
    """Return a ReviewResult. Raises ExchangeRateSyncError if no base currency."""
    base = get_base_currency(base_code)
    stale_days = getattr(settings, "EXCHANGE_RATE_STALE_DAYS", 2)
    max_change = Decimal(str(getattr(settings, "EXCHANGE_RATE_MAX_DAILY_CHANGE", "0.05")))
    now = now or timezone.now()

    result = ReviewResult(base=base.code)
    for currency in Currency.objects.exclude(pk=base.pk).order_by("code"):
        result.checked += 1
        last_two = list(
            ExchangeRate.objects.filter(from_currency=base, to_currency=currency)
            .order_by("-effective_at")[:2]
        )
        if not last_two:
            result.issues.append(f"{currency.code}: لا يوجد أي سعر صرف.")
            continue

        latest = last_two[0]
        age = now - latest.effective_at
        if age > timedelta(days=stale_days):
            result.issues.append(
                f"{currency.code}: آخر سعر قديم (منذ {age.days} يوم، بتاريخ {latest.effective_at:%Y-%m-%d})."
            )

        if len(last_two) == 2 and last_two[1].rate > 0:
            change = abs(latest.rate - last_two[1].rate) / last_two[1].rate
            if change > max_change:
                result.issues.append(
                    f"{currency.code}: تغيّر السعر بنسبة {change:.1%} "
                    f"({last_two[1].rate} -> {latest.rate}) وتحتاج مراجعة."
                )
    return result
