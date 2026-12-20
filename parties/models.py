"""parties – Customer and Supplier.

Source of truth: Lucidchart page "FishFactory ERP – Version 1 (Revised)".
"""
from django.db import models


class CustomerType(models.TextChoices):
    LOCAL = "LOCAL", "محلي"
    EXPORT = "EXPORT", "تصدير"


class CustomerSegment(models.TextChoices):
    GENERAL = "GENERAL", "عملاء المبيعات (محلي / دولي)"
    WASTE_BUYER = "WASTE_BUYER", "شركات الهارس"
    FREEZING_CO = "FREEZING_CO", "شركات التجميد"


class SupplierSourceType(models.TextChoices):
    FISHING_TRIP = "FISHING_TRIP", "سيارات الحج سعيد الغلاني"
    SUPPLIER = "SUPPLIER", "مورّد من الخارج"


class Customer(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(verbose_name="كود العميل", max_length=60, unique=True)
    name = models.CharField(verbose_name="الاسم", max_length=200)
    customer_type = models.CharField(
        verbose_name="نوع العميل", max_length=10, choices=CustomerType.choices
    )
    customer_segment = models.CharField(
        verbose_name="تصنيف العميل",
        max_length=20,
        choices=CustomerSegment.choices,
        default=CustomerSegment.GENERAL,
    )
    country = models.CharField(verbose_name="الدولة", max_length=100, null=True, blank=True)
    default_currency = models.ForeignKey(
        "catalog.Currency", verbose_name="العملة الافتراضية",
        on_delete=models.PROTECT, related_name="customers",
    )
    phone = models.CharField(verbose_name="الهاتف", max_length=50, null=True, blank=True)
    address = models.TextField(verbose_name="العنوان", null=True, blank=True)
    is_active = models.BooleanField(verbose_name="نشط")

    class Meta:
        verbose_name = "عميل"
        verbose_name_plural = "العملاء"

    def __str__(self):
        return self.name


class Supplier(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(verbose_name="كود المورّد", max_length=60, unique=True)
    name = models.CharField(verbose_name="الاسم", max_length=200)
    source_type = models.CharField(
        verbose_name="نوع المصدر", max_length=20, choices=SupplierSourceType.choices
    )
    phone = models.CharField(verbose_name="الهاتف", max_length=50, null=True, blank=True)
    is_active = models.BooleanField(verbose_name="نشط")

    class Meta:
        verbose_name = "مورّد"
        verbose_name_plural = "الموردون"

    def __str__(self):
        return self.name