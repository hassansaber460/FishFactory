from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError
from django.db.models import Sum
from django.utils import timezone

from catalog.models import Product, StorageLocation
from core.db import run_in_immediate_tx
from inventory.models import (
    ProductionBatch,
    ProductionBatchInput,
    ProductionBatchStatus,
    StockLot,
    StockLotBox,
    StockLotStatus,
)
from inventory.services.exceptions import InventoryValidationError
from inventory.services.posting_service import post_receipt_in_tx
from receiving.models import QualityInspectionItem, ReceivingBatchStatus

DEFAULT_FREEZING_HOURS = 8


def can_user_edit_freezing_schedule(user) -> bool:
    """Authorized managers (active staff/superuser) may adjust the default +8h freezing expectation."""
    return bool(
        user is not None
        and getattr(user, "is_authenticated", False)
        and getattr(user, "is_active", False)
        and (getattr(user, "is_superuser", False) or getattr(user, "is_staff", False))
    )


def _format_kg_clean(value: Decimal) -> str:
    norm = value.normalize()
    text = format(norm, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def calculate_box_packaging(
    product: Product,
    *,
    box_count: int | None = None,
    total_quantity: Decimal | None = None,
) -> dict:
    """
    Compute individual box weights (StockLotBox payload) and separate-box note
    respecting configurable Product min/max/standard box weights without losing or merging stock.
    """
    std_w = product.net_weight_per_box.quantize(Decimal("0.001"))
    min_w = product.min_box_weight.quantize(Decimal("0.001")) if product.min_box_weight else None
    max_w = product.max_box_weight.quantize(Decimal("0.001")) if product.max_box_weight else None

    if total_quantity is not None:
        total_dec = total_quantity.quantize(Decimal("0.001"))
        if total_dec <= Decimal("0.000"):
            raise InventoryValidationError("الكمية المنتجة يجب أن تكون أكبر من صفر.")
        full_count = int(total_dec // std_w)
        rem = (total_dec - (Decimal(full_count) * std_w)).quantize(Decimal("0.001"))
        boxes = []
        for idx in range(1, full_count + 1):
            boxes.append(
                {
                    "box_number": idx,
                    "weight_kg": std_w,
                    "is_separate": False,
                    "notes": None,
                }
            )
        separate_note = None
        if rem > Decimal("0.000"):
            if max_w is not None and rem > max_w:
                raise InventoryValidationError(
                    f"الوزن المتبقي للصندوق المنفصل ({_format_kg_clean(rem)} كجم) يتجاوز الحد الأقصى المسموح ({_format_kg_clean(max_w)} كجم)."
                )
            separate_note = f"صندوق منفصل يحتوي على {_format_kg_clean(rem)} كجم."
            boxes.append(
                {
                    "box_number": len(boxes) + 1,
                    "weight_kg": rem,
                    "is_separate": True,
                    "notes": separate_note,
                }
            )
        return {
            "total_quantity": total_dec,
            "box_count": len(boxes),
            "boxes": boxes,
            "separate_note": separate_note,
        }

    if box_count is None or box_count <= 0:
        raise InventoryValidationError("عدد الصناديق يجب أن يكون أكبر من صفر.")
    boxes = [
        {
            "box_number": idx,
            "weight_kg": std_w,
            "is_separate": False,
            "notes": None,
        }
        for idx in range(1, box_count + 1)
    ]
    return {
        "total_quantity": (Decimal(box_count) * std_w).quantize(Decimal("0.001")),
        "box_count": box_count,
        "boxes": boxes,
        "separate_note": None,
    }


def _parse_decimal(value, field: str, label: str, *, allow_zero: bool = False) -> Decimal:
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise InventoryValidationError(f"صيغة {label} غير صالحة.", field=field) from exc
    if not dec.is_finite():
        raise InventoryValidationError(f"قيمة {label} غير صالحة.", field=field)
    if allow_zero:
        if dec < Decimal("0"):
            raise InventoryValidationError(f"{label} لا يمكن أن تكون سالبة.", field=field)
    else:
        if dec <= Decimal("0"):
            raise InventoryValidationError(f"{label} يجب أن تكون أكبر من صفر.", field=field)
    if dec.as_tuple().exponent < -3:
        raise InventoryValidationError(f"{label} لا يمكن أن تتجاوز 3 منازل عشرية.", field=field)
    return dec.quantize(Decimal("0.001"))


def _validate_freezer_location(location: StorageLocation):
    if location is None:
        raise InventoryValidationError("موقع التجميد مطلوب.", field="freezing_location")
    if location.location_type != StorageLocation.LocationType.FREEZER:
        raise InventoryValidationError(
            "يجب أن يكون موقع التجميد من نوع فريزر (FREEZER) فقط.",
            field="freezing_location",
        )
    if not location.is_active:
        raise InventoryValidationError(
            "موقع التجميد المحدد غير نشط.",
            field="freezing_location",
        )


def create_production_batch(
    *,
    batch_code: str,
    freezing_location: StorageLocation,
    started_at=None,
    expected_freezing_ended_at=None,
    waste_quantity=Decimal("0.000"),
    notes: str | None = None,
    created_by=None,
) -> ProductionBatch:
    def _tx():
        code = (batch_code or "").strip()
        if not code:
            raise InventoryValidationError("رقم دفعة الإنتاج مطلوب.", field="batch_code")
        if ProductionBatch.objects.filter(batch_code=code).exists():
            raise InventoryValidationError("توجد دفعة إنتاج مسجلة بنفس الرقم بالفعل.", field="batch_code")
        _validate_freezer_location(freezing_location)
        actual_start = started_at or timezone.now()
        if timezone.is_naive(actual_start):
            actual_start = timezone.make_aware(actual_start, timezone.get_current_timezone())

        default_expected = actual_start + timedelta(hours=DEFAULT_FREEZING_HOURS)
        if expected_freezing_ended_at is not None:
            exp_end = expected_freezing_ended_at
            if timezone.is_naive(exp_end):
                exp_end = timezone.make_aware(exp_end, timezone.get_current_timezone())
            if exp_end != default_expected and created_by is not None and not can_user_edit_freezing_schedule(created_by):
                raise InventoryValidationError(
                    "ليس لديك صلاحية لتعديل وقت انتهاء التجميد المتوقع الافتراضي.",
                    field="expected_freezing_ended_at",
                )
        else:
            exp_end = default_expected

        if exp_end <= actual_start:
            raise InventoryValidationError(
                "وقت انتهاء التجميد المتوقع يجب أن يكون بعد وقت البدء.",
                field="expected_freezing_ended_at",
            )

        waste = _parse_decimal(waste_quantity, "waste_quantity", "كمية الهالك", allow_zero=True)

        batch = ProductionBatch(
            batch_code=code,
            freezing_location=freezing_location,
            started_at=actual_start,
            expected_freezing_ended_at=exp_end,
            ended_at=None,
            status=ProductionBatchStatus.IN_PROGRESS,
            waste_quantity=waste,
            notes=(notes or "").strip() or None,
            created_by=created_by,
        )
        try:
            batch.full_clean()
            batch.save()
        except IntegrityError as exc:
            raise InventoryValidationError("تعذر حفظ دفعة الإنتاج بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return batch

    return run_in_immediate_tx(_tx)


def update_production_batch(
    batch: ProductionBatch,
    *,
    batch_code: str,
    freezing_location: StorageLocation,
    started_at,
    expected_freezing_ended_at=None,
    waste_quantity,
    notes: str | None = None,
    performed_by=None,
) -> ProductionBatch:
    def _tx():
        current = ProductionBatch.objects.get(pk=batch.pk)
        if current.status != ProductionBatchStatus.IN_PROGRESS:
            raise InventoryValidationError("لا يمكن تعديل دفعة إنتاج مكتملة أو ملغاة.")
        code = (batch_code or "").strip()
        if not code:
            raise InventoryValidationError("رقم دفعة الإنتاج مطلوب.", field="batch_code")
        if ProductionBatch.objects.filter(batch_code=code).exclude(pk=current.pk).exists():
            raise InventoryValidationError("توجد دفعة إنتاج مسجلة بنفس الرقم بالفعل.", field="batch_code")
        _validate_freezer_location(freezing_location)
        if started_at is None:
            raise InventoryValidationError("وقت البدء مطلوب.", field="started_at")
        actual_start = started_at
        if timezone.is_naive(actual_start):
            actual_start = timezone.make_aware(actual_start, timezone.get_current_timezone())

        if expected_freezing_ended_at is not None:
            exp_end = expected_freezing_ended_at
            if timezone.is_naive(exp_end):
                exp_end = timezone.make_aware(exp_end, timezone.get_current_timezone())
            if (
                current.expected_freezing_ended_at != exp_end
                and performed_by is not None
                and not can_user_edit_freezing_schedule(performed_by)
            ):
                raise InventoryValidationError(
                    "ليس لديك صلاحية لتعديل وقت انتهاء التجميد المتوقع.",
                    field="expected_freezing_ended_at",
                )
        else:
            exp_end = current.expected_freezing_ended_at or (actual_start + timedelta(hours=DEFAULT_FREEZING_HOURS))

        if exp_end <= actual_start:
            raise InventoryValidationError(
                "وقت انتهاء التجميد المتوقع يجب أن يكون بعد وقت البدء.",
                field="expected_freezing_ended_at",
            )

        waste = _parse_decimal(waste_quantity, "waste_quantity", "كمية الهالك", allow_zero=True)

        current.batch_code = code
        current.freezing_location = freezing_location
        current.started_at = actual_start
        current.expected_freezing_ended_at = exp_end
        current.waste_quantity = waste
        current.notes = (notes or "").strip() or None
        try:
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise InventoryValidationError("تعذر تحديث دفعة الإنتاج بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


def _validate_inspection_item_availability(
    *,
    qii_id: int,
    requested_qty: Decimal,
    exclude_input_pk=None,
) -> QualityInspectionItem:
    qii = (
        QualityInspectionItem.objects.select_related(
            "fish_species",
            "quality_inspection",
            "quality_inspection__receiving_batch",
        )
        .filter(pk=qii_id)
        .first()
    )
    if qii is None:
        raise InventoryValidationError("بند فحص الجودة المحدد غير موجود.", field="quality_inspection_item")
    if qii.quality_inspection.receiving_batch.status != ReceivingBatchStatus.COMPLETED:
        raise InventoryValidationError(
            "لا يمكن استخدام بند فحص جودة في الإنتاج قبل إتمام دفعة الاستلام المرتبطة به.",
            field="quality_inspection_item",
        )
    expected_received = (
        qii.accepted_quantity + qii.rejected_quantity + qii.waste_quantity
    ).quantize(Decimal("0.001"))
    if qii.received_quantity <= Decimal("0.000") or qii.received_quantity != expected_received:
        raise InventoryValidationError(
            "بيانات وكميات بند فحص الجودة غير متوازنة أو غير صالحة للاستخدام في الإنتاج.",
            field="quality_inspection_item",
        )
    if qii.accepted_quantity <= Decimal("0.000"):
        raise InventoryValidationError(
            "بند فحص الجودة المحدد لا يحتوي على كمية مقبولة متاحة للإنتاج.",
            field="quality_inspection_item",
        )
    consumed_qs = ProductionBatchInput.objects.filter(
        quality_inspection_item_id=qii.pk
    ).exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
    if exclude_input_pk is not None:
        consumed_qs = consumed_qs.exclude(pk=exclude_input_pk)
    consumed_total = consumed_qs.aggregate(total=Sum("quantity_used"))["total"] or Decimal("0.000")
    remaining = qii.accepted_quantity - consumed_total
    if consumed_total + requested_qty > qii.accepted_quantity:
        raise InventoryValidationError(
            f"الكمية المطلوبة ({requested_qty} كجم) تتجاوز الرصيد المتاح من بند الفحص "
            f"({remaining} كجم؛ المقبول {qii.accepted_quantity} كجم والمستخدم في الدفعات {consumed_total} كجم).",
            field="quantity_used",
        )
    return qii


def add_batch_input(
    batch: ProductionBatch,
    *,
    quality_inspection_item: QualityInspectionItem,
    quantity_used,
    created_by=None,
) -> ProductionBatchInput:
    def _tx():
        current_batch = ProductionBatch.objects.filter(pk=batch.pk).first()
        if current_batch is None:
            raise InventoryValidationError("دفعة الإنتاج المحددة غير موجودة.")
        if current_batch.status != ProductionBatchStatus.IN_PROGRESS:
            raise InventoryValidationError("لا يمكن إضافة مدخلات إلا لدفعة إنتاج قيد التنفيذ (IN_PROGRESS).")
        if quality_inspection_item is None:
            raise InventoryValidationError("بند فحص الجودة مطلوب.", field="quality_inspection_item")
        qty = _parse_decimal(quantity_used, "quantity_used", "الكمية المستخدمة")

        if ProductionBatchInput.objects.filter(
            production_batch=current_batch,
            quality_inspection_item_id=quality_inspection_item.pk,
        ).exists():
            raise InventoryValidationError(
                "بند فحص الجودة هذا مضاف بالفعل إلى دفعة الإنتاج.",
                field="quality_inspection_item",
            )

        qii = _validate_inspection_item_availability(
            qii_id=quality_inspection_item.pk,
            requested_qty=qty,
        )

        batch_input = ProductionBatchInput(
            production_batch=current_batch,
            quality_inspection_item=qii,
            quantity_used=qty,
            created_by=created_by,
        )
        try:
            batch_input.full_clean()
            batch_input.save()
        except IntegrityError as exc:
            raise InventoryValidationError("تعذر حفظ مدخل دفعة الإنتاج بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return batch_input

    return run_in_immediate_tx(_tx)


def update_batch_input(
    batch_input: ProductionBatchInput,
    *,
    quality_inspection_item: QualityInspectionItem,
    quantity_used,
) -> ProductionBatchInput:
    def _tx():
        current_input = (
            ProductionBatchInput.objects.select_related("production_batch")
            .filter(pk=batch_input.pk)
            .first()
        )
        if current_input is None:
            raise InventoryValidationError("مدخل دفعة الإنتاج المحدد غير موجود.")
        if current_input.production_batch.status != ProductionBatchStatus.IN_PROGRESS:
            raise InventoryValidationError("لا يمكن تعديل مدخلات دفعة إنتاج مكتملة أو ملغاة.")
        if quality_inspection_item is None:
            raise InventoryValidationError("بند فحص الجودة مطلوب.", field="quality_inspection_item")
        qty = _parse_decimal(quantity_used, "quantity_used", "الكمية المستخدمة")

        if (
            ProductionBatchInput.objects.filter(
                production_batch=current_input.production_batch,
                quality_inspection_item_id=quality_inspection_item.pk,
            )
            .exclude(pk=current_input.pk)
            .exists()
        ):
            raise InventoryValidationError(
                "بند فحص الجودة هذا مضاف بالفعل إلى دفعة الإنتاج.",
                field="quality_inspection_item",
            )

        qii = _validate_inspection_item_availability(
            qii_id=quality_inspection_item.pk,
            requested_qty=qty,
            exclude_input_pk=current_input.pk,
        )

        current_input.quality_inspection_item = qii
        current_input.quantity_used = qty
        try:
            current_input.full_clean()
            current_input.save()
        except IntegrityError as exc:
            raise InventoryValidationError("تعذر تحديث مدخل دفعة الإنتاج بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current_input

    return run_in_immediate_tx(_tx)


def remove_batch_input(batch_input: ProductionBatchInput) -> None:
    def _tx():
        current_input = (
            ProductionBatchInput.objects.select_related("production_batch")
            .filter(pk=batch_input.pk)
            .first()
        )
        if current_input is None:
            raise InventoryValidationError("مدخل دفعة الإنتاج المحدد غير موجود.")
        if current_input.production_batch.status != ProductionBatchStatus.IN_PROGRESS:
            raise InventoryValidationError("لا يمكن حذف مدخلات دفعة إنتاج مكتملة أو ملغاة.")
        current_input.delete()

    return run_in_immediate_tx(_tx)


def complete_production_batch(
    batch: ProductionBatch,
    *,
    ended_at,
    waste_quantity,
    lot_specs: list[dict],
    performed_by,
) -> tuple[ProductionBatch, list[StockLot]]:
    """
    Atomically validate the entire production batch, generate StockLots, post RECEIPT
    movements + balances into the freezing location, and transition batch to COMPLETED.
    """
    def _tx():
        if performed_by is None or getattr(performed_by, "pk", None) is None:
            raise InventoryValidationError("المستخدم المنفّذ لإتمام الدفعة مطلوب.")
        current = (
            ProductionBatch.objects.select_related("freezing_location")
            .filter(pk=batch.pk)
            .first()
        )
        if current is None:
            raise InventoryValidationError("دفعة الإنتاج المحددة غير موجودة.")
        if current.status != ProductionBatchStatus.IN_PROGRESS:
            raise InventoryValidationError("لا يمكن إتمام إلا دفعة إنتاج قيد التنفيذ (IN_PROGRESS).")
        _validate_freezer_location(current.freezing_location)

        if ended_at is None:
            raise InventoryValidationError("وقت الانتهاء مطلوب لإتمام الدفعة.", field="ended_at")
        if ended_at <= current.started_at:
            raise InventoryValidationError(
                "يجب أن يكون وقت الانتهاء لاحقاً لوقت بدء الدفعة.",
                field="ended_at",
            )

        waste_dec = _parse_decimal(waste_quantity, "waste_quantity", "كمية الهالك", allow_zero=True)

        inputs = list(
            current.inputs.select_related(
                "quality_inspection_item__fish_species",
                "quality_inspection_item__quality_inspection__receiving_batch",
            )
        )
        if not inputs:
            raise InventoryValidationError("لا يمكن إتمام دفعة إنتاج بدون مدخلات أسماك مسجلة.")
        input_by_species: dict[int, Decimal] = {}
        species_names: dict[int, str] = {}
        for inp in inputs:
            _validate_inspection_item_availability(
                qii_id=inp.quality_inspection_item_id,
                requested_qty=Decimal("0.000"),
            )
            sp = inp.quality_inspection_item.fish_species
            input_by_species[sp.pk] = (
                input_by_species.get(sp.pk, Decimal("0.000")) + inp.quantity_used
            ).quantize(Decimal("0.001"))
            species_names[sp.pk] = sp.name_ar

        total_input = sum((inp.quantity_used for inp in inputs), Decimal("0.000")).quantize(Decimal("0.001"))
        supplied_species_ids = set(input_by_species.keys())

        if not lot_specs:
            raise InventoryValidationError("يجب إضافة لوط مخزون واحد على الأقل عند إتمام دفعة الإنتاج.")

        seen_codes = set()
        prepared_lots = []
        output_by_species: dict[int, Decimal] = {}
        total_output = Decimal("0.000")

        for idx, spec in enumerate(lot_specs, start=1):
            lot_code = (spec.get("lot_code") or "").strip()
            if not lot_code:
                raise InventoryValidationError(f"كود اللوط مطلوب في السطر #{idx}.")
            if lot_code in seen_codes:
                raise InventoryValidationError(f"كود اللوط '{lot_code}' مكرر داخل نفس العملية.")
            seen_codes.add(lot_code)

            if StockLot.objects.filter(lot_code=lot_code).exists():
                raise InventoryValidationError(f"كود اللوط '{lot_code}' مستخدم بالفعل في لوط آخر.")

            product_obj = spec.get("product")
            if product_obj is None:
                raise InventoryValidationError(f"المنتج مطلوب في السطر #{idx}.")
            product_pk = getattr(product_obj, "pk", product_obj)
            product = (
                Product.objects.select_related("fish_size__fish_species")
                .filter(pk=product_pk)
                .first()
            )
            if product is None:
                raise InventoryValidationError(f"المنتج المحدد غير موجود في السطر #{idx}.")
            if not product.is_active:
                raise InventoryValidationError(
                    f"المنتج '{product.code}' غير نشط ولا يمكن استخدامه في إتمام دفعة الإنتاج."
                )
            if product.net_weight_per_box <= Decimal("0.000"):
                raise InventoryValidationError(
                    f"صافي وزن الصندوق للمنتج '{product.code}' غير صالح."
                )

            sp_id = product.fish_size.fish_species_id
            if sp_id not in supplied_species_ids:
                raise InventoryValidationError(
                    f"نوع السمك للمنتج '{product.code}' غير متوافق مع الأنواع الموردة في مدخلات الدفعة."
                )

            raw_boxes = spec.get("box_count")
            raw_total_qty = spec.get("total_quantity")
            if raw_total_qty not in (None, ""):
                total_qty_dec = _parse_decimal(raw_total_qty, "total_quantity", f"الكمية الفعلية للوط في السطر #{idx}")
                pkg = calculate_box_packaging(product, total_quantity=total_qty_dec)
            else:
                try:
                    box_count = int(raw_boxes)
                except (TypeError, ValueError) as exc:
                    raise InventoryValidationError(f"عدد الصناديق غير صالح في السطر #{idx}.") from exc
                pkg = calculate_box_packaging(product, box_count=box_count)

            box_count = pkg["box_count"]
            quantity_produced = pkg["total_quantity"]
            boxes_payload = pkg["boxes"]
            separate_note = pkg["separate_note"]
            user_note = (spec.get("notes") or "").strip()
            combined_notes = "\n".join(part for part in [separate_note, user_note] if part) or None
            if quantity_produced <= Decimal("0.000"):
                raise InventoryValidationError(f"الكمية المنتجة يجب أن تكون موجبة في السطر #{idx}.")

            produced_at = spec.get("produced_at") or ended_at
            if timezone.is_naive(produced_at):
                produced_at = timezone.make_aware(produced_at, timezone.get_current_timezone())
            if produced_at < current.started_at:
                raise InventoryValidationError(
                    f"تاريخ إنتاج اللوط في السطر #{idx} لا يمكن أن يسبق وقت بدء الدفعة."
                )
            freezing_started_at = spec.get("freezing_started_at")
            freezing_ended_at = spec.get("freezing_ended_at")
            expected_freezing_ended_at = spec.get("expected_freezing_ended_at")
            if freezing_started_at is None:
                raise InventoryValidationError(
                    f"وقت بدء التجميد مطلوب في السطر #{idx}."
                )
            if freezing_ended_at is None:
                raise InventoryValidationError(
                    f"وقت انتهاء التجميد مطلوب في السطر #{idx}."
                )
            if timezone.is_naive(freezing_started_at):
                freezing_started_at = timezone.make_aware(
                    freezing_started_at, timezone.get_current_timezone()
                )
            if timezone.is_naive(freezing_ended_at):
                freezing_ended_at = timezone.make_aware(
                    freezing_ended_at, timezone.get_current_timezone()
                )
            if expected_freezing_ended_at is None:
                expected_freezing_ended_at = (
                    current.expected_freezing_ended_at
                    or (freezing_started_at + timedelta(hours=DEFAULT_FREEZING_HOURS))
                )
            elif timezone.is_naive(expected_freezing_ended_at):
                expected_freezing_ended_at = timezone.make_aware(
                    expected_freezing_ended_at, timezone.get_current_timezone()
                )
            default_lot_exp = freezing_started_at + timedelta(hours=DEFAULT_FREEZING_HOURS)
            if (
                expected_freezing_ended_at != default_lot_exp
                and expected_freezing_ended_at != current.expected_freezing_ended_at
                and not can_user_edit_freezing_schedule(performed_by)
            ):
                raise InventoryValidationError(
                    f"ليس لديك صلاحية لتعديل وقت انتهاء التجميد المتوقع في السطر #{idx}."
                )
            if freezing_ended_at < freezing_started_at:
                raise InventoryValidationError(
                    f"وقت انتهاء التجميد لا يمكن أن يسبق وقت بدء التجميد في السطر #{idx}."
                )
            expiry_date = spec.get("expiry_date")
            if expiry_date is not None:
                produced_date = (
                    timezone.localdate(produced_at)
                    if timezone.is_aware(produced_at)
                    else produced_at.date()
                )
                if expiry_date <= produced_date:
                    raise InventoryValidationError(
                        f"تاريخ الصلاحية يجب أن يكون بعد تاريخ الإنتاج في السطر #{idx}."
                    )

            lot_status = spec.get("status") or StockLotStatus.AVAILABLE
            if lot_status not in StockLotStatus.values:
                raise InventoryValidationError(f"حالة اللوط غير صالحة في السطر #{idx}.")

            output_by_species[sp_id] = (
                output_by_species.get(sp_id, Decimal("0.000")) + quantity_produced
            ).quantize(Decimal("0.001"))
            total_output = (total_output + quantity_produced).quantize(Decimal("0.001"))
            prepared_lots.append(
                {
                    "lot_code": lot_code,
                    "product": product,
                    "quantity_produced": quantity_produced,
                    "box_count": box_count,
                    "boxes_payload": boxes_payload,
                    "notes": combined_notes,
                    "freezing_started_at": freezing_started_at,
                    "expected_freezing_ended_at": expected_freezing_ended_at,
                    "freezing_ended_at": freezing_ended_at,
                    "produced_at": produced_at,
                    "expiry_date": expiry_date,
                    "status": lot_status,
                }
            )

        for sp_id, sp_out in output_by_species.items():
            sp_in = input_by_species.get(sp_id, Decimal("0.000"))
            if sp_out > sp_in:
                raise InventoryValidationError(
                    f"إجمالي المخرجات لنوع السمك ({species_names.get(sp_id, sp_id)}: {sp_out} كجم) "
                    f"يتجاوز الكمية المدخلة منه في الدفعة ({sp_in} كجم)."
                )

        if total_input != (total_output + waste_dec).quantize(Decimal("0.001")):
            raise InventoryValidationError(
                f"اختلال توازن الكتلة: إجمالي المدخلات ({total_input} كجم) لا يساوي "
                f"إجمالي المخرجات ({total_output} كجم) + الهالك ({waste_dec} كجم) = {total_output + waste_dec} كجم."
            )

        created_lots = []
        try:
            for item in prepared_lots:
                lot = StockLot(
                    lot_code=item["lot_code"],
                    production_batch=current,
                    product=item["product"],
                    quantity_produced=item["quantity_produced"],
                    box_count=item["box_count"],
                    freezing_started_at=item["freezing_started_at"],
                    expected_freezing_ended_at=item["expected_freezing_ended_at"],
                    freezing_ended_at=item["freezing_ended_at"],
                    produced_at=item["produced_at"],
                    expiry_date=item["expiry_date"],
                    status=item["status"],
                    notes=item["notes"],
                    created_by=performed_by,
                )
                lot.full_clean()
                lot.save()
                for box_row in item["boxes_payload"]:
                    box = StockLotBox(
                        stock_lot=lot,
                        box_number=box_row["box_number"],
                        weight_kg=box_row["weight_kg"],
                        is_separate=box_row["is_separate"],
                        notes=box_row["notes"],
                    )
                    box.full_clean()
                    box.save()
                post_receipt_in_tx(
                    stock_lot=lot,
                    to_location=current.freezing_location,
                    quantity=lot.quantity_produced,
                    performed_by=performed_by,
                    occurred_at=lot.produced_at,
                    notes=f"إنتاج دفعة {current.batch_code}",
                )
                created_lots.append(lot)

            current.status = ProductionBatchStatus.COMPLETED
            current.ended_at = ended_at
            current.waste_quantity = waste_dec
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise InventoryValidationError(
                "تعذر إتمام دفعة الإنتاج وحفظ السجلات بسبب تعارض مع قيود قاعدة البيانات."
            ) from exc
        return current, created_lots

    return run_in_immediate_tx(_tx)


def cancel_production_batch(batch: ProductionBatch, *, notes: str | None = None) -> ProductionBatch:
    def _tx():
        current = ProductionBatch.objects.get(pk=batch.pk)
        if current.status != ProductionBatchStatus.IN_PROGRESS:
            raise InventoryValidationError("لا يمكن إلغاء إلا دفعة إنتاج قيد التنفيذ (IN_PROGRESS).")
        if current.stock_lots.exists():
            raise InventoryValidationError("لا يمكن إلغاء دفعة إنتاج تحتوي على لوطات مخزون صادرة.")

        current.status = ProductionBatchStatus.CANCELLED
        extra_note = (notes or "").strip()
        if extra_note:
            current.notes = f"{current.notes}\nسبب الإلغاء: {extra_note}".strip() if current.notes else f"سبب الإلغاء: {extra_note}"
        current.full_clean()
        current.save()
        return current

    return run_in_immediate_tx(_tx)


def set_stock_lot_status(
    stock_lot: StockLot,
    status: str,
    *,
    performed_by,
    reason: str,
) -> StockLot:
    """
    Transition a StockLot cleanly between AVAILABLE, QUARANTINE, and BLOCKED,
    preserving balances and recording user, timestamp, and reason in LogEntry.
    """
    def _tx():
        current = StockLot.objects.get(pk=stock_lot.pk)
        if status not in StockLotStatus.values:
            raise InventoryValidationError("حالة لوط المخزون المحددة غير صالحة.", field="status")
        if performed_by is None or getattr(performed_by, "pk", None) is None:
            raise InventoryValidationError("المستخدم المنفّذ لتغيير حالة اللوط مطلوب.")
        normalized_reason = (reason or "").strip()
        if not normalized_reason:
            raise InventoryValidationError("سبب تغيير حالة اللوط مطلوب.", field="reason")
        if status == current.status:
            raise InventoryValidationError("الحالة المختارة مطابقة للحالة الحالية للوط.", field="status")

        old_label = current.get_status_display()
        current.status = status
        current.full_clean()
        current.save(update_fields=["status", "updated_at"])
        new_label = current.get_status_display()

        LogEntry.objects.log_actions(
            user_id=performed_by.pk,
            queryset=[current],
            action_flag=CHANGE,
            change_message=f"تغيير الحالة من ({old_label}) إلى ({new_label}) — السبب: {normalized_reason}",
        )
        return current

    return run_in_immediate_tx(_tx)
