from django.db import models
from django.db.models import Q, F
from django.core.validators import MinValueValidator
from decimal import Decimal


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class ActiveModel(models.Model):
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        abstract = True


class Currency(TimeStampedModel, ActiveModel):
    code = models.CharField(max_length=3, unique=True)
    name = models.CharField(max_length=80)
    symbol = models.CharField(max_length=10, blank=True)
    decimal_places = models.PositiveSmallIntegerField(default=2)
    is_base_currency = models.BooleanField(default=False)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["is_base_currency"], condition=Q(is_base_currency=True), name="one_base_currency")
        ]

    def __str__(self):
        return self.code


class ExchangeRate(TimeStampedModel):
    from_currency = models.ForeignKey(Currency, on_delete=models.PROTECT, related_name="rates_from")
    to_currency = models.ForeignKey(Currency, on_delete=models.PROTECT, related_name="rates_to")
    effective_date = models.DateField(db_index=True)
    rate = models.DecimalField(max_digits=20, decimal_places=8, validators=[MinValueValidator(Decimal("0.00000001"))])
    source = models.CharField(max_length=120, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["from_currency", "to_currency", "effective_date"], name="uq_exchange_pair_date"),
            models.CheckConstraint(condition=~Q(from_currency=F("to_currency")), name="exchange_currencies_differ"),
            models.CheckConstraint(condition=Q(rate__gt=0), name="exchange_rate_positive"),
        ]
        indexes = [models.Index(fields=["from_currency", "to_currency", "-effective_date"])]

    def __str__(self):
        return f"{self.from_currency} → {self.to_currency}: {self.rate}"


class UnitOfMeasure(TimeStampedModel, ActiveModel):
    class UnitType(models.TextChoices):
        WEIGHT = "weight", "Weight"
        COUNT = "count", "Count"
        PACKAGING = "packaging", "Packaging"
        VOLUME = "volume", "Volume"

    unit_type = models.CharField(max_length=20, choices=UnitType.choices, db_index=True)
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=80)
    symbol = models.CharField(max_length=20, blank=True)
    is_base_unit = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["unit_type"], condition=Q(is_base_unit=True), name="one_base_unit_per_type")
        ]
        ordering = ["unit_type", "name"]

    def __str__(self):
        return f"{self.name} ({self.symbol})" if self.symbol else self.name


class UnitConversion(TimeStampedModel, ActiveModel):
    from_unit = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="conversions_from")
    to_unit = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="conversions_to")
    factor = models.DecimalField(max_digits=20, decimal_places=9, validators=[MinValueValidator(Decimal("0.000000001"))])

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["from_unit", "to_unit"], name="uq_unit_conversion_pair"),
            models.CheckConstraint(condition=~Q(from_unit=F("to_unit")), name="conversion_units_differ"),
            models.CheckConstraint(condition=Q(factor__gt=0), name="conversion_factor_positive"),
        ]


class FishSpecies(TimeStampedModel, ActiveModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    name_ar = models.CharField(max_length=120, blank=True)
    name_en = models.CharField(max_length=120, blank=True)

    def __str__(self):
        return self.name


class FishSize(TimeStampedModel, ActiveModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=80)
    min_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    max_weight = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    weight_unit = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, null=True, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.CheckConstraint(condition=Q(max_weight__isnull=True) | Q(min_weight__isnull=True) | Q(max_weight__gte=F("min_weight")), name="fish_size_max_gte_min")
        ]


class FishGrade(TimeStampedModel, ActiveModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=80)
    description = models.TextField(blank=True)


class Product(TimeStampedModel, ActiveModel):
    class ProductType(models.TextChoices):
        RAW_FISH = "raw_fish", "Raw fish"
        PROCESSED_FISH = "processed_fish", "Processed fish"
        FINISHED = "finished", "Finished product"
        PACKAGING = "packaging", "Packaging material"
        SUPPLY = "supply", "Operating supply"

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=160)
    product_type = models.CharField(max_length=20, choices=ProductType.choices, db_index=True)
    species = models.ForeignKey(FishSpecies, on_delete=models.PROTECT, null=True, blank=True)
    size = models.ForeignKey(FishSize, on_delete=models.PROTECT, null=True, blank=True)
    grade = models.ForeignKey(FishGrade, on_delete=models.PROTECT, null=True, blank=True)
    base_unit = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="products")
    description = models.TextField(blank=True)
    barcode = models.CharField(max_length=80, blank=True, db_index=True)

    def __str__(self):
        return f"{self.code} - {self.name}"


class PackagingType(TimeStampedModel, ActiveModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)


class ProductPackaging(TimeStampedModel, ActiveModel):
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="packaging_options")
    packaging_type = models.ForeignKey(PackagingType, on_delete=models.PROTECT)
    unit = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT)
    quantity_per_pack = models.DecimalField(max_digits=20, decimal_places=6, validators=[MinValueValidator(Decimal("0.000001"))])
    is_default = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "packaging_type", "unit"], name="uq_product_packaging"),
            models.UniqueConstraint(fields=["product"], condition=Q(is_default=True), name="one_default_packaging_per_product"),
            models.CheckConstraint(condition=Q(quantity_per_pack__gt=0), name="pack_quantity_positive"),
        ]


class Warehouse(TimeStampedModel, ActiveModel):
    class WarehouseType(models.TextChoices):
        RAW = "raw", "Raw materials"
        PRODUCTION = "production", "Production"
        FINISHED = "finished", "Finished goods"
        FROZEN = "frozen", "Frozen storage"
        PACKAGING = "packaging", "Packaging"
        GENERAL = "general", "General"

    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    warehouse_type = models.CharField(max_length=20, choices=WarehouseType.choices)
    location = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)


class StorageLocation(TimeStampedModel, ActiveModel):
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="locations")
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=100)
    capacity = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    capacity_unit = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, null=True, blank=True)
    temperature_min = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    temperature_max = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["warehouse", "code"], name="uq_storage_location_code"),
            models.CheckConstraint(condition=Q(temperature_max__isnull=True) | Q(temperature_min__isnull=True) | Q(temperature_max__gte=F("temperature_min")), name="storage_temp_max_gte_min")
        ]


class ExpenseCategory(TimeStampedModel, ActiveModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    requires_operation = models.BooleanField(default=False)
    description = models.TextField(blank=True)


class PaymentMethod(TimeStampedModel, ActiveModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=80)
    requires_reference = models.BooleanField(default=False)


class OperationStatus(TimeStampedModel, ActiveModel):
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=100)
    applies_to = models.CharField(max_length=40, db_index=True)
    is_final = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["code", "applies_to"], name="uq_status_scope_code")]
