from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import IntegrityError
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from core.auth import manager_required
from hr.models import (
    AdjustmentType,
    AttendanceRecord,
    AttendanceStatus,
    Department,
    Employee,
    EmployeeAdjustment,
    PayrollRun,
    SalaryMode,
)
from hr.services import (
    approve_and_save_payroll_run,
    calculate_payroll_preview,
    ensure_default_hr_setup,
    get_payroll_config,
)
from receiving.models import ReceivingBatch


def _parse_date(val: str | None, fallback: date) -> date:
    if not val:
        return fallback
    try:
        return date.fromisoformat(val.strip())
    except ValueError:
        return fallback


def _parse_decimal(val: str | None, default: Decimal = Decimal("0.000")) -> Decimal:
    if val is None or str(val).strip() == "":
        return default
    try:
        return Decimal(str(val).strip())
    except (InvalidOperation, ValueError):
        return default


def _parse_time(val: str | None) -> time | None:
    if not val or not val.strip():
        return None
    try:
        return time.fromisoformat(val.strip())
    except ValueError:
        return None


@manager_required
def hr_dashboard(request):
    ensure_default_hr_setup()
    config = get_payroll_config()
    today = timezone.localdate()

    total_employees = Employee.objects.count()
    active_employees = Employee.objects.filter(is_active=True).count()
    departments = Department.objects.annotate(
        active_count=Count("employees", filter=Q(employees__is_active=True))
    ).order_by("name")

    today_records = AttendanceRecord.objects.filter(date=today).select_related("employee", "employee__department")
    att_counts = {
        AttendanceStatus.PRESENT: today_records.filter(status=AttendanceStatus.PRESENT).count(),
        AttendanceStatus.LATE: today_records.filter(status=AttendanceStatus.LATE).count(),
        AttendanceStatus.ABSENT: today_records.filter(status=AttendanceStatus.ABSENT).count(),
        AttendanceStatus.LEAVE: today_records.filter(status=AttendanceStatus.LEAVE).count(),
    }
    today_present_total = att_counts[AttendanceStatus.PRESENT] + att_counts[AttendanceStatus.LATE]

    dept_att_map = {
        d.pk: {
            "department": d,
            "total": d.active_count,
            "present": 0,
            "late": 0,
            "absent": 0,
            "leave": 0,
        }
        for d in departments
    }
    for rec in today_records:
        d_entry = dept_att_map.get(rec.employee.department_id)
        if not d_entry:
            continue
        if rec.status == AttendanceStatus.PRESENT:
            d_entry["present"] += 1
        elif rec.status == AttendanceStatus.LATE:
            d_entry["late"] += 1
        elif rec.status == AttendanceStatus.ABSENT:
            d_entry["absent"] += 1
        elif rec.status == AttendanceStatus.LEAVE:
            d_entry["leave"] += 1

    dept_attendance_summary = []
    for item in dept_att_map.values():
        attended = item["present"] + item["late"]
        item["attended"] = attended
        item["pct"] = round((attended / item["total"]) * 100) if item["total"] > 0 else 0
        dept_attendance_summary.append(item)

    today_received_kg = sum(
        (
            b.received_weight_kg or Decimal("0.000")
            for b in ReceivingBatch.objects.filter(received_at__date=today)
        ),
        Decimal("0.000"),
    )

    latest_run = PayrollRun.objects.order_by("-id").first()
    recent_runs = list(PayrollRun.objects.order_by("-id")[:6])
    recent_adjustments = EmployeeAdjustment.objects.select_related("employee", "employee__department")[:8]

    dept_chart = [
        {"label": d.name, "value": d.active_count}
        for d in departments
    ]
    attendance_chart = [
        {"label": "حاضر", "value": att_counts[AttendanceStatus.PRESENT]},
        {"label": "متأخر", "value": att_counts[AttendanceStatus.LATE]},
        {"label": "غائب", "value": att_counts[AttendanceStatus.ABSENT]},
        {"label": "إجازة", "value": att_counts[AttendanceStatus.LEAVE]},
    ]
    runs_chart = [
        {
            "label": r.title[:22],
            "pool": float(r.total_receiving_pool),
            "net": float(r.total_payroll_net),
        }
        for r in reversed(recent_runs)
    ]

    return render(
        request,
        "hr/dashboard.html",
        {
            "config": config,
            "today": today,
            "total_employees": total_employees,
            "active_employees": active_employees,
            "departments_count": departments.count(),
            "att_counts": att_counts,
            "today_present_total": today_present_total,
            "dept_attendance_summary": dept_attendance_summary,
            "today_received_kg": today_received_kg,
            "latest_run": latest_run,
            "recent_runs": recent_runs,
            "recent_adjustments": recent_adjustments,
            "dept_chart": dept_chart,
            "attendance_chart": attendance_chart,
            "runs_chart": runs_chart,
        },
    )


@manager_required
def hr_departments(request):
    ensure_default_hr_setup()
    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "create":
            code = (request.POST.get("code") or "").strip().upper()
            name = (request.POST.get("name") or "").strip()
            description = (request.POST.get("description") or "").strip()
            if not code or not name:
                messages.error(request, "يرجى إدخال كود القسم واسم القسم.")
            else:
                try:
                    Department.objects.create(code=code, name=name, description=description, is_active=True)
                    messages.success(request, f"تم إضافة القسم «{name}» بنجاح.")
                except IntegrityError:
                    messages.error(request, "كود القسم أو اسمه موجود بالفعل.")
        elif action == "toggle":
            dept = get_object_or_404(Department, pk=request.POST.get("dept_id"))
            dept.is_active = not dept.is_active
            dept.save(update_fields=["is_active"])
            messages.success(request, f"تم تحديث حالة القسم «{dept.name}».")
        elif action == "edit":
            dept = get_object_or_404(Department, pk=request.POST.get("dept_id"))
            name = (request.POST.get("name") or "").strip()
            description = (request.POST.get("description") or "").strip()
            if name:
                dept.name = name
                dept.description = description
                try:
                    dept.save(update_fields=["name", "description"])
                    messages.success(request, f"تم تعديل القسم «{dept.name}».")
                except IntegrityError:
                    messages.error(request, "اسم القسم مستخدم بالفعل.")
        return redirect("hr:departments")

    q = (request.GET.get("q") or "").strip()
    status_filter = (request.GET.get("status") or "").strip()
    qs = Department.objects.annotate(
        emp_count=Count("employees"),
        active_emp_count=Count("employees", filter=Q(employees__is_active=True)),
    ).order_by("name")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q) | Q(description__icontains=q))
    if status_filter == "active":
        qs = qs.filter(is_active=True)
    elif status_filter == "inactive":
        qs = qs.filter(is_active=False)

    return render(
        request,
        "hr/departments.html",
        {"departments": qs, "q": q, "status_filter": status_filter},
    )


@manager_required
def hr_employees(request):
    ensure_default_hr_setup()
    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "create":
            code = (request.POST.get("code") or "").strip().upper()
            full_name = (request.POST.get("full_name") or "").strip()
            dept_id = request.POST.get("department_id")
            job_title = (request.POST.get("job_title") or "عامل مصنع").strip()
            phone = (request.POST.get("phone") or "").strip()
            national_id = (request.POST.get("national_id") or "").strip()
            hire_date = _parse_date(request.POST.get("hire_date"), timezone.localdate())
            salary_mode = request.POST.get("salary_mode") or SalaryMode.RECEIVING_SHARE
            base_salary = _parse_decimal(request.POST.get("base_salary"), Decimal("0.000"))

            if not code or not full_name or not dept_id:
                messages.error(request, "يرجى إدخال الرقم الوظيفي والاسم الكامل والقسم.")
            else:
                dept = get_object_or_404(Department, pk=dept_id)
                try:
                    Employee.objects.create(
                        code=code,
                        full_name=full_name,
                        department=dept,
                        job_title=job_title,
                        phone=phone,
                        national_id=national_id,
                        hire_date=hire_date,
                        salary_mode=salary_mode,
                        base_salary=max(base_salary, Decimal("0.000")),
                        is_active=True,
                    )
                    messages.success(request, f"تم إضافة الموظف «{full_name}» بنجاح.")
                except IntegrityError:
                    messages.error(request, "الرقم الوظيفي مسجل لموظف آخر بالفعل.")
        elif action == "toggle":
            emp = get_object_or_404(Employee, pk=request.POST.get("emp_id"))
            emp.is_active = not emp.is_active
            emp.save(update_fields=["is_active"])
            messages.success(request, f"تم تحديث حالة الموظف «{emp.full_name}».")
        return redirect("hr:employees")

    q = (request.GET.get("q") or "").strip()
    dept_filter = (request.GET.get("department") or "").strip()
    mode_filter = (request.GET.get("salary_mode") or "").strip()
    status_filter = (request.GET.get("status") or "").strip()

    qs = Employee.objects.select_related("department").order_by("department__name", "full_name")
    if q:
        qs = qs.filter(
            Q(code__icontains=q)
            | Q(full_name__icontains=q)
            | Q(job_title__icontains=q)
            | Q(phone__icontains=q)
        )
    if dept_filter:
        qs = qs.filter(department_id=dept_filter)
    if mode_filter:
        qs = qs.filter(salary_mode=mode_filter)
    if status_filter == "active":
        qs = qs.filter(is_active=True)
    elif status_filter == "inactive":
        qs = qs.filter(is_active=False)

    departments = Department.objects.filter(is_active=True).order_by("name")
    return render(
        request,
        "hr/employees.html",
        {
            "employees": qs,
            "departments": departments,
            "salary_modes": SalaryMode.choices,
            "q": q,
            "dept_filter": dept_filter,
            "mode_filter": mode_filter,
            "status_filter": status_filter,
            "today": timezone.localdate().isoformat(),
        },
    )


@manager_required
def hr_employee_detail(request, pk):
    emp = get_object_or_404(Employee.objects.select_related("department"), pk=pk)
    if request.method == "POST":
        full_name = (request.POST.get("full_name") or "").strip()
        dept_id = request.POST.get("department_id")
        if full_name and dept_id:
            emp.full_name = full_name
            emp.department = get_object_or_404(Department, pk=dept_id)
            emp.job_title = (request.POST.get("job_title") or "عامل مصنع").strip()
            emp.phone = (request.POST.get("phone") or "").strip()
            emp.national_id = (request.POST.get("national_id") or "").strip()
            emp.salary_mode = request.POST.get("salary_mode") or emp.salary_mode
            emp.base_salary = max(_parse_decimal(request.POST.get("base_salary"), emp.base_salary), Decimal("0.000"))
            emp.is_active = request.POST.get("is_active") == "1"
            emp.save()
            messages.success(request, f"تم تحديث بيانات الموظف «{emp.full_name}».")
        else:
            messages.error(request, "الاسم الكامل والقسم مطلوبان.")
        return redirect("hr:employee_detail", pk=emp.pk)

    today = timezone.localdate()
    date_from = _parse_date(request.GET.get("date_from"), today.replace(day=1))
    date_to = _parse_date(request.GET.get("date_to"), today)
    if date_to < date_from:
        date_from, date_to = date_to, date_from

    att_qs = emp.attendance_records.filter(date__gte=date_from, date__lte=date_to).order_by("-date")
    attendance_rows = []
    total_minutes = 0
    present_days = 0
    late_days = 0
    absent_days = 0
    leave_days = 0
    for ar in att_qs:
        if ar.status == AttendanceStatus.PRESENT:
            present_days += 1
        elif ar.status == AttendanceStatus.LATE:
            late_days += 1
        elif ar.status == AttendanceStatus.ABSENT:
            absent_days += 1
        elif ar.status == AttendanceStatus.LEAVE:
            leave_days += 1

        duration_str = "—"
        if ar.check_in and ar.check_out:
            dt_in = datetime.combine(ar.date, ar.check_in)
            dt_out = datetime.combine(ar.date, ar.check_out)
            if dt_out >= dt_in:
                mins = int((dt_out - dt_in).total_seconds() // 60)
                total_minutes += mins
                duration_str = f"{mins // 60} س {mins % 60:02d} د"
        attendance_rows.append({"record": ar, "duration": duration_str})

    total_recorded = len(attendance_rows)
    attended_days = present_days + late_days
    attendance_pct = round((attended_days / total_recorded) * 100) if total_recorded > 0 else 0
    total_hours = round(total_minutes / 60, 2)

    adj_qs = emp.adjustments.filter(date__gte=date_from, date__lte=date_to).order_by("-date", "-id")
    total_comm = adj_qs.filter(adjustment_type=AdjustmentType.COMMISSION).aggregate(s=Sum("amount"))["s"] or Decimal("0.000")
    total_ded = adj_qs.filter(adjustment_type=AdjustmentType.DEDUCTION).aggregate(s=Sum("amount"))["s"] or Decimal("0.000")
    total_adv = adj_qs.filter(adjustment_type=AdjustmentType.ADVANCE).aggregate(s=Sum("amount"))["s"] or Decimal("0.000")
    total_pay = adj_qs.filter(adjustment_type=AdjustmentType.SALARY_PAYMENT).aggregate(s=Sum("amount"))["s"] or Decimal("0.000")

    preview = calculate_payroll_preview(date_from, date_to)
    emp_payroll = next((ln for ln in preview["lines"] if ln["employee"].pk == emp.pk), None)

    departments = Department.objects.order_by("name")
    return render(
        request,
        "hr/employee_detail.html",
        {
            "emp": emp,
            "date_from": date_from,
            "date_to": date_to,
            "attendance_rows": attendance_rows,
            "adjustments": adj_qs,
            "present_days": present_days,
            "late_days": late_days,
            "absent_days": absent_days,
            "leave_days": leave_days,
            "total_recorded": total_recorded,
            "attended_days": attended_days,
            "attendance_pct": attendance_pct,
            "total_hours": total_hours,
            "emp_payroll": emp_payroll,
            "total_comm": total_comm,
            "total_ded": total_ded,
            "total_adv": total_adv,
            "total_pay": total_pay,
            "departments": departments,
            "salary_modes": SalaryMode.choices,
        },
    )


@manager_required
def hr_attendance(request):
    ensure_default_hr_setup()
    selected_date = _parse_date(request.GET.get("date") or request.POST.get("date"), timezone.localdate())

    if request.method == "POST":
        action = request.POST.get("action", "save_all")
        active_emps = list(Employee.objects.filter(is_active=True))
        if action == "mark_all_present":
            for emp in active_emps:
                AttendanceRecord.objects.update_or_create(
                    employee=emp,
                    date=selected_date,
                    defaults={
                        "status": AttendanceStatus.PRESENT,
                        "recorded_by": request.user,
                    },
                )
            messages.success(request, f"تم تسجيل حضور جميع الموظفين النشطين ليوم {selected_date}.")
        else:
            saved_count = 0
            for emp in active_emps:
                status_val = request.POST.get(f"status_{emp.pk}")
                if not status_val or status_val not in AttendanceStatus.values:
                    continue
                check_in = _parse_time(request.POST.get(f"check_in_{emp.pk}"))
                check_out = _parse_time(request.POST.get(f"check_out_{emp.pk}"))
                notes = (request.POST.get(f"notes_{emp.pk}") or "").strip()
                AttendanceRecord.objects.update_or_create(
                    employee=emp,
                    date=selected_date,
                    defaults={
                        "status": status_val,
                        "check_in": check_in,
                        "check_out": check_out,
                        "notes": notes,
                        "recorded_by": request.user,
                    },
                )
                saved_count += 1
            messages.success(request, f"تم حفظ دفتر الحضور والانصراف ليوم {selected_date} ({saved_count} موظف).")
        return redirect(f"{request.path}?date={selected_date.isoformat()}")

    q = (request.GET.get("q") or "").strip()
    dept_filter = (request.GET.get("department") or "").strip()

    emp_qs = Employee.objects.filter(is_active=True).select_related("department").order_by("department__name", "full_name")
    if q:
        emp_qs = emp_qs.filter(Q(full_name__icontains=q) | Q(code__icontains=q))
    if dept_filter:
        emp_qs = emp_qs.filter(department_id=dept_filter)

    existing = {
        ar.employee_id: ar
        for ar in AttendanceRecord.objects.filter(date=selected_date)
    }
    rows = []
    counts = {s: 0 for s in AttendanceStatus.values}
    for emp in emp_qs:
        rec = existing.get(emp.pk)
        cur_status = rec.status if rec else AttendanceStatus.ABSENT
        if rec:
            counts[rec.status] = counts.get(rec.status, 0) + 1
        rows.append({"employee": emp, "record": rec, "status": rec.status if rec else ""})

    # Compute day's receiving weight & estimated receiving pool for info banner
    config = get_payroll_config()
    day_received_kg = Decimal("0.000")
    for b in ReceivingBatch.objects.filter(received_at__date=selected_date):
        if timezone.localtime(b.received_at).date() == selected_date:
            day_received_kg += b.received_weight_kg or Decimal("0.000")
    day_pool = (
        (day_received_kg / config.kg_per_unit) * config.rate_per_unit
        if config.kg_per_unit > 0
        else Decimal("0.0000")
    )

    departments = Department.objects.filter(is_active=True).order_by("name")
    return render(
        request,
        "hr/attendance.html",
        {
            "selected_date": selected_date,
            "rows": rows,
            "counts": counts,
            "statuses": AttendanceStatus.choices,
            "departments": departments,
            "q": q,
            "dept_filter": dept_filter,
            "day_received_kg": day_received_kg,
            "day_pool": day_pool.quantize(Decimal("0.0001")),
            "config": config,
        },
    )


@manager_required
def hr_adjustments(request):
    ensure_default_hr_setup()
    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "create":
            emp_id = request.POST.get("employee_id")
            adj_type = request.POST.get("adjustment_type") or AdjustmentType.COMMISSION
            amount = _parse_decimal(request.POST.get("amount"), Decimal("0.000"))
            adj_date = _parse_date(request.POST.get("date"), timezone.localdate())
            reason = (request.POST.get("reason") or "").strip()

            if not emp_id or amount <= 0 or not reason:
                messages.error(request, "يرجى اختيار الموظف وإدخال مبلغ أكبر من صفر وبيان السبب.")
            elif adj_type not in AdjustmentType.values:
                messages.error(request, "نوع الحركة غير صحيح.")
            else:
                emp = get_object_or_404(Employee, pk=emp_id)
                EmployeeAdjustment.objects.create(
                    employee=emp,
                    adjustment_type=adj_type,
                    amount=amount,
                    date=adj_date,
                    reason=reason,
                    created_by=request.user,
                )
                messages.success(request, f"تم تسجيل {dict(AdjustmentType.choices)[adj_type]} للموظف «{emp.full_name}».")
        elif action == "delete":
            adj = get_object_or_404(EmployeeAdjustment, pk=request.POST.get("adj_id"))
            adj.delete()
            messages.success(request, "تم حذف الحركة بنجاح.")
        return redirect("hr:adjustments")

    q = (request.GET.get("q") or "").strip()
    adj_type_filter = (request.GET.get("adjustment_type") or "").strip()
    emp_filter = (request.GET.get("employee") or "").strip()
    date_from = request.GET.get("date_from") or ""
    date_to = request.GET.get("date_to") or ""

    qs = EmployeeAdjustment.objects.select_related("employee", "employee__department").order_by("-date", "-id")
    if q:
        qs = qs.filter(
            Q(employee__full_name__icontains=q)
            | Q(employee__code__icontains=q)
            | Q(reason__icontains=q)
        )
    if adj_type_filter:
        qs = qs.filter(adjustment_type=adj_type_filter)
    if emp_filter:
        qs = qs.filter(employee_id=emp_filter)
    if date_from:
        qs = qs.filter(date__gte=_parse_date(date_from, timezone.localdate()))
    if date_to:
        qs = qs.filter(date__lte=_parse_date(date_to, timezone.localdate()))

    total_comm = qs.filter(adjustment_type=AdjustmentType.COMMISSION).aggregate(s=Sum("amount"))["s"] or Decimal("0.000")
    total_ded = qs.filter(adjustment_type=AdjustmentType.DEDUCTION).aggregate(s=Sum("amount"))["s"] or Decimal("0.000")
    total_adv = qs.filter(adjustment_type=AdjustmentType.ADVANCE).aggregate(s=Sum("amount"))["s"] or Decimal("0.000")
    total_pay = qs.filter(adjustment_type=AdjustmentType.SALARY_PAYMENT).aggregate(s=Sum("amount"))["s"] or Decimal("0.000")

    employees = Employee.objects.filter(is_active=True).select_related("department").order_by("full_name")
    return render(
        request,
        "hr/adjustments.html",
        {
            "adjustments": qs[:200],
            "employees": employees,
            "adjustment_types": AdjustmentType.choices,
            "q": q,
            "adj_type_filter": adj_type_filter,
            "emp_filter": emp_filter,
            "date_from": date_from,
            "date_to": date_to,
            "total_comm": total_comm,
            "total_ded": total_ded,
            "total_adv": total_adv,
            "total_pay": total_pay,
            "today": timezone.localdate().isoformat(),
        },
    )


@manager_required
def hr_payroll(request):
    ensure_default_hr_setup()
    today = timezone.localdate()
    default_from = today.replace(day=1)

    date_from = _parse_date(request.GET.get("date_from") or request.POST.get("date_from"), default_from)
    date_to = _parse_date(request.GET.get("date_to") or request.POST.get("date_to"), today)

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "update_config":
            config = get_payroll_config()
            kg_per_unit = _parse_decimal(request.POST.get("kg_per_unit"), config.kg_per_unit)
            rate_per_unit = _parse_decimal(request.POST.get("rate_per_unit"), config.rate_per_unit)
            include_late = request.POST.get("include_late_as_present") == "1"
            if kg_per_unit <= 0 or rate_per_unit < 0:
                messages.error(request, "يجب أن يكون وزن الوحدة أكبر من صفر وأجر الوحدة غير سالب.")
            else:
                config.kg_per_unit = kg_per_unit
                config.rate_per_unit = rate_per_unit
                config.include_late_as_present = include_late
                config.updated_by = request.user
                config.save()
                messages.success(request, "تم تحديث معادلة حساب الرواتب بنجاح.")
            return redirect(f"{request.path}?date_from={date_from.isoformat()}&date_to={date_to.isoformat()}")

        if action == "approve_run":
            title = (request.POST.get("title") or f"رواتب الفترة {date_from} إلى {date_to}").strip()
            post_to_costs = request.POST.get("post_to_costs") == "1"
            run = approve_and_save_payroll_run(
                date_from=date_from,
                date_to=date_to,
                title=title,
                user=request.user,
                post_to_costs=post_to_costs,
            )
            messages.success(
                request,
                f"تم اعتماد كشف الرواتب «{run.title}» بإجمالي صافي {run.total_payroll_net}."
                + (" وتم ترحيله لتكاليف المصنع." if run.posted_to_costs else ""),
            )
            return redirect("hr:payroll_run_detail", pk=run.pk)

    preview = calculate_payroll_preview(date_from, date_to)

    q = (request.GET.get("q") or "").strip()
    dept_filter = (request.GET.get("department") or "").strip()
    filtered_lines = preview["lines"]
    if q:
        q_low = q.lower()
        filtered_lines = [
            ln for ln in filtered_lines
            if q_low in ln["employee"].full_name.lower() or q_low in ln["employee"].code.lower()
        ]
    if dept_filter:
        filtered_lines = [ln for ln in filtered_lines if str(ln["employee"].department_id) == dept_filter]

    daily_chart = [
        {
            "label": d["date"].strftime("%m-%d"),
            "received_kg": float(d["received_kg"]),
            "pool": float(d["day_pool"]),
        }
        for d in preview["daily_breakdown"]
    ]
    emp_chart = [
        {
            "label": ln["employee"].full_name[:18],
            "receiving_share": float(ln["receiving_share"]),
            "net_salary": float(ln["net_salary"]),
        }
        for ln in preview["lines"][:12]
    ]

    departments = Department.objects.filter(is_active=True).order_by("name")
    past_runs = PayrollRun.objects.order_by("-id")[:15]

    return render(
        request,
        "hr/payroll.html",
        {
            "preview": preview,
            "filtered_lines": filtered_lines,
            "config": preview["config"],
            "date_from": preview["date_from"],
            "date_to": preview["date_to"],
            "departments": departments,
            "q": q,
            "dept_filter": dept_filter,
            "daily_chart": daily_chart,
            "emp_chart": emp_chart,
            "past_runs": past_runs,
        },
    )


@manager_required
def hr_payroll_run_detail(request, pk):
    run = get_object_or_404(PayrollRun, pk=pk)
    q = (request.GET.get("q") or "").strip()
    lines = run.lines.select_related("employee", "employee__department").all()
    if q:
        lines = lines.filter(Q(employee__full_name__icontains=q) | Q(employee__code__icontains=q))
    return render(
        request,
        "hr/payroll_run_detail.html",
        {"run": run, "lines": lines, "q": q},
    )


@manager_required
def hr_reports(request):
    ensure_default_hr_setup()
    today = timezone.localdate()
    date_from = _parse_date(request.GET.get("date_from"), today.replace(day=1))
    date_to = _parse_date(request.GET.get("date_to"), today)
    if date_to < date_from:
        date_from, date_to = date_to, date_from

    q = (request.GET.get("q") or "").strip()
    dept_filter = (request.GET.get("department") or "").strip()
    status_filter = (request.GET.get("status") or "").strip()

    preview = calculate_payroll_preview(date_from, date_to)

    att_qs = (
        AttendanceRecord.objects.filter(date__gte=date_from, date__lte=date_to)
        .select_related("employee", "employee__department")
        .order_by("-date", "employee__department__name", "employee__full_name")
    )
    if q:
        att_qs = att_qs.filter(Q(employee__full_name__icontains=q) | Q(employee__code__icontains=q))
    if dept_filter:
        att_qs = att_qs.filter(employee__department_id=dept_filter)

    minutes_by_emp: dict[int, int] = {}
    detailed_records = []
    for ar in att_qs:
        duration_str = "—"
        if ar.check_in and ar.check_out:
            dt_in = datetime.combine(ar.date, ar.check_in)
            dt_out = datetime.combine(ar.date, ar.check_out)
            if dt_out >= dt_in:
                mins = int((dt_out - dt_in).total_seconds() // 60)
                minutes_by_emp[ar.employee_id] = minutes_by_emp.get(ar.employee_id, 0) + mins
                duration_str = f"{mins // 60} س {mins % 60:02d} د"
        if not status_filter or ar.status == status_filter:
            detailed_records.append({"record": ar, "duration": duration_str})

    emp_summary = []
    dept_summary_map: dict[int, dict] = {}
    total_present = 0
    total_late = 0
    total_absent = 0
    total_leave = 0

    for ln in preview["lines"]:
        emp = ln["employee"]
        if q and q.lower() not in emp.full_name.lower() and q.lower() not in emp.code.lower():
            continue
        if dept_filter and str(emp.department_id) != dept_filter:
            continue

        recorded_days = ln["days_present"] + ln["days_absent"] + ln["days_leave"]
        # Note: if include_late_as_present is True, days_present already includes days_late
        if preview["config"].include_late_as_present:
            attended = ln["days_present"]
            recorded_days = attended + ln["days_absent"] + ln["days_leave"]
        else:
            attended = ln["days_present"] + ln["days_late"]
            recorded_days = attended + ln["days_absent"] + ln["days_leave"]

        att_pct = round((attended / recorded_days) * 100) if recorded_days > 0 else 0
        hours_worked = round(minutes_by_emp.get(emp.pk, 0) / 60, 2)

        total_present += ln["days_present"]
        total_late += ln["days_late"]
        total_absent += ln["days_absent"]
        total_leave += ln["days_leave"]

        emp_summary.append(
            {
                **ln,
                "attendance_pct": att_pct,
                "hours_worked": hours_worked,
            }
        )

        d_id = emp.department_id
        if d_id not in dept_summary_map:
            dept_summary_map[d_id] = {
                "department": emp.department,
                "emp_count": 0,
                "days_present": 0,
                "days_absent": 0,
                "receiving_share": Decimal("0.0000"),
                "net_salary": Decimal("0.0000"),
            }
        ds = dept_summary_map[d_id]
        ds["emp_count"] += 1
        ds["days_present"] += ln["days_present"]
        ds["days_absent"] += ln["days_absent"]
        ds["receiving_share"] += ln["receiving_share"]
        ds["net_salary"] += ln["net_salary"]

    dept_summary = list(dept_summary_map.values())
    departments = Department.objects.filter(is_active=True).order_by("name")

    return render(
        request,
        "hr/reports.html",
        {
            "date_from": preview["date_from"],
            "date_to": preview["date_to"],
            "q": q,
            "dept_filter": dept_filter,
            "status_filter": status_filter,
            "statuses": AttendanceStatus.choices,
            "departments": departments,
            "emp_summary": emp_summary,
            "dept_summary": dept_summary,
            "detailed_records": detailed_records[:300],
            "totals": preview["totals"],
            "total_present": total_present,
            "total_late": total_late,
            "total_absent": total_absent,
            "total_leave": total_leave,
        },
    )
