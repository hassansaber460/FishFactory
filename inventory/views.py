from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView, TemplateView

from catalog.models import FishSpecies, Product, StorageLocation
from core.auth import ManagerRequiredMixin, manager_required
from inventory.forms import (
    ProductionBatchCancelForm,
    ProductionBatchCompleteHeaderForm,
    ProductionBatchForm,
    ProductionBatchInputForm,
    ProductionLotSpecFormSet,
    StockAdjustmentForm,
    StockLotStatusForm,
    StockReversalForm,
    StockSaleIssueForm,
    StockTransferForm,
)
from inventory.models import (
    MovementType,
    ProductionBatch,
    ProductionBatchInput,
    ProductionBatchStatus,
    StockBalance,
    StockLot,
    StockLotStatus,
    StockMovement,
)
from inventory.services import (
    BALANCE_LOCATION_TYPES,
    DEFAULT_FREEZING_HOURS,
    REFRIGERATOR_LOCATION_TYPES,
    InventoryValidationError,
    add_batch_input,
    cancel_production_batch,
    complete_production_batch,
    create_production_batch,
    get_freezer_3d_tree,
    get_location_path_label,
    get_location_root_refrigerator,
    get_refrigerator_visual_states,
    post_adjustment,
    post_reversal,
    post_sale_issue,
    post_transfer,
    reconcile_stock_balance,
    remove_batch_input,
    set_stock_lot_status,
    update_batch_input,
    update_production_batch,
)
from sales.models import InvoiceStatus, SalesInvoice, SalesInvoiceItem

PAGE_SIZE = 20


def _build_querystring_without_page(request):
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


def _add_service_error(form, exc):
    target_field = exc.field if getattr(exc, "field", None) in form.fields else None
    form.add_error(target_field, exc.message)


class InventoryListMixin(ManagerRequiredMixin):
    paginate_by = PAGE_SIZE

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_querystring"] = _build_querystring_without_page(self.request)
        context["q"] = (self.request.GET.get("q") or "").strip()
        return context


class InventoryDashboardView(ManagerRequiredMixin, TemplateView):
    template_name = "inventory/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        total_on_hand = (
            StockBalance.objects.aggregate(total=Sum("quantity_on_hand"))["total"]
            or Decimal("0.000")
        )
        context.update(
            {
                "batches_total": ProductionBatch.objects.count(),
                "batches_in_progress": ProductionBatch.objects.filter(
                    status=ProductionBatchStatus.IN_PROGRESS
                ).count(),
                "batches_completed": ProductionBatch.objects.filter(
                    status=ProductionBatchStatus.COMPLETED
                ).count(),
                "lots_total": StockLot.objects.count(),
                "lots_available": StockLot.objects.filter(status=StockLotStatus.AVAILABLE).count(),
                "balances_count": StockBalance.objects.filter(quantity_on_hand__gt=0).count(),
                "total_on_hand": total_on_hand,
                "movements_count": StockMovement.objects.count(),
                "refrigerator_data": get_refrigerator_visual_states(),
            }
        )
        return context


# ---------------------------------------------------------------------------
# ProductionBatch
# ---------------------------------------------------------------------------
class ProductionBatchListView(InventoryListMixin, ListView):
    model = ProductionBatch
    template_name = "inventory/batch_list.html"
    context_object_name = "batches"

    def get_queryset(self):
        qs = ProductionBatch.objects.select_related("freezing_location", "created_by").order_by(
            "-started_at", "-id"
        )
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(batch_code__icontains=q) | Q(notes__icontains=q))
        status = (self.request.GET.get("status") or "").strip()
        if status in ProductionBatchStatus.values:
            qs = qs.filter(status=status)
        loc = self.request.GET.get("freezing_location")
        if loc and loc.isdigit():
            qs = qs.filter(freezing_location_id=int(loc))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["status_choices"] = ProductionBatchStatus.choices
        context["freezer_locations"] = StorageLocation.objects.filter(
            location_type=StorageLocation.LocationType.FREEZER
        ).order_by("code")
        context["selected_status"] = self.request.GET.get("status", "")
        context["selected_location"] = self.request.GET.get("freezing_location", "")
        return context


class ProductionBatchDetailView(ManagerRequiredMixin, DetailView):
    model = ProductionBatch
    template_name = "inventory/batch_detail.html"
    context_object_name = "batch"

    def get_queryset(self):
        return ProductionBatch.objects.select_related("freezing_location", "created_by")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        inputs = list(
            self.object.inputs.select_related(
                "quality_inspection_item__fish_species",
                "quality_inspection_item__quality_inspection__receiving_batch__supplier",
            ).order_by("id")
        )
        lots = list(
            self.object.stock_lots.select_related(
                "product__fish_size__fish_species",
                "product__fish_size__size",
                "product__fish_grade",
            ).order_by("id")
        )
        total_input = sum((item.quantity_used for item in inputs), Decimal("0.000"))
        total_output = sum((lot.quantity_produced for lot in lots), Decimal("0.000"))
        context.update(
            {
                "inputs": inputs,
                "lots": lots,
                "total_input": total_input,
                "total_output": total_output,
                "is_in_progress": self.object.status == ProductionBatchStatus.IN_PROGRESS,
            }
        )
        return context


@manager_required
def batch_create_view(request):
    if request.method == "POST":
        form = ProductionBatchForm(request.POST, user=request.user)
        if form.is_valid():
            try:
                batch = create_production_batch(
                    **form.cleaned_data,
                    created_by=request.user,
                )
            except InventoryValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم إنشاء دفعة الإنتاج بنجاح.")
                return redirect("inventory:batch_detail", pk=batch.pk)
    else:
        now_local = timezone.localtime()
        exp_local = now_local + timedelta(hours=DEFAULT_FREEZING_HOURS)
        form = ProductionBatchForm(
            user=request.user,
            initial={
                "started_at": now_local.strftime("%Y-%m-%dT%H:%M"),
                "expected_freezing_ended_at": exp_local.strftime("%Y-%m-%dT%H:%M"),
            },
        )
    return render(request, "inventory/batch_form.html", {"form": form, "is_create": True})


@manager_required
def batch_update_view(request, pk):
    batch = get_object_or_404(ProductionBatch, pk=pk)
    if batch.status != ProductionBatchStatus.IN_PROGRESS:
        messages.error(request, "لا يمكن تعديل دفعة إنتاج مكتملة أو ملغاة.")
        return redirect("inventory:batch_detail", pk=batch.pk)

    if request.method == "POST":
        form = ProductionBatchForm(request.POST, instance=batch, user=request.user)
        if form.is_valid():
            try:
                update_production_batch(
                    batch,
                    **form.cleaned_data,
                    performed_by=request.user,
                )
            except InventoryValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم تحديث بيانات دفعة الإنتاج بنجاح.")
                return redirect("inventory:batch_detail", pk=batch.pk)
    else:
        form = ProductionBatchForm(instance=batch, user=request.user)
    return render(request, "inventory/batch_form.html", {"form": form, "batch": batch, "is_create": False})


@manager_required
def batch_input_create_view(request, batch_pk):
    batch = get_object_or_404(ProductionBatch, pk=batch_pk)
    if batch.status != ProductionBatchStatus.IN_PROGRESS:
        messages.error(request, "لا يمكن إضافة مدخلات إلا لدفعة قيد التنفيذ.")
        return redirect("inventory:batch_detail", pk=batch.pk)

    if request.method == "POST":
        form = ProductionBatchInputForm(request.POST, production_batch=batch)
        if form.is_valid():
            try:
                add_batch_input(
                    batch,
                    quality_inspection_item=form.cleaned_data["quality_inspection_item"],
                    quantity_used=form.cleaned_data["quantity_used"],
                    created_by=request.user,
                )
            except InventoryValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تمت إضافة مدخل دفعة الإنتاج بنجاح.")
                return redirect("inventory:batch_detail", pk=batch.pk)
    else:
        form = ProductionBatchInputForm(production_batch=batch)
    available_items = list(form.fields["quality_inspection_item"].queryset)
    return render(
        request,
        "inventory/batch_input_form.html",
        {
            "form": form,
            "batch": batch,
            "is_create": True,
            "available_items": available_items,
            "has_available_items": bool(available_items),
        },
    )


@manager_required
def batch_input_update_view(request, batch_pk, pk):
    batch = get_object_or_404(ProductionBatch, pk=batch_pk)
    batch_input = get_object_or_404(ProductionBatchInput, pk=pk, production_batch=batch)
    if batch.status != ProductionBatchStatus.IN_PROGRESS:
        messages.error(request, "لا يمكن تعديل مدخلات دفعة مكتملة أو ملغاة.")
        return redirect("inventory:batch_detail", pk=batch.pk)

    if request.method == "POST":
        form = ProductionBatchInputForm(
            request.POST, instance=batch_input, production_batch=batch
        )
        if form.is_valid():
            try:
                update_batch_input(
                    batch_input,
                    quality_inspection_item=form.cleaned_data["quality_inspection_item"],
                    quantity_used=form.cleaned_data["quantity_used"],
                )
            except InventoryValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم تحديث مدخل دفعة الإنتاج بنجاح.")
                return redirect("inventory:batch_detail", pk=batch.pk)
    else:
        form = ProductionBatchInputForm(instance=batch_input, production_batch=batch)
    available_items = list(form.fields["quality_inspection_item"].queryset)
    return render(
        request,
        "inventory/batch_input_form.html",
        {
            "form": form,
            "batch": batch,
            "batch_input": batch_input,
            "is_create": False,
            "available_items": available_items,
            "has_available_items": bool(available_items),
        },
    )


@manager_required
def batch_input_delete_view(request, batch_pk, pk):
    batch = get_object_or_404(ProductionBatch, pk=batch_pk)
    batch_input = get_object_or_404(ProductionBatchInput, pk=pk, production_batch=batch)
    if batch.status != ProductionBatchStatus.IN_PROGRESS:
        messages.error(request, "لا يمكن حذف مدخلات دفعة مكتملة أو ملغاة.")
        return redirect("inventory:batch_detail", pk=batch.pk)

    if request.method == "POST":
        try:
            remove_batch_input(batch_input)
        except InventoryValidationError as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, "تم حذف مدخل دفعة الإنتاج بنجاح.")
        return redirect("inventory:batch_detail", pk=batch.pk)

    return render(
        request,
        "inventory/batch_input_confirm_delete.html",
        {"batch": batch, "batch_input": batch_input},
    )


@manager_required
def batch_complete_view(request, pk):
    batch = get_object_or_404(ProductionBatch.objects.select_related("freezing_location"), pk=pk)
    if batch.status != ProductionBatchStatus.IN_PROGRESS:
        messages.error(request, "لا يمكن إتمام إلا دفعة قيد التنفيذ.")
        return redirect("inventory:batch_detail", pk=batch.pk)

    inputs = list(batch.inputs.select_related("quality_inspection_item__fish_species"))
    total_input = sum((item.quantity_used for item in inputs), Decimal("0.000"))
    species_ids = {item.quality_inspection_item.fish_species_id for item in inputs}
    has_inputs = bool(inputs)
    active_products = list(
        Product.objects.filter(
            is_active=True,
            fish_size__fish_species_id__in=species_ids,
        ).only("id", "net_weight_per_box", "min_box_weight", "max_box_weight", "fish_size_id")
    ) if species_ids else []
    active_species_ids = set(
        Product.objects.filter(
            is_active=True,
            fish_size__fish_species_id__in=species_ids,
        ).values_list("fish_size__fish_species_id", flat=True)
    ) if species_ids else set()
    product_weights = {str(p.pk): str(p.net_weight_per_box) for p in active_products}
    product_box_ranges = {
        str(p.pk): {
            "std": str(p.net_weight_per_box),
            "min": str(p.min_box_weight) if p.min_box_weight is not None else "",
            "max": str(p.max_box_weight) if p.max_box_weight is not None else "",
        }
        for p in active_products
    }
    has_matching_products = bool(active_species_ids)
    missing_product_species = (
        list(
            FishSpecies.objects.filter(pk__in=(species_ids - active_species_ids)).order_by(
                "name_ar"
            )
        )
        if species_ids - active_species_ids
        else []
    )

    if request.method == "POST":
        header_form = ProductionBatchCompleteHeaderForm(request.POST, production_batch=batch)
        formset = ProductionLotSpecFormSet(
            request.POST,
            prefix="lots",
            form_kwargs={
                "species_ids": species_ids,
                "production_batch": batch,
                "user": request.user,
            },
        )
        header_valid = header_form.is_valid()
        formset_valid = formset.is_valid()
        if header_valid and formset_valid:
            lot_specs = []
            for lot_form in formset:
                if not lot_form.cleaned_data or lot_form.cleaned_data.get("DELETE"):
                    continue
                lot_specs.append(lot_form.cleaned_data)
            try:
                _, created_lots = complete_production_batch(
                    batch,
                    ended_at=header_form.cleaned_data["ended_at"],
                    waste_quantity=header_form.cleaned_data["waste_quantity"],
                    lot_specs=lot_specs,
                    performed_by=request.user,
                )
            except InventoryValidationError as exc:
                batch.refresh_from_db()
                if batch.status != ProductionBatchStatus.IN_PROGRESS:
                    messages.error(request, exc.message)
                    return redirect("inventory:batch_detail", pk=batch.pk)
                _add_service_error(header_form, exc)
            else:
                messages.success(
                    request,
                    f"تم إتمام دفعة الإنتاج وتوليد {len(created_lots)} لوط مخزون وترحيل الأرصدة بنجاح.",
                )
                return redirect("inventory:batch_detail", pk=batch.pk)
    else:
        now_local = timezone.localtime()
        started_local = timezone.localtime(batch.started_at)
        default_ended = (
            started_local + timedelta(minutes=1)
            if now_local.replace(second=0, microsecond=0) <= started_local.replace(second=0, microsecond=0)
            else now_local
        )
        header_form = ProductionBatchCompleteHeaderForm(
            production_batch=batch,
            initial={
                "ended_at": default_ended.strftime("%Y-%m-%dT%H:%M"),
                "waste_quantity": batch.waste_quantity,
            },
        )
        formset = ProductionLotSpecFormSet(
            prefix="lots",
            form_kwargs={
                "species_ids": species_ids,
                "production_batch": batch,
                "user": request.user,
            },
        )

    return render(
        request,
        "inventory/batch_complete.html",
        {
            "batch": batch,
            "inputs": inputs,
            "total_input": total_input,
            "has_inputs": has_inputs,
            "has_matching_products": has_matching_products,
            "missing_product_species": missing_product_species,
            "product_weights": product_weights,
            "product_box_ranges": product_box_ranges,
            "header_form": header_form,
            "formset": formset,
        },
    )


@manager_required
def batch_cancel_view(request, pk):
    batch = get_object_or_404(ProductionBatch, pk=pk)
    if batch.status != ProductionBatchStatus.IN_PROGRESS:
        messages.error(request, "لا يمكن إلغاء إلا دفعة قيد التنفيذ.")
        return redirect("inventory:batch_detail", pk=batch.pk)

    if request.method == "POST":
        form = ProductionBatchCancelForm(request.POST)
        if form.is_valid():
            try:
                cancel_production_batch(batch, notes=form.cleaned_data.get("notes"))
            except InventoryValidationError as exc:
                messages.error(request, exc.message)
            else:
                messages.success(request, "تم إلغاء دفعة الإنتاج بنجاح.")
            return redirect("inventory:batch_detail", pk=batch.pk)
    else:
        form = ProductionBatchCancelForm()

    return render(
        request,
        "inventory/batch_confirm_cancel.html",
        {"batch": batch, "form": form},
    )


# ---------------------------------------------------------------------------
# StockLot (Read-only list & detail; created strictly by batch completion)
# ---------------------------------------------------------------------------
class StockLotListView(InventoryListMixin, ListView):
    model = StockLot
    template_name = "inventory/lot_list.html"
    context_object_name = "lots"

    def get_queryset(self):
        qs = StockLot.objects.select_related(
            "production_batch",
            "product__fish_size__fish_species",
            "product__fish_size__size",
            "product__fish_grade",
        ).order_by("-produced_at", "-id")

        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(lot_code__icontains=q)
                | Q(product__code__icontains=q)
                | Q(production_batch__batch_code__icontains=q)
                | Q(product__fish_size__fish_species__name_ar__icontains=q)
            )
        product_id = self.request.GET.get("product")
        if product_id and product_id.isdigit():
            qs = qs.filter(product_id=int(product_id))
        status = (self.request.GET.get("status") or "").strip()
        if status in StockLotStatus.values:
            qs = qs.filter(status=status)
        batch_id = self.request.GET.get("production_batch")
        if batch_id and batch_id.isdigit():
            qs = qs.filter(production_batch_id=int(batch_id))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        for lot in context["lots"]:
            active_balances = list(
                lot.balances.filter(quantity_on_hand__gt=0)
                .select_related("storage_location__parent")
                .order_by("storage_location__code")
            )
            lot.available_on_hand = sum(
                (b.quantity_on_hand for b in active_balances), Decimal("0.000")
            ).quantize(Decimal("0.001"))
            lot.location_summary_rows = []
            for bal in active_balances:
                root = get_location_root_refrigerator(bal.storage_location)
                lot.location_summary_rows.append(
                    {
                        "fridge_code": root.code if root else bal.storage_location.code,
                        "location_path": get_location_path_label(bal.storage_location),
                        "qty": bal.quantity_on_hand,
                    }
                )
            lot.separate_boxes_count = lot.boxes.filter(is_separate=True).count()
        context["product_options"] = Product.objects.order_by("code")
        context["batch_options"] = ProductionBatch.objects.order_by("-started_at")
        context["status_choices"] = StockLotStatus.choices
        context["selected_product"] = self.request.GET.get("product", "")
        context["selected_batch"] = self.request.GET.get("production_batch", "")
        context["selected_status"] = self.request.GET.get("status", "")
        context["refrigerator_data"] = get_refrigerator_visual_states()
        return context


class StockLotDetailView(ManagerRequiredMixin, DetailView):
    model = StockLot
    template_name = "inventory/lot_detail.html"
    context_object_name = "lot"

    def get_queryset(self):
        return StockLot.objects.select_related(
            "production_batch",
            "product__fish_size__fish_species",
            "product__fish_size__size",
            "product__fish_grade",
            "created_by",
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["batch_inputs"] = list(
            self.object.production_batch.inputs.select_related(
                "quality_inspection_item__fish_species",
                "quality_inspection_item__quality_inspection__receiving_batch__supplier",
            ).order_by("id")
        )
        balances = list(
            self.object.balances.select_related("storage_location__parent").order_by(
                "storage_location__code"
            )
        )
        for bal in balances:
            root = get_location_root_refrigerator(bal.storage_location)
            bal.fridge_code = root.code if root else bal.storage_location.code
            bal.location_path = get_location_path_label(bal.storage_location)
        context["balances"] = balances
        context["total_available_on_hand"] = sum(
            (b.quantity_on_hand for b in balances), Decimal("0.000")
        ).quantize(Decimal("0.001"))
        context["lot_boxes"] = list(self.object.boxes.order_by("box_number"))
        context["movements"] = self.object.movements.select_related(
            "from_location",
            "to_location",
            "performed_by",
            "sales_invoice_item__sales_invoice__customer",
        ).order_by("-occurred_at", "-id")
        lot_ct = ContentType.objects.get_for_model(StockLot)
        context["status_history"] = list(
            LogEntry.objects.filter(
                content_type=lot_ct,
                object_id=str(self.object.pk),
                action_flag=CHANGE,
            )
            .select_related("user")
            .order_by("-action_time", "-id")
        )
        context["status_form"] = StockLotStatusForm(lot=self.object)
        return context


@manager_required
@require_POST
def lot_change_status_view(request, pk):
    lot = get_object_or_404(StockLot, pk=pk)
    form = StockLotStatusForm(request.POST, lot=lot)
    if form.is_valid():
        try:
            updated = set_stock_lot_status(
                lot,
                form.cleaned_data["status"],
                performed_by=request.user,
                reason=form.cleaned_data["reason"],
            )
        except InventoryValidationError as exc:
            messages.error(request, exc.message)
        else:
            messages.success(
                request,
                f"تم تغيير حالة اللوط '{updated.lot_code}' إلى '{updated.get_status_display()}' بنجاح.",
            )
    else:
        for errs in form.errors.values():
            for err in errs:
                messages.error(request, err)
    return redirect("inventory:lot_detail", pk=lot.pk)


# ---------------------------------------------------------------------------
# StockBalance (Read-only derived physical stock)
# ---------------------------------------------------------------------------
class StockBalanceListView(InventoryListMixin, ListView):
    model = StockBalance
    template_name = "inventory/balance_list.html"
    context_object_name = "balances"

    def get_queryset(self):
        qs = StockBalance.objects.select_related(
            "stock_lot",
            "stock_lot__product__fish_size__fish_species",
            "stock_lot__product__fish_grade",
            "storage_location",
        ).order_by("storage_location__code", "stock_lot__lot_code")

        lot_id = self.request.GET.get("stock_lot")
        if lot_id and lot_id.isdigit():
            qs = qs.filter(stock_lot_id=int(lot_id))
        product_id = self.request.GET.get("product")
        if product_id and product_id.isdigit():
            qs = qs.filter(stock_lot__product_id=int(product_id))
        loc_id = self.request.GET.get("storage_location")
        if loc_id and loc_id.isdigit():
            qs = qs.filter(storage_location_id=int(loc_id))
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(stock_lot__lot_code__icontains=q)
                | Q(stock_lot__product__code__icontains=q)
                | Q(storage_location__code__icontains=q)
                | Q(storage_location__name__icontains=q)
            )
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        qs = self.get_queryset()
        context["total_quantity"] = qs.aggregate(total=Sum("quantity_on_hand"))["total"] or Decimal("0.000")
        context["lot_options"] = StockLot.objects.order_by("lot_code")
        context["product_options"] = Product.objects.order_by("code")
        context["location_options"] = StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES
        ).order_by("code")
        context["selected_lot"] = self.request.GET.get("stock_lot", "")
        context["selected_product"] = self.request.GET.get("product", "")
        context["selected_location"] = self.request.GET.get("storage_location", "")
        context["refrigerator_data"] = get_refrigerator_visual_states()
        return context


class StockBalanceDetailView(ManagerRequiredMixin, DetailView):
    model = StockBalance
    template_name = "inventory/balance_detail.html"
    context_object_name = "balance"

    def get_queryset(self):
        return StockBalance.objects.select_related(
            "stock_lot__product__fish_size__fish_species",
            "stock_lot__product__fish_grade",
            "storage_location",
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        balance_qty, ledger_qty, is_reconciled = reconcile_stock_balance(
            self.object.stock_lot, self.object.storage_location
        )
        context["ledger_qty"] = ledger_qty
        context["is_reconciled"] = is_reconciled
        context["movements"] = StockMovement.objects.filter(
            stock_lot=self.object.stock_lot
        ).filter(
            Q(from_location=self.object.storage_location)
            | Q(to_location=self.object.storage_location)
        ).select_related("from_location", "to_location", "performed_by").order_by("-occurred_at", "-id")
        return context


# ---------------------------------------------------------------------------
# StockMovement (Immutable ledger + TRANSFER, ADJUSTMENT, REVERSAL UI)
# ---------------------------------------------------------------------------
class StockMovementListView(InventoryListMixin, ListView):
    model = StockMovement
    template_name = "inventory/movement_list.html"
    context_object_name = "movements"

    def get_queryset(self):
        qs = StockMovement.objects.select_related(
            "stock_lot__product",
            "from_location",
            "to_location",
            "sales_invoice_item__sales_invoice",
            "reversal_of",
            "performed_by",
        ).order_by("-occurred_at", "-id")

        movement_type = (self.request.GET.get("movement_type") or "").strip()
        if movement_type in MovementType.values:
            qs = qs.filter(movement_type=movement_type)

        lot_id = self.request.GET.get("stock_lot")
        if lot_id and lot_id.isdigit():
            qs = qs.filter(stock_lot_id=int(lot_id))

        loc_id = self.request.GET.get("location")
        if loc_id and loc_id.isdigit():
            qs = qs.filter(Q(from_location_id=int(loc_id)) | Q(to_location_id=int(loc_id)))

        date_from = parse_date(self.request.GET.get("date_from") or "")
        date_to = parse_date(self.request.GET.get("date_to") or "")
        if date_from:
            qs = qs.filter(occurred_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(occurred_at__date__lte=date_to)

        invoice_id = self.request.GET.get("sales_invoice")
        if invoice_id and invoice_id.isdigit():
            qs = qs.filter(sales_invoice_item__sales_invoice_id=int(invoice_id))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["movement_types"] = MovementType.choices
        context["lot_options"] = StockLot.objects.order_by("lot_code")
        context["location_options"] = StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES
        ).order_by("code")
        context["invoice_options"] = SalesInvoice.objects.order_by("-invoice_date")
        context["selected_type"] = self.request.GET.get("movement_type", "")
        context["selected_lot"] = self.request.GET.get("stock_lot", "")
        context["selected_location"] = self.request.GET.get("location", "")
        context["selected_invoice"] = self.request.GET.get("sales_invoice", "")
        context["date_from"] = self.request.GET.get("date_from", "")
        context["date_to"] = self.request.GET.get("date_to", "")
        return context


class StockMovementDetailView(ManagerRequiredMixin, DetailView):
    model = StockMovement
    template_name = "inventory/movement_detail.html"
    context_object_name = "movement"

    def get_queryset(self):
        return StockMovement.objects.select_related(
            "stock_lot__product",
            "from_location",
            "to_location",
            "sales_invoice_item__sales_invoice__customer",
            "sales_invoice_item__product",
            "reversal_of",
            "performed_by",
            "created_by",
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        has_reversal = StockMovement.objects.filter(reversal_of=self.object).exists()
        is_production_receipt = (
            self.object.movement_type == MovementType.RECEIPT
            and self.object.stock_lot.production_batch_id is not None
        )
        context["has_reversal"] = has_reversal
        context["is_production_receipt"] = is_production_receipt
        context["can_reverse"] = (
            self.object.movement_type != MovementType.REVERSAL
            and not is_production_receipt
            and not has_reversal
        )
        context["reversal_record"] = StockMovement.objects.filter(
            reversal_of=self.object
        ).first()
        return context


@manager_required
def stock_transfer_view(request):
    lot_param = request.GET.get("stock_lot")
    from_param = request.GET.get("from_location")
    preselected_lot = (
        StockLot.objects.select_related("product__fish_size__fish_species").filter(pk=int(lot_param)).first()
        if lot_param and lot_param.isdigit()
        else None
    )
    preselected_from = (
        StorageLocation.objects.filter(
            pk=int(from_param), location_type__in=BALANCE_LOCATION_TYPES
        ).first()
        if from_param and from_param.isdigit()
        else None
    )

    if request.method == "POST":
        initial = {}
        if preselected_lot is not None:
            initial["stock_lot"] = preselected_lot
        if preselected_from is not None:
            initial["from_location"] = preselected_from
        form = StockTransferForm(
            request.POST,
            initial=initial or None,
            locked_lot=preselected_lot,
            locked_from_location=preselected_from,
        )
        if form.is_valid():
            try:
                movement = post_transfer(
                    stock_lot=form.cleaned_data["stock_lot"],
                    from_location=form.cleaned_data["from_location"],
                    to_location=form.cleaned_data["to_location"],
                    quantity=form.cleaned_data["quantity"],
                    occurred_at=form.cleaned_data.get("occurred_at"),
                    notes=form.cleaned_data.get("notes"),
                    performed_by=request.user,
                )
            except InventoryValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم تنفيذ التحويل المخزوني وتحديث الأرصدة بنجاح.")
                return redirect("inventory:movement_detail", pk=movement.pk)
    else:
        initial = {}
        if preselected_lot is not None:
            initial["stock_lot"] = preselected_lot
            if preselected_from is None:
                first_bal = (
                    StockBalance.objects.filter(
                        stock_lot_id=preselected_lot.pk, quantity_on_hand__gt=0
                    )
                    .order_by("-quantity_on_hand")
                    .first()
                )
                if first_bal is not None:
                    initial["from_location"] = first_bal.storage_location_id
                    initial["quantity"] = first_bal.quantity_on_hand
        if preselected_from is not None:
            initial["from_location"] = preselected_from
            if preselected_lot is not None:
                exact_bal = StockBalance.objects.filter(
                    stock_lot_id=preselected_lot.pk,
                    storage_location_id=preselected_from.pk,
                    quantity_on_hand__gt=0,
                ).first()
                if exact_bal is not None:
                    initial["quantity"] = exact_bal.quantity_on_hand
        form = StockTransferForm(
            initial=initial,
            locked_lot=preselected_lot,
            locked_from_location=preselected_from,
        )
    location_capacities = []
    for loc in (
        StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES,
            is_active=True,
        )
        .annotate(used_kg=Coalesce(Sum("balances__quantity_on_hand"), Decimal("0.000")))
        .order_by("location_type", "code")
    ):
        cap = loc.capacity_kg
        used = loc.used_kg.quantize(Decimal("0.001"))
        remaining = (cap - used).quantize(Decimal("0.001")) if cap is not None else None
        pct = (
            min(int((used / cap) * 100), 100)
            if cap is not None and cap > Decimal("0.000")
            else None
        )
        location_capacities.append(
            {
                "location": loc,
                "used_kg": used,
                "capacity_kg": cap.quantize(Decimal("0.001")) if cap is not None else None,
                "remaining_kg": remaining,
                "percent": pct,
            }
        )
    return render(
        request,
        "inventory/transfer_form.html",
        {
            "form": form,
            "location_capacities": location_capacities,
        },
    )


@manager_required
def stock_adjustment_view(request):
    if request.method == "POST":
        form = StockAdjustmentForm(request.POST)
        if form.is_valid():
            direction = form.cleaned_data["direction"]
            location = form.cleaned_data["location"]
            try:
                movement = post_adjustment(
                    stock_lot=form.cleaned_data["stock_lot"],
                    from_location=location if direction == "OUT" else None,
                    to_location=location if direction == "IN" else None,
                    quantity=form.cleaned_data["quantity"],
                    occurred_at=form.cleaned_data.get("occurred_at"),
                    notes=form.cleaned_data.get("notes"),
                    performed_by=request.user,
                )
            except InventoryValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم تسجيل التسوية المخزونية وتحديث الرصيد بنجاح.")
                return redirect("inventory:movement_detail", pk=movement.pk)
    else:
        form = StockAdjustmentForm()
    return render(request, "inventory/adjustment_form.html", {"form": form})


@manager_required
def stock_reversal_view(request, pk):
    original = get_object_or_404(
        StockMovement.objects.select_related("stock_lot", "from_location", "to_location"),
        pk=pk,
    )
    if original.movement_type == MovementType.REVERSAL or StockMovement.objects.filter(
        reversal_of=original
    ).exists():
        messages.error(request, "هذه الحركة غير قابلة للعكس أو تم عكسها مسبقاً.")
        return redirect("inventory:movement_detail", pk=original.pk)
    if original.movement_type == MovementType.RECEIPT and original.stock_lot.production_batch_id is not None:
        messages.error(
            request,
            "لا يمكن عكس حركة الاستلام الأولية الناتجة عن دفعة إنتاج؛ استخدم التسوية المخزونية أو تغيير حالة اللوط.",
        )
        return redirect("inventory:movement_detail", pk=original.pk)

    if request.method == "POST":
        form = StockReversalForm(request.POST)
        if form.is_valid():
            try:
                reversal = post_reversal(
                    original_movement=original,
                    performed_by=request.user,
                    notes=form.cleaned_data.get("notes"),
                )
            except InventoryValidationError as exc:
                messages.error(request, exc.message)
                return redirect("inventory:movement_detail", pk=original.pk)
            else:
                messages.success(request, "تم عكس حركة المخزون وتحديث الأرصدة بنجاح.")
                return redirect("inventory:movement_detail", pk=reversal.pk)
    else:
        form = StockReversalForm()

    return render(
        request,
        "inventory/movement_confirm_reverse.html",
        {"movement": original, "form": form},
    )


@manager_required
def stock_sale_issue_view(request):
    if request.method == "POST":
        form = StockSaleIssueForm(request.POST)
        if form.is_valid():
            try:
                movement = post_sale_issue(
                    stock_lot=form.cleaned_data["stock_lot"],
                    from_location=form.cleaned_data["from_location"],
                    sales_invoice_item=form.cleaned_data["sales_invoice_item"],
                    quantity=form.cleaned_data["quantity"],
                    occurred_at=form.cleaned_data.get("occurred_at"),
                    notes=form.cleaned_data.get("notes"),
                    performed_by=request.user,
                )
            except InventoryValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم تنفيذ الصرف للبيع وتحديث أرصدة المخزون بنجاح.")
                return redirect("inventory:movement_detail", pk=movement.pk)
    else:
        form = StockSaleIssueForm()

    available_balances = list(
        StockBalance.objects.filter(
            quantity_on_hand__gt=Decimal("0.000"),
            stock_lot__status=StockLotStatus.AVAILABLE,
        )
        .select_related("stock_lot__product", "storage_location")
        .order_by("stock_lot__lot_code", "storage_location__code")
    )
    all_approved_items = list(
        SalesInvoiceItem.objects.filter(sales_invoice__status=InvoiceStatus.APPROVED)
        .select_related("sales_invoice__customer", "product")
        .order_by("-sales_invoice__invoice_date", "id")
    )
    approved_items = []
    for item in all_approved_items:
        issued = (
            StockMovement.objects.filter(
                sales_invoice_item=item, movement_type=MovementType.SALE_ISSUE
            ).aggregate(total=Sum("quantity"))["total"]
            or Decimal("0.000")
        )
        reversed_qty = (
            StockMovement.objects.filter(
                sales_invoice_item=item,
                movement_type=MovementType.REVERSAL,
                reversal_of__movement_type=MovementType.SALE_ISSUE,
            ).aggregate(total=Sum("quantity"))["total"]
            or Decimal("0.000")
        )
        item.net_dispatched = issued - reversed_qty
        item.remaining_to_dispatch = item.quantity - item.net_dispatched
        if item.remaining_to_dispatch > Decimal("0.000"):
            approved_items.append(item)

    return render(
        request,
        "inventory/sale_issue_form.html",
        {
            "form": form,
            "available_balances": available_balances,
            "approved_items": approved_items,
        },
    )


def _build_cold_storage_3d_payload() -> dict:
    from parties.models import Supplier
    from receiving.models import ReceivingBatch, ReceivingBatchStatus

    freezer_tree = get_freezer_3d_tree()
    factory_hud = {
        "receiving_active": ReceivingBatch.objects.filter(
            status=ReceivingBatchStatus.IN_PROGRESS
        ).count(),
        "receiving_completed": ReceivingBatch.objects.filter(
            status=ReceivingBatchStatus.COMPLETED
        ).count(),
        "production_active": ProductionBatch.objects.filter(
            status=ProductionBatchStatus.IN_PROGRESS
        ).count(),
        "lots_available": StockLot.objects.filter(
            status=StockLotStatus.AVAILABLE
        ).count(),
    }
    try:
        from sales.models import InvoiceStatus, SalesInvoice

        factory_hud["invoices_approved"] = SalesInvoice.objects.filter(
            status=InvoiceStatus.APPROVED
        ).count()
    except Exception:
        factory_hud["invoices_approved"] = 0

    in_prog_batches = list(
        ReceivingBatch.objects.filter(status=ReceivingBatchStatus.IN_PROGRESS)
        .select_related("supplier")
        .order_by("-received_at", "-id")[:3]
    )
    if len(in_prog_batches) < 2:
        extra = list(
            ReceivingBatch.objects.filter(status=ReceivingBatchStatus.COMPLETED)
            .select_related("supplier")
            .order_by("-received_at", "-id")[: (2 - len(in_prog_batches))]
        )
        truck_batches = in_prog_batches + extra
    else:
        truck_batches = in_prog_batches

    receiving_trucks = []
    for rb in truck_batches:
        plate = (
            (rb.vehicle_number or "").strip()
            or (rb.delivery_note_no or "").strip()
            or (rb.trip_reference or "").strip()
            or rb.batch_code
        )
        receiving_trucks.append(
            {
                "id": rb.pk,
                "batch_code": rb.batch_code,
                "supplier_name": rb.supplier.name,
                "supplier_code": rb.supplier.code,
                "vehicle_number": rb.vehicle_number or "",
                "plate_display": plate,
                "status": rb.status,
                "status_label": rb.get_status_display(),
                "received_at": timezone.localtime(rb.received_at).strftime("%Y-%m-%d %H:%M"),
                "inspections_count": rb.quality_inspections.count(),
                "detail_url": reverse("receiving:batch_detail", kwargs={"pk": rb.pk}),
                "inspect_url": reverse("receiving:batch_inspection_create", kwargs={"batch_pk": rb.pk}),
            }
        )

    recent_transfers = []
    for mv in (
        StockMovement.objects.filter(movement_type=MovementType.TRANSFER)
        .select_related("stock_lot__product__fish_size__fish_species", "from_location", "to_location")
        .order_by("-occurred_at", "-id")[:6]
    ):
        recent_transfers.append(
            {
                "id": mv.pk,
                "lot_code": mv.stock_lot.lot_code,
                "species_name": mv.stock_lot.product.fish_size.fish_species.name_ar,
                "quantity_kg": str(mv.quantity),
                "from_id": mv.from_location_id,
                "from_code": mv.from_location.code if mv.from_location else "—",
                "to_id": mv.to_location_id,
                "to_code": mv.to_location.code if mv.to_location else "—",
                "occurred_at": timezone.localtime(mv.occurred_at).strftime("%Y-%m-%d %H:%M"),
            }
        )

    active_suppliers = [
        {"id": sup.pk, "name": sup.name, "code": sup.code}
        for sup in Supplier.objects.filter(is_active=True).order_by("name")
    ]
    transfer_locations = [
        {
            "id": loc.pk,
            "code": loc.code,
            "name": loc.name,
            "type_label": loc.get_location_type_display(),
            "path_label": get_location_path_label(loc),
        }
        for loc in StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES,
            is_active=True,
        )
        .select_related("parent")
        .order_by("code")
    ]

    return {
        "freezer_tree": freezer_tree,
        "factory_hud": factory_hud,
        "receiving_trucks": receiving_trucks,
        "recent_transfers": recent_transfers,
        "active_suppliers": active_suppliers,
        "transfer_locations": transfer_locations,
    }


class ColdStorage3DView(ManagerRequiredMixin, TemplateView):
    """Standalone immersive first-person 3D factory & FREEZER hierarchy explorer."""

    template_name = "inventory/cold_storage_3d.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        payload = _build_cold_storage_3d_payload()
        context.update(payload)
        context["default_received_at"] = timezone.localtime().strftime("%Y-%m-%dT%H:%M")
        return context


@manager_required
def cold_storage_3d_state_api(request):
    return JsonResponse({"ok": True, **_build_cold_storage_3d_payload()})


@manager_required
@require_POST
def cold_storage_3d_receive_api(request):
    from receiving.forms import ReceivingBatchForm
    from receiving.services import ReceivingValidationError, create_receiving_batch

    form = ReceivingBatchForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": form.errors}, status=400)
    try:
        batch = create_receiving_batch(**form.cleaned_data, created_by=request.user)
    except ReceivingValidationError as exc:
        field_key = exc.field or "__all__"
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload()
    return JsonResponse(
        {
            "ok": True,
            "message": f"وصلت شاحنة المورّد '{batch.supplier.name}' لدفعة {batch.batch_code}.",
            "batch": {
                "id": batch.pk,
                "batch_code": batch.batch_code,
                "supplier_name": batch.supplier.name,
                "plate_display": batch.vehicle_number or batch.delivery_note_no or batch.trip_reference or batch.batch_code,
            },
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_transfer_api(request):
    form = StockTransferForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": form.errors}, status=400)
    try:
        movement = post_transfer(
            stock_lot=form.cleaned_data["stock_lot"],
            from_location=form.cleaned_data["from_location"],
            to_location=form.cleaned_data["to_location"],
            quantity=form.cleaned_data["quantity"],
            occurred_at=form.cleaned_data.get("occurred_at"),
            notes=form.cleaned_data.get("notes"),
            performed_by=request.user,
        )
    except InventoryValidationError as exc:
        field_key = exc.field or "__all__"
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload()
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم نقل {movement.quantity} كجم من {movement.from_location.code} إلى {movement.to_location.code}.",
            "movement": {
                "id": movement.pk,
                "lot_code": movement.stock_lot.lot_code,
                "species_name": movement.stock_lot.product.fish_size.fish_species.name_ar,
                "quantity_kg": str(movement.quantity),
                "from_id": movement.from_location_id,
                "from_code": movement.from_location.code,
                "to_id": movement.to_location_id,
                "to_code": movement.to_location.code,
            },
            "state": state,
        }
    )

