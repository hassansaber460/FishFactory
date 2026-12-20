from django.contrib import admin
from django.utils import timezone

from assistant.models import (
    AnswerFeedback,
    ChatConversation,
    ChatMessage,
    DynamicReport,
    FailedInteractionLog,
    FailedInteractionStatus,
    TrainingExample,
    TrainingExampleStatus,
)


class ChatMessageInline(admin.TabularInline):
    model = ChatMessage
    extra = 0
    readonly_fields = ("role", "content", "intent", "metadata_json", "created_at")
    can_delete = False


@admin.register(ChatConversation)
class ChatConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "title", "is_archived", "updated_at")
    list_filter = ("is_archived", "user")
    search_fields = ("title", "user__username", "user__full_name")
    readonly_fields = ("context_json", "created_at", "updated_at")
    inlines = [ChatMessageInline]


@admin.register(TrainingExample)
class TrainingExampleAdmin(admin.ModelAdmin):
    list_display = ("id", "domain", "language", "expected_intent", "expected_tool", "status", "version", "created_at")
    list_filter = ("status", "domain", "language", "expected_intent", "version")
    search_fields = ("utterance", "expected_intent", "expected_tool", "notes")
    readonly_fields = ("reviewed_by", "reviewed_at", "created_at")
    actions = ("approve_examples", "reject_examples")

    @admin.action(description="اعتماد الأمثلة المحددة")
    def approve_examples(self, request, queryset):
        queryset.update(
            status=TrainingExampleStatus.APPROVED,
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )

    @admin.action(description="رفض الأمثلة المحددة")
    def reject_examples(self, request, queryset):
        queryset.update(
            status=TrainingExampleStatus.REJECTED,
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )


@admin.register(FailedInteractionLog)
class FailedInteractionLogAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "detected_intent", "failure_reason", "status", "created_at")
    list_filter = ("status", "detected_intent", "failure_reason")
    search_fields = ("utterance", "assistant_reply", "suggested_intent", "suggested_notes")
    readonly_fields = ("user", "utterance", "detected_intent", "assistant_reply", "failure_reason", "created_at")
    actions = ("promote_to_training_example", "dismiss_logs")

    @admin.action(description="ترقية السجلات المحددة إلى أمثلة تدريبية قيد المراجعة")
    def promote_to_training_example(self, request, queryset):
        created = 0
        for log in queryset:
            if log.status == FailedInteractionStatus.PROMOTED:
                continue
            TrainingExample.objects.create(
                domain="review_promoted",
                language="ar-eg",
                utterance=log.utterance,
                expected_intent=log.suggested_intent or log.detected_intent or "CLARIFICATION",
                notes=log.suggested_notes or f"مُرقّى من سجل #{log.pk} ({log.failure_reason})",
                status=TrainingExampleStatus.PENDING_REVIEW,
            )
            log.status = FailedInteractionStatus.PROMOTED
            log.save(update_fields=["status"])
            created += 1
        self.message_user(request, f"تم إنشاء {created} مثال تدريبي قيد المراجعة.")

    @admin.action(description="استبعاد السجلات المحددة")
    def dismiss_logs(self, request, queryset):
        queryset.update(status=FailedInteractionStatus.DISMISSED)


@admin.register(DynamicReport)
class DynamicReportAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "created_by", "created_at")
    list_filter = ("created_by", "created_at")
    search_fields = ("title", "description", "source_request")
    readonly_fields = ("title", "description", "source_request", "spec_json", "tables_json", "summary_json", "created_by", "created_at")


@admin.register(AnswerFeedback)
class AnswerFeedbackAdmin(admin.ModelAdmin):
    list_display = ("id", "message", "user", "rating", "created_at")
    list_filter = ("rating", "created_at")
    search_fields = ("reason", "user__username")
    readonly_fields = ("message", "conversation", "user", "rating", "reason", "created_at", "updated_at")
