from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from catalog.forms import UNIT_TYPE_CHOICES, UnitOfMeasureForm
from catalog.models import UnitOfMeasure
from catalog.services import (
    ALLOWED_UNIT_TYPES,
    CatalogProtectedError,
    CatalogValidationError,
    create_unit,
    delete_unit,
    update_unit,
)

from .helpers import (
    make_count_units,
    make_fish_size,
    make_manager,
    make_packaging_units,
    make_unit,
    make_weight_units,
)

UnitType = UnitOfMeasure.UnitType
ALL_TYPES = {"WEIGHT", "COUNT", "PACKAGING"}


class UnitConversionTests(TestCase):
    def test_weight_conversions(self):
        kg, g, ton = make_weight_units()
        self.assertEqual(kg.convert(2, g), Decimal("2000"))
        self.assertEqual(g.convert(500, kg), Decimal("0.5"))
        self.assertEqual(ton.convert("1.5", kg), Decimal("1500"))
        self.assertEqual(g.convert(1, ton), Decimal("0.000001"))

    def test_count_conversions(self):
        piece, dozen = make_count_units()
        self.assertEqual(dozen.convert(2, piece), Decimal("24"))
        self.assertEqual(piece.convert(36, dozen), Decimal("3"))

    def test_packaging_converts_between_packaging_units(self):
        box, carton = make_packaging_units()
        self.assertEqual(carton.convert(2, box), Decimal("24"))
        self.assertEqual(box.convert(24, carton), Decimal("2"))

    def test_packaging_never_converts_to_weight_or_count(self):
        """A box has no fixed weight here: it is product-specific (Product.net_weight_per_box)."""
        kg, _g, _ton = make_weight_units()
        piece, _dz = make_count_units()
        box, carton = make_packaging_units()
        for source, target in ((box, kg), (kg, box), (carton, kg), (box, piece), (piece, box)):
            with self.subTest(source=source.unit_type, target=target.unit_type), self.assertRaises(ValidationError):
                source.convert(1, target)

    def test_weight_and_count_never_convert_to_each_other(self):
        kg, _g, _ton = make_weight_units()
        piece, _dz = make_count_units()
        for source, target in ((kg, piece), (piece, kg)):
            with self.assertRaises(ValidationError):
                source.convert(1, target)

    def test_identity_and_zero(self):
        kg, g, _ton = make_weight_units()
        self.assertEqual(kg.convert(7, kg), Decimal("7"))
        self.assertEqual(g.convert(0, kg), Decimal("0"))

    def test_accepts_decimal_int_float_and_numeric_string(self):
        kg, g, _ton = make_weight_units()
        for quantity in (Decimal("1.5"), 2, 1.5, "1.5"):
            with self.subTest(quantity=quantity):
                self.assertEqual(kg.convert(quantity, g), Decimal(str(quantity)) * 1000)

    def test_rejects_non_numeric_and_non_finite_quantities(self):
        kg, g, _ton = make_weight_units()
        for bad in ("abc", None, "NaN", "Infinity", Decimal("-Infinity"), ""):
            with self.subTest(quantity=bad), self.assertRaises(ValidationError):
                kg.convert(bad, g)

    def test_rejects_unsaved_units_and_non_units(self):
        kg, _g, _ton = make_weight_units()
        unsaved = UnitOfMeasure(code="x", name="x", symbol="x", unit_type=UnitType.WEIGHT, factor_to_base=Decimal("1"))
        with self.assertRaises(ValidationError):
            kg.convert(1, unsaved)
        with self.assertRaises(ValidationError):
            unsaved.convert(1, kg)
        with self.assertRaises(ValidationError):
            kg.convert(1, "kg")


class UnitTypeConsistencyTests(TestCase):
    """The model, form, service and filter must all use the same unit types."""

    def test_model_defines_the_three_types(self):
        self.assertEqual(set(UnitType.values), ALL_TYPES)

    def test_service_allowed_types_come_from_the_model(self):
        self.assertEqual(ALLOWED_UNIT_TYPES, tuple(UnitType.values))
        self.assertEqual(set(ALLOWED_UNIT_TYPES), ALL_TYPES)

    def test_form_choices_come_from_the_model(self):
        self.assertEqual({value for value, _label in UNIT_TYPE_CHOICES}, ALL_TYPES)
        field = UnitOfMeasureForm().fields["unit_type"]
        self.assertEqual({value for value, _label in field.choices}, ALL_TYPES)

    def test_model_rejects_unknown_type(self):
        with self.assertRaises(ValidationError) as ctx:
            UnitOfMeasure(code="v", name="v", symbol="v", unit_type="VOLUME", factor_to_base=Decimal("1"),
                          is_base_unit=True).save()
        self.assertIn("unit_type", ctx.exception.message_dict)

    # ---- service
    def test_service_creates_every_type(self):
        for unit_type in sorted(ALL_TYPES):
            with self.subTest(unit_type=unit_type):
                unit = create_unit(code=f"base-{unit_type}", name=unit_type, symbol="b",
                                   unit_type=unit_type, factor_to_base=1, is_base_unit=True)
                self.assertEqual(UnitOfMeasure.objects.get(pk=unit.pk).unit_type, unit_type)

    def test_service_normalizes_case_and_whitespace_of_type(self):
        unit = create_unit(code="box", name="Box", symbol="bx", unit_type=" packaging ",
                           factor_to_base=1, is_base_unit=True)
        self.assertEqual(unit.unit_type, "PACKAGING")

    def test_service_rejects_unknown_type_and_message_lists_all_types(self):
        for bad in ("VOLUME", "", None):
            with self.subTest(unit_type=bad), self.assertRaises(CatalogValidationError) as ctx:
                create_unit(code="v", name="v", symbol="v", unit_type=bad, factor_to_base=1, is_base_unit=True)
            self.assertEqual(ctx.exception.field, "unit_type")
            for unit_type in ALL_TYPES:
                self.assertIn(unit_type, ctx.exception.message)
        self.assertEqual(UnitOfMeasure.objects.count(), 0)

    def test_service_creates_packaging_conversion_chain(self):
        box = create_unit(code="box", name="Box", symbol="bx", unit_type="PACKAGING", factor_to_base=1, is_base_unit=True)
        carton = create_unit(code="carton", name="Carton", symbol="ct", unit_type="PACKAGING",
                             factor_to_base="12", is_base_unit=False)
        self.assertEqual(carton.convert(1, box), Decimal("12"))

    def test_service_update_can_change_between_supported_types(self):
        make_unit(UnitType.COUNT, base=True, code="pc")
        unit = make_unit(UnitType.WEIGHT, base=True, code="kg")
        # a lone base unit may be re-typed while nothing depends on it
        updated = update_unit(unit, code="kg", name=unit.name, symbol=unit.symbol, unit_type="PACKAGING",
                              factor_to_base=1, is_base_unit=True)
        self.assertEqual(UnitOfMeasure.objects.get(pk=updated.pk).unit_type, "PACKAGING")

    # ---- form
    def _form_data(self, **kw):
        data = dict(code="u1", name="وحدة", symbol="u", unit_type="WEIGHT", factor_to_base="1", is_base_unit="on")
        data.update(kw)
        return data

    def test_form_accepts_every_type(self):
        for unit_type in sorted(ALL_TYPES):
            with self.subTest(unit_type=unit_type):
                form = UnitOfMeasureForm(data=self._form_data(unit_type=unit_type))
                self.assertTrue(form.is_valid(), form.errors)

    def test_form_rejects_unknown_type_with_arabic_message(self):
        form = UnitOfMeasureForm(data=self._form_data(unit_type="VOLUME"))
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["unit_type"], ["نوع الوحدة غير معتمد."])

    def test_form_help_text_lists_all_types(self):
        help_text = UnitOfMeasureForm().fields["unit_type"].help_text
        for unit_type in ALL_TYPES:
            self.assertIn(unit_type, help_text)

    # ---- list filter
    def test_list_view_filters_by_every_type_and_ignores_unknown(self):
        make_weight_units(), make_count_units(), make_packaging_units()
        self.client.force_login(make_manager())
        url = reverse("catalog:unit_list")
        total = UnitOfMeasure.objects.count()
        for unit_type in sorted(ALL_TYPES):
            with self.subTest(unit_type=unit_type):
                units = self.client.get(url, {"unit_type": unit_type}).context["units"]
                self.assertTrue(units)
                self.assertEqual({u.unit_type for u in units}, {unit_type})
        self.assertEqual(len(self.client.get(url, {"unit_type": "packaging"}).context["units"]),
                         UnitOfMeasure.objects.filter(unit_type="PACKAGING").count())
        self.assertEqual(len(self.client.get(url, {"unit_type": "VOLUME"}).context["units"]), total)

    def test_list_view_dropdown_offers_every_type(self):
        self.client.force_login(make_manager())
        html = self.client.get(reverse("catalog:unit_list")).content.decode()
        for unit_type in ALL_TYPES:
            self.assertIn(f'<option value="{unit_type}"', html)

    def test_list_view_marks_the_selected_type(self):
        self.client.force_login(make_manager())
        html = self.client.get(reverse("catalog:unit_list"), {"unit_type": "PACKAGING"}).content.decode()
        self.assertRegex(html, r'<option value="PACKAGING"\s+selected')


class UnitRuleTests(TestCase):
    def test_base_unit_factor_must_be_one(self):
        with self.assertRaises(ValidationError):
            make_unit(UnitType.WEIGHT, base=True, factor=2)
        form = UnitOfMeasureForm(data=dict(code="k", name="k", symbol="k", unit_type="WEIGHT",
                                           factor_to_base="2", is_base_unit="on"))
        self.assertFalse(form.is_valid())

    def test_factor_must_be_positive(self):
        for bad in ("0", "-1"):
            with self.subTest(factor=bad):
                form = UnitOfMeasureForm(data=dict(code="k", name="k", symbol="k", unit_type="WEIGHT",
                                                   factor_to_base=bad, is_base_unit=""))
                self.assertFalse(form.is_valid())
        with self.assertRaises(CatalogValidationError) as ctx:
            create_unit(code="k", name="k", symbol="k", unit_type="WEIGHT", factor_to_base=0, is_base_unit=False)
        self.assertEqual(ctx.exception.field, "factor_to_base")
        with self.assertRaises(CatalogValidationError):
            create_unit(code="k", name="k", symbol="k", unit_type="WEIGHT", factor_to_base="abc", is_base_unit=False)

    def test_non_base_unit_needs_a_base_unit_of_its_type_first(self):
        make_unit(UnitType.WEIGHT, base=True)  # a base of ANOTHER type does not count
        with self.assertRaises(ValidationError) as ctx:
            make_unit(UnitType.PACKAGING, factor=12)
        self.assertIn("unit_type", ctx.exception.message_dict)

    def test_one_base_unit_per_type(self):
        make_unit(UnitType.PACKAGING, base=True)
        with self.assertRaises(ValidationError):
            make_unit(UnitType.PACKAGING, base=True)
        make_unit(UnitType.COUNT, base=True)  # a different type is fine

    def test_database_enforces_one_base_unit_per_type(self):
        make_unit(UnitType.COUNT, base=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            UnitOfMeasure.objects.bulk_create([UnitOfMeasure(
                code="dup", name="d", symbol="d", unit_type="COUNT", factor_to_base=Decimal("1"), is_base_unit=True)])

    def test_database_enforces_base_factor_is_one(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            UnitOfMeasure.objects.bulk_create([UnitOfMeasure(
                code="bad", name="d", symbol="d", unit_type="COUNT", factor_to_base=Decimal("2"), is_base_unit=True)])

    def test_code_unique_in_service(self):
        make_unit(UnitType.COUNT, base=True, code="pc")
        with self.assertRaises(CatalogValidationError) as ctx:
            create_unit(code="pc", name="x", symbol="x", unit_type="COUNT", factor_to_base=1, is_base_unit=False)
        self.assertEqual(ctx.exception.field, "code")

    def test_base_unit_cannot_be_demoted_while_others_depend_on_it(self):
        box, _carton = make_packaging_units()
        box.is_base_unit = False
        with self.assertRaises(ValidationError):
            box.save()
        self.assertTrue(UnitOfMeasure.objects.get(pk=box.pk).is_base_unit)

    def test_base_unit_cannot_be_retyped_while_others_depend_on_it(self):
        box, _carton = make_packaging_units()
        make_unit(UnitType.COUNT, base=True)
        box.unit_type = UnitType.COUNT
        with self.assertRaises(ValidationError):
            box.save()

    def test_unit_used_by_a_fish_size_cannot_leave_the_weight_type(self):
        kg, g, _ton = make_weight_units()
        make_unit(UnitType.COUNT, base=True)
        make_fish_size(unit=g)
        g.unit_type = UnitType.COUNT
        with self.assertRaises(ValidationError) as ctx:
            g.save()
        self.assertIn("unit_type", ctx.exception.message_dict)
        self.assertEqual(UnitOfMeasure.objects.get(pk=g.pk).unit_type, "WEIGHT")

    def test_unused_weight_unit_can_still_be_retyped(self):
        _kg, g, _ton = make_weight_units()
        make_unit(UnitType.COUNT, base=True)
        g.unit_type = UnitType.COUNT
        g.save()
        self.assertEqual(UnitOfMeasure.objects.get(pk=g.pk).unit_type, "COUNT")

    def test_editing_a_unit_used_by_a_fish_size_without_retyping_is_fine(self):
        _kg, g, _ton = make_weight_units()
        make_fish_size(unit=g)
        g.name = "renamed"
        g.save()
        self.assertEqual(UnitOfMeasure.objects.get(pk=g.pk).name, "renamed")

    def test_delete_blocked_while_a_fish_size_uses_the_unit(self):
        _kg, g, _ton = make_weight_units()
        make_fish_size(unit=g)
        with self.assertRaises(CatalogProtectedError):
            delete_unit(g)
        self.assertTrue(UnitOfMeasure.objects.filter(pk=g.pk).exists())

    def test_delete_unused_unit(self):
        _kg, g, _ton = make_weight_units()
        delete_unit(g)
        self.assertFalse(UnitOfMeasure.objects.filter(pk=g.pk).exists())
