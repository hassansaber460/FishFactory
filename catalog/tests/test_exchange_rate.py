from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, reverse

import catalog.services as services
from catalog.forms import ExchangeRateForm
from catalog.models import ExchangeRate
from catalog.services import CatalogValidationError, create_exchange_rate

from .helpers import aware, make_currency, make_exchange_rate


class ExchangeRateModelTests(TestCase):
    def setUp(self):
        self.usd = make_currency(code="USD")
        self.omr = make_currency(code="OMR")

    def test_saved_rate_cannot_be_modified(self):
        rate = make_exchange_rate(self.usd, self.omr, rate="0.385")
        rate.rate = Decimal("9.9")
        with self.assertRaises(ValidationError):
            rate.save()
        self.assertEqual(ExchangeRate.objects.get(pk=rate.pk).rate, Decimal("0.385"))

    def test_effective_at_and_source_cannot_be_modified_either(self):
        rate = make_exchange_rate(self.usd, self.omr, source="CBO")
        rate.effective_at = aware(2027)
        rate.source = "other"
        with self.assertRaises(ValidationError):
            rate.save()
        stored = ExchangeRate.objects.get(pk=rate.pk)
        self.assertEqual((stored.effective_at, stored.source), (aware(), "CBO"))

    def test_a_new_rate_is_a_new_row_and_history_is_kept(self):
        old = make_exchange_rate(self.usd, self.omr, rate="0.385", effective_at=aware(2026, 1, 1))
        new = make_exchange_rate(self.usd, self.omr, rate="0.386", effective_at=aware(2026, 2, 1))
        self.assertNotEqual(old.pk, new.pk)
        self.assertEqual(ExchangeRate.objects.filter(from_currency=self.usd, to_currency=self.omr).count(), 2)
        self.assertEqual(ExchangeRate.objects.get(pk=old.pk).rate, Decimal("0.385"))

    def test_same_pair_and_effective_at_rejected_by_model(self):
        make_exchange_rate(self.usd, self.omr)
        with self.assertRaises(ValidationError):
            ExchangeRate(from_currency=self.usd, to_currency=self.omr, rate=Decimal("2"), effective_at=aware()).save()

    def test_database_enforces_pair_effective_at_uniqueness(self):
        make_exchange_rate(self.usd, self.omr)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExchangeRate.objects.bulk_create(
                [ExchangeRate(from_currency=self.usd, to_currency=self.omr, rate=Decimal("2"), effective_at=aware())]
            )

    def test_opposite_direction_is_a_different_pair(self):
        make_exchange_rate(self.usd, self.omr)
        make_exchange_rate(self.omr, self.usd, rate="2.6")
        self.assertEqual(ExchangeRate.objects.count(), 2)

    def test_same_currency_rejected_by_model_and_database(self):
        with self.assertRaises(ValidationError):
            ExchangeRate(from_currency=self.usd, to_currency=self.usd, rate=Decimal("1"), effective_at=aware()).save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExchangeRate.objects.bulk_create(
                [ExchangeRate(from_currency=self.usd, to_currency=self.usd, rate=Decimal("1"), effective_at=aware())]
            )

    def test_rate_must_be_positive(self):
        for bad in ("0", "-1"):
            with self.subTest(rate=bad), self.assertRaises(ValidationError):
                ExchangeRate(
                    from_currency=self.usd, to_currency=self.omr, rate=Decimal(bad), effective_at=aware()
                ).save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExchangeRate.objects.bulk_create(
                [ExchangeRate(from_currency=self.usd, to_currency=self.omr, rate=Decimal("0"), effective_at=aware())]
            )

    def test_ten_decimal_places_are_kept(self):
        rate = make_exchange_rate(self.usd, self.omr, rate="0.3849999999")
        self.assertEqual(ExchangeRate.objects.get(pk=rate.pk).rate, Decimal("0.3849999999"))


class ExchangeRateServiceTests(TestCase):
    def setUp(self):
        self.usd = make_currency(code="USD")
        self.omr = make_currency(code="OMR")

    def _create(self, **kw):
        data = dict(from_currency=self.usd, to_currency=self.omr, rate="0.385", effective_at=aware())
        data.update(kw)
        return create_exchange_rate(**data)

    def test_create_persists_a_new_row(self):
        rate = self._create(source="  CBO  ")
        stored = ExchangeRate.objects.get(pk=rate.pk)
        self.assertEqual((stored.rate, stored.source), (Decimal("0.385"), "CBO"))

    def test_blank_source_becomes_null(self):
        self.assertIsNone(self._create(source="   ").source)

    def test_same_currency_rejected(self):
        with self.assertRaises(CatalogValidationError) as ctx:
            self._create(to_currency=self.usd)
        self.assertEqual(ctx.exception.field, "to_currency")

    def test_missing_currency_rejected(self):
        for field in ("from_currency", "to_currency"):
            with self.subTest(field=field), self.assertRaises(CatalogValidationError) as ctx:
                self._create(**{field: None})
            self.assertEqual(ctx.exception.field, field)

    def test_non_positive_or_malformed_rate_rejected(self):
        for bad in ("0", "-2", "abc", None):
            with self.subTest(rate=bad), self.assertRaises(CatalogValidationError) as ctx:
                self._create(rate=bad)
            self.assertEqual(ctx.exception.field, "rate")
        self.assertEqual(ExchangeRate.objects.count(), 0)

    def test_missing_effective_at_rejected(self):
        with self.assertRaises(CatalogValidationError) as ctx:
            self._create(effective_at=None)
        self.assertEqual(ctx.exception.field, "effective_at")

    def test_duplicate_pair_and_time_rejected_without_touching_the_original(self):
        original = self._create(rate="0.385")
        with self.assertRaises(CatalogValidationError):
            self._create(rate="0.999")
        self.assertEqual(ExchangeRate.objects.count(), 1)
        self.assertEqual(ExchangeRate.objects.get(pk=original.pk).rate, Decimal("0.385"))

    def test_service_layer_exposes_no_update_or_delete_for_rates(self):
        for name in ("update_exchange_rate", "delete_exchange_rate"):
            self.assertFalse(hasattr(services, name), name)

    def test_url_layer_exposes_no_edit_or_delete_for_rates(self):
        rate = self._create()
        for name in ("exchange_rate_update", "exchange_rate_delete"):
            with self.subTest(url=name), self.assertRaises(NoReverseMatch):
                reverse(f"catalog:{name}", kwargs={"pk": rate.pk})


@override_settings(TIME_ZONE="UTC")
class ExchangeRateFormTests(TestCase):
    def setUp(self):
        self.usd = make_currency(code="USD")
        self.omr = make_currency(code="OMR")

    def _data(self, **kw):
        data = dict(
            from_currency=self.usd.pk, to_currency=self.omr.pk, rate="0.385",
            effective_at="2026-01-01T00:00", source="",
        )
        data.update(kw)
        return data

    def test_valid(self):
        self.assertTrue(ExchangeRateForm(data=self._data()).is_valid())

    def test_same_currency_invalid(self):
        form = ExchangeRateForm(data=self._data(to_currency=self.usd.pk))
        self.assertFalse(form.is_valid())
        self.assertIn("to_currency", form.errors)

    def test_non_positive_rate_invalid(self):
        for bad in ("0", "-1"):
            with self.subTest(rate=bad):
                self.assertIn("rate", ExchangeRateForm(data=self._data(rate=bad)).errors)

    def test_duplicate_pair_and_time_invalid(self):
        make_exchange_rate(self.usd, self.omr, effective_at=aware(2026, 1, 1))
        form = ExchangeRateForm(data=self._data())
        self.assertFalse(form.is_valid())
        self.assertTrue(form.non_field_errors())
