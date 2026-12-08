from decimal import Decimal
from unittest import mock

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from catalog.forms import ProductForm
from catalog.models import Product
from catalog.services import (
    CatalogValidationError,
    create_product,
    product_has_stock_lots,
    update_product,
)

from .helpers import (
    make_fish_size,
    make_grade,
    make_manager,
    make_product,
    make_stock_lot,
)


class ProductTestBase(TestCase):
    def setUp(self):
        self.fish_size = make_fish_size()
        self.grade = make_grade()

    def _kwargs(self, **kw):
        data = dict(code="P-1", fish_size=self.fish_size, fish_grade=self.grade,
                    net_weight_per_box="10.000", description="وصف", is_active=True)
        data.update(kw)
        return data

    def _update_kwargs(self, product, **kw):
        data = dict(code=product.code, fish_size=product.fish_size, fish_grade=product.fish_grade,
                    net_weight_per_box=product.net_weight_per_box, description=product.description,
                    is_active=product.is_active)
        data.update(kw)
        return data


class ProductUniquenessTests(ProductTestBase):
    def test_create_persists_normalized_values(self):
        product = create_product(**self._kwargs(code="  P-1  ", description="   "))
        stored = Product.objects.get(pk=product.pk)
        self.assertEqual((stored.code, stored.description, stored.net_weight_per_box),
                         ("P-1", None, Decimal("10.000")))

    def test_code_is_unique_in_service(self):
        make_product(code="P-1")
        with self.assertRaises(CatalogValidationError) as ctx:
            create_product(**self._kwargs(code="P-1"))
        self.assertEqual(ctx.exception.field, "code")

    def test_size_and_grade_combination_is_unique_in_service(self):
        make_product(self.fish_size, self.grade)
        with self.assertRaises(CatalogValidationError):
            create_product(**self._kwargs(code="OTHER"))
        self.assertEqual(Product.objects.count(), 1)

    def test_same_size_with_another_grade_and_same_grade_with_another_size_allowed(self):
        make_product(self.fish_size, self.grade)
        create_product(**self._kwargs(code="A", fish_grade=make_grade()))
        create_product(**self._kwargs(code="B", fish_size=make_fish_size()))
        self.assertEqual(Product.objects.count(), 3)

    def test_update_excludes_itself_from_the_uniqueness_checks(self):
        product = make_product(self.fish_size, self.grade)
        update_product(product, **self._update_kwargs(product, description="new"))
        self.assertEqual(Product.objects.get(pk=product.pk).description, "new")

    def test_update_into_another_products_combination_rejected(self):
        make_product(self.fish_size, self.grade)
        other = make_product(make_fish_size(), self.grade)
        with self.assertRaises(CatalogValidationError):
            update_product(other, **self._update_kwargs(other, fish_size=self.fish_size))

    def test_database_enforces_code_and_combination_uniqueness(self):
        make_product(self.fish_size, self.grade, code="P-1")
        for kw in (dict(code="P-1", fish_size=make_fish_size()), dict(code="P-2")):
            with self.subTest(kw=kw), self.assertRaises(IntegrityError), transaction.atomic():
                data = dict(code="P-9", fish_size=self.fish_size, fish_grade=self.grade,
                            net_weight_per_box=Decimal("10"), is_active=True)
                data.update(kw)
                if "fish_size" in kw:
                    data["fish_grade"] = self.grade
                Product.objects.bulk_create([Product(**data)])

    def test_net_weight_must_be_positive_in_service_and_database(self):
        for bad in ("0", "-1", "abc"):
            with self.subTest(weight=bad), self.assertRaises(CatalogValidationError) as ctx:
                create_product(**self._kwargs(net_weight_per_box=bad))
            self.assertEqual(ctx.exception.field, "net_weight_per_box")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.bulk_create([Product(code="Z", fish_size=self.fish_size, fish_grade=self.grade,
                                                 net_weight_per_box=Decimal("0"), is_active=True)])

    def test_required_arguments(self):
        for field in ("code", "fish_size", "fish_grade"):
            with self.subTest(field=field), self.assertRaises(CatalogValidationError) as ctx:
                create_product(**self._kwargs(**{field: None if field != "code" else ""}))
            self.assertEqual(ctx.exception.field, field)

    def test_form_rejects_duplicates_and_non_positive_weight(self):
        make_product(self.fish_size, self.grade, code="P-1")
        base = dict(code="P-2", fish_size=self.fish_size.pk, fish_grade=self.grade.pk,
                    net_weight_per_box="10", is_active="on")
        form = ProductForm(data=base)
        self.assertFalse(form.is_valid())
        self.assertTrue(form.non_field_errors())
        form = ProductForm(data={**base, "code": "P-1", "fish_size": make_fish_size().pk})
        self.assertFalse(form.is_valid())
        self.assertIn("code", form.errors)
        form = ProductForm(data={**base, "fish_size": make_fish_size().pk, "net_weight_per_box": "0"})
        self.assertFalse(form.is_valid())
        self.assertIn("net_weight_per_box", form.errors)


class ProductBoxWeightImmutabilityTests(ProductTestBase):
    def setUp(self):
        super().setUp()
        self.product = make_product(self.fish_size, self.grade, net_weight="10.000")

    def test_weight_can_change_while_no_stock_lot_exists(self):
        update_product(self.product, **self._update_kwargs(self.product, net_weight_per_box="12.500"))
        self.assertEqual(Product.objects.get(pk=self.product.pk).net_weight_per_box, Decimal("12.500"))

    def test_product_has_stock_lots(self):
        self.assertFalse(product_has_stock_lots(self.product))
        self.assertFalse(product_has_stock_lots(None))
        self.assertFalse(product_has_stock_lots(Product()))
        make_stock_lot(self.product)
        self.assertTrue(product_has_stock_lots(self.product))

    def test_weight_change_rejected_once_a_stock_lot_exists(self):
        make_stock_lot(self.product)
        with self.assertRaises(CatalogValidationError) as ctx:
            update_product(self.product, **self._update_kwargs(self.product, net_weight_per_box="12.500"))
        self.assertEqual(ctx.exception.field, "net_weight_per_box")
        self.assertEqual(Product.objects.get(pk=self.product.pk).net_weight_per_box, Decimal("10.000"))

    def test_rejected_even_when_the_instance_already_carries_the_new_value(self):
        """ModelForm validation mutates the instance before the service runs."""
        make_stock_lot(self.product)
        self.product.net_weight_per_box = Decimal("12.500")
        with self.assertRaises(CatalogValidationError):
            update_product(self.product, **self._update_kwargs(self.product))
        self.assertEqual(Product.objects.get(pk=self.product.pk).net_weight_per_box, Decimal("10.000"))

    def test_other_fields_remain_editable_with_stock_lots(self):
        make_stock_lot(self.product)
        update_product(self.product, **self._update_kwargs(
            self.product, description="تعديل", is_active=False, net_weight_per_box=Decimal("10"),
        ))
        stored = Product.objects.get(pk=self.product.pk)
        self.assertEqual((stored.description, stored.is_active, stored.net_weight_per_box),
                         ("تعديل", False, Decimal("10.000")))

    def test_numerically_equal_weight_in_other_notation_is_not_a_change(self):
        make_stock_lot(self.product)
        for same in ("10", "10.0", Decimal("10.000"), 10):
            with self.subTest(weight=same):
                update_product(self.product, **self._update_kwargs(self.product, net_weight_per_box=same))

    def test_stock_lots_of_another_product_do_not_lock_this_one(self):
        make_stock_lot(make_product())
        update_product(self.product, **self._update_kwargs(self.product, net_weight_per_box="11"))
        self.assertEqual(Product.objects.get(pk=self.product.pk).net_weight_per_box, Decimal("11.000"))

    def test_stock_lot_lookup_is_skipped_when_weight_is_unchanged(self):
        with mock.patch("catalog.services.product_service.product_has_stock_lots") as lookup:
            update_product(self.product, **self._update_kwargs(self.product, description="x"))
        lookup.assert_not_called()

    def test_form_locks_the_weight_field_when_stock_lots_exist(self):
        self.assertFalse(ProductForm(instance=self.product).fields["net_weight_per_box"].disabled)
        make_stock_lot(self.product)
        form = ProductForm(instance=self.product)
        self.assertTrue(form.fields["net_weight_per_box"].disabled)
        self.assertTrue(form.has_stock_lots)

    def test_form_ignores_a_tampered_weight_when_locked(self):
        make_stock_lot(self.product)
        form = ProductForm(
            data=dict(code=self.product.code, fish_size=self.fish_size.pk, fish_grade=self.grade.pk,
                      net_weight_per_box="99", is_active="on"),
            instance=self.product,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["net_weight_per_box"], Decimal("10.000"))

    def test_update_view_cannot_change_the_weight_when_stock_lots_exist(self):
        make_stock_lot(self.product)
        self.client.force_login(make_manager())
        response = self.client.post(
            reverse("catalog:product_update", kwargs={"pk": self.product.pk}),
            data=dict(code=self.product.code, fish_size=self.fish_size.pk, fish_grade=self.grade.pk,
                      net_weight_per_box="99", description="تعديل", is_active="on"),
        )
        self.assertEqual(response.status_code, 302)
        stored = Product.objects.get(pk=self.product.pk)
        self.assertEqual((stored.net_weight_per_box, stored.description), (Decimal("10.000"), "تعديل"))

    def test_update_view_can_change_the_weight_without_stock_lots(self):
        self.client.force_login(make_manager())
        self.client.post(
            reverse("catalog:product_update", kwargs={"pk": self.product.pk}),
            data=dict(code=self.product.code, fish_size=self.fish_size.pk, fish_grade=self.grade.pk,
                      net_weight_per_box="12", is_active="on"),
        )
        self.assertEqual(Product.objects.get(pk=self.product.pk).net_weight_per_box, Decimal("12.000"))
