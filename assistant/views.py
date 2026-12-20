import json

from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from assistant.models import (
    AnswerFeedback,
    ChatConversation,
    ChatMessage,
    ChatRole,
    DynamicReport,
    FailedInteractionCategory,
    FailedInteractionLog,
    FailedInteractionStatus,
    FeedbackRating,
    TrainingExample,
    TrainingExampleStatus,
)
from assistant.services.orchestrator import process_chat_message
from assistant.services.providers import get_provider_label
from core.auth import manager_required
from core.pdf_export import build_pdf_response
from core.xlsx_export import build_xlsx_response

SUGGESTED_QUESTIONS = [
    {"label": "🔔 ذكرني بتقرير المخزون يومياً", "text": "ذكرني بتقرير المخزون يومياً"},
    {"label": "📤 جهز تقرير المبيعات وابعته للجميع", "text": "جهز تقرير المبيعات وابعته للجميع"},
    {"label": "⚡ طلع لي آخر فاتورة للطباعة", "text": "طلع لي آخر فاتورة للطباعة بسرعة"},
    {"label": "❄️ كم لدينا من السمك المجمد؟", "text": "كم لدينا من السمك المجمد حالياً؟"},
    {"label": "📦 المتاح للبيع منها", "text": "كم المتاح للبيع منها؟"},
    {"label": "🧾 الفواتير الآجلة غير المسددة", "text": "ما الفواتير الآجلة المتبقي عليها سداد؟"},
    {"label": "👥 حضور الموظفين اليوم", "text": "كم عدد الموظفين الحضور اليوم؟"},
    {"label": "❓ كيف أسجل مورّد جديد؟", "text": "كيف أسجل مورّد جديد؟"},
]


def _get_single_conversation(user) -> ChatConversation:
    """Return the user's single persistent chat conversation."""
    conv = (
        ChatConversation.objects.filter(user=user, is_archived=False)
        .order_by("id")
        .first()
    )
    if conv is None:
        conv = ChatConversation.objects.create(user=user, title="المساعد الذكي")
    return conv


_INITIAL_PAGE_SIZE = 30
_CHAT_RETENTION_DAYS = 5


def prune_old_chat_messages(days: int = _CHAT_RETENTION_DAYS) -> int:
    """Delete chat messages older than `days` to keep chat history fast and lightweight."""
    from assistant.models import ChatMessage
    cutoff = timezone.now() - timedelta(days=days)
    deleted_cnt, _ = ChatMessage.objects.filter(created_at__lt=cutoff).delete()
    return deleted_cnt


@manager_required
def chat_home_view(request):
    prune_old_chat_messages(_CHAT_RETENTION_DAYS)
    conv = _get_single_conversation(request.user)
    recent_desc = list(conv.messages.order_by("-id")[: _INITIAL_PAGE_SIZE + 1])
    has_more = len(recent_desc) > _INITIAL_PAGE_SIZE
    chat_messages = list(reversed(recent_desc[:_INITIAL_PAGE_SIZE]))
    oldest_id = chat_messages[0].pk if chat_messages else 0
    return render(
        request,
        "assistant/chat.html",
        {
            "active_conv": conv,
            "chat_messages": chat_messages,
            "has_more": has_more,
            "oldest_id": oldest_id,
            "retention_days": _CHAT_RETENTION_DAYS,
            "suggested_questions": SUGGESTED_QUESTIONS,
            "provider_label": get_provider_label(),
        },
    )


@manager_required
def chat_older_messages_view(request):
    """Load older messages incrementally when scrolling up (owner-isolated)."""
    conv = _get_single_conversation(request.user)
    try:
        before_id = int(request.GET.get("before_id") or 0)
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "invalid before_id"}, status=400)
    if before_id <= 0:
        return JsonResponse({"ok": True, "messages": [], "has_more": False, "oldest_id": 0})

    older_desc = list(conv.messages.filter(id__lt=before_id).order_by("-id")[: _INITIAL_PAGE_SIZE + 1])
    has_more = len(older_desc) > _INITIAL_PAGE_SIZE
    older_msgs = list(reversed(older_desc[:_INITIAL_PAGE_SIZE]))
    oldest_id = older_msgs[0].pk if older_msgs else before_id
    return JsonResponse(
        {
            "ok": True,
            "has_more": has_more,
            "oldest_id": oldest_id,
            "messages": [
                {
                    "id": m.pk,
                    "role": m.role,
                    "content": m.content,
                    "created_at": timezone.localtime(m.created_at).strftime("%H:%M"),
                }
                for m in older_msgs
            ],
        }
    )


@manager_required
def chat_conversation_view(request, pk: int):
    # Single-chat mode: redirect any legacy conversation link to the unified chat.
    return redirect("assistant:chat")


@manager_required
@require_POST
def chat_new_conversation_view(request):
    """Clear the single chat and start fresh."""
    conv = _get_single_conversation(request.user)
    conv.messages.all().delete()
    conv.context_json = {}
    conv.title = "المساعد الذكي"
    conv.save(update_fields=["context_json", "title", "updated_at"])
    messages.success(request, "تم مسح المحادثة وبدء جلسة جديدة.")
    return redirect("assistant:chat")


@manager_required
@require_POST
def chat_delete_conversation_view(request, pk: int):
    return chat_new_conversation_view(request)


@manager_required
@require_POST
def chat_send_message_view(request):
    if request.content_type and "application/json" in request.content_type:
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({"ok": False, "error": "صيغة الطلب غير صالحة."}, status=400)
        raw_message = payload.get("message") or ""
    else:
        raw_message = request.POST.get("message") or ""

    conv = _get_single_conversation(request.user)

    try:
        assistant_msg = process_chat_message(conv, raw_message, request.user)
    except ValueError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        return JsonResponse(
            {"ok": False, "error": f"حدث خطأ أثناء معالجة الطلب: {exc}"},
            status=500,
        )

    meta = assistant_msg.metadata_json or {}
    return JsonResponse(
        {
            "ok": True,
            "conversation_id": conv.pk,
            "reply": {
                "id": assistant_msg.pk,
                "content": assistant_msg.content,
                "intent": assistant_msg.intent,
                "provider": meta.get("provider", "local"),
                "as_of": meta.get("as_of", ""),
                "calculation_notes": meta.get("calculation_notes", ""),
                "created_at": assistant_msg.created_at.strftime("%H:%M"),
            },
        }
    )


def _get_authorized_dynamic_report(request, pk: int) -> DynamicReport:
    report = get_object_or_404(DynamicReport, pk=pk)
    if report.created_by_id and report.created_by_id != request.user.pk and not request.user.is_superuser:
        raise PermissionDenied("غير مصرح لك بعرض هذا التقرير.")
    return report


@manager_required
def dynamic_report_detail_view(request, pk: int):
    report = _get_authorized_dynamic_report(request, pk)
    return render(
        request,
        "assistant/dynamic_report_detail.html",
        {"report": report},
    )


@manager_required
def dynamic_report_export_view(request, pk: int, fmt: str):
    report = _get_authorized_dynamic_report(request, pk)
    sheets = [
        (
            (tbl.get("title") or f"جدول {idx + 1}")[:30],
            tbl.get("columns") or [],
            tbl.get("rows") or [],
        )
        for idx, tbl in enumerate(report.tables_json or [])
    ]
    if not sheets:
        sheets = [("الملخص", ["البيان", "القيمة"], [[k, str(v)] for k, v in (report.summary_json or {}).items()])]
    filename = f"dynamic_report_{report.pk}"
    if fmt == "xlsx":
        return build_xlsx_response(filename, sheets)
    if fmt == "pdf":
        return build_pdf_response(
            filename,
            report.title,
            report.description or f"تقرير ديناميكي #{report.pk}",
            sheets,
        )
    return JsonResponse({"ok": False, "error": "صيغة التصدير غير مدعومة."}, status=400)


def _extract_tables_from_markdown(text: str) -> list[tuple[str, list[str], list[list]]]:
    """Parse markdown tables (or structured text lines) from any assistant answer into export sheets."""
    import re

    clean_lines = [ln.strip() for ln in (text or "").splitlines()]
    sheets: list[tuple[str, list[str], list[list]]] = []
    i = 0
    tbl_idx = 1

    def _strip_md(val: str) -> str:
        val = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", val)
        val = val.replace("**", "").replace("`", "")
        return val.strip()

    while i < len(clean_lines):
        ln = clean_lines[i]
        if (
            ln.startswith("|")
            and ln.endswith("|")
            and i + 1 < len(clean_lines)
            and re.match(r"^\|[\s:|\-]+\|$", clean_lines[i + 1])
        ):
            headers = [_strip_md(c) for c in ln[1:-1].split("|")]
            rows = []
            i += 2
            while i < len(clean_lines) and clean_lines[i].startswith("|") and clean_lines[i].endswith("|"):
                cells = [_strip_md(c) for c in clean_lines[i][1:-1].split("|")]
                rows.append(cells)
                i += 1
            sheets.append((f"جدول {tbl_idx}", headers, rows))
            tbl_idx += 1
            continue
        i += 1

    if not sheets:
        bullet_rows = []
        for ln in clean_lines:
            if not ln:
                continue
            s = _strip_md(re.sub(r"^[-•*]\s*", "", ln))
            if ":" in s and len(s.split(":", 1)[0]) <= 45:
                k, v = s.split(":", 1)
                bullet_rows.append([k.strip(), v.strip()])
            else:
                bullet_rows.append(["البيان", s])
        sheets.append(("الإجابة", ["البند", "القيمة"], bullet_rows or [["البيان", _strip_md(text)]]))

    return sheets


@manager_required
def message_export_view(request, pk: int, fmt: str):
    """Universal Excel/PDF export for ANY individual assistant answer (owner or superuser only)."""
    msg = get_object_or_404(ChatMessage.objects.select_related("conversation"), pk=pk, role=ChatRole.ASSISTANT)
    if msg.conversation.user_id != request.user.pk and not request.user.is_superuser:
        raise PermissionDenied("غير مصرح لك بتصدير هذه الرسالة.")

    sheets = _extract_tables_from_markdown(msg.content)
    filename = f"fishfactory_ai_answer_{msg.pk}"
    title = "تقرير إجابة المساعد الذكي — FishFactory"
    subtitle = f"رسالة #{msg.pk} • {timezone.localtime(msg.created_at).strftime('%Y-%m-%d %H:%M')}"

    if fmt == "xlsx":
        return build_xlsx_response(filename, sheets)
    if fmt == "pdf":
        return build_pdf_response(filename, title, subtitle, sheets)
    return JsonResponse({"ok": False, "error": "صيغة التصدير غير مدعومة."}, status=400)


@manager_required
@require_POST
def message_feedback_view(request, pk: int):
    """Save user feedback (UP/DOWN/REPORT) linked to the exact assistant message & owner conversation."""
    msg = get_object_or_404(ChatMessage.objects.select_related("conversation"), pk=pk, role=ChatRole.ASSISTANT)
    if msg.conversation.user_id != request.user.pk and not request.user.is_superuser:
        raise PermissionDenied("غير مصرح لك بتقييم هذه الرسالة.")

    if request.content_type and "application/json" in request.content_type:
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({"ok": False, "error": "صيغة الطلب غير صالحة."}, status=400)
    else:
        payload = request.POST

    rating = (payload.get("rating") or "").strip().upper()
    reason = (payload.get("reason") or "").strip()[:1000]
    if rating not in FeedbackRating.values:
        return JsonResponse({"ok": False, "error": "قيمة التقييم غير صالحة."}, status=400)

    fb, _created = AnswerFeedback.objects.update_or_create(
        message=msg,
        user=request.user,
        defaults={
            "conversation": msg.conversation,
            "rating": rating,
            "reason": reason,
        },
    )

    # Record negative feedback / problem reports into FailedInteractionLog for admin review (never auto-learned)
    if rating in (FeedbackRating.DOWN, FeedbackRating.REPORT):
        prev_user_msg = (
            msg.conversation.messages.filter(role=ChatRole.USER, id__lt=msg.pk).order_by("-id").first()
        )
        snapshot = [
            {"role": m.role, "content": m.content[:220], "intent": m.intent}
            for m in reversed(list(msg.conversation.messages.filter(id__lte=msg.pk).order_by("-id")[:5]))
        ]
        FailedInteractionLog.objects.create(
            user=request.user,
            conversation=msg.conversation,
            utterance=prev_user_msg.content if prev_user_msg else "(تقييم على رسالة)",
            detected_intent=msg.intent or "",
            assistant_reply=msg.content[:1000],
            failure_category=FailedInteractionCategory.WRONG_ANSWER,
            user_feedback_rating=rating,
            failure_reason=reason or ("user_negative_feedback" if rating == FeedbackRating.DOWN else "user_problem_report"),
            context_snapshot_json=snapshot,
            status=FailedInteractionStatus.NEW,
        )

    return JsonResponse({"ok": True, "feedback_id": fb.pk, "rating": fb.rating})


@manager_required
def quality_dashboard_view(request):
    """Superuser-only AI Quality Management & Failure Analytics Dashboard."""
    if not request.user.is_superuser:
        raise PermissionDenied("لوحة جودة المساعد الذكي متاحة للمشرف العام فقط.")

    logs_qs = FailedInteractionLog.objects.select_related("user", "conversation").order_by("-created_at", "-id")
    cat_filter = (request.GET.get("category") or "").strip()
    status_filter = (request.GET.get("status") or "").strip()
    date_from = (request.GET.get("date_from") or "").strip()
    date_to = (request.GET.get("date_to") or "").strip()
    user_filter = (request.GET.get("user") or "").strip()
    if cat_filter:
        logs_qs = logs_qs.filter(failure_category=cat_filter)
    if status_filter:
        logs_qs = logs_qs.filter(status=status_filter)
    if date_from:
        logs_qs = logs_qs.filter(created_at__date__gte=date_from)
    if date_to:
        logs_qs = logs_qs.filter(created_at__date__lte=date_to)
    if user_filter:
        logs_qs = logs_qs.filter(user__username=user_filter)

    total_questions = ChatMessage.objects.filter(role=ChatRole.USER).count()
    fb_qs = AnswerFeedback.objects.all()
    total_fb = fb_qs.count()
    up_cnt = fb_qs.filter(rating=FeedbackRating.UP).count()
    down_cnt = fb_qs.filter(rating__in=[FeedbackRating.DOWN, FeedbackRating.REPORT]).count()
    pos_pct = round((up_cnt / total_fb) * 100, 1) if total_fb else 0.0
    neg_pct = round((down_cnt / total_fb) * 100, 1) if total_fb else 0.0

    all_logs = FailedInteractionLog.objects.all()
    total_cases = all_logs.count()
    resolved_cnt = all_logs.filter(
        status__in=[
            FailedInteractionStatus.REVIEWED,
            FailedInteractionStatus.RESOLVED,
            FailedInteractionStatus.ADDED_TO_KB,
            FailedInteractionStatus.ADDED_TO_EVAL,
            FailedInteractionStatus.PROMOTED,
            FailedInteractionStatus.NOT_AN_AI_FAILURE,
            FailedInteractionStatus.DISMISSED,
        ]
    ).count()
    res_pct = round((resolved_cnt / total_cases) * 100, 1) if total_cases else 0.0

    by_category = list(all_logs.values("failure_category").annotate(cnt=Count("id")).order_by("-cnt"))
    by_intent = list(ChatMessage.objects.filter(role=ChatRole.ASSISTANT).exclude(intent="").values("intent").annotate(cnt=Count("id")).order_by("-cnt")[:10])
    top_repeated = list(all_logs.values("utterance").annotate(cnt=Count("id")).filter(cnt__gt=1).order_by("-cnt")[:8])
    by_user = list(all_logs.values("user__username").annotate(cnt=Count("id")).order_by("-cnt")[:10])

    return render(
        request,
        "assistant/quality_dashboard.html",
        {
            "logs": logs_qs[:100],
            "categories": FailedInteractionCategory.choices,
            "statuses": FailedInteractionStatus.choices,
            "cat_filter": cat_filter,
            "status_filter": status_filter,
            "date_from": date_from,
            "date_to": date_to,
            "user_filter": user_filter,
            "stats": {
                "total_questions": total_questions,
                "total_cases": total_cases,
                "unanswered": all_logs.filter(failure_category=FailedInteractionCategory.UNKNOWN_INTENT).count(),
                "wrong_answers": all_logs.filter(failure_category=FailedInteractionCategory.WRONG_ANSWER).count(),
                "unsupported": all_logs.filter(failure_category=FailedInteractionCategory.UNSUPPORTED_FEATURE).count(),
                "context_losses": all_logs.filter(failure_category=FailedInteractionCategory.CONTEXT_LOSS).count(),
                "resolved_pct": res_pct,
                "total_feedback": total_fb,
                "pos_pct": pos_pct,
                "neg_pct": neg_pct,
            },
            "by_category": by_category,
            "by_intent": by_intent,
            "top_repeated": top_repeated,
            "by_user": by_user,
        },
    )


@manager_required
@require_POST
def quality_case_update_view(request, pk: int):
    """Superuser action to resolve, annotate, or promote a failure case into TrainingExample."""
    if not request.user.is_superuser:
        raise PermissionDenied("غير مصرح.")

    log = get_object_or_404(FailedInteractionLog, pk=pk)
    new_status = (request.POST.get("status") or log.status).strip()
    new_cat = (request.POST.get("failure_category") or log.failure_category).strip()
    corrected = (request.POST.get("corrected_answer") or "").strip()
    root_cause = (request.POST.get("root_cause") or "").strip()
    notes = (request.POST.get("suggested_notes") or "").strip()
    promote = request.POST.get("promote") == "1"

    if new_status in FailedInteractionStatus.values:
        log.status = new_status
        if new_status in (
            FailedInteractionStatus.REVIEWED,
            FailedInteractionStatus.RESOLVED,
            FailedInteractionStatus.ADDED_TO_KB,
            FailedInteractionStatus.ADDED_TO_EVAL,
            FailedInteractionStatus.PROMOTED,
            FailedInteractionStatus.NOT_AN_AI_FAILURE,
            FailedInteractionStatus.DISMISSED,
        ):
            log.resolved_at = timezone.now()
    if new_cat in FailedInteractionCategory.values:
        log.failure_category = new_cat
    log.corrected_answer = corrected
    log.root_cause = root_cause
    log.suggested_notes = notes

    if promote and log.status != FailedInteractionStatus.PROMOTED:
        TrainingExample.objects.create(
            domain="review_promoted",
            language="ar-eg",
            utterance=log.utterance,
            expected_intent=log.suggested_intent or log.detected_intent or "CLARIFICATION",
            notes=notes or corrected or f"مُرقّى من حالة #{log.pk}",
            status=TrainingExampleStatus.PENDING_REVIEW,
        )
        log.status = FailedInteractionStatus.PROMOTED
        log.resolved_at = timezone.now()
        messages.success(request, f"تمت ترقية الحالة #{log.pk} إلى مثال تدريبي قيد المراجعة.")
    else:
        messages.success(request, f"تم تحديث الحالة #{log.pk} بنجاح.")

    log.save()
    return redirect("assistant:quality_dashboard")


@manager_required
def schema_coverage_view(request):
    """Superuser-only live database schema & semantic coverage dashboard."""
    if not request.user.is_superuser:
        raise PermissionDenied("لوحة تغطية قاعدة البيانات متاحة للمشرف العام فقط.")

    from assistant.services.schema_registry import find_relationship_path
    from assistant.services.semantic_layer import get_semantic_coverage_report

    cov = get_semantic_coverage_report()
    src = (request.GET.get("src") or "").strip()
    dst = (request.GET.get("dst") or "").strip()
    path_result = find_relationship_path(src, dst) if (src and dst) else None

    return render(
        request,
        "assistant/schema_coverage.html",
        {
            "cov": cov,
            "src": src,
            "dst": dst,
            "path_result": path_result,
            "all_labels": sorted(
                [m["label"] for m in cov["covered_models"]] + [m["label"] for m in cov["missing_semantics"]]
            ),
        },
    )
