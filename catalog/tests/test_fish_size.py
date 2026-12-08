from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from catalog.forms import FishSizeForm
from catalog.models import FishSize, UnitOfMeasure
from catalog.services import (
    CatalogProtectedError,
    CatalogValidationError,
    create_fish_size,
    delete_fish_size,
    update_fish_size,
)

from .helpers import (
    make_count_units,
    make_fish_size,
    make_packaging_units,
    make_product,
    make_size,
    make_species,
    make_weight_units,
)

NOT_WEIGHT_MESSAGE = FishSize.UNIT_MUST_BE_WEIGHT_MESSAGE


class FishSizeTestBase(TestCase):
    def setUp(self):
        self.kg, self.g, self.ton = make_weight_units()
        self.piece, self.dozen = make_count_units()
        self.box, self.carton = make_packaging_units()
        self.species = make_species()
        self.size = make_size()

    def _unsaved(self, **kw):
        data = dict(fish_species=self.species, size=self.size, unit_of_measure=self.kg,
                    min_weight=Decimal("1.000"), max_weight=Decimal("2.000"))
        data.update(kw)
        return FishSize(**data)

    def _service_kwargs(self, **kw):
        data = dict(fish_species=self.species, size=self.size, unit_of_measure=self.kg,
                    min_weight="1.000", max_weight="2.000")
        data.update(kw)
        return data


class FishSizeModelTests(FishSizeTestBase):
    def test_weight_unit_is_accepted(self):
        for unit in (self.kg, self.g, self.ton):
            with self.subTest(unit=unit.code):
                fs = self._unsaved(size=make_size(), unit_of_measure=unit)
                fs.save()
                self.assertEqual(FishSize.objects.get(pk=fs.pk).unit_of_measure_id, unit.pk)

    def test_count_and_packaging_units_are_rejected_by_clean(self):
        for unit in (self.piece, self.dozen, self.box, self.carton):
            with self.subTest(unit_type=unit.unit_type, unit=unit.code):
                with self.assertRaises(ValidationError) as ctx:
                    self._unsaved(unit_of_measure=unit).full_clean()
                self.assertEqual(ctx.exception.message_dict["unit_of_measure"], [NOT_WEIGHT_MESSAGE])

    def test_objects_create_cannot_bypass_the_rule(self):
        with self.assertRaises(ValidationError):
            FishSize.objects.create(fish_species=self.species, size=self.size, unit_of_measure=self.box,
                                    min_weight=Decimal("1"), max_weight=Decimal("2"))
        self.assertEqual(FishSize.objects.count(), 0)

    def test_updating_to_a_non_weight_unit_is_rejected_and_not_stored(self):
        fs = make_fish_size(self.species, self.size, self.kg)
        fs.unit_of_measure = self.piece
        with self.assertRaises(ValidationError):
            fs.save()
        self.assertEqual(FishSize.objects.get(pk=fs.pk).unit_of_measure_id, self.kg.pk)

    def test_weight_range_rules(self):
        cases = {
            "min equals max": ("2", "2", "min_weight"),
            "min above max": ("3", "2", "min_weight"),
            "negative min": ("-1", "2", "min_weight"),
            "zero max": ("0", "0", "max_weight"),
            "negative max": ("-2", "-1", "max_weight"),
        }
        for label, (lo, hi, field) in cases.items():
            with self.subTest(case=label), self.assertRaises(ValidationError) as ctx:
                self._unsaved(min_weight=Decimal(lo), max_weight=Decimal(hi)).full_clean()
            self.assertIn(field, ctx.exception.message_dict)

    def test_zero_minimum_is_allowed(self):
        fs = self._unsaved(min_weight=Decimal("0"), max_weight=Decimal("0.5"))
        fs.save()
        self.assertEqual(FishSize.objects.get(pk=fs.pk).min_weight, Decimal("0.000"))

    def test_database_rejects_min_not_below_max(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            FishSize.objects.bulk_create([self._unsaved(min_weight=Decimal("2"), max_weight=Decimal("2"))])

    def test_species_and_size_pair_is_unique(self):
        self._unsaved().save()
        with self.assertRaises(ValidationError):
            self._unsaved().save()
        self.assertEqual(FishSize.objects.count(), 1)

    def test_database_enforces_unique_pair(self):
        self._unsaved().save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            FishSize.objects.bulk_create([self._unsaved()])

    def test_same_size_for_another_species_or_other_size_for_same_species_is_fine(self):
        self._unsaved().save()
        self._unsaved(fish_species=make_species()).save()
        self._unsaved(size=make_size()).save()
        self.assertEqual(FishSize.objects.count(), 3)

    def test_saving_an_existing_record_does_not_collide_with_itself(self):
        fs = make_fish_size(self.species, self.size, self.kg)
        fs.max_weight = Decimal("5")
        fs.save()
        self.assertEqual(FishSize.objects.get(pk=fs.pk).max_weight, Decimal("5.000"))


class FishSizeServiceTests(FishSizeTestBase):
    def test_create_with_weight_unit(self):
        fs = create_fish_size(**self._service_kwargs())
        stored = FishSize.objects.get(pk=fs.pk)
        self.assertEqual((stored.min_weight, stored.max_weight), (Decimal("1.000"), Decimal("2.000")))

    def test_create_rejects_non_weight_units_with_field_error(self):
        for unit in (self.piece, self.box):
            with self.subTest(unit_type=unit.unit_type), self.assertRaises(CatalogValidationError) as ctx:
                create_fish_size(**self._service_kwargs(unit_of_measure=unit))
            self.assertEqual(ctx.exception.field, "unit_of_measure")
            self.assertEqual(ctx.exception.message, NOT_WEIGHT_MESSAGE)
        self.assertEqual(FishSize.objects.count(), 0)

    def test_update_rejects_switching_to_non_weight_unit_and_keeps_the_record(self):
        fs = make_fish_size(self.species, self.size, self.kg)
        with self.assertRaises(CatalogValidationError) as ctx:
            update_fish_size(fs, **self._service_kwargs(unit_of_measure=self.box))
        self.assertEqual(ctx.exception.field, "unit_of_measure")
        self.assertEqual(FishSize.objects.get(pk=fs.pk).unit_of_measure_id, self.kg.pk)

    def test_update_between_weight_units_works(self):
        fs = make_fish_size(self.species, self.size, self.kg)
        update_fish_size(fs, **self._service_kwargs(unit_of_measure=self.g, min_weight="500", max_weight="900"))
        stored = FishSize.objects.get(pk=fs.pk)
        self.assertEqual((stored.unit_of_measure_id, stored.min_weight), (self.g.pk, Decimal("500.000")))

    def test_required_arguments(self):
        for field in ("fish_species", "size", "unit_of_measure"):
            with self.subTest(field=field), self.assertRaises(CatalogValidationError) as ctx:
                create_fish_size(**self._service_kwargs(**{field: None}))
            self.assertEqual(ctx.exception.field, field)

    def test_weight_rules(self):
        cases = [("abc", "2", "min_weight"), ("1", "abc", "max_weight"), ("-1", "2", "min_weight"),
                 ("0", "0", "max_weight"), ("2", "2", "min_weight"), ("3", "2", "min_weight")]
        for lo, hi, field in cases:
            with self.subTest(min=lo, max=hi), self.assertRaises(CatalogValidationError) as ctx:
                create_fish_size(**self._service_kwargs(min_weight=lo, max_weight=hi))
            self.assertEqual(ctx.exception.field, field)
        self.assertEqual(FishSize.objects.count(), 0)

    def test_duplicate_pair_rejected_on_create(self):
        make_fish_size(self.species, self.size, self.kg)
        with self.assertRaises(CatalogValidationError):
            create_fish_size(**self._service_kwargs())
        self.assertEqual(FishSize.objects.count(), 1)

    def test_update_to_another_records_pair_rejected_but_own_pair_allowed(self):
        other_size = make_size()
        first = make_fish_size(self.species, self.size, self.kg)
        second = make_fish_size(self.species, other_size, self.kg)
        with self.assertRaises(CatalogValidationError):
            update_fish_size(second, **self._service_kwargs(size=self.size))
        update_fish_size(first, **self._service_kwargs(max_weight="3"))  # own pair
        self.assertEqual(FishSize.objects.get(pk=first.pk).max_weight, Decimal("3.000"))

    def test_delete_blocked_when_products_exist(self):
        product = make_product(make_fish_size(self.species, self.size, self.kg))
        with self.assertRaises(CatalogProtectedError):
            delete_fish_size(product.fish_size)
        self.assertTrue(FishSize.objects.filter(pk=product.fish_size_id).exists())

    def test_delete_unreferenced(self):
        fs = make_fish_size(self.species, self.size, self.kg)
        delete_fish_size(fs)
        self.assertFalse(FishSize.objects.filter(pk=fs.pk).exists())


class FishSizeFormTests(FishSizeTestBase):
    def _data(self, **kw):
        data = dict(fish_species=self.species.pk, size=self.size.pk, unit_of_measure=self.kg.pk,
                    min_weight="1.000", max_weight="2.000")
        data.update(kw)
        return data

    def test_unit_choices_contain_only_weight_units(self):
        queryset = FishSizeForm().fields["unit_of_measure"].queryset
        self.assertEqual(set(queryset), set(UnitOfMeasure.objects.filter(unit_type="WEIGHT")))
        self.assertEqual({u.unit_type for u in queryset}, {"WEIGHT"})

    def test_valid_with_weight_unit(self):
        form = FishSizeForm(data=self._data())
        self.assertTrue(form.is_valid(), form.errors)

    def test_posting_a_non_weight_unit_is_rejected_server_side(self):
        for unit in (self.piece, self.box):
            with self.subTest(unit_type=unit.unit_type):
                form = FishSizeForm(data=self._data(unit_of_measure=unit.pk))
                self.assertFalse(form.is_valid())
                self.assertEqual(form.errors["unit_of_measure"], [NOT_WEIGHT_MESSAGE])

    def test_weight_range_errors(self):
        for lo, hi, field in (("2", "2", "min_weight"), ("-1", "2", "min_weight"), ("0", "0", "max_weight")):
            with self.subTest(min=lo, max=hi):
                form = FishSizeForm(data=self._data(min_weight=lo, max_weight=hi))
                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)

    def test_duplicate_pair_rejected(self):
        make_fish_size(self.species, self.size, self.kg)
        form = FishSizeForm(data=self._data())
        self.assertFalse(form.is_valid())
        self.assertIn("هذا المقاس مرتبط بالفعل بنفس نوع السمك.", form.non_field_errors())

    def test_editing_own_record_is_valid(self):
        fs = make_fish_size(self.species, self.size, self.kg)
        form = FishSizeForm(data=self._data(max_weight="9"), instance=fs)
        self.assertTrue(form.is_valid(), form.errors)

    def test_legacy_record_with_non_weight_unit_must_be_corrected_on_edit(self):
        """A pre-existing bad row (inserted around validation) cannot be re-saved unchanged."""
        legacy = self._unsaved()
        FishSize.objects.bulk_create([legacy])
        FishSize.objects.filter(pk=legacy.pk).update(unit_of_measure=self.box)
        legacy.refresh_from_db()
        form = FishSizeForm(data=self._data(unit_of_measure=self.box.pk), instance=legacy)
        self.assertFalse(form.is_valid())
        self.assertIn("unit_of_measure", form.errors)
