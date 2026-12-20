"""sales – sales invoicing.

Source of truth: Lucidchart page "FishFactory ERP – Version 1 (Revised)".
Quantities are in kilograms.  No tax structures exist in V1.

Service-layer rules (NOT enforced by these models):
  * Approving an invoice never deducts stock; stock is issued only by SALE_ISSUE
    movements after approval (see the inventory app).
  * Item quantity and price are locked once the invoice is APPROVED.
  * An APPROVED invoice can be CANCELLED only when its net dispatched quantity is zero.
  * Invoice item / dispatch quantities are whole multiples of Product.net_weight_per_box.
  * subtotal_amount = SUM(SalesInvoiceItem.line_total); it already reflects item discounts.
  * line_total = quantity x unit_price - discount_amount (rounding rule not defined in the
    ERD, so it is not a database CHECK).
  * SalesAdditionalExpense is a customer-borne charge; it inherits the invoice currency
    and exchange rate and is included in additional_expense_total.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from django.db.models.functions import Round

from accounts.models import AuditMixin


class SaleType(models.TextChoices):
    LOCAL = "LOCAL", "محلي"
    EXPORT = "EXPORT", "تصدير"


class InvoiceStatus(models.TextChoices):
    DRAFT = "DRAFT", "مسودة"
    APPROVED = "APPROVED", "معتمدة"
    CANCELLED = "CANCELLED", "ملغاة"


class PaymentType(models.TextChoices):
    PAID = "PAID", "مدفوعة بالكامل"
    CREDIT = "CREDIT", "آجل"


class DeliveryTerm(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(verbose_name="الرمز", max_length=60, unique=True)
    name_ar = models.CharField(verbose_name="شرط التسليم", max_length=255)
    sort_order = models.SmallIntegerField(verbose_name="ترتيب العرض", default=0)
    is_active = models.BooleanField(verbose_name="نشط", default=True)

    class Meta:
        verbose_name = "شرط تسليم"
        verbose_name_plural = "شروط التسليم"
        ordering = ("sort_order", "name_ar")

    def __str__(self):
        return self.name_ar


class ExpenseType(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(verbose_name="الرمز", max_length=60, unique=True)
    name_ar = models.CharField(verbose_name="الاسم بالعربية", max_length=125)
    default_unit_price = models.DecimalField(
        verbose_name="السعر الافتراضي",
        max_digits=20,
        decimal_places=4,
        default=Decimal("0"),
    )
    is_active = models.BooleanField(verbose_name="نشط")

    class Meta:
        verbose_name = "نوع مصروف"
        verbose_name_plural = "أنواع المصروفات"

    def __str__(self):
        return self.name_ar


class SalesInvoice(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    invoice_number = models.CharField(verbose_name="رقم الفاتورة", max_length=60, unique=True)
    customer = models.ForeignKey(
        "parties.Customer", verbose_name="العميل",
        on_delete=models.PROTECT, related_name="sales_invoices",
    )
    currency = models.ForeignKey(
        "catalog.Currency", verbose_name="العملة",
        on_delete=models.PROTECT, related_name="sales_invoices",
    )
    sale_type = models.CharField(verbose_name="نوع البيع", max_length=10, choices=SaleType.choices)
    invoice_date = models.DateTimeField(verbose_name="تاريخ الفاتورة")
    due_date = models.DateField(verbose_name="تاريخ الاستحقاق", null=True, blank=True)
    exchange_rate = models.DecimalField(verbose_name="سعر الصرف", max_digits=20, decimal_places=10)
    status = models.CharField(verbose_name="الحالة", max_length=20, choices=InvoiceStatus.choices)
    payment_type = models.CharField(
        verbose_name="نوع السداد",
        max_length=12,
        choices=PaymentType.choices,
        default=PaymentType.CREDIT,
    )
    paid_amount = models.DecimalField(
        verbose_name="المبلغ المسدد",
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    destination_country = models.CharField(verbose_name="بلد الوجهة", max_length=100, null=True, blank=True)
    container_number = models.CharField(verbose_name="رقم الحاوية", max_length=60, null=True, blank=True)
    incoterm = models.CharField(verbose_name="شرط التسليم (إنكوترمز)", max_length=10, null=True, blank=True)
    delivery_terms = models.ManyToManyField(
        "sales.DeliveryTerm",
        verbose_name="شروط التسليم الاختيارية",
        blank=True,
        related_name="sales_invoices",
    )
    subtotal_amount = models.DecimalField(verbose_name="الإجمالي الفرعي", max_digits=18, decimal_places=4)
    additional_expense_total = models.DecimalField(
        verbose_name="إجمالي المصروفات الإضافية", max_digits=18, decimal_places=4
    )
    total_amount = models.DecimalField(verbose_name="الإجمالي", max_digits=18, decimal_places=4)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="اعتمدها",
        null=True, blank=True, on_delete=models.PROTECT, related_name="approved_sales_invoices",
    )
    approved_at = models.DateTimeField(verbose_name="تاريخ الاعتماد", null=True, blank=True)
    notes = models.TextField(verbose_name="ملاحظات", null=True, blank=True)
    attachment = models.FileField(
        verbose_name="صورة / مرفق الفاتورة",
        upload_to="invoice_attachments/%Y/%m/",
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "فاتورة بيع"
        verbose_name_plural = "فواتير البيع"
        constraints = [
            models.CheckConstraint(condition=Q(exchange_rate__gt=0), name="chk_salesinvoice_exchange_rate_gt_0"),
            # total_amount = subtotal_amount + additional_expense_total (rounded to 4 decimals
            # because SQLite stores DECIMAL as floating point).
            models.CheckConstraint(
                condition=Q(
                    total_amount=Round(F("subtotal_amount") + F("additional_expense_total"), 4)
                ),
                name="chk_salesinvoice_total_equals_parts",
            ),
            models.CheckConstraint(condition=Q(paid_amount__gte=0), name="chk_salesinvoice_paid_amount_gte_0"),
        ]

    @property
    def remaining_amount(self) -> Decimal:
        total = self.total_amount or Decimal("0.0000")
        paid = self.paid_amount or Decimal("0.0000")
        rem = total - paid
        return rem if rem > Decimal("0") else Decimal("0.0000")

    def __str__(self):
        return self.invoice_number


class SalesInvoiceItem(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    sales_invoice = models.ForeignKey(
        "sales.SalesInvoice", verbose_name="الفاتورة",
        on_delete=models.PROTECT, related_name="items",
    )
    product = models.ForeignKey(
        "catalog.Product", verbose_name="المنتج",
        on_delete=models.PROTECT, related_name="sales_invoice_items",
    )
    stock_lot = models.ForeignKey(
        "inventory.StockLot",
        verbose_name="بالتة المخزون المحدد",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sales_invoice_items",
    )
    storage_location = models.ForeignKey(
        "catalog.StorageLocation",
        verbose_name="الثلاجة / موقع التخزين المحدد",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sales_invoice_items",
    )
    quantity = models.DecimalField(verbose_name="الكمية (كجم)", max_digits=14, decimal_places=3)
    unit_price = models.DecimalField(verbose_name="سعر الوحدة", max_digits=18, decimal_places=4)
    discount_amount = models.DecimalField(verbose_name="قيمة الخصم", max_digits=18, decimal_places=4)
    line_total = models.DecimalField(verbose_name="إجمالي البند", max_digits=18, decimal_places=4)

    class Meta:
        verbose_name = "بند فاتورة بيع"
        verbose_name_plural = "بنود فواتير البيع"
        constraints = [
            models.UniqueConstraint(fields=["sales_invoice", "product"], name="uniq_salesinvoiceitem_invoice_product"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="chk_salesinvoiceitem_quantity_gt_0"),
        ]

    def __str__(self):
        return f"{self.sales_invoice_id}/{self.product_id}"


class SalesAdditionalExpense(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    sales_invoice = models.ForeignKey(
        "sales.SalesInvoice", verbose_name="الفاتورة",
        on_delete=models.PROTECT, related_name="additional_expenses",
    )
    expense_type = models.ForeignKey(
        "sales.ExpenseType", verbose_name="نوع المصروف",
        on_delete=models.PROTECT, related_name="additional_expenses",
    )
    quantity = models.DecimalField(verbose_name="الكمية", max_digits=14, decimal_places=3)
    unit_price = models.DecimalField(verbose_name="سعر الوحدة", max_digits=18, decimal_places=4)
    line_total = models.DecimalField(verbose_name="إجمالي المصروف", max_digits=18, decimal_places=4)
    notes = models.TextField(verbose_name="ملاحظات", null=True, blank=True)

    class Meta:
        verbose_name = "مصروف إضافي على فاتورة"
        verbose_name_plural = "المصروفات الإضافية للفواتير"
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="chk_salesadditionalexpense_quantity_gt_0"),
        ]

    def __str__(self):
        return f"{self.sales_invoice_id}/{self.expense_type_id}"


class SalesInvoicePayment(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    sales_invoice = models.ForeignKey(
        "sales.SalesInvoice",
        verbose_name="الفاتورة",
        on_delete=models.CASCADE,
        related_name="payment_logs",
    )
    amount = models.DecimalField(verbose_name="المبلغ المسدد / المضاف", max_digits=18, decimal_places=4)
    total_paid_after = models.DecimalField(verbose_name="إجمالي المسدد بعد الدفعة", max_digits=18, decimal_places=4)
    remaining_after = models.DecimalField(verbose_name="المتبقي بعد الدفعة", max_digits=18, decimal_places=4)
    payment_type = models.CharField(
        verbose_name="نوع السداد",
        max_length=12,
        choices=PaymentType.choices,
        default=PaymentType.CREDIT,
    )
    paid_at = models.DateTimeField(verbose_name="تاريخ ووقت التسجيل", default=timezone.now)
    notes = models.CharField(verbose_name="ملاحظة", max_length=255, blank=True, default="")

    class Meta:
        verbose_name = "دفعة سداد فاتورة"
        verbose_name_plural = "دفعات سداد الفواتير"
        ordering = ["-paid_at", "-id"]

    def __str__(self):
        return f"{self.sales_invoice_id} - {self.amount} @ {self.paid_at}"


class ManualCompanyInvoice(AuditMixin):
    """Manual invoice for Waste Buyer / Freezing companies (completely independent of freezers/stock lots)."""
    id = models.BigAutoField(primary_key=True)
    customer = models.ForeignKey(
        "parties.Customer",
        verbose_name="الشركة / العميل",
        on_delete=models.PROTECT,
        related_name="manual_invoices",
    )
    invoice_number = models.CharField(verbose_name="رقم الفاتورة", max_length=60, unique=True)
    invoice_date = models.DateTimeField(verbose_name="تاريخ الفاتورة", default=timezone.now)
    currency = models.ForeignKey(
        "catalog.Currency",
        verbose_name="العملة",
        on_delete=models.PROTECT,
        related_name="manual_invoices",
    )
    product = models.ForeignKey(
        "catalog.Product",
        verbose_name="المنتج (اختياري لشركات التجميد)",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="manual_company_invoices",
    )
    description = models.CharField(verbose_name="البيان / نوع السمك", max_length=255)
    box_count = models.PositiveIntegerField(verbose_name="عدد الصناديق", default=0)
    box_weight_kg = models.DecimalField(verbose_name="وزن الصندوق (كجم)", max_digits=10, decimal_places=3, default=Decimal("55.000"))
    quantity_kg = models.DecimalField(verbose_name="الكمية (كجم)", max_digits=14, decimal_places=3, default=Decimal("0.000"))
    unit_price = models.DecimalField(verbose_name="سعر الكيلو", max_digits=18, decimal_places=4, default=Decimal("0.0000"))
    total_amount = models.DecimalField(verbose_name="إجمالي الفاتورة", max_digits=18, decimal_places=4)
    payment_type = models.CharField(
        verbose_name="نوع السداد",
        max_length=12,
        choices=PaymentType.choices,
        default=PaymentType.CREDIT,
    )
    paid_amount = models.DecimalField(verbose_name="المبلغ المسدد", max_digits=18, decimal_places=4, default=Decimal("0.0000"))
    notes = models.TextField(verbose_name="ملاحظات", null=True, blank=True)
    attachment = models.FileField(
        verbose_name="صورة / مرفق الفاتورة",
        upload_to="invoice_attachments/%Y/%m/",
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "فاتورة شركة (تالف / تجميد)"
        verbose_name_plural = "فواتير شركات التالف والتجميد"
        ordering = ["-invoice_date", "-id"]

    @property
    def remaining_amount(self) -> Decimal:
        return max((self.total_amount or Decimal("0")) - (self.paid_amount or Decimal("0")), Decimal("0.0000"))

    def __str__(self):
        return f"{self.invoice_number} - {self.customer.name}"


class ManualCompanyInvoiceItem(models.Model):
    id = models.BigAutoField(primary_key=True)
    manual_invoice = models.ForeignKey(
        "sales.ManualCompanyInvoice",
        verbose_name="الفاتورة اليدوية",
        on_delete=models.CASCADE,
        related_name="items",
    )
    product = models.ForeignKey(
        "catalog.Product",
        verbose_name="المنتج",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="manual_company_invoice_items",
    )
    description = models.CharField(verbose_name="البيان / نوع السمك", max_length=255)
    box_count = models.PositiveIntegerField(verbose_name="عدد الصناديق", default=0)
    box_weight_kg = models.DecimalField(verbose_name="وزن الصندوق (كجم)", max_digits=10, decimal_places=3, default=Decimal("55.000"))
    quantity_kg = models.DecimalField(verbose_name="الكمية (كجم)", max_digits=14, decimal_places=3)
    unit_price = models.DecimalField(verbose_name="سعر البيع", max_digits=18, decimal_places=4)
    line_total = models.DecimalField(verbose_name="إجمالي البند", max_digits=18, decimal_places=4)

    class Meta:
        verbose_name = "بند فاتورة يدوية"
        verbose_name_plural = "بنود الفواتير اليدوية"
        ordering = ["id"]

    def __str__(self):
        return f"{self.manual_invoice_id} - {self.description}"


class ManualCompanyInvoicePayment(AuditMixin):
    id = models.BigAutoField(primary_key=True)
    manual_invoice = models.ForeignKey(
        "sales.ManualCompanyInvoice",
        verbose_name="الفاتورة اليدوية",
        on_delete=models.CASCADE,
        related_name="payment_logs",
    )
    amount = models.DecimalField(verbose_name="المبلغ المسدد", max_digits=18, decimal_places=4)
    total_paid_after = models.DecimalField(verbose_name="إجمالي المسدد بعدها", max_digits=18, decimal_places=4)
    remaining_after = models.DecimalField(verbose_name="المتبقي بعدها", max_digits=18, decimal_places=4)
    payment_type = models.CharField(
        verbose_name="نوع السداد",
        max_length=12,
        choices=PaymentType.choices,
        default=PaymentType.CREDIT,
    )
    paid_at = models.DateTimeField(verbose_name="تاريخ ووقت التسجيل", default=timezone.now)
    notes = models.CharField(verbose_name="ملاحظة", max_length=255, blank=True, default="")

    class Meta:
        verbose_name = "دفعة سداد فاتورة يدوية"
        verbose_name_plural = "دفعات سداد الفواتير اليدوية"
        ordering = ["-paid_at", "-id"]

    def __str__(self):
        return f"{self.manual_invoice_id} - {self.amount} @ {self.paid_at}"