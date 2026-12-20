from django.contrib import admin

from hr.models import (
    AttendanceRecord,
    Department,
    Employee,
    EmployeeAdjustment,
    HRPayrollConfig,
    PayrollLine,
    PayrollRun,
)

admin.site.register(Department)
admin.site.register(Employee)
admin.site.register(AttendanceRecord)
admin.site.register(EmployeeAdjustment)
admin.site.register(HRPayrollConfig)
admin.site.register(PayrollRun)
admin.site.register(PayrollLine)
