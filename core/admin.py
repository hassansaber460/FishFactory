from django.contrib import admin

from core.models import ReportNotification, ScheduledReport


@admin.register(ScheduledReport)
class ScheduledReportAdmin(admin.ModelAdmin):
    list_display = ("title", "report_scope", "report_category", "next_run_at", "last_run_at", "is_active")
    list_filter = ("report_scope", "report_category", "is_active")
    search_fields = ("title", "notes")
    filter_horizontal = ("target_users",)


@admin.register(ReportNotification)
class ReportNotificationAdmin(admin.ModelAdmin):
    list_display = ("title", "scheduled_report", "is_read", "triggered_at")
    list_filter = ("is_read", "triggered_at")
    search_fields = ("title", "summary_text")
    filter_horizontal = ("target_users", "read_by")
