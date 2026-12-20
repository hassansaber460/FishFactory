from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Count, DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce, Round
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.generic import DetailView, ListView, TemplateView

from catalog.models import FishSpecies
from core.auth import ManagerRequiredMixin, manager_required
from inventory.models import ProductionBatchInput, ProductionBatchStatus
from parties.models import Supplier
from receiving.forms import (
    QualityInspectionForm,
    QualityInspectionItemForm,
    ReceivingBatchForm,
)
from receiving.models import (
    QualityInspection,
    QualityInspectionItem,
    ReceivingBatch,
    ReceivingBatchStatus,
)
from receiving.services import (
    ReceivingProtectedError,
    ReceivingValidationError,
    complete_receiving_batch,
    create_inspection_item,
    create_quality_inspection,
    create_receiving_batch,
    delete_inspection_item,
    delete_quality_inspection,
    delete_receiving_batch,
    get_item_consumed_quantity,
    get_receiving_batch_completion_blockers,
    is_batch_consumed_in_production,
    is_inspection_consumed_in_production,
    update_inspection_item,
    update_quality_inspection,
    update_receiving_batch,
)

PAGE_SIZE = 20


def _build_querystring_without_page(request):
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


def _annotate_items_with_availability(qs):
    consumed_subquery = (
        ProductionBatchInput.objects.filter(quality_inspection_item_id=OuterRef("pk"))
        .exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
        .values("quality_inspection_item_id")
        .annotate(total=Sum("quantity_used"))
        .values("total")[:1]
    )
    zero_dec = Value(Decimal("0.000"), output_field=DecimalField(max_digits=14, decimal_places=3))
    return qs.annotate(
        consumed_qty=Coalesce(Subquery(consumed_subquery), zero_dec)
    ).annotate(
        available_qty=Round(F("accepted_quantity") - F("consumed_qty"), 3)
    )


def _add_service_error(form, exc):
    target_field = exc.field if getattr(exc, "field", None) in form.fields else None
    form.add_error(target_field, exc.message)


class ReceivingListMixin(ManagerRequiredMixin):
    paginate_by = PAGE_SIZE

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_querystring"] = _build_querystring_without_page(self.request)
        context["q"] = (self.request.GET.get("q") or "").strip()
        return context


class ReceivingDashboardView(ManagerRequiredMixin, TemplateView):
    template_name = "receiving/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        item_totals = QualityInspectionItem.objects.aggregate(
            total_received=Sum("received_quantity"),
        )
        completed_totals = QualityInspectionItem.objects.filter(
            quality_inspection__receiving_batch__status=ReceivingBatchStatus.COMPLETED
        ).aggregate(
            completed_accepted=Sum("accepted_quantity"),
        )
        total_received = item_totals["total_received"] or Decimal("0.000")
        total_accepted = completed_totals["completed_accepted"] or Decimal("0.000")
        total_consumed = (
            ProductionBatchInput.objects.exclude(
                production_batch__status=ProductionBatchStatus.CANCELLED
            ).aggregate(total=Sum("quantity_used"))["total"]
            or Decimal("0.000")
        )
        context.update(
            {
                "batches_count": ReceivingBatch.objects.count(),
                "completed_batches_count": ReceivingBatch.objects.filter(
                    status=ReceivingBatchStatus.COMPLETED
                ).count(),
                "in_progress_batches_count": ReceivingBatch.objects.filter(
                    status=ReceivingBatchStatus.IN_PROGRESS
                ).count(),
                "inspections_count": QualityInspection.objects.count(),
                "items_count": QualityInspectionItem.objects.count(),
                "total_received": total_received,
                "total_accepted": total_accepted,
                "total_consumed": total_consumed,
                "total_available": total_accepted - total_consumed,
            }
        )
        return context


# ---------------------------------------------------------------------------
# ReceivingBatch
# ---------------------------------------------------------------------------
class ReceivingBatchListView(ReceivingListMixin, ListView):
    model = ReceivingBatch
    template_name = "receiving/batch_list.html"
    context_object_name = "batches"

    def get_queryset(self):
        qs = (
            ReceivingBatch.objects.select_related("supplier", "created_by", "completed_by", "receiving_invoice")
            .prefetch_related(
                "quality_inspections",
                "quality_inspections__items__production_inputs__production_batch",
            )
            .annotate(
                inspections_count=Count("quality_inspections", distinct=True),
                items_count=Count("quality_inspections__items", distinct=True),
            )
            .order_by("-received_at", "-id")
        )
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(batch_code__icontains=q)
                | Q(vehicle_number__icontains=q)
                | Q(supplier__name__icontains=q)
            )
        status_val = (self.request.GET.get("status") or "").strip()
        if status_val in ReceivingBatchStatus.values:
            qs = qs.filter(status=status_val)
        supplier_id = self.request.GET.get("supplier")
        if supplier_id and supplier_id.isdigit():
            qs = qs.filter(supplier_id=int(supplier_id))
        date_from = parse_date(self.request.GET.get("date_from") or "")
        date_to = parse_date(self.request.GET.get("date_to") or "")
        if date_from:
            qs = qs.filter(received_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(received_at__date__lte=date_to)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        for b in context.get("batches", []):
            qis = list(b.quality_inspections.all())
            prod_map = {}
            for qi in qis:
                for it in qi.items.all():
                    for pi in it.production_inputs.all():
                        if pi.production_batch_id:
                            prod_map[pi.production_batch_id] = pi.production_batch
            b.tracked_inspections = qis
            b.tracked_productions = list(prod_map.values())
        context["supplier_options"] = Supplier.objects.order_by("source_type", "name")
        context["status_choices"] = ReceivingBatchStatus.choices
        context["selected_status"] = self.request.GET.get("status", "")
        context["selected_supplier"] = self.request.GET.get("supplier", "")
        context["date_from"] = self.request.GET.get("date_from", "")
        context["date_to"] = self.request.GET.get("date_to", "")
        return context


class ReceivingBatchDetailView(ManagerRequiredMixin, DetailView):
    model = ReceivingBatch
    template_name = "receiving/batch_detail.html"
    context_object_name = "batch"

    def get_queryset(self):
        return ReceivingBatch.objects.select_related("supplier", "created_by", "completed_by")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        inspections = list(
            self.object.quality_inspections.select_related("inspected_by")
            .annotate(items_count=Count("items"))
            .order_by("-inspection_date", "-id")
        )
        items_qs = _annotate_items_with_availability(
            QualityInspectionItem.objects.filter(quality_inspection__receiving_batch=self.object)
            .select_related("fish_species", "quality_inspection")
            .order_by("quality_inspection_id", "fish_species__name_ar")
        )
        items = list(items_qs)
        total_received = sum((i.received_quantity for i in items), Decimal("0.000"))
        total_accepted = sum((i.accepted_quantity for i in items), Decimal("0.000"))
        total_consumed = sum((i.consumed_qty for i in items), Decimal("0.000"))
        total_available = sum((i.available_qty for i in items), Decimal("0.000"))
        has_empty_inspection = any(insp.items_count == 0 for insp in inspections)
        is_completed = self.object.status == ReceivingBatchStatus.COMPLETED
        completion_blockers = (
            [] if is_completed else get_receiving_batch_completion_blockers(self.object)
        )
        context.update(
            {
                "inspections": inspections,
                "items": items,
                "tracked_productions": list(
                    {
                        pi.production_batch_id: pi.production_batch
                        for it in items
                        for pi in it.production_inputs.select_related("production_batch")
                        if pi.production_batch_id
                    }.values()
                ),
                "is_consumed": is_batch_consumed_in_production(self.object),
                "is_completed": is_completed,
                "completion_blockers": completion_blockers,
                "can_complete": not is_completed and not completion_blockers,
                "has_empty_inspection": has_empty_inspection,
                "total_received": total_received,
                "total_accepted": total_accepted,
                "total_rejected": sum((i.rejected_quantity for i in items), Decimal("0.000")),
                "total_waste": sum((i.waste_quantity for i in items), Decimal("0.000")),
                "total_consumed": total_consumed,
                "total_available": total_available,
            }
        )
        return context


@manager_required
def receiving_batch_create_view(request):
    preselected_supplier = None
    if (request.GET.get("supplier") or "").isdigit():
        preselected_supplier = Supplier.objects.filter(
            pk=int(request.GET["supplier"]),
            is_active=True,
        ).first()

    if request.method == "POST":
        initial = {"supplier": preselected_supplier} if preselected_supplier is not None else None
        form = ReceivingBatchForm(
            request.POST,
            initial=initial,
            locked_supplier=preselected_supplier,
        )
        if form.is_valid():
            cd = dict(form.cleaned_data)
            box_count = cd.pop("box_count", 0) or 0
            box_weight_kg = cd.pop("box_weight_kg", None) or Decimal("55.000")
            try:
                batch = create_receiving_batch(
                    **cd,
                    created_by=request.user,
                )
            except ReceivingValidationError as exc:
                _add_service_error(form, exc)
            else:
                batch.box_count = box_count
                batch.box_weight_kg = box_weight_kg
                batch.received_weight_kg = (Decimal(box_count) * box_weight_kg).quantize(Decimal("0.001"))
                batch.save(update_fields=["box_count", "box_weight_kg", "received_weight_kg"])
                messages.success(request, "تم تسجيل الكمية المستلمة بنجاح.")
                return redirect("receiving:batch_list")
    else:
        initial = {"received_at": timezone.localtime().strftime("%Y-%m-%dT%H:%M")}
        if preselected_supplier is not None:
            initial["supplier"] = preselected_supplier
        form = ReceivingBatchForm(initial=initial, locked_supplier=preselected_supplier)
    return render(request, "receiving/batch_form.html", {"form": form, "is_create": True})


@manager_required
def receiving_batch_update_view(request, pk):
    batch = get_object_or_404(ReceivingBatch, pk=pk)
    if is_batch_consumed_in_production(batch):
        messages.error(request, "لا يمكن تعديل الكمية المستلمة بعد استهلاك أحد بنود فحصها في الإنتاج.")
        return redirect("receiving:batch_detail", pk=batch.pk)

    if request.method == "POST":
        form = ReceivingBatchForm(request.POST, instance=batch)
        if form.is_valid():
            cd = dict(form.cleaned_data)
            box_count = cd.pop("box_count", 0) or 0
            box_weight_kg = cd.pop("box_weight_kg", None) or Decimal("55.000")
            try:
                update_receiving_batch(batch, **cd)
            except ReceivingValidationError as exc:
                _add_service_error(form, exc)
            else:
                batch.box_count = box_count
                batch.box_weight_kg = box_weight_kg
                batch.received_weight_kg = (Decimal(box_count) * box_weight_kg).quantize(Decimal("0.001"))
                batch.save(update_fields=["box_count", "box_weight_kg", "received_weight_kg"])
                messages.success(request, "تم تحديث الكمية المستلمة بنجاح.")
                return redirect("receiving:batch_list")
    else:
        form = ReceivingBatchForm(instance=batch)
    return render(
        request,
        "receiving/batch_form.html",
        {"form": form, "batch": batch, "is_create": False},
    )


@manager_required
def receiving_batch_delete_view(request, pk):
    from django.db import transaction
    from receiving.models import QualityInspectionItem

    batch = get_object_or_404(ReceivingBatch.objects.select_related("supplier"), pk=pk)
    is_consumed = is_batch_consumed_in_production(batch)
    inspections = list(batch.quality_inspections.all())
    if request.method == "POST":
        if is_consumed:
            messages.error(request, "لا يمكن حذف هذه الكمية المستلمة لأنها مستخدمة بالفعل في دفعة إنتاج.")
            return redirect("receiving:batch_detail", pk=batch.pk)
        with transaction.atomic():
            QualityInspectionItem.objects.filter(quality_inspection__receiving_batch=batch).delete()
            batch.quality_inspections.all().delete()
            if hasattr(batch, "receiving_invoice") and batch.receiving_invoice is not None:
                batch.receiving_invoice.delete()
            batch.delete()
        messages.warning(
            request,
            f"تم حذف الكمية المستلمة ({batch.batch_code}) وجميع سجلات الجودة المرتبطة بها من الاستلام والجودة.",
        )
        return redirect("receiving:batch_list")

    return render(
        request,
        "receiving/batch_confirm_delete.html",
        {
            "batch": batch,
            "is_referenced": bool(inspections),
            "inspections": inspections,
            "is_consumed": is_consumed,
        },
    )


@manager_required
def receiving_batch_complete_view(request, pk):
    batch = get_object_or_404(
        ReceivingBatch.objects.select_related("supplier", "completed_by"),
        pk=pk,
    )
    if batch.status == ReceivingBatchStatus.COMPLETED:
        messages.info(request, "دفعة الاستلام مكتملة بالفعل.")
        return redirect("receiving:batch_detail", pk=batch.pk)

    if request.method == "POST":
        try:
            completed = complete_receiving_batch(batch, completed_by=request.user)
        except ReceivingValidationError as exc:
            messages.error(request, exc.message)
            return redirect("receiving:batch_detail", pk=batch.pk)
        messages.success(
            request,
            f"تم إتمام دفعة الاستلام '{completed.batch_code}' بنجاح وأصبحت بنودها المقبولة متاحة للإنتاج.",
        )
        return redirect("receiving:batch_detail", pk=completed.pk)

    inspections = list(
        batch.quality_inspections.select_related("inspected_by")
        .annotate(items_count=Count("items"))
        .order_by("pk")
    )
    items = list(
        QualityInspectionItem.objects.filter(quality_inspection__receiving_batch=batch)
        .select_related("fish_species", "quality_inspection")
        .order_by("quality_inspection_id", "fish_species__name_ar")
    )
    completion_blockers = get_receiving_batch_completion_blockers(batch)
    return render(
        request,
        "receiving/batch_confirm_complete.html",
        {
            "batch": batch,
            "inspections": inspections,
            "items": items,
            "completion_blockers": completion_blockers,
            "can_complete": not completion_blockers,
            "total_received": sum((i.received_quantity for i in items), Decimal("0.000")),
            "total_accepted": sum((i.accepted_quantity for i in items), Decimal("0.000")),
            "total_rejected": sum((i.rejected_quantity for i in items), Decimal("0.000")),
            "total_waste": sum((i.waste_quantity for i in items), Decimal("0.000")),
        },
    )


# ---------------------------------------------------------------------------
# QualityInspection
# ---------------------------------------------------------------------------
class QualityInspectionListView(ReceivingListMixin, ListView):
    model = QualityInspection
    template_name = "receiving/inspection_list.html"
    context_object_name = "inspections"

    def get_queryset(self):
        qs = (
            QualityInspection.objects.select_related(
                "receiving_batch", "receiving_batch__supplier", "inspected_by"
            )
            .annotate(items_count=Count("items"))
            .order_by("-inspection_date", "-id")
        )
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(receiving_batch__batch_code__icontains=q)
                | Q(receiving_batch__supplier__name__icontains=q)
                | Q(notes__icontains=q)
            )
        batch_id = self.request.GET.get("receiving_batch")
        if batch_id and batch_id.isdigit():
            qs = qs.filter(receiving_batch_id=int(batch_id))
        user_id = self.request.GET.get("inspected_by")
        if user_id and user_id.isdigit():
            qs = qs.filter(inspected_by_id=int(user_id))
        date_from = parse_date(self.request.GET.get("date_from") or "")
        date_to = parse_date(self.request.GET.get("date_to") or "")
        if date_from:
            qs = qs.filter(inspection_date__date__gte=date_from)
        if date_to:
            qs = qs.filter(inspection_date__date__lte=date_to)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["batch_options"] = ReceivingBatch.objects.order_by("-received_at")
        context["user_options"] = get_user_model().objects.order_by("username")
        context["selected_batch"] = self.request.GET.get("receiving_batch", "")
        context["selected_user"] = self.request.GET.get("inspected_by", "")
        context["date_from"] = self.request.GET.get("date_from", "")
        context["date_to"] = self.request.GET.get("date_to", "")
        return context


class QualityInspectionDetailView(ManagerRequiredMixin, DetailView):
    model = QualityInspection
    template_name = "receiving/inspection_detail.html"
    context_object_name = "inspection"

    def get_queryset(self):
        return QualityInspection.objects.select_related(
            "receiving_batch", "receiving_batch__supplier", "inspected_by", "created_by"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        items = list(
            _annotate_items_with_availability(
                self.object.items.select_related("fish_species").order_by("fish_species__name_ar")
            )
        )
        context.update(
            {
                "items": items,
                "is_consumed": is_inspection_consumed_in_production(self.object),
                "total_received": sum((i.received_quantity for i in items), Decimal("0.000")),
                "total_accepted": sum((i.accepted_quantity for i in items), Decimal("0.000")),
                "total_consumed": sum((i.consumed_qty for i in items), Decimal("0.000")),
                "total_available": sum((i.available_qty for i in items), Decimal("0.000")),
            }
        )
        return context


@manager_required
def quality_inspection_create_view(request, batch_pk=None):
    preselected_batch = None
    if batch_pk is not None:
        preselected_batch = get_object_or_404(ReceivingBatch, pk=batch_pk)
    elif (request.GET.get("receiving_batch") or "").isdigit():
        preselected_batch = ReceivingBatch.objects.filter(
            pk=int(request.GET["receiving_batch"])
        ).first()

    if preselected_batch is not None and preselected_batch.status != ReceivingBatchStatus.IN_PROGRESS:
        messages.error(request, "لا يمكن إضافة فحص جودة لدفعة استلام مكتملة.")
        return redirect("receiving:batch_detail", pk=preselected_batch.pk)

    if request.method == "POST":
        initial = {"receiving_batch": preselected_batch} if preselected_batch is not None else None
        form = QualityInspectionForm(
            request.POST,
            initial=initial,
            locked_batch=preselected_batch,
        )
        if form.is_valid():
            try:
                inspection = create_quality_inspection(
                    **form.cleaned_data,
                    created_by=request.user,
                )
            except ReceivingValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم تسجيل فحص الجودة بنجاح.")
                return redirect("receiving:inspection_detail", pk=inspection.pk)
    else:
        initial = {
            "inspection_date": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
            "inspected_by": request.user,
        }
        if preselected_batch is not None:
            initial["receiving_batch"] = preselected_batch
        form = QualityInspectionForm(initial=initial, locked_batch=preselected_batch)

    return render(
        request,
        "receiving/inspection_form.html",
        {"form": form, "is_create": True, "preselected_batch": preselected_batch},
    )


@manager_required
def quality_inspection_update_view(request, pk):
    inspection = get_object_or_404(QualityInspection.objects.select_related("receiving_batch"), pk=pk)
    if inspection.receiving_batch.status != ReceivingBatchStatus.IN_PROGRESS:
        messages.error(request, "لا يمكن تعديل فحص جودة تابع لدفعة استلام مكتملة.")
        return redirect("receiving:inspection_detail", pk=inspection.pk)
    if is_inspection_consumed_in_production(inspection):
        messages.error(request, "لا يمكن تعديل فحص الجودة بعد استهلاك أحد بنوده في الإنتاج.")
        return redirect("receiving:inspection_detail", pk=inspection.pk)

    if request.method == "POST":
        form = QualityInspectionForm(request.POST, instance=inspection)
        if form.is_valid():
            try:
                update_quality_inspection(inspection, **form.cleaned_data)
            except ReceivingValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم تحديث فحص الجودة بنجاح.")
                return redirect("receiving:inspection_detail", pk=inspection.pk)
    else:
        form = QualityInspectionForm(instance=inspection)
    return render(
        request,
        "receiving/inspection_form.html",
        {"form": form, "inspection": inspection, "is_create": False},
    )


@manager_required
def quality_inspection_delete_view(request, pk):
    inspection = get_object_or_404(
        QualityInspection.objects.select_related("receiving_batch"), pk=pk
    )
    is_referenced = inspection.items.exists()
    is_batch_completed = inspection.receiving_batch.status == ReceivingBatchStatus.COMPLETED
    if request.method == "POST":
        try:
            delete_quality_inspection(inspection)
        except ReceivingProtectedError as exc:
            messages.error(request, str(exc))
            return redirect("receiving:inspection_detail", pk=inspection.pk)
        messages.success(request, "تم حذف فحص الجودة بنجاح.")
        return redirect("receiving:batch_detail", pk=inspection.receiving_batch_id)

    return render(
        request,
        "receiving/inspection_confirm_delete.html",
        {
            "inspection": inspection,
            "is_referenced": is_referenced,
            "is_batch_completed": is_batch_completed,
        },
    )


# ---------------------------------------------------------------------------
# QualityInspectionItem
# ---------------------------------------------------------------------------
class QualityInspectionItemListView(ReceivingListMixin, ListView):
    model = QualityInspectionItem
    template_name = "receiving/item_list.html"
    context_object_name = "items"

    def get_queryset(self):
        qs = _annotate_items_with_availability(
            QualityInspectionItem.objects.select_related(
                "quality_inspection",
                "quality_inspection__receiving_batch",
                "quality_inspection__receiving_batch__supplier",
                "fish_species",
            ).order_by("-quality_inspection__inspection_date", "-id")
        )
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(quality_inspection__receiving_batch__batch_code__icontains=q)
                | Q(fish_species__name_ar__icontains=q)
                | Q(fish_species__code__icontains=q)
                | Q(rejection_reason__icontains=q)
            )
        inspection_id = self.request.GET.get("quality_inspection")
        if inspection_id and inspection_id.isdigit():
            qs = qs.filter(quality_inspection_id=int(inspection_id))
        species_id = self.request.GET.get("fish_species")
        if species_id and species_id.isdigit():
            qs = qs.filter(fish_species_id=int(species_id))
        if self.request.GET.get("available_only") == "1":
            qs = qs.filter(
                quality_inspection__receiving_batch__status=ReceivingBatchStatus.COMPLETED,
                accepted_quantity__gt=Decimal("0.000"),
                available_qty__gt=Decimal("0.000"),
            )
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["inspection_options"] = QualityInspection.objects.select_related(
            "receiving_batch"
        ).order_by("-inspection_date")
        context["species_options"] = FishSpecies.objects.order_by("name_ar")
        context["selected_inspection"] = self.request.GET.get("quality_inspection", "")
        context["selected_species"] = self.request.GET.get("fish_species", "")
        context["available_only"] = self.request.GET.get("available_only", "")
        return context


class QualityInspectionItemDetailView(ManagerRequiredMixin, DetailView):
    model = QualityInspectionItem
    template_name = "receiving/item_detail.html"
    context_object_name = "item"

    def get_queryset(self):
        return QualityInspectionItem.objects.select_related(
            "quality_inspection",
            "quality_inspection__receiving_batch",
            "quality_inspection__receiving_batch__supplier",
            "fish_species",
            "created_by",
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        consumed_qty = get_item_consumed_quantity(self.object)
        available_qty = self.object.accepted_quantity - consumed_qty
        production_inputs = list(
            self.object.production_inputs.select_related(
                "production_batch", "production_batch__freezing_location"
            ).order_by("-id")
        )
        context.update(
            {
                "consumed_qty": consumed_qty,
                "available_qty": available_qty,
                "production_inputs": production_inputs,
            }
        )
        return context


@manager_required
def inspection_item_create_view(request, inspection_pk=None):
    preselected_inspection = None
    if inspection_pk is not None:
        preselected_inspection = get_object_or_404(
            QualityInspection.objects.select_related("receiving_batch"), pk=inspection_pk
        )
    elif (request.GET.get("quality_inspection") or "").isdigit():
        preselected_inspection = (
            QualityInspection.objects.select_related("receiving_batch")
            .filter(pk=int(request.GET["quality_inspection"]))
            .first()
        )

    if (
        preselected_inspection is not None
        and preselected_inspection.receiving_batch.status != ReceivingBatchStatus.IN_PROGRESS
    ):
        messages.error(request, "لا يمكن إضافة بنود فحص إلى دفعة استلام مكتملة.")
        return redirect("receiving:inspection_detail", pk=preselected_inspection.pk)

    if request.method == "POST":
        initial = (
            {"quality_inspection": preselected_inspection}
            if preselected_inspection is not None
            else None
        )
        form = QualityInspectionItemForm(
            request.POST,
            initial=initial,
            locked_inspection=preselected_inspection,
        )
        if form.is_valid():
            try:
                item = create_inspection_item(
                    **form.cleaned_data,
                    created_by=request.user,
                )
            except ReceivingValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم تسجيل بند فحص الجودة بنجاح.")
                return redirect("receiving:inspection_detail", pk=item.quality_inspection_id)
    else:
        initial = {}
        if preselected_inspection is not None:
            initial["quality_inspection"] = preselected_inspection
        form = QualityInspectionItemForm(
            initial=initial, locked_inspection=preselected_inspection
        )

    return render(
        request,
        "receiving/item_form.html",
        {
            "form": form,
            "is_create": True,
            "preselected_inspection": preselected_inspection,
        },
    )


@manager_required
def inspection_item_update_view(request, pk):
    item = get_object_or_404(
        QualityInspectionItem.objects.select_related(
            "quality_inspection", "quality_inspection__receiving_batch", "fish_species"
        ),
        pk=pk,
    )
    if item.quality_inspection.receiving_batch.status != ReceivingBatchStatus.IN_PROGRESS:
        messages.error(request, "لا يمكن تعديل بند فحص تابع لدفعة استلام مكتملة.")
        return redirect("receiving:item_detail", pk=item.pk)
    consumed_qty = get_item_consumed_quantity(item)
    if request.method == "POST":
        form = QualityInspectionItemForm(request.POST, instance=item)
        if form.is_valid():
            try:
                update_inspection_item(item, **form.cleaned_data)
            except ReceivingValidationError as exc:
                _add_service_error(form, exc)
            else:
                messages.success(request, "تم تحديث بند فحص الجودة بنجاح.")
                return redirect("receiving:item_detail", pk=item.pk)
    else:
        form = QualityInspectionItemForm(instance=item)

    return render(
        request,
        "receiving/item_form.html",
        {"form": form, "item": item, "consumed_qty": consumed_qty, "is_create": False},
    )


@manager_required
def inspection_item_delete_view(request, pk):
    item = get_object_or_404(
        QualityInspectionItem.objects.select_related(
            "quality_inspection", "quality_inspection__receiving_batch", "fish_species"
        ),
        pk=pk,
    )
    has_production_links = item.production_inputs.exists()
    is_batch_completed = item.quality_inspection.receiving_batch.status == ReceivingBatchStatus.COMPLETED
    if request.method == "POST":
        try:
            delete_inspection_item(item)
        except ReceivingProtectedError as exc:
            messages.error(request, str(exc))
            return redirect("receiving:item_detail", pk=item.pk)
        messages.success(request, "تم حذف بند فحص الجودة بنجاح.")
        return redirect("receiving:inspection_detail", pk=item.quality_inspection_id)

    return render(
        request,
        "receiving/item_confirm_delete.html",
        {
            "item": item,
            "is_referenced": has_production_links,
            "is_batch_completed": is_batch_completed,
        },
    )


class ReceivingInvoicePrintView(ManagerRequiredMixin, DetailView):
    """Printable Arabic Receiving Invoice with all fish species items & supplier info."""

    template_name = "receiving/invoice_print.html"
    context_object_name = "invoice"

    def get_queryset(self):
        from receiving.models import ReceivingInvoice

        return ReceivingInvoice.objects.select_related("supplier", "receiving_batch", "created_by").prefetch_related(
            "items__fish_species"
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["qr_url"] = self.request.build_absolute_uri(reverse("receiving:invoice_print", args=[self.object.pk]))
        return ctx

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        if request.FILES.get("attachment"):
            self.object.attachment = request.FILES["attachment"]
            self.object.save(update_fields=["attachment"])
            messages.success(request, "تم رفع صورة / مرفق فاتورة الاستلام بنجاح.")
        return redirect("receiving:invoice_print", pk=self.object.pk)
