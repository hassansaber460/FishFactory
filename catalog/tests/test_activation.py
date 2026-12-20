from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from catalog.forms import FishGradeForm, FishSpeciesForm, ProductForm
from catalog.models import FishGrade, FishSpecies, Product
from catalog.services import (
    create_grade,
    create_product,
    create_species,
    set_grade_active,
    set_product_active,
    set_species_active,
)

from .helpers import make_fish_size, make_grade, make_manager, make_product, make_species, make_stock_lot

# (model, factory, service setter, toggle url name, detail url name, success texts)
CASES = {
    "species": (FishSpecies, make_species, set_species_active, "species_toggle_active", "species_detail",
                ("تم تفعيل نوع السمك بنجاح.", "تم تعطيل نوع السمك بنجاح.")),
    "grade": (FishGrade, make_grade, set_grade_active, "grade_toggle_active", "grade_detail",
              ("تم تفعيل درجة الجودة بنجاح.", "تم تعطيل درجة الجودة بنجاح.")),
    "product": (Product, make_product, set_product_active, "product_toggle_active", "product_detail",
                ("تم تفعيل المنتج بنجاح.", "تم تعطيل المنتج بنجاح.")),
}


class ActivationServiceTests(TestCase):
    def test_deactivate_then_reactivate_persists(self):
        for name, (model, factory, setter, *_rest) in CASES.items():
            with self.subTest(entity=name):
                obj = factory(is_active=True)
                returned = setter(obj, False)
                self.assertIs(returned, obj)
                self.assertFalse(model.objects.get(pk=obj.pk).is_active)
                setter(obj, True)
                self.assertTrue(model.objects.get(pk=obj.pk).is_active)

    def test_setting_the_current_state_again_is_harmless(self):
        for name, (model, factory, setter, *_rest) in CASES.items():
            with self.subTest(entity=name):
                obj = factory(is_active=False)
                setter(obj, False)
                setter(obj, False)
                self.assertFalse(model.objects.get(pk=obj.pk).is_active)

    def test_only_the_flag_changes_and_nothing_is_deleted(self):
        for name, (model, factory, setter, *_rest) in CASES.items():
            with self.subTest(entity=name):
                obj = factory(is_active=True)
                before = {f.name: getattr(model.objects.get(pk=obj.pk), f.attname) for f in model._meta.fields}
                count = model.objects.count()
                setter(obj, False)
                after = {f.name: getattr(model.objects.get(pk=obj.pk), f.attname) for f in model._meta.fields}
                before["is_active"] = False
                self.assertEqual(before, after)
                self.assertEqual(model.objects.count(), count)

    def test_truthy_and_falsy_values_are_coerced_to_bool(self):
        obj = make_species(is_active=True)
        set_species_active(obj, 0)
        self.assertIs(FishSpecies.objects.get(pk=obj.pk).is_active, False)
        set_species_active(obj, 1)
        self.assertIs(FishSpecies.objects.get(pk=obj.pk).is_active, True)

    def test_deactivating_does_not_touch_related_records(self):
        product = make_product()
        species, grade = product.fish_size.fish_species, product.fish_grade
        set_species_active(species, False)
        set_grade_active(grade, False)
        product.refresh_from_db()
        self.assertTrue(product.is_active)
        self.assertEqual((product.fish_size_id, product.fish_grade_id), (product.fish_size.pk, grade.pk))

    def test_product_with_stock_lots_can_still_be_deactivated(self):
        product = make_product()
        make_stock_lot(product)
        set_product_active(product, False)
        self.assertFalse(Product.objects.get(pk=product.pk).is_active)

    def test_create_services_honour_is_active(self):
        species = create_species(code="s1", name_ar="نوع", is_active=False)
        grade = create_grade(code="g1", name_ar="درجة", is_active=False)
        active_species = create_species(code="s2", name_ar="نوع 2")
        active_grade = create_grade(code="g2", name_ar="درجة 2")
        product = create_product(
            code="p1",
            fish_size=make_fish_size(species=active_species),
            fish_grade=active_grade,
            net_weight_per_box="10",
            is_active=False,
        )
        self.assertEqual([species.is_active, grade.is_active, product.is_active], [False, False, False])
        self.assertEqual([active_species.is_active, active_grade.is_active], [True, True])  # default
        self.assertFalse(FishSpecies.objects.get(pk=species.pk).is_active)
        self.assertFalse(FishGrade.objects.get(pk=grade.pk).is_active)
        self.assertFalse(Product.objects.get(pk=product.pk).is_active)

    def test_update_services_can_toggle_the_flag_too(self):
        from catalog.services import update_species
        species = make_species(is_active=True)
        update_species(species, code=species.code, name_ar=species.name_ar, is_active=False)
        self.assertFalse(FishSpecies.objects.get(pk=species.pk).is_active)


class ActivationViewTests(TestCase):
    def setUp(self):
        self.client.force_login(make_manager())

    def test_post_flips_the_state_back_and_forth_with_an_arabic_message(self):
        for name, (model, factory, _setter, toggle, detail, (on_msg, off_msg)) in CASES.items():
            with self.subTest(entity=name):
                obj = factory(is_active=True)
                url = reverse(f"catalog:{toggle}", kwargs={"pk": obj.pk})

                response = self.client.post(url)
                self.assertRedirects(response, reverse(f"catalog:{detail}", kwargs={"pk": obj.pk}),
                                     fetch_redirect_response=False)
                self.assertFalse(model.objects.get(pk=obj.pk).is_active)
                self.assertIn(off_msg, [str(m) for m in get_messages(response.wsgi_request)])

                response = self.client.post(url)
                self.assertTrue(model.objects.get(pk=obj.pk).is_active)
                self.assertIn(on_msg, [str(m) for m in get_messages(response.wsgi_request)])

    def test_get_is_not_allowed_and_changes_nothing(self):
        for name, (model, factory, _setter, toggle, *_rest) in CASES.items():
            with self.subTest(entity=name):
                obj = factory(is_active=True)
                response = self.client.get(reverse(f"catalog:{toggle}", kwargs={"pk": obj.pk}))
                self.assertEqual(response.status_code, 405)
                self.assertTrue(model.objects.get(pk=obj.pk).is_active)

    def test_unknown_object_is_404(self):
        for name, (_model, _factory, _setter, toggle, *_rest) in CASES.items():
            with self.subTest(entity=name):
                self.assertEqual(self.client.post(reverse(f"catalog:{toggle}", kwargs={"pk": 999999})).status_code, 404)

    def test_anonymous_users_are_redirected_to_login_and_nothing_changes(self):
        self.client.logout()
        for name, (model, factory, _setter, toggle, *_rest) in CASES.items():
            with self.subTest(entity=name):
                obj = factory(is_active=True)
                response = self.client.post(reverse(f"catalog:{toggle}", kwargs={"pk": obj.pk}))
                self.assertEqual(response.status_code, 302)
                self.assertIn("login", response["Location"])
                self.assertTrue(model.objects.get(pk=obj.pk).is_active)

    def test_inactive_accounts_are_refused(self):
        user = make_manager()
        user.is_active = False
        user.save()
        self.client.force_login(user)  # force_login ignores is_active; the view must not
        obj = make_species(is_active=True)
        response = self.client.post(reverse("catalog:species_toggle_active", kwargs={"pk": obj.pk}))
        self.assertIn(response.status_code, (302, 403))
        self.assertTrue(FishSpecies.objects.get(pk=obj.pk).is_active)

    def test_deactivated_records_stay_visible_and_filterable_in_lists(self):
        active, inactive = make_product(is_active=True), make_product(is_active=False)
        url = reverse("catalog:product_list")
        self.assertEqual({p.pk for p in self.client.get(url).context["products"]}, {active.pk, inactive.pk})
        self.assertEqual([p.pk for p in self.client.get(url, {"is_active": "0"}).context["products"]], [inactive.pk])
        self.assertEqual([p.pk for p in self.client.get(url, {"is_active": "1"}).context["products"]], [active.pk])

        species_url = reverse("catalog:species_list")
        make_species(is_active=True)
        off = make_species(is_active=False)
        self.assertEqual([s.pk for s in self.client.get(species_url, {"is_active": "0"}).context["species_list"]], [off.pk])


class ActivationFormDefaultTests(TestCase):
    def test_new_records_default_to_active(self):
        for form_class in (FishSpeciesForm, FishGradeForm, ProductForm):
            with self.subTest(form=form_class.__name__):
                self.assertTrue(form_class().fields["is_active"].initial)
