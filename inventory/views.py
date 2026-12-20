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
from django.utils.dateparse import parse_date, parse_datetime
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
    InventoryValidationError,
    add_batch_input,
    can_user_edit_freezing_schedule,
    cancel_production_batch,
    complete_production_batch,
    create_production_batch,
    get_freezer_3d_tree,
    get_location_path_label,
    get_location_root_refrigerator,
    get_refrigerator_visual_states,
    issue_partial_production_lots,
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
                    f"تم إتمام دفعة الإنتاج وتوليد {len(created_lots)} بالتة مخزون وترحيل الأرصدة بنجاح.",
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
                f"تم تغيير حالة البالتة '{updated.lot_code}' إلى '{updated.get_status_display()}' بنجاح.",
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
            "stock_lot__production_batch",
            "from_location",
            "to_location",
            "sales_invoice_item__sales_invoice__customer",
            "reversal_of",
            "performed_by",
        ).prefetch_related(
            "stock_lot__production_batch__inputs__quality_inspection_item__quality_inspection__receiving_batch__supplier"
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
        for mv in context.get("movements", []):
            sup_names = []
            pb = getattr(mv.stock_lot, "production_batch", None)
            if pb is not None:
                for inp in pb.inputs.all():
                    qii = getattr(inp, "quality_inspection_item", None)
                    rb = getattr(getattr(qii, "quality_inspection", None), "receiving_batch", None)
                    if rb and rb.supplier_id and rb.supplier.name not in sup_names:
                        sup_names.append(rb.supplier.name)
            mv.source_supplier_label = "، ".join(sup_names) if sup_names else (pb.batch_code if pb else "")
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
            "لا يمكن عكس حركة الاستلام الأولية الناتجة عن دفعة إنتاج؛ استخدم التسوية المخزونية أو تغيير حالة البالتة.",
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


FIELD_LABELS_AR = {
    "__all__": "__all__",
    "supplier": "المورد",
    "batch_code": "كود الدفعة",
    "received_at": "تاريخ ووقت الاستلام",
    "vehicle_number": "رقم المركبة",
    "delivery_note_no": "رقم سند التسليم",
    "trip_reference": "مرجع الرحلة",
    "notes": "ملاحظات",
    "receiving_batch": "دفعة الاستلام",
    "inspected_by": "القائم بالفحص",
    "inspection_date": "تاريخ الفحص",
    "quality_inspection": "فحص الجودة",
    "fish_species": "نوع السمك",
    "received_quantity": "الكمية المستلمة",
    "accepted_quantity": "الكمية المقبولة",
    "rejected_quantity": "الكمية المرفوضة",
    "waste_quantity": "كمية الهالك",
    "freezing_location": "الفريزر",
    "started_at": "وقت البدء",
    "ended_at": "وقت الانتهاء",
    "expected_freezing_ended_at": "انتهاء التجميد المتوقع",
    "quality_inspection_item": "بند فحص الجودة",
    "quantity_used": "الكمية المستخدمة",
    "lot_code": "كود البالتة",
    "product": "المنتج",
    "storage_location": "مكان التخزين",
    "box_count": "عدد الصناديق",
    "total_quantity": "الوزن الإجمالي",
    "freezing_started_at": "بداية التجميد",
    "freezing_ended_at": "انتهاء التجميد الفعلي",
    "produced_at": "تاريخ الإنتاج",
    "expiry_date": "تاريخ الصلاحية",
    "status": "الحالة",
    "stock_lot": "البالتة",
    "from_location": "موقع المصدر",
    "to_location": "موقع الوجهة",
    "quantity": "الكمية",
    "occurred_at": "وقت الحدوث",
    "reason": "السبب",
    "invoice_number": "رقم الفاتورة",
    "customer": "العميل",
    "sale_type": "نوع البيع",
    "currency": "العملة",
    "exchange_rate": "سعر الصرف",
    "invoice_date": "تاريخ الفاتورة",
    "payment_type": "نوع السداد",
    "paid_amount": "المبلغ المسدد",
    "delivery_terms": "شروط التسليم",
    "unit_price": "سعر الوحدة",
    "discount": "الخصم",
    "expense_type": "نوع المصروف",
    "amount": "المبلغ",
    "description": "الوصف",
    "title": "العنوان",
    "report_scope": "نطاق التقرير",
    "report_category": "فئة التقرير",
    "next_run_at": "موعد الإرسال",
    "target_users": "المستلمون",
}


def _arabic_field_label(field_key: str | None, form=None) -> str:
    if not field_key or field_key == "__all__":
        return "__all__"
    if form is not None and field_key in getattr(form, "fields", {}):
        lbl = getattr(form.fields[field_key], "label", None)
        if lbl:
            return str(lbl)
    return FIELD_LABELS_AR.get(field_key, "تنبيه")


def _json_form_errors(form) -> dict:
    errors: dict[str, list[str]] = {}
    for k, msgs in form.errors.items():
        label = _arabic_field_label(k, form=form)
        errors.setdefault(label, []).extend(str(m) for m in msgs)
    return errors


def _json_formset_errors(formset) -> dict:
    errors: dict[str, list[str]] = {}
    non_form = [str(e) for e in formset.non_form_errors()]
    if non_form:
        errors["__all__"] = non_form
    for idx, f in enumerate(formset.forms):
        if f.errors:
            for k, msgs in f.errors.items():
                if k == "__all__":
                    key = f"سطر البالتة #{idx + 1}"
                else:
                    key = f"سطر البالتة #{idx + 1} — {_arabic_field_label(k, form=f)}"
                errors[key] = [str(m) for m in msgs]
    return errors


def _serialize_reports_payload(user=None):
    from core.models import ReportNotification, ScheduledReport
    from core.reports_service import (
        evaluate_due_scheduled_reports,
        filter_notifications_for_user,
        filter_scheduled_reports_for_user,
        is_notification_read_for_user,
    )

    newly_triggered = evaluate_due_scheduled_reports()
    reports_qs = filter_scheduled_reports_for_user(
        ScheduledReport.objects.prefetch_related("target_users").select_related("created_by").order_by("-is_active", "next_run_at", "-id"),
        user,
    )
    scheduled_reports = []
    for r in reports_qs:
        targets = [
            {
                "id": tu.pk,
                "username": tu.username,
                "full_name": (getattr(tu, "full_name", "") or tu.username),
            }
            for tu in r.target_users.all()
        ]
        target_summary = "، ".join(t["full_name"] for t in targets) if targets else "جميع المستخدمين"
        scheduled_reports.append(
            {
                "id": r.pk,
                "title": r.title,
                "report_scope": r.report_scope,
                "report_scope_label": r.get_report_scope_display(),
                "report_category": r.report_category,
                "report_category_label": r.get_report_category_display(),
                "next_run_at": timezone.localtime(r.next_run_at).strftime("%Y-%m-%d %H:%M"),
                "next_run_at_iso": timezone.localtime(r.next_run_at).strftime("%Y-%m-%dT%H:%M"),
                "last_run_at": timezone.localtime(r.last_run_at).strftime("%Y-%m-%d %H:%M") if r.last_run_at else "",
                "is_active": r.is_active,
                "notes": r.notes or "",
                "target_users": targets,
                "target_summary": target_summary,
                "created_by_name": (getattr(r.created_by, "full_name", "") or getattr(r.created_by, "username", "")) if r.created_by_id else "",
            }
        )

    notif_qs = filter_notifications_for_user(
        ReportNotification.objects.prefetch_related("target_users", "read_by").order_by("-triggered_at", "-id"),
        user,
    )
    all_visible_notifs = list(notif_qs[:40])
    notifications = []
    for n in all_visible_notifs:
        targets = [
            {
                "id": tu.pk,
                "username": tu.username,
                "full_name": (getattr(tu, "full_name", "") or tu.username),
            }
            for tu in n.target_users.all()
        ]
        target_summary = "، ".join(t["full_name"] for t in targets) if targets else "جميع المستخدمين"
        is_read_u = is_notification_read_for_user(n, user)
        notifications.append(
            {
                "id": n.pk,
                "scheduled_report_id": n.scheduled_report_id,
                "title": n.title,
                "summary_text": n.summary_text,
                "payload_json": n.payload_json or {},
                "is_read": is_read_u,
                "target_users": targets,
                "target_summary": target_summary,
                "detail_url": reverse("core:report_notification_detail", kwargs={"pk": n.pk}),
                "triggered_at": timezone.localtime(n.triggered_at).strftime("%Y-%m-%d %H:%M"),
            }
        )

    unread_count = sum(1 for n in notif_qs[:100] if not is_notification_read_for_user(n, user))

    uid = user.pk if (user is not None and getattr(user, "is_authenticated", False)) else None
    newly_list = []
    for n in newly_triggered:
        t_ids = list(n.target_users.values_list("pk", flat=True))
        if t_ids and (uid is None or uid not in t_ids):
            continue
        newly_list.append(
            {
                "id": n.pk,
                "title": n.title,
                "summary_text": n.summary_text,
                "triggered_at": timezone.localtime(n.triggered_at).strftime("%Y-%m-%d %H:%M"),
            }
        )
    return scheduled_reports, notifications, unread_count, newly_list


def _build_cold_storage_3d_payload(user=None) -> dict:
    from accounts.models import AppUser
    from catalog.models import Currency
    from core.reports_service import compute_period_analytics
    from parties.models import Customer, Supplier
    from receiving.models import (
        QualityInspection,
        QualityInspectionItem,
        ReceivingBatch,
        ReceivingBatchStatus,
    )
    from receiving.services import get_receiving_batch_completion_blockers
    from sales.models import (
        DeliveryTerm,
        ExpenseType,
        InvoiceStatus,
        PaymentType,
        SalesInvoice,
    )
    from sales.services import (
        build_customer_accounts_snapshot,
        get_invoice_item_dispatch_stats,
        get_invoice_net_dispatched,
        get_product_realtime_availability,
        resolve_exchange_rate,
        resolve_exchange_rate_info,
    )

    freezer_tree = get_freezer_3d_tree()
    node_metrics_by_id: dict[int, dict] = {}

    def _index_tree_metrics(nodes):
        for nd in nodes or []:
            node_metrics_by_id[nd["id"]] = nd
            _index_tree_metrics(nd.get("children"))

    _index_tree_metrics(freezer_tree.get("freezers"))
    total_reserved_kg = Decimal("0.000")
    for f_node in freezer_tree.get("freezers", []):
        total_reserved_kg += Decimal(f_node.get("total_reserved_kg") or "0.000")

    in_prog_batches = list(
        ReceivingBatch.objects.filter(status=ReceivingBatchStatus.IN_PROGRESS)
        .select_related("supplier")
        .prefetch_related(
            "quality_inspections__inspected_by",
            "quality_inspections__items__fish_species",
        )
        .order_by("-received_at", "-id")
    )
    recent_completed_batches = list(
        ReceivingBatch.objects.filter(status=ReceivingBatchStatus.COMPLETED)
        .select_related("supplier")
        .prefetch_related(
            "quality_inspections__inspected_by",
            "quality_inspections__items__fish_species",
        )
        .order_by("-completed_at", "-id")[:5]
    )

    def _serialize_receiving_batch(rb: ReceivingBatch) -> dict:
        insps_payload = []
        total_accepted = Decimal("0.000")
        total_received = Decimal("0.000")
        for qi in sorted(rb.quality_inspections.all(), key=lambda x: x.pk):
            items_payload = []
            for item in sorted(qi.items.all(), key=lambda x: x.pk):
                total_received += item.received_quantity
                total_accepted += item.accepted_quantity
                items_payload.append(
                    {
                        "id": item.pk,
                        "fish_species_id": item.fish_species_id,
                        "fish_species_name": item.fish_species.name_ar,
                        "received_kg": str(item.received_quantity),
                        "accepted_kg": str(item.accepted_quantity),
                        "rejected_kg": str(item.rejected_quantity),
                        "waste_kg": str(item.waste_quantity),
                        "rejection_reason": item.rejection_reason or "",
                    }
                )
            insp_user = (
                (qi.inspected_by.full_name or qi.inspected_by.username)
                if qi.inspected_by_id
                else "—"
            )
            insps_payload.append(
                {
                    "id": qi.pk,
                    "code": f"فحص-{qi.pk}",
                    "inspection_date": timezone.localtime(qi.inspection_date).strftime("%Y-%m-%d %H:%M"),
                    "inspected_by_name": insp_user,
                    "arrival_temperature": str(qi.arrival_temperature) if qi.arrival_temperature is not None else "",
                    "notes": qi.notes or "",
                    "items": items_payload,
                }
            )
        blockers = (
            get_receiving_batch_completion_blockers(rb)
            if rb.status == ReceivingBatchStatus.IN_PROGRESS
            else []
        )
        has_inv = hasattr(rb, "receiving_invoice") and rb.receiving_invoice is not None
        return {
            "id": rb.pk,
            "batch_code": rb.batch_code,
            "supplier_id": rb.supplier_id,
            "supplier_name": rb.supplier.name,
            "supplier_code": rb.supplier.code,
            "source_type_label": rb.supplier.get_source_type_display(),
            "is_company_owned": rb.supplier.source_type == "FISHING_TRIP",
            "vehicle_number": rb.vehicle_number or "",
            "plate_display": (rb.vehicle_number or "").strip() or rb.batch_code,
            "box_count": int(rb.box_count or 0),
            "box_weight_kg": str((rb.box_weight_kg or Decimal("55.000")).quantize(Decimal("0.001"))),
            "received_weight_kg": str((rb.received_weight_kg or Decimal("0.000")).quantize(Decimal("0.001"))),
            "has_invoice": has_inv,
            "invoice_id": rb.receiving_invoice.pk if has_inv else None,
            "invoice_number": rb.receiving_invoice.invoice_number if has_inv else "",
            "status": rb.status,
            "status_label": rb.get_status_display(),
            "received_at": timezone.localtime(rb.received_at).strftime("%Y-%m-%d %H:%M"),
            "total_received_kg": str(total_received.quantize(Decimal("0.001"))),
            "total_accepted_kg": str(total_accepted.quantize(Decimal("0.001"))),
            "inspections": insps_payload,
            "inspections_count": len(insps_payload),
            "can_complete": rb.status == ReceivingBatchStatus.IN_PROGRESS and not blockers,
            "blockers": blockers,
        }

    receiving_batches = [_serialize_receiving_batch(rb) for rb in (in_prog_batches + recent_completed_batches)]

    truck_batches = in_prog_batches[:3]
    if len(truck_batches) < 2:
        truck_batches = truck_batches + recent_completed_batches[: (2 - len(truck_batches))]

    receiving_trucks = [
        {
            "id": rb.pk,
            "batch_code": rb.batch_code,
            "supplier_id": rb.supplier_id,
            "supplier_name": rb.supplier.name,
            "supplier_code": rb.supplier.code,
            "vehicle_number": rb.vehicle_number or "",
            "plate_display": (
                (rb.vehicle_number or "").strip()
                or (rb.delivery_note_no or "").strip()
                or (rb.trip_reference or "").strip()
                or rb.batch_code
            ),
            "status": rb.status,
            "status_label": rb.get_status_display(),
            "received_at": timezone.localtime(rb.received_at).strftime("%Y-%m-%d %H:%M"),
            "inspections_count": len(rb.quality_inspections.all()),
            "detail_url": reverse("receiving:batch_detail", kwargs={"pk": rb.pk}),
            "inspect_url": reverse("receiving:batch_inspection_create", kwargs={"batch_pk": rb.pk}),
        }
        for rb in truck_batches
    ]

    all_suppliers_qs = list(Supplier.objects.filter(is_active=True).order_by("source_type", "name"))
    latest_batch_by_sup: dict[int, ReceivingBatch] = {}
    for rb in (
        ReceivingBatch.objects.select_related("supplier")
        .order_by("-received_at", "-id")
    ):
        if rb.supplier_id not in latest_batch_by_sup:
            latest_batch_by_sup[rb.supplier_id] = rb
    in_prog_count_by_sup: dict[int, int] = {}
    for rb in in_prog_batches:
        in_prog_count_by_sup[rb.supplier_id] = in_prog_count_by_sup.get(rb.supplier_id, 0) + 1

    active_suppliers = [
        {
            "id": sup.pk,
            "name": sup.name,
            "code": sup.code,
            "source_type": sup.source_type,
            "source_type_label": sup.get_source_type_display(),
            "is_company_owned": sup.source_type == "FISHING_TRIP",
            "active_batches_count": in_prog_count_by_sup.get(sup.pk, 0),
            "latest_batch_code": latest_batch_by_sup[sup.pk].batch_code if sup.pk in latest_batch_by_sup else "",
            "latest_vehicle_number": (
                (latest_batch_by_sup[sup.pk].vehicle_number or "")
                if sup.pk in latest_batch_by_sup
                else ""
            ),
        }
        for sup in all_suppliers_qs
    ]

    consumed_map: dict[int, Decimal] = {}
    for row in (
        ProductionBatchInput.objects.exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
        .values("quality_inspection_item_id")
        .annotate(total=Sum("quantity_used"))
    ):
        consumed_map[row["quality_inspection_item_id"]] = (row["total"] or Decimal("0.000")).quantize(
            Decimal("0.001")
        )

    eligible_production_inputs = []
    for qii in (
        QualityInspectionItem.objects.filter(
            quality_inspection__receiving_batch__status=ReceivingBatchStatus.COMPLETED,
            accepted_quantity__gt=Decimal("0.000"),
        )
        .select_related(
            "fish_species",
            "quality_inspection",
            "quality_inspection__receiving_batch",
            "quality_inspection__receiving_batch__supplier",
        )
        .order_by("-quality_inspection_id", "fish_species__name_ar")
    ):
        consumed = consumed_map.get(qii.pk, Decimal("0.000"))
        remaining = (qii.accepted_quantity - consumed).quantize(Decimal("0.001"))
        if remaining <= Decimal("0.000"):
            continue
        rb = qii.quality_inspection.receiving_batch
        eligible_production_inputs.append(
            {
                "id": qii.pk,
                "inspection_id": qii.quality_inspection_id,
                "receiving_batch_id": rb.pk,
                "receiving_batch_code": rb.batch_code,
                "supplier_name": rb.supplier.name,
                "species_id": qii.fish_species_id,
                "species_name": qii.fish_species.name_ar,
                "accepted_kg": str(qii.accepted_quantity),
                "consumed_kg": str(consumed),
                "remaining_kg": str(remaining),
                "label": f"{rb.batch_code} | {qii.fish_species.name_ar} | متاح: {remaining} كجم",
            }
        )

    prod_in_prog = list(
        ProductionBatch.objects.filter(status=ProductionBatchStatus.IN_PROGRESS)
        .select_related("freezing_location")
        .prefetch_related(
            "inputs__quality_inspection_item__fish_species",
            "inputs__quality_inspection_item__quality_inspection__receiving_batch",
            "stock_lots__product__fish_size__fish_species",
            "stock_lots__product__fish_size__size",
            "stock_lots__product__fish_grade",
        )
        .order_by("-started_at", "-id")
    )
    prod_completed = list(
        ProductionBatch.objects.filter(status=ProductionBatchStatus.COMPLETED)
        .select_related("freezing_location")
        .prefetch_related(
            "inputs__quality_inspection_item__fish_species",
            "inputs__quality_inspection_item__quality_inspection__receiving_batch",
            "stock_lots__product__fish_size__fish_species",
            "stock_lots__product__fish_size__size",
            "stock_lots__product__fish_grade",
        )
        .order_by("-ended_at", "-id")[:4]
    )

    production_batches = []
    for pb in prod_in_prog + prod_completed:
        inputs_payload = []
        total_in = Decimal("0.000")
        input_by_sp: dict[int, Decimal] = {}
        sp_names_map: dict[int, str] = {}
        sp_ids = set()
        sp_names = []
        for pinp in pb.inputs.all():
            qii = pinp.quality_inspection_item
            total_in += pinp.quantity_used
            sp = qii.fish_species
            input_by_sp[sp.pk] = (input_by_sp.get(sp.pk, Decimal("0.000")) + pinp.quantity_used).quantize(Decimal("0.001"))
            sp_names_map[sp.pk] = sp.name_ar
            if qii.fish_species_id not in sp_ids:
                sp_ids.add(qii.fish_species_id)
                sp_names.append(sp.name_ar)
            inputs_payload.append(
                {
                    "id": pinp.pk,
                    "qii_id": qii.pk,
                    "receiving_batch_code": qii.quality_inspection.receiving_batch.batch_code,
                    "species_id": qii.fish_species_id,
                    "species_name": sp.name_ar,
                    "quantity_used": str(pinp.quantity_used),
                }
            )
        issued_lots_payload = []
        issued_by_sp: dict[int, Decimal] = {}
        issued_total = Decimal("0.000")
        for lot in sorted(pb.stock_lots.all(), key=lambda x: x.pk):
            lsp_id = lot.product.fish_size.fish_species_id
            issued_by_sp[lsp_id] = (issued_by_sp.get(lsp_id, Decimal("0.000")) + lot.quantity_produced).quantize(Decimal("0.001"))
            issued_total = (issued_total + lot.quantity_produced).quantize(Decimal("0.001"))
            issued_lots_payload.append(
                {
                    "id": lot.pk,
                    "lot_code": lot.lot_code,
                    "product_id": lot.product_id,
                    "product_name": (
                        f"{lot.product.fish_size.fish_species.name_ar} "
                        f"({lot.product.fish_size.size.name_ar} / {lot.product.fish_grade.name_ar})"
                    ),
                    "species_id": lsp_id,
                    "species_name": lot.product.fish_size.fish_species.name_ar,
                    "quantity_produced": str(lot.quantity_produced),
                    "box_count": lot.box_count,
                }
            )
        species_breakdown = []
        for sp_pk in sorted(sp_ids):
            sp_in_qty = input_by_sp.get(sp_pk, Decimal("0.000"))
            sp_out_qty = issued_by_sp.get(sp_pk, Decimal("0.000"))
            sp_rem_qty = max(sp_in_qty - sp_out_qty, Decimal("0.000")).quantize(Decimal("0.001"))
            species_breakdown.append(
                {
                    "species_id": sp_pk,
                    "species_name": sp_names_map.get(sp_pk, ""),
                    "input_kg": str(sp_in_qty),
                    "issued_kg": str(sp_out_qty),
                    "remaining_kg": str(sp_rem_qty),
                }
            )
        remaining_total = max(total_in - issued_total - pb.waste_quantity, Decimal("0.000")).quantize(Decimal("0.001"))
        start_local = timezone.localtime(pb.started_at)
        exp_local = (
            timezone.localtime(pb.expected_freezing_ended_at)
            if pb.expected_freezing_ended_at
            else start_local + timedelta(hours=DEFAULT_FREEZING_HOURS)
        )
        production_batches.append(
            {
                "id": pb.pk,
                "batch_code": pb.batch_code,
                "status": pb.status,
                "status_label": pb.get_status_display(),
                "freezing_location_id": pb.freezing_location_id,
                "freezing_location_code": pb.freezing_location.code,
                "freezing_location_name": pb.freezing_location.name,
                "started_at": start_local.strftime("%Y-%m-%d %H:%M"),
                "started_at_iso": start_local.strftime("%Y-%m-%dT%H:%M"),
                "expected_freezing_ended_at": exp_local.strftime("%Y-%m-%d %H:%M"),
                "expected_freezing_ended_at_iso": exp_local.strftime("%Y-%m-%dT%H:%M"),
                "waste_quantity": str(pb.waste_quantity),
                "total_input_kg": str(total_in.quantize(Decimal("0.001"))),
                "issued_total_kg": str(issued_total),
                "remaining_total_kg": str(remaining_total),
                "issued_lots": issued_lots_payload,
                "species_breakdown": species_breakdown,
                "species_ids": sorted(sp_ids),
                "species_names": sp_names,
                "inputs": inputs_payload,
            }
        )

    active_species = [
        {"id": sp.pk, "name": sp.name_ar, "code": sp.code}
        for sp in FishSpecies.objects.filter(is_active=True).order_by("name_ar")
    ]
    active_users = [
        {"id": u.pk, "label": u.full_name or u.username}
        for u in AppUser.objects.filter(is_active=True).order_by("username")
    ]
    freezer_locations = [
        {
            "id": loc.pk,
            "code": loc.code,
            "name": loc.name,
            "used_kg": node_metrics_by_id.get(loc.pk, {}).get("total_used_kg", "0.000"),
            "capacity_kg": node_metrics_by_id.get(loc.pk, {}).get("capacity_kg"),
            "remaining_kg": node_metrics_by_id.get(loc.pk, {}).get("remaining_kg"),
            "percent": node_metrics_by_id.get(loc.pk, {}).get("percent"),
            "state": node_metrics_by_id.get(loc.pk, {}).get("state", "normal"),
            "state_label": node_metrics_by_id.get(loc.pk, {}).get("state_label", "طبيعي"),
        }
        for loc in StorageLocation.objects.filter(
            location_type=StorageLocation.LocationType.FREEZER,
            is_active=True,
        ).order_by("code")
    ]
    active_products = [
        {
            "id": p.pk,
            "code": p.code,
            "species_id": p.fish_size.fish_species_id,
            "species_name": p.fish_size.fish_species.name_ar,
            "size_name": p.fish_size.size.name_ar,
            "grade_name": p.fish_grade.name_ar,
            "net_weight_per_box": str(p.net_weight_per_box),
            "selling_price": str(p.selling_price),
            "purchase_price": str(p.purchase_price),
            "min_box_weight": str(p.min_box_weight) if p.min_box_weight is not None else None,
            "max_box_weight": str(p.max_box_weight) if p.max_box_weight is not None else None,
            "label": (
                f"{p.code} - {p.fish_size.fish_species.name_ar} "
                f"({p.fish_size.size.name_ar} / {p.fish_grade.name_ar}) [{p.net_weight_per_box} كجم/صندوق]"
            ),
        }
        for p in Product.objects.filter(is_active=True)
        .select_related("fish_size__fish_species", "fish_size__size", "fish_grade")
        .order_by("code")
    ]

    product_availability = {}
    products_with_stock_ids = set(
        StockBalance.objects.filter(
            quantity_on_hand__gt=Decimal("0.000"),
            stock_lot__status=StockLotStatus.AVAILABLE,
        ).values_list("stock_lot__product_id", flat=True)
    )
    for p_obj in Product.objects.filter(pk__in=products_with_stock_ids).select_related(
        "fish_size__fish_species", "fish_size__size", "fish_grade"
    ):
        avail = get_product_realtime_availability(p_obj)
        product_availability[str(p_obj.pk)] = {
            "total_physical": str(avail["total_physical"]),
            "total_reserved": str(avail["total_reserved"]),
            "net_available": str(avail["net_available"]),
            "rows": [
                {
                    "stock_lot_id": r["stock_lot_id"],
                    "lot_code": r["lot_code"],
                    "batch_code": r["batch_code"],
                    "expiry_date": r["expiry_date"],
                    "product_id": p_obj.pk,
                    "product_code": p_obj.code,
                    "product_name": (
                        f"{p_obj.fish_size.fish_species.name_ar} "
                        f"({p_obj.fish_size.size.name_ar} / {p_obj.fish_grade.name_ar})"
                    ),
                    "product_label": (
                        f"{p_obj.code} - {p_obj.fish_size.fish_species.name_ar} "
                        f"({p_obj.fish_size.size.name_ar} / {p_obj.fish_grade.name_ar})"
                    ),
                    "storage_location_id": r["storage_location_id"],
                    "location_code": r["location_code"],
                    "location_name": r["location_name"],
                    "fridge_id": r["fridge_id"],
                    "fridge_code": r["fridge_code"],
                    "fridge_name": r["fridge_name"],
                    "physical_qty": str(r["physical_qty"]),
                    "reserved_qty": str(r["reserved_qty"]),
                    "net_qty": str(r["net_qty"]),
                }
                for r in avail["rows"]
            ],
        }

    active_customers = [
        {
            "id": cust.pk,
            "code": cust.code,
            "name": cust.name,
            "customer_type": cust.customer_type,
            "customer_type_label": cust.get_customer_type_display(),
            "default_currency_id": cust.default_currency_id,
            "country": cust.country or "",
            "phone": cust.phone or "",
        }
        for cust in Customer.objects.filter(is_active=True, customer_segment="GENERAL").order_by("name")
    ]
    currencies = []
    for cur in Currency.objects.order_by("-is_base_currency", "code"):
        info = resolve_exchange_rate_info(cur)
        rate = info["rate"]
        currencies.append(
            {
                "id": cur.pk,
                "code": cur.code,
                "name_ar": cur.name,
                "is_base_currency": cur.is_base_currency,
                "decimal_places": cur.decimal_places,
                "default_rate": str(rate.normalize()) if rate is not None else "",
                "rate_updated_date": info["updated_date"],
                "rate_updated_at": info["updated_datetime"],
                "rate_is_today": info["is_today"],
                "base_currency_code": info["base_currency_code"],
                "base_currency_name": info["base_currency_name"],
            }
        )
    delivery_terms = [
        {"id": dt.pk, "code": dt.code, "name_ar": dt.name_ar}
        for dt in DeliveryTerm.objects.filter(is_active=True).order_by("sort_order", "name_ar")
    ]
    expense_types = [
        {
            "id": et.pk,
            "code": et.code,
            "name_ar": et.name_ar,
            "default_unit_price": str(et.default_unit_price.normalize()),
        }
        for et in ExpenseType.objects.filter(is_active=True).order_by("name_ar")
    ]

    sales_invoices = []
    pending_dispatch_items = 0
    for inv in (
        SalesInvoice.objects.filter(status__in=[InvoiceStatus.DRAFT, InvoiceStatus.APPROVED])
        .select_related("customer", "currency")
        .prefetch_related(
            "delivery_terms",
            "items__product__fish_size__fish_species",
            "items__product__fish_size__size",
            "items__product__fish_grade",
            "items__stock_lot__production_batch",
            "items__storage_location",
            "additional_expenses__expense_type",
        )
        .order_by("-invoice_date", "-id")[:50]
    ):
        items_data = []
        for it in inv.items.all():
            dstats = get_invoice_item_dispatch_stats(it)
            if inv.status == InvoiceStatus.APPROVED and dstats["remaining"] > Decimal("0.000"):
                pending_dispatch_items += 1
            items_data.append(
                {
                    "id": it.pk,
                    "product_id": it.product_id,
                    "product_code": it.product.code,
                    "product_name": (
                        f"{it.product.fish_size.fish_species.name_ar} "
                        f"({it.product.fish_size.size.name_ar} / {it.product.fish_grade.name_ar})"
                    ),
                    "net_weight_per_box": str(it.product.net_weight_per_box),
                    "stock_lot_id": it.stock_lot_id,
                    "stock_lot_code": it.stock_lot.lot_code if it.stock_lot_id else "",
                    "production_batch_code": (
                        it.stock_lot.production_batch.batch_code
                        if (it.stock_lot_id and it.stock_lot.production_batch_id)
                        else ""
                    ),
                    "expiry_date": (
                        it.stock_lot.expiry_date.strftime("%Y-%m-%d")
                        if (it.stock_lot_id and it.stock_lot.expiry_date)
                        else ""
                    ),
                    "storage_location_id": it.storage_location_id,
                    "storage_location_code": it.storage_location.code if it.storage_location_id else "",
                    "storage_location_name": it.storage_location.name if it.storage_location_id else "",
                    "quantity_kg": str(it.quantity),
                    "unit_price": str(it.unit_price),
                    "discount_amount": str(it.discount_amount),
                    "line_total": str(it.line_total),
                    "dispatched_kg": str(dstats["net_dispatched"]),
                    "remaining_kg": str(dstats["remaining"]),
                }
            )
        expenses_data = [
            {
                "id": ex.pk,
                "expense_type_name": ex.expense_type.name_ar,
                "quantity": str(ex.quantity),
                "unit_price": str(ex.unit_price),
                "line_total": str(ex.line_total),
            }
            for ex in inv.additional_expenses.all()
        ]
        net_dispatched = get_invoice_net_dispatched(inv)
        sales_invoices.append(
            {
                "id": inv.pk,
                "invoice_number": inv.invoice_number,
                "customer_id": inv.customer_id,
                "customer_name": inv.customer.name,
                "sale_type": inv.sale_type,
                "sale_type_label": inv.get_sale_type_display(),
                "destination_country": inv.destination_country or "",
                "container_number": inv.container_number or "",
                "incoterm": inv.incoterm or "",
                "notes": inv.notes or "",
                "delivery_term_ids": [dt.pk for dt in inv.delivery_terms.all()],
                "currency_code": inv.currency.code,
                "exchange_rate": str(inv.exchange_rate.normalize()),
                "status": inv.status,
                "status_label": inv.get_status_display(),
                "payment_type": inv.payment_type,
                "payment_type_label": inv.get_payment_type_display(),
                "paid_amount": str(inv.paid_amount),
                "remaining_amount": str(inv.remaining_amount),
                "invoice_date": timezone.localtime(inv.invoice_date).strftime("%Y-%m-%d %H:%M"),
                "due_date": inv.due_date.strftime("%Y-%m-%d") if inv.due_date else "",
                "subtotal_amount": str(inv.subtotal_amount),
                "additional_expense_total": str(inv.additional_expense_total),
                "total_amount": str(inv.total_amount),
                "net_dispatched_kg": str(net_dispatched),
                "can_cancel": net_dispatched == Decimal("0.000"),
                "delivery_terms_labels": [t.name_ar for t in inv.delivery_terms.all()],
                "items": items_data,
                "additional_expenses": expenses_data,
                "detail_url": reverse("sales:invoice_detail", kwargs={"pk": inv.pk}),
                "print_url": reverse("sales:invoice_print", kwargs={"pk": inv.pk}),
            }
        )

    recent_transfers = [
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
        for mv in (
            StockMovement.objects.filter(movement_type=MovementType.TRANSFER)
            .select_related("stock_lot__product__fish_size__fish_species", "from_location", "to_location")
            .order_by("-occurred_at", "-id")[:6]
        )
    ]

    recent_dispatches = [
        {
            "id": mv.pk,
            "lot_code": mv.stock_lot.lot_code,
            "batch_code": (
                mv.stock_lot.production_batch.batch_code
                if mv.stock_lot.production_batch_id
                else ""
            ),
            "species_name": mv.stock_lot.product.fish_size.fish_species.name_ar,
            "product_name": (
                f"{mv.stock_lot.product.fish_size.fish_species.name_ar} "
                f"({mv.stock_lot.product.fish_size.size.name_ar} / {mv.stock_lot.product.fish_grade.name_ar})"
            ),
            "quantity_kg": str(mv.quantity),
            "from_id": mv.from_location_id,
            "from_code": mv.from_location.code if mv.from_location else "—",
            "from_name": mv.from_location.name if mv.from_location else "—",
            "invoice_id": mv.sales_invoice_item.sales_invoice_id if mv.sales_invoice_item_id else None,
            "invoice_number": (
                mv.sales_invoice_item.sales_invoice.invoice_number if mv.sales_invoice_item_id else "—"
            ),
            "customer_name": (
                mv.sales_invoice_item.sales_invoice.customer.name if mv.sales_invoice_item_id else "—"
            ),
            "occurred_at": timezone.localtime(mv.occurred_at).strftime("%Y-%m-%d %H:%M"),
        }
        for mv in (
            StockMovement.objects.filter(movement_type=MovementType.SALE_ISSUE)
            .select_related(
                "stock_lot__production_batch",
                "stock_lot__product__fish_size__fish_species",
                "stock_lot__product__fish_size__size",
                "stock_lot__product__fish_grade",
                "from_location",
                "sales_invoice_item__sales_invoice__customer",
            )
            .order_by("-occurred_at", "-id")[:25]
        )
    ]

    transfer_locations = [
        {
            "id": loc.pk,
            "code": loc.code,
            "name": loc.name,
            "type_label": loc.get_location_type_display(),
            "path_label": get_location_path_label(loc),
            "used_kg": node_metrics_by_id.get(loc.pk, {}).get("total_used_kg", "0.000"),
            "capacity_kg": node_metrics_by_id.get(loc.pk, {}).get("capacity_kg"),
            "remaining_kg": node_metrics_by_id.get(loc.pk, {}).get("remaining_kg"),
            "percent": node_metrics_by_id.get(loc.pk, {}).get("percent"),
            "state": node_metrics_by_id.get(loc.pk, {}).get("state", "normal"),
            "state_label": node_metrics_by_id.get(loc.pk, {}).get("state_label", "طبيعي"),
        }
        for loc in StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES,
            is_active=True,
        )
        .select_related("parent")
        .order_by("code")
    ]

    rcv_totals = QualityInspectionItem.objects.aggregate(
        rec=Coalesce(Sum("received_quantity"), Decimal("0.000")),
        acc=Coalesce(Sum("accepted_quantity"), Decimal("0.000")),
        rej=Coalesce(Sum("rejected_quantity"), Decimal("0.000")),
        wst=Coalesce(Sum("waste_quantity"), Decimal("0.000")),
    )
    prod_completed_count = ProductionBatch.objects.filter(status=ProductionBatchStatus.COMPLETED).count()
    prod_cancelled_count = ProductionBatch.objects.filter(status=ProductionBatchStatus.CANCELLED).count()
    prod_input_total = (
        ProductionBatchInput.objects.exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
        .aggregate(total=Coalesce(Sum("quantity_used"), Decimal("0.000")))["total"]
    )
    prod_waste_total = (
        ProductionBatch.objects.filter(status=ProductionBatchStatus.COMPLETED)
        .aggregate(total=Coalesce(Sum("waste_quantity"), Decimal("0.000")))["total"]
    )
    lot_totals = StockLot.objects.aggregate(
        qty=Coalesce(Sum("quantity_produced"), Decimal("0.000")),
        boxes=Coalesce(Sum("box_count"), 0),
    )
    total_used_all = Decimal(freezer_tree.get("total_used_kg") or "0.000")
    total_free_all = max(total_used_all - total_reserved_kg, Decimal("0.000")).quantize(Decimal("0.001"))

    acc_snapshot = build_customer_accounts_snapshot()
    base_currency_code = acc_snapshot["base_currency_code"]
    approved_by_currency = acc_snapshot["approved_by_currency"]
    customer_accounts = acc_snapshot["customer_accounts"]
    accounting_invoices = acc_snapshot["accounting_invoices"]
    invoices_paid_count = acc_snapshot["invoices_paid_count"]
    invoices_credit_count = acc_snapshot["invoices_credit_count"]
    invoices_with_balance_count = acc_snapshot["invoices_with_balance_count"]
    total_approved_base_purchased_str = acc_snapshot["total_approved_base_purchased"]
    total_approved_base_paid_str = acc_snapshot["total_approved_base_paid"]
    total_approved_base_remaining_str = acc_snapshot["total_approved_base_remaining"]
    total_sales_qty_kg = (
        SalesInvoiceItem.objects.exclude(sales_invoice__status=InvoiceStatus.CANCELLED)
        .aggregate(total=Coalesce(Sum("quantity"), Decimal("0.000")))["total"]
    )
    issued_total_kg = (
        StockMovement.objects.filter(movement_type=MovementType.SALE_ISSUE)
        .aggregate(total=Coalesce(Sum("quantity"), Decimal("0.000")))["total"]
    )
    reversed_issue_kg = (
        StockMovement.objects.filter(
            movement_type=MovementType.REVERSAL,
            reversal_of__movement_type=MovementType.SALE_ISSUE,
        ).aggregate(total=Coalesce(Sum("quantity"), Decimal("0.000")))["total"]
    )
    net_dispatched_all_kg = max(issued_total_kg - reversed_issue_kg, Decimal("0.000")).quantize(Decimal("0.001"))

    rcv_completed_count = ReceivingBatch.objects.filter(status=ReceivingBatchStatus.COMPLETED).count()
    inv_draft_count = SalesInvoice.objects.filter(status=InvoiceStatus.DRAFT).count()
    inv_approved_count = SalesInvoice.objects.filter(status=InvoiceStatus.APPROVED).count()
    inv_cancelled_count = SalesInvoice.objects.filter(status=InvoiceStatus.CANCELLED).count()

    factory_hud = {
        "receiving_active": len(in_prog_batches),
        "receiving_completed": rcv_completed_count,
        "receiving_total": len(in_prog_batches) + rcv_completed_count,
        "total_received_kg": str(rcv_totals["rec"].quantize(Decimal("0.001"))),
        "total_accepted_kg": str(rcv_totals["acc"].quantize(Decimal("0.001"))),
        "total_rejected_kg": str(rcv_totals["rej"].quantize(Decimal("0.001"))),
        "total_receiving_waste_kg": str(rcv_totals["wst"].quantize(Decimal("0.001"))),
        "production_active": len(prod_in_prog),
        "production_completed": prod_completed_count,
        "production_cancelled": prod_cancelled_count,
        "production_total": len(prod_in_prog) + prod_completed_count + prod_cancelled_count,
        "total_production_input_kg": str(prod_input_total.quantize(Decimal("0.001"))),
        "total_production_output_kg": str(lot_totals["qty"].quantize(Decimal("0.001"))),
        "total_production_waste_kg": str(prod_waste_total.quantize(Decimal("0.001"))),
        "total_boxes_produced": int(lot_totals["boxes"] or 0),
        "lots_available": StockLot.objects.filter(status=StockLotStatus.AVAILABLE).count(),
        "lots_quarantine": StockLot.objects.filter(status=StockLotStatus.QUARANTINE).count(),
        "lots_blocked": StockLot.objects.filter(status=StockLotStatus.BLOCKED).count(),
        "eligible_inputs_count": len(eligible_production_inputs),
        "total_used_kg": str(total_used_all.quantize(Decimal("0.001"))),
        "total_reserved_kg": str(total_reserved_kg.quantize(Decimal("0.001"))),
        "total_free_kg": str(total_free_all),
        "invoices_draft": inv_draft_count,
        "invoices_approved": inv_approved_count,
        "invoices_cancelled": inv_cancelled_count,
        "invoices_total": inv_draft_count + inv_approved_count + inv_cancelled_count,
        "invoices_paid_count": invoices_paid_count,
        "invoices_credit_count": invoices_credit_count,
        "invoices_with_balance_count": invoices_with_balance_count,
        "base_currency_code": base_currency_code,
        "total_approved_base_purchased": total_approved_base_purchased_str,
        "total_approved_base_paid": total_approved_base_paid_str,
        "total_approved_base_remaining": total_approved_base_remaining_str,
        "total_sales_qty_kg": str(total_sales_qty_kg.quantize(Decimal("0.001"))),
        "net_dispatched_all_kg": str(net_dispatched_all_kg),
        "approved_totals_by_currency": approved_by_currency,
        "approved_base_only_totals": acc_snapshot["approved_base_only_totals"],
        "approved_foreign_totals_by_currency": acc_snapshot["approved_foreign_by_currency"],
        "sales_pending_dispatch_items": pending_dispatch_items,
        "can_edit_freezing_schedule": can_user_edit_freezing_schedule(user) if user else False,
    }

    period_stats = {
        "day": compute_period_analytics("day", freezer_tree=freezer_tree),
        "month": compute_period_analytics("month", freezer_tree=freezer_tree),
        "year": compute_period_analytics("year", freezer_tree=freezer_tree),
        "all": compute_period_analytics("all", freezer_tree=freezer_tree),
    }
    scheduled_reports, report_notifications, unread_reports_count, newly_triggered_reports = (
        _serialize_reports_payload(user=user)
    )
    factory_hud["unread_reports_count"] = unread_reports_count

    from receiving.models import ReceivingInvoice

    now_local = timezone.localtime()
    today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    year_start = now_local.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)

    rcv_invoices_qs = list(
        ReceivingInvoice.objects.select_related("supplier", "receiving_batch")
        .prefetch_related("items__fish_species")
        .order_by("-invoice_date", "-id")[:250]
    )
    receiving_invoices = [
        {
            "id": inv.pk,
            "invoice_number": inv.invoice_number,
            "batch_id": inv.receiving_batch_id,
            "batch_code": inv.receiving_batch.batch_code if inv.receiving_batch_id else "—",
            "box_count": int(inv.receiving_batch.box_count or 0) if inv.receiving_batch_id else 0,
            "box_weight_kg": str((inv.receiving_batch.box_weight_kg or Decimal("55.000")).quantize(Decimal("0.001"))) if inv.receiving_batch_id else "55.000",
            "supplier_id": inv.supplier_id,
            "supplier_name": inv.supplier.name,
            "source_type_label": inv.supplier.get_source_type_display(),
            "is_company_owned": inv.supplier.source_type == "FISHING_TRIP",
            "invoice_date": timezone.localtime(inv.invoice_date).strftime("%Y-%m-%d %H:%M"),
            "vehicle_number": inv.vehicle_number or "—",
            "total_weight_kg": str((inv.total_weight_kg or Decimal("0")).quantize(Decimal("0.001"))),
            "total_amount": str((inv.total_amount or Decimal("0")).quantize(Decimal("0.001"))),
            "payment_type": inv.payment_type,
            "payment_type_label": inv.get_payment_type_display(),
            "paid_amount": str((inv.paid_amount or Decimal("0")).quantize(Decimal("0.001"))),
            "remaining_amount": str(inv.remaining_amount.quantize(Decimal("0.001"))),
            "notes": inv.notes or "",
            "print_url": reverse("receiving:invoice_print", kwargs={"pk": inv.pk}),
            "items": [
                {
                    "species_id": it.fish_species_id,
                    "species_name": it.fish_species.name_ar,
                    "quantity_kg": str((it.quantity_kg or Decimal("0")).quantize(Decimal("0.001"))),
                    "unit_price": str((it.unit_price or Decimal("0")).quantize(Decimal("0.001"))),
                    "line_total": str((it.line_total or Decimal("0")).quantize(Decimal("0.001"))),
                }
                for it in inv.items.all()
            ],
        }
        for inv in rcv_invoices_qs
    ]

    receiving_stats = _compute_receiving_stats(all_suppliers_qs)

    return {
        "freezer_tree": freezer_tree,
        "factory_hud": factory_hud,
        "period_stats": period_stats,
        "scheduled_reports": scheduled_reports,
        "report_notifications": report_notifications,
        "newly_triggered_reports": newly_triggered_reports,
        "receiving_trucks": receiving_trucks,
        "receiving_batches": receiving_batches,
        "receiving_invoices": receiving_invoices,
        "receiving_stats": receiving_stats,
        "recent_transfers": recent_transfers,
        "recent_dispatches": recent_dispatches,
        "active_suppliers": active_suppliers,
        "active_species": active_species,
        "active_users": active_users,
        "current_user_id": user.pk if user and getattr(user, "is_authenticated", False) else None,
        "eligible_production_inputs": eligible_production_inputs,
        "production_batches": production_batches,
        "freezer_locations": freezer_locations,
        "active_products": active_products,
        "product_availability": product_availability,
        "active_customers": active_customers,
        "currencies": currencies,
        "delivery_terms": delivery_terms,
        "expense_types": expense_types,
        "sales_invoices": sales_invoices,
        "accounting_invoices": accounting_invoices,
        "customer_accounts": customer_accounts,
        "transfer_locations": transfer_locations,
    }


class ColdStorage3DView(ManagerRequiredMixin, TemplateView):
    """Standalone immersive overhead 3D factory & FREEZER operations stage."""

    template_name = "inventory/cold_storage_3d.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        now_local = timezone.localtime()
        exp_local = now_local + timedelta(hours=DEFAULT_FREEZING_HOURS)
        payload = _build_cold_storage_3d_payload(user=self.request.user)
        context.update(payload)
        context["default_received_at"] = now_local.strftime("%Y-%m-%dT%H:%M")
        context["default_exp_8h"] = exp_local.strftime("%Y-%m-%dT%H:%M")
        return context


@manager_required
def cold_storage_3d_state_api(request):
    return JsonResponse({"ok": True, **_build_cold_storage_3d_payload(user=request.user)})


def _compute_receiving_stats(all_suppliers_qs, *, start_dt=None, end_dt=None) -> dict:
    """Compute day/month/year/all and optional custom date-range receiving & supplier account stats."""
    from receiving.models import ReceivingBatch, ReceivingInvoice

    now_local = timezone.localtime()
    today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    year_start = now_local.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)

    def _empty_bucket():
        return {
            "total_weight_kg": Decimal("0"),
            "total_amount": Decimal("0"),
            "total_paid": Decimal("0"),
            "total_remaining": Decimal("0"),
            "invoices_count": 0,
            "company_owned_kg": Decimal("0"),
            "external_kg": Decimal("0"),
        }

    period_buckets = {"day": _empty_bucket(), "month": _empty_bucket(), "year": _empty_bucket(), "all": _empty_bucket()}
    sup_stats_map: dict[int, dict] = {}
    for sup in all_suppliers_qs:
        sup_stats_map[sup.pk] = {
            "supplier_id": sup.pk,
            "supplier_name": sup.name,
            "source_type_label": sup.get_source_type_display(),
            "is_company_owned": sup.source_type == "FISHING_TRIP",
            "day_kg": Decimal("0"),
            "month_kg": Decimal("0"),
            "year_kg": Decimal("0"),
            "all_kg": Decimal("0"),
            "total_amount": Decimal("0"),
            "total_paid": Decimal("0"),
            "total_remaining": Decimal("0"),
            "invoices_count": 0,
        }
    species_stats_map: dict[int, dict] = {}

    rb_qs = ReceivingBatch.objects.select_related("supplier")
    inv_qs = ReceivingInvoice.objects.select_related("supplier", "receiving_batch").prefetch_related("items__fish_species")
    if start_dt is not None:
        rb_qs = rb_qs.filter(received_at__gte=start_dt)
        inv_qs = inv_qs.filter(invoice_date__gte=start_dt)
    if end_dt is not None:
        rb_qs = rb_qs.filter(received_at__lt=end_dt)
        inv_qs = inv_qs.filter(invoice_date__lt=end_dt)

    for rb in rb_qs:
        wt = rb.received_weight_kg or Decimal("0")
        if wt <= 0:
            continue
        dt_loc = timezone.localtime(rb.received_at)
        is_own = rb.supplier.source_type == "FISHING_TRIP"
        matched_periods = ["all"]
        if dt_loc >= year_start:
            matched_periods.append("year")
        if dt_loc >= month_start:
            matched_periods.append("month")
        if dt_loc >= today_start:
            matched_periods.append("day")
        for pk_name in matched_periods:
            b = period_buckets[pk_name]
            b["total_weight_kg"] += wt
            if is_own:
                b["company_owned_kg"] += wt
            else:
                b["external_kg"] += wt
        if rb.supplier_id in sup_stats_map:
            sr = sup_stats_map[rb.supplier_id]
            sr["all_kg"] += wt
            if dt_loc >= year_start:
                sr["year_kg"] += wt
            if dt_loc >= month_start:
                sr["month_kg"] += wt
            if dt_loc >= today_start:
                sr["day_kg"] += wt

    for inv in inv_qs:
        dt_loc = timezone.localtime(inv.invoice_date)
        batch_has_wt = bool(inv.receiving_batch_id and (inv.receiving_batch.received_weight_kg or Decimal("0")) > 0)
        wt = Decimal("0") if batch_has_wt else (inv.total_weight_kg or Decimal("0"))
        amt = inv.total_amount or Decimal("0")
        paid = inv.paid_amount or Decimal("0")
        rem = inv.remaining_amount
        is_own = inv.supplier.source_type == "FISHING_TRIP"

        matched_periods = ["all"]
        if dt_loc >= year_start:
            matched_periods.append("year")
        if dt_loc >= month_start:
            matched_periods.append("month")
        if dt_loc >= today_start:
            matched_periods.append("day")

        for pk_name in matched_periods:
            b = period_buckets[pk_name]
            b["total_weight_kg"] += wt
            b["total_amount"] += amt
            b["total_paid"] += paid
            b["total_remaining"] += rem
            b["invoices_count"] += 1
            if is_own:
                b["company_owned_kg"] += wt
            else:
                b["external_kg"] += wt

        if inv.supplier_id not in sup_stats_map:
            sup_stats_map[inv.supplier_id] = {
                "supplier_id": inv.supplier_id,
                "supplier_name": inv.supplier.name,
                "source_type_label": inv.supplier.get_source_type_display(),
                "is_company_owned": is_own,
                "day_kg": Decimal("0"),
                "month_kg": Decimal("0"),
                "year_kg": Decimal("0"),
                "all_kg": Decimal("0"),
                "total_amount": Decimal("0"),
                "total_paid": Decimal("0"),
                "total_remaining": Decimal("0"),
                "invoices_count": 0,
            }
        sr = sup_stats_map[inv.supplier_id]
        sr["all_kg"] += wt
        if dt_loc >= year_start:
            sr["year_kg"] += wt
        if dt_loc >= month_start:
            sr["month_kg"] += wt
        if dt_loc >= today_start:
            sr["day_kg"] += wt
        sr["total_amount"] += amt
        sr["total_paid"] += paid
        sr["total_remaining"] += rem
        sr["invoices_count"] += 1

        for it in inv.items.all():
            sid = it.fish_species_id
            if sid not in species_stats_map:
                species_stats_map[sid] = {
                    "species_id": sid,
                    "species_name": it.fish_species.name_ar,
                    "day_kg": Decimal("0"),
                    "month_kg": Decimal("0"),
                    "year_kg": Decimal("0"),
                    "all_kg": Decimal("0"),
                }
            sp_row = species_stats_map[sid]
            i_wt = it.quantity_kg or Decimal("0")
            sp_row["all_kg"] += i_wt
            if dt_loc >= year_start:
                sp_row["year_kg"] += i_wt
            if dt_loc >= month_start:
                sp_row["month_kg"] += i_wt
            if dt_loc >= today_start:
                sp_row["day_kg"] += i_wt

    range_active = bool(start_dt is not None or end_dt is not None)
    sup_list = list(sup_stats_map.values())
    if range_active:
        sup_list = [r for r in sup_list if r["all_kg"] > 0 or r["invoices_count"] > 0]

    return {
        "range_active": range_active,
        "periods": {
            k: {
                "total_weight_kg": str(v["total_weight_kg"].quantize(Decimal("0.001"))),
                "total_amount": str(v["total_amount"].quantize(Decimal("0.001"))),
                "total_paid": str(v["total_paid"].quantize(Decimal("0.001"))),
                "total_remaining": str(v["total_remaining"].quantize(Decimal("0.001"))),
                "invoices_count": v["invoices_count"],
                "company_owned_kg": str(v["company_owned_kg"].quantize(Decimal("0.001"))),
                "external_kg": str(v["external_kg"].quantize(Decimal("0.001"))),
            }
            for k, v in period_buckets.items()
        },
        "by_supplier": [
            {
                "supplier_id": r["supplier_id"],
                "supplier_name": r["supplier_name"],
                "source_type_label": r["source_type_label"],
                "is_company_owned": r["is_company_owned"],
                "day_kg": str(r["day_kg"].quantize(Decimal("0.001"))),
                "month_kg": str(r["month_kg"].quantize(Decimal("0.001"))),
                "year_kg": str(r["year_kg"].quantize(Decimal("0.001"))),
                "all_kg": str(r["all_kg"].quantize(Decimal("0.001"))),
                "total_amount": str(r["total_amount"].quantize(Decimal("0.001"))),
                "total_paid": str(r["total_paid"].quantize(Decimal("0.001"))),
                "total_remaining": str(r["total_remaining"].quantize(Decimal("0.001"))),
                "invoices_count": r["invoices_count"],
            }
            for r in sorted(sup_list, key=lambda x: (-float(x["all_kg"]), not x["is_company_owned"], x["supplier_name"]))
        ],
        "by_species": [
            {
                "species_id": r["species_id"],
                "species_name": r["species_name"],
                "day_kg": str(r["day_kg"].quantize(Decimal("0.001"))),
                "month_kg": str(r["month_kg"].quantize(Decimal("0.001"))),
                "year_kg": str(r["year_kg"].quantize(Decimal("0.001"))),
                "all_kg": str(r["all_kg"].quantize(Decimal("0.001"))),
            }
            for r in sorted(species_stats_map.values(), key=lambda x: (-float(x["all_kg"]), x["species_name"]))
        ],
    }


@manager_required
def cold_storage_3d_receiving_stats_api(request):
    """Return Receiving & Supplier stats filtered by optional ?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD."""
    from datetime import datetime, time
    from django.utils.dateparse import parse_date
    from parties.models import Supplier

    raw_from = (request.GET.get("date_from") or "").strip()
    raw_to = (request.GET.get("date_to") or "").strip()
    d_from = parse_date(raw_from) if raw_from else None
    d_to = parse_date(raw_to) if raw_to else None
    tz = timezone.get_current_timezone()
    start_dt = timezone.make_aware(datetime.combine(d_from, time.min), tz) if d_from else None
    end_dt = timezone.make_aware(datetime.combine(d_to + timedelta(days=1), time.min), tz) if d_to else None

    all_suppliers_qs = list(Supplier.objects.filter(is_active=True).order_by("source_type", "name"))
    stats = _compute_receiving_stats(all_suppliers_qs, start_dt=start_dt, end_dt=end_dt)
    return JsonResponse({"ok": True, "stats": stats})


@manager_required
@require_POST
def cold_storage_3d_receive_api(request):
    from receiving.forms import ReceivingBatchForm
    from receiving.services import ReceivingValidationError, create_receiving_batch

    form = ReceivingBatchForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)
    cd = dict(form.cleaned_data)
    cd.pop("box_count", None)
    cd.pop("box_weight_kg", None)
    try:
        batch = create_receiving_batch(**cd, created_by=request.user)
    except ReceivingValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    try:
        box_count = int(request.POST.get("box_count") or 0)
    except (TypeError, ValueError):
        box_count = 0
    try:
        box_weight = Decimal(str(request.POST.get("box_weight_kg") or "55")).quantize(Decimal("0.001"))
    except Exception:
        box_weight = Decimal("55.000")
    if box_count > 0 and box_weight > 0:
        batch.box_count = box_count
        batch.box_weight_kg = box_weight
        batch.received_weight_kg = (Decimal(box_count) * box_weight).quantize(Decimal("0.001"))
        batch.save(update_fields=["box_count", "box_weight_kg", "received_weight_kg"])

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم تسجيل الكمية المستلمة من '{batch.supplier.name}' ({batch.batch_code}) — {batch.box_count} صندوق ({batch.received_weight_kg} كجم).",
            "batch": {
                "id": batch.pk,
                "batch_code": batch.batch_code,
                "supplier_id": batch.supplier_id,
                "supplier_name": batch.supplier.name,
                "box_count": batch.box_count,
                "box_weight_kg": str(batch.box_weight_kg),
                "received_weight_kg": str(batch.received_weight_kg),
                "plate_display": batch.vehicle_number or batch.batch_code,
            },
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_receive_invoice_api(request):
    """Create a ReceivingInvoice on an existing ReceivingBatch (or standalone) with PAID/CREDIT support."""
    import json
    from django.db import transaction
    from django.utils.dateparse import parse_datetime
    from catalog.models import FishSpecies
    from parties.models import Supplier
    from receiving.models import ReceivingBatch, ReceivingInvoice, ReceivingInvoiceItem

    batch_id = request.POST.get("receiving_batch_id")
    batch = ReceivingBatch.objects.select_related("supplier").filter(pk=batch_id).first() if batch_id else None
    if batch_id and not batch:
        return JsonResponse({"ok": False, "errors": {"الكمية المستلمة": ["الكمية المستلمة المحددة غير موجودة."]}}, status=400)
    if batch and hasattr(batch, "receiving_invoice") and batch.receiving_invoice is not None:
        return JsonResponse({"ok": False, "errors": {"الفاتورة": ["تم إصدار فاتورة استلام لهذه الكمية مسبقًا."]}}, status=400)

    if batch:
        supplier = batch.supplier
    else:
        supplier_id = request.POST.get("supplier")
        supplier = Supplier.objects.filter(pk=supplier_id, is_active=True).first()
        if not supplier:
            return JsonResponse({"ok": False, "errors": {"المورّد": ["يرجى اختيار مورّد نشط."]}}, status=400)

    raw_dt = (request.POST.get("invoice_date") or request.POST.get("received_at") or "").strip()
    dt = parse_datetime(raw_dt)
    if dt is None:
        dt = batch.received_at if batch else timezone.localtime()
    elif timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())

    vehicle_number = (request.POST.get("vehicle_number") or "").strip() or (batch.vehicle_number if batch else None)
    notes = (request.POST.get("notes") or "").strip() or None

    try:
        items_raw = json.loads(request.POST.get("items_json") or "[]")
    except Exception:
        items_raw = []

    parsed_items = []
    total_weight = Decimal("0.000")
    total_amount = Decimal("0.0000")

    if isinstance(items_raw, list) and items_raw:
        for row in items_raw:
            sp = FishSpecies.objects.filter(pk=row.get("fish_species_id"), is_active=True).first()
            if not sp:
                return JsonResponse({"ok": False, "errors": {"نوع السمك": ["أحد أنواع السمك المحددة غير صالح."]}}, status=400)
            try:
                qty = Decimal(str(row.get("quantity_kg") or "0")).quantize(Decimal("0.001"))
                price = Decimal(str(row.get("unit_price") or "0")).quantize(Decimal("0.0001"))
            except Exception:
                return JsonResponse({"ok": False, "errors": {"الكمية": ["أدخل وزنًا وسعرًا رقميًا صحيحًا."]}}, status=400)
            if qty <= 0 or price < 0:
                return JsonResponse({"ok": False, "errors": {"الكمية": ["يجب أن يكون الوزن أكبر من صفر والسعر غير سالب."]}}, status=400)
            line_tot = (qty * price).quantize(Decimal("0.0001"))
            total_weight += qty
            total_amount += line_tot
            parsed_items.append((sp, qty, price, line_tot, (row.get("notes") or "").strip() or None))
    else:
        # Direct pricing on the received BOXs weight (or manual weight)
        try:
            raw_wt = request.POST.get("total_weight_kg")
            total_weight = (
                Decimal(str(raw_wt)).quantize(Decimal("0.001"))
                if raw_wt
                else (batch.received_weight_kg if batch else Decimal("0.000"))
            )
            unit_price = Decimal(str(request.POST.get("unit_price") or "0")).quantize(Decimal("0.0001"))
            raw_total = request.POST.get("total_amount")
            total_amount = (
                Decimal(str(raw_total)).quantize(Decimal("0.0001"))
                if raw_total
                else (total_weight * unit_price).quantize(Decimal("0.0001"))
            )
        except Exception:
            return JsonResponse({"ok": False, "errors": {"القيمة": ["أدخل أرقامًا صحيحة للوزن والسعر."]}}, status=400)
        if total_weight <= 0 or total_amount < 0:
            return JsonResponse({"ok": False, "errors": {"الوزن": ["يجب أن يكون الوزن أكبر من صفر."]}}, status=400)

    payment_type = (request.POST.get("payment_type") or "CREDIT").strip().upper()
    if payment_type not in ("CREDIT", "PAID"):
        payment_type = "CREDIT"

    if payment_type == "PAID":
        paid_amount = total_amount
    else:
        try:
            paid_amount = Decimal(str(request.POST.get("paid_amount") or "0")).quantize(Decimal("0.0001"))
        except Exception:
            return JsonResponse({"ok": False, "errors": {"المبلغ المسدد": ["أدخل مبلغًا صحيحًا."]}}, status=400)
        if paid_amount < 0 or paid_amount > total_amount:
            return JsonResponse({"ok": False, "errors": {"المبلغ المسدد": ["المبلغ المسدد يجب أن يكون بين 0 وإجمالي الفاتورة."]}}, status=400)
        if total_amount > 0 and paid_amount == total_amount:
            payment_type = "PAID"

    inv_num = (request.POST.get("invoice_number") or "").strip()
    if not inv_num:
        inv_num = f"RINV-{timezone.localtime().strftime('%Y%m%d-%H%M%S')}"

    try:
        with transaction.atomic():
            inv = ReceivingInvoice.objects.create(
                invoice_number=inv_num,
                receiving_batch=batch,
                supplier=supplier,
                invoice_date=dt,
                vehicle_number=vehicle_number,
                total_weight_kg=total_weight,
                total_amount=total_amount,
                payment_type=payment_type,
                paid_amount=paid_amount,
                notes=notes,
                attachment=request.FILES.get("attachment"),
                created_by=request.user,
            )
            for sp, qty, price, line_tot, item_notes in parsed_items:
                ReceivingInvoiceItem.objects.create(
                    receiving_invoice=inv,
                    fish_species=sp,
                    quantity_kg=qty,
                    unit_price=price,
                    line_total=line_tot,
                    notes=item_notes,
                )
    except Exception as exc:
        return JsonResponse({"ok": False, "errors": {"الفاتورة": [f"تعذر حفظ فاتورة الاستلام: {exc}"]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم إنشاء فاتورة الاستلام {inv.invoice_number} للمورّد '{supplier.name}' ({inv.get_payment_type_display()}).",
            "invoice": {
                "id": inv.pk,
                "invoice_number": inv.invoice_number,
                "print_url": reverse("receiving:invoice_print", kwargs={"pk": inv.pk}),
            },
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_receive_invoice_payment_api(request, pk: int):
    """Update supplier payment (PAID / CREDIT partial) on a ReceivingInvoice."""
    from receiving.models import ReceivingInvoice

    inv = ReceivingInvoice.objects.select_related("supplier").filter(pk=pk).first()
    if not inv:
        return JsonResponse({"ok": False, "errors": {"الفاتورة": ["فاتورة الاستلام غير موجودة."]}}, status=404)

    payment_type = (request.POST.get("payment_type") or inv.payment_type).strip().upper()
    if payment_type not in ("CREDIT", "PAID"):
        payment_type = "CREDIT"

    if payment_type == "PAID":
        paid_amount = inv.total_amount
    else:
        try:
            paid_amount = Decimal(str(request.POST.get("paid_amount") or "0")).quantize(Decimal("0.0001"))
        except Exception:
            return JsonResponse({"ok": False, "errors": {"المبلغ المسدد": ["أدخل مبلغًا صحيحًا."]}}, status=400)
        if paid_amount < 0 or paid_amount > inv.total_amount:
            return JsonResponse({"ok": False, "errors": {"المبلغ المسدد": ["المبلغ المسدد يجب أن يكون بين 0 وإجمالي الفاتورة."]}}, status=400)
        if inv.total_amount > 0 and paid_amount == inv.total_amount:
            payment_type = "PAID"

    inv.payment_type = payment_type
    inv.paid_amount = paid_amount
    inv.save(update_fields=["payment_type", "paid_amount"])

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم تحديث سداد فاتورة {inv.invoice_number} للمورّد '{inv.supplier.name}'.",
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_receive_update_api(request, pk: int):
    """Edit a saved receiving quantity (supplier, BOXs, box weight, vehicle, timestamp, notes)."""
    from django.utils.dateparse import parse_datetime
    from parties.models import Supplier
    from receiving.models import ReceivingBatch

    batch = ReceivingBatch.objects.select_related("supplier").filter(pk=pk).first()
    if not batch:
        return JsonResponse({"ok": False, "errors": {"الاستلام": ["الكمية المستلمة غير موجودة."]}}, status=404)

    sup_id = request.POST.get("supplier")
    if sup_id:
        sup = Supplier.objects.filter(pk=sup_id, is_active=True).first()
        if not sup:
            return JsonResponse({"ok": False, "errors": {"المورّد": ["المورّد المحدد غير نشط."]}}, status=400)
        batch.supplier = sup

    try:
        box_count = int(request.POST.get("box_count") or batch.box_count or 0)
        box_weight = Decimal(str(request.POST.get("box_weight_kg") or batch.box_weight_kg or "55")).quantize(Decimal("0.001"))
    except Exception:
        return JsonResponse({"ok": False, "errors": {"الصناديق": ["أدخل عددًا ووزنًا صحيحًا للصناديق."]}}, status=400)
    if box_count <= 0 or box_weight <= 0:
        return JsonResponse({"ok": False, "errors": {"الصناديق": ["عدد الصناديق ووزن الصندوق يجب أن يكونا أكبر من صفر."]}}, status=400)

    raw_dt = (request.POST.get("received_at") or "").strip()
    if raw_dt:
        dt = parse_datetime(raw_dt)
        if dt is not None:
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.get_current_timezone())
            batch.received_at = dt

    batch.box_count = box_count
    batch.box_weight_kg = box_weight
    batch.received_weight_kg = (Decimal(box_count) * box_weight).quantize(Decimal("0.001"))
    batch.vehicle_number = (request.POST.get("vehicle_number") or "").strip() or None
    batch.notes = (request.POST.get("notes") or "").strip() or None
    batch.save()

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم تعديل الكمية المستلمة ({batch.batch_code}) إلى {batch.box_count} BOX ({batch.received_weight_kg} كجم).",
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_receive_invoice_update_api(request, pk: int):
    """Edit an existing ReceivingInvoice (number, weight, total amount, payment type, paid amount, notes)."""
    from django.utils.dateparse import parse_datetime
    from receiving.models import ReceivingInvoice

    inv = ReceivingInvoice.objects.select_related("supplier").filter(pk=pk).first()
    if not inv:
        return JsonResponse({"ok": False, "errors": {"الفاتورة": ["فاتورة الاستلام غير موجودة."]}}, status=404)

    inv_num = (request.POST.get("invoice_number") or "").strip()
    if inv_num and inv_num != inv.invoice_number:
        if ReceivingInvoice.objects.exclude(pk=inv.pk).filter(invoice_number=inv_num).exists():
            return JsonResponse({"ok": False, "errors": {"رقم الفاتورة": ["رقم الفاتورة مستخدم بالفعل."]}}, status=400)
        inv.invoice_number = inv_num

    raw_dt = (request.POST.get("invoice_date") or "").strip()
    if raw_dt:
        dt = parse_datetime(raw_dt)
        if dt is not None:
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.get_current_timezone())
            inv.invoice_date = dt

    try:
        wt = Decimal(str(request.POST.get("total_weight_kg") or inv.total_weight_kg)).quantize(Decimal("0.001"))
        tot = Decimal(str(request.POST.get("total_amount") or inv.total_amount)).quantize(Decimal("0.0001"))
    except Exception:
        return JsonResponse({"ok": False, "errors": {"القيمة": ["أدخل وزنًا وإجماليًا صحيحًا."]}}, status=400)
    if wt <= 0 or tot < 0:
        return JsonResponse({"ok": False, "errors": {"القيمة": ["الوزن يجب أن يكون أكبر من صفر والإجمالي غير سالب."]}}, status=400)

    payment_type = (request.POST.get("payment_type") or inv.payment_type).strip().upper()
    if payment_type not in ("CREDIT", "PAID"):
        payment_type = "CREDIT"

    if payment_type == "PAID":
        paid_amount = tot
    else:
        try:
            paid_amount = Decimal(str(request.POST.get("paid_amount") or "0")).quantize(Decimal("0.0001"))
        except Exception:
            return JsonResponse({"ok": False, "errors": {"المبلغ المسدد": ["أدخل مبلغًا صحيحًا."]}}, status=400)
        if paid_amount < 0 or paid_amount > tot:
            return JsonResponse({"ok": False, "errors": {"المبلغ المسدد": ["المبلغ المسدد يجب أن يكون بين 0 وإجمالي الفاتورة."]}}, status=400)
        if tot > 0 and paid_amount == tot:
            payment_type = "PAID"

    inv.total_weight_kg = wt
    inv.total_amount = tot
    inv.payment_type = payment_type
    inv.paid_amount = paid_amount
    inv.notes = (request.POST.get("notes") or "").strip() or None
    inv.save()

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم تعديل فاتورة الاستلام {inv.invoice_number} بنجاح.",
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_inspection_create_api(request):
    from receiving.forms import QualityInspectionForm
    from receiving.services import ReceivingValidationError, create_quality_inspection

    form = QualityInspectionForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)
    try:
        inspection = create_quality_inspection(**form.cleaned_data, created_by=request.user)
    except ReceivingValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم فتح فحص الجودة فحص-{inspection.pk} لدفعة {inspection.receiving_batch.batch_code}.",
            "inspection_id": inspection.pk,
            "batch_id": inspection.receiving_batch_id,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_inspection_item_create_api(request):
    from receiving.forms import QualityInspectionItemForm
    from receiving.services import ReceivingValidationError, create_inspection_item

    form = QualityInspectionItemForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)
    try:
        item = create_inspection_item(**form.cleaned_data, created_by=request.user)
    except ReceivingValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم تسجيل فرز {item.fish_species.name_ar} ({item.accepted_quantity} كجم مقبول).",
            "item_id": item.pk,
            "batch_id": item.quality_inspection.receiving_batch_id,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_receiving_complete_api(request, pk):
    from receiving.models import ReceivingBatch
    from receiving.services import ReceivingValidationError, complete_receiving_batch

    batch = ReceivingBatch.objects.filter(pk=pk).first()
    if batch is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["دفعة الاستلام غير موجودة."]}}, status=404)
    try:
        completed = complete_receiving_batch(batch, completed_by=request.user)
    except ReceivingValidationError as exc:
        field_key = _arabic_field_label(exc.field)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم إتمام دفعة الاستلام {completed.batch_code} وإتاحة كمياتها المقبولة لقسم الإنتاج.",
            "batch_id": completed.pk,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_production_create_api(request):
    from core.db import run_in_immediate_tx
    from receiving.models import QualityInspectionItem

    form = ProductionBatchForm(request.POST, user=request.user)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)

    selected_qii_ids = [s.strip() for s in request.POST.getlist("selected_qii_ids") if s.strip()]

    def _create_with_inputs():
        batch = create_production_batch(**form.cleaned_data, created_by=request.user)
        for qid_str in selected_qii_ids:
            try:
                qid = int(qid_str)
            except ValueError as exc:
                raise InventoryValidationError("معرّف بند الجودة غير صالح.") from exc
            qii = QualityInspectionItem.objects.filter(pk=qid).first()
            if qii is None:
                raise InventoryValidationError("أحد بنود الجودة المحددة غير موجود.")
            raw_qty = request.POST.get(f"selected_qii_qty_{qid}")
            if raw_qty in (None, ""):
                raise InventoryValidationError(f"يرجى تحديد الكمية لبند {qii.fish_species.name_ar}.")
            add_batch_input(
                batch,
                quality_inspection_item=qii,
                quantity_used=raw_qty,
                created_by=request.user,
            )
        return batch

    try:
        batch = run_in_immediate_tx(_create_with_inputs)
    except InventoryValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    loaded_msg = f" وتحميل {len(selected_qii_ids)} مدخل سمك" if selected_qii_ids else ""
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم فتح دفعة الإنتاج {batch.batch_code}{loaded_msg} موجهة إلى {batch.freezing_location.name}.",
            "production_batch_id": batch.pk,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_production_input_add_api(request, pk):
    batch = ProductionBatch.objects.filter(pk=pk).first()
    if batch is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["دفعة الإنتاج غير موجودة."]}}, status=404)

    form = ProductionBatchInputForm(request.POST, production_batch=batch)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)
    try:
        pinp = add_batch_input(batch, **form.cleaned_data, created_by=request.user)
    except InventoryValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم تخصيص {pinp.quantity_used} كجم من {pinp.quality_inspection_item.fish_species.name_ar} لدفعة {batch.batch_code}.",
            "production_batch_id": batch.pk,
            "state": state,
        }
    )


def _reserve_lots_into_single_customer_invoice(*, cust, entries, notes: str = "", user):
    from core.db import run_in_immediate_tx
    from catalog.models import Currency
    from sales.models import InvoiceStatus, PaymentType, SalesInvoice
    from sales.services import (
        add_invoice_item,
        approve_sales_invoice,
        create_sales_invoice,
        get_invoice_net_dispatched,
        resolve_exchange_rate,
    )

    if not entries or cust is None:
        return None
    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur = cust.default_currency or base_cur
    if cur is None:
        return None

    def _tx():
        existing = None
        for cand in (
            SalesInvoice.objects.filter(
                customer=cust,
                status=InvoiceStatus.APPROVED,
                invoice_number__startswith="حجز-",
            )
            .order_by("-id")
        ):
            if get_invoice_net_dispatched(cand) == Decimal("0.000"):
                existing = cand
                break

        now_dt = timezone.now()
        if existing is not None:
            existing.status = InvoiceStatus.DRAFT
            update_fields = ["status"]
            if notes:
                existing.notes = f"{existing.notes} | {notes}".strip(" |") if existing.notes else notes
                update_fields.append("notes")
            existing.save(update_fields=update_fields)
            inv = existing
        else:
            rate = resolve_exchange_rate(cur, at_dt=now_dt) or Decimal("1")
            inv_num = f"حجز-{timezone.localtime(now_dt).strftime('%y%m%d-%H%M%S')}-{cust.pk}"
            inv = create_sales_invoice(
                invoice_number=inv_num,
                customer=cust,
                sale_type=cust.customer_type,
                currency=cur,
                invoice_date=now_dt,
                exchange_rate=rate,
                payment_type=PaymentType.CREDIT,
                destination_country=cust.country or "",
                notes=notes,
                created_by=user,
            )

        for lot, loc, qty in entries:
            unit_p = lot.product.selling_price if lot.product.selling_price is not None else Decimal("0")
            add_invoice_item(
                inv,
                product=lot.product,
                quantity=qty,
                unit_price=unit_p,
                discount_amount=Decimal("0"),
                stock_lot=lot,
                storage_location=loc,
            )
        return approve_sales_invoice(inv, approved_by=user)

    return run_in_immediate_tx(_tx)


def _reserve_created_lots_for_customers(request, created_lots, lot_specs, default_loc, *, user):
    from collections import defaultdict
    from parties.models import Customer
    from sales.services import SalesError

    if not created_lots:
        return []
    by_customer = defaultdict(list)
    for idx, lot in enumerate(created_lots):
        raw_cid = (request.POST.get(f"lots-{idx}-reserved_customer") or "").strip()
        if raw_cid.isdigit():
            loc = (lot_specs[idx].get("storage_location") if idx < len(lot_specs) else None) or default_loc
            by_customer[int(raw_cid)].append((lot, loc, lot.quantity_produced))
    if not by_customer:
        return []

    reserved_notes = []
    for cid, entries in by_customer.items():
        cust = Customer.objects.select_related("default_currency").filter(pk=cid, is_active=True).first()
        if cust is None:
            continue
        try:
            inv = _reserve_lots_into_single_customer_invoice(
                cust=cust, entries=entries, notes="", user=user
            )
            if inv is not None:
                reserved_notes.append(f"🔒 تم حجز {len(entries)} بالتة باسم '{cust.name}' في فاتورة {inv.invoice_number}")
        except SalesError:
            continue
    return reserved_notes


@manager_required
@require_POST
def cold_storage_3d_production_issue_lots_api(request, pk):
    batch = ProductionBatch.objects.select_related("freezing_location").filter(pk=pk).first()
    if batch is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["دفعة الإنتاج غير موجودة."]}}, status=404)

    species_ids = set(
        batch.inputs.values_list("quality_inspection_item__fish_species_id", flat=True)
    )
    formset = ProductionLotSpecFormSet(
        request.POST,
        prefix="lots",
        form_kwargs={
            "species_ids": species_ids,
            "production_batch": batch,
            "user": request.user,
        },
    )
    if not formset.is_valid():
        return JsonResponse({"ok": False, "errors": _json_formset_errors(formset)}, status=400)

    lot_specs = [
        lot_form.cleaned_data
        for lot_form in formset
        if lot_form.cleaned_data and not lot_form.cleaned_data.get("DELETE")
    ]
    try:
        updated_batch, created_lots = issue_partial_production_lots(
            batch,
            lot_specs=lot_specs,
            performed_by=request.user,
        )
    except InventoryValidationError as exc:
        field_key = _arabic_field_label(exc.field)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    res_notes = _reserve_created_lots_for_customers(
        request, created_lots, lot_specs, updated_batch.freezing_location, user=request.user
    )
    state = _build_cold_storage_3d_payload(user=request.user)
    dest_locs = [spec.get("storage_location") or updated_batch.freezing_location for spec in lot_specs]
    first_dest = dest_locs[0] if dest_locs else updated_batch.freezing_location
    dest_names = "، ".join(dict.fromkeys(loc.name for loc in dest_locs))
    msg = f"تم إدخال {len(created_lots)} بالتة إلى ({dest_names}) مع بقاء دفعة {updated_batch.batch_code} مفتوحة."
    if res_notes:
        msg += " " + " | ".join(res_notes)
    return JsonResponse(
        {
            "ok": True,
            "message": msg,
            "freezer_id": first_dest.pk,
            "freezer_code": first_dest.code,
            "lot_codes": [l.lot_code for l in created_lots],
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_production_complete_api(request, pk):
    batch = ProductionBatch.objects.select_related("freezing_location").filter(pk=pk).first()
    if batch is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["دفعة الإنتاج غير موجودة."]}}, status=404)

    species_ids = set(
        batch.inputs.values_list("quality_inspection_item__fish_species_id", flat=True)
    )
    header_form = ProductionBatchCompleteHeaderForm(request.POST, production_batch=batch)
    allow_close_only = batch.stock_lots.exists() and request.POST.get("lots-TOTAL_FORMS") == "0"

    if allow_close_only:
        if not header_form.is_valid():
            return JsonResponse(
                {"ok": False, "errors": _json_form_errors(header_form)},
                status=400,
            )
        lot_specs = []
    else:
        formset = ProductionLotSpecFormSet(
            request.POST,
            prefix="lots",
            form_kwargs={
                "species_ids": species_ids,
                "production_batch": batch,
                "user": request.user,
            },
        )
        if not header_form.is_valid() or not formset.is_valid():
            errors = {}
            if header_form.errors:
                errors.update(_json_form_errors(header_form))
            if formset.errors or formset.non_form_errors():
                errors.update(_json_formset_errors(formset))
            return JsonResponse({"ok": False, "errors": errors}, status=400)

        lot_specs = [
            lot_form.cleaned_data
            for lot_form in formset
            if lot_form.cleaned_data and not lot_form.cleaned_data.get("DELETE")
        ]
    try:
        completed, created_lots = complete_production_batch(
            batch,
            ended_at=header_form.cleaned_data["ended_at"],
            waste_quantity=header_form.cleaned_data["waste_quantity"],
            lot_specs=lot_specs,
            performed_by=request.user,
        )
    except InventoryValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=header_form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    res_notes = _reserve_created_lots_for_customers(
        request, created_lots, lot_specs, completed.freezing_location, user=request.user
    )
    state = _build_cold_storage_3d_payload(user=request.user)
    dest_locs = [spec.get("storage_location") or completed.freezing_location for spec in lot_specs]
    first_dest = dest_locs[0] if dest_locs else completed.freezing_location
    dest_names = "، ".join(dict.fromkeys(loc.name for loc in dest_locs))
    close_msg = (
        f"تم إغلاق وإتمام دفعة {completed.batch_code} بنجاح."
        if not created_lots
        else f"تم إتمام دفعة {completed.batch_code} وإدخال {len(created_lots)} بالتة إلى ({dest_names})."
    )
    if res_notes:
        close_msg += " " + " | ".join(res_notes)
    return JsonResponse(
        {
            "ok": True,
            "message": close_msg,
            "freezer_id": first_dest.pk,
            "freezer_code": first_dest.code,
            "lot_codes": [l.lot_code for l in created_lots],
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_transfer_api(request):
    form = StockTransferForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)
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
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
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


@manager_required
@require_POST
def cold_storage_3d_reserve_lot_api(request):
    from catalog.models import Currency, StorageLocation
    from parties.models import Customer
    from sales.models import PaymentType
    from sales.services import (
        SalesValidationError,
        add_invoice_item,
        approve_sales_invoice,
        create_sales_invoice,
        resolve_exchange_rate,
    )

    lot_id = (request.POST.get("stock_lot") or "").strip()
    loc_id = (request.POST.get("storage_location") or "").strip()
    cust_id = (request.POST.get("customer") or "").strip()
    qty_raw = (request.POST.get("quantity") or "").strip()
    notes = (request.POST.get("notes") or "").strip()

    if not (lot_id.isdigit() and loc_id.isdigit() and cust_id.isdigit()):
        return JsonResponse(
            {"ok": False, "errors": {"__all__": ["يرجى تحديد البالتة والموقع والعميل بشكل صحيح."]}},
            status=400,
        )
    try:
        qty = Decimal(qty_raw)
    except Exception:
        return JsonResponse({"ok": False, "errors": {"quantity": ["أدخل كمية صالحة."]}}, status=400)
    if qty <= Decimal("0"):
        return JsonResponse({"ok": False, "errors": {"quantity": ["الكمية المحجوزة يجب أن تكون أكبر من صفر."]}}, status=400)

    lot = StockLot.objects.select_related("product").filter(pk=int(lot_id)).first()
    loc = StorageLocation.objects.filter(pk=int(loc_id)).first()
    cust = Customer.objects.select_related("default_currency").filter(pk=int(cust_id), is_active=True).first()
    if lot is None or loc is None or cust is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["البالتة أو الموقع أو العميل غير موجود."]}}, status=404)

    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur = cust.default_currency or base_cur
    if cur is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["لا توجد عملة مفعلة في النظام."]}}, status=400)

    try:
        inv = _reserve_lots_into_single_customer_invoice(
            cust=cust, entries=[(lot, loc, qty)], notes=notes, user=request.user
        )
    except Exception as exc:
        field_name = getattr(exc, "field", None) or "__all__"
        err_msg = getattr(exc, "message", None) or str(exc)
        return JsonResponse({"ok": False, "errors": {field_name: [err_msg]}}, status=400)

    qty_str = f"{qty:.3f}".rstrip("0").rstrip(".") or "0"
    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"🔒 تم حجز {qty_str} كجم من {lot.lot_code} باسم '{cust.name}' في الفاتورة {inv.invoice_number}" + (f" ({notes})" if notes else "."),
            "state": state,
        }
    )


def _attach_initial_expense_from_post(request, invoice, *, user):
    from sales.models import ExpenseType
    from sales.services import add_invoice_expense

    raw_et = (request.POST.get("initial_expense_type") or "").strip()
    if not raw_et.isdigit():
        return
    et = ExpenseType.objects.filter(pk=int(raw_et), is_active=True).first()
    if et is None:
        return
    try:
        qty = Decimal((request.POST.get("initial_expense_qty") or "1").strip())
    except Exception:
        qty = Decimal("1")
    if qty <= Decimal("0"):
        qty = Decimal("1")
    raw_price = (request.POST.get("initial_expense_price") or "").strip()
    try:
        price = Decimal(raw_price) if raw_price != "" else et.default_unit_price
    except Exception:
        price = et.default_unit_price
    add_invoice_expense(
        invoice,
        expense_type=et,
        quantity=qty,
        unit_price=price,
        notes=(request.POST.get("initial_expense_notes") or "").strip(),
        created_by=user,
    )


@manager_required
@require_POST
def cold_storage_3d_sales_invoice_create_api(request):
    from catalog.models import Currency
    from parties.models import Customer, CustomerSegment, CustomerType
    from parties.services import PartiesValidationError, create_customer
    from sales.forms import SalesInvoiceForm
    from sales.services import SalesValidationError, create_sales_invoice

    post_data = request.POST.copy()
    if not (post_data.get("customer") or "").strip() and (post_data.get("customer_name") or "").strip():
        cname = post_data.get("customer_name").strip()
        existing = Customer.objects.filter(name__iexact=cname, customer_segment=CustomerSegment.GENERAL).first()
        if existing is None:
            cur_obj = Currency.objects.filter(pk=post_data.get("currency")).first() or Currency.objects.filter(is_base_currency=True).first()
            stype = post_data.get("sale_type") if post_data.get("sale_type") in CustomerType.values else CustomerType.LOCAL
            auto_code = f"CUST-{timezone.localtime().strftime('%y%m%d%H%M%S')}"
            try:
                existing = create_customer(
                    code=auto_code,
                    name=cname,
                    customer_type=stype,
                    customer_segment=CustomerSegment.GENERAL,
                    default_currency=cur_obj,
                    country=(post_data.get("destination_country") or "").strip() or None,
                    phone=(post_data.get("customer_phone") or "").strip() or None,
                    is_active=True,
                )
            except PartiesValidationError as exc:
                return JsonResponse({"ok": False, "errors": {"customer": [exc.message]}}, status=400)
        post_data["customer"] = str(existing.pk)

    form = SalesInvoiceForm(post_data)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)
    try:
        invoice = create_sales_invoice(**form.cleaned_data, created_by=request.user)
        _attach_initial_expense_from_post(request, invoice, user=request.user)
    except SalesValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم إنشاء مسودة الفاتورة {invoice.invoice_number} للعميل '{invoice.customer.name}'.",
            "invoice_id": invoice.pk,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_sales_invoice_quick_create_api(request):
    import json
    from core.db import run_in_immediate_tx
    from sales.forms import SalesInvoiceForm, SalesInvoiceItemForm
    from sales.services import (
        SalesValidationError,
        add_invoice_item,
        approve_sales_invoice,
        create_sales_invoice,
    )

    form = SalesInvoiceForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)

    try:
        raw_items = json.loads(request.POST.get("items_json") or "[]")
    except (TypeError, ValueError):
        return JsonResponse(
            {"ok": False, "errors": {"__all__": ["صيغة المنتجات المحددة غير صالحة."]}},
            status=400,
        )
    if not isinstance(raw_items, list) or not raw_items:
        return JsonResponse(
            {"ok": False, "errors": {"__all__": ["اختر منتجاً أو بالتةً واحداً على الأقل من الثلاجات لإنشاء الفاتورة."]}},
            status=400,
        )

    grouped_by_prod: dict[int, list[dict]] = {}
    for row in raw_items:
        if not isinstance(row, dict):
            continue
        try:
            pid = int(row.get("product_id"))
        except (TypeError, ValueError):
            return JsonResponse(
                {"ok": False, "errors": {"__all__": ["أحد المنتجات المحددة غير صالح."]}},
                status=400,
            )
        grouped_by_prod.setdefault(pid, []).append(row)

    if not grouped_by_prod:
        return JsonResponse(
            {"ok": False, "errors": {"__all__": ["اختر منتجاً واحداً على الأقل من الثلاجات."]}},
            status=400,
        )

    auto_approve = request.POST.get("auto_approve") == "1"

    def _create_all():
        invoice = create_sales_invoice(**form.cleaned_data, created_by=request.user)
        _attach_initial_expense_from_post(request, invoice, user=request.user)
        added_count = 0
        for pid, rows in grouped_by_prod.items():
            if len(rows) == 1:
                r = rows[0]
                item_payload = {
                    "product": str(pid),
                    "stock_lot": str(r.get("stock_lot_id") or ""),
                    "storage_location": str(r.get("storage_location_id") or ""),
                    "quantity": str(r.get("quantity") or ""),
                    "unit_price": str(r.get("unit_price") if r.get("unit_price") not in (None, "") else "1"),
                    "discount_amount": str(r.get("discount_amount") if r.get("discount_amount") not in (None, "") else "0"),
                }
            else:
                lot_loc_pairs = {
                    (str(r.get("stock_lot_id") or ""), str(r.get("storage_location_id") or ""))
                    for r in rows
                }
                prices = {Decimal(str(r.get("unit_price") if r.get("unit_price") not in (None, "") else "1")) for r in rows}
                if len(prices) > 1:
                    raise SalesValidationError(
                        "تم اختيار أكثر من بالتة لنفس المنتج بأسعار وحدة مختلفة؛ يرجى توحيد السعر لتجميعهم في بند واحد."
                    )
                try:
                    total_qty = sum(Decimal(str(r.get("quantity") or "0")) for r in rows)
                    total_disc = sum(Decimal(str(r.get("discount_amount") or "0")) for r in rows)
                except Exception as exc:
                    raise SalesValidationError("صيغة الكمية أو الخصم غير صالحة لأحد البنود.") from exc
                first_pair = next(iter(lot_loc_pairs)) if len(lot_loc_pairs) == 1 else ("", "")
                item_payload = {
                    "product": str(pid),
                    "stock_lot": first_pair[0],
                    "storage_location": first_pair[1],
                    "quantity": str(total_qty),
                    "unit_price": str(next(iter(prices))),
                    "discount_amount": str(total_disc),
                }

            item_form = SalesInvoiceItemForm(item_payload, invoice=invoice)
            if not item_form.is_valid():
                f_errs = _json_form_errors(item_form)
                first_k, first_v = next(iter(f_errs.items()), ("__all__", ["بيانات البند غير صالحة."]))
                raise SalesValidationError(first_v[0] if first_k == "__all__" else f"{first_k}: {first_v[0]}")
            add_invoice_item(invoice, **item_form.cleaned_data, created_by=request.user)
            added_count += 1

        if auto_approve:
            approve_sales_invoice(invoice, approved_by=request.user)
        return invoice, added_count

    try:
        invoice, added_count = run_in_immediate_tx(_create_all)
    except SalesValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    status_txt = "واعتمادها وحجز الكميات بالثلاجة" if auto_approve else "وإضافة بنودها"
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم إنشاء الفاتورة {invoice.invoice_number} {status_txt} ({added_count} بند) للعميل '{invoice.customer.name}'.",
            "invoice_id": invoice.pk,
            "auto_approved": auto_approve,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_sales_item_add_api(request, pk):
    from sales.forms import SalesInvoiceItemForm
    from sales.models import SalesInvoiceItem
    from sales.services import SalesValidationError, add_invoice_item, update_invoice_item

    invoice = SalesInvoice.objects.select_related("currency").filter(pk=pk).first()
    if invoice is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["فاتورة البيع غير موجودة."]}}, status=404)

    form = SalesInvoiceItemForm(request.POST, invoice=invoice)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)

    cleaned = form.cleaned_data
    existing_item = SalesInvoiceItem.objects.filter(
        sales_invoice=invoice, product=cleaned["product"]
    ).first()
    merged = False
    try:
        if existing_item is not None and invoice.status == InvoiceStatus.DRAFT:
            new_price = Decimal(cleaned["unit_price"])
            if new_price != existing_item.unit_price:
                raise SalesValidationError(
                    "هذا المنتج موجود بالفعل على الفاتورة بسعر مختلف؛ يرجى إدخال نفس السعر لتجميعه في بند واحد.",
                    field="unit_price",
                )
            new_qty = (existing_item.quantity + Decimal(cleaned["quantity"])).quantize(Decimal("0.001"))
            new_disc = (existing_item.discount_amount + Decimal(cleaned["discount_amount"])).quantize(Decimal("0.0001"))
            same_lot = (
                existing_item.stock_lot_id == (cleaned["stock_lot"].pk if cleaned.get("stock_lot") else None)
                and existing_item.storage_location_id
                == (cleaned["storage_location"].pk if cleaned.get("storage_location") else None)
            )
            item = update_invoice_item(
                existing_item,
                product=cleaned["product"],
                quantity=new_qty,
                unit_price=existing_item.unit_price,
                discount_amount=new_disc,
                stock_lot=cleaned.get("stock_lot") if same_lot else None,
                storage_location=cleaned.get("storage_location") if same_lot else None,
            )
            merged = True
        else:
            item = add_invoice_item(invoice, **cleaned, created_by=request.user)
    except SalesValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    msg = (
        f"تم تجميع {cleaned['quantity']} كجم من {item.product.code} في بند واحد مجمع (الإجمالي: {item.quantity} كجم) على الفاتورة {invoice.invoice_number}."
        if merged
        else f"تمت إضافة {item.quantity} كجم من {item.product.code} إلى الفاتورة {invoice.invoice_number}."
    )
    return JsonResponse(
        {
            "ok": True,
            "message": msg,
            "invoice_id": invoice.pk,
            "merged": merged,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_sales_expense_add_api(request, pk):
    from core.db import run_in_immediate_tx
    from sales.forms import SalesAdditionalExpenseForm
    from sales.models import InvoiceStatus
    from sales.services import (
        SalesValidationError,
        add_invoice_expense,
        approve_sales_invoice,
        get_invoice_net_dispatched,
    )

    invoice = SalesInvoice.objects.select_related("currency").filter(pk=pk).first()
    if invoice is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["فاتورة البيع غير موجودة."]}}, status=404)

    form = SalesAdditionalExpenseForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)
    try:
        def _tx():
            was_approved = invoice.status == InvoiceStatus.APPROVED
            if was_approved:
                if get_invoice_net_dispatched(invoice) > Decimal("0.000"):
                    raise SalesValidationError("لا يمكن إضافة مصروف بعد بدء صرف المنتجات من الفاتورة.")
                invoice.status = InvoiceStatus.DRAFT
                invoice.save(update_fields=["status"])
            exp_obj = add_invoice_expense(invoice, **form.cleaned_data, created_by=request.user)
            if was_approved:
                approve_sales_invoice(invoice, approved_by=request.user)
            return exp_obj

        exp = run_in_immediate_tx(_tx)
    except SalesValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تمت إضافة مصروف '{exp.expense_type.name_ar}' بقيمة {exp.line_total} على الفاتورة {invoice.invoice_number}.",
            "invoice_id": invoice.pk,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_sales_invoice_update_meta_api(request, pk):
    from core.db import run_in_immediate_tx
    from sales.models import DeliveryTerm, InvoiceStatus, PaymentType
    from sales.services import (
        SalesValidationError,
        approve_sales_invoice,
        get_invoice_net_dispatched,
        update_sales_invoice,
    )

    invoice = SalesInvoice.objects.select_related("customer", "currency").filter(pk=pk).first()
    if invoice is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["فاتورة البيع غير موجودة."]}}, status=404)
    if invoice.status == InvoiceStatus.CANCELLED:
        return JsonResponse({"ok": False, "errors": {"__all__": ["لا يمكن تعديل فاتورة ملغاة."]}}, status=400)

    dest = (request.POST.get("destination_country") or "").strip()
    container = (request.POST.get("container_number") or "").strip()
    incoterm = (request.POST.get("incoterm") or "").strip()
    sale_type = (request.POST.get("sale_type") or invoice.sale_type).strip()
    if sale_type not in ("LOCAL", "EXPORT"):
        sale_type = invoice.sale_type
    pay_type = (request.POST.get("payment_type") or invoice.payment_type).strip()
    if pay_type not in (PaymentType.CREDIT, PaymentType.PAID):
        pay_type = invoice.payment_type
    raw_paid = (request.POST.get("paid_amount") or "").strip()
    try:
        paid_amt = Decimal(raw_paid) if raw_paid != "" else invoice.paid_amount
    except Exception:
        paid_amt = invoice.paid_amount
    notes = (request.POST.get("notes") or "").strip()
    term_ids = [int(t) for t in request.POST.getlist("delivery_terms") if str(t).isdigit()]
    terms_qs = DeliveryTerm.objects.filter(pk__in=term_ids, is_active=True)

    try:
        def _tx():
            was_approved = invoice.status == InvoiceStatus.APPROVED
            if was_approved:
                if get_invoice_net_dispatched(invoice) > Decimal("0.000"):
                    raise SalesValidationError("لا يمكن تعديل بيانات الفاتورة بعد بدء الصرف من الثلاجات.")
                invoice.status = InvoiceStatus.DRAFT
                invoice.save(update_fields=["status"])
            update_sales_invoice(
                invoice,
                invoice_number=invoice.invoice_number,
                customer=invoice.customer,
                currency=invoice.currency,
                sale_type=sale_type,
                invoice_date=invoice.invoice_date,
                due_date=invoice.due_date,
                exchange_rate=invoice.exchange_rate,
                payment_type=pay_type,
                paid_amount=paid_amt,
                destination_country=dest,
                container_number=container,
                incoterm=incoterm,
                delivery_terms=terms_qs,
                notes=notes,
            )
            if was_approved:
                approve_sales_invoice(invoice, approved_by=request.user)

        run_in_immediate_tx(_tx)
    except SalesValidationError as exc:
        return JsonResponse({"ok": False, "errors": {exc.field or "__all__": [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"💾 تم تحديث بيانات الفاتورة {invoice.invoice_number} بنجاح.",
            "invoice_id": invoice.pk,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_sales_invoice_approve_api(request, pk):
    from sales.services import SalesValidationError, approve_sales_invoice

    invoice = SalesInvoice.objects.filter(pk=pk).first()
    if invoice is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["فاتورة البيع غير موجودة."]}}, status=404)
    try:
        approved = approve_sales_invoice(invoice, approved_by=request.user)
    except SalesValidationError as exc:
        field_key = _arabic_field_label(exc.field)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم اعتماد الفاتورة {approved.invoice_number} وتمييز كمياتها كمحجوزة داخل الفريزرات.",
            "invoice_id": approved.pk,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_sales_invoice_cancel_api(request, pk):
    from sales.services import SalesValidationError, cancel_sales_invoice

    invoice = SalesInvoice.objects.filter(pk=pk).first()
    if invoice is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["فاتورة البيع غير موجودة."]}}, status=404)
    try:
        cancelled = cancel_sales_invoice(invoice, notes=request.POST.get("notes"))
    except SalesValidationError as exc:
        field_key = _arabic_field_label(exc.field)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم إلغاء الفاتورة {cancelled.invoice_number} وفك أي حجز مرتبط بها.",
            "invoice_id": cancelled.pk,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_sales_payment_api(request, pk):
    from sales.forms import SalesInvoicePaymentForm
    from sales.services import SalesValidationError, update_invoice_payment

    invoice = SalesInvoice.objects.filter(pk=pk).first()
    if invoice is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["فاتورة البيع غير موجودة."]}}, status=404)

    form = SalesInvoicePaymentForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)
    try:
        updated = update_invoice_payment(
            invoice,
            payment_type=form.cleaned_data["payment_type"],
            paid_amount=form.cleaned_data.get("paid_amount"),
        )
    except SalesValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": (
                f"تم تحديث سداد فاتورة {updated.invoice_number} ({updated.get_payment_type_display()}) "
                f"— المسدد: {updated.paid_amount} والمتبقي: {updated.remaining_amount}."
            ),
            "invoice_id": updated.pk,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_sales_dispatch_api(request, pk):
    from sales.forms import SalesItemDispatchForm

    item = (
        SalesInvoiceItem.objects.select_related("sales_invoice", "product")
        .filter(pk=pk)
        .first()
    )
    if item is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["بند الفاتورة غير موجود."]}}, status=404)

    form = SalesItemDispatchForm(request.POST, invoice_item=item)
    if not form.is_valid():
        return JsonResponse({"ok": False, "errors": _json_form_errors(form)}, status=400)
    try:
        movement = post_sale_issue(
            stock_lot=form.cleaned_data["stock_lot"],
            from_location=form.cleaned_data["from_location"],
            sales_invoice_item=item,
            quantity=form.cleaned_data["quantity"],
            occurred_at=form.cleaned_data.get("occurred_at"),
            notes=form.cleaned_data.get("notes"),
            performed_by=request.user,
        )
    except InventoryValidationError as exc:
        field_key = _arabic_field_label(exc.field, form=form)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": (
                f"تم صرف {movement.quantity} كجم من {movement.from_location.code} "
                f"لصالح فاتورة {item.sales_invoice.invoice_number}."
            ),
            "invoice_id": item.sales_invoice_id,
            "dispatch": {
                "lot_code": movement.stock_lot.lot_code,
                "quantity_kg": str(movement.quantity),
                "from_id": movement.from_location_id,
                "from_code": movement.from_location.code,
                "invoice_number": item.sales_invoice.invoice_number,
            },
            "state": state,
        }
    )


@manager_required
def cold_storage_3d_analytics_period_api(request):
    from core.reports_service import compute_period_analytics

    mode = (request.GET.get("mode") or "day").strip().lower()
    raw_date = (request.GET.get("date") or "").strip()
    ref_date = parse_date(raw_date) if raw_date else None
    stats = compute_period_analytics(mode, ref_date=ref_date)
    return JsonResponse({"ok": True, "stats": stats})


@manager_required
@require_POST
def cold_storage_3d_report_create_api(request):
    from core.reports_service import ReportValidationError, create_scheduled_report

    raw_dt = (request.POST.get("next_run_at_iso") or request.POST.get("next_run_at") or "").strip()
    parsed_dt = parse_datetime(raw_dt)
    if parsed_dt is None and raw_dt:
        from datetime import datetime
        for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed_dt = datetime.strptime(raw_dt, fmt)
                break
            except ValueError:
                continue

    target_user_ids = [uid.strip() for uid in request.POST.getlist("target_users") if uid and uid.strip()]
    try:
        rep = create_scheduled_report(
            title=request.POST.get("title", ""),
            report_scope=request.POST.get("report_scope", ""),
            report_category=request.POST.get("report_category", ""),
            next_run_at=parsed_dt,
            notes=request.POST.get("notes", ""),
            target_user_ids=target_user_ids,
            created_by=request.user,
        )
    except ReportValidationError as exc:
        field_key = _arabic_field_label(exc.field)
        return JsonResponse({"ok": False, "errors": {field_key: [exc.message]}}, status=400)

    state = _build_cold_storage_3d_payload(user=request.user)
    targets_names = "، ".join(
        (getattr(u, "full_name", "") or u.username) for u in rep.target_users.all()
    ) or "جميع المستخدمين"
    return JsonResponse(
        {
            "ok": True,
            "message": f"تمت جدولة التقرير المستقبلي '{rep.title}' بنجاح (يُعرض لـ: {targets_names}).",
            "report_id": rep.pk,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_report_run_now_api(request, pk):
    from core.models import ScheduledReport
    from core.reports_service import trigger_scheduled_report_now

    report = ScheduledReport.objects.filter(pk=pk).first()
    if report is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["التقرير المجدول غير موجود."]}}, status=404)
    notif = trigger_scheduled_report_now(report)
    state = _build_cold_storage_3d_payload(user=request.user)
    target_ids = list(notif.target_users.values_list("pk", flat=True))
    is_visible_to_sender = (not target_ids) or (request.user.pk in target_ids)
    delivered_item = None
    if is_visible_to_sender:
        delivered_item = {
            "id": notif.pk,
            "title": notif.title,
            "summary_text": notif.summary_text,
            "triggered_at": timezone.localtime(notif.triggered_at).strftime("%Y-%m-%d %H:%M"),
        }
        newly_list = list(state.get("newly_triggered_reports") or [])
        if not any(x.get("id") == notif.pk for x in newly_list):
            newly_list.insert(0, delivered_item)
            state["newly_triggered_reports"] = newly_list
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم إصدار إشعار التقرير: {notif.title}",
            "notification_id": notif.pk,
            "delivered_notification": delivered_item,
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_report_toggle_api(request, pk):
    from core.models import ScheduledReport
    from core.reports_service import toggle_scheduled_report_active

    report = ScheduledReport.objects.filter(pk=pk).first()
    if report is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["التقرير المجدول غير موجود."]}}, status=404)
    rep = toggle_scheduled_report_active(report)
    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"تم {'تفعيل' if rep.is_active else 'إيقاف'} التقرير '{rep.title}'.",
            "state": state,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_report_delete_api(request, pk):
    from core.models import ScheduledReport
    from core.reports_service import delete_scheduled_report

    report = ScheduledReport.objects.filter(pk=pk).first()
    if report is None:
        return JsonResponse({"ok": False, "errors": {"__all__": ["التقرير المجدول غير موجود."]}}, status=404)
    delete_scheduled_report(report)
    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse({"ok": True, "message": "تم حذف جدول التقرير.", "state": state})


@manager_required
def cold_storage_3d_reports_check_api(request):
    scheduled_reports, notifications, unread_count, newly_triggered = _serialize_reports_payload(user=request.user)
    return JsonResponse(
        {
            "ok": True,
            "unread_count": unread_count,
            "newly_triggered": newly_triggered,
            "scheduled_reports": scheduled_reports,
            "report_notifications": notifications,
        }
    )


@manager_required
@require_POST
def cold_storage_3d_notification_read_api(request):
    from core.reports_service import mark_report_notification_read

    raw_id = (request.POST.get("notification_id") or "").strip()
    notif_id = int(raw_id) if raw_id.isdigit() else None
    mark_report_notification_read(notif_id, user=request.user)
    state = _build_cold_storage_3d_payload(user=request.user)
    return JsonResponse({"ok": True, "message": "تم تعليم الإشعار كمقروء.", "state": state})

