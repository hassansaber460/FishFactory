from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from core.db import run_in_immediate_tx
from hr.models import (
    AdjustmentType,
    AttendanceRecord,
    AttendanceStatus,
    Department,
    Employee,
    EmployeeAdjustment,
    HRPayrollConfig,
    PayrollLine,
    PayrollRun,
    SalaryMode,
)
from receiving.models import ReceivingBatch

DEFAULT_DEPARTMENTS = [
    ("RCV", "قسم الاستلام", "استلام الأسماك الطازجة من الموردين"),
    ("QC", "قسم الجودة والفرز", "فحص الجودة وفرز الأسماك"),
    ("PRD", "قسم الإنتاج والتجميد", "التجهيز والتعبئة والتجميد"),
    ("FRZ", "قسم الفريزرات والمخازن", "التخزين المبرد والتحميل والشحن"),
    ("ADM", "الإدارة والمبيعات", "الإدارة والحسابات والمبيعات"),
]


def ensure_default_hr_setup():
    if not Department.objects.exists():
        Department.objects.bulk_create(
            [Department(code=c, name=n, description=d, is_active=True) for c, n, d in DEFAULT_DEPARTMENTS]
        )
    if not HRPayrollConfig.objects.exists():
        HRPayrollConfig.objects.create(
            kg_per_unit=Decimal("1000.000"),
            rate_per_unit=Decimal("0.0100"),
            include_late_as_present=True,
        )


def get_payroll_config() -> HRPayrollConfig:
    ensure_default_hr_setup()
    return HRPayrollConfig.objects.order_by("-id").first()


def calculate_payroll_preview(date_from: date, date_to: date) -> dict:
    """
    Calculate daily receiving-share payroll divided equally among PRESENT workers
    for each day, plus fixed base salaries, commissions, and deductions.
    """
    config = get_payroll_config()
    if date_to < date_from:
        date_from, date_to = date_to, date_from

    employees = list(
        Employee.objects.filter(is_active=True)
        .select_related("department")
        .order_by("department__name", "full_name")
    )

    # 1. Aggregate ReceivingBatch.received_weight_kg by local date
    received_by_day: dict[date, Decimal] = {}
    batches = ReceivingBatch.objects.filter(
        received_at__date__gte=date_from - timedelta(days=1),
        received_at__date__lte=date_to + timedelta(days=1),
    )
    for b in batches:
        local_d = timezone.localtime(b.received_at).date()
        if date_from <= local_d <= date_to:
            received_by_day[local_d] = (
                received_by_day.get(local_d, Decimal("0.000")) + (b.received_weight_kg or Decimal("0.000"))
            )

    # 2. Load attendance records for [date_from, date_to]
    att_map: dict[tuple[int, date], str] = {}
    for ar in AttendanceRecord.objects.filter(date__gte=date_from, date__lte=date_to):
        att_map[(ar.employee_id, ar.date)] = ar.status

    present_statuses = {AttendanceStatus.PRESENT}
    if config.include_late_as_present:
        present_statuses.add(AttendanceStatus.LATE)

    # 3. Load adjustments (commissions, deductions, advances, salary payments) for [date_from, date_to]
    comm_by_emp: dict[int, Decimal] = {}
    ded_by_emp: dict[int, Decimal] = {}
    adv_by_emp: dict[int, Decimal] = {}
    pay_by_emp: dict[int, Decimal] = {}
    for adj in EmployeeAdjustment.objects.filter(date__gte=date_from, date__lte=date_to):
        if adj.adjustment_type == AdjustmentType.COMMISSION:
            comm_by_emp[adj.employee_id] = comm_by_emp.get(adj.employee_id, Decimal("0.000")) + adj.amount
        elif adj.adjustment_type == AdjustmentType.ADVANCE:
            adv_by_emp[adj.employee_id] = adv_by_emp.get(adj.employee_id, Decimal("0.000")) + adj.amount
        elif adj.adjustment_type == AdjustmentType.SALARY_PAYMENT:
            pay_by_emp[adj.employee_id] = pay_by_emp.get(adj.employee_id, Decimal("0.000")) + adj.amount
        else:
            ded_by_emp[adj.employee_id] = ded_by_emp.get(adj.employee_id, Decimal("0.000")) + adj.amount

    # 4. Per-employee accumulators
    emp_stats = {
        e.pk: {
            "employee": e,
            "days_present": 0,
            "days_late": 0,
            "days_absent": 0,
            "days_leave": 0,
            "receiving_share": Decimal("0.0000"),
            "base_salary": e.base_salary if e.salary_mode in (SalaryMode.FIXED, SalaryMode.BOTH) else Decimal("0.000"),
            "commissions": comm_by_emp.get(e.pk, Decimal("0.000")).quantize(Decimal("0.001")),
            "deductions": ded_by_emp.get(e.pk, Decimal("0.000")).quantize(Decimal("0.001")),
            "advances": adv_by_emp.get(e.pk, Decimal("0.000")).quantize(Decimal("0.001")),
            "salary_payments": pay_by_emp.get(e.pk, Decimal("0.000")).quantize(Decimal("0.001")),
        }
        for e in employees
    }

    # 5. Iterate day by day for exact daily equal split among present receiving-eligible workers
    daily_breakdown = []
    cur_d = date_from
    kg_unit = config.kg_per_unit if config.kg_per_unit > 0 else Decimal("1000.000")
    rate_unit = config.rate_per_unit
    total_received_kg = Decimal("0.000")
    total_receiving_pool = Decimal("0.0000")
    total_distributed_pool = Decimal("0.0000")

    while cur_d <= date_to:
        day_kg = received_by_day.get(cur_d, Decimal("0.000")).quantize(Decimal("0.001"))
        day_pool = ((day_kg / kg_unit) * rate_unit).quantize(Decimal("0.0001"))
        total_received_kg += day_kg
        total_receiving_pool += day_pool

        eligible_present_ids = []
        for e in employees:
            st = att_map.get((e.pk, cur_d))
            es = emp_stats[e.pk]
            if st == AttendanceStatus.PRESENT:
                es["days_present"] += 1
            elif st == AttendanceStatus.LATE:
                es["days_late"] += 1
                if config.include_late_as_present:
                    es["days_present"] += 1
            elif st == AttendanceStatus.ABSENT:
                es["days_absent"] += 1
            elif st == AttendanceStatus.LEAVE:
                es["days_leave"] += 1

            if st in present_statuses and e.salary_mode in (SalaryMode.RECEIVING_SHARE, SalaryMode.BOTH):
                eligible_present_ids.append(e.pk)

        worker_share = Decimal("0.0000")
        if eligible_present_ids and day_pool > 0:
            worker_share = (day_pool / Decimal(len(eligible_present_ids))).quantize(Decimal("0.0001"))
            for eid in eligible_present_ids:
                emp_stats[eid]["receiving_share"] += worker_share
            total_distributed_pool += (worker_share * Decimal(len(eligible_present_ids)))

        if day_kg > 0 or eligible_present_ids:
            daily_breakdown.append(
                {
                    "date": cur_d,
                    "received_kg": day_kg,
                    "day_pool": day_pool,
                    "present_workers_count": len(eligible_present_ids),
                    "per_worker_share": worker_share,
                }
            )
        cur_d += timedelta(days=1)

    lines = []
    tot_base = Decimal("0.000")
    tot_share = Decimal("0.0000")
    tot_comm = Decimal("0.000")
    tot_ded = Decimal("0.000")
    tot_adv = Decimal("0.000")
    tot_pay = Decimal("0.000")
    tot_net = Decimal("0.0000")

    for e in employees:
        es = emp_stats[e.pk]
        rec_share = es["receiving_share"].quantize(Decimal("0.0001"))
        base_sal = es["base_salary"].quantize(Decimal("0.001"))
        comm = es["commissions"]
        ded = es["deductions"]
        adv = es["advances"]
        pay = es["salary_payments"]
        net = max(Decimal("0.0000"), base_sal + rec_share + comm - ded - adv - pay).quantize(Decimal("0.0001"))

        tot_base += base_sal
        tot_share += rec_share
        tot_comm += comm
        tot_ded += ded
        tot_adv += adv
        tot_pay += pay
        tot_net += net

        lines.append(
            {
                "employee": e,
                "days_present": es["days_present"],
                "days_late": es["days_late"],
                "days_absent": es["days_absent"],
                "days_leave": es["days_leave"],
                "base_salary": base_sal,
                "receiving_share": rec_share,
                "commissions": comm,
                "deductions": ded,
                "advances": adv,
                "salary_payments": pay,
                "net_salary": net,
            }
        )

    return {
        "config": config,
        "date_from": date_from,
        "date_to": date_to,
        "daily_breakdown": daily_breakdown,
        "lines": lines,
        "totals": {
            "received_kg": total_received_kg.quantize(Decimal("0.001")),
            "receiving_pool": total_receiving_pool.quantize(Decimal("0.0001")),
            "distributed_pool": total_distributed_pool.quantize(Decimal("0.0001")),
            "base_salary": tot_base.quantize(Decimal("0.001")),
            "receiving_share": tot_share.quantize(Decimal("0.0001")),
            "commissions": tot_comm.quantize(Decimal("0.001")),
            "deductions": tot_ded.quantize(Decimal("0.001")),
            "advances": tot_adv.quantize(Decimal("0.001")),
            "salary_payments": tot_pay.quantize(Decimal("0.001")),
            "net_salary": tot_net.quantize(Decimal("0.0001")),
        },
    }


def approve_and_save_payroll_run(
    *,
    date_from: date,
    date_to: date,
    title: str,
    user,
    post_to_costs: bool = True,
) -> PayrollRun:
    preview = calculate_payroll_preview(date_from, date_to)
    cfg = preview["config"]
    tots = preview["totals"]

    def _tx():
        run = PayrollRun.objects.create(
            title=title,
            date_from=preview["date_from"],
            date_to=preview["date_to"],
            kg_per_unit=cfg.kg_per_unit,
            rate_per_unit=cfg.rate_per_unit,
            total_received_kg=tots["received_kg"],
            total_receiving_pool=tots["receiving_pool"],
            total_payroll_net=tots["net_salary"],
            posted_to_costs=bool(post_to_costs and tots["net_salary"] > 0),
            created_by=user,
        )
        PayrollLine.objects.bulk_create(
            [
                PayrollLine(
                    payroll_run=run,
                    employee=ln["employee"],
                    days_present=ln["days_present"],
                    days_absent=ln["days_absent"],
                    base_salary=ln["base_salary"],
                    receiving_share=ln["receiving_share"],
                    commissions_total=ln["commissions"],
                    deductions_total=ln["deductions"],
                    advances_total=ln["advances"],
                    salary_payments_total=ln["salary_payments"],
                    net_salary=ln["net_salary"],
                )
                for ln in preview["lines"]
            ]
        )
        if post_to_costs and tots["net_salary"] > 0:
            from core.models import FactoryCostCategory, FactoryCostEntry, FactoryCostGroup, FactoryCostPaymentStatus

            hr_cat, _ = FactoryCostCategory.objects.get_or_create(
                name="رواتب وأجور الموارد البشرية",
                defaults={"cost_group": FactoryCostGroup.MONTHLY, "is_active": True},
            )
            FactoryCostEntry.objects.create(
                category=hr_cat,
                cost_group=hr_cat.cost_group,
                title=f"كشف رواتب: {title}",
                vendor_name="الموارد البشرية",
                reference_number=f"HR-PAY-{run.pk}",
                quantity=Decimal("1.000"),
                unit_cost=tots["net_salary"],
                amount=tots["net_salary"],
                paid_amount=tots["net_salary"],
                payment_status=FactoryCostPaymentStatus.PAID,
                notes=f"فترة {date_from} إلى {date_to} | استلام {tots['received_kg']} كجم",
                created_by=user,
            )
        return run

    return run_in_immediate_tx(_tx)
