from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)

from catalog.forms import (
    UNIT_TYPE_CHOICES,
    CurrencyForm,
    ExchangeRateForm,
    FishGradeForm,
    FishSizeForm,
    FishSpeciesForm,
    ProductForm,
    ProductPriceEntryForm,
    SizeForm,
    StorageLocationForm,
    UnitOfMeasureForm,
)
from catalog.models import (
    Currency,
    ExchangeRate,
    FishGrade,
    FishSize,
    FishSpecies,
    Product,
    ProductPurchasePriceHistory,
    ProductSellingPriceHistory,
    Size,
    StorageLocation,
    UnitOfMeasure,
)
from catalog.services import (
    CatalogProtectedError,
    CatalogValidationError,
    create_currency,
    create_exchange_rate,
    create_fish_size,
    create_grade,
    create_product,
    create_size,
    create_species,
    create_storage_location,
    create_unit,
    delete_currency,
    delete_fish_size,
    delete_size,
    delete_storage_location,
    delete_unit,
    product_has_stock_lots,
    record_product_purchase_price,
    record_product_selling_price,
    set_grade_active,
    set_product_active,
    set_species_active,
    set_storage_location_active,
    update_currency,
    update_fish_size,
    update_grade,
    update_product,
    update_size,
    update_species,
    update_storage_location,
    update_unit,
)
from core.auth import ManagerRequiredMixin, manager_required

PAGE_SIZE = 20


def _build_querystring_without_page(request):
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


def _parse_bool_filter(raw_value):
    if raw_value == "1":
        return True
    if raw_value == "0":
        return False
    return None


class CatalogListMixin(ManagerRequiredMixin):
    paginate_by = PAGE_SIZE

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_querystring"] = _build_querystring_without_page(self.request)
        context["q"] = (self.request.GET.get("q") or "").strip()
        return context


class CatalogServiceCreateMixin(ManagerRequiredMixin):
    service_create = None
    success_message = "تم الحفظ بنجاح."

    def form_valid(self, form):
        try:
            self.object = self.service_create(**form.cleaned_data)
        except CatalogValidationError as exc:
            form.add_error(exc.field, exc.message)
            return self.form_invalid(form)
        messages.success(self.request, self.success_message)
        return redirect(self.get_success_url())


class CatalogServiceUpdateMixin(ManagerRequiredMixin):
    service_update = None
    success_message = "تم التحديث بنجاح."

    def form_valid(self, form):
        try:
            self.object = self.service_update(self.object, **form.cleaned_data)
        except CatalogValidationError as exc:
            form.add_error(exc.field, exc.message)
            return self.form_invalid(form)
        messages.success(self.request, self.success_message)
        return redirect(self.get_success_url())


class CatalogProtectedDeleteMixin(ManagerRequiredMixin):
    service_delete = None
    success_message = "تم الحذف بنجاح."
    protected_redirect_url = None

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        try:
            self.service_delete(self.object)
        except CatalogProtectedError as exc:
            messages.error(request, str(exc))
            return redirect(self.protected_redirect_url or self.success_url)
        messages.success(request, self.success_message)
        return redirect(self.success_url)


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
class CatalogDashboardView(ManagerRequiredMixin, TemplateView):
    template_name = "catalog/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            {
                "currencies_count": Currency.objects.count(),
                "base_currency": Currency.objects.filter(is_base_currency=True).first(),
                "exchange_rates_count": ExchangeRate.objects.count(),
                "units_count": UnitOfMeasure.objects.count(),
                "species_count": FishSpecies.objects.count(),
                "active_species_count": FishSpecies.objects.filter(is_active=True).count(),
                "sizes_count": Size.objects.count(),
                "fish_sizes_count": FishSize.objects.count(),
                "grades_count": FishGrade.objects.count(),
                "active_grades_count": FishGrade.objects.filter(is_active=True).count(),
                "products_count": Product.objects.count(),
                "active_products_count": Product.objects.filter(is_active=True).count(),
                "storage_locations_count": StorageLocation.objects.count(),
                "active_storage_locations_count": StorageLocation.objects.filter(is_active=True).count(),
            }
        )
        return context


# ---------------------------------------------------------------------------
# Currency
# ---------------------------------------------------------------------------
class CurrencyListView(CatalogListMixin, ListView):
    model = Currency
    template_name = "catalog/currency_list.html"
    context_object_name = "currencies"

    def get_queryset(self):
        qs = Currency.objects.order_by("-is_base_currency", "code")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q) | Q(symbol__icontains=q))
        is_base = _parse_bool_filter(self.request.GET.get("is_base"))
        if is_base is not None:
            qs = qs.filter(is_base_currency=is_base)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_base"] = self.request.GET.get("is_base", "")
        return context


class CurrencyDetailView(ManagerRequiredMixin, DetailView):
    model = Currency
    template_name = "catalog/currency_detail.html"
    context_object_name = "currency"


class CurrencyCreateView(CatalogServiceCreateMixin, CreateView):
    model = Currency
    form_class = CurrencyForm
    template_name = "catalog/currency_form.html"
    service_create = staticmethod(create_currency)
    success_message = "تمت إضافة العملة بنجاح."
    success_url = reverse_lazy("catalog:currency_list")


class CurrencyUpdateView(CatalogServiceUpdateMixin, UpdateView):
    model = Currency
    form_class = CurrencyForm
    template_name = "catalog/currency_form.html"
    service_update = staticmethod(update_currency)
    success_message = "تم تحديث بيانات العملة بنجاح."

    def get_success_url(self):
        return reverse("catalog:currency_detail", kwargs={"pk": self.object.pk})


class CurrencyDeleteView(CatalogProtectedDeleteMixin, DeleteView):
    model = Currency
    template_name = "catalog/currency_confirm_delete.html"
    context_object_name = "currency"
    service_delete = staticmethod(delete_currency)
    success_message = "تم حذف العملة بنجاح."
    success_url = reverse_lazy("catalog:currency_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        obj = self.object
        context["is_referenced"] = (
            obj.exchange_rates_from.exists()
            or obj.exchange_rates_to.exists()
            or obj.customers.exists()
            or obj.sales_invoices.exists()
        )
        return context


# ---------------------------------------------------------------------------
# ExchangeRate (Read & Create ONLY – immutable history)
# ---------------------------------------------------------------------------
class ExchangeRateListView(CatalogListMixin, ListView):
    model = ExchangeRate
    template_name = "catalog/exchange_rate_list.html"
    context_object_name = "exchange_rates"

    def get_queryset(self):
        qs = ExchangeRate.objects.select_related("from_currency", "to_currency").order_by(
            "-effective_at", "-id"
        )
        from_currency = self.request.GET.get("from_currency")
        to_currency = self.request.GET.get("to_currency")
        effective_from = parse_date(self.request.GET.get("effective_from") or "")
        effective_to = parse_date(self.request.GET.get("effective_to") or "")

        if from_currency and from_currency.isdigit():
            qs = qs.filter(from_currency_id=int(from_currency))
        if to_currency and to_currency.isdigit():
            qs = qs.filter(to_currency_id=int(to_currency))
        if effective_from:
            qs = qs.filter(effective_at__date__gte=effective_from)
        if effective_to:
            qs = qs.filter(effective_at__date__lte=effective_to)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["currencies"] = Currency.objects.order_by("code")
        context["selected_from_currency"] = self.request.GET.get("from_currency", "")
        context["selected_to_currency"] = self.request.GET.get("to_currency", "")
        context["effective_from"] = self.request.GET.get("effective_from", "")
        context["effective_to"] = self.request.GET.get("effective_to", "")
        return context


class ExchangeRateDetailView(ManagerRequiredMixin, DetailView):
    model = ExchangeRate
    template_name = "catalog/exchange_rate_detail.html"
    context_object_name = "exchange_rate"

    def get_queryset(self):
        return ExchangeRate.objects.select_related("from_currency", "to_currency")


class ExchangeRateCreateView(CatalogServiceCreateMixin, CreateView):
    model = ExchangeRate
    form_class = ExchangeRateForm
    template_name = "catalog/exchange_rate_form.html"
    service_create = staticmethod(create_exchange_rate)
    success_message = "تم تسجيل سعر الصرف التاريخي بنجاح."
    success_url = reverse_lazy("catalog:exchange_rate_list")


@manager_required
@require_POST
def exchange_rate_sync_now_view(request):
    from catalog.services.exchange_rates import ExchangeRateSyncError, sync_exchange_rates

    try:
        res = sync_exchange_rates()
    except ExchangeRateSyncError as exc:
        messages.error(request, f"تعذر تحديث أسعار الصرف: {exc}")
    else:
        messages.success(
            request,
            f"تمت مزامنة أسعار الصرف بنجاح — أُضيف {res.created} سعر جديد | موجود مسبقاً: {res.skipped}.",
        )
        for w in res.warnings:
            messages.warning(request, w)
    return redirect("catalog:exchange_rate_list")


# ---------------------------------------------------------------------------
# UnitOfMeasure
# ---------------------------------------------------------------------------
class UnitOfMeasureListView(CatalogListMixin, ListView):
    model = UnitOfMeasure
    template_name = "catalog/unit_list.html"
    context_object_name = "units"

    def get_queryset(self):
        qs = UnitOfMeasure.objects.order_by("unit_type", "-is_base_unit", "code")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q) | Q(symbol__icontains=q))
        unit_type = (self.request.GET.get("unit_type") or "").strip().upper()
        if unit_type in UnitOfMeasure.UnitType.values:
            qs = qs.filter(unit_type=unit_type)
        is_base = _parse_bool_filter(self.request.GET.get("is_base"))
        if is_base is not None:
            qs = qs.filter(is_base_unit=is_base)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["unit_type"] = self.request.GET.get("unit_type", "")
        context["unit_type_choices"] = UNIT_TYPE_CHOICES
        context["is_base"] = self.request.GET.get("is_base", "")
        return context


class UnitOfMeasureDetailView(ManagerRequiredMixin, DetailView):
    model = UnitOfMeasure
    template_name = "catalog/unit_detail.html"
    context_object_name = "unit"


class UnitOfMeasureCreateView(CatalogServiceCreateMixin, CreateView):
    model = UnitOfMeasure
    form_class = UnitOfMeasureForm
    template_name = "catalog/unit_form.html"
    service_create = staticmethod(create_unit)
    success_message = "تمت إضافة وحدة القياس بنجاح."
    success_url = reverse_lazy("catalog:unit_list")


class UnitOfMeasureUpdateView(CatalogServiceUpdateMixin, UpdateView):
    model = UnitOfMeasure
    form_class = UnitOfMeasureForm
    template_name = "catalog/unit_form.html"
    service_update = staticmethod(update_unit)
    success_message = "تم تحديث وحدة القياس بنجاح."

    def get_success_url(self):
        return reverse("catalog:unit_detail", kwargs={"pk": self.object.pk})


class UnitOfMeasureDeleteView(CatalogProtectedDeleteMixin, DeleteView):
    model = UnitOfMeasure
    template_name = "catalog/unit_confirm_delete.html"
    context_object_name = "unit"
    service_delete = staticmethod(delete_unit)
    success_message = "تم حذف وحدة القياس بنجاح."
    success_url = reverse_lazy("catalog:unit_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_referenced"] = self.object.fish_sizes.exists()
        return context


# ---------------------------------------------------------------------------
# FishSpecies (Activate / Deactivate supported; no physical delete)
# ---------------------------------------------------------------------------
class FishSpeciesListView(CatalogListMixin, ListView):
    model = FishSpecies
    template_name = "catalog/species_list.html"
    context_object_name = "species_list"

    def get_queryset(self):
        qs = FishSpecies.objects.order_by("-is_active", "name_ar")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(code__icontains=q)
                | Q(name_ar__icontains=q)
                | Q(name_en__icontains=q)
                | Q(scientific_name__icontains=q)
            )
        is_active = _parse_bool_filter(self.request.GET.get("is_active"))
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_active"] = self.request.GET.get("is_active", "")
        return context


class FishSpeciesDetailView(ManagerRequiredMixin, DetailView):
    model = FishSpecies
    template_name = "catalog/species_detail.html"
    context_object_name = "species"


class FishSpeciesCreateView(CatalogServiceCreateMixin, CreateView):
    model = FishSpecies
    form_class = FishSpeciesForm
    template_name = "catalog/species_form.html"
    service_create = staticmethod(create_species)
    success_message = "تمت إضافة نوع السمك بنجاح."
    success_url = reverse_lazy("catalog:species_list")


class FishSpeciesUpdateView(CatalogServiceUpdateMixin, UpdateView):
    model = FishSpecies
    form_class = FishSpeciesForm
    template_name = "catalog/species_form.html"
    service_update = staticmethod(update_species)
    success_message = "تم تحديث بيانات نوع السمك بنجاح."

    def get_success_url(self):
        return reverse("catalog:species_detail", kwargs={"pk": self.object.pk})


@manager_required
@require_POST
def toggle_species_active_view(request, pk):
    species = get_object_or_404(FishSpecies, pk=pk)
    new_state = not species.is_active
    set_species_active(species, new_state)
    messages.success(
        request,
        "تم تفعيل نوع السمك بنجاح." if new_state else "تم تعطيل نوع السمك بنجاح.",
    )
    return redirect("catalog:species_detail", pk=species.pk)


# ---------------------------------------------------------------------------
# Size
# ---------------------------------------------------------------------------
class SizeListView(CatalogListMixin, ListView):
    model = Size
    template_name = "catalog/size_list.html"
    context_object_name = "sizes"

    def get_queryset(self):
        qs = Size.objects.order_by("sort_order", "name_ar")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(name_ar__icontains=q))
        return qs


class SizeDetailView(ManagerRequiredMixin, DetailView):
    model = Size
    template_name = "catalog/size_detail.html"
    context_object_name = "size"


class SizeCreateView(CatalogServiceCreateMixin, CreateView):
    model = Size
    form_class = SizeForm
    template_name = "catalog/size_form.html"
    service_create = staticmethod(create_size)
    success_message = "تمت إضافة المقاس بنجاح."
    success_url = reverse_lazy("catalog:size_list")


class SizeUpdateView(CatalogServiceUpdateMixin, UpdateView):
    model = Size
    form_class = SizeForm
    template_name = "catalog/size_form.html"
    service_update = staticmethod(update_size)
    success_message = "تم تحديث بيانات المقاس بنجاح."

    def get_success_url(self):
        return reverse("catalog:size_detail", kwargs={"pk": self.object.pk})


class SizeDeleteView(CatalogProtectedDeleteMixin, DeleteView):
    model = Size
    template_name = "catalog/size_confirm_delete.html"
    context_object_name = "size"
    service_delete = staticmethod(delete_size)
    success_message = "تم حذف المقاس بنجاح."
    success_url = reverse_lazy("catalog:size_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_referenced"] = self.object.fish_sizes.exists()
        return context


# ---------------------------------------------------------------------------
# FishSize
# ---------------------------------------------------------------------------
class FishSizeListView(CatalogListMixin, ListView):
    model = FishSize
    template_name = "catalog/fish_size_list.html"
    context_object_name = "fish_sizes"

    def get_queryset(self):
        qs = FishSize.objects.select_related(
            "fish_species", "size", "unit_of_measure"
        ).order_by("fish_species__name_ar", "size__sort_order")

        fish_species = self.request.GET.get("fish_species")
        size = self.request.GET.get("size")
        if fish_species and fish_species.isdigit():
            qs = qs.filter(fish_species_id=int(fish_species))
        if size and size.isdigit():
            qs = qs.filter(size_id=int(size))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["species_options"] = FishSpecies.objects.order_by("name_ar")
        context["size_options"] = Size.objects.order_by("sort_order", "name_ar")
        context["selected_species"] = self.request.GET.get("fish_species", "")
        context["selected_size"] = self.request.GET.get("size", "")
        return context


class FishSizeDetailView(ManagerRequiredMixin, DetailView):
    model = FishSize
    template_name = "catalog/fish_size_detail.html"
    context_object_name = "fish_size"

    def get_queryset(self):
        return FishSize.objects.select_related("fish_species", "size", "unit_of_measure")


class FishSizeCreateView(CatalogServiceCreateMixin, CreateView):
    model = FishSize
    form_class = FishSizeForm
    template_name = "catalog/fish_size_form.html"
    service_create = staticmethod(create_fish_size)
    success_message = "تمت إضافة مقاس نوع السمك بنجاح."
    success_url = reverse_lazy("catalog:fish_size_list")


class FishSizeUpdateView(CatalogServiceUpdateMixin, UpdateView):
    model = FishSize
    form_class = FishSizeForm
    template_name = "catalog/fish_size_form.html"
    service_update = staticmethod(update_fish_size)
    success_message = "تم تحديث مقاس نوع السمك بنجاح."

    def get_success_url(self):
        return reverse("catalog:fish_size_detail", kwargs={"pk": self.object.pk})


class FishSizeDeleteView(CatalogProtectedDeleteMixin, DeleteView):
    model = FishSize
    template_name = "catalog/fish_size_confirm_delete.html"
    context_object_name = "fish_size"
    service_delete = staticmethod(delete_fish_size)
    success_message = "تم حذف مقاس نوع السمك بنجاح."
    success_url = reverse_lazy("catalog:fish_size_list")

    def get_queryset(self):
        return FishSize.objects.select_related("fish_species", "size", "unit_of_measure")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_referenced"] = self.object.products.exists()
        return context


# ---------------------------------------------------------------------------
# FishGrade (Activate / Deactivate supported; no physical delete)
# ---------------------------------------------------------------------------
class FishGradeListView(CatalogListMixin, ListView):
    model = FishGrade
    template_name = "catalog/grade_list.html"
    context_object_name = "grades"

    def get_queryset(self):
        qs = FishGrade.objects.order_by("-is_active", "sort_order", "name_ar")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(name_ar__icontains=q) | Q(description__icontains=q))
        is_active = _parse_bool_filter(self.request.GET.get("is_active"))
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_active"] = self.request.GET.get("is_active", "")
        return context


class FishGradeDetailView(ManagerRequiredMixin, DetailView):
    model = FishGrade
    template_name = "catalog/grade_detail.html"
    context_object_name = "grade"


class FishGradeCreateView(CatalogServiceCreateMixin, CreateView):
    model = FishGrade
    form_class = FishGradeForm
    template_name = "catalog/grade_form.html"
    service_create = staticmethod(create_grade)
    success_message = "تمت إضافة درجة الجودة بنجاح."
    success_url = reverse_lazy("catalog:grade_list")


class FishGradeUpdateView(CatalogServiceUpdateMixin, UpdateView):
    model = FishGrade
    form_class = FishGradeForm
    template_name = "catalog/grade_form.html"
    service_update = staticmethod(update_grade)
    success_message = "تم تحديث درجة الجودة بنجاح."

    def get_success_url(self):
        return reverse("catalog:grade_detail", kwargs={"pk": self.object.pk})


@manager_required
@require_POST
def toggle_grade_active_view(request, pk):
    grade = get_object_or_404(FishGrade, pk=pk)
    new_state = not grade.is_active
    set_grade_active(grade, new_state)
    messages.success(
        request,
        "تم تفعيل درجة الجودة بنجاح." if new_state else "تم تعطيل درجة الجودة بنجاح.",
    )
    return redirect("catalog:grade_detail", pk=grade.pk)


# ---------------------------------------------------------------------------
# Product (Activate / Deactivate supported; weight immutable once StockLot exists)
# ---------------------------------------------------------------------------
class ProductListView(CatalogListMixin, ListView):
    model = Product
    template_name = "catalog/product_list.html"
    context_object_name = "products"

    def get_queryset(self):
        qs = Product.objects.select_related(
            "fish_size",
            "fish_size__fish_species",
            "fish_size__size",
            "fish_size__unit_of_measure",
            "fish_grade",
        ).order_by("-is_active", "code")

        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(code__icontains=q)
                | Q(description__icontains=q)
                | Q(fish_size__fish_species__name_ar__icontains=q)
                | Q(fish_size__size__name_ar__icontains=q)
                | Q(fish_grade__name_ar__icontains=q)
            )
        fish_size = self.request.GET.get("fish_size")
        fish_grade = self.request.GET.get("fish_grade")
        if fish_size and fish_size.isdigit():
            qs = qs.filter(fish_size_id=int(fish_size))
        if fish_grade and fish_grade.isdigit():
            qs = qs.filter(fish_grade_id=int(fish_grade))
        is_active = _parse_bool_filter(self.request.GET.get("is_active"))
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["fish_size_options"] = FishSize.objects.select_related(
            "fish_species", "size"
        ).order_by("fish_species__name_ar", "size__sort_order")
        context["grade_options"] = FishGrade.objects.order_by("sort_order", "name_ar")
        context["selected_fish_size"] = self.request.GET.get("fish_size", "")
        context["selected_fish_grade"] = self.request.GET.get("fish_grade", "")
        context["is_active"] = self.request.GET.get("is_active", "")
        return context


class ProductDetailView(ManagerRequiredMixin, DetailView):
    model = Product
    template_name = "catalog/product_detail.html"
    context_object_name = "product"

    def get_queryset(self):
        return Product.objects.select_related(
            "fish_size",
            "fish_size__fish_species",
            "fish_size__size",
            "fish_size__unit_of_measure",
            "fish_grade",
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["has_stock_lots"] = product_has_stock_lots(self.object)
        context["selling_history"] = list(
            self.object.selling_price_history.select_related("recorded_by").order_by("-recorded_at", "-id")[:15]
        )
        context["purchase_history"] = list(
            self.object.purchase_price_history.select_related("recorded_by").order_by("-recorded_at", "-id")[:15]
        )
        return context


class ProductCreateView(CatalogServiceCreateMixin, CreateView):
    model = Product
    form_class = ProductForm
    template_name = "catalog/product_form.html"
    service_create = staticmethod(create_product)
    success_message = "تمت إضافة المنتج بنجاح."
    success_url = reverse_lazy("catalog:product_list")

    def form_valid(self, form):
        try:
            self.object = self.service_create(**form.cleaned_data, recorded_by=self.request.user)
        except CatalogValidationError as exc:
            form.add_error(exc.field, exc.message)
            return self.form_invalid(form)
        messages.success(self.request, self.success_message)
        return redirect(self.get_success_url())


class ProductUpdateView(CatalogServiceUpdateMixin, UpdateView):
    model = Product
    form_class = ProductForm
    template_name = "catalog/product_form.html"
    service_update = staticmethod(update_product)
    success_message = "تم تحديث بيانات المنتج بنجاح."

    def form_valid(self, form):
        try:
            self.object = self.service_update(self.object, **form.cleaned_data, recorded_by=self.request.user)
        except CatalogValidationError as exc:
            form.add_error(exc.field, exc.message)
            return self.form_invalid(form)
        messages.success(self.request, self.success_message)
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["has_stock_lots"] = product_has_stock_lots(self.object)
        return context

    def get_success_url(self):
        return reverse("catalog:product_detail", kwargs={"pk": self.object.pk})


@manager_required
def product_price_list_view(request):
    if request.method == "POST":
        entry_form = ProductPriceEntryForm(request.POST)
        if entry_form.is_valid():
            cd = entry_form.cleaned_data
            try:
                if cd["price_type"] == "SELLING":
                    record_product_selling_price(
                        cd["product"],
                        cd["price"],
                        recorded_by=request.user,
                        notes=cd.get("notes"),
                    )
                    messages.success(request, f"تم تسجيل سعر البيع الجديد ({cd['price']}) للمنتج {cd['product'].code}.")
                else:
                    record_product_purchase_price(
                        cd["product"],
                        cd["price"],
                        recorded_by=request.user,
                        notes=cd.get("notes"),
                    )
                    messages.success(request, f"تم تسجيل سعر الشراء الجديد ({cd['price']}) للمنتج {cd['product'].code}.")
                return redirect("catalog:product_price_list")
            except CatalogValidationError as exc:
                entry_form.add_error(exc.field, exc.message)
    else:
        initial = {}
        if (request.GET.get("product") or "").isdigit():
            initial["product"] = int(request.GET["product"])
        entry_form = ProductPriceEntryForm(initial=initial)

    q = (request.GET.get("q") or "").strip()
    price_type = (request.GET.get("price_type") or "all").strip()
    selected_product = (request.GET.get("product") or "").strip()
    date_from_raw = (request.GET.get("date_from") or "").strip()
    date_to_raw = (request.GET.get("date_to") or "").strip()
    min_price_raw = (request.GET.get("min_price") or "").strip()
    max_price_raw = (request.GET.get("max_price") or "").strip()

    def _apply_filters(qs):
        qs = qs.select_related(
            "product__fish_size__fish_species",
            "product__fish_size__size",
            "product__fish_grade",
            "recorded_by",
        )
        if q:
            qs = qs.filter(
                Q(product__code__icontains=q)
                | Q(product__fish_size__fish_species__name_ar__icontains=q)
                | Q(product__fish_size__size__name_ar__icontains=q)
                | Q(product__fish_grade__name_ar__icontains=q)
                | Q(notes__icontains=q)
            )
        if selected_product.isdigit():
            qs = qs.filter(product_id=int(selected_product))
        df = parse_date(date_from_raw) if date_from_raw else None
        dt = parse_date(date_to_raw) if date_to_raw else None
        if df:
            qs = qs.filter(recorded_at__date__gte=df)
        if dt:
            qs = qs.filter(recorded_at__date__lte=dt)
        if min_price_raw:
            try:
                qs = qs.filter(price__gte=Decimal(min_price_raw))
            except (InvalidOperation, ValueError):
                pass
        if max_price_raw:
            try:
                qs = qs.filter(price__lte=Decimal(max_price_raw))
            except (InvalidOperation, ValueError):
                pass
        return qs.order_by("-recorded_at", "-id")

    selling_rows = (
        list(_apply_filters(ProductSellingPriceHistory.objects.all())[:100])
        if price_type in ("all", "selling")
        else []
    )
    purchase_rows = (
        list(_apply_filters(ProductPurchasePriceHistory.objects.all())[:100])
        if price_type in ("all", "purchase")
        else []
    )

    products_options = list(
        Product.objects.select_related("fish_size__fish_species", "fish_size__size", "fish_grade").order_by("code")
    )
    return render(
        request,
        "catalog/product_price_list.html",
        {
            "entry_form": entry_form,
            "selling_rows": selling_rows,
            "purchase_rows": purchase_rows,
            "products_options": products_options,
            "q": q,
            "price_type": price_type,
            "selected_product": selected_product,
            "date_from": date_from_raw,
            "date_to": date_to_raw,
            "min_price": min_price_raw,
            "max_price": max_price_raw,
        },
    )


@manager_required
@require_POST
def toggle_product_active_view(request, pk):
    product = get_object_or_404(Product, pk=pk)
    new_state = not product.is_active
    set_product_active(product, new_state)
    messages.success(
        request,
        "تم تفعيل المنتج بنجاح." if new_state else "تم تعطيل المنتج بنجاح.",
    )
    return redirect("catalog:product_detail", pk=product.pk)


# ---------------------------------------------------------------------------
# StorageLocation
# ---------------------------------------------------------------------------
class StorageLocationListView(CatalogListMixin, ListView):
    model = StorageLocation
    template_name = "catalog/storage_location_list.html"
    context_object_name = "locations"

    def get_queryset(self):
        qs = StorageLocation.objects.select_related("parent").order_by("code")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q))
        location_type = (self.request.GET.get("location_type") or "").strip()
        if location_type in StorageLocation.LocationType.values:
            qs = qs.filter(location_type=location_type)
        parent_id = self.request.GET.get("parent")
        if parent_id and parent_id.isdigit():
            qs = qs.filter(parent_id=int(parent_id))
        is_active = _parse_bool_filter(self.request.GET.get("is_active"))
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["location_types"] = StorageLocation.LocationType.choices
        context["parent_options"] = StorageLocation.objects.order_by("code")
        context["selected_type"] = self.request.GET.get("location_type", "")
        context["selected_parent"] = self.request.GET.get("parent", "")
        context["is_active"] = self.request.GET.get("is_active", "")
        return context


class StorageLocationDetailView(ManagerRequiredMixin, DetailView):
    model = StorageLocation
    template_name = "catalog/storage_location_detail.html"
    context_object_name = "location"

    def get_queryset(self):
        return StorageLocation.objects.select_related("parent")

    def get_context_data(self, **kwargs):
        from decimal import Decimal

        context = super().get_context_data(**kwargs)
        children = list(self.object.children.order_by("code"))
        children_total = sum(
            (c.capacity_kg for c in children if c.capacity_kg is not None),
            Decimal("0.000"),
        )
        remaining_capacity = (
            self.object.capacity_kg - children_total
            if self.object.capacity_kg is not None
            else None
        )
        context["children"] = children
        context["children_capacity_total"] = children_total
        context["remaining_capacity"] = remaining_capacity
        context["balances"] = self.object.balances.select_related("stock_lot__product").order_by(
            "stock_lot__lot_code"
        )
        return context


class StorageLocationCreateView(CatalogServiceCreateMixin, CreateView):
    model = StorageLocation
    form_class = StorageLocationForm
    template_name = "catalog/storage_location_form.html"
    service_create = staticmethod(create_storage_location)
    success_message = "تمت إضافة موقع التخزين بنجاح."
    success_url = reverse_lazy("catalog:storage_location_list")

    def get_initial(self):
        initial = super().get_initial()
        parent_id = self.request.GET.get("parent")
        if parent_id and parent_id.isdigit():
            parent = StorageLocation.objects.filter(pk=int(parent_id), is_active=True).first()
            if parent is not None:
                initial["parent"] = parent
        return initial


class StorageLocationUpdateView(CatalogServiceUpdateMixin, UpdateView):
    model = StorageLocation
    form_class = StorageLocationForm
    template_name = "catalog/storage_location_form.html"
    service_update = staticmethod(update_storage_location)
    success_message = "تم تحديث بيانات موقع التخزين بنجاح."

    def get_success_url(self):
        return reverse("catalog:storage_location_detail", kwargs={"pk": self.object.pk})


class StorageLocationDeleteView(CatalogProtectedDeleteMixin, DeleteView):
    model = StorageLocation
    template_name = "catalog/storage_location_confirm_delete.html"
    context_object_name = "location"
    service_delete = staticmethod(delete_storage_location)
    success_message = "تم حذف موقع التخزين بنجاح."
    success_url = reverse_lazy("catalog:storage_location_list")

    def get_queryset(self):
        return StorageLocation.objects.select_related("parent")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        obj = self.object
        context["is_referenced"] = (
            obj.children.exists()
            or obj.production_batches.exists()
            or obj.balances.exists()
            or obj.movements_in.exists()
            or obj.movements_out.exists()
        )
        return context


@manager_required
@require_POST
def toggle_storage_location_active_view(request, pk):
    location = get_object_or_404(StorageLocation, pk=pk)
    new_state = not location.is_active
    try:
        set_storage_location_active(location, new_state)
    except CatalogValidationError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(
            request,
            "تم تفعيل موقع التخزين بنجاح." if new_state else "تم تعطيل موقع التخزين بنجاح.",
        )
    return redirect("catalog:storage_location_detail", pk=location.pk)

