"""Confidence-based ambiguity detection and multi-turn clarification state resolver.

Never silently substitutes one business entity for another.
When a request has multiple realistic meanings, stores a structured `pending_clarification`
inside `ChatConversation.context_json`, asks one natural clarification question, and
resolves the user's reply on the next turn by inspecting real system capabilities & data.
"""

from __future__ import annotations

import re
from decimal import Decimal

from django.db.models import Sum
from django.urls import reverse

_OPT_1_RE = re.compile(r"\b(1|اول|الأول|الاول|الاولي|الأولى|الخيار الاول|first|one|option 1)\b", re.I)
_OPT_2_RE = re.compile(r"\b(2|تاني|ثاني|الثاني|الثانيه|الثانية|الخيار الثاني|second|two|option 2)\b", re.I)
_OPT_3_RE = re.compile(r"\b(3|تالت|ثالث|الثالث|الخيار الثالث|third|three|option 3)\b", re.I)
_OPT_4_RE = re.compile(r"\b(4|رابع|الرابع|الخيار الرابع|fourth|four|option 4)\b", re.I)

_STOPWORDS = {
    "في", "من", "عن", "علي", "على", "الى", "إلى", "او", "أو", "ام", "أم",
    "هل", "ما", "هو", "هي", "هم", "ان", "أن", "التي", "الذي", "هذا", "هذه",
    "اقصد", "أقصد", "يعني", "ايوه", "أيوه", "نعم", "اه", "آه", "لا", "مش",
    "عرض", "اريد", "عاوز", "عايز", "قبل", "بعد", "the", "of", "for", "to",
    "and", "or", "a", "an", "is", "are", "i", "mean", "yes", "show", "get",
}


def _stem_token(tok: str) -> str:
    """Light Arabic/English stemmer to match singular/plural & prefixed forms."""
    t = tok.strip().lower()
    if len(t) <= 2:
        return t
    # Arabic definite article & attached prepositions
    for pref in ("وال", "بال", "كال", "فال", "لل", "ال"):
        if t.startswith(pref) and len(t) - len(pref) >= 2:
            t = t[len(pref):]
            break
    # Common Arabic & English plural/feminine suffixes
    if t.endswith("ات") and len(t) >= 5:
        t = t[:-2]
    elif t.endswith("ين") and len(t) >= 5:
        t = t[:-2]
    elif t.endswith("ون") and len(t) >= 5:
        t = t[:-2]
    elif t.endswith("ه") and len(t) >= 4:
        t = t[:-1]
    elif t.endswith("ي") and len(t) >= 4:
        t = t[:-1]
    elif t.isascii() and t.endswith("ies") and len(t) >= 5:
        t = t[:-3] + "y"
    elif t.isascii() and t.endswith("s") and len(t) >= 4:
        t = t[:-1]
    return t


def _semantic_tokens(text: str) -> set[str]:
    from assistant.services.nlu import normalize_text
    norm = normalize_text(text or "").replace("/", " ").replace("-", " ")
    out: set[str] = set()
    for raw_tok in norm.split():
        if raw_tok in _STOPWORDS or len(raw_tok) < 2:
            continue
        out.add(raw_tok)
        st = _stem_token(raw_tok)
        if st and len(st) >= 2 and st not in _STOPWORDS:
            out.add(st)
    return out


def detect_ambiguity(nlu: dict) -> dict | None:
    """Return a structured `pending_clarification` dict if the request is genuinely ambiguous."""
    norm = nlu["norm"]
    lang = nlu["lang"]
    op = nlu["operation"]
    entity_scores = nlu.get("entity_scores") or []
    primary = nlu.get("primary_entity")

    # 1. Reservation / Proforma invoices ("فواتير الحجز" / "حجز" / "proforma" / "reservation")
    # Only ask clarification if the user did NOT already specify stock reservations vs proforma!
    has_reservation_kw = any(k in norm for k in ("فواتير الحجز", "فاتوره حجز", "حجز", "حجوزات", "مبدئيه", "proforma", "reservation", "reserve"))
    already_stock_res = any(k in norm for k in ("كميات", "كميه", "بالتات", "بالته", "لوط", "مخزون", "سمك", "عملاء", "عميل", "قبل الصرف", "pallets", "stock reservation", "reserved lots"))
    already_proforma = any(k in norm for k in ("مبدئيه", "مبدئي", "proforma"))
    if has_reservation_kw and not (already_stock_res and not already_proforma) and not (already_proforma and not already_stock_res):
        q_ar = (
            "هل تقصد **حجوزات كميات/بالتات السمك للعملاء** قبل الصرف، أم **الفواتير المبدئية (Proforma Invoice)**؟"
        )
        q_en = (
            "Do you mean **customer fish stock reservations** before dispatch, or **Proforma Invoices**?"
        )
        return {
            "topic": "reservation_vs_proforma",
            "original_message": nlu["raw"],
            "expected_response_type": "option_selection",
            "attempts": 0,
            "max_attempts": 2,
            "question": q_en if lang == "en" else q_ar,
            "options": [
                {
                    "id": "stock_reservation",
                    "keywords": ("حجز", "حجوزات", "كميه", "كميات", "بالته", "بالتات", "لوط", "سمك", "مخزون", "عميل", "عملاء", "قبل الصرف", "stock", "reservation", "pallet", "dispatch"),
                    "action_type": "feature_check",
                    "target": "stock_reservation",
                    "label_ar": "حجوزات كميات/بالتات السمك للعملاء",
                    "label_en": "Customer fish stock reservations",
                },
                {
                    "id": "proforma_invoice",
                    "keywords": ("مبدئيه", "مبدئي", "مبدئيا", "proforma", "draft", "مسوده", "مسودات"),
                    "action_type": "feature_check",
                    "target": "proforma_invoice",
                    "label_ar": "الفواتير المبدئية (Proforma Invoice)",
                    "label_en": "Proforma Invoices",
                },
            ],
        }

    # 2. Bare "invoice / invoices / فواتير" with no clear subtype AND no specific customer/supplier
    if (
        primary == "sales_invoice"
        and not nlu["entities"].get("customer_id")
        and not nlu["entities"].get("supplier_id")
        and not any(k in norm for k in ("بيع", "البيع", "تصدير", "محلي", "sales", "export", "local", "مبيعات", "revenue"))
        and not any(k in norm for k in ("غير مدفوع", "اجل", "متبقي", "unpaid", "credit"))
    ):
        if len(entity_scores) == 1 and op in ("GENERAL", "LIST", "COUNT", "SUM"):
            q_ar = (
                "تقصد أي نوع من الفواتير تحديداً؟\n"
                "1. **فواتير البيع والتصدير**\n"
                "2. **الفواتير الآجلة غير المسددة**\n"
                "3. **فواتير شركات الهارس والتجميد**\n"
                "4. **فواتير الاستلام من الموردين**"
            )
            q_en = (
                "Which type of invoices do you mean?\n"
                "1. **Sales & export invoices**\n"
                "2. **Unpaid credit invoices**\n"
                "3. **Waste buyer & freezing company invoices**\n"
                "4. **Supplier receiving invoices**"
            )
            return {
                "topic": "invoice_type_disambiguation",
                "original_message": nlu["raw"],
                "expected_response_type": "option_selection",
                "attempts": 0,
                "max_attempts": 2,
                "question": q_en if lang == "en" else q_ar,
                "options": [
                    {"id": "sales", "keywords": ("بيع", "تصدير", "sales", "export"), "action_type": "query", "target": "sales_summary", "label_ar": "فواتير البيع", "label_en": "Sales invoices"},
                    {"id": "unpaid", "keywords": ("اجل", "غير مدفوع", "متبقي", "unpaid", "credit"), "action_type": "query", "target": "unpaid_invoices", "label_ar": "الفواتير الآجلة", "label_en": "Unpaid credit invoices"},
                    {"id": "special", "keywords": ("هارس", "تجميد", "waste", "freezing"), "action_type": "query", "target": "special_companies_summary", "label_ar": "شركات الهارس والتجميد", "label_en": "Waste/Freezing companies"},
                    {"id": "receiving", "keywords": ("استلام", "مورد", "receiving", "supplier"), "action_type": "query", "target": "receiving_summary", "label_ar": "فواتير الاستلام", "label_en": "Receiving invoices"},
                ],
            }

    # 3. Bare "employees / workers / العمال / الموظفين" without specifying count vs attendance vs payroll
    if primary == "employee" and len(entity_scores) == 1 and op == "GENERAL" and len(norm.split()) <= 3:
        q_ar = (
            "تقصد إيه بخصوص **الموظفين والعمال**؟\n"
            "1. **عدد الموظفين** وتوزيعهم على الأقسام\n"
            "2. **حضور وغياب اليوم**\n"
            "3. **الرواتب والسلف والكومشن**"
        )
        q_en = (
            "What would you like to know about **employees**?\n"
            "1. **Employee count** & department breakdown\n"
            "2. **Today's attendance & absences**\n"
            "3. **Payroll, advances & commissions**"
        )
        return {
            "topic": "employee_aspect_disambiguation",
            "original_message": nlu["raw"],
            "expected_response_type": "option_selection",
            "attempts": 0,
            "max_attempts": 2,
            "question": q_en if lang == "en" else q_ar,
            "options": [
                {"id": "count", "keywords": ("عدد", "توزيع", "اقسام", "count", "department"), "action_type": "query", "target": "employees_detail", "label_ar": "عدد الموظفين", "label_en": "Employee count"},
                {"id": "att", "keywords": ("حضور", "غياب", "دوام", "attendance", "absent"), "action_type": "query", "target": "attendance_detail", "label_ar": "حضور وغياب اليوم", "label_en": "Today's attendance"},
                {"id": "pay", "keywords": ("رواتب", "راتب", "سلف", "كومشن", "payroll", "salary"), "action_type": "query", "target": "payroll_detail", "label_ar": "الرواتب والسلف", "label_en": "Payroll & advances"},
            ],
        }

    # 4. PRICE_INQUIRY missing PRICE_TYPE (e.g. "أسعار السمك", "أسعار الماكريل", "fish prices")
    entity_set = {e for e, _s in entity_scores}
    has_price_type = bool(entity_set & {"selling_price", "purchase_price", "historical_price"})
    has_stock_ctx = bool(entity_set & {"storage_location", "inventory", "frozen_stock", "available_sale"})
    if "price_inquiry" in entity_set and not has_price_type and not has_stock_ctx:
        sp_id = nlu["entities"].get("species_id")
        sp_name = nlu["entities"].get("species_name")
        q_ar = (
            f"تقصد **أسعار بيع** {sp_name or 'السمك'} للعملاء، ولا **أسعار الشراء** من الموردين، ولا **أسعار البيع المسجلة في السجل السابق**؟"
        )
        q_en = (
            f"Do you mean **selling prices** for customers, **purchase prices** from suppliers, or **historical selling prices**?"
        )
        return {
            "topic": "price_type_disambiguation",
            "original_message": nlu["raw"],
            "expected_response_type": "option_selection",
            "attempts": 0,
            "max_attempts": 2,
            "question": q_en if lang == "en" else q_ar,
            "options": [
                {
                    "id": "selling",
                    "keywords": ("بيع", "البيع", "للعميل", "للعملاء", "selling", "sale", "customer"),
                    "action_type": "price_action",
                    "target": "selling",
                    "payload": {"price_type": "selling", "species_id": sp_id, "species_name": sp_name},
                    "label_ar": "أسعار البيع للعملاء",
                    "label_en": "Selling prices",
                },
                {
                    "id": "purchase",
                    "keywords": ("شراء", "الشراء", "مورد", "موردين", "purchase", "buy", "supplier"),
                    "action_type": "price_action",
                    "target": "purchase",
                    "payload": {"price_type": "purchase", "species_id": sp_id, "species_name": sp_name},
                    "label_ar": "أسعار الشراء من الموردين",
                    "label_en": "Purchase prices",
                },
                {
                    "id": "historical",
                    "keywords": ("سابق", "السابق", "تاريخ", "تاريخي", "فواتير", "سجل", "historical", "past", "history"),
                    "action_type": "price_action",
                    "target": "historical",
                    "payload": {"price_type": "historical", "species_id": sp_id, "species_name": sp_name},
                    "label_ar": "أسعار البيع التاريخية",
                    "label_en": "Historical selling prices",
                },
            ],
        }

    return None


def resolve_pending_clarification(nlu: dict, pending: dict) -> dict | None:
    """Semantically match the user's reply against `pending_clarification` options."""
    if not pending or not pending.get("options"):
        return None
    norm = nlu["norm"]
    options = pending["options"]

    # 1. Explicit ordinal match ("1", "الأول", "second", etc.)
    for idx, rx in enumerate((_OPT_1_RE, _OPT_2_RE, _OPT_3_RE, _OPT_4_RE)):
        if idx < len(options) and rx.search(norm):
            return options[idx]

    # 2. Semantic token + stem overlap against labels AND keywords
    user_tokens = _semantic_tokens(nlu["raw"])
    if not user_tokens:
        return None

    best_opt = None
    best_score = 0
    second_score = 0
    for opt in options:
        opt_text = " ".join([
            opt.get("label_ar", ""),
            opt.get("label_en", ""),
            " ".join(opt.get("keywords", ())),
        ])
        opt_tokens = _semantic_tokens(opt_text)
        overlap = user_tokens & opt_tokens
        score = len(overlap) * 4

        # Boost exact phrase matches from option keywords
        for kw in opt.get("keywords", ()):
            kw_clean = kw.replace("/", " ").strip().lower()
            if kw_clean and kw_clean in norm:
                score += 3 + len(kw_clean.split()) * 2

        if score > best_score:
            second_score = best_score
            best_score = score
            best_opt = opt
        elif score > second_score:
            second_score = score

    # Only accept when clearly matched (never guess on a weak tie)
    if best_opt and best_score >= 4 and best_score > second_score:
        return best_opt
    return None


def execute_feature_check(target: str, lang: str) -> dict:
    """Inspect real FishFactory implementation & live data for clarified features."""
    from sales.models import InvoiceStatus, SalesInvoice, SalesInvoiceItem

    if target == "stock_reservation":
        approved_qs = SalesInvoice.objects.filter(status=InvoiceStatus.APPROVED)
        reserved_items = 0
        reserved_kg = Decimal("0.000")
        for it in SalesInvoiceItem.objects.filter(sales_invoice__status=InvoiceStatus.APPROVED).annotate(disp=Sum("stock_movements__quantity")):
            rem = (it.quantity or Decimal("0.000")) - (it.disp or Decimal("0.000"))
            if rem > 0:
                reserved_items += 1
                reserved_kg += rem
        inv_url = reverse("sales:invoice_list")
        if lang == "en":
            text = (
                "Understood — you mean **customer fish stock reservations**.\n\n"
                "I checked the actual system: FishFactory handles reservations through **APPROVED sales invoices that have not yet been dispatched** "
                "(and the quick reserve button in the 3D Cold Storage view).\n\n"
                f"- Approved invoices count: **{approved_qs.count()}**\n"
                f"- Pending undispatched items: **{reserved_items}** (**{reserved_kg:,.3f} kg**)\n\n"
                f"You can review them here: [Sales Invoices]({inv_url})"
            )
        else:
            text = (
                "فهمت. تقصد **حجوزات كميات/بالتات السمك للعملاء**. تحققت من النظام الفعلي:\n\n"
                "نعم، يدعم FishFactory الحجز من خلال **فواتير البيع المعتمدة التي لم تُصرف بعد من المخزون** "
                "(بالإضافة إلى إجراء حجز البالتة في لوحة المصنع 3D).\n\n"
                f"- عدد الفواتير المعتمدة: **{approved_qs.count()}**\n"
                f"- عدد البنود المحجوزة قيد الانتظار للصرف: **{reserved_items}** بإجمالي **{reserved_kg:,.3f} كجم**\n\n"
                f"يمكنك متابعتها من هنا: [فواتير البيع والحجوزات]({inv_url})"
            )
        return {
            "answer": text,
            "calculation_notes": "تحقق فعلي من بنود `SalesInvoiceItem` في الفواتير المعتمدة (`APPROVED`) التي لم تُصرف بالكامل بعد.",
            "facts": {"reserved_items": reserved_items, "reserved_kg": str(reserved_kg)},
            "context_update": {"topic": "stock_reservation"},
        }

    if target == "proforma_invoice":
        draft_cnt = SalesInvoice.objects.filter(status=InvoiceStatus.DRAFT).count()
        inv_url = reverse("sales:invoice_list")
        if lang == "en":
            text = (
                "Understood — you mean **Proforma Invoices**.\n\n"
                "I checked the system implementation: there is **no standalone Proforma Invoice module/type** currently implemented. "
                "Instead, managers use **Draft Sales Invoices (`DRAFT`)** before approval.\n\n"
                f"- Current draft invoices: **{draft_cnt}** — [Open Sales Invoices]({inv_url})\n\n"
                "If you need a dedicated Proforma Invoice document type, please contact the **FishFactory developer**."
            )
        else:
            text = (
                "فهمت. تقصد **الفواتير المبدئية (Proforma Invoice)**. تحققت من الكود الفعلي للنظام:\n\n"
                "لا يوجد حالياً نوع مستقل باسم **Proforma Invoice**، بل تُستخدم **مسودات فواتير البيع (`DRAFT`)** قبل الاعتماد كبديل تشغيلي.\n\n"
                f"- عدد المسودات الحالية: **{draft_cnt}** — [فتح فواتير البيع]({inv_url})\n\n"
                "وإذا كنت تحتاج مستند Proforma Invoice مستقلاً برقم وترقيم منفصل، يرجى **التواصل مع مطوّر FishFactory**."
            )
        return {
            "answer": text,
            "calculation_notes": "فحص فعلي لحالات `SalesInvoice` (`DRAFT`) في النظام.",
            "facts": {"draft_invoices": draft_cnt},
            "context_update": {"topic": "proforma_invoice"},
        }

    return {
        "answer": "لم أتمكن من التحقق من هذا الخيار.",
        "calculation_notes": "",
        "facts": {},
        "context_update": {},
    }
