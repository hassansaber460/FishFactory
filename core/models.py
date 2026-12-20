from django.conf import settings
from django.db import models
from django.utils import timezone


class ReportScope(models.TextChoices):
    DAILY = "DAILY", "يومي"
    MONTHLY = "MONTHLY", "شهري"
    YEARLY = "YEARLY", "سنوي"
    ONE_TIME = "ONE_TIME", "موعد مستقبلي (مرة واحدة)"


class ReportCategory(models.TextChoices):
    ALL = "ALL", "تقرير شامل لكل الأقسام"
    RECEIVING = "RECEIVING", "الاستلام والجودة"
    PRODUCTION = "PRODUCTION", "الإنتاج والتعبئة"
    INVENTORY = "INVENTORY", "الفريزرات والمخزون"
    SALES_ACCOUNTS = "SALES_ACCOUNTS", "المبيعات وفواتير الآجل والحسابات"


class ScheduledReport(models.Model):
    id = models.BigAutoField(primary_key=True)
    title = models.CharField(verbose_name="عنوان التقرير / الإبلاغ", max_length=160)
    report_scope = models.CharField(
        verbose_name="الدورية / النطاق",
        max_length=20,
        choices=ReportScope.choices,
        default=ReportScope.DAILY,
    )
    report_category = models.CharField(
        verbose_name="نطاق البيانات",
        max_length=24,
        choices=ReportCategory.choices,
        default=ReportCategory.ALL,
    )
    next_run_at = models.DateTimeField(verbose_name="موعد الإشعار القادم")
    last_run_at = models.DateTimeField(verbose_name="آخر إرسال", null=True, blank=True)
    is_active = models.BooleanField(verbose_name="نشط", default=True)
    notes = models.TextField(verbose_name="ملاحظات", blank=True, default="")
    target_users = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        verbose_name="يُعرض لحسابات المستخدمين",
        blank=True,
        related_name="targeted_scheduled_reports",
        help_text="اتركه فارغاً للعرض على جميع المستخدمين، أو اختر حسابات مستخدمين محددة.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أنشأه",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="scheduled_reports",
    )
    created_at = models.DateTimeField(verbose_name="تاريخ الإنشاء", auto_now_add=True)
    updated_at = models.DateTimeField(verbose_name="تاريخ التحديث", auto_now=True)

    class Meta:
        verbose_name = "جدول تقرير / إبلاغ مستقبلي"
        verbose_name_plural = "جداول التقارير والإبلاغات المستقبلية"
        ordering = ("next_run_at", "-id")

    def __str__(self):
        return f"{self.title} ({self.get_report_scope_display()})"


class ReportNotification(models.Model):
    id = models.BigAutoField(primary_key=True)
    scheduled_report = models.ForeignKey(
        ScheduledReport,
        verbose_name="التقرير المجدول",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    title = models.CharField(verbose_name="عنوان الإشعار", max_length=200)
    summary_text = models.TextField(verbose_name="ملخص التقرير")
    payload_json = models.JSONField(verbose_name="البيانات التفصيلية", default=dict, blank=True)
    target_users = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        verbose_name="المستخدمون المستلمون",
        blank=True,
        related_name="received_report_notifications",
    )
    read_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        verbose_name="قرأه المستخدمون",
        blank=True,
        related_name="read_report_notifications",
    )
    is_read = models.BooleanField(verbose_name="مقروء", default=False)
    triggered_at = models.DateTimeField(verbose_name="وقت صدور الإشعار", default=timezone.now)
    read_at = models.DateTimeField(verbose_name="وقت القراءة", null=True, blank=True)

    class Meta:
        verbose_name = "إشعار تقرير"
        verbose_name_plural = "إشعارات التقارير"
        ordering = ("-triggered_at", "-id")

    def __str__(self):
        return self.title


class LiveUserSession(models.Model):
    """Tracks currently active authenticated sessions, device info, and country."""

    session_key = models.CharField(verbose_name="مفتاح الجلسة", max_length=64, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="المستخدم",
        on_delete=models.CASCADE,
        related_name="live_sessions",
    )
    ip_address = models.CharField(verbose_name="عنوان IP", max_length=64, blank=True, default="")
    country = models.CharField(verbose_name="الدولة", max_length=64, blank=True, default="Unknown")
    device_type = models.CharField(verbose_name="الجهاز", max_length=32, blank=True, default="Desktop")
    browser = models.CharField(verbose_name="المتصفح", max_length=64, blank=True, default="Other")
    os_name = models.CharField(verbose_name="نظام التشغيل", max_length=64, blank=True, default="Other")
    user_agent = models.CharField(verbose_name="بيانات المتصفح", max_length=300, blank=True, default="")
    last_path = models.CharField(verbose_name="آخر مسار", max_length=255, blank=True, default="/")
    last_seen_at = models.DateTimeField(verbose_name="آخر ظهور", default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "جلسة مستخدم حية"
        verbose_name_plural = "جلسات المستخدمين الحية"
        ordering = ("-last_seen_at", "-id")

    def __str__(self):
        return f"{self.user} ({self.country} - {self.device_type})"


class UserActivityLog(models.Model):
    """Audit trail of user actions, visits, devices, countries, and errors."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="المستخدم",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="activity_logs",
    )
    username_snapshot = models.CharField(verbose_name="اسم المستخدم", max_length=150, blank=True, default="")
    action_type = models.CharField(verbose_name="نوع الإجراء", max_length=24, default="VIEW", db_index=True)
    method = models.CharField(verbose_name="الطريقة", max_length=10, default="GET")
    path = models.CharField(verbose_name="المسار", max_length=255, db_index=True)
    status_code = models.PositiveSmallIntegerField(verbose_name="كود الاستجابة", default=200, db_index=True)
    ip_address = models.CharField(verbose_name="عنوان IP", max_length=64, blank=True, default="")
    country = models.CharField(verbose_name="الدولة", max_length=64, blank=True, default="Unknown", db_index=True)
    device_type = models.CharField(verbose_name="الجهاز", max_length=32, blank=True, default="Desktop", db_index=True)
    browser = models.CharField(verbose_name="المتصفح", max_length=64, blank=True, default="Other")
    summary = models.CharField(verbose_name="الملخص", max_length=300, blank=True, default="")
    error_detail = models.TextField(verbose_name="تفاصيل الخطأ", blank=True, default="")
    created_at = models.DateTimeField(verbose_name="الوقت", default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "سجل نشاط مستخدم"
        verbose_name_plural = "سجلات نشاط المستخدمين"
        ordering = ("-created_at", "-id")

    def __str__(self):
        return f"{self.username_snapshot or 'زائر'} - {self.action_type} - {self.path}"


class UploadedSpreadsheet(models.Model):
    """Stores any user-uploaded .xlsx file for preview, re-download, or data import."""

    original_name = models.CharField(verbose_name="اسم الملف", max_length=255)
    file = models.FileField(verbose_name="ملف Excel", upload_to="xlsx_uploads/%Y/%m/")
    sheet_count = models.PositiveIntegerField(verbose_name="عدد الأوراق", default=0)
    row_count = models.PositiveIntegerField(verbose_name="إجمالي الصفوف", default=0)
    import_target = models.CharField(verbose_name="نوع الاستيراد", max_length=40, blank=True, default="archive")
    import_summary = models.CharField(verbose_name="نتيجة الاستيراد", max_length=300, blank=True, default="")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="رُفع بواسطة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="uploaded_spreadsheets",
    )
    uploaded_at = models.DateTimeField(verbose_name="تاريخ الرفع", default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "ملف Excel مرفوع"
        verbose_name_plural = "ملفات Excel المرفوعة"
        ordering = ("-uploaded_at", "-id")

    def __str__(self):
        return self.original_name


class FactoryCostGroup(models.TextChoices):
    ASSETS = "ASSETS", "أصول وأثاث ومعدات المصنع"
    DAILY = "DAILY", "مصاريف تشغيل يومية"
    MONTHLY = "MONTHLY", "فواتير ومصاريف شهرية"
    MATERIALS = "MATERIALS", "شراء خامات وصناديق ومستلزمات"


class FactoryCostPaymentStatus(models.TextChoices):
    PAID = "PAID", "مدفوعة بالكامل"
    CREDIT = "CREDIT", "آجل / متبقي"


class FactoryCostCategory(models.Model):
    """Non-HR factory cost & asset categories (furniture, electricity, boxes, raw materials, etc.)."""

    name = models.CharField(verbose_name="اسم التصنيف", max_length=120, unique=True)
    cost_group = models.CharField(
        verbose_name="المجموعة",
        max_length=20,
        choices=FactoryCostGroup.choices,
        default=FactoryCostGroup.DAILY,
    )
    is_active = models.BooleanField(verbose_name="نشط", default=True)

    class Meta:
        verbose_name = "تصنيف تكلفة مصنع"
        verbose_name_plural = "تصنيفات تكاليف المصنع"
        ordering = ("cost_group", "name")

    def __str__(self):
        return f"{self.name} ({self.get_cost_group_display()})"


class FactoryCostEntry(models.Model):
    """Individual factory expense, utility bill, material/box purchase, or furniture/asset capex (excluding HR)."""

    category = models.ForeignKey(
        FactoryCostCategory,
        verbose_name="التصنيف",
        on_delete=models.PROTECT,
        related_name="entries",
    )
    cost_group = models.CharField(
        verbose_name="المجموعة",
        max_length=20,
        choices=FactoryCostGroup.choices,
        db_index=True,
    )
    title = models.CharField(verbose_name="بيان التكلفة / البند", max_length=200)
    vendor_name = models.CharField(verbose_name="الجهة / المورّد", max_length=160, blank=True, default="")
    reference_number = models.CharField(verbose_name="رقم الفاتورة / الإيصال", max_length=80, blank=True, default="")
    quantity = models.DecimalField(verbose_name="الكمية", max_digits=14, decimal_places=3, default=1)
    unit_cost = models.DecimalField(verbose_name="تكلفة الوحدة", max_digits=18, decimal_places=4, default=0)
    amount = models.DecimalField(verbose_name="إجمالي التكلفة", max_digits=18, decimal_places=4)
    paid_amount = models.DecimalField(verbose_name="المبلغ المسدد", max_digits=18, decimal_places=4, default=0)
    payment_status = models.CharField(
        verbose_name="حالة السداد",
        max_length=12,
        choices=FactoryCostPaymentStatus.choices,
        default=FactoryCostPaymentStatus.PAID,
    )
    incurred_at = models.DateTimeField(verbose_name="تاريخ التكلفة", default=timezone.now, db_index=True)
    notes = models.TextField(verbose_name="ملاحظات", blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="سُجل بواسطة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="factory_cost_entries",
    )
    created_at = models.DateTimeField(verbose_name="تاريخ الإنشاء", auto_now_add=True)

    class Meta:
        verbose_name = "بند تكلفة مصنع"
        verbose_name_plural = "حصر تكاليف وأصول المصنع"
        ordering = ("-incurred_at", "-id")

    @property
    def remaining_amount(self):
        from decimal import Decimal
        return max((self.amount or Decimal("0")) - (self.paid_amount or Decimal("0")), Decimal("0.0000"))

    def __str__(self):
        return f"{self.title} ({self.amount})"


class InvoiceDesignTemplate(models.TextChoices):
    CLASSIC = "CLASSIC", "التنفيذي المائل (Executive Diagonal)"
    MODERN = "MODERN", "الملكي المتدرج (Royal Gradient)"
    OCEANIC = "OCEANIC", "البحري الفيروزي (Oceanic Teal)"
    GOLD = "GOLD", "الذهبي الفاخر (Executive Gold)"
    MINIMAL = "MINIMAL", "المحاسبي الرسمي (Clean Monochrome)"
    THERMAL = "THERMAL", "الإيصال المدمج (Compact Receipt)"


class FactoryDisplayConfig(models.Model):
    invoice_template = models.CharField(
        verbose_name="تصميم الفاتورة المطبوعة",
        max_length=20,
        choices=InvoiceDesignTemplate.choices,
        default=InvoiceDesignTemplate.CLASSIC,
    )
    updated_at = models.DateTimeField(verbose_name="آخر تحديث", auto_now=True)

    class Meta:
        verbose_name = "إعدادات العرض والطباعة"
        verbose_name_plural = "إعدادات العرض والطباعة"

    @classmethod
    def get_active_invoice_template(cls) -> str:
        obj = cls.objects.order_by("-id").first()
        return obj.invoice_template if obj else InvoiceDesignTemplate.CLASSIC

    def __str__(self):
        return self.get_invoice_template_display()
