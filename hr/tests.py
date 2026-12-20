from datetime import date, datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import FactoryCostEntry
from hr.models import (
    AdjustmentType,
    AttendanceRecord,
    AttendanceStatus,
    Department,
    Employee,
    EmployeeAdjustment,
    HRPayrollConfig,
    PayrollRun,
    SalaryMode,
)
from hr.services import approve_and_save_payroll_run, calculate_payroll_preview, ensure_default_hr_setup
from parties.models import Supplier
from receiving.models import ReceivingBatch


User = get_user_model()


class HRSystemTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="hrmanager",
            password="pass12345",
            full_name="مدير الموارد البشرية",
            is_staff=True,
        )
        self.client.force_login(self.user)
        ensure_default_hr_setup()
        self.dept_rcv = Department.objects.get(code="RCV")
        self.dept_adm = Department.objects.get(code="ADM")
        self.supplier = Supplier.objects.create(name="مورد اختباري", code="SUP-HR-1", is_active=True)

    def test_default_setup_and_views_render(self):
        self.assertGreaterEqual(Department.objects.count(), 5)
        cfg = HRPayrollConfig.objects.first()
        self.assertEqual(cfg.kg_per_unit, Decimal("1000.000"))
        self.assertEqual(cfg.rate_per_unit, Decimal("0.0100"))

        for url_name in ("hr:dashboard", "hr:departments", "hr:employees", "hr:attendance", "hr:adjustments", "hr:payroll"):
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200)

    def test_department_and_employee_creation_and_attendance_views(self):
        resp = self.client.post(
            reverse("hr:departments"),
            {"action": "create", "code": "PKG", "name": "قسم التغليف", "description": "تغليف الأسماك"},
        )
        self.assertEqual(resp.status_code, 302)
        pkg = Department.objects.get(code="PKG")

        resp = self.client.post(
            reverse("hr:employees"),
            {
                "action": "create",
                "code": "EMP-101",
                "full_name": "سالم العلوي",
                "department_id": pkg.pk,
                "job_title": "عامل تغليف",
                "salary_mode": SalaryMode.RECEIVING_SHARE,
                "base_salary": "0.000",
                "hire_date": "2026-12-01",
            },
        )
        self.assertEqual(resp.status_code, 302)
        emp = Employee.objects.get(code="EMP-101")

        today_str = timezone.localdate().isoformat()
        resp = self.client.post(
            reverse("hr:attendance"),
            {
                "date": today_str,
                "action": "save_all",
                f"status_{emp.pk}": AttendanceStatus.PRESENT,
                f"check_in_{emp.pk}": "07:30",
                f"check_out_{emp.pk}": "16:00",
                f"notes_{emp.pk}": "دوام كامل",
            },
        )
        self.assertEqual(resp.status_code, 302)
        rec = AttendanceRecord.objects.get(employee=emp, date=timezone.localdate())
        self.assertEqual(rec.status, AttendanceStatus.PRESENT)

        resp = self.client.post(
            reverse("hr:adjustments"),
            {
                "action": "create",
                "employee_id": emp.pk,
                "adjustment_type": AdjustmentType.COMMISSION,
                "amount": "12.500",
                "date": today_str,
                "reason": "حافز إنتاج",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(EmployeeAdjustment.objects.filter(employee=emp).count(), 1)

    def test_daily_receiving_share_formula_and_payroll_approval(self):
        d = date(2026, 12, 10)
        e1 = Employee.objects.create(
            code="W1", full_name="عامل أول", department=self.dept_rcv, salary_mode=SalaryMode.RECEIVING_SHARE
        )
        e2 = Employee.objects.create(
            code="W2", full_name="عامل ثاني", department=self.dept_rcv, salary_mode=SalaryMode.RECEIVING_SHARE
        )
        e3 = Employee.objects.create(
            code="W3", full_name="عامل غائب", department=self.dept_rcv, salary_mode=SalaryMode.RECEIVING_SHARE
        )
        e_fixed = Employee.objects.create(
            code="F1",
            full_name="محاسب ثابت",
            department=self.dept_adm,
            salary_mode=SalaryMode.FIXED,
            base_salary=Decimal("200.000"),
        )

        # 5000 kg received on 2026-12-10 => 5 tons * 0.0100 = 0.0500 pool
        ReceivingBatch.objects.create(
            batch_code="RCV-HR-01",
            supplier=self.supplier,
            box_count=100,
            box_weight_kg=Decimal("50.000"),
            received_weight_kg=Decimal("5000.000"),
            received_at=timezone.make_aware(datetime(2026, 12, 10, 10, 0)),
        )

        AttendanceRecord.objects.create(employee=e1, date=d, status=AttendanceStatus.PRESENT)
        AttendanceRecord.objects.create(employee=e2, date=d, status=AttendanceStatus.PRESENT)
        AttendanceRecord.objects.create(employee=e3, date=d, status=AttendanceStatus.ABSENT)
        AttendanceRecord.objects.create(employee=e_fixed, date=d, status=AttendanceStatus.PRESENT)

        EmployeeAdjustment.objects.create(
            employee=e1, adjustment_type=AdjustmentType.COMMISSION, amount=Decimal("5.000"), date=d, reason="حافز"
        )
        EmployeeAdjustment.objects.create(
            employee=e1, adjustment_type=AdjustmentType.ADVANCE, amount=Decimal("1.500"), date=d, reason="سلفة"
        )
        EmployeeAdjustment.objects.create(
            employee=e1, adjustment_type=AdjustmentType.SALARY_PAYMENT, amount=Decimal("0.500"), date=d, reason="دفعة تحت الحساب"
        )
        EmployeeAdjustment.objects.create(
            employee=e2, adjustment_type=AdjustmentType.DEDUCTION, amount=Decimal("0.010"), date=d, reason="خصم"
        )

        preview = calculate_payroll_preview(d, d)
        by_code = {ln["employee"].code: ln for ln in preview["lines"]}

        self.assertEqual(by_code["W1"]["receiving_share"], Decimal("0.0250"))
        self.assertEqual(by_code["W1"]["advances"], Decimal("1.500"))
        self.assertEqual(by_code["W1"]["salary_payments"], Decimal("0.500"))
        self.assertEqual(by_code["W1"]["net_salary"], Decimal("3.0250"))
        self.assertEqual(by_code["W2"]["receiving_share"], Decimal("0.0250"))
        self.assertEqual(by_code["W2"]["net_salary"], Decimal("0.0150"))
        self.assertEqual(by_code["W3"]["receiving_share"], Decimal("0.0000"))
        self.assertEqual(by_code["F1"]["receiving_share"], Decimal("0.0000"))
        self.assertEqual(by_code["F1"]["net_salary"], Decimal("200.0000"))

        # Update formula via view: 1000 kg = 0.5000 -> pool = 2.5000 -> 1.2500 each
        resp = self.client.post(
            reverse("hr:payroll"),
            {
                "action": "update_config",
                "date_from": d.isoformat(),
                "date_to": d.isoformat(),
                "kg_per_unit": "1000.000",
                "rate_per_unit": "0.5000",
                "include_late_as_present": "1",
            },
        )
        self.assertEqual(resp.status_code, 302)
        preview2 = calculate_payroll_preview(d, d)
        by_code2 = {ln["employee"].code: ln for ln in preview2["lines"]}
        self.assertEqual(by_code2["W1"]["receiving_share"], Decimal("1.2500"))
        self.assertEqual(by_code2["W2"]["receiving_share"], Decimal("1.2500"))

        # Approve & post to FactoryCostEntry
        run = approve_and_save_payroll_run(
            date_from=d,
            date_to=d,
            title="رواتب يوم 10 ديسمبر",
            user=self.user,
            post_to_costs=True,
        )
        self.assertEqual(PayrollRun.objects.count(), 1)
        self.assertTrue(run.posted_to_costs)
        self.assertEqual(run.lines.count(), 4)
        self.assertTrue(
            FactoryCostEntry.objects.filter(category__name="رواتب وأجور الموارد البشرية", reference_number=f"HR-PAY-{run.pk}").exists()
        )

        # Export XLSX endpoint works
        exp_resp = self.client.get(reverse("core:export_xlsx", args=["hr_payroll"]) + f"?run_id={run.pk}")
        self.assertEqual(exp_resp.status_code, 200)
        self.assertIn("spreadsheetml", exp_resp["Content-Type"])

        # Payroll GET with non-empty daily_breakdown renders 200
        pay_resp = self.client.get(reverse("hr:payroll") + f"?date_from={d.isoformat()}&date_to={d.isoformat()}")
        self.assertEqual(pay_resp.status_code, 200)

        # Employee detail analytics & attendance time log
        emp_resp = self.client.get(
            reverse("hr:employee_detail", args=[e1.pk]) + f"?date_from={d.isoformat()}&date_to={d.isoformat()}"
        )
        self.assertEqual(emp_resp.status_code, 200)
        self.assertContains(emp_resp, "التحليل التفصيلي للموظف")

        # HR Reports view & XLSX export
        rep_resp = self.client.get(reverse("hr:reports") + f"?date_from={d.isoformat()}&date_to={d.isoformat()}")
        self.assertEqual(rep_resp.status_code, 200)
        self.assertContains(rep_resp, "تقارير الموارد البشرية الدقيقة")

        att_exp = self.client.get(
            reverse("core:export_xlsx", args=["hr_attendance_report"]) + f"?date_from={d.isoformat()}&date_to={d.isoformat()}"
        )
        self.assertEqual(att_exp.status_code, 200)
        self.assertIn("spreadsheetml", att_exp["Content-Type"])
