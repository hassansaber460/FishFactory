"""
FishFactory ERP - catalog/models.py (merged version)

Models: Currency, ExchangeRate, UnitOfMeasure, StorageLocation
ERD:    "FishFactory ERP - Version 1 (Revised)"
Needs:  Django 5.1+ (CheckConstraint(condition=...)); on 4.2/5.0 use check=.

Validation strategy
-------------------
* Database level: CHECK / UNIQUE / partial UNIQUE constraints (SQLite-safe).
* Model level:    clean() for rules a constraint cannot express.
* Every model's save() calls full_clean(), so normal instance saves
  (including objects.create()) are validated.
* bulk_create(), QuerySet.update() and QuerySet.delete() bypass save() and
  clean(); only the database constraints protect those paths.

SQLite limitations
------------------
* max_length, max_digits and decimal precision are not enforced by SQLite.
* Circular parent chains cannot be blocked by a constraint (clean() only).
* "At most one base currency" is enforced; "at least one" is not.
* Currency.code format ([A-Z]{3}) is validator-only (a REGEXP CHECK would
  depend on a function Django registers per connection).
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


# ---------------------------------------------------------------------------
# A. Currency
# ---------------------------------------------------------------------------

class Currency(models.Model):
    MAX_DECIMAL_PLACES = 4  # ISO 4217 minor units never exceed 4

    code = models.CharField(
        verbose_name="رمز العملة",
        max_length=3,
        unique=True,
        validators=[
            RegexValidator(
                regex=r"^[A-Z]{3}$",
                message="رمز العملة يجب أن يتكون من 3 أحرف لاتينية كبيرة، مثل OMR أو USD.",
            )
        ],
    )
    name = models.CharField(verbose_name="اسم العملة", max_length=75)
    symbol = models.CharField(verbose_name="رمز العملة المختصر", max_length=15)
    decimal_places = models.PositiveSmallIntegerField(
        verbose_name="عدد الخانات العشرية",
        validators=[MaxValueValidator(MAX_DECIMAL_PLACES)],
    )
    is_base_currency = models.BooleanField(verbose_name="العملة الأساسية", default=False)

    class Meta:
        verbose_name = "عملة"
        verbose_name_plural = "العملات"
        ordering = ("code",)
        constraints = [
            models.CheckConstraint(
                condition=Q(decimal_places__gte=0) & Q(decimal_places__lte=4),
                name="core_currency_decimal_places_0_4",
            ),
            # At most one base currency (partial unique index, SQLite-compatible).
            models.UniqueConstraint(
                fields=("is_base_currency",),
                condition=Q(is_base_currency=True),
                name="core_currency_single_base_uniq",
            ),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"

    def save(self, *args, **kwargs):
        # Normalize BEFORE validation: full_clean() runs field validators
        # (the regex) before clean(), so upper-casing inside clean() is too late.
        if self.code:
            self.code = self.code.strip().upper()
        self.full_clean()
        return super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# B. ExchangeRate  (append-only history)
# ---------------------------------------------------------------------------

class ExchangeRate(models.Model):
    from_currency = models.ForeignKey(
        Currency,
        on_delete=models.PROTECT,
        related_name="exchange_rates_from",
        verbose_name="من عملة",
    )
    to_currency = models.ForeignKey(
        Currency,
        on_delete=models.PROTECT,
        related_name="exchange_rates_to",
        verbose_name="إلى عملة",
    )
    rate = models.DecimalField(
        verbose_name="سعر الصرف",
        max_digits=20,
        decimal_places=10,
        # smallest positive value representable with 10 decimal places
        validators=[MinValueValidator(Decimal("0.0000000001"))],
    )
    effective_at = models.DateTimeField(verbose_name="تاريخ ووقت سريان السعر")
    source = models.CharField(
        verbose_name="مصدر سعر الصرف", max_length=100, null=True, blank=True
    )

    class Meta:
        verbose_name = "سعر صرف"
        verbose_name_plural = "أسعار الصرف"
        ordering = ("-effective_at",)
        constraints = [
            # Also serves as the index for "latest rate for a pair" lookups.
            models.UniqueConstraint(
                fields=("from_currency", "to_currency", "effective_at"),
                name="core_exchangerate_pair_effective_uniq",
            ),
            models.CheckConstraint(
                condition=Q(rate__gt=0),
                name="core_exchangerate_rate_gt_0",
            ),
            models.CheckConstraint(
                condition=~Q(from_currency=F("to_currency")),
                name="core_exchangerate_distinct_currencies",
            ),
        ]

    def __str__(self):
        # ids only: avoids one extra query per row in lists / admin
        return (
            f"{self.from_currency_id}->{self.to_currency_id} "
            f"({self.effective_at:%Y-%m-%d %H:%M}) = {self.rate}"
        )

    def clean(self):
        super().clean()
        if (
            self.from_currency_id
            and self.to_currency_id
            and self.from_currency_id == self.to_currency_id
        ):
            raise ValidationError(
                {"to_currency": "لا يمكن أن تكون عملة المصدر هي نفسها عملة الهدف."}
            )

    def save(self, *args, **kwargs):
        # History is preserved: a new rate is a NEW row with a new effective_at.
        # (QuerySet.update()/raw SQL can still bypass this guard.)
        if not self._state.adding:
            raise ValidationError(
                "لا يمكن تعديل سعر صرف مسجّل؛ أضف سعراً جديداً بتاريخ سريان جديد."
            )
        self.full_clean()

        return super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# C. UnitOfMeasure
# ---------------------------------------------------------------------------

class UnitOfMeasure(models.Model):
    """
    Units convert only within the same unit_type.

    WEIGHT:    kg is the base unit; g = 0.001, ton = 1000.
    COUNT:     piece is the base unit.
    PACKAGING: box is its own base unit. Box weight is product-specific
               (configured per product), so no box<->kg conversion exists here.
    """

    class UnitType(models.TextChoices):
        WEIGHT = "WEIGHT", "وزن"
        COUNT = "COUNT", "عدد"
        PACKAGING = "PACKAGING", "تعبئة"

    code = models.CharField(verbose_name="الرمز البرمجي", max_length=75, unique=True)
    name = models.CharField(verbose_name="اسم وحدة القياس", max_length=75)
    symbol = models.CharField(verbose_name="الرمز المختصر", max_length=15)
    unit_type = models.CharField(
        verbose_name="نوع الوحدة", max_length=20, choices=UnitType.choices
    )
    factor_to_base = models.DecimalField(
        verbose_name="معامل التحويل إلى الوحدة الأساسية",
        max_digits=20,
        decimal_places=9,
        validators=[MinValueValidator(Decimal("0.000000001"))],
        help_text=(
            "عدد الوحدات الأساسية التي تساوي وحدة واحدة من هذه الوحدة. "
            "مثال: معامل g يساوي 0.001 إذا كانت kg هي الوحدة الأساسية."
        ),
    )
    is_base_unit = models.BooleanField(verbose_name="وحدة أساسية", default=False)

    class Meta:
        verbose_name = "وحدة قياس"
        verbose_name_plural = "وحدات القياس"
        ordering = ("unit_type", "code")
        constraints = [
            models.CheckConstraint(
                condition=Q(factor_to_base__gt=0),
                name="core_uom_factor_gt_0",
            ),
            # A base unit is its own reference: factor must be exactly 1.
            models.CheckConstraint(
                condition=Q(is_base_unit=False) | Q(factor_to_base=1),
                name="core_uom_base_factor_is_1",
            ),
            # Exactly one base unit per unit_type -> consistent base per type.
            models.UniqueConstraint(
                fields=("unit_type",),
                condition=Q(is_base_unit=True),
                name="core_uom_single_base_per_type_uniq",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.symbol})"

    def clean(self):
        super().clean()
        errors = {}
        factor_ok = isinstance(self.factor_to_base, Decimal)

        if self.is_base_unit and factor_ok and self.factor_to_base != 1:
            errors["factor_to_base"] = "معامل الوحدة الأساسية يجب أن يساوي 1."

        # A non-base unit needs an existing base unit of the same type.
        if self.unit_type and not self.is_base_unit:
            has_base_unit = (
                UnitOfMeasure.objects.filter(unit_type=self.unit_type, is_base_unit=True)
                .exclude(pk=self.pk)
                .exists()
            )
            if not has_base_unit:
                errors["unit_type"] = "يجب إنشاء الوحدة الأساسية لهذا النوع أولاً."

        # An existing base unit cannot be demoted / re-typed while other units
        # of its type still depend on it.
        if self.pk:
            previous = (
                UnitOfMeasure.objects.filter(pk=self.pk)
                .values("unit_type", "is_base_unit")
                .first()
            )
            if previous and previous["is_base_unit"]:
                old_type = previous["unit_type"]
                changing = (not self.is_base_unit) or self.unit_type != old_type
                has_dependents = (
                    UnitOfMeasure.objects.filter(unit_type=old_type)
                    .exclude(pk=self.pk)
                    .exists()
                )
                if changing and has_dependents:
                    errors["is_base_unit"] = (
                        "لا يمكن تغيير الوحدة الأساسية أو نوعها "
                        "قبل معالجة وحدات القياس التابعة لها."
                    )

            # FishSize weights must always be expressed in a WEIGHT unit, so a
            # unit used by any FishSize cannot be re-typed away from WEIGHT.
            if (
                previous
                and previous["unit_type"] != self.unit_type
                and self.unit_type != self.UnitType.WEIGHT
                and FishSize.objects.filter(unit_of_measure_id=self.pk).exists()
            ):
                errors.setdefault(
                    "unit_type",
                    "لا يمكن تغيير نوع وحدة القياس لارتباطها بمقاسات أنواع السمك "
                    "التي تتطلب وحدة من نوع الوزن (WEIGHT).",
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def convert(self, quantity, to_unit):
        """
        Convert `quantity` of this unit into `to_unit` (same unit_type only).
        Returns Decimal; rounding is left to the caller.
        """
        if not isinstance(to_unit, UnitOfMeasure):
            raise ValidationError("يجب تحديد وحدة قياس صحيحة للتحويل إليها.")
        if not self.pk or not to_unit.pk:
            raise ValidationError("يجب حفظ وحدتي القياس قبل إجراء التحويل.")
        if self.unit_type != to_unit.unit_type:
            raise ValidationError("لا يمكن التحويل بين نوعين مختلفين من وحدات القياس.")

        try:
            decimal_quantity = Decimal(str(quantity))
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError("الكمية المدخلة ليست قيمة رقمية صحيحة.")
        if not decimal_quantity.is_finite():
            raise ValidationError("الكمية يجب أن تكون قيمة رقمية محدودة.")

        if self.factor_to_base <= 0 or to_unit.factor_to_base <= 0:
            raise ValidationError("معامل التحويل يجب أن يكون أكبر من صفر.")

        return decimal_quantity * self.factor_to_base / to_unit.factor_to_base


# ---------------------------------------------------------------------------
# D. StorageLocation  (self-referencing hierarchy)
# ---------------------------------------------------------------------------

class StorageLocation(models.Model):
    """
    Hierarchical storage structure.

    ASSUMPTION (not in the ERD, which only says varchar(20)); adjust
    ALLOWED_PARENT_TYPES if the factory layout differs:

        Warehouse > Cold room > Row > Rack > Shelf > Pallet location
    """

    class LocationType(models.TextChoices):
        WAREHOUSE = "WAREHOUSE", "مخزن"
        FREEZER = "FREEZER", "فريزر"
        COLD_ROOM = "COLD_ROOM", "غرفة تبريد"
        ROW = "ROW", "صف"
        RACK = "RACK", "حامل رفوف"
        SHELF = "SHELF", "رف"
        PALLET = "PALLET", "موقع طبلية"
        POSITION = "POSITION", "موضع"

    # child type -> allowed parent types. WAREHOUSE and FREEZER are standalone roots.
    # COLD_ROOM can live under a FREEZER or stand alone; storage shelves/racks/rows can live
    # inside their structured tier or directly under COLD_ROOM/FREEZER.
    ALLOWED_PARENT_TYPES = {
        LocationType.WAREHOUSE: set(),
        LocationType.FREEZER: set(),
        LocationType.COLD_ROOM: {LocationType.FREEZER},
        LocationType.ROW: {LocationType.COLD_ROOM, LocationType.FREEZER},
        LocationType.RACK: {LocationType.ROW, LocationType.COLD_ROOM, LocationType.FREEZER},
        LocationType.SHELF: {LocationType.RACK, LocationType.ROW, LocationType.COLD_ROOM, LocationType.FREEZER},
        LocationType.PALLET: {LocationType.SHELF, LocationType.RACK, LocationType.ROW, LocationType.COLD_ROOM},
        LocationType.POSITION: {LocationType.SHELF, LocationType.RACK, LocationType.ROW, LocationType.COLD_ROOM},
    }
    ROOT_LOCATION_TYPES = {LocationType.WAREHOUSE, LocationType.FREEZER, LocationType.COLD_ROOM}

    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
        verbose_name="الموقع الأب",
    )
    code = models.CharField(verbose_name="كود الموقع", max_length=60, unique=True)
    name = models.CharField(verbose_name="اسم الموقع", max_length=125)
    location_type = models.CharField(
        verbose_name="نوع الموقع", max_length=20, choices=LocationType.choices
    )
    capacity_kg = models.DecimalField(
        verbose_name="السعة بالكيلوجرام",
        max_digits=14,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    temperature_min = models.DecimalField(
        verbose_name="أقل درجة حرارة", max_digits=5, decimal_places=2, null=True, blank=True
    )
    temperature_max = models.DecimalField(
        verbose_name="أعلى درجة حرارة", max_digits=5, decimal_places=2, null=True, blank=True
    )
    is_active = models.BooleanField(verbose_name="نشط", default=True)

    class Meta:
        verbose_name = "موقع تخزين"
        verbose_name_plural = "مواقع التخزين"
        ordering = ("code",)
        constraints = [
            models.CheckConstraint(
                condition=Q(capacity_kg__isnull=True) | Q(capacity_kg__gte=0),
                name="core_location_capacity_gte_0",
            ),
            models.CheckConstraint(
                condition=(
                    Q(temperature_min__isnull=True)
                    | Q(temperature_max__isnull=True)
                    | Q(temperature_min__lte=F("temperature_max"))
                ),
                name="core_location_temp_min_lte_max",
            ),
            models.CheckConstraint(
                condition=Q(parent__isnull=True) | ~Q(parent=F("id")),
                name="core_location_not_own_parent",
            ),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"

    def clean(self):
        super().clean()
        errors = {}

        # 1. Parent exists; no self-reference; no circular chain (not
        #    enforceable by DB constraints).
        parent_type = None
        if self.parent_id:
            if self.pk and self.parent_id == self.pk:
                errors["parent"] = "لا يمكن أن يكون الموقع أباً لنفسه."
            else:
                parent = (
                    StorageLocation.objects.filter(pk=self.parent_id)
                    .only("pk", "parent_id", "location_type")
                    .first()
                )
                if parent is None:
                    errors["parent"] = "الموقع الأب المحدد غير موجود."
                else:
                    parent_type = parent.location_type
                    seen_ids = set()
                    current_id = self.parent_id
                    while current_id:
                        if self.pk is not None and current_id == self.pk:
                            errors["parent"] = "لا يمكن إنشاء علاقة دائرية في شجرة المواقع."
                            break
                        if current_id in seen_ids:
                            errors["parent"] = "توجد بالفعل علاقة دائرية في شجرة المواقع."
                            break
                        seen_ids.add(current_id)
                        current_id = (
                            StorageLocation.objects.filter(pk=current_id)
                            .values_list("parent_id", flat=True)
                            .first()
                        )

        # 2. Parent/child type compatibility.
        if "parent" not in errors and self.location_type in self.ALLOWED_PARENT_TYPES:
            allowed = self.ALLOWED_PARENT_TYPES[self.location_type]
            if self.parent_id is None:
                if self.location_type not in self.ROOT_LOCATION_TYPES:
                    errors["parent"] = "هذا النوع من المواقع يجب أن يكون تابعاً لموقع أب."
            elif not allowed:
                errors["parent"] = "هذا النوع من المواقع يجب أن يكون مستقلاً بدون موقع أب."
            elif parent_type and parent_type not in allowed:
                errors["parent"] = "نوع الموقع الأب غير متوافق مع نوع الموقع الحالي."

        # 3. Changing this location's type must not invalidate its children.
        #    order_by() clears Meta.ordering, which would otherwise break distinct().
        if self.pk and self.location_type:
            child_types = (
                self.children.order_by().values_list("location_type", flat=True).distinct()
            )
            for child_type in child_types:
                allowed = self.ALLOWED_PARENT_TYPES.get(child_type, set())
                if self.location_type not in allowed:
                    errors["location_type"] = (
                        "لا يمكن تغيير نوع الموقع؛ لأن النوع الجديد "
                        "غير متوافق مع أحد المواقع التابعة."
                    )
                    break

            previous_type = (
                StorageLocation.objects.filter(pk=self.pk)
                .values_list("location_type", flat=True)
                .first()
            )
            if previous_type and self.location_type != previous_type and "location_type" not in errors:
                if self.production_batches.exists() and self.location_type != self.LocationType.FREEZER:
                    errors["location_type"] = (
                        "لا يمكن تغيير نوع موقع التخزين لارتباطه بدفعات إنتاج تتطلب موقع «فريزر»."
                    )
                else:
                    balance_types = {
                        self.LocationType.FREEZER,
                        self.LocationType.COLD_ROOM,
                        self.LocationType.ROW,
                        self.LocationType.RACK,
                        self.LocationType.SHELF,
                        self.LocationType.PALLET,
                        self.LocationType.POSITION,
                    }
                    if self.balances.filter(quantity_on_hand__gt=0).exists() and self.location_type not in balance_types:
                        errors["location_type"] = (
                            "لا يمكن تغيير نوع الموقع إلى نوع لا يدعم أرصدة المخزون لوجود رصيد مخزون غير صفري."
                        )

        if self.pk and not self.is_active and self.balances.filter(quantity_on_hand__gt=0).exists():
            errors["is_active"] = "لا يمكن تعطيل موقع تخزين يحتوي على رصيد مخزون غير صفري."

        # 4. Temperature range.
        if (
            self.temperature_min is not None
            and self.temperature_max is not None
            and self.temperature_min > self.temperature_max
        ):
            errors["temperature_min"] = "أقل درجة حرارة يجب ألا تتجاوز أعلى درجة حرارة."

        # 5. Capacity.

        # 5. Capacity.
        if self.capacity_kg is not None and self.capacity_kg < 0:
            errors["capacity_kg"] = "السعة لا يمكن أن تكون سالبة."

        # Validate total direct children capacity against parent capacity.
        if (
                self.parent_id is not None
                and self.capacity_kg is not None
                and "parent" not in errors
        ):
            parent = StorageLocation.objects.only("pk", "capacity_kg").get(
                pk=self.parent_id
            )

            if parent.capacity_kg is not None:
                siblings = StorageLocation.objects.filter(
                    parent_id=self.parent_id
                )

                if self.pk is not None:
                    siblings = siblings.exclude(pk=self.pk)

                siblings_capacity = sum(
                    (c for c in siblings.values_list("capacity_kg", flat=True) if c is not None),
                    Decimal("0"),
                )

                remaining_capacity = parent.capacity_kg - siblings_capacity

                if self.capacity_kg > remaining_capacity:
                    errors["capacity_kg"] = (
                        f"السعة المطلوبة ({self.capacity_kg} كجم) تتجاوز "
                        f"السعة المتبقية للموقع الأب ({remaining_capacity} كجم)."
                    )

        # Ensure a parent's capacity is not reduced below the sum of its direct children.
        if self.pk is not None and self.capacity_kg is not None and "capacity_kg" not in errors:
            children_capacity = sum(
                (c for c in self.children.values_list("capacity_kg", flat=True) if c is not None),
                Decimal("0"),
            )
            if self.capacity_kg < children_capacity:
                errors["capacity_kg"] = (
                    f"السعة المدخلة ({self.capacity_kg} كجم) أقل من مجموع سعات "
                    f"المواقع التابعة المباشرة ({children_capacity} كجم)."
                )
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

class FishSpecies(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(verbose_name="الرمز", max_length=125, unique=True)
    name_ar = models.CharField(verbose_name="الاسم بالعربية", max_length=125)
    name_en = models.CharField(verbose_name="الاسم بالإنجليزية", max_length=125, null=True, blank=True)
    scientific_name = models.CharField(verbose_name="الاسم العلمي", max_length=150, null=True, blank=True)
    is_active = models.BooleanField(verbose_name="نشط")

    class Meta:
        verbose_name = "نوع سمك"
        verbose_name_plural = "أنواع السمك"

    def __str__(self):
        return self.name_ar


class Size(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(verbose_name="الرمز", max_length=60, unique=True)
    name_ar = models.CharField(verbose_name="الاسم بالعربية", max_length=125)
    sort_order = models.SmallIntegerField(verbose_name="ترتيب العرض")

    class Meta:
        verbose_name = "مقاس"
        verbose_name_plural = "المقاسات"

    def __str__(self):
        return self.name_ar


class FishSize(models.Model):
    id = models.BigAutoField(primary_key=True)
    fish_species = models.ForeignKey(
        "catalog.FishSpecies", verbose_name="نوع السمك",
        on_delete=models.PROTECT, related_name="fish_sizes",
    )
    size = models.ForeignKey(
        "catalog.Size", verbose_name="المقاس",
        on_delete=models.PROTECT, related_name="fish_sizes",
    )
    unit_of_measure = models.ForeignKey(
        "catalog.UnitOfMeasure", verbose_name="وحدة القياس",
        on_delete=models.PROTECT, related_name="fish_sizes",
    )
    min_weight = models.DecimalField(verbose_name="الحد الأدنى للوزن", max_digits=10, decimal_places=3)
    max_weight = models.DecimalField(verbose_name="الحد الأقصى للوزن", max_digits=10, decimal_places=3)

    class Meta:
        verbose_name = "مقاس نوع السمك"
        verbose_name_plural = "مقاسات أنواع السمك"
        constraints = [
            models.UniqueConstraint(fields=["fish_species", "size"], name="uniq_fishsize_species_size"),
            models.CheckConstraint(
                condition=Q(min_weight__lt=F("max_weight")),
                name="chk_fishsize_min_lt_max_weight",
            ),
        ]

    # Single source of truth for the message, reused by the form and service.
    UNIT_MUST_BE_WEIGHT_MESSAGE = (
        "وحدة القياس لمقاس نوع السمك يجب أن تكون من نوع الوزن (WEIGHT)."
    )

    def __str__(self):
        return f"{self.fish_species.name_ar}/{self.size_id}"

    def clean(self):
        """
        Rules a constraint cannot express (the DB only guarantees min < max):

        * min_weight / max_weight are weights, so unit_of_measure must be a
          WEIGHT unit (cross-table rule, validated here and in form/service).
        * min_weight >= 0 and max_weight > 0.
        """
        super().clean()
        errors = {}

        # Fields that failed clean_fields() keep their raw value, hence isinstance.
        min_w, max_w = self.min_weight, self.max_weight
        min_ok = isinstance(min_w, Decimal)
        max_ok = isinstance(max_w, Decimal)
        if min_ok and min_w < 0:
            errors["min_weight"] = "الحد الأدنى للوزن لا يمكن أن يكون سالباً."
        if max_ok and max_w <= 0:
            errors["max_weight"] = "الحد الأقصى للوزن يجب أن يكون أكبر من صفر."
        if min_ok and max_ok and min_w >= max_w and "min_weight" not in errors:
            errors["min_weight"] = "يجب أن يكون الحد الأدنى للوزن أقل من الحد الأقصى للوزن."

        if self.unit_of_measure_id is not None:
            try:
                # Free when the instance is already cached (assigned object or
                # select_related); otherwise a single query.
                unit = self.unit_of_measure
            except ObjectDoesNotExist:
                unit = None  # a missing row is reported by FK validation
            if unit is not None and unit.unit_type != UnitOfMeasure.UnitType.WEIGHT:
                errors["unit_of_measure"] = self.UNIT_MUST_BE_WEIGHT_MESSAGE

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        # Same strategy as the models above: normal saves are validated, so
        # FishSize.objects.create(...) cannot store a non-WEIGHT unit.
        # (bulk_create()/QuerySet.update() still bypass it; the unit-type rule
        # is cross-table and cannot be a CHECK constraint.)
        self.full_clean()
        return super().save(*args, **kwargs)


class FishGrade(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(verbose_name="الرمز", max_length=125, unique=True)
    name_ar = models.CharField(verbose_name="الاسم بالعربية", max_length=125)
    description = models.TextField(verbose_name="الوصف", null=True, blank=True)
    sort_order = models.SmallIntegerField(verbose_name="ترتيب العرض")
    is_active = models.BooleanField(verbose_name="نشط")

    class Meta:
        verbose_name = "درجة جودة"
        verbose_name_plural = "درجات الجودة"

    def __str__(self):
        return self.name_ar


class Product(models.Model):
    id = models.BigAutoField(primary_key=True)
    code = models.CharField(verbose_name="كود المنتج", max_length=60, unique=True)
    fish_size = models.ForeignKey(
        "catalog.FishSize", verbose_name="مقاس السمك",
        on_delete=models.PROTECT, related_name="products",
    )
    fish_grade = models.ForeignKey(
        "catalog.FishGrade", verbose_name="درجة الجودة",
        on_delete=models.PROTECT, related_name="products",
    )
    net_weight_per_box = models.DecimalField(
        verbose_name="صافي وزن الصندوق (كجم)", max_digits=10, decimal_places=3
    )
    selling_price = models.DecimalField(
        verbose_name="سعر البيع",
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    purchase_price = models.DecimalField(
        verbose_name="سعر الشراء",
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
    )
    min_box_weight = models.DecimalField(
        verbose_name="الحد الأدنى لوزن الصندوق (كجم)",
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
    )
    max_box_weight = models.DecimalField(
        verbose_name="الحد الأقصى لوزن الصندوق (كجم)",
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
    )
    description = models.TextField(verbose_name="الوصف", null=True, blank=True)
    is_active = models.BooleanField(verbose_name="نشط")

    class Meta:
        verbose_name = "منتج"
        verbose_name_plural = "المنتجات"
        constraints = [
            models.UniqueConstraint(fields=["fish_size", "fish_grade"], name="uniq_product_size_grade"),
            models.CheckConstraint(
                condition=Q(net_weight_per_box__gt=0),
                name="chk_product_net_weight_per_box_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(min_box_weight__isnull=True) | Q(min_box_weight__gt=0),
                name="chk_product_min_box_weight_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(max_box_weight__isnull=True) | Q(max_box_weight__gt=0),
                name="chk_product_max_box_weight_gt_0",
            ),
            models.CheckConstraint(
                condition=(
                    Q(min_box_weight__isnull=True)
                    | Q(max_box_weight__isnull=True)
                    | Q(min_box_weight__lte=F("max_box_weight"))
                ),
                name="chk_product_min_lte_max_box_weight",
            ),
            models.CheckConstraint(
                condition=Q(selling_price__gte=0),
                name="chk_product_selling_price_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(purchase_price__gte=0),
                name="chk_product_purchase_price_gte_0",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        min_w = self.min_box_weight
        max_w = self.max_box_weight
        std_w = self.net_weight_per_box
        if self.selling_price is not None and self.selling_price < Decimal("0"):
            errors["selling_price"] = "سعر البيع لا يمكن أن يكون سالباً."
        if self.purchase_price is not None and self.purchase_price < Decimal("0"):
            errors["purchase_price"] = "سعر الشراء لا يمكن أن يكون سالباً."
        if min_w is not None and min_w <= Decimal("0"):
            errors["min_box_weight"] = "الحد الأدنى لوزن الصندوق يجب أن يكون أكبر من صفر."
        if max_w is not None and max_w <= Decimal("0"):
            errors["max_box_weight"] = "الحد الأقصى لوزن الصندوق يجب أن يكون أكبر من صفر."
        if min_w is not None and max_w is not None and min_w > max_w:
            errors["min_box_weight"] = "الحد الأدنى لوزن الصندوق لا يمكن أن يتجاوز الحد الأقصى."
        if std_w is not None:
            if min_w is not None and std_w < min_w:
                errors["net_weight_per_box"] = "صافي وزن الصندوق القياسي لا يمكن أن يقل عن الحد الأدنى للصندوق."
            if max_w is not None and std_w > max_w:
                errors["net_weight_per_box"] = "صافي وزن الصندوق القياسي لا يمكن أن يتجاوز الحد الأقصى للصندوق."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.code


ARABIC_WEEKDAYS = (
    "الإثنين",
    "الثلاثاء",
    "الأربعاء",
    "الخميس",
    "الجمعة",
    "السبت",
    "الأحد",
)


class ProductSellingPriceHistory(models.Model):
    id = models.BigAutoField(primary_key=True)
    product = models.ForeignKey(
        "catalog.Product",
        verbose_name="المنتج",
        on_delete=models.CASCADE,
        related_name="selling_price_history",
    )
    price = models.DecimalField(
        verbose_name="سعر البيع",
        max_digits=18,
        decimal_places=4,
    )
    recorded_at = models.DateTimeField(
        verbose_name="التاريخ والوقت",
        default=timezone.now,
    )
    recorded_by = models.ForeignKey(
        "accounts.AppUser",
        verbose_name="سُجل بواسطة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recorded_selling_prices",
    )
    notes = models.CharField(verbose_name="ملاحظات", max_length=255, null=True, blank=True)

    class Meta:
        verbose_name = "سجل سعر بيع"
        verbose_name_plural = "سجل أسعار البيع"
        ordering = ["-recorded_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gte=0),
                name="chk_selling_price_history_gte_0",
            ),
        ]

    @property
    def day_name_ar(self) -> str:
        local_dt = timezone.localtime(self.recorded_at)
        return ARABIC_WEEKDAYS[local_dt.weekday()]

    def clean(self):
        super().clean()
        if self.price is not None and self.price < Decimal("0"):
            raise ValidationError({"price": "سعر البيع لا يمكن أن يكون سالباً."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product.code} - بيع {self.price}"


class ProductPurchasePriceHistory(models.Model):
    id = models.BigAutoField(primary_key=True)
    product = models.ForeignKey(
        "catalog.Product",
        verbose_name="المنتج",
        on_delete=models.CASCADE,
        related_name="purchase_price_history",
    )
    price = models.DecimalField(
        verbose_name="سعر الشراء",
        max_digits=18,
        decimal_places=4,
    )
    recorded_at = models.DateTimeField(
        verbose_name="التاريخ والوقت",
        default=timezone.now,
    )
    recorded_by = models.ForeignKey(
        "accounts.AppUser",
        verbose_name="سُجل بواسطة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recorded_purchase_prices",
    )
    notes = models.CharField(verbose_name="ملاحظات", max_length=255, null=True, blank=True)

    class Meta:
        verbose_name = "سجل سعر شراء"
        verbose_name_plural = "سجل أسعار الشراء"
        ordering = ["-recorded_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gte=0),
                name="chk_purchase_price_history_gte_0",
            ),
        ]

    @property
    def day_name_ar(self) -> str:
        local_dt = timezone.localtime(self.recorded_at)
        return ARABIC_WEEKDAYS[local_dt.weekday()]

    def clean(self):
        super().clean()
        if self.price is not None and self.price < Decimal("0"):
            raise ValidationError({"price": "سعر الشراء لا يمكن أن يكون سالباً."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product.code} - شراء {self.price}"