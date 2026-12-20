from django.conf import settings
from django.db import models


class ChatRole(models.TextChoices):
    USER = "USER", "المستخدم"
    ASSISTANT = "ASSISTANT", "المساعد الذكي"


class ChatConversation(models.Model):
    """Per-user isolated chat session with conversation memory context."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="المستخدم",
        on_delete=models.CASCADE,
        related_name="assistant_conversations",
    )
    title = models.CharField(verbose_name="عنوان المحادثة", max_length=180, default="محادثة جديدة")
    context_json = models.JSONField(verbose_name="سياق المحادثة", default=dict, blank=True)
    is_archived = models.BooleanField(verbose_name="مؤرشفة", default=False)
    created_at = models.DateTimeField(verbose_name="تاريخ الإنشاء", auto_now_add=True)
    updated_at = models.DateTimeField(verbose_name="آخر تحديث", auto_now=True, db_index=True)

    class Meta:
        verbose_name = "محادثة مساعد ذكي"
        verbose_name_plural = "محادثات المساعد الذكي"
        ordering = ("-updated_at", "-id")

    def __str__(self):
        return f"{self.user_id} - {self.title}"


class ChatMessage(models.Model):
    """Single message within a ChatConversation."""

    id = models.BigAutoField(primary_key=True)
    conversation = models.ForeignKey(
        ChatConversation,
        verbose_name="المحادثة",
        on_delete=models.CASCADE,
        related_name="messages",
    )
    role = models.CharField(verbose_name="المرسل", max_length=12, choices=ChatRole.choices)
    content = models.TextField(verbose_name="المحتوى")
    intent = models.CharField(verbose_name="التصنيف", max_length=60, blank=True, default="")
    metadata_json = models.JSONField(verbose_name="بيانات إضافية", default=dict, blank=True)
    created_at = models.DateTimeField(verbose_name="وقت الإرسال", auto_now_add=True)

    class Meta:
        verbose_name = "رسالة محادثة"
        verbose_name_plural = "رسائل المحادثات"
        ordering = ("created_at", "id")

    def __str__(self):
        return f"{self.conversation_id} [{self.role}]: {self.content[:40]}"


class TrainingExampleStatus(models.TextChoices):
    PENDING_REVIEW = "PENDING_REVIEW", "قيد المراجعة"
    APPROVED = "APPROVED", "معتمد"
    REJECTED = "REJECTED", "مرفوض"


class TrainingExample(models.Model):
    """Curated, versioned training example reviewed by an administrator before promotion."""

    id = models.BigAutoField(primary_key=True)
    version = models.CharField(verbose_name="الإصدار", max_length=20, default="1.0")
    domain = models.CharField(verbose_name="المجال", max_length=60, db_index=True)
    language = models.CharField(verbose_name="اللغة/اللهجة", max_length=20, default="ar-eg")
    utterance = models.TextField(verbose_name="صياغة المستخدم")
    expected_intent = models.CharField(verbose_name="النية المتوقعة", max_length=60, db_index=True)
    expected_tool = models.CharField(verbose_name="الأداة/الإجراء المتوقع", max_length=80, blank=True, default="")
    expected_report_category = models.CharField(verbose_name="تصنيف التقرير المتوقع", max_length=32, blank=True, default="")
    expected_entities_json = models.JSONField(verbose_name="الكيانات المتوقعة", default=dict, blank=True)
    expected_execution = models.CharField(verbose_name="نتيجة التنفيذ المتوقعة", max_length=60, blank=True, default="")
    notes = models.TextField(verbose_name="ملاحظات", blank=True, default="")
    status = models.CharField(
        verbose_name="حالة المراجعة",
        max_length=20,
        choices=TrainingExampleStatus.choices,
        default=TrainingExampleStatus.PENDING_REVIEW,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="راجعه",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_training_examples",
    )
    reviewed_at = models.DateTimeField(verbose_name="تاريخ المراجعة", null=True, blank=True)
    created_at = models.DateTimeField(verbose_name="تاريخ الإضافة", auto_now_add=True)

    class Meta:
        verbose_name = "مثال تدريبي للمساعد"
        verbose_name_plural = "أمثلة تدريب المساعد الذكي"
        ordering = ("-created_at", "-id")

    def __str__(self):
        return f"[{self.domain}] {self.utterance[:50]}"


class FailedInteractionStatus(models.TextChoices):
    NEW = "NEW", "جديد"
    REVIEWED = "REVIEWED", "تحت المراجعة / تمت المراجعة"
    RESOLVED = "RESOLVED", "تم الحل"
    ADDED_TO_KB = "ADDED_TO_KB", "أُضيف لقاعدة المعرفة"
    ADDED_TO_EVAL = "ADDED_TO_EVAL", "أُضيف لمجموعة التقييم"
    PROMOTED = "PROMOTED", "تمت ترقيته لمثال تدريبي"
    NOT_AN_AI_FAILURE = "NOT_AN_AI_FAILURE", "ليس خطأ في المساعد"
    DISMISSED = "DISMISSED", "مستبعد"


class FailedInteractionCategory(models.TextChoices):
    UNKNOWN_INTENT = "UNKNOWN_INTENT", "نية غير مفهومة"
    WRONG_INTENT = "WRONG_INTENT", "نية خاطئة"
    WRONG_ANSWER = "WRONG_ANSWER", "إجابة غير صحيحة"
    UNSUPPORTED_FEATURE = "UNSUPPORTED_FEATURE", "ميزة غير مدعومة"
    CONTEXT_LOSS = "CONTEXT_LOSS", "فقدان سياق المحادثة"
    REPORT_FAILURE = "REPORT_FAILURE", "فشل توليد تقرير"
    SECURITY_BLOCK = "SECURITY_BLOCK", "حظر أمني"
    SYSTEM_ERROR = "SYSTEM_ERROR", "خطأ تقني"


class FailedInteractionLog(models.Model):
    """Logs low-confidence, negatively rated, or failed interactions for admin review (never auto-learned)."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="المستخدم",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assistant_failed_logs",
    )
    conversation = models.ForeignKey(
        ChatConversation,
        verbose_name="المحادثة",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="failed_logs",
    )
    utterance = models.TextField(verbose_name="رسالة المستخدم")
    detected_intent = models.CharField(verbose_name="النية المكتشفة", max_length=60, blank=True, default="")
    entities_json = models.JSONField(verbose_name="الكيانات المكتشفة", default=dict, blank=True)
    selected_tool = models.CharField(verbose_name="الأداة أو التقرير", max_length=80, blank=True, default="")
    failure_category = models.CharField(
        verbose_name="فئة المشكلة",
        max_length=32,
        choices=FailedInteractionCategory.choices,
        default=FailedInteractionCategory.UNKNOWN_INTENT,
        db_index=True,
    )
    confidence = models.CharField(verbose_name="مستوى الثقة", max_length=20, blank=True, default="")
    assistant_reply = models.TextField(verbose_name="رد المساعد", blank=True, default="")
    context_snapshot_json = models.JSONField(verbose_name="لقطة السياق السابق", default=list, blank=True)
    error_details = models.TextField(verbose_name="تفاصيل الخطأ", blank=True, default="")
    failure_reason = models.CharField(verbose_name="سبب التسجيل", max_length=120, blank=True, default="")
    was_corrected = models.BooleanField(verbose_name="صححه المستخدم", default=False)
    root_cause = models.TextField(verbose_name="السبب الجذري", blank=True, default="")
    user_feedback_rating = models.CharField(verbose_name="تقييم المستخدم", max_length=16, blank=True, default="")
    suggested_intent = models.CharField(verbose_name="النية الصحيحة المقترحة", max_length=60, blank=True, default="")
    corrected_answer = models.TextField(verbose_name="الإجابة الصحيحة المعتمدة", blank=True, default="")
    suggested_notes = models.TextField(verbose_name="ملاحظات التصحيح", blank=True, default="")
    status = models.CharField(
        verbose_name="الحالة",
        max_length=20,
        choices=FailedInteractionStatus.choices,
        default=FailedInteractionStatus.NEW,
        db_index=True,
    )
    resolved_at = models.DateTimeField(verbose_name="تاريخ المعالجة", null=True, blank=True)
    created_at = models.DateTimeField(verbose_name="الوقت", auto_now_add=True)

    class Meta:
        verbose_name = "سجل تفاعل يحتاج مراجعة"
        verbose_name_plural = "سجلات التفاعلات التي تحتاج مراجعة"
        ordering = ("-created_at", "-id")

    def __str__(self):
        return f"[{self.status}] {self.utterance[:50]}"


class DynamicReport(models.Model):
    """Saved AI-generated dynamic report, strictly separate from legacy core.ScheduledReport."""

    id = models.BigAutoField(primary_key=True)
    title = models.CharField(verbose_name="عنوان التقرير", max_length=200)
    description = models.TextField(verbose_name="وصف التقرير", blank=True, default="")
    source_request = models.TextField(verbose_name="نص الطلب الأصلي", blank=True, default="")
    spec_json = models.JSONField(verbose_name="مواصفات التقرير القابلة لإعادة التنفيذ", default=dict, blank=True)
    tables_json = models.JSONField(verbose_name="الجداول الديناميكية", default=list, blank=True)
    summary_json = models.JSONField(verbose_name="ملخص الأرقام والإجماليات", default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="أنشأه",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ai_dynamic_reports",
    )
    created_at = models.DateTimeField(verbose_name="تاريخ التوليد", auto_now_add=True)

    class Meta:
        verbose_name = "تقرير ديناميكي (المساعد الذكي)"
        verbose_name_plural = "التقارير الديناميكية (المساعد الذكي)"
        ordering = ("-created_at", "-id")

    def __str__(self):
        return f"#{self.pk} - {self.title}"


class FeedbackRating(models.TextChoices):
    UP = "UP", "مفيد / صحيح"
    DOWN = "DOWN", "غير صحيح / غير مفيد"
    REPORT = "REPORT", "الإبلاغ عن مشكلة"


class AnswerFeedback(models.Model):
    """Per-message user evaluation linked to exact assistant message, user, and conversation."""

    id = models.BigAutoField(primary_key=True)
    message = models.ForeignKey(
        ChatMessage,
        verbose_name="رسالة المساعد",
        on_delete=models.CASCADE,
        related_name="feedbacks",
    )
    conversation = models.ForeignKey(
        ChatConversation,
        verbose_name="المحادثة",
        on_delete=models.CASCADE,
        related_name="feedbacks",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="المستخدم",
        on_delete=models.CASCADE,
        related_name="assistant_feedbacks",
    )
    rating = models.CharField(
        verbose_name="التقييم",
        max_length=12,
        choices=FeedbackRating.choices,
        db_index=True,
    )
    reason = models.TextField(verbose_name="تفاصيل الملاحظة", blank=True, default="")
    created_at = models.DateTimeField(verbose_name="وقت التقييم", auto_now_add=True)
    updated_at = models.DateTimeField(verbose_name="آخر تعديل", auto_now=True)

    class Meta:
        verbose_name = "تقييم إجابة مساعد"
        verbose_name_plural = "تقييمات إجابات المساعد"
        constraints = [
            models.UniqueConstraint(fields=["message", "user"], name="uniq_assistant_feedback_msg_user"),
        ]
        ordering = ("-updated_at", "-id")

    def __str__(self):
        return f"msg#{self.message_id} [{self.rating}] by u#{self.user_id}"
