"""Safe, deterministic task executors for FishFactory AI Chat Assistant.

Strictly separates 4 distinct operations:
1. SEND_REPORT_NOW           — Generate and deliver an in-app notification immediately.
2. SCHEDULE_REPORT           — Create a ONE-TIME future ScheduledReport (NEVER sends immediately).
3. SCHEDULE_RECURRING_REPORT — Create a recurring (DAILY/MONTHLY/YEARLY) ScheduledReport.
4. QUICK_INVOICE             — Read-only lookup for invoices with open & QR print links.

Architecture invariants:
- The LLM never claims a task was scheduled or sent independently of Django ORM verification.
- Never silently falls back to ReportCategory.ALL when a specific report subject is unknown.
- Timezone defaults strictly to Asia/Muscat (settings.TIME_ZONE).
- Notification URLs use PUBLIC_BASE_URL if configured, otherwise safe relative reverse() paths
  (never hardcoded http://127.0.0.1:8000).
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from assistant.services.nlu import normalize_text
from assistant.services.sanitizer import sanitize_db_text
from core.models import ReportCategory, ReportScope, ScheduledReport
from core.reports_service import create_scheduled_report, trigger_scheduled_report_now

_MUSCAT_TZ = ZoneInfo("Asia/Muscat")

_SUPPORTED_REPORTS_AR = (
    "- **الفريزرات والثلاجات والمخزون** (`INVENTORY`)\n"
    "- **الاستلام والجودة** (`RECEIVING`)\n"
    "- **الإنتاج والتعبئة** (`PRODUCTION`)\n"
    "- **المبيعات وفواتير الآجل والحسابات** (`SALES_ACCOUNTS`)\n"
    "- **تقرير شامل لكل الأقسام** (`ALL`)"
)
_SUPPORTED_REPORTS_EN = (
    "- **Freezers, Cold Storage & Inventory** (`INVENTORY`)\n"
    "- **Receiving & Quality** (`RECEIVING`)\n"
    "- **Production & Packing** (`PRODUCTION`)\n"
    "- **Sales, Credit Invoices & Accounts** (`SALES_ACCOUNTS`)\n"
    "- **Full All-Departments Report** (`ALL`)"
)

_CATEGORY_RULES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (
        ReportCategory.INVENTORY,
        "الفريزرات والثلاجات والمخزون",
        "Cold Storage, Freezers & Inventory",
        (
            "تلاجات", "تلاجه", "ثلاجات", "ثلاجه", "تبريد", "فريزر", "فريزرات",
            "مخزون", "مجمد", "مجمده", "بالته", "بالتات", "غرف التبريد", "غرفه تبريد",
            "inventory", "stock", "freezer", "freezers", "cold storage", "cold room",
            "refrigerator", "refrigerators", "fridge", "fridges",
        ),
    ),
    (
        ReportCategory.SALES_ACCOUNTS,
        "المبيعات وفواتير الآجل والحسابات",
        "Sales, Credit Invoices & Accounts",
        (
            "مبيعات", "بيع", "فواتير", "فاتوره", "حسابات", "اجل", "عملاء", "ايرادات",
            "sales", "invoice", "invoices", "account", "accounts", "revenue",
        ),
    ),
    (
        ReportCategory.RECEIVING,
        "الاستلام والجودة",
        "Receiving & Quality",
        (
            "استلام", "جوده", "فرز", "مورد", "موردين", "توريد", "توريدات",
            "receiving", "quality", "supplier", "suppliers", "inspection",
        ),
    ),
    (
        ReportCategory.PRODUCTION,
        "الإنتاج والتعبئة",
        "Production & Packing",
        (
            "انتاج", "تعبئه", "تشغيل", "دفعه انتاج", "دفعات انتاج",
            "production", "batch", "batches", "packing",
        ),
    ),
    (
        ReportCategory.ALL,
        "تقرير شامل لكل الأقسام",
        "Full All-Departments Report",
        (
            "شامل", "كل الاقسام", "جميع الاقسام", "كامل", "عام", "المصنع كله",
            "all departments", "full report", "general report", "everything", "overall",
        ),
    ),
)

_RECURRENCE_RE = re.compile(
    r"\b(كل يوم|يوميا|يومي|كل شهر|شهريا|شهري|كل سنه|سنويا|سنوي|daily|every day|monthly|every month|yearly|annual)\b",
    re.I,
)
_FUTURE_DATE_KW_RE = re.compile(
    r"\b(بكره|بكرا|غدا|غداً|بعد بكره|tomorrow|next day|بعد ساعه|بعد \d+ (?:دقيقه|دقايق|ساعه|ساعات)|in \d+ (?:min|minute|minutes|hour|hours))\b",
    re.I,
)
_IMMEDIATE_KW_RE = re.compile(
    r"\b(دلوقتي|الان|الآن|حالا|حالاً|فورا|فوراً|now|right now|immediately|asap)\b",
    re.I,
)
_EXPLICIT_TIME_RE = re.compile(
    r"(?:الساعه|الساعة|ساعه|at|@)?\s*\b(\d{1,2})\s*(?::(\d{2}))?\s*(صباحا|صباحاً|الصبح|صبح|مساء|مساءً|بالليل|الليل|العصر|الظهر|am|pm)?\b",
    re.I,
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_RELATIVE_MINUTES_RE = re.compile(r"بعد\s+(\d{1,3})\s*(?:دقيقه|دقيقة|دقايق|دقائق|min|minute|minutes)", re.I)
_RELATIVE_HOURS_RE = re.compile(r"بعد\s+(\d{1,2})\s*(?:ساعه|ساعة|ساعات|hour|hours)", re.I)


def _app_url(path: str) -> str:
    """Return configured PUBLIC_BASE_URL + path, or safe relative path (never hardcoded localhost)."""
    base = (getattr(settings, "PUBLIC_BASE_URL", "") or "").strip().rstrip("/")
    if base and not ("127.0.0.1" in base or "localhost" in base):
        return f"{base}{path}"
    return path


def _detect_report_category(norm: str) -> tuple[str | None, str, str]:
    """Resolve report subject strictly against supported ReportCategory values.

    Returns (category_code_or_None, label_ar, label_en).
    Never silently substitutes ReportCategory.ALL for an unknown subject.
    """
    for code, lbl_ar, lbl_en, keywords in _CATEGORY_RULES:
        for kw in keywords:
            if " " in kw:
                if kw in norm:
                    return code, lbl_ar, lbl_en
            else:
                if re.search(rf"\b(?:ال|وال|بال|لل)?{re.escape(kw)}\b", norm):
                    return code, lbl_ar, lbl_en
                # Flexible substring match for 4+ char Arabic/English roots (e.g. التلاجات -> تلاجات)
                if len(kw) >= 4 and kw in norm:
                    return code, lbl_ar, lbl_en
    return None, "", ""


def _detect_report_scope(norm: str) -> tuple[str, str, str]:
    if any(k in norm for k in ("كل يوم", "يومي", "يوميا", "daily", "every day")):
        return ReportScope.DAILY, "يومي", "Daily"
    if any(k in norm for k in ("كل شهر", "شهري", "شهريا", "monthly", "every month")):
        return ReportScope.MONTHLY, "شهري", "Monthly"
    if any(k in norm for k in ("كل سنه", "سنوي", "سنويا", "yearly", "annual")):
        return ReportScope.YEARLY, "سنوي", "Yearly"
    return ReportScope.ONE_TIME, "مرة واحدة", "One-time"


def _has_explicit_time_token(raw_text: str, norm: str) -> bool:
    if re.search(r"\b\d{1,2}:\d{2}\b", raw_text):
        return True
    if re.search(r"(?:الساعه|الساعة|ساعه|ساعة|at\s+)\d{1,2}", raw_text, re.I):
        return True
    if re.search(r"\b\d{1,2}\s*(?:صباحا|صباحاً|الصبح|صبح|مساء|مساءً|بالليل|الليل|العصر|الظهر|am|pm)\b", raw_text, re.I):
        return True
    return False


def _has_schedule_signal(raw_text: str, norm: str) -> bool:
    """Return True whenever the message specifies a future date/time or recurrence."""
    if _RECURRENCE_RE.search(norm):
        return True
    if _FUTURE_DATE_KW_RE.search(norm):
        return True
    if _ISO_DATE_RE.search(raw_text):
        return True
    if _has_explicit_time_token(raw_text, norm):
        return True
    return False


def _extract_time_of_day(raw_text: str) -> tuple[time | None, str | None]:
    """Parse explicit clock time from text. Returns (time_obj, error_reason)."""
    # 1. HH:MM explicit pattern first
    m_hm = re.search(
        r"\b(\d{1,2}):(\d{2})\s*(صباحا|صباحاً|الصبح|صبح|مساء|مساءً|بالليل|الليل|العصر|الظهر|am|pm)?\b",
        raw_text,
        re.I,
    )
    if m_hm:
        hr = int(m_hm.group(1))
        mn = int(m_hm.group(2))
        mer = (m_hm.group(3) or "").lower()
    else:
        # 2. "الساعة 9" / "8 الصبح" / "9 pm"
        m_hr = re.search(
            r"(?:الساعه|الساعة|ساعه|ساعة|at\s+)\s*(\d{1,2})\s*(صباحا|صباحاً|الصبح|صبح|مساء|مساءً|بالليل|الليل|العصر|الظهر|am|pm)?\b"
            r"|\b(\d{1,2})\s*(صباحا|صباحاً|الصبح|صبح|مساء|مساءً|بالليل|الليل|العصر|الظهر|am|pm)\b",
            raw_text,
            re.I,
        )
        if not m_hr:
            return None, None
        hr = int(m_hr.group(1) or m_hr.group(3))
        mn = 0
        mer = (m_hr.group(2) or m_hr.group(4) or "").lower()

    if mn < 0 or mn > 59:
        return None, "invalid_time"

    if mer in ("مساء", "مساءً", "بالليل", "الليل", "العصر", "pm"):
        if 1 <= hr <= 11:
            hr += 12
    elif mer in ("صباحا", "صباحاً", "الصبح", "صبح", "am"):
        if hr == 12:
            hr = 0
    elif mer == "الظهر":
        if 1 <= hr <= 11:
            hr += 12

    if hr < 0 or hr > 23:
        return None, "invalid_time"
    return time(hr, mn), None


def _parse_schedule_datetime(raw_text: str, norm: str, *, is_recurring: bool) -> dict:
    """Parse and validate schedule datetime in Asia/Muscat.

    Returns dict with keys:
      - status: "ok" | "past_time" | "invalid_date" | "invalid_time" | "missing_time"
      - dt: timezone-aware datetime (Asia/Muscat) or None
      - time_obj: parsed time or None
      - date_obj: parsed date or None
      - assumed_default_time: bool
    """
    now_muscat = timezone.now().astimezone(_MUSCAT_TZ)
    today = now_muscat.date()

    # Relative offset: "بعد ساعة" / "بعد 30 دقيقة" / "بعد 2 ساعة"
    if "بعد ساعه" in norm or "after an hour" in norm:
        return {"status": "ok", "dt": now_muscat + timedelta(hours=1), "time_obj": None, "date_obj": None, "assumed_default_time": False}
    m_min = _RELATIVE_MINUTES_RE.search(raw_text)
    if m_min:
        mins = max(1, int(m_min.group(1)))
        return {"status": "ok", "dt": now_muscat + timedelta(minutes=mins), "time_obj": None, "date_obj": None, "assumed_default_time": False}
    m_hrs = _RELATIVE_HOURS_RE.search(raw_text)
    if m_hrs:
        hrs = max(1, int(m_hrs.group(1)))
        return {"status": "ok", "dt": now_muscat + timedelta(hours=hrs), "time_obj": None, "date_obj": None, "assumed_default_time": False}

    # Explicit time
    parsed_time, time_err = _extract_time_of_day(raw_text)
    if time_err:
        return {"status": "invalid_time", "dt": None, "time_obj": None, "date_obj": None, "assumed_default_time": False}

    # Explicit date
    target_date: date | None = None
    explicit_today = any(k in norm for k in ("اليوم", "انهارده", "النهارده", "انهاردة", "النهاردة", "today"))
    explicit_tomorrow = any(k in norm for k in ("بكره", "بكرا", "غدا", "غداً", "tomorrow"))
    explicit_after_tomorrow = "بعد بكره" in norm or "بعد بكرا" in norm or "day after tomorrow" in norm

    m_iso = _ISO_DATE_RE.search(raw_text)
    if m_iso:
        try:
            target_date = date.fromisoformat(m_iso.group(1))
        except ValueError:
            return {"status": "invalid_date", "dt": None, "time_obj": parsed_time, "date_obj": None, "assumed_default_time": False}
    elif explicit_after_tomorrow:
        target_date = today + timedelta(days=2)
    elif explicit_tomorrow:
        target_date = today + timedelta(days=1)
    elif explicit_today:
        target_date = today
    elif parsed_time is not None:
        # User specified a time without a date (e.g. "الساعة 15:30" or "كل يوم الساعة 8") -> assume today
        target_date = today

    if target_date is None and is_recurring:
        target_date = today

    if target_date is None:
        return {"status": "missing_time", "dt": None, "time_obj": None, "date_obj": None, "assumed_default_time": False}

    assumed_default_time = False
    if parsed_time is None:
        parsed_time = time(9, 0)
        assumed_default_time = True

    candidate_dt = datetime.combine(target_date, parsed_time, tzinfo=_MUSCAT_TZ)

    # Check if requested time has already passed
    if candidate_dt <= now_muscat:
        if is_recurring:
            # Recurring report whose time passed today starts tomorrow at that same time
            candidate_dt = datetime.combine(today + timedelta(days=1), parsed_time, tzinfo=_MUSCAT_TZ)
        else:
            return {
                "status": "past_time",
                "dt": candidate_dt,
                "time_obj": parsed_time,
                "date_obj": target_date,
                "assumed_default_time": assumed_default_time,
            }

    return {
        "status": "ok",
        "dt": candidate_dt,
        "time_obj": parsed_time,
        "date_obj": target_date,
        "assumed_default_time": assumed_default_time,
    }


def _detect_target_users(norm: str, current_user) -> tuple[list[int], str, bool]:
    """Return (target_user_ids, display_label, send_to_all)."""
    if any(k in norm for k in ("للجميع", "لكل المستخدمين", "الكل", "كل الناس", "everyone", "all users")):
        return [], "جميع المستخدمين النشطين", True

    UserModel = get_user_model()
    matched = []
    matched_names = []
    for u in UserModel.objects.filter(is_active=True).only("id", "username", "full_name"):
        un = normalize_text(u.username or "")
        fn = normalize_text(u.full_name or "")
        if (un and len(un) >= 3 and re.search(rf"\b{re.escape(un)}\b", norm)) or (fn and len(fn) >= 3 and fn in norm):
            matched.append(u.id)
            matched_names.append(u.full_name or u.username)
        elif fn:
            first_word = fn.split()[0]
            if len(first_word) >= 3 and re.search(rf"\b(?:لـ|ل|الى|الي|to)\s+{re.escape(first_word)}\b", norm):
                matched.append(u.id)
                matched_names.append(u.full_name or u.username)

    if matched:
        return matched, "، ".join(matched_names), False
    return [current_user.pk], current_user.full_name or current_user.username, False


def detect_action(raw_text: str, norm: str) -> str | None:
    """Detect safe whitelisted tasks with strict separation of immediate vs scheduled vs recurring."""
    wants_report = any(k in norm for k in ("تقرير", "تقارير", "ابلاغ", "إبلاغ", "report"))
    wants_remind = any(k in norm for k in ("فكرني", "ذكرني", "تذكير", "جدول", "جدوله", "نبهني", "remind", "schedule", "alert me"))
    wants_send_verb = any(k in norm for k in ("جهز", "ارسل", "ابعت", "ابعث", "اعمل", "اعملي", "حضر", "generate", "prepare", "send"))
    has_recurrence = bool(_RECURRENCE_RE.search(norm))
    has_schedule = _has_schedule_signal(raw_text, norm)
    has_immediate = bool(_IMMEDIATE_KW_RE.search(norm))
    wants_invoice = any(k in norm for k in ("فاتوره", "فواتير", "invoice"))
    wants_quick_inv = any(
        k in norm
        for k in ("طلع لي", "طلعلي", "هات", "اطبع", "اعرض", "افتح", "اخر", "آخر", "بسرعه", "print", "open", "get me", "find", "latest", "last", "quick")
    )

    # 1. Recurring report ALWAYS beats immediate send
    if wants_report and has_recurrence:
        return "SCHEDULE_RECURRING_REPORT"

    # 2. Future date/time ALWAYS beats immediate send (even when user says "جهز ... وابعته")
    if wants_report and has_schedule and not (has_immediate and not _FUTURE_DATE_KW_RE.search(norm) and not _has_explicit_time_token(raw_text, norm)):
        return "SCHEDULE_REPORT"

    # 3. Explicit remind / schedule request
    if (wants_report and wants_remind) or (wants_remind and not wants_invoice):
        return "SCHEDULE_RECURRING_REPORT" if has_recurrence else "SCHEDULE_REPORT"

    # 4. Immediate generation & delivery ONLY when no future time/recurrence is present
    if wants_report and wants_send_verb:
        return "SEND_REPORT_NOW"

    # 5. Quick invoice lookup
    if wants_invoice and wants_quick_inv and not any(k in norm for k in ("كيف", "ازاي", "إزاي", "طريقه", "خطوات", "how do", "how to", "how can")):
        return "QUICK_INVOICE"
    return None


def execute_action(action_key: str, raw_text: str, norm: str, lang: str, user) -> dict:
    if action_key == "SCHEDULE_REPORT":
        return _schedule_report(raw_text, norm, lang, user, force_recurring=False)
    if action_key == "SCHEDULE_RECURRING_REPORT":
        return _schedule_report(raw_text, norm, lang, user, force_recurring=True)
    if action_key == "SEND_REPORT_NOW":
        return _generate_and_send_report(raw_text, norm, lang, user)
    if action_key == "QUICK_INVOICE":
        return _quick_invoice_lookup(raw_text, norm, lang, user)
    return {"answer": "المهمة المطلوبة غير مدعومة.", "calculation_notes": "", "facts": {}, "context_update": {}}


def execute_resolved_report_action(target: str, payload: dict, lang: str, user) -> dict:
    """Execute a previously deferred report action after user clarification (e.g. past-time choice)."""
    cat = payload.get("report_category")
    cat_lbl = payload.get("report_label_ar") if lang == "ar" else payload.get("report_label_en")
    target_ids = payload.get("target_user_ids") or [user.pk]
    target_lbl = payload.get("target_label") or (user.full_name or user.username)
    raw_text = payload.get("original_message") or ""

    if target == "send_report_now":
        return _persist_and_send_now(cat, cat_lbl, target_ids, target_lbl, raw_text, lang, user)
    if target == "schedule_tomorrow":
        hh = int(payload.get("hour", 9))
        mm = int(payload.get("minute", 0))
        tomorrow = timezone.now().astimezone(_MUSCAT_TZ).date() + timedelta(days=1)
        run_dt = datetime.combine(tomorrow, time(hh, mm), tzinfo=_MUSCAT_TZ)
        return _persist_schedule_task(
            cat=cat,
            cat_lbl=cat_lbl,
            scope=ReportScope.ONE_TIME,
            scope_lbl="مرة واحدة" if lang == "ar" else "One-time",
            run_dt=run_dt,
            target_ids=target_ids,
            target_lbl=target_lbl,
            raw_text=raw_text,
            assumed_default_time=False,
            lang=lang,
            user=user,
        )
    return {"answer": "تعذر تنفيذ الاختيار.", "calculation_notes": "", "facts": {}, "context_update": {}}


def _unknown_report_response(lang: str) -> dict:
    if lang == "en":
        text = (
            "I couldn't match that to an existing report type, and I won't substitute an all-departments report automatically.\n\n"
            f"Supported reports in FishFactory right now:\n{_SUPPORTED_REPORTS_EN}\n\n"
            "Which one would you like instead?"
        )
    else:
        text = (
            "مش لاقي نوع تقرير بالاسم ده في النظام، وما حبيتش أبدّله بتقرير شامل لكل الأقسام تلقائياً.\n\n"
            f"التقارير المتاحة فعلياً في FishFactory دلوقتي:\n{_SUPPORTED_REPORTS_AR}\n\n"
            "تحب أعملك أي واحد منهم؟"
        )
    return {
        "answer": text,
        "calculation_notes": "رفض الاستبدال الصامت بنوع تقرير عام لعدم تطابق الموضوع مع `ReportCategory`.",
        "facts": {"status": "unsupported_report_type"},
        "context_update": {"topic": "report_type_clarification"},
    }


def _persist_schedule_task(
    *,
    cat: str,
    cat_lbl: str,
    scope: str,
    scope_lbl: str,
    run_dt: datetime,
    target_ids: list[int],
    target_lbl: str,
    raw_text: str,
    assumed_default_time: bool,
    lang: str,
    user,
) -> dict:
    # Duplicate protection: same user, category, scope, and run time within ±1 minute
    dup_exists = ScheduledReport.objects.filter(
        is_active=True,
        created_by=user,
        report_category=cat,
        report_scope=scope,
        next_run_at__gte=run_dt - timedelta(seconds=60),
        next_run_at__lte=run_dt + timedelta(seconds=60),
    ).exists()
    when_str = run_dt.astimezone(_MUSCAT_TZ).strftime("%Y-%m-%d %H:%M")
    if dup_exists:
        text = (
            f"A matching scheduled report task already exists for **{cat_lbl}** at `{when_str}` (`Asia/Muscat`). No duplicate task was created."
            if lang == "en"
            else f"المهمة دي مجدولة بالفعل لنفس التقرير (**{cat_lbl}**) في الموعد `{when_str}` بتوقيت `Asia/Muscat` — ما عملتش نسخة مكررة."
        )
        return {
            "answer": text,
            "calculation_notes": "تم منع إنشاء مهمة مجدولة مكررة في `ScheduledReport`.",
            "facts": {"status": "duplicate_skipped", "next_run_at": when_str, "report_category": cat},
            "context_update": {"topic": "scheduled_report"},
        }

    prefix = "تقرير دوري" if scope != ReportScope.ONE_TIME else "تقرير مجدول"
    title = f"{prefix}: {cat_lbl} ({scope_lbl})"
    report = create_scheduled_report(
        title=title,
        report_scope=scope,
        report_category=cat,
        next_run_at=run_dt,
        notes=f"أُنشئ عبر المساعد الذكي (تسليم: إشعار داخل التطبيق) — الطلب: {raw_text[:200]}",
        target_user_ids=target_ids or None,
        created_by=user,
    )

    # Verify persistence explicitly before confirming!
    persisted = ScheduledReport.objects.filter(pk=report.pk, is_active=True).exists()
    if not persisted:
        return {
            "answer": (
                "Failed to verify that the scheduled task was saved. Please try again from Scheduled Reports."
                if lang == "en"
                else "تعذر التحقق من حفظ المهمة المجدولة في قاعدة البيانات. برجاء المحاولة مرة أخرى من صفحة التقارير المجدولة."
            ),
            "calculation_notes": "فشل التحقق من حفظ السجل في `ScheduledReport`.",
            "facts": {"status": "persistence_failed"},
            "context_update": {},
        }

    manage_url = _app_url("/dashboard/?station=analytics#f3d-workspace-panel")
    default_note_ar = " *(تم اختيار الساعة 09:00 افتراضياً لعدم ذكر وقت محدد)*" if assumed_default_time else ""
    default_note_en = " *(defaulted to 09:00 since no specific time was given)*" if assumed_default_time else ""

    if lang == "en":
        text = (
            f"🗓️ **Task scheduled successfully** *(report has NOT been generated or sent yet)*\n\n"
            f"- Report type: **{cat_lbl}**\n"
            f"- Recurrence: **{scope_lbl}**\n"
            f"- Execution time: `{when_str}` (`Asia/Muscat`){default_note_en}\n"
            f"- Delivery: In-app notification to **{target_lbl}**\n\n"
            f"You can review or cancel it anytime in [Scheduled Reports]({manage_url})."
        )
    else:
        text = (
            f"🗓️ **تمت جدولة المهمة بنجاح** *(التقرير لم يُولَّد ولم يُرسل بعد)*\n\n"
            f"- نوع التقرير: **{cat_lbl}**\n"
            f"- التكرار: **{scope_lbl}**\n"
            f"- موعد التنفيذ: `{when_str}` بتوقيت `Asia/Muscat`{default_note_ar}\n"
            f"- طريقة التسليم: إشعار داخل التطبيق إلى **{target_lbl}**\n\n"
            f"تقدر تتابع المهمة أو تلغيها من [مركز التقارير المجدولة]({manage_url})."
        )
    return {
        "answer": text,
        "calculation_notes": f"تم إنشاء والتحقق من `ScheduledReport` (#{report.pk}) بتوقيت `Asia/Muscat` دون تنفيذ فوري.",
        "facts": {
            "status": "scheduled",
            "scheduled_report_id": report.pk,
            "report_category": cat,
            "report_scope": scope,
            "next_run_at": when_str,
            "timezone": "Asia/Muscat",
            "delivery": "in_app_notification",
        },
        "context_update": {"topic": "scheduled_report"},
    }


def _schedule_report(raw_text: str, norm: str, lang: str, user, *, force_recurring: bool) -> dict:
    cat, cat_ar, cat_en = _detect_report_category(norm)
    if not cat:
        return _unknown_report_response(lang)
    cat_lbl = cat_en if lang == "en" else cat_ar

    scope, scope_ar, scope_en = _detect_report_scope(norm)
    if force_recurring and scope == ReportScope.ONE_TIME:
        scope, scope_ar, scope_en = ReportScope.DAILY, "يومي", "Daily"
    scope_lbl = scope_en if lang == "en" else scope_ar
    is_recurring = scope != ReportScope.ONE_TIME

    target_ids, target_lbl, _all = _detect_target_users(norm, user)
    parsed = _parse_schedule_datetime(raw_text, norm, is_recurring=is_recurring)

    if parsed["status"] in ("invalid_date", "invalid_time"):
        text = (
            "The date or time you entered isn't valid. Please share a valid time (e.g. `15:30`) or date (`YYYY-MM-DD`)."
            if lang == "en"
            else "التاريخ أو الوقت اللي كتبته غير صالح. اكتب وقت واضح (مثلاً `15:30`) أو تاريخ بصيغة `YYYY-MM-DD`."
        )
        return {
            "answer": text,
            "calculation_notes": f"رفض جدولة لتاريخ/وقت غير صالح ({parsed['status']}).",
            "facts": {"status": parsed["status"]},
            "context_update": {},
        }

    if parsed["status"] == "past_time":
        now_str = timezone.now().astimezone(_MUSCAT_TZ).strftime("%H:%M")
        req_t = parsed["time_obj"]
        req_str = f"{req_t.hour:02d}:{req_t.minute:02d}"
        pending_payload = {
            "report_category": cat,
            "report_label_ar": cat_ar,
            "report_label_en": cat_en,
            "target_user_ids": target_ids,
            "target_label": target_lbl,
            "original_message": raw_text,
            "hour": req_t.hour,
            "minute": req_t.minute,
        }
        q_ar = (
            f"الوقت المطلوب (`{req_str}`) فات خلاص النهاردة (الساعة دلوقتي `{now_str}` بتوقيت `Asia/Muscat`). "
            f"تحب أجهز تقرير **{cat_ar}** وأبعتهولك دلوقتي حالاً، ولا أجدوله **بكرة الساعة `{req_str}`**؟"
        )
        q_en = (
            f"The requested time (`{req_str}`) has already passed today (it's `{now_str}` in `Asia/Muscat`). "
            f"Would you like me to generate and send **{cat_en}** right now, or schedule it for **tomorrow at `{req_str}`**?"
        )
        return {
            "answer": q_en if lang == "en" else q_ar,
            "calculation_notes": "الوقت المطلوب قد مضى؛ لم تُنشأ مهمة ولم يُرسل التقرير تلقائياً.",
            "facts": {"status": "past_time", "requested_time": req_str, "current_time": now_str},
            "context_update": {
                "topic": "past_time_clarification",
                "pending_clarification": {
                    "topic": "past_time_report",
                    "original_message": raw_text,
                    "expected_response_type": "option_selection",
                    "attempts": 0,
                    "max_attempts": 2,
                    "question": q_en if lang == "en" else q_ar,
                    "options": [
                        {
                            "id": "send_report_now",
                            "keywords": ("دلوقتي", "الآن", "الان", "فورا", "حالاً", "حالا", "ابعته", "نعم", "now", "immediately"),
                            "action_type": "report_action",
                            "target": "send_report_now",
                            "payload": pending_payload,
                            "label_ar": "توليد وإرسال الآن",
                            "label_en": "Generate and send now",
                        },
                        {
                            "id": "schedule_tomorrow",
                            "keywords": ("بكره", "بكرا", "غدا", "غداً", "جدوله", "تاني", "موعد", "tomorrow", "later", "schedule"),
                            "action_type": "report_action",
                            "target": "schedule_tomorrow",
                            "payload": pending_payload,
                            "label_ar": f"جدولة بكرة الساعة {req_str}",
                            "label_en": f"Schedule tomorrow at {req_str}",
                        },
                    ],
                },
            },
        }

    if parsed["status"] == "missing_time":
        text = (
            f"When should I schedule the **{cat_lbl}** report? (For example: `today 15:30`, `tomorrow 09:00`, or `daily 08:00`.)"
            if lang == "en"
            else f"تحب أجدول تقرير **{cat_lbl}** إمتى بالضبط؟ (مثلاً: `النهاردة الساعة 15:30` أو `بكرة الساعة 9` أو `كل يوم الساعة 8 الصبح`.)"
        )
        return {
            "answer": text,
            "calculation_notes": "نقص موعد التنفيذ قبل إنشاء المهمة المجدولة.",
            "facts": {"status": "missing_time"},
            "context_update": {"topic": "missing_schedule_time"},
        }

    return _persist_schedule_task(
        cat=cat,
        cat_lbl=cat_lbl,
        scope=scope,
        scope_lbl=scope_lbl,
        run_dt=parsed["dt"],
        target_ids=target_ids,
        target_lbl=target_lbl,
        raw_text=raw_text,
        assumed_default_time=parsed["assumed_default_time"],
        lang=lang,
        user=user,
    )


def _persist_and_send_now(
    cat: str,
    cat_lbl: str,
    target_ids: list[int],
    target_lbl: str,
    raw_text: str,
    lang: str,
    user,
) -> dict:
    title = f"{cat_lbl} ({timezone.now().astimezone(_MUSCAT_TZ).date()})"
    report = create_scheduled_report(
        title=title,
        report_scope=ReportScope.ONE_TIME,
        report_category=cat,
        next_run_at=timezone.now(),
        notes=f"تقرير فوري أُنشئ وأُرسل عبر المساعد الذكي: {raw_text[:200]}",
        target_user_ids=target_ids or None,
        created_by=user,
    )
    notif = trigger_scheduled_report_now(report)
    view_url = _app_url(reverse("core:report_notification_detail", args=[notif.pk]))
    xlsx_url = _app_url(reverse("core:export_report_notification", args=[notif.pk, "xlsx"]))
    pdf_url = _app_url(reverse("core:export_report_notification", args=[notif.pk, "pdf"]))

    if lang == "en":
        text = (
            f"✅ **Report generated and delivered immediately**\n\n"
            f"- Report type: **{cat_lbl}**\n"
            f"- Delivered to: **{target_lbl}** (in-app notification bell)\n\n"
            f"[👁️ View Report]({view_url})  |  [📥 Export Excel]({xlsx_url})  |  [📄 Export PDF]({pdf_url})"
        )
    else:
        text = (
            f"✅ **تم توليد التقرير وتسليمه فوراً**\n\n"
            f"- نوع التقرير: **{cat_lbl}**\n"
            f"- التسليم: إشعار داخل التطبيق إلى **{target_lbl}** (ظهر الآن في جرس الإشعارات)\n\n"
            f"[👁️ عرض التقرير]({view_url})  |  [📥 تحميل Excel]({xlsx_url})  |  [📄 تحميل PDF]({pdf_url})"
        )
    return {
        "answer": text,
        "calculation_notes": f"توليد وتسليم فوري: `ScheduledReport` (#{report.pk}) → `ReportNotification` (#{notif.pk}).",
        "facts": {
            "status": "generated_and_delivered",
            "notification_id": notif.pk,
            "report_category": cat,
            "recipients": target_lbl,
        },
        "context_update": {"topic": "sent_report"},
    }


def _generate_and_send_report(raw_text: str, norm: str, lang: str, user) -> dict:
    # Prefer the new AI Dynamic Report Engine for immediate custom report requests
    # (keeps legacy core.ScheduledReport strictly separate for scheduled/recurring reports).
    from assistant.services.dynamic_reports import (
        generate_dynamic_report,
        plan_dynamic_report,
        render_dynamic_report_preview_md,
    )
    from assistant.services.nlu import extract_entities

    entities = extract_entities(raw_text, norm)
    dyn_spec = plan_dynamic_report(raw_text, norm, entities=entities, lang=lang)
    if dyn_spec:
        dyn_rep = generate_dynamic_report(dyn_spec, raw_text, user)
        view_url = _app_url(reverse("assistant:dynamic_report_detail", args=[dyn_rep.pk]))
        xlsx_url = _app_url(reverse("assistant:dynamic_report_export", args=[dyn_rep.pk, "xlsx"]))
        pdf_url = _app_url(reverse("assistant:dynamic_report_export", args=[dyn_rep.pk, "pdf"]))
        preview_md = render_dynamic_report_preview_md(dyn_rep)
        links = (
            f"\n\n[👁️ View Full Report]({view_url})  |  [📥 Export Excel]({xlsx_url})  |  [📄 Export PDF]({pdf_url})"
            if lang == "en"
            else f"\n\n[👁️ عرض التقرير الكامل]({view_url})  |  [📥 تحميل Excel]({xlsx_url})  |  [📄 تحميل PDF]({pdf_url})"
        )
        return {
            "answer": preview_md + links,
            "calculation_notes": f"تقرير ديناميكي مستقل `assistant.DynamicReport` (#{dyn_rep.pk}) عبر `{dyn_spec['builder']}` دون المساس بالتقارير المجدولة القديمة.",
            "facts": {"status": "dynamic_report_generated", "dynamic_report_id": dyn_rep.pk, "builder": dyn_spec["builder"]},
            "context_update": {"topic": "dynamic_report", "last_dynamic_report_id": dyn_rep.pk},
        }

    cat, cat_ar, cat_en = _detect_report_category(norm)
    if not cat:
        return _unknown_report_response(lang)
    cat_lbl = cat_en if lang == "en" else cat_ar
    target_ids, target_lbl, _all = _detect_target_users(norm, user)
    return _persist_and_send_now(cat, cat_lbl, target_ids, target_lbl, raw_text, lang, user)


def _quick_invoice_lookup(raw_text: str, norm: str, lang: str, user) -> dict:
    from receiving.models import ReceivingInvoice
    from sales.models import ManualCompanyInvoice, SalesInvoice

    codes = re.findall(r"\b([A-Za-z]{2,8}[-/]\d[\w/-]*)\b", raw_text)
    query_token = codes[0] if codes else ""

    sales_qs = SalesInvoice.objects.select_related("customer", "currency").order_by("-invoice_date", "-id")
    manual_qs = ManualCompanyInvoice.objects.select_related("customer", "currency").order_by("-invoice_date", "-id")
    rcv_qs = ReceivingInvoice.objects.select_related("supplier").order_by("-invoice_date", "-id")

    if query_token:
        sales_qs = sales_qs.filter(Q(invoice_number__icontains=query_token) | Q(customer__name__icontains=query_token))
        manual_qs = manual_qs.filter(Q(invoice_number__icontains=query_token) | Q(customer__name__icontains=query_token))
        rcv_qs = rcv_qs.filter(Q(invoice_number__icontains=query_token) | Q(supplier__name__icontains=query_token))

    lines = []
    for inv in sales_qs[:3]:
        det = _app_url(reverse("sales:invoice_detail", args=[inv.pk]))
        prt = _app_url(reverse("sales:invoice_print", args=[inv.pk]))
        lines.append(
            f"- **فاتورة بيع** `{sanitize_db_text(inv.invoice_number)}` — {sanitize_db_text(inv.customer.name)} ({inv.total_amount:,.3f} {inv.currency.code}) — "
            f"[فتح]({det}) | [🖨️ طباعة QR]({prt})"
        )
    for mi in manual_qs[:2]:
        det = _app_url(reverse("parties:manual_invoice_detail", args=[mi.pk]))
        prt = _app_url(reverse("parties:manual_invoice_print", args=[mi.pk]))
        lines.append(
            f"- **فاتورة هارس/تجميد** `{sanitize_db_text(mi.invoice_number)}` — {sanitize_db_text(mi.customer.name)} ({mi.total_amount:,.3f} {mi.currency.code}) — "
            f"[فتح]({det}) | [🖨️ طباعة QR]({prt})"
        )
    for ri in rcv_qs[:2]:
        prt = _app_url(reverse("receiving:invoice_print", args=[ri.pk]))
        lines.append(
            f"- **فاتورة استلام** `{sanitize_db_text(ri.invoice_number)}` — {sanitize_db_text(ri.supplier.name)} ({ri.total_amount:,.3f}) — "
            f"[🖨️ طباعة QR]({prt})"
        )

    create_url = _app_url(reverse("sales:invoice_create"))
    if lines:
        hdr = (
            f"⚡ **أسرع وصول للفواتير المطابقة:**\n\n" + "\n".join(lines) +
            f"\n\nأو يمكنك [➕ إنشاء فاتورة بيع جديدة]({create_url})."
        )
    else:
        hdr = (
            f"لم أجد فاتورة مطابقة لـ `{sanitize_db_text(query_token)}`.\n\n"
            f"يمكنك [➕ إنشاء فاتورة بيع جديدة]({create_url}) أو فتح [شركات الهارس]({_app_url('/parties/waste-companies/')}) أو [شركات التجميد]({_app_url('/parties/freezing-companies/')})."
        )

    return {
        "answer": hdr,
        "calculation_notes": "بحث مباشر للقراءة فقط في `SalesInvoice` و`ManualCompanyInvoice` و`ReceivingInvoice` مع روابط الطباعة الفورية.",
        "facts": {"matches": len(lines)},
        "context_update": {"topic": "quick_invoice"},
    }
