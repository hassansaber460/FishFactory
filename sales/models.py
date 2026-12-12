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
from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Round

from accounts.models import AuditMixin


class SaleType(models.TextChoices):
    LOCAL = "LOCAL", "محلي"
    EXPORT = "EXPORT", "تصدير"


class InvoiceStatus(models.TextChoices):
    DRAFT = "DRAFT", "مسودة"
    APPROVED = "APPROVED", "معتمدة"
    CANCELLED = "CANCELLED", "ملغاة"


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
        ]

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
        verbose_name="لوط المخزون المحدد",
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