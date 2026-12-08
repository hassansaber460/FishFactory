from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from catalog.forms import CurrencyForm
from catalog.models import Currency
from catalog.services import (
    CatalogProtectedError,
    CatalogValidationError,
    create_currency,
    delete_currency,
    update_currency,
)

from .helpers import make_currency, make_exchange_rate

MAX = Currency.MAX_DECIMAL_PLACES


def _unsaved(**kw):
    data = dict(code="ZZZ", name="n", symbol="s", decimal_places=2, is_base_currency=False)
    data.update(kw)
    return Currency(**data)


class CurrencyModelTests(TestCase):
    def test_max_decimal_places_is_four(self):
        self.assertEqual(MAX, 4)

    def test_code_is_stripped_and_uppercased_on_save(self):
        c = _unsaved(code=" usd ")
        c.save()
        self.assertEqual(Currency.objects.get(pk=c.pk).code, "USD")

    def test_code_must_be_three_latin_capitals(self):
        for bad in ("US", "USDX", "U1D", "ريا"):
            with self.subTest(code=bad), self.assertRaises(ValidationError):
                _unsaved(code=bad).save()
        self.assertEqual(Currency.objects.count(), 0)

    def test_code_is_unique(self):
        make_currency(code="OMR")
        with self.assertRaises(ValidationError):
            _unsaved(code="OMR").save()

    def test_decimal_places_zero_to_four_accepted(self):
        for i, dp in enumerate(range(0, MAX + 1)):
            with self.subTest(decimal_places=dp):
                c = make_currency(decimal_places=dp)
                c.refresh_from_db()
                self.assertEqual(c.decimal_places, dp)

    def test_decimal_places_above_four_rejected_by_model(self):
        with self.assertRaises(ValidationError) as ctx:
            _unsaved(decimal_places=MAX + 1).save()
        self.assertIn("decimal_places", ctx.exception.message_dict)

    def test_database_check_constraint_blocks_decimal_places_above_four(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Currency.objects.bulk_create([_unsaved(decimal_places=MAX + 1)])

    def test_only_one_base_currency_at_model_level(self):
        make_currency(is_base_currency=True)
        with self.assertRaises(ValidationError):
            _unsaved(is_base_currency=True).save()
        self.assertEqual(Currency.objects.filter(is_base_currency=True).count(), 1)

    def test_database_blocks_second_base_currency(self):
        make_currency(is_base_currency=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Currency.objects.bulk_create([_unsaved(code="AAA", is_base_currency=True)])

    def test_many_non_base_currencies_allowed(self):
        make_currency(is_base_currency=True)
        make_currency()
        make_currency()
        self.assertEqual(Currency.objects.filter(is_base_currency=False).count(), 2)

    def test_a_base_currency_can_be_saved_again(self):
        c = make_currency(is_base_currency=True)
        c.name = "renamed"
        c.save()  # must not collide with itself
        c.refresh_from_db()
        self.assertEqual(c.name, "renamed")


class CurrencyServiceTests(TestCase):
    def _kwargs(self, **kw):
        data = dict(code="usd", name="دولار", symbol="$", decimal_places=2, is_base_currency=False)
        data.update(kw)
        return data

    def test_create_accepts_every_value_from_zero_to_four(self):
        for dp in range(0, MAX + 1):
            with self.subTest(decimal_places=dp):
                c = create_currency(**self._kwargs(code=f"X{chr(65 + dp)}{chr(65 + dp)}", decimal_places=dp))
                self.assertEqual(Currency.objects.get(pk=c.pk).decimal_places, dp)

    def test_create_rejects_above_four_with_matching_message(self):
        with self.assertRaises(CatalogValidationError) as ctx:
            create_currency(**self._kwargs(decimal_places=MAX + 1))
        self.assertEqual(ctx.exception.field, "decimal_places")
        self.assertIn(str(MAX), ctx.exception.message)
        self.assertEqual(Currency.objects.count(), 0)

    def test_create_rejects_negative_and_missing_decimal_places(self):
        for bad in (-1, None):
            with self.subTest(value=bad), self.assertRaises(CatalogValidationError) as ctx:
                create_currency(**self._kwargs(decimal_places=bad))
            self.assertEqual(ctx.exception.field, "decimal_places")

    def test_create_normalizes_code(self):
        self.assertEqual(create_currency(**self._kwargs(code=" usd ")).code, "USD")

    def test_create_rejects_duplicate_code(self):
        make_currency(code="USD")
        with self.assertRaises(CatalogValidationError) as ctx:
            create_currency(**self._kwargs(code="usd"))
        self.assertEqual(ctx.exception.field, "code")

    def test_create_rejects_second_base_currency(self):
        make_currency(is_base_currency=True)
        with self.assertRaises(CatalogValidationError) as ctx:
            create_currency(**self._kwargs(is_base_currency=True))
        self.assertEqual(ctx.exception.field, "is_base_currency")

    def test_required_text_fields(self):
        for field in ("code", "name", "symbol"):
            with self.subTest(field=field), self.assertRaises(CatalogValidationError) as ctx:
                create_currency(**self._kwargs(**{field: "  "}))
            self.assertEqual(ctx.exception.field, field)

    def test_update_can_move_existing_currency_to_four_places(self):
        c = make_currency(decimal_places=3)  # a pre-existing record with the old maximum
        update_currency(c, code=c.code, name=c.name, symbol=c.symbol, decimal_places=4, is_base_currency=False)
        self.assertEqual(Currency.objects.get(pk=c.pk).decimal_places, 4)

    def test_update_to_five_rejected_and_record_untouched(self):
        c = make_currency(decimal_places=3)
        original_name = c.name
        with self.assertRaises(CatalogValidationError):
            update_currency(c, code=c.code, name="x", symbol=c.symbol, decimal_places=5, is_base_currency=False)
        stored = Currency.objects.get(pk=c.pk)  # the passed instance is dirty; check the DB row
        self.assertEqual((stored.decimal_places, stored.name), (3, original_name))

    def test_existing_three_place_record_stays_valid_and_editable(self):
        c = make_currency(decimal_places=3)
        update_currency(c, code=c.code, name="اسم جديد", symbol=c.symbol, decimal_places=3, is_base_currency=False)
        stored = Currency.objects.get(pk=c.pk)
        self.assertEqual((stored.decimal_places, stored.name), (3, "اسم جديد"))

    def test_base_currency_can_be_updated_without_conflict_with_itself(self):
        c = make_currency(is_base_currency=True)
        update_currency(c, code=c.code, name="x", symbol=c.symbol, decimal_places=2, is_base_currency=True)
        self.assertTrue(Currency.objects.get(pk=c.pk).is_base_currency)

    def test_delete_blocked_when_exchange_rates_exist(self):
        rate = make_exchange_rate()
        with self.assertRaises(CatalogProtectedError):
            delete_currency(rate.from_currency)
        self.assertTrue(Currency.objects.filter(pk=rate.from_currency_id).exists())

    def test_delete_unreferenced_currency(self):
        c = make_currency()
        delete_currency(c)
        self.assertFalse(Currency.objects.filter(pk=c.pk).exists())


class CurrencyFormTests(TestCase):
    def _data(self, **kw):
        data = dict(code="usd", name="دولار", symbol="$", decimal_places="2")
        data.update(kw)
        return data

    def test_accepts_zero_to_four(self):
        for dp in range(0, MAX + 1):
            with self.subTest(decimal_places=dp):
                form = CurrencyForm(data=self._data(decimal_places=str(dp)))
                self.assertTrue(form.is_valid(), form.errors)

    def test_rejects_above_four_with_arabic_message(self):
        form = CurrencyForm(data=self._data(decimal_places=str(MAX + 1)))
        self.assertFalse(form.is_valid())
        (message,) = form.errors["decimal_places"]
        self.assertEqual(message, f"عدد المنازل العشرية يجب أن يكون بين 0 و {MAX}.")

    def test_rejects_negative(self):
        form = CurrencyForm(data=self._data(decimal_places="-1"))
        self.assertFalse(form.is_valid())
        self.assertIn("decimal_places", form.errors)

    def test_widget_and_help_text_advertise_the_same_limit(self):
        form = CurrencyForm()
        self.assertEqual(form.fields["decimal_places"].widget.attrs["max"], MAX)
        self.assertIn(f'max="{MAX}"', str(form["decimal_places"]))
        self.assertIn(f"من 0 إلى {MAX}", form.fields["decimal_places"].help_text)

    def test_code_is_uppercased(self):
        form = CurrencyForm(data=self._data(code=" usd "))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["code"], "USD")

    def test_second_base_currency_rejected(self):
        make_currency(is_base_currency=True)
        form = CurrencyForm(data=self._data(is_base_currency="on"))
        self.assertFalse(form.is_valid())
        self.assertIn("is_base_currency", form.errors)

    def test_editing_the_base_currency_is_allowed(self):
        base = make_currency(is_base_currency=True)
        form = CurrencyForm(
            data=self._data(code=base.code, is_base_currency="on", decimal_places="4"), instance=base
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_duplicate_code_rejected(self):
        make_currency(code="USD")
        form = CurrencyForm(data=self._data())
        self.assertFalse(form.is_valid())
        self.assertIn("code", form.errors)
