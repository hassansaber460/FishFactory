from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.db import connections
from django.db.models import Count, DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce, Round
from django.http import Http404, JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DetailView, TemplateView

from core.auth import ManagerRequiredMixin, manager_required

from catalog.models import (
    Currency,
    ExchangeRate,
    FishGrade,
    FishSize,
    FishSpecies,
    Product,
    Size,
    StorageLocation,
    UnitOfMeasure,
)
from inventory.models import (
    ProductionBatch,
    ProductionBatchInput,
    ProductionBatchStatus,
    StockBalance,
    StockLot,
    StockLotStatus,
    StockMovement,
)
from inventory.services import BALANCE_LOCATION_TYPES, get_freezer_3d_tree, get_refrigerator_visual_states
from parties.models import Customer, Supplier
from receiving.models import (
    QualityInspectionItem,
    ReceivingBatch,
    ReceivingBatchStatus,
)
from receiving.services.receiving_service import get_receiving_batch_completion_blockers
from sales.models import DeliveryTerm, ExpenseType, InvoiceStatus, SalesInvoice
from sales.services.sales_service import get_invoice_net_dispatched


class FactoryDashboardView(ManagerRequiredMixin, TemplateView):
    """Unified Factory Operational Dashboard: Receiving -> Production -> Cold Storage -> Sales."""

    template_name = "core/dashboard.html"

    def get_context_data(self, **kwargs):
        from core.models import FactoryDisplayConfig, InvoiceDesignTemplate
        ctx = super().get_context_data(**kwargs)

        in_progress_receiving = list(
            ReceivingBatch.objects.filter(status=ReceivingBatchStatus.IN_PROGRESS)
            .select_related("supplier")
            .order_by("-received_at")[:8]
        )
        pending_receiving_rows = []
        ready_to_complete_receiving = 0
        for batch in in_progress_receiving:
            blockers = get_receiving_batch_completion_blockers(batch)
            is_ready = len(blockers) == 0
            if is_ready:
                ready_to_complete_receiving += 1
            pending_receiving_rows.append(
                {
                    "batch": batch,
                    "blockers": blockers,
                    "is_ready": is_ready,
                    "inspections_count": batch.quality_inspections.count(),
                }
            )

        consumed_subquery = (
            ProductionBatchInput.objects.filter(quality_inspection_item_id=OuterRef("pk"))
            .exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
            .values("quality_inspection_item_id")
            .annotate(total=Sum("quantity_used"))
            .values("total")[:1]
        )
        zero_dec = Value(Decimal("0.000"), output_field=DecimalField(max_digits=14, decimal_places=3))
        eligible_items = list(
            QualityInspectionItem.objects.annotate(
                consumed_qty=Coalesce(Subquery(consumed_subquery), zero_dec)
            )
            .annotate(available_qty=Round(F("accepted_quantity") - F("consumed_qty"), 3))
            .filter(
                quality_inspection__receiving_batch__status=ReceivingBatchStatus.COMPLETED,
                accepted_quantity__gt=Decimal("0.000"),
                available_qty__gt=Decimal("0.000"),
            )
        )
        ready_for_production_kg = sum(
            (item.available_qty for item in eligible_items),
            Decimal("0.000"),
        ).quantize(Decimal("0.001"))

        active_production_batches = list(
            ProductionBatch.objects.filter(status=ProductionBatchStatus.IN_PROGRESS)
            .select_related("freezing_location")
            .order_by("-started_at")[:6]
        )
        production_rows = []
        for pb in active_production_batches:
            inputs_count = pb.inputs.count()
            inputs_total_kg = (
                pb.inputs.aggregate(total=Coalesce(Sum("quantity_used"), Decimal("0.000")))["total"]
                or Decimal("0.000")
            ).quantize(Decimal("0.001"))
            production_rows.append(
                {
                    "batch": pb,
                    "inputs_count": inputs_count,
                    "inputs_total_kg": inputs_total_kg,
                    "can_complete": inputs_count > 0,
                }
            )

        total_stock_kg = (
            StockBalance.objects.aggregate(total=Coalesce(Sum("quantity_on_hand"), Decimal("0.000")))["total"]
            or Decimal("0.000")
        ).quantize(Decimal("0.001"))
        freezer_stock_kg = (
            StockBalance.objects.filter(
                storage_location__location_type=StorageLocation.LocationType.FREEZER
            ).aggregate(total=Coalesce(Sum("quantity_on_hand"), Decimal("0.000")))["total"]
            or Decimal("0.000")
        ).quantize(Decimal("0.001"))
        cold_storage_kg = (
            StockBalance.objects.filter(
                storage_location__location_type__in=[
                    loc for loc in BALANCE_LOCATION_TYPES if loc != StorageLocation.LocationType.FREEZER
                ]
            ).aggregate(total=Coalesce(Sum("quantity_on_hand"), Decimal("0.000")))["total"]
            or Decimal("0.000")
        ).quantize(Decimal("0.001"))

        freezer_balances = list(
            StockBalance.objects.filter(
                storage_location__location_type=StorageLocation.LocationType.FREEZER,
                quantity_on_hand__gt=0,
            )
            .select_related("stock_lot__product", "storage_location")
            .order_by("-updated_at")[:6]
        )

        location_capacities = []
        near_full_locations = []
        available_cold_room = None
        for loc in (
            StorageLocation.objects.filter(location_type__in=BALANCE_LOCATION_TYPES, is_active=True)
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
            row = {
                "location": loc,
                "used_kg": used,
                "capacity_kg": cap.quantize(Decimal("0.001")) if cap is not None else None,
                "remaining_kg": remaining,
                "percent": pct,
            }
            location_capacities.append(row)
            if pct is not None and pct >= 85:
                near_full_locations.append(row)
            if (
                available_cold_room is None
                and loc.location_type != StorageLocation.LocationType.FREEZER
                and (remaining is None or remaining > Decimal("0.000"))
            ):
                available_cold_room = row

        approved_invoices = list(
            SalesInvoice.objects.filter(status=InvoiceStatus.APPROVED)
            .select_related("customer", "currency")
            .order_by("-invoice_date")[:6]
        )
        approved_invoice_rows = []
        total_pending_dispatch_kg = Decimal("0.000")
        for inv in approved_invoices:
            ordered = (
                inv.items.aggregate(total=Coalesce(Sum("quantity"), Decimal("0.000")))["total"]
                or Decimal("0.000")
            ).quantize(Decimal("0.001"))
            dispatched = get_invoice_net_dispatched(inv).quantize(Decimal("0.001"))
            remaining = max(ordered - dispatched, Decimal("0.000")).quantize(Decimal("0.001"))
            total_pending_dispatch_kg += remaining
            approved_invoice_rows.append(
                {
                    "invoice": inv,
                    "ordered_kg": ordered,
                    "dispatched_kg": dispatched,
                    "remaining_kg": remaining,
                }
            )

        recent_movements = list(
            StockMovement.objects.select_related(
                "stock_lot__product", "from_location", "to_location", "created_by"
            ).order_by("-occurred_at", "-id")[:8]
        )

        # Real-data operational counts
        in_progress_total = ReceivingBatch.objects.filter(
            status=ReceivingBatchStatus.IN_PROGRESS
        ).count()
        receiving_completed_count = ReceivingBatch.objects.filter(
            status=ReceivingBatchStatus.COMPLETED
        ).count()
        production_in_progress_count = ProductionBatch.objects.filter(
            status=ProductionBatchStatus.IN_PROGRESS
        ).count()
        production_completed_count = ProductionBatch.objects.filter(
            status=ProductionBatchStatus.COMPLETED
        ).count()
        quarantined_count = StockLot.objects.filter(status=StockLotStatus.QUARANTINE).count()
        available_lots_count = StockLot.objects.filter(status=StockLotStatus.AVAILABLE).count()
        draft_invoices_count = SalesInvoice.objects.filter(status=InvoiceStatus.DRAFT).count()
        approved_count = SalesInvoice.objects.filter(status=InvoiceStatus.APPROVED).count()

        alerts = []
        if in_progress_total:
            alerts.append(
                {
                    "level": "warning",
                    "title": f"يوجد {in_progress_total} دفعة استلام قيد الفحص تحتاج إلى استكمال الفحص والإتمام لإتاحة الكميات للإنتاج.",
                    "url_name": "receiving:batch_list",
                }
            )
        if freezer_stock_kg > Decimal("0.000"):
            alerts.append(
                {
                    "level": "info",
                    "title": f"توجد كمية {freezer_stock_kg} كجم حالياً داخل الفريزر جاهزة للنقل إلى غرف التبريد والتخزين.",
                    "url_name": "inventory:transfer_create",
                }
            )
        if quarantined_count:
            alerts.append(
                {
                    "level": "warning",
                    "title": f"يوجد {quarantined_count} بالتة في حالة الحجر الصحي لا يمكن صرفها للمبيعات حتى المراجعة.",
                    "url_name": "inventory:lot_list",
                }
            )
        if approved_count:
            alerts.append(
                {
                    "level": "info",
                    "title": f"توجد {approved_count} فاتورة مبيعات معتمدة متاحة للصرف المخزوني.",
                    "url_name": "inventory:sale_issue_create",
                }
            )

        # ---------------- مساعدك التشغيلي (Real Backend Missions) ----------------
        assistant_missions = []

        # 1) Receiving batches ready to complete vs waiting QC
        for row in pending_receiving_rows[:3]:
            b = row["batch"]
            if row["is_ready"]:
                assistant_missions.append(
                    {
                        "level": "ready",
                        "badge": "1. الاستلام — جاهز للإتمام",
                        "title": f"إتمام دفعة الاستلام {b.batch_code} ({b.supplier.name})",
                        "reason": "تم استيفاء فحص الجودة والفرز وتطابق الكميات؛ تأكيد الإتمام يُتيح الكمية المقبولة لدفعات الإنتاج.",
                        "blocker": None,
                        "url": reverse("receiving:batch_complete", kwargs={"pk": b.pk}),
                        "cta": "مراجعة وإتمام الدفعة",
                    }
                )
            elif row["inspections_count"] == 0:
                assistant_missions.append(
                    {
                        "level": "warning",
                        "badge": "1. الاستلام — بانتظار الفحص",
                        "title": f"تسجيل فحص جودة للدفعة {b.batch_code} ({b.supplier.name})",
                        "reason": "تأخر فحص الجودة يمنع إغلاق الدفعة واستخدام الأسماك في خط الإنتاج.",
                        "blocker": row["blockers"][0] if row["blockers"] else None,
                        "url": reverse("receiving:batch_inspection_create", kwargs={"batch_pk": b.pk}),
                        "cta": "تسجيل فحص الجودة الآن",
                    }
                )
            else:
                assistant_missions.append(
                    {
                        "level": "warning",
                        "badge": "1. الاستلام — استكمال الفرز",
                        "title": f"استكمال بنود الفرز للدفعة {b.batch_code}",
                        "reason": "يلزم إدخال بند فحص واحد على الأقل بميزان فرز متطابق قبل إتمام الدفعة.",
                        "blocker": row["blockers"][0] if row["blockers"] else None,
                        "url": reverse("receiving:batch_detail", kwargs={"pk": b.pk}),
                        "cta": "فتح الدفعة للاستكمال",
                    }
                )

        # 2) Eligible accepted receiving items waiting to enter Production
        if ready_for_production_kg > Decimal("0.000") and production_in_progress_count == 0:
            assistant_missions.append(
                {
                    "level": "ready",
                    "badge": "2. الإنتاج — خام جاهز",
                    "title": f"توجد {ready_for_production_kg} كجم مقبولة جاهزة لبدء الإنتاج والتجميد",
                    "reason": f"من خلال {len(eligible_items)} بند فحص مكتمل ولم يُستهلك بعد في الإنتاج.",
                    "blocker": None,
                    "url": reverse("inventory:batch_create"),
                    "cta": "+ فتح دفعة إنتاج جديدة",
                }
            )

        # 3) Active Production Batches
        for prow in production_rows[:2]:
            pb = prow["batch"]
            if prow["can_complete"]:
                assistant_missions.append(
                    {
                        "level": "info",
                        "badge": "2. الإنتاج والتجميد",
                        "title": f"توثيق التجميد وإتمام دفعة الإنتاج {pb.batch_code} ({prow['inputs_total_kg']} كجم)",
                        "reason": "أدخل الصناديق وبداية ونهاية التجميد والهالك لتوليد البالتات وترحيلها إلى الفريزر.",
                        "blocker": None,
                        "url": reverse("inventory:batch_complete", kwargs={"pk": pb.pk}),
                        "cta": "توثيق التجميد والإتمام",
                    }
                )
            else:
                assistant_missions.append(
                    {
                        "level": "warning",
                        "badge": "2. الإنتاج — بدون مدخلات",
                        "title": f"إضافة مدخلات أسماك لدفعة الإنتاج {pb.batch_code}",
                        "reason": "الدفعة مفتوحة دون مدخلات مخصصة بعد؛ يلزم ربط بند مقبول واحد على الأقل.",
                        "blocker": "لا يمكن إتمام الدفعة قبل إضافة مدخل إنتاج واحد على الأقل.",
                        "url": reverse("inventory:batch_input_create", kwargs={"batch_pk": pb.pk}),
                        "cta": "+ إضافة مدخل من الاستلام",
                    }
                )

        # 4) Stock sitting inside Freezers ready to move to Cold Rooms
        for bal in freezer_balances[:2]:
            cold_hint = ""
            if available_cold_room:
                rem = available_cold_room["remaining_kg"]
                rem_txt = f" (متاح سعة {rem} كجم)" if rem is not None else ""
                cold_hint = f" — غرفة مقترحة: {available_cold_room['location'].code}{rem_txt}"
            assistant_missions.append(
                {
                    "level": "info",
                    "badge": "3. التبريد — نقل من الفريزر",
                    "title": f"نقل {bal.quantity_on_hand} كجم من بالتة {bal.stock_lot.lot_code} من {bal.storage_location.code}",
                    "reason": f"إفراغ الفريزر السريع ونقل البالتة المجمد إلى غرف التبريد المعتمدة{cold_hint}.",
                    "blocker": None if available_cold_room else "تنبيه: لا توجد غرفة تبريد نشطة بسعة متاحة مسجلة حالياً.",
                    "url": (
                        reverse("inventory:transfer_create")
                        + f"?stock_lot={bal.stock_lot_id}&from_location={bal.storage_location_id}"
                    ),
                    "cta": "تنفيذ التحويل للتبريد",
                }
            )

        # 5) Quarantined Lots
        if quarantined_count:
            assistant_missions.append(
                {
                    "level": "warning",
                    "badge": "3. الحجر الصحي",
                    "title": f"مراجعة {quarantined_count} بالتة في حالة الحجر الصحي",
                    "reason": "البالتات في حالة الحجر الصحي أو المحظورة لا تظهر للصرف في المبيعات.",
                    "blocker": "يتعذر صرفها حتى يتم تغيير حالتها إلى «متاح» بعد الفحص.",
                    "url": reverse("inventory:lot_list") + f"?status={StockLotStatus.QUARANTINE}",
                    "cta": "مراجعة البالتات",
                }
            )

        # 6) Approved Invoices with remaining dispatch quantity
        for inv_row in approved_invoice_rows[:2]:
            inv = inv_row["invoice"]
            if inv_row["remaining_kg"] > Decimal("0.000"):
                assistant_missions.append(
                    {
                        "level": "success",
                        "badge": "4. المبيعات — جاهز للصرف",
                        "title": f"صرف {inv_row['remaining_kg']} كجم متبقية من الفاتورة {inv.invoice_number} ({inv.customer.name})",
                        "reason": "الفاتورة معتمدة والبنود بانتظار الصرف الفعلي من البالتات المتاحة.",
                        "blocker": None,
                        "url": reverse("sales:invoice_detail", kwargs={"pk": inv.pk}),
                        "cta": "فتح الفاتورة للصرف",
                    }
                )

        if near_full_locations:
            loc0 = near_full_locations[0]
            assistant_missions.append(
                {
                    "level": "warning",
                    "badge": "تنبيه سعة التخزين",
                    "title": f"الموقع {loc0['location'].code} - {loc0['location'].name} وصل إلى {loc0['percent']}% من السعة",
                    "reason": f"المشغول {loc0['used_kg']} كجم من أصل {loc0['capacity_kg']} كجم؛ خطّط للنقل لموقع بديل.",
                    "blocker": None,
                    "url": reverse("inventory:balance_list") + f"?storage_location={loc0['location'].pk}",
                    "cta": "مراجعة أرصدة الموقع",
                }
            )

        # 4-Stage Pipeline Activity Ratio (strictly derived from active DB states)
        active_stages = sum(
            [
                1 if (receiving_completed_count + in_progress_total) > 0 else 0,
                1 if (production_completed_count + production_in_progress_count) > 0 else 0,
                1 if total_stock_kg > Decimal("0.000") else 0,
                1 if (approved_count + draft_invoices_count) > 0 else 0,
            ]
        )
        pipeline_percent = int((active_stages / 4) * 100)

        from inventory.services.production_service import DEFAULT_FREEZING_HOURS
        from inventory.views import _build_cold_storage_3d_payload

        workspace_payload = _build_cold_storage_3d_payload(user=self.request.user)
        now_local = timezone.localtime()
        exp_local = now_local + timedelta(hours=DEFAULT_FREEZING_HOURS)
        ctx.update(workspace_payload)
        ctx.update(
            {
                "default_received_at": now_local.strftime("%Y-%m-%dT%H:%M"),
                "default_exp_8h": exp_local.strftime("%Y-%m-%dT%H:%M"),
                "receiving_in_progress_count": in_progress_total,
                "receiving_completed_count": receiving_completed_count,
                "ready_to_complete_receiving": ready_to_complete_receiving,
                "eligible_inspection_items_count": len(eligible_items),
                "ready_for_production_kg": ready_for_production_kg,
                "production_in_progress_count": production_in_progress_count,
                "production_completed_count": production_completed_count,
                "available_lots_count": available_lots_count,
                "quarantined_count": quarantined_count,
                "total_stock_kg": total_stock_kg,
                "freezer_stock_kg": freezer_stock_kg,
                "cold_storage_kg": cold_storage_kg,
                "draft_invoices_count": draft_invoices_count,
                "approved_invoices_count": approved_count,
                "total_pending_dispatch_kg": total_pending_dispatch_kg.quantize(Decimal("0.001")),
                "pending_receiving_rows": pending_receiving_rows,
                "active_production_batches": active_production_batches,
                "production_rows": production_rows,
                "freezer_balances": freezer_balances,
                "location_capacities": location_capacities,
                "refrigerator_data": get_refrigerator_visual_states(),
                "freezer_tree": get_freezer_3d_tree(),
                "approved_invoices": approved_invoices,
                "approved_invoice_rows": approved_invoice_rows,
                "recent_movements": recent_movements,
                "operational_alerts": alerts,
                "assistant_missions": assistant_missions[:6],
                "active_stages_count": active_stages,
                "pipeline_percent": pipeline_percent,
                "suppliers_count": Supplier.objects.filter(is_active=True).count(),
                "customers_count": Customer.objects.filter(is_active=True).count(),
            }
        )
        return ctx


class SettingsCenterView(ManagerRequiredMixin, TemplateView):
    """Centralized Settings and Master Data Hub separated from daily operations."""

    template_name = "core/settings.html"

    def get_context_data(self, **kwargs):
        from core.models import FactoryDisplayConfig, InvoiceDesignTemplate
        ctx = super().get_context_data(**kwargs)
        user_model = get_user_model()
        ctx.update(
            {
                "species_count": FishSpecies.objects.count(),
                "sizes_count": Size.objects.count(),
                "fish_sizes_count": FishSize.objects.count(),
                "grades_count": FishGrade.objects.count(),
                "products_count": Product.objects.count(),
                "units_count": UnitOfMeasure.objects.count(),
                "locations_count": StorageLocation.objects.count(),
                "active_locations_count": StorageLocation.objects.filter(is_active=True).count(),
                "suppliers_count": Supplier.objects.count(),
                "customers_count": Customer.objects.count(),
                "currencies_count": Currency.objects.count(),
                "rates_count": ExchangeRate.objects.count(),
                "expense_types_count": ExpenseType.objects.count(),
                "delivery_terms_count": DeliveryTerm.objects.count(),
                "users_count": user_model.objects.count(),
                "active_users_count": user_model.objects.filter(is_active=True).count(),
                "invoice_template": FactoryDisplayConfig.get_active_invoice_template(),
                "invoice_templates": InvoiceDesignTemplate.choices,
            }
        )
        return ctx

    def post(self, request, *args, **kwargs):
        from django.contrib import messages
        from django.shortcuts import redirect
        from core.models import FactoryDisplayConfig, InvoiceDesignTemplate
        tpl = (request.POST.get("invoice_template") or "").strip().upper()
        if tpl in InvoiceDesignTemplate.values:
            cfg = FactoryDisplayConfig.objects.order_by("-id").first() or FactoryDisplayConfig()
            cfg.invoice_template = tpl
            cfg.save()
            messages.success(request, f"تم اعتماد تصميم الفاتورة: {dict(InvoiceDesignTemplate.choices)[tpl]}.")
        else:
            messages.error(request, "تصميم الفاتورة المختار غير صالح.")
        return redirect("core:settings")


class ReportNotificationDetailView(ManagerRequiredMixin, DetailView):
    """Standalone printable Arabic table view for a delivered ReportNotification."""

    template_name = "core/report_notification_detail.html"
    context_object_name = "notification"

    def get_object(self, queryset=None):
        from core.models import ReportNotification
        from core.reports_service import filter_notifications_for_user, mark_report_notification_read

        qs = filter_notifications_for_user(
            ReportNotification.objects.select_related("scheduled_report").prefetch_related("target_users"),
            self.request.user,
        )
        obj = qs.filter(pk=self.kwargs["pk"]).first()
        if obj is None:
            raise Http404("إشعار التقرير غير موجود أو غير مخصص لحسابك.")
        mark_report_notification_read(obj.pk, user=self.request.user)
        return obj

    def get_context_data(self, **kwargs):
        from core.models import FactoryDisplayConfig, InvoiceDesignTemplate
        ctx = super().get_context_data(**kwargs)
        notif = self.object
        payload = notif.payload_json or {}
        targets = list(notif.target_users.all())
        ctx["payload"] = payload
        ctx["detail_tables"] = payload.get("detail_tables") or {}
        ctx["category_code"] = payload.get("category") or (
            notif.scheduled_report.report_category if notif.scheduled_report_id else "ALL"
        )
        ctx["target_names"] = [
            (getattr(u, "full_name", "") or u.username) for u in targets
        ]
        return ctx


class ProductsConsumptionReportView(ManagerRequiredMixin, TemplateView):
    """Standalone printable Arabic analytical report for all products, received quantities, sales & top consuming countries."""

    template_name = "core/products_report.html"

    def get_context_data(self, **kwargs):
        from django.utils.dateparse import parse_date
        from core.reports_service import compute_products_analytics

        ctx = super().get_context_data(**kwargs)
        mode = (self.request.GET.get("mode") or "all").strip().lower()
        if mode not in ("day", "month", "year", "all"):
            mode = "all"
        raw_date = (self.request.GET.get("date") or "").strip()
        ref_date = parse_date(raw_date) if raw_date else None
        report = compute_products_analytics(mode, ref_date=ref_date)
        ctx["report"] = report
        ctx["selected_mode"] = mode
        ctx["selected_date"] = raw_date or report["ref_date"]
        return ctx


def healthz_view(request):
    """Lightweight liveness/readiness endpoint verifying database connectivity."""
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "ok", "database": "ok"})


def service_worker_view(request):
    """Serve the PWA Service Worker from root scope (/sw.js)."""
    from pathlib import Path
    from django.conf import settings
    from django.http import HttpResponse

    sw_path = Path(settings.BASE_DIR) / "static" / "js" / "sw.js"
    content = sw_path.read_text(encoding="utf-8") if sw_path.exists() else ""
    resp = HttpResponse(content, content_type="application/javascript; charset=utf-8")
    resp["Service-Worker-Allowed"] = "/"
    resp["Cache-Control"] = "no-cache"
    return resp


def _fmt_dt(dt) -> str:
    if not dt:
        return "—"
    return timezone.localtime(dt).strftime("%Y-%m-%d %H:%M")


@manager_required
def export_xlsx_view(request, dataset: str):
    """Export any factory dataset as a styled Arabic RTL .xlsx workbook (available to all users)."""
    from core.export_datasets import build_dataset_sheets
    from core.xlsx_export import build_xlsx_response

    key = (dataset or "").strip().lower()
    _, _, sheets = build_dataset_sheets(request, key)
    today_tag = timezone.localdate().isoformat()
    return build_xlsx_response(f"fishfactory_{key}_{today_tag}.xlsx", sheets)


@manager_required
def export_pdf_view(request, dataset: str):
    """Export any factory dataset as a styled Arabic RTL .pdf document (available to all users)."""
    from core.export_datasets import build_dataset_sheets
    from core.pdf_export import build_pdf_response

    key = (dataset or "").strip().lower()
    title, subtitle, sheets = build_dataset_sheets(request, key)
    today_tag = timezone.localdate().isoformat()
    return build_pdf_response(f"fishfactory_{key}_{today_tag}.pdf", title, subtitle, sheets)


@manager_required
def export_report_notification_view(request, pk: int, fmt: str):
    """Export a specific delivered ReportNotification as .xlsx or .pdf."""
    from core.models import ReportNotification
    from core.pdf_export import build_pdf_response
    from core.reports_service import filter_notifications_for_user
    from core.xlsx_export import build_xlsx_response

    qs = filter_notifications_for_user(
        ReportNotification.objects.select_related("scheduled_report"),
        request.user,
    )
    notif = qs.filter(pk=pk).first()
    if notif is None:
        raise Http404("إشعار التقرير غير موجود أو غير مخصص لحسابك.")

    payload = notif.payload_json or {}
    detail_tables = payload.get("detail_tables") or {}
    sheets: list[tuple[str, list[str], list[list]]] = [
        (
            "ملخص التقرير",
            ["العنوان", "النطاق", "وقت الإصدار", "الملخص"],
            [[notif.title, payload.get("period_label") or "—", _fmt_dt(notif.triggered_at), notif.summary_text]],
        )
    ]
    for tbl_key, tbl in detail_tables.items():
        if isinstance(tbl, dict) and tbl.get("headers") is not None:
            sheets.append((str(tbl.get("title") or tbl_key)[:31], list(tbl.get("headers") or []), list(tbl.get("rows") or [])))
        elif isinstance(tbl, list) and tbl:
            if isinstance(tbl[0], dict):
                hdrs = list(tbl[0].keys())
                sheets.append((str(tbl_key)[:31], hdrs, [[row.get(h, "") for h in hdrs] for row in tbl]))

    ext = (fmt or "").strip().lower()
    if ext == "xlsx":
        return build_xlsx_response(f"fishfactory_report_{notif.pk}.xlsx", sheets)
    if ext == "pdf":
        return build_pdf_response(
            f"fishfactory_report_{notif.pk}.pdf",
            notif.title,
            notif.summary_text[:180],
            sheets,
        )
    raise Http404("صيغة التصدير غير مدعومة.")


@manager_required
def data_exchange_view(request):
    """Unified center for all users: export any XLSX/PDF, upload & preview any XLSX file, and import data."""
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect, render
    from core.export_datasets import apply_xlsx_import
    from core.models import UploadedSpreadsheet
    from core.xlsx_import import parse_xlsx_bytes

    preview_sheets = None
    preview_doc = None

    if request.method == "POST":
        action = (request.POST.get("action") or "upload").strip().lower()
        if action == "delete":
            doc_id = request.POST.get("doc_id")
            doc = get_object_or_404(UploadedSpreadsheet, pk=doc_id)
            doc.file.delete(save=False)
            doc.delete()
            messages.success(request, "تم حذف الملف المرفوع بنجاح.")
            return redirect("core:data_exchange")

        uploaded = request.FILES.get("xlsx_file")
        if not uploaded:
            messages.error(request, "يرجى اختيار ملف Excel (.xlsx) أولاً.")
        elif not uploaded.name.lower().endswith(".xlsx"):
            messages.error(request, "يجب أن يكون الملف بامتداد .xlsx فقط.")
        else:
            raw_bytes = uploaded.read()
            try:
                parsed = parse_xlsx_bytes(raw_bytes)
                uploaded.seek(0)
                target = (request.POST.get("import_target") or "archive").strip().lower()
                import_msg = apply_xlsx_import(parsed, target)
                total_rows = sum(len(s.get("rows") or []) for s in parsed)
                doc = UploadedSpreadsheet.objects.create(
                    original_name=uploaded.name[:255],
                    file=uploaded,
                    sheet_count=len(parsed),
                    row_count=total_rows,
                    import_target=target[:40],
                    import_summary=import_msg[:300],
                    uploaded_by=request.user,
                )
                preview_doc = doc
                preview_sheets = [
                    {"name": s["name"], "rows": (s["rows"] or [])[:100], "total_rows": len(s["rows"] or [])}
                    for s in parsed
                ]
                messages.success(request, f"تم رفع الملف '{doc.original_name}' ({len(parsed)} ورقة / {total_rows} صف). {import_msg}")
            except Exception as exc:
                messages.error(request, f"تعذر قراءة ملف Excel: {exc}")

    preview_id = request.GET.get("preview")
    if preview_id and preview_sheets is None:
        doc = UploadedSpreadsheet.objects.filter(pk=preview_id).first()
        if doc and doc.file:
            try:
                with doc.file.open("rb") as fh:
                    parsed = parse_xlsx_bytes(fh.read())
                preview_doc = doc
                preview_sheets = [
                    {"name": s["name"], "rows": (s["rows"] or [])[:100], "total_rows": len(s["rows"] or [])}
                    for s in parsed
                ]
            except Exception as exc:
                messages.error(request, f"تعذر معاينة الملف: {exc}")

    datasets = [
        ("all", "التصدير الشامل للنظام بالكامل", "كل الجداول الرئيسية في ملف واحد"),
        ("inventory", "المخزون والأرصدة والبالتات", "الأرصدة المتاحة، بالتات المخزون، وحركات المخزون"),
        ("sales", "المبيعات والفواتير والحسابات", "فواتير البيع، بنود الفواتير، وحسابات العملاء"),
        ("receiving", "الاستلام وفحص الجودة", "دفعات الاستلام ونتائج فحص الجودة"),
        ("production", "الإنتاج والتجميد", "دفعات الإنتاج ومدخلات التصنيع"),
        ("products_report", "تقرير المنتجات والدول", "الكميات المستلمة والمباعة وأكثر الدول استهلاكًا"),
        ("reports", "التقارير المجدولة والإشعارات", "التقارير المستقبلية وإشعارات التقارير"),
        ("catalog", "المنتجات والأسعار والمواقع", "المنتجات، أسعار البيع والشراء، الثلاجات، وأسعار الصرف"),
        ("parties", "العملاء والموردون", "دليل العملاء والموردين"),
    ]
    date_from = (request.GET.get("date_from") or "").strip()
    date_to = (request.GET.get("date_to") or "").strip()
    recent_uploads = list(UploadedSpreadsheet.objects.select_related("uploaded_by")[:30])
    return render(
        request,
        "core/data_exchange.html",
        {
            "datasets": datasets,
            "recent_uploads": recent_uploads,
            "preview_doc": preview_doc,
            "preview_sheets": preview_sheets,
            "date_from": date_from,
            "date_to": date_to,
        },
    )


class SuperuserMonitorView(LoginRequiredMixin, UserPassesTestMixin, TemplateView):
    """Superuser-only monitoring console: Live Users, Activity Logs, and System Analytics."""

    template_name = "core/superuser_monitor.html"
    raise_exception = True

    def test_func(self):
        return bool(self.request.user.is_superuser)

    def get_context_data(self, **kwargs):
        from core.models import LiveUserSession, ReportNotification, ScheduledReport, UserActivityLog

        ctx = super().get_context_data(**kwargs)
        now = timezone.now()
        live_cutoff = now - timedelta(minutes=5)
        today_start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)

        live_sessions = list(
            LiveUserSession.objects.select_related("user")
            .filter(last_seen_at__gte=live_cutoff)
            .order_by("-last_seen_at", "-id")
        )

        # Activity Logs with filters
        logs_qs = UserActivityLog.objects.select_related("user").order_by("-created_at", "-id")
        f_action = (self.request.GET.get("action") or "").strip().upper()
        f_country = (self.request.GET.get("country") or "").strip()
        f_device = (self.request.GET.get("device") or "").strip()
        f_q = (self.request.GET.get("q") or "").strip()
        f_errors = self.request.GET.get("errors_only") == "1"

        if f_action:
            logs_qs = logs_qs.filter(action_type=f_action)
        if f_country:
            logs_qs = logs_qs.filter(country=f_country)
        if f_device:
            logs_qs = logs_qs.filter(device_type=f_device)
        if f_errors:
            logs_qs = logs_qs.filter(status_code__gte=400)
        if f_q:
            logs_qs = logs_qs.filter(
                Q(username_snapshot__icontains=f_q) | Q(path__icontains=f_q) | Q(summary__icontains=f_q)
            )

        # System Analytics
        total_visits = UserActivityLog.objects.filter(action_type="VIEW").count()
        today_visits = UserActivityLog.objects.filter(action_type="VIEW", created_at__gte=today_start).count()
        total_events = UserActivityLog.objects.count()
        errors_count = UserActivityLog.objects.filter(status_code__gte=400).count()
        recent_errors = list(
            UserActivityLog.objects.filter(status_code__gte=400).order_by("-created_at", "-id")[:20]
        )

        countries_stats = list(
            UserActivityLog.objects.values("country")
            .annotate(cnt=Count("id"))
            .order_by("-cnt")[:10]
        )
        devices_stats = list(
            UserActivityLog.objects.values("device_type")
            .annotate(cnt=Count("id"))
            .order_by("-cnt")
        )
        browsers_stats = list(
            UserActivityLog.objects.values("browser")
            .annotate(cnt=Count("id"))
            .order_by("-cnt")[:8]
        )

        db_ok = True
        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception:
            db_ok = False

        latest_rate = ExchangeRate.objects.select_related("from_currency", "to_currency").order_by(
            "-effective_at", "-id"
        ).first()

        ctx.update(
            {
                "live_sessions": live_sessions,
                "live_count": len(live_sessions),
                "logs": list(logs_qs[:150]),
                "total_visits": total_visits,
                "today_visits": today_visits,
                "total_events": total_events,
                "errors_count": errors_count,
                "recent_errors": recent_errors,
                "countries_stats": countries_stats,
                "devices_stats": devices_stats,
                "browsers_stats": browsers_stats,
                "sync_status": {
                    "db_ok": db_ok,
                    "latest_rate": latest_rate,
                    "active_reports_count": ScheduledReport.objects.filter(is_active=True).count(),
                    "unread_notifications_count": ReportNotification.objects.filter(is_read=False).count(),
                    "server_time": timezone.localtime(now),
                },
                "available_countries": list(
                    UserActivityLog.objects.values_list("country", flat=True).distinct().order_by("country")
                ),
                "available_devices": ["Desktop", "Mobile", "Tablet"],
                "available_actions": ["VIEW", "CREATE", "UPDATE", "DELETE", "EXPORT", "LOGIN", "ERROR"],
                "filters": {
                    "action": f_action,
                    "country": f_country,
                    "device": f_device,
                    "q": f_q,
                    "errors_only": f_errors,
                },
            }
        )
        return ctx
