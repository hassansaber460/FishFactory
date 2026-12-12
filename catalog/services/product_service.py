from decimal import Decimal, InvalidOperation

from django.db import IntegrityError

from catalog.models import FishGrade, FishSize, Product
from catalog.services.exceptions import CatalogValidationError
from core.db import immediate_tx
from inventory.models import StockLot


def product_has_stock_lots(product: Product) -> bool:
    """Return True if any StockLot references this product."""
    if not product or not product.pk:
        return False
    return StockLot.objects.filter(product_id=product.pk).exists()


def _parse_net_weight(value) -> Decimal:
    try:
        weight = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CatalogValidationError("صيغة صافي وزن الصندوق غير صالحة.", field="net_weight_per_box") from exc
    if weight <= Decimal("0"):
        raise CatalogValidationError(
            "يجب أن يكون صافي وزن الصندوق (كجم) أكبر من صفر.",
            field="net_weight_per_box",
        )
    return weight


def _parse_optional_box_weight(value, field: str, label: str) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        weight = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CatalogValidationError(f"صيغة {label} غير صالحة.", field=field) from exc
    if not weight.is_finite() or weight <= Decimal("0"):
        raise CatalogValidationError(f"يجب أن يكون {label} أكبر من صفر.", field=field)
    return weight.quantize(Decimal("0.001"))


def _validate_product_rules(
    *,
    code: str,
    fish_size: FishSize,
    fish_grade: FishGrade,
    net_weight_per_box,
    min_box_weight=None,
    max_box_weight=None,
    instance_pk=None,
) -> tuple[Decimal, Decimal | None, Decimal | None]:
    if not code:
        raise CatalogValidationError("كود المنتج مطلوب.", field="code")
    if fish_size is None:
        raise CatalogValidationError("مقاس السمك مطلوب.", field="fish_size")
    if not fish_size.fish_species.is_active:
        if instance_pk is None or not Product.objects.filter(pk=instance_pk, fish_size_id=fish_size.pk).exists():
            raise CatalogValidationError("نوع السمك المرتبط بمقاس السمك المحدد غير نشط.", field="fish_size")
    if fish_grade is None:
        raise CatalogValidationError("درجة الجودة مطلوبة.", field="fish_grade")
    if not fish_grade.is_active:
        if instance_pk is None or not Product.objects.filter(pk=instance_pk, fish_grade_id=fish_grade.pk).exists():
            raise CatalogValidationError("درجة الجودة المحددة غير نشطة.", field="fish_grade")

    weight = _parse_net_weight(net_weight_per_box)
    min_w = _parse_optional_box_weight(min_box_weight, "min_box_weight", "الحد الأدنى لوزن الصندوق (كجم)")
    max_w = _parse_optional_box_weight(max_box_weight, "max_box_weight", "الحد الأقصى لوزن الصندوق (كجم)")

    if min_w is not None and max_w is not None and min_w > max_w:
        raise CatalogValidationError(
            "الحد الأدنى لوزن الصندوق لا يمكن أن يتجاوز الحد الأقصى.",
            field="min_box_weight",
        )
    if min_w is not None and weight < min_w:
        raise CatalogValidationError(
            "صافي وزن الصندوق القياسي لا يمكن أن يقل عن الحد الأدنى للصندوق.",
            field="net_weight_per_box",
        )
    if max_w is not None and weight > max_w:
        raise CatalogValidationError(
            "صافي وزن الصندوق القياسي لا يمكن أن يتجاوز الحد الأقصى للصندوق.",
            field="net_weight_per_box",
        )

    code_qs = Product.objects.filter(code=code)
    if instance_pk is not None:
        code_qs = code_qs.exclude(pk=instance_pk)
    if code_qs.exists():
        raise CatalogValidationError("يوجد منتج مسجل بنفس الكود بالفعل.", field="code")

    combo_qs = Product.objects.filter(fish_size=fish_size, fish_grade=fish_grade)
    if instance_pk is not None:
        combo_qs = combo_qs.exclude(pk=instance_pk)
    if combo_qs.exists():
        raise CatalogValidationError(
            "يوجد منتج مسجل بالفعل لنفس مقاس السمك ودرجة الجودة."
        )

    return weight, min_w, max_w


@immediate_tx
def create_product(
    *,
    code: str,
    fish_size: FishSize,
    fish_grade: FishGrade,
    net_weight_per_box,
    min_box_weight=None,
    max_box_weight=None,
    description: str | None = None,
    is_active: bool = True,
) -> Product:
    normalized_code = (code or "").strip()
    weight, min_w, max_w = _validate_product_rules(
        code=normalized_code,
        fish_size=fish_size,
        fish_grade=fish_grade,
        net_weight_per_box=net_weight_per_box,
        min_box_weight=min_box_weight,
        max_box_weight=max_box_weight,
    )

    product = Product(
        code=normalized_code,
        fish_size=fish_size,
        fish_grade=fish_grade,
        net_weight_per_box=weight,
        min_box_weight=min_w,
        max_box_weight=max_w,
        description=(description or "").strip() or None,
        is_active=bool(is_active),
    )
    try:
        product.full_clean()
        product.save()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر حفظ المنتج بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return product


@immediate_tx
def update_product(
    product: Product,
    *,
    code: str,
    fish_size: FishSize,
    fish_grade: FishGrade,
    net_weight_per_box,
    min_box_weight=None,
    max_box_weight=None,
    description: str | None = None,
    is_active: bool = True,
) -> Product:
    normalized_code = (code or "").strip()
    weight, min_w, max_w = _validate_product_rules(
        code=normalized_code,
        fish_size=fish_size,
        fish_grade=fish_grade,
        net_weight_per_box=net_weight_per_box,
        min_box_weight=min_box_weight,
        max_box_weight=max_box_weight,
        instance_pk=product.pk,
    )

    # Critical Product Rule: net_weight_per_box is immutable once StockLot records exist.
    # Read the stored weight (the passed instance may already carry the new
    # value, e.g. after ModelForm validation) and only look for StockLots when
    # the weight actually changes: one query instead of two in the common case.
    stored_weight = (
        Product.objects.filter(pk=product.pk)
        .values_list("net_weight_per_box", flat=True)
        .get()
    )
    if weight != stored_weight and product_has_stock_lots(product):
        raise CatalogValidationError(
            "لا يمكن تغيير صافي وزن الصندوق (كجم) بعد ارتباط المنتج بلوطات مخزون.",
            field="net_weight_per_box",
        )

    product.code = normalized_code
    product.fish_size = fish_size
    product.fish_grade = fish_grade
    product.net_weight_per_box = weight
    product.min_box_weight = min_w
    product.max_box_weight = max_w
    product.description = (description or "").strip() or None
    product.is_active = bool(is_active)

    try:
        product.full_clean()
        product.save()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر تحديث المنتج بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return product


@immediate_tx
def set_product_active(product: Product, is_active: bool) -> Product:
    product.is_active = bool(is_active)
    product.save(update_fields=["is_active"])
    return product
