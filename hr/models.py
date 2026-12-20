from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone


class SalaryMode(models.TextChoices):
    RECEIVING_SHARE = "RECEIVING_SHARE", "أجر بحصة الاستلام (يومي على الحضور)"
    FIXED = "FIXED", "راتب ثابت"
    BOTH = "BOTH", "راتب ثابت + حصة الاستلام"


class AttendanceStatus(models.TextChoices):
    PRESENT = "PRESENT", "حاضر"
    LATE = "LATE", "متأخر"
    ABSENT = "ABSENT", "غائب"
    LEAVE = "LEAVE", "إجازة"


class AdjustmentType(models.TextChoices):
    COMMISSION = "COMMISSION", "كومشن / عمولة / حافز"
    DEDUCTION = "DEDUCTION", "خصم / جزاء"
    ADVANCE = "ADVANCE", "سلفة"
    SALARY_PAYMENT = "SALARY_PAYMENT", "دفعة من المرتب (تحت الحساب)"


class Department(models.Model):
    name = models.CharField(verbose_name="اسم القسم", max_length=120, unique=True)
    code = models.CharField(verbose_name="كود القسم", max_length=30, unique=True)
    description = models.CharField(verbose_name="وصف القسم", max_length=255, blank=True, default="")
    is_active = models.BooleanField(verbose_name="نشط", default=True)

    class Meta:
        verbose_name = "قسم"
        verbose_name_plural = "الأقسام"
        ordering = ("name",)

    def __str__(self):
        return self.name


class Employee(models.Model):
    code = models.CharField(verbose_name="الرقم الوظيفي", max_length=40, unique=True)
    full_name = models.CharField(verbose_name="الاسم الكامل", max_length=180)
    department = models.ForeignKey(
        Department,
        verbose_name="القسم",
        on_delete=models.PROTECT,
        related_name="employees",
    )
    job_title = models.CharField(verbose_name="المسمى الوظيفي", max_length=120, blank=True, default="عامل مصنع")
    phone = models.CharField(verbose_name="الهاتف", max_length=50, blank=True, default="")
    national_id = models.CharField(verbose_name="رقم الهوية / الإقامة", max_length=60, blank=True, default="")
    hire_date = models.DateField(verbose_name="تاريخ التعيين", default=timezone.localdate)
    salary_mode = models.CharField(
        verbose_name="نظام الراتب",
        max_length=20,
        choices=SalaryMode.choices,
        default=SalaryMode.RECEIVING_SHARE,
    )
    base_salary = models.DecimalField(
        verbose_name="الراتب الثابت",
        max_digits=14,
        decimal_places=3,
        default=Decimal("0.000"),
    )
    is_active = models.BooleanField(verbose_name="نشط بالخدمة", default=True)
    created_at = models.DateTimeField(verbose_name="تاريخ الإنشاء", auto_now_add=True)

    class Meta:
        verbose_name = "موظف"
        verbose_name_plural = "الموظفون"
        ordering = ("department__name", "full_name")

    def __str__(self):
        return f"{self.full_name} ({self.code})"


class AttendanceRecord(models.Model):
    employee = models.ForeignKey(
        Employee,
        verbose_name="الموظف",
        on_delete=models.CASCADE,
        related_name="attendance_records",
    )
    date = models.DateField(verbose_name="التاريخ", db_index=True)
    status = models.CharField(
        verbose_name="الحالة",
        max_length=12,
        choices=AttendanceStatus.choices,
        default=AttendanceStatus.PRESENT,
    )
    check_in = models.TimeField(verbose_name="وقت الحضور", null=True, blank=True)
    check_out = models.TimeField(verbose_name="وقت الانصراف", null=True, blank=True)
    notes = models.CharField(verbose_name="ملاحظات", max_length=255, blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="سُجل بواسطة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    class Meta:
        verbose_name = "سجل حضور وانصراف"
        verbose_name_plural = "دفتر الحضور والانصراف"
        ordering = ("-date", "employee__full_name")
        constraints = [
            models.UniqueConstraint(fields=["employee", "date"], name="uniq_hr_attendance_emp_date"),
        ]

    def __str__(self):
        return f"{self.employee.full_name} - {self.date} ({self.get_status_display()})"


class EmployeeAdjustment(models.Model):
    employee = models.ForeignKey(
        Employee,
        verbose_name="الموظف",
        on_delete=models.CASCADE,
        related_name="adjustments",
    )
    adjustment_type = models.CharField(
        verbose_name="النوع",
        max_length=16,
        choices=AdjustmentType.choices,
        db_index=True,
    )
    amount = models.DecimalField(verbose_name="المبلغ", max_digits=14, decimal_places=3)
    date = models.DateField(verbose_name="التاريخ", default=timezone.localdate, db_index=True)
    reason = models.CharField(verbose_name="السبب / البيان", max_length=255)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="سُجل بواسطة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(verbose_name="تاريخ الإنشاء", auto_now_add=True)

    class Meta:
        verbose_name = "خصم / كومشن موظف"
        verbose_name_plural = "الخصومات والكومشن"
        ordering = ("-date", "-id")

    def __str__(self):
        return f"{self.employee.full_name} - {self.get_adjustment_type_display()}: {self.amount}"


class HRPayrollConfig(models.Model):
    """Configurable formula for Receiving-based factory payroll (default: 1000 kg = 0.010 OMR / 10 Baisa)."""

    kg_per_unit = models.DecimalField(
        verbose_name="وزن الوحدة (كجم — الافتراضي 1000 للطن)",
        max_digits=14,
        decimal_places=3,
        default=Decimal("1000.000"),
    )
    rate_per_unit = models.DecimalField(
        verbose_name="أجر الوحدة (الافتراضي 0.010 = 10 بيسة للطن)",
        max_digits=14,
        decimal_places=4,
        default=Decimal("0.0100"),
    )
    include_late_as_present = models.BooleanField(
        verbose_name="احتساب المتأخرين ضمن الحضور في حصة الاستلام",
        default=True,
    )
    updated_at = models.DateTimeField(verbose_name="آخر تحديث", auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="حُدث بواسطة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )

    class Meta:
        verbose_name = "معادلة حساب الرواتب"
        verbose_name_plural = "معادلات حساب الرواتب"

    def __str__(self):
        return f"{self.kg_per_unit} كجم = {self.rate_per_unit}"


class PayrollRun(models.Model):
    title = models.CharField(verbose_name="عنوان كشف الرواتب", max_length=180)
    date_from = models.DateField(verbose_name="من تاريخ")
    date_to = models.DateField(verbose_name="إلى تاريخ")
    kg_per_unit = models.DecimalField(verbose_name="وزن الوحدة المستخدم", max_digits=14, decimal_places=3)
    rate_per_unit = models.DecimalField(verbose_name="أجر الوحدة المستخدم", max_digits=14, decimal_places=4)
    total_received_kg = models.DecimalField(verbose_name="إجمالي الاستلام (كجم)", max_digits=16, decimal_places=3, default=0)
    total_receiving_pool = models.DecimalField(verbose_name="إجمالي حصة الاستلام", max_digits=16, decimal_places=4, default=0)
    total_payroll_net = models.DecimalField(verbose_name="صافي كشف الرواتب", max_digits=16, decimal_places=4, default=0)
    posted_to_costs = models.BooleanField(verbose_name="مرحّل لتكاليف المصنع", default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="اعتمد بواسطة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(verbose_name="تاريخ الاعتماد", auto_now_add=True)

    class Meta:
        verbose_name = "كشف رواتب معتمد"
        verbose_name_plural = "كشوف الرواتب المعتمدة"
        ordering = ("-date_to", "-id")

    def __str__(self):
        return f"{self.title} ({self.date_from} -> {self.date_to})"


class PayrollLine(models.Model):
    payroll_run = models.ForeignKey(
        PayrollRun,
        verbose_name="كشف الرواتب",
        on_delete=models.CASCADE,
        related_name="lines",
    )
    employee = models.ForeignKey(
        Employee,
        verbose_name="الموظف",
        on_delete=models.PROTECT,
        related_name="payroll_lines",
    )
    days_present = models.PositiveIntegerField(verbose_name="أيام الحضور", default=0)
    days_absent = models.PositiveIntegerField(verbose_name="أيام الغياب", default=0)
    base_salary = models.DecimalField(verbose_name="الراتب الثابت", max_digits=14, decimal_places=3, default=0)
    receiving_share = models.DecimalField(verbose_name="حصة الاستلام", max_digits=14, decimal_places=4, default=0)
    commissions_total = models.DecimalField(verbose_name="الكومشن والحوافز", max_digits=14, decimal_places=3, default=0)
    deductions_total = models.DecimalField(verbose_name="الخصومات", max_digits=14, decimal_places=3, default=0)
    advances_total = models.DecimalField(verbose_name="السلف", max_digits=14, decimal_places=3, default=0)
    salary_payments_total = models.DecimalField(verbose_name="دفعات تحت الحساب", max_digits=14, decimal_places=3, default=0)
    net_salary = models.DecimalField(verbose_name="صافي الراتب", max_digits=14, decimal_places=4, default=0)

    class Meta:
        verbose_name = "بند راتب موظف"
        verbose_name_plural = "بنود رواتب الموظفين"
        ordering = ("employee__department__name", "employee__full_name")

    def __str__(self):
        return f"{self.employee.full_name}: {self.net_salary}"
