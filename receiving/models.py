"""receiving – raw-fish receiving and quality inspection.

Source of truth: Lucidchart page "FishFactory ERP – Version 1 (Revised)".
All quantities are in kilograms.

Service-layer rules (NOT enforced by these models):
  * For each inspection item, SUM(ProductionBatchInput.quantity_used) <= accepted_quantity.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Round

from accounts.models import AuditMixin


class ReceivingBatchStatus(models.TextChoices):
    IN_PROGRESS = "IN_PROGRESS", "قيد الفحص"
    COMPLETED = "COMPLETED", "مكتملة"


class ReceivingBatch(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    batch_code = models.CharField(verbose_name="رقم الدفعة", max_length=60, unique=True)
    supplier = models.ForeignKey(
        "parties.Supplier", verbose_name="المورّد",
        on_delete=models.PROTECT, related_name="receiving_batches",
    )
    trip_reference = models.CharField(verbose_name="مرجع رحلة الصيد", max_length=100, null=True, blank=True)
    delivery_note_no = models.CharField(verbose_name="رقم إذن التسليم", max_length=60, null=True, blank=True)
    vehicle_number = models.CharField(verbose_name="رقم العربية / المركبة", max_length=60, null=True, blank=True)
    box_count = models.PositiveIntegerField(verbose_name="عدد الصناديق (BOXs)", default=0)
    box_weight_kg = models.DecimalField(
        verbose_name="وزن الصندوق (كجم)", max_digits=10, decimal_places=3, default=Decimal("55.000")
    )
    received_weight_kg = models.DecimalField(
        verbose_name="إجمالي الوزن المستلم (كجم)", max_digits=14, decimal_places=3, default=Decimal("0.000")
    )
    received_at = models.DateTimeField(verbose_name="تاريخ الاستلام")
    status = models.CharField(
        verbose_name="الحالة",
        max_length=20,
        choices=ReceivingBatchStatus.choices,
        default=ReceivingBatchStatus.IN_PROGRESS,
    )
    completed_at = models.DateTimeField(verbose_name="تاريخ الإتمام", null=True, blank=True)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="تم الإتمام بواسطة",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="completed_receiving_batches",
    )
    notes = models.TextField(verbose_name="ملاحظات", null=True, blank=True)

    class Meta:
        verbose_name = "دفعة استلام"
        verbose_name_plural = "دفعات الاستلام"

    def __str__(self):
        return self.batch_code


class QualityInspection(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    receiving_batch = models.ForeignKey(
        "receiving.ReceivingBatch", verbose_name="دفعة الاستلام",
        on_delete=models.PROTECT, related_name="quality_inspections",
    )
    inspection_date = models.DateTimeField(verbose_name="تاريخ الفحص")
    inspected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="تم الفحص بواسطة",
        on_delete=models.PROTECT, related_name="quality_inspections",
    )
    arrival_temperature = models.DecimalField(
        verbose_name="درجة حرارة الوصول", max_digits=5, decimal_places=2, null=True, blank=True
    )
    notes = models.TextField(verbose_name="ملاحظات", null=True, blank=True)

    class Meta:
        verbose_name = "فحص جودة"
        verbose_name_plural = "فحوصات الجودة"

    def __str__(self):
        return f"QI-{self.pk}"


class QualityInspectionItem(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    quality_inspection = models.ForeignKey(
        "receiving.QualityInspection", verbose_name="فحص الجودة",
        on_delete=models.PROTECT, related_name="items",
    )
    fish_species = models.ForeignKey(
        "catalog.FishSpecies", verbose_name="نوع السمك",
        on_delete=models.PROTECT, related_name="quality_inspection_items",
    )
    received_quantity = models.DecimalField(
        verbose_name="الكمية المستلمة (كجم)", max_digits=14, decimal_places=3
    )
    accepted_quantity = models.DecimalField(
        verbose_name="الكمية المقبولة (كجم)", max_digits=14, decimal_places=3
    )
    rejected_quantity = models.DecimalField(
        verbose_name="الكمية المرفوضة (كجم)", max_digits=14, decimal_places=3
    )
    waste_quantity = models.DecimalField(
        verbose_name="كمية الهالك (كجم)", max_digits=14, decimal_places=3
    )
    rejection_reason = models.CharField(verbose_name="سبب الرفض", max_length=200, null=True, blank=True)
    notes = models.TextField(verbose_name="ملاحظات", null=True, blank=True)

    class Meta:
        verbose_name = "بند فحص جودة"
        verbose_name_plural = "بنود فحص الجودة"
        constraints = [
            models.UniqueConstraint(
                fields=["quality_inspection", "fish_species"],
                name="uniq_qii_inspection_species",
            ),
            models.CheckConstraint(condition=Q(received_quantity__gt=0), name="chk_qii_received_gt_0"),
            models.CheckConstraint(condition=Q(accepted_quantity__gte=0), name="chk_qii_accepted_gte_0"),
            models.CheckConstraint(condition=Q(rejected_quantity__gte=0), name="chk_qii_rejected_gte_0"),
            models.CheckConstraint(condition=Q(waste_quantity__gte=0), name="chk_qii_waste_gte_0"),
            # received = accepted + rejected + waste.  SQLite stores DECIMAL as floating point,
            # so the sum is rounded to the 3-decimal quantity precision before comparing.
            models.CheckConstraint(
                condition=Q(
                    received_quantity=Round(
                        F("accepted_quantity") + F("rejected_quantity") + F("waste_quantity"), 3
                    )
                ),
                name="chk_qii_received_balance",
            ),
        ]

    def __str__(self):
        return f"QII-{self.pk}"


class ReceivingInvoice(AuditMixin):
    """Supplier receiving invoice recording received fish weights, prices, and total value."""

    id = models.BigAutoField(primary_key=True)
    invoice_number = models.CharField(verbose_name="رقم فاتورة الاستلام", max_length=60, unique=True)
    receiving_batch = models.OneToOneField(
        "receiving.ReceivingBatch",
        verbose_name="الكمية المستلمة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="receiving_invoice",
    )
    supplier = models.ForeignKey(
        "parties.Supplier",
        verbose_name="المورّد",
        on_delete=models.PROTECT,
        related_name="receiving_invoices",
    )
    invoice_date = models.DateTimeField(verbose_name="تاريخ الفاتورة", db_index=True)
    vehicle_number = models.CharField(verbose_name="رقم المركبة", max_length=60, null=True, blank=True)
    total_weight_kg = models.DecimalField(
        verbose_name="إجمالي الوزن (كجم)",
        max_digits=14,
        decimal_places=3,
        default=Decimal("0.000"),
    )
    total_amount = models.DecimalField(
        verbose_name="إجمالي الفاتورة",
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    payment_type = models.CharField(
        verbose_name="نوع السداد",
        max_length=12,
        choices=(("CREDIT", "آجل"), ("PAID", "مدفوعة بالكامل")),
        default="CREDIT",
    )
    paid_amount = models.DecimalField(
        verbose_name="المبلغ المسدد",
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    notes = models.TextField(verbose_name="ملاحظات", null=True, blank=True)
    attachment = models.FileField(
        verbose_name="صورة / مرفق الفاتورة",
        upload_to="invoice_attachments/%Y/%m/",
        null=True,
        blank=True,
    )

    @property
    def remaining_amount(self) -> Decimal:
        tot = self.total_amount or Decimal("0.0000")
        paid = self.paid_amount or Decimal("0.0000")
        rem = tot - paid
        return rem if rem > Decimal("0") else Decimal("0.0000")

    class Meta:
        verbose_name = "فاتورة استلام"
        verbose_name_plural = "فواتير الاستلام"
        ordering = ("-invoice_date", "-id")

    def __str__(self):
        return self.invoice_number


class ReceivingInvoiceItem(models.Model):
    """Line item inside a ReceivingInvoice for one fish species weight & unit price."""

    id = models.BigAutoField(primary_key=True)
    receiving_invoice = models.ForeignKey(
        "receiving.ReceivingInvoice",
        verbose_name="فاتورة الاستلام",
        on_delete=models.CASCADE,
        related_name="items",
    )
    fish_species = models.ForeignKey(
        "catalog.FishSpecies",
        verbose_name="نوع السمك",
        on_delete=models.PROTECT,
        related_name="receiving_invoice_items",
    )
    quantity_kg = models.DecimalField(verbose_name="الكمية / الوزن (كجم)", max_digits=14, decimal_places=3)
    unit_price = models.DecimalField(
        verbose_name="سعر الكيلو",
        max_digits=14,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    line_total = models.DecimalField(
        verbose_name="إجمالي البند",
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    notes = models.CharField(verbose_name="ملاحظات", max_length=255, null=True, blank=True)

    class Meta:
        verbose_name = "بند فاتورة استلام"
        verbose_name_plural = "بنود فواتير الاستلام"
        constraints = [
            models.CheckConstraint(condition=Q(quantity_kg__gt=0), name="chk_rcvinvitem_qty_gt_0"),
            models.CheckConstraint(condition=Q(unit_price__gte=0), name="chk_rcvinvitem_price_gte_0"),
        ]

    def __str__(self):
        return f"{self.receiving_invoice_id} - {self.fish_species_id} ({self.quantity_kg} كجم)"