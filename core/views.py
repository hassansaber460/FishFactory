from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import DecimalField, F, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce, Round
from django.urls import reverse
from django.views.generic import TemplateView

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
from core.auth import ManagerRequiredMixin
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
                    "title": f"يوجد {quarantined_count} لوط في حالة الحجر الصحي لا يمكن صرفها للمبيعات حتى المراجعة.",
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
                        "reason": "أدخل الصناديق وبداية ونهاية التجميد والهالك لتوليد اللوطات وترحيلها إلى الفريزر.",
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
                    "title": f"نقل {bal.quantity_on_hand} كجم من لوط {bal.stock_lot.lot_code} من {bal.storage_location.code}",
                    "reason": f"إفراغ الفريزر السريع ونقل اللوط المجمد إلى غرف التبريد المعتمدة{cold_hint}.",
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
                    "title": f"مراجعة {quarantined_count} لوط في حالة الحجر الصحي",
                    "reason": "اللوطات في حالة الحجر الصحي أو المحظورة لا تظهر للصرف في المبيعات.",
                    "blocker": "يتعذر صرفها حتى يتم تغيير حالتها إلى «متاح» بعد الفحص.",
                    "url": reverse("inventory:lot_list") + f"?status={StockLotStatus.QUARANTINE}",
                    "cta": "مراجعة اللوطات",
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
                        "reason": "الفاتورة معتمدة والبنود بانتظار الصرف الفعلي من اللوطات المتاحة.",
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

        ctx.update(
            {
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
            }
        )
        return ctx
