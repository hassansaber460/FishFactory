"""
Test data helpers for the catalog app.

Every helper creates its own rows with unique codes, so tests never depend on
each other or on pre-existing data (Django TestCase also rolls each test back).
Not collected by the test runner (the file name does not start with "test").
"""
import itertools
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone

from catalog.models import (
    Currency,
    ExchangeRate,
    FishGrade,
    FishSize,
    FishSpecies,
    Product,
    Size,
    UnitOfMeasure,
)

_seq = itertools.count(1)
UnitType = UnitOfMeasure.UnitType


def uid() -> int:
    return next(_seq)


def _letters(n: int) -> str:
    """Unique 3-letter uppercase code (a-z base-26), e.g. 1 -> 'AAB'."""
    n += 26 * 26  # start at 'BAA' so the codes never look like real currencies
    out = ""
    for _ in range(3):
        n, r = divmod(n, 26)
        out = chr(ord("A") + r) + out
    return out


def aware(year=2026, month=1, day=1, hour=0, minute=0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=dt_timezone.utc)


# ---------------------------------------------------------------- currency
def make_currency(code=None, decimal_places=2, is_base_currency=False, **extra) -> Currency:
    n = uid()
    return Currency.objects.create(
        code=code or _letters(n),
        name=extra.pop("name", f"عملة {n}"),
        symbol=extra.pop("symbol", f"c{n}"),
        decimal_places=decimal_places,
        is_base_currency=is_base_currency,
        **extra,
    )


def make_exchange_rate(from_currency=None, to_currency=None, rate="1.5", effective_at=None, source=None):
    return ExchangeRate.objects.create(
        from_currency=from_currency or make_currency(),
        to_currency=to_currency or make_currency(),
        rate=Decimal(str(rate)),
        effective_at=effective_at or aware(),
        source=source,
    )


# ------------------------------------------------------------------- units
def make_unit(unit_type, *, base=False, factor=1, code=None, name=None, symbol=None) -> UnitOfMeasure:
    n = uid()
    return UnitOfMeasure.objects.create(
        code=code or f"u{n}",
        name=name or f"unit {n}",
        symbol=symbol or f"u{n}",
        unit_type=unit_type,
        factor_to_base=Decimal(str(factor)),
        is_base_unit=base,
    )


def make_weight_units():
    """kg (base), g = 0.001 kg, ton = 1000 kg."""
    kg = make_unit(UnitType.WEIGHT, base=True, factor=1, code=f"kg{uid()}")
    g = make_unit(UnitType.WEIGHT, factor="0.001", code=f"g{uid()}")
    ton = make_unit(UnitType.WEIGHT, factor=1000, code=f"ton{uid()}")
    return kg, g, ton


def make_count_units():
    """piece (base), dozen = 12 pieces."""
    piece = make_unit(UnitType.COUNT, base=True, factor=1, code=f"pc{uid()}")
    dozen = make_unit(UnitType.COUNT, factor=12, code=f"dz{uid()}")
    return piece, dozen


def make_packaging_units():
    """box (base), carton = 12 boxes."""
    box = make_unit(UnitType.PACKAGING, base=True, factor=1, code=f"box{uid()}")
    carton = make_unit(UnitType.PACKAGING, factor=12, code=f"ctn{uid()}")
    return box, carton


# -------------------------------------------------------- species / sizes
def make_species(is_active=True, **extra) -> FishSpecies:
    n = uid()
    return FishSpecies.objects.create(
        code=extra.pop("code", f"sp{n}"), name_ar=extra.pop("name_ar", f"نوع {n}"), is_active=is_active, **extra
    )


def make_size(**extra) -> Size:
    n = uid()
    return Size.objects.create(
        code=extra.pop("code", f"sz{n}"),
        name_ar=extra.pop("name_ar", f"مقاس {n}"),
        sort_order=extra.pop("sort_order", n),
        **extra,
    )


def make_fish_size(species=None, size=None, unit=None, min_weight="1.000", max_weight="2.000") -> FishSize:
    if unit is None:
        unit = make_unit(UnitType.WEIGHT, base=not UnitOfMeasure.objects.filter(
            unit_type=UnitType.WEIGHT, is_base_unit=True).exists(), code=f"w{uid()}")
    return FishSize.objects.create(
        fish_species=species or make_species(),
        size=size or make_size(),
        unit_of_measure=unit,
        min_weight=Decimal(str(min_weight)),
        max_weight=Decimal(str(max_weight)),
    )


def make_grade(is_active=True, **extra) -> FishGrade:
    n = uid()
    return FishGrade.objects.create(
        code=extra.pop("code", f"gr{n}"),
        name_ar=extra.pop("name_ar", f"درجة {n}"),
        sort_order=extra.pop("sort_order", n),
        is_active=is_active,
        **extra,
    )


# ---------------------------------------------------------------- products
def make_product(fish_size=None, fish_grade=None, net_weight="10.000", is_active=True, **extra) -> Product:
    n = uid()
    return Product.objects.create(
        code=extra.pop("code", f"P{n}"),
        fish_size=fish_size or make_fish_size(),
        fish_grade=fish_grade or make_grade(),
        net_weight_per_box=Decimal(str(net_weight)),
        is_active=is_active,
        **extra,
    )


def make_stock_lot(product):
    """A real inventory.StockLot (with its ProductionBatch and freezer) for `product`."""
    from catalog.models import StorageLocation
    from inventory.models import ProductionBatch, StockLot

    n = uid()
    freezer = StorageLocation.objects.create(
        code=f"FRZ{n}", name=f"freezer {n}", location_type="FREEZER", is_active=True
    )
    batch = ProductionBatch.objects.create(
        batch_code=f"B{n}", freezing_location=freezer, started_at=timezone.now(), status="IN_PROGRESS"
    )
    return StockLot.objects.create(
        lot_code=f"L{n}",
        production_batch=batch,
        product=product,
        quantity_produced=product.net_weight_per_box * 2,
        box_count=2,
        produced_at=timezone.now(),
        status="AVAILABLE",
    )


# ------------------------------------------------------------------- users
def make_manager(username=None, full_name=None):
    n = uid()
    return get_user_model().objects.create_user(
        username=username or f"mgr{n}",
        full_name=full_name or f"مدير {n}",
        password="pw-12345",
    )
