from decimal import Decimal, InvalidOperation

from django.db import IntegrityError
from django.db.models import ProtectedError, Sum
from django.utils import timezone

from core.db import run_in_immediate_tx
from inventory.models import ProductionBatchInput, ProductionBatchStatus
from receiving.models import (
    QualityInspection,
    QualityInspectionItem,
    ReceivingBatch,
    ReceivingBatchStatus,
)
from receiving.services.exceptions import ReceivingProtectedError, ReceivingValidationError


def _parse_qty(value, field: str, label: str, *, allow_zero: bool = True) -> Decimal:
    try:
        qty = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ReceivingValidationError(f"صيغة {label} غير صالحة.", field=field) from exc
    if not qty.is_finite():
        raise ReceivingValidationError(f"قيمة {label} غير صالحة.", field=field)
    if allow_zero:
        if qty < Decimal("0"):
            raise ReceivingValidationError(f"{label} لا يمكن أن تكون سالبة.", field=field)
    else:
        if qty <= Decimal("0"):
            raise ReceivingValidationError(f"{label} يجب أن تكون أكبر من صفر.", field=field)
    if qty.as_tuple().exponent < -3:
        raise ReceivingValidationError(f"{label} لا يمكن أن تتجاوز 3 منازل عشرية.", field=field)
    return qty.quantize(Decimal("0.001"))


def is_batch_consumed_in_production(batch: ReceivingBatch) -> bool:
    if not batch or not batch.pk:
        return False
    return (
        ProductionBatchInput.objects.filter(
            quality_inspection_item__quality_inspection__receiving_batch_id=batch.pk
        )
        .exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
        .exists()
    )


def is_inspection_consumed_in_production(inspection: QualityInspection) -> bool:
    if not inspection or not inspection.pk:
        return False
    return (
        ProductionBatchInput.objects.filter(
            quality_inspection_item__quality_inspection_id=inspection.pk
        )
        .exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
        .exists()
    )


def get_item_consumed_quantity(item: QualityInspectionItem) -> Decimal:
    if not item or not item.pk:
        return Decimal("0.000")
    total = (
        ProductionBatchInput.objects.filter(quality_inspection_item_id=item.pk)
        .exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
        .aggregate(total=Sum("quantity_used"))["total"]
    )
    return total if total is not None else Decimal("0.000")


def _assert_batch_in_progress(
    batch: ReceivingBatch,
    *,
    message: str = "لا يمكن تعديل دفعة استلام مكتملة.",
    field: str | None = None,
    as_protected: bool = False,
) -> None:
    if batch.status != ReceivingBatchStatus.IN_PROGRESS:
        if as_protected:
            raise ReceivingProtectedError(message)
        raise ReceivingValidationError(message, field=field)


def _collect_completion_blockers(batch: ReceivingBatch) -> list[str]:
    blockers: list[str] = []
    inspections = list(
        QualityInspection.objects.filter(receiving_batch_id=batch.pk)
        .prefetch_related("items", "items__fish_species")
        .order_by("pk")
    )
    if not inspections:
        blockers.append("يجب إنشاء فحص جودة واحد على الأقل وربطه بدفعة الاستلام قبل إتمامها.")
        return blockers

    total_items = 0
    for idx, inspection in enumerate(inspections, start=1):
        items = list(inspection.items.all())
        if not items:
            blockers.append(
                f"فحص الجودة رقم #{inspection.pk} (الفحص {idx}) لا يحتوي على أي بنود فحص؛ يجب إضافة بند واحد على الأقل أو حذف الفحص الفارغ."
            )
            continue
        seen_species: set[int] = set()
        for item in items:
            total_items += 1
            if item.quality_inspection_id != inspection.pk or inspection.receiving_batch_id != batch.pk:
                blockers.append(f"بند الفحص #{item.pk} غير مرتبط بشكل صحيح بفحص الجودة أو دفعة الاستلام.")
                continue
            if not item.fish_species_id:
                blockers.append(f"بند الفحص #{item.pk} يفتقد تحديد نوع السمك.")
                continue
            if item.fish_species_id in seen_species:
                blockers.append(
                    f"يوجد تكرار لنوع السمك ({item.fish_species.name_ar}) داخل فحص الجودة #{inspection.pk}."
                )
            seen_species.add(item.fish_species_id)
            try:
                _validate_item_quantities(
                    received_quantity=item.received_quantity,
                    accepted_quantity=item.accepted_quantity,
                    rejected_quantity=item.rejected_quantity,
                    waste_quantity=item.waste_quantity,
                )
            except ReceivingValidationError as exc:
                blockers.append(f"بند الفحص #{item.pk} ({item.fish_species.name_ar}): {exc.message}")

    if total_items == 0:
        blockers.append("يجب إدخال بند فحص جودة صالح واحد على الأقل قبل إتمام دفعة الاستلام.")

    return blockers


def get_receiving_batch_completion_blockers(batch: ReceivingBatch) -> list[str]:
    if not batch or not batch.pk:
        return ["دفعة الاستلام غير صالحة."]
    current = ReceivingBatch.objects.filter(pk=batch.pk).first()
    if current is None:
        return ["دفعة الاستلام غير موجودة."]
    if current.status == ReceivingBatchStatus.COMPLETED:
        return ["دفعة الاستلام مكتملة بالفعل."]
    return _collect_completion_blockers(current)


def complete_receiving_batch(batch: ReceivingBatch, *, completed_by) -> ReceivingBatch:
    def _tx():
        if completed_by is None or getattr(completed_by, "pk", None) is None or not getattr(completed_by, "is_authenticated", False):
            raise ReceivingValidationError("المستخدم المنفّذ لإتمام دفعة الاستلام مطلوب.")
        current = ReceivingBatch.objects.filter(pk=batch.pk).first()
        if current is None:
            raise ReceivingValidationError("دفعة الاستلام المحددة غير موجودة.")
        if current.status == ReceivingBatchStatus.COMPLETED:
            raise ReceivingValidationError("دفعة الاستلام مكتملة بالفعل ولا يمكن إعادة إتمامها.")

        blockers = _collect_completion_blockers(current)
        if blockers:
            raise ReceivingValidationError(" ".join(blockers))

        current.status = ReceivingBatchStatus.COMPLETED
        current.completed_at = timezone.now()
        current.completed_by = completed_by
        try:
            current.full_clean()
            current.save(update_fields=["status", "completed_at", "completed_by", "updated_at"])
        except IntegrityError as exc:
            raise ReceivingValidationError("تعذر إتمام دفعة الاستلام بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


# ---------------------------------------------------------------------------
# ReceivingBatch
# ---------------------------------------------------------------------------
def create_receiving_batch(
    *,
    batch_code: str,
    supplier,
    received_at,
    vehicle_number: str | None = None,
    trip_reference: str | None = None,
    delivery_note_no: str | None = None,
    notes: str | None = None,
    created_by=None,
) -> ReceivingBatch:
    def _tx():
        code = (batch_code or "").strip()
        if not code:
            raise ReceivingValidationError("رقم دفعة الاستلام مطلوب.", field="batch_code")
        if ReceivingBatch.objects.filter(batch_code=code).exists():
            raise ReceivingValidationError("توجد دفعة استلام مسجلة بنفس الرقم بالفعل.", field="batch_code")
        if supplier is None:
            raise ReceivingValidationError("المورّد مطلوب.", field="supplier")
        if not supplier.is_active:
            raise ReceivingValidationError("المورّد المحدد غير نشط.", field="supplier")
        if received_at is None:
            raise ReceivingValidationError("تاريخ الاستلام مطلوب.", field="received_at")

        batch = ReceivingBatch(
            batch_code=code,
            supplier=supplier,
            vehicle_number=(vehicle_number or "").strip() or None,
            trip_reference=(trip_reference or "").strip() or None,
            delivery_note_no=(delivery_note_no or "").strip() or None,
            received_at=received_at,
            notes=(notes or "").strip() or None,
            created_by=created_by,
        )
        try:
            batch.full_clean()
            batch.save()
        except IntegrityError as exc:
            raise ReceivingValidationError("تعذر حفظ دفعة الاستلام بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return batch

    return run_in_immediate_tx(_tx)


def update_receiving_batch(
    batch: ReceivingBatch,
    *,
    batch_code: str,
    supplier,
    received_at,
    vehicle_number: str | None = None,
    trip_reference: str | None = None,
    delivery_note_no: str | None = None,
    notes: str | None = None,
) -> ReceivingBatch:
    def _tx():
        current = ReceivingBatch.objects.filter(pk=batch.pk).first()
        if current is None:
            raise ReceivingValidationError("دفعة الاستلام المحددة غير موجودة.")
        _assert_batch_in_progress(
            current,
            message="لا يمكن تعديل بيانات دفعة الاستلام بعد إتمامها.",
        )
        if is_batch_consumed_in_production(current):
            raise ReceivingValidationError(
                "لا يمكن تعديل دفعة الاستلام بعد استهلاك أحد بنود فحصها في الإنتاج."
            )

        code = (batch_code or "").strip()
        if not code:
            raise ReceivingValidationError("رقم دفعة الاستلام مطلوب.", field="batch_code")
        if ReceivingBatch.objects.filter(batch_code=code).exclude(pk=current.pk).exists():
            raise ReceivingValidationError("توجد دفعة استلام مسجلة بنفس الرقم بالفعل.", field="batch_code")
        if supplier is None:
            raise ReceivingValidationError("المورّد مطلوب.", field="supplier")
        if not supplier.is_active and supplier.pk != current.supplier_id:
            raise ReceivingValidationError("المورّد المحدد غير نشط.", field="supplier")
        if received_at is None:
            raise ReceivingValidationError("تاريخ الاستلام مطلوب.", field="received_at")

        current.batch_code = code
        current.supplier = supplier
        current.vehicle_number = (vehicle_number or "").strip() or None
        current.trip_reference = (trip_reference or "").strip() or None
        current.delivery_note_no = (delivery_note_no or "").strip() or None
        current.received_at = received_at
        current.notes = (notes or "").strip() or None
        try:
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise ReceivingValidationError("تعذر تحديث دفعة الاستلام بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


def delete_receiving_batch(batch: ReceivingBatch) -> None:
    def _tx():
        current = ReceivingBatch.objects.filter(pk=batch.pk).first()
        if current is None:
            raise ReceivingProtectedError("دفعة الاستلام المحددة غير موجودة.")
        _assert_batch_in_progress(
            current,
            message="لا يمكن حذف دفعة استلام مكتملة.",
            as_protected=True,
        )
        if current.quality_inspections.exists():
            raise ReceivingProtectedError(
                "لا يمكن حذف دفعة الاستلام لارتباطها بفحوصات جودة مسجلة."
            )
        try:
            current.delete()
        except (ProtectedError, IntegrityError) as exc:
            raise ReceivingProtectedError(
                "لا يمكن حذف دفعة الاستلام لارتباطها بسجلات أخرى في النظام."
            ) from exc

    return run_in_immediate_tx(_tx)


# ---------------------------------------------------------------------------
# QualityInspection
# ---------------------------------------------------------------------------
def create_quality_inspection(
    *,
    receiving_batch: ReceivingBatch,
    inspection_date,
    inspected_by,
    arrival_temperature=None,
    notes: str | None = None,
    created_by=None,
) -> QualityInspection:
    def _tx():
        if receiving_batch is None:
            raise ReceivingValidationError("دفعة الاستلام مطلوبة.", field="receiving_batch")
        batch = ReceivingBatch.objects.filter(pk=receiving_batch.pk).first()
        if batch is None:
            raise ReceivingValidationError("دفعة الاستلام المحددة غير موجودة.", field="receiving_batch")
        _assert_batch_in_progress(
            batch,
            message="لا يمكن إضافة فحص جودة لدفعة استلام مكتملة.",
            field="receiving_batch",
        )
        if inspection_date is None:
            raise ReceivingValidationError("تاريخ الفحص مطلوب.", field="inspection_date")
        if inspected_by is None:
            raise ReceivingValidationError("المستخدم الفاحص مطلوب.", field="inspected_by")
        if not inspected_by.is_active:
            raise ReceivingValidationError("المستخدم الفاحص المحدد غير نشط.", field="inspected_by")

        inspection = QualityInspection(
            receiving_batch=batch,
            inspection_date=inspection_date,
            inspected_by=inspected_by,
            arrival_temperature=arrival_temperature,
            notes=(notes or "").strip() or None,
            created_by=created_by,
        )
        try:
            inspection.full_clean()
            inspection.save()
        except IntegrityError as exc:
            raise ReceivingValidationError("تعذر حفظ فحص الجودة بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return inspection

    return run_in_immediate_tx(_tx)


def update_quality_inspection(
    inspection: QualityInspection,
    *,
    receiving_batch: ReceivingBatch,
    inspection_date,
    inspected_by,
    arrival_temperature=None,
    notes: str | None = None,
) -> QualityInspection:
    def _tx():
        current = QualityInspection.objects.select_related("receiving_batch").filter(pk=inspection.pk).first()
        if current is None:
            raise ReceivingValidationError("فحص الجودة المحدد غير موجود.")
        _assert_batch_in_progress(
            current.receiving_batch,
            message="لا يمكن تعديل فحص جودة تابع لدفعة استلام مكتملة.",
        )
        if is_inspection_consumed_in_production(current):
            raise ReceivingValidationError(
                "لا يمكن تعديل فحص الجودة بعد استهلاك أحد بنوده في الإنتاج."
            )
        if receiving_batch is None:
            raise ReceivingValidationError("دفعة الاستلام مطلوبة.", field="receiving_batch")
        target_batch = ReceivingBatch.objects.filter(pk=receiving_batch.pk).first()
        if target_batch is None:
            raise ReceivingValidationError("دفعة الاستلام المحددة غير موجودة.", field="receiving_batch")
        _assert_batch_in_progress(
            target_batch,
            message="لا يمكن نقل فحص الجودة إلى دفعة استلام مكتملة.",
            field="receiving_batch",
        )
        if inspection_date is None:
            raise ReceivingValidationError("تاريخ الفحص مطلوب.", field="inspection_date")
        if inspected_by is None:
            raise ReceivingValidationError("المستخدم الفاحص مطلوب.", field="inspected_by")
        if not inspected_by.is_active and inspected_by.pk != current.inspected_by_id:
            raise ReceivingValidationError("المستخدم الفاحص المحدد غير نشط.", field="inspected_by")

        current.receiving_batch = target_batch
        current.inspection_date = inspection_date
        current.inspected_by = inspected_by
        current.arrival_temperature = arrival_temperature
        current.notes = (notes or "").strip() or None
        try:
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise ReceivingValidationError("تعذر تحديث فحص الجودة بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


def delete_quality_inspection(inspection: QualityInspection) -> None:
    def _tx():
        current = QualityInspection.objects.select_related("receiving_batch").filter(pk=inspection.pk).first()
        if current is None:
            raise ReceivingProtectedError("فحص الجودة المحدد غير موجود.")
        _assert_batch_in_progress(
            current.receiving_batch,
            message="لا يمكن حذف فحص جودة تابع لدفعة استلام مكتملة.",
            as_protected=True,
        )
        if current.items.exists():
            raise ReceivingProtectedError(
                "لا يمكن حذف فحص الجودة لاحتوائه على بنود فحص مسجلة."
            )
        try:
            current.delete()
        except (ProtectedError, IntegrityError) as exc:
            raise ReceivingProtectedError(
                "لا يمكن حذف فحص الجودة لارتباطه بسجلات أخرى في النظام."
            ) from exc

    return run_in_immediate_tx(_tx)


# ---------------------------------------------------------------------------
# QualityInspectionItem
# ---------------------------------------------------------------------------
def _validate_item_quantities(
    *,
    received_quantity,
    accepted_quantity,
    rejected_quantity,
    waste_quantity,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    rec = _parse_qty(received_quantity, "received_quantity", "الكمية المستلمة", allow_zero=False)
    acc = _parse_qty(accepted_quantity, "accepted_quantity", "الكمية المقبولة", allow_zero=True)
    rej = _parse_qty(rejected_quantity, "rejected_quantity", "الكمية المرفوضة", allow_zero=True)
    wst = _parse_qty(waste_quantity, "waste_quantity", "كمية الهالك", allow_zero=True)

    total = (acc + rej + wst).quantize(Decimal("0.001"))
    if rec != total:
        raise ReceivingValidationError(
            f"اختلال توازن كميات الفحص: المستلمة ({rec} كجم) يجب أن تساوي "
            f"المقبولة ({acc}) + المرفوضة ({rej}) + الهالك ({wst}) = {total} كجم."
        )
    return rec, acc, rej, wst


def create_inspection_item(
    *,
    quality_inspection: QualityInspection,
    fish_species,
    received_quantity,
    accepted_quantity,
    rejected_quantity,
    waste_quantity,
    rejection_reason: str | None = None,
    notes: str | None = None,
    created_by=None,
) -> QualityInspectionItem:
    def _tx():
        if quality_inspection is None:
            raise ReceivingValidationError("فحص الجودة مطلوب.", field="quality_inspection")
        inspection = (
            QualityInspection.objects.select_related("receiving_batch")
            .filter(pk=quality_inspection.pk)
            .first()
        )
        if inspection is None:
            raise ReceivingValidationError("فحص الجودة المحدد غير موجود.", field="quality_inspection")
        _assert_batch_in_progress(
            inspection.receiving_batch,
            message="لا يمكن إضافة بنود فحص إلى دفعة استلام مكتملة.",
            field="quality_inspection",
        )
        if fish_species is None:
            raise ReceivingValidationError("نوع السمك مطلوب.", field="fish_species")
        if not fish_species.is_active:
            raise ReceivingValidationError("نوع السمك المحدد غير نشط.", field="fish_species")

        if QualityInspectionItem.objects.filter(
            quality_inspection=inspection,
            fish_species=fish_species,
        ).exists():
            raise ReceivingValidationError(
                "يوجد بند فحص مسجل بالفعل لنفس نوع السمك في هذا الفحص.",
                field="fish_species",
            )

        rec, acc, rej, wst = _validate_item_quantities(
            received_quantity=received_quantity,
            accepted_quantity=accepted_quantity,
            rejected_quantity=rejected_quantity,
            waste_quantity=waste_quantity,
        )

        item = QualityInspectionItem(
            quality_inspection=inspection,
            fish_species=fish_species,
            received_quantity=rec,
            accepted_quantity=acc,
            rejected_quantity=rej,
            waste_quantity=wst,
            rejection_reason=(rejection_reason or "").strip() or None,
            notes=(notes or "").strip() or None,
            created_by=created_by,
        )
        try:
            item.full_clean()
            item.save()
        except IntegrityError as exc:
            raise ReceivingValidationError("تعذر حفظ بند فحص الجودة بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return item

    return run_in_immediate_tx(_tx)


def update_inspection_item(
    item: QualityInspectionItem,
    *,
    quality_inspection: QualityInspection,
    fish_species,
    received_quantity,
    accepted_quantity,
    rejected_quantity,
    waste_quantity,
    rejection_reason: str | None = None,
    notes: str | None = None,
) -> QualityInspectionItem:
    def _tx():
        current = QualityInspectionItem.objects.select_related(
            "quality_inspection",
            "quality_inspection__receiving_batch",
            "fish_species",
        ).filter(pk=item.pk).first()
        if current is None:
            raise ReceivingValidationError("بند فحص الجودة المحدد غير موجود.")
        _assert_batch_in_progress(
            current.quality_inspection.receiving_batch,
            message="لا يمكن تعديل بند فحص تابع لدفعة استلام مكتملة.",
        )

        if quality_inspection is None:
            raise ReceivingValidationError("فحص الجودة مطلوب.", field="quality_inspection")
        target_inspection = (
            QualityInspection.objects.select_related("receiving_batch")
            .filter(pk=quality_inspection.pk)
            .first()
        )
        if target_inspection is None:
            raise ReceivingValidationError("فحص الجودة المحدد غير موجود.", field="quality_inspection")
        _assert_batch_in_progress(
            target_inspection.receiving_batch,
            message="لا يمكن نقل بند الفحص إلى دفعة استلام مكتملة.",
            field="quality_inspection",
        )
        if fish_species is None:
            raise ReceivingValidationError("نوع السمك مطلوب.", field="fish_species")
        if not fish_species.is_active and fish_species.pk != current.fish_species_id:
            raise ReceivingValidationError("نوع السمك المحدد غير نشط.", field="fish_species")

        consumed = get_item_consumed_quantity(current)
        if consumed > Decimal("0.000"):
            if target_inspection.pk != current.quality_inspection_id:
                raise ReceivingValidationError(
                    "لا يمكن نقل بند فحص مستهلك في الإنتاج إلى فحص آخر.",
                    field="quality_inspection",
                )
            if fish_species.pk != current.fish_species_id:
                raise ReceivingValidationError(
                    "لا يمكن تغيير نوع السمك لبند فحص مستهلك في الإنتاج.",
                    field="fish_species",
                )

        if (
            QualityInspectionItem.objects.filter(
                quality_inspection=target_inspection,
                fish_species=fish_species,
            )
            .exclude(pk=current.pk)
            .exists()
        ):
            raise ReceivingValidationError(
                "يوجد بند فحص مسجل بالفعل لنفس نوع السمك في هذا الفحص.",
                field="fish_species",
            )

        rec, acc, rej, wst = _validate_item_quantities(
            received_quantity=received_quantity,
            accepted_quantity=accepted_quantity,
            rejected_quantity=rejected_quantity,
            waste_quantity=waste_quantity,
        )

        if consumed > Decimal("0.000") and acc < consumed:
            raise ReceivingValidationError(
                f"الكمية المقبولة ({acc} كجم) لا يمكن أن تقل عن الكمية المستهلكة بالفعل في الإنتاج ({consumed} كجم).",
                field="accepted_quantity",
            )

        current.quality_inspection = target_inspection
        current.fish_species = fish_species
        current.received_quantity = rec
        current.accepted_quantity = acc
        current.rejected_quantity = rej
        current.waste_quantity = wst
        current.rejection_reason = (rejection_reason or "").strip() or None
        current.notes = (notes or "").strip() or None
        try:
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise ReceivingValidationError("تعذر تحديث بند فحص الجودة بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


def delete_inspection_item(item: QualityInspectionItem) -> None:
    def _tx():
        current = QualityInspectionItem.objects.select_related(
            "quality_inspection__receiving_batch"
        ).filter(pk=item.pk).first()
        if current is None:
            raise ReceivingProtectedError("بند فحص الجودة المحدد غير موجود.")
        _assert_batch_in_progress(
            current.quality_inspection.receiving_batch,
            message="لا يمكن حذف بند فحص تابع لدفعة استلام مكتملة.",
            as_protected=True,
        )
        if ProductionBatchInput.objects.filter(quality_inspection_item_id=current.pk).exists():
            raise ReceivingProtectedError(
                "لا يمكن حذف بند فحص الجودة لارتباطه بمدخلات دفعات إنتاج."
            )
        try:
            current.delete()
        except (ProtectedError, IntegrityError) as exc:
            raise ReceivingProtectedError(
                "لا يمكن حذف بند فحص الجودة لارتباطه بسجلات أخرى في النظام."
            ) from exc

    return run_in_immediate_tx(_tx)
