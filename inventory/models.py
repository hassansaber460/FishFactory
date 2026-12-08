"""inventory – storage hierarchy, production batches, stock lots, balances and movements.

Source of truth: Lucidchart page "FishFactory ERP – Version 1 (Revised)".
All stored quantities are in kilograms, except StockLot.box_count.

Service-layer rules (NOT enforced by these models; SQLite cannot enforce them reliably):
  Production
    * SUM(ProductionBatchInput.quantity_used) <= accepted_quantity of each inspection item.
    * Every output StockLot product's species is among the species supplied to its batch.
    * Exact mass balance, validated when a ProductionBatch becomes COMPLETED:
        SUM(ProductionBatchInput.quantity_used)
          = SUM(StockLot.quantity_produced) + ProductionBatch.waste_quantity
    * StockLot.quantity_produced = box_count x Product.net_weight_per_box.
    * StockLot.expiry_date > produced_at (DATE vs DATETIME comparison, so no DB CHECK).
    * ProductionBatch.freezing_location must reference a FREEZER location.
  Storage
    * Parent/child type validity: COLD_ROOM > ROW > RACK > SHELF > POSITION; FREEZER has no
      children.  (The root-type/parent_id rule IS a database CHECK below.)
    * StockBalance rows may exist only at FREEZER, COLD_ROOM or POSITION locations.
    * A balance is physical stock at its own location only; never add parent + child twice.
    * A location with a non-zero balance cannot be deactivated or deleted.
  Stock posting (one centralised service; SQLite BEGIN IMMEDIATE, WAL, busy timeout)
    * Conditional source decrement, bounded retries, movement + balance in one transaction.
    * Reconciliation: each StockBalance equals the signed sum of its StockMovements.
    * Movements are insert-only (the service exposes no update / delete).
  Dispatch / reversal
    * SALE_ISSUE only when the invoice is APPROVED; net dispatched <= invoice item quantity.
    * SALE_ISSUE: StockLot.product must equal SalesInvoiceItem.product.
    * REVERSAL: references an original non-REVERSAL movement; a REVERSAL cannot itself be
      reversed; same StockLot, equal quantity, mirrored from/to locations, and
      sales_invoice_item copied from the original where applicable.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from accounts.models import AuditMixin


class LocationType(models.TextChoices):
    FREEZER = "FREEZER", "فريزر"
    COLD_ROOM = "COLD_ROOM", "غرفة تبريد"
    ROW = "ROW", "صف"
    RACK = "RACK", "حامل"
    SHELF = "SHELF", "رف"
    POSITION = "POSITION", "موضع"


class ProductionBatchStatus(models.TextChoices):
    IN_PROGRESS = "IN_PROGRESS", "قيد التنفيذ"
    COMPLETED = "COMPLETED", "مكتملة"
    CANCELLED = "CANCELLED", "ملغاة"


class StockLotStatus(models.TextChoices):
    AVAILABLE = "AVAILABLE", "متاح"
    QUARANTINE = "QUARANTINE", "حجر"
    BLOCKED = "BLOCKED", "محظور"


class MovementType(models.TextChoices):
    RECEIPT = "RECEIPT", "استلام"
    TRANSFER = "TRANSFER", "تحويل"
    SALE_ISSUE = "SALE_ISSUE", "صرف للبيع"
    ADJUSTMENT = "ADJUSTMENT", "تسوية"
    REVERSAL = "REVERSAL", "عكس حركة"


_ROOT_LOCATION_TYPES = [LocationType.FREEZER, LocationType.COLD_ROOM]


class StorageLocation(models.Model):
    id = models.BigAutoField(primary_key=True)
    parent = models.ForeignKey(
        "self", verbose_name="الموقع الأب", null=True, blank=True,
        on_delete=models.PROTECT, related_name="children",
    )
    code = models.CharField(verbose_name="الكود الكامل للموقع", max_length=60, unique=True)
    name = models.CharField(verbose_name="الاسم", max_length=125)
    location_type = models.CharField(
        verbose_name="نوع الموقع", max_length=20, choices=LocationType.choices
    )
    capacity_kg = models.DecimalField(
        verbose_name="السعة (كجم)", max_digits=14, decimal_places=3, null=True, blank=True
    )
    temperature_min = models.DecimalField(
        verbose_name="درجة الحرارة الدنيا", max_digits=5, decimal_places=2, null=True, blank=True
    )
    temperature_max = models.DecimalField(
        verbose_name="درجة الحرارة القصوى", max_digits=5, decimal_places=2, null=True, blank=True
    )
    is_active = models.BooleanField(verbose_name="نشط")

    class Meta:
        verbose_name = "موقع تخزين"
        verbose_name_plural = "مواقع التخزين"
        constraints = [
            models.CheckConstraint(
                condition=Q(location_type__in=[t.value for t in LocationType]),
                name="chk_storagelocation_type_allowed",
            ),
            # (location_type IN (FREEZER, COLD_ROOM)) = (parent_id IS NULL)
            models.CheckConstraint(
                condition=(
                    (Q(location_type__in=_ROOT_LOCATION_TYPES) & Q(parent__isnull=True))
                    | (~Q(location_type__in=_ROOT_LOCATION_TYPES) & Q(parent__isnull=False))
                ),
                name="chk_storagelocation_root_iff_no_parent",
            ),
            models.CheckConstraint(
                condition=~Q(parent=F("id")),
                name="chk_storagelocation_parent_ne_self",
            ),
            models.CheckConstraint(
                condition=(
                    Q(temperature_min__isnull=True)
                    | Q(temperature_max__isnull=True)
                    | Q(temperature_min__lte=F("temperature_max"))
                ),
                name="chk_storagelocation_temp_min_lte_max",
            ),
            # temperature_min/max are NULL unless the type is FREEZER or COLD_ROOM
            models.CheckConstraint(
                condition=(
                    Q(location_type__in=_ROOT_LOCATION_TYPES)
                    | (Q(temperature_min__isnull=True) & Q(temperature_max__isnull=True))
                ),
                name="chk_storagelocation_temp_only_on_roots",
            ),
        ]

    def __str__(self):
        return self.code


class ProductionBatch(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    batch_code = models.CharField(verbose_name="رقم دفعة الإنتاج", max_length=60, unique=True)
    freezing_location = models.ForeignKey(
        "inventory.StorageLocation", verbose_name="موقع التجميد",
        on_delete=models.PROTECT, related_name="production_batches",
    )
    started_at = models.DateTimeField(verbose_name="وقت البدء")
    ended_at = models.DateTimeField(verbose_name="وقت الانتهاء", null=True, blank=True)
    status = models.CharField(
        verbose_name="الحالة", max_length=20, choices=ProductionBatchStatus.choices
    )
    waste_quantity = models.DecimalField(
        verbose_name="كمية الهالك (كجم)", max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    notes = models.TextField(verbose_name="ملاحظات", null=True, blank=True)

    class Meta:
        verbose_name = "دفعة إنتاج"
        verbose_name_plural = "دفعات الإنتاج"
        constraints = [
            models.CheckConstraint(condition=Q(waste_quantity__gte=0), name="chk_productionbatch_waste_gte_0"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gt=F("started_at")),
                name="chk_productionbatch_ended_after_started",
            ),
        ]

    def __str__(self):
        return self.batch_code


class ProductionBatchInput(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    production_batch = models.ForeignKey(
        "inventory.ProductionBatch", verbose_name="دفعة الإنتاج",
        on_delete=models.PROTECT, related_name="inputs",
    )
    quality_inspection_item = models.ForeignKey(
        "receiving.QualityInspectionItem", verbose_name="بند فحص الجودة",
        on_delete=models.PROTECT, related_name="production_inputs",
    )
    quantity_used = models.DecimalField(
        verbose_name="الكمية المستخدمة (كجم)", max_digits=14, decimal_places=3
    )

    class Meta:
        verbose_name = "مدخل دفعة إنتاج"
        verbose_name_plural = "مدخلات دفعات الإنتاج"
        constraints = [
            models.UniqueConstraint(
                fields=["production_batch", "quality_inspection_item"],
                name="uniq_pbinput_batch_inspectionitem",
            ),
            models.CheckConstraint(condition=Q(quantity_used__gt=0), name="chk_pbinput_quantity_used_gt_0"),
        ]

    def __str__(self):
        return f"{self.production_batch_id}/{self.quality_inspection_item_id}"


class StockLot(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    lot_code = models.CharField(verbose_name="كود اللوط", max_length=60, unique=True)
    production_batch = models.ForeignKey(
        "inventory.ProductionBatch", verbose_name="دفعة الإنتاج",
        on_delete=models.PROTECT, related_name="stock_lots",
    )
    product = models.ForeignKey(
        "catalog.Product", verbose_name="المنتج",
        on_delete=models.PROTECT, related_name="stock_lots",
    )
    quantity_produced = models.DecimalField(
        verbose_name="الكمية المنتجة (كجم)", max_digits=14, decimal_places=3
    )
    box_count = models.IntegerField(verbose_name="عدد الصناديق")
    produced_at = models.DateTimeField(verbose_name="تاريخ الإنتاج")
    expiry_date = models.DateField(verbose_name="تاريخ الصلاحية", null=True, blank=True)
    status = models.CharField(verbose_name="الحالة", max_length=20, choices=StockLotStatus.choices)

    class Meta:
        verbose_name = "لوط مخزون"
        verbose_name_plural = "لوطات المخزون"
        constraints = [
            models.CheckConstraint(condition=Q(quantity_produced__gt=0), name="chk_stocklot_quantity_produced_gt_0"),
        ]

    def __str__(self):
        return self.lot_code


class StockBalance(models.Model):
    """Physical stock of one lot at one location (never an aggregate of child locations)."""

    id = models.BigAutoField(primary_key=True)
    stock_lot = models.ForeignKey(
        "inventory.StockLot", verbose_name="لوط المخزون",
        on_delete=models.PROTECT, related_name="balances",
    )
    storage_location = models.ForeignKey(
        "inventory.StorageLocation", verbose_name="موقع التخزين",
        on_delete=models.PROTECT, related_name="balances",
    )
    quantity_on_hand = models.DecimalField(
        verbose_name="الكمية المتاحة (كجم)", max_digits=14, decimal_places=3
    )
    updated_at = models.DateTimeField(verbose_name="آخر تحديث")

    class Meta:
        verbose_name = "رصيد مخزون"
        verbose_name_plural = "أرصدة المخزون"
        constraints = [
            models.UniqueConstraint(
                fields=["stock_lot", "storage_location"],
                name="uniq_stockbalance_lot_location",
            ),
            models.CheckConstraint(condition=Q(quantity_on_hand__gte=0), name="chk_stockbalance_qty_gte_0"),
        ]

    def __str__(self):
        return f"{self.stock_lot_id}@{self.storage_location_id}"


class StockMovement(AuditMixin):
    """Insert-only ledger row (the insert-only rule is a service-layer rule)."""

    id = models.BigAutoField(primary_key=True)
    stock_lot = models.ForeignKey(
        "inventory.StockLot", verbose_name="لوط المخزون",
        on_delete=models.PROTECT, related_name="movements",
    )
    movement_type = models.CharField(
        verbose_name="نوع الحركة", max_length=20, choices=MovementType.choices
    )
    from_location = models.ForeignKey(
        "inventory.StorageLocation", verbose_name="من موقع", null=True, blank=True,
        on_delete=models.PROTECT, related_name="movements_out",
    )
    to_location = models.ForeignKey(
        "inventory.StorageLocation", verbose_name="إلى موقع", null=True, blank=True,
        on_delete=models.PROTECT, related_name="movements_in",
    )
    quantity = models.DecimalField(verbose_name="الكمية (كجم)", max_digits=14, decimal_places=3)
    occurred_at = models.DateTimeField(verbose_name="وقت الحدوث")
    sales_invoice_item = models.ForeignKey(
        "sales.SalesInvoiceItem", verbose_name="بند فاتورة البيع", null=True, blank=True,
        on_delete=models.PROTECT, related_name="stock_movements",
    )
    # ERD: FK + AK, cardinality 0..1 to 0..1  -> one-to-one: an original is reversed at most once.
    reversal_of = models.OneToOneField(
        "self", verbose_name="عكس للحركة", null=True, blank=True,
        on_delete=models.PROTECT, related_name="reversal",
    )
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="نُفّذت بواسطة",
        on_delete=models.PROTECT, related_name="performed_stock_movements",
    )
    notes = models.TextField(verbose_name="ملاحظات", null=True, blank=True)

    class Meta:
        verbose_name = "حركة مخزون"
        verbose_name_plural = "حركات المخزون"
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="chk_stockmovement_quantity_gt_0"),
            # RECEIPT: to only
            models.CheckConstraint(
                condition=~Q(movement_type=MovementType.RECEIPT)
                | (Q(to_location__isnull=False) & Q(from_location__isnull=True)),
                name="chk_stockmovement_receipt_shape",
            ),
            # TRANSFER: from + to, different
            models.CheckConstraint(
                condition=~Q(movement_type=MovementType.TRANSFER)
                | (
                    Q(from_location__isnull=False)
                    & Q(to_location__isnull=False)
                    & ~Q(from_location=F("to_location"))
                ),
                name="chk_stockmovement_transfer_shape",
            ),
            # SALE_ISSUE: from only; sales_invoice_item and from_location required
            models.CheckConstraint(
                condition=~Q(movement_type=MovementType.SALE_ISSUE)
                | (
                    Q(from_location__isnull=False)
                    & Q(to_location__isnull=True)
                    & Q(sales_invoice_item__isnull=False)
                ),
                name="chk_stockmovement_sale_issue_shape",
            ),
            # ADJUSTMENT: exactly one of from / to
            models.CheckConstraint(
                condition=~Q(movement_type=MovementType.ADJUSTMENT)
                | (
                    (Q(from_location__isnull=False) & Q(to_location__isnull=True))
                    | (Q(from_location__isnull=True) & Q(to_location__isnull=False))
                ),
                name="chk_stockmovement_adjustment_shape",
            ),
            # RECEIPT / TRANSFER / ADJUSTMENT never carry a sales_invoice_item
            # (SALE_ISSUE requires it; REVERSAL may carry it).
            models.CheckConstraint(
                condition=Q(movement_type__in=[MovementType.SALE_ISSUE, MovementType.REVERSAL])
                | Q(sales_invoice_item__isnull=True),
                name="chk_stockmovement_item_only_on_issue_or_reversal",
            ),
            # REVERSAL: reversal_of required
            models.CheckConstraint(
                condition=~Q(movement_type=MovementType.REVERSAL) | Q(reversal_of__isnull=False),
                name="chk_stockmovement_reversal_requires_original",
            ),
        ]

    def __str__(self):
        return f"{self.movement_type} #{self.pk}"