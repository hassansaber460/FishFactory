"""
Exchange-rate synchronisation service (used by the management commands and
by the background scheduler).

Source: ExchangeRate-API "Open Access" endpoint
        https://open.er-api.com/v6/latest/<BASE>   (no key, daily, attribution)

Rules (from the engineering recommendations):
* Nothing is invented: only rates returned by the provider, only for
  currencies that already exist in Currency.
* History is preserved: every rate is a NEW row; an existing
  (from, to, effective_at) is skipped, so repeated runs are safe.
* Direction: from = base currency, to = other currency,
  rate = units of `to` per 1 unit of `from`.
* No ERD change: `source` stores the provider name.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from catalog.models import Currency, ExchangeRate

DEFAULT_URL = "https://open.er-api.com/v6/latest/{base}"
SOURCE_NAME = "ExchangeRate-API (open.er-api.com)"
MAX_RESPONSE_BYTES = 2_000_000
RATE_QUANTUM = Decimal("1e-10")  # ExchangeRate.rate has 10 decimal places


class ExchangeRateSyncError(Exception):
    """Sync could not run (configuration, network or provider problem)."""


@dataclass
class SyncResult:
    created: int = 0
    skipped: int = 0
    missing: int = 0
    invalid: int = 0
    effective_at: datetime = None
    warnings: list = field(default_factory=list)


def fetch_json(url, timeout):
    """GET `url` over HTTPS and return parsed JSON (floats kept as Decimal)."""
    if not url.lower().startswith("https://"):
        raise ExchangeRateSyncError("يجب أن يكون رابط مزوّد الأسعار HTTPS.")
    request = Request(
        url,
        headers={"User-Agent": "FishFactory-ERP/1.0", "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 (https enforced)
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except OSError as exc:  # URLError, HTTPError, timeouts, DNS ...
        raise ExchangeRateSyncError(f"تعذر الاتصال بمزوّد الأسعار: {exc}")
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ExchangeRateSyncError("استجابة مزوّد الأسعار أكبر من الحد المسموح.")
    try:
        return json.loads(raw, parse_float=Decimal)
    except ValueError:
        raise ExchangeRateSyncError("استجابة مزوّد الأسعار ليست JSON صالحاً.")


def get_base_currency(code=None):
    if code:
        base = Currency.objects.filter(code=code.strip().upper()).first()
        if base is None:
            raise ExchangeRateSyncError(f"العملة {code} غير موجودة في جدول Currency.")
        return base
    base = Currency.objects.filter(is_base_currency=True).first()
    if base is None:
        raise ExchangeRateSyncError("لا توجد عملة أساسية؛ علِّم عملة بـ is_base_currency.")
    return base


def _validate_payload(payload, base):
    if not isinstance(payload, dict) or payload.get("result") != "success":
        error = payload.get("error-type", "unknown") if isinstance(payload, dict) else "unknown"
        raise ExchangeRateSyncError(f"مزوّد الأسعار رفض الطلب: {error}")
    if payload.get("base_code") != base.code:
        raise ExchangeRateSyncError("العملة الأساسية في استجابة المزوّد لا تطابق المطلوبة.")
    timestamp = payload.get("time_last_update_unix")
    if not isinstance(timestamp, int) or isinstance(timestamp, bool):
        raise ExchangeRateSyncError("استجابة المزوّد لا تتضمن وقت تحديث صالحاً.")
    rates = payload.get("rates")
    if not isinstance(rates, dict):
        raise ExchangeRateSyncError("استجابة المزوّد لا تتضمن جدول الأسعار.")
    return datetime.fromtimestamp(timestamp, tz=timezone.utc), rates


def _to_rate(raw):
    try:
        rate = Decimal(str(raw)).quantize(RATE_QUANTUM)
    except (InvalidOperation, ValueError):
        return None
    if not rate.is_finite() or rate <= 0:
        return None
    return rate


def sync_exchange_rates(base_code=None, *, dry_run=False, timeout=15):
    """Fetch the latest rates and append them to ExchangeRate. Returns SyncResult."""
    base = get_base_currency(base_code)
    targets = list(Currency.objects.exclude(pk=base.pk))
    if not targets:
        raise ExchangeRateSyncError("لا توجد عملات أخرى في جدول Currency لجلب أسعارها.")

    url_template = getattr(settings, "EXCHANGE_RATE_API_URL", DEFAULT_URL)
    payload = fetch_json(url_template.format(base=base.code), timeout)
    effective_at, rates = _validate_payload(payload, base)

    result = SyncResult(effective_at=effective_at)
    with transaction.atomic():
        for currency in targets:
            raw = rates.get(currency.code)
            if raw is None:
                result.missing += 1
                result.warnings.append(f"{currency.code}: غير متوفرة لدى المزوّد، تم تجاهلها.")
                continue

            rate = _to_rate(raw)
            if rate is None:
                result.invalid += 1
                result.warnings.append(f"{currency.code}: قيمة غير صالحة ({raw})، تم تجاهلها.")
                continue

            if ExchangeRate.objects.filter(
                from_currency=base, to_currency=currency, effective_at=effective_at
            ).exists():
                result.skipped += 1
                continue

            if dry_run:
                result.created += 1
                result.warnings.append(f"[dry-run] 1 {base.code} = {rate} {currency.code}")
                continue

            try:
                with transaction.atomic():  # savepoint: a race must not abort the batch
                    ExchangeRate.objects.create(
                        from_currency=base,
                        to_currency=currency,
                        rate=rate,
                        effective_at=effective_at,
                        source=SOURCE_NAME,
                    )
            except IntegrityError:  # another process inserted the same row first
                result.skipped += 1
                continue
            except ValidationError as exc:
                result.invalid += 1
                result.warnings.append(f"{currency.code}: رُفض بالتحقق ({exc.messages}).")
                continue
            result.created += 1
    return result
