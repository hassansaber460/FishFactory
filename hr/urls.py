from django.urls import path

from hr import views

app_name = "hr"

urlpatterns = [
    path("", views.hr_dashboard, name="dashboard"),
    path("departments/", views.hr_departments, name="departments"),
    path("employees/", views.hr_employees, name="employees"),
    path("employees/<int:pk>/", views.hr_employee_detail, name="employee_detail"),
    path("attendance/", views.hr_attendance, name="attendance"),
    path("adjustments/", views.hr_adjustments, name="adjustments"),
    path("payroll/", views.hr_payroll, name="payroll"),
    path("payroll/runs/<int:pk>/", views.hr_payroll_run_detail, name="payroll_run_detail"),
    path("reports/", views.hr_reports, name="reports"),
]
