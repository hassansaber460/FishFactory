"""Natural conversational helpers: small talk, Egyptian Arabic persona, corrections, and context follow-ups."""

from __future__ import annotations

import re

_THANKS_RE = re.compile(r"\b(شكرا|شكراً|متشكر|تسلم|الف شكر|الله يخليك|thanks|thank you|thx)\b", re.I)
_ACK_RE = re.compile(r"^(تمام|ماشي|كويس|ممتاز|حلو|اوك|ok|okay|great|got it|nice|good)\s*[!.]*$", re.I)
_HOW_ARE_YOU_RE = re.compile(r"\b(ازيك|إزيك|عامل ايه|اخبارك|كيف حالك|how are you|how is it going)\b", re.I)
_WHO_ARE_YOU_RE = re.compile(r"\b(مين انت|انت مين|بتعمل ايه|تقدر تساعدني في ايه|who are you|what can you do)\b", re.I)
_CORRECTION_RE = re.compile(
    r"^(لا[،,\s]+|مش ده اللي اقصده|مش قصدي كده|مش ده|لا قصدي|انا قصدي|انا عاوز اعرف|اقصد|no[,\s]+i meant|not what i meant|i meant)\b",
    re.I,
)
_GROUP_BY_SPECIES_RE = re.compile(
    r"\b(قسمه حسب النوع|حسب النوع|بالنوع|على حسب النوع|لكل نوع|by species|group by species|per species)\b",
    re.I,
)
_GROUP_BY_DEPT_RE = re.compile(
    r"\b(قسمه حسب القسم|حسب القسم|بالقسم|على الاقسام|علي الاقسام|لكل قسم|by department|per department)\b",
    re.I,
)
_CONTINUE_RE = re.compile(r"^(كمل|وبعدين|طيب وبعدين|تفاصيل اكتر|more details|continue|go on)\b", re.I)
_RESERVED_PALS_RE = re.compile(
    r"\b(البالتات المحجوزه|بالتات محجوزه|المخزون المحجوز|الكميات المحجوزه|محجوز|محجوزه|reserved pallets|reserved lots|reserved stock)\b",
    re.I,
)
_FOLLOWUP_REPORT_RE = re.compile(
    r"^(?:اعمل|اعملي|جهز|طلع|سوي|حضر|make|generate|create|prepare)\s+(?:لي\s+|ليه\s+)?(?:تقرير|التقرير|report)(?:\s+(?:عنها|عنه|عنهم|منه|منها|ده|دي|له|لها|about it|for it|excel|xlsx|pdf|اكسل|إكسل))*[!.\s]*$",
    re.I,
)
_GROUP_BY_CUSTOMER_RE = re.compile(
    r"\b(قسمها حسب العميل|قسمه حسب العميل|حسب العميل|بالعميل|لكل عميل|by customer|per customer|group by customer)\b",
    re.I,
)
_FOLLOWUP_EXPORT_RE = re.compile(
    r"\b(صدره|صدرها|تصدير|نزله|نزلهولي|خليه|حوله|حولها|export|download)\b.*\b(excel|xlsx|pdf|اكسل|إكسل)\b|\b(excel|xlsx|pdf|اكسل|إكسل)\b$",
    re.I,
)
_GROUP_BY_ROOM_RE = re.compile(
    r"\b(قسمه حسب الغرفه|حسب الغرفه|بالغرفه|لكل غرفه|حسب التلاجه|لكل تلاجه|by room|per room|by freezer)\b",
    re.I,
)


def handle_casual_conversation(norm: str, lang: str) -> str | None:
    if _HOW_ARE_YOU_RE.search(norm):
        return (
            "الحمد لله تمام يا فندم! جاهز أساعدك في أي حاجة تخص المصنع — تحب نبدأ بإيه؟"
            if lang == "ar"
            else "I'm doing great, thanks! Ready to help with anything in FishFactory — what would you like to check?"
        )
    if _THANKS_RE.search(norm) and len(norm.split()) <= 5:
        return (
            "العفو، تحت أمرك في أي وقت! لو احتجت أي رقم تاني أو مساعدة في النظام، قولي بس."
            if lang == "ar"
            else "You're welcome! Let me know whenever you need another number or help in the system."
        )
    if _ACK_RE.search(norm):
        return (
            "تمام 👍 لو حبيت تكمل أو تسأل عن أي حاجة تانية أنا معاك."
            if lang == "ar"
            else "Sounds good! Let me know if you want to explore anything else."
        )
    if _WHO_ARE_YOU_RE.search(norm):
        return (
            "أنا زميلك المساعد في نظام **FishFactory** — أقدر أجيب لك الأرقام الفعلية من قاعدة البيانات (المخزون، العمال والحضور، الاستلام، المبيعات، التكاليف)، "
            "أوجهك للصفحة الصح لو عاوز تسجل حاجة، وأجهز لك تقارير أو فواتير للطباعة. تحب نجرب حاجة دلوقتي؟"
            if lang == "ar"
            else "I'm your **FishFactory** assistant. I can check live data (stock, HR/attendance, receiving, sales, costs), guide you to the right page, and prepare reports or quick invoice print links."
        )
    return None


def resolve_answer_entity_reference(nlu: dict, prev_context: dict) -> dict | None:
    """Resolve follow-up references (name, alias, ordinal, count, or pronoun) against `last_answer_entities`."""
    answer_entities = prev_context.get("last_answer_entities") or []
    if not answer_entities:
        return None
    norm = nlu["norm"]
    tokens = set(norm.split())
    entities = nlu["entities"]

    # 1. Explicit ordinal match ("الأول" / "التاني" / "first" / "second")
    ord_idx = None
    if any(k in norm for k in ("الاول", "الأول", "اول واحد", "first")):
        ord_idx = 0
    elif any(k in norm for k in ("التاني", "الثاني", "تاني واحد", "second")):
        ord_idx = 1
    elif any(k in norm for k in ("التالت", "الثالث", "third")):
        ord_idx = 2
    if ord_idx is not None and ord_idx < len(answer_entities):
        chosen = answer_entities[ord_idx]
        return _bind_resolved_entity(chosen, entities)

    # 2. Match by displayed name / alias / token overlap
    best_ent = None
    best_score = 0
    for ent in answer_entities:
        sc = 0
        candidates = [ent.get("name", "")] + list(ent.get("aliases") or [])
        for cand in candidates:
            cn = cand.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").lower().strip()
            if not cn:
                continue
            if len(cn) >= 4 and cn in norm:
                sc += 10 + len(cn)
            else:
                ctoks = {t for t in cn.split() if len(t) >= 3 and t not in ("من", "في", "عن", "ال")}
                overlap = tokens & ctoks
                if overlap:
                    sc += len(overlap) * 5
        if sc > best_score:
            best_score = sc
            best_ent = ent

    if best_ent and best_score >= 5:
        return _bind_resolved_entity(best_ent, entities)

    # 3. Count reference ("التلاتة دول" / "الاتنين دول") matching unique entity count
    num_map = {"واحد": 1, "اتنين": 2, "اثنين": 2, "تلاته": 3, "ثلاثه": 3, "التلاته": 3, "اربعه": 4, "خمسه": 5}
    for tok, num_val in num_map.items():
        if tok in norm:
            matches = [e for e in answer_entities if e.get("count") == num_val]
            if len(matches) == 1:
                return _bind_resolved_entity(matches[0], entities)

    # 4. Short pronoun detail follow-up when single entity is available
    if len(answer_entities) == 1 and any(k in norm for k in ("تفاصيلهم", "بياناتهم", "تفاصيله", "بياناته", "دول", "details")):
        return _bind_resolved_entity(answer_entities[0], entities)

    return None


def _bind_resolved_entity(chosen: dict, entities: dict) -> dict:
    if chosen.get("filter_key") and chosen.get("filter_value") is not None:
        entities[chosen["filter_key"]] = chosen["filter_value"]
    if chosen.get("ids") is not None:
        id_key = "supplier_ids" if chosen.get("entity_type") == "supplier_source_type" else "entity_ids"
        entities[id_key] = chosen["ids"]
    return {"query_key": chosen.get("target_query") or "suppliers_detail", "intent": "DB_QUERY"}


def detect_contextual_followup(nlu: dict, prev_context: dict) -> dict | None:
    """Resolve short conversational follow-ups using the active topic in `prev_context`."""
    norm = nlu["norm"]
    entities = nlu["entities"]
    prev_topic = prev_context.get("topic")

    # -1. Cross-domain resolution against structured entities mentioned in the assistant's previous answer
    ref_match = resolve_answer_entity_reference(nlu, prev_context)
    if ref_match:
        return ref_match

    # -0.5 Fallback against live Django TextChoices labels (handles pre-reload sessions & expired memory!)
    if not any(k in norm for k in ("كيف", "ازاي", "إزاي", "احذف", "عدل", "سجل", "اضف", "create", "delete", "edit")):
        try:
            from assistant.services.entity_memory import resolve_against_live_choices
            live_match = resolve_against_live_choices(norm, entities)
            if live_match and (
                "تفاصيل" in norm or "بيانات" in norm or "اعرض" in norm or "وريني" in norm or prev_topic in ("suppliers_summary", "customers_summary", "costs_summary")
            ):
                return live_match
        except Exception:
            pass

    # 0. Follow-up dynamic report generation on active context ("اعمل تقرير" / "اعمل تقرير Excel" / "make a report")
    if prev_topic and _FOLLOWUP_REPORT_RE.search(norm):
        fmt = "pdf" if "pdf" in norm else ("xlsx" if any(k in norm for k in ("excel", "xlsx", "اكسل", "إكسل")) else None)
        return {"type": "followup_report", "topic": prev_topic, "fmt": fmt, "intent": "ACTION_DYNAMIC_REPORT"}

    # 0.1 Follow-up export ("صدره Excel" / "خليه PDF")
    if (prev_topic or prev_context.get("last_dynamic_report_id")) and _FOLLOWUP_EXPORT_RE.search(norm) and len(norm.split()) <= 5:
        fmt = "pdf" if "pdf" in norm else "xlsx"
        return {"type": "followup_export", "fmt": fmt, "topic": prev_topic, "intent": "ACTION_DYNAMIC_EXPORT"}

    # 0.2 Price-type correction ("أنا أقصد أسعار الشراء مش البيع")
    if prev_topic in ("product_prices", "cold_storage_stock_prices") or _CORRECTION_RE.search(norm):
        if any(k in norm for k in ("اسعار الشراء", "سعر الشراء", "الشراء", "purchase")) and (
            "مش البيع" in norm or _CORRECTION_RE.search(norm) or prev_topic == "product_prices"
        ):
            entities["price_type"] = "purchase"
            return {"query_key": "product_prices", "intent": "DB_QUERY", "is_correction": True}
        if any(k in norm for k in ("اسعار البيع", "سعر البيع", "البيع", "selling")) and (
            "مش الشراء" in norm or _CORRECTION_RE.search(norm)
        ):
            entities["price_type"] = "selling"
            return {"query_key": "product_prices", "intent": "DB_QUERY", "is_correction": True}
        if any(k in norm for k in ("التاريخيه", "السابق", "historical")) and (
            _CORRECTION_RE.search(norm) or prev_topic == "product_prices"
        ):
            entities["price_type"] = "historical"
            return {"query_key": "product_prices", "intent": "DB_QUERY", "is_correction": True}

    # 0.3 "قسمه حسب الغرفة" on active inventory topic
    if _GROUP_BY_ROOM_RE.search(norm) and prev_topic in ("inventory_summary", "frozen_stock", "available_for_sale", "cold_storage_stock_prices"):
        return {"query_key": "locations_summary", "intent": "DB_QUERY"}

    # 0.4 "قسمها حسب العميل" on active sales topic
    if _GROUP_BY_CUSTOMER_RE.search(norm) and prev_topic in ("sales_summary", "unpaid_invoices"):
        entities["group_by"] = "customer"
        if prev_context.get("date_from") and not entities.get("date_from"):
            entities["date_from"] = prev_context["date_from"]
            entities["date_to"] = prev_context.get("date_to")
            entities["date_label"] = prev_context.get("date_label")
        return {"query_key": "sales_summary", "intent": "DB_QUERY"}

    # 0.5 Short species filter follow-up ("الهامور بس" / "السردين فقط") on active price/stock context
    if (
        prev_topic in ("product_prices", "cold_storage_stock_prices", "inventory_summary", "frozen_stock", "available_for_sale")
        and entities.get("species_id")
        and len(norm.split()) <= 4
        and not any(k in norm for k in ("تقرير", "احذف", "عدل", "سجل", "افتح", "create", "delete", "edit", "report"))
    ):
        if prev_topic == "product_prices":
            entities["price_type"] = prev_context.get("price_type") or "selling"
        return {"query_key": prev_topic if prev_topic in ("product_prices", "cold_storage_stock_prices", "available_for_sale", "frozen_stock") else "stock_by_species", "intent": "DB_QUERY"}

    # 0.6 Short status filter on active production context ("واللي اتأخر منها؟" / "النشطة منها")
    if prev_topic == "production_summary" and len(norm.split()) <= 5:
        if any(k in norm for k in ("متاخر", "اتأخر", "تاخر", "تأخر", "delayed", "late", "in progress", "نشط", "شغال", "جاري")):
            entities["prod_status_filter"] = "IN_PROGRESS"
            return {"query_key": "production_summary", "intent": "DB_QUERY"}
        if any(k in norm for k in ("مكتمل", "خلص", "completed", "done")):
            entities["prod_status_filter"] = "COMPLETED"
            return {"query_key": "production_summary", "intent": "DB_QUERY"}

    # 1. Explicit correction / pivot to reserved pallets or explicit stock reservation inquiry
    if _RESERVED_PALS_RE.search(norm) and not any(k in norm for k in ("مبدئيه", "proforma")):
        return {"query_key": "reserved_lots", "intent": "DB_QUERY", "is_correction": bool(_CORRECTION_RE.search(norm))}
    if any(k in norm for k in ("حجوزات كميات", "حجز كميات", "حجوزات السمك", "حجز السمك للعملاء")) and not any(k in norm for k in ("مبدئيه", "proforma")):
        return {"query_key": "reserved_lots", "intent": "DB_QUERY", "is_correction": bool(_CORRECTION_RE.search(norm))}

    # 2. "قسمه حسب النوع" / "by species" on active inventory or available_for_sale topic
    if _GROUP_BY_SPECIES_RE.search(norm) and prev_topic in ("inventory_summary", "frozen_stock", "available_for_sale", "stock_by_species"):
        entities["group_by"] = "species"
        target_q = prev_topic if prev_topic in ("available_for_sale", "frozen_stock") else "inventory_summary"
        return {"query_key": target_q, "intent": "DB_QUERY"}

    # 3. "المتاح للبيع بس" following inventory/frozen stock
    if entities.get("mentions_available_sale") and len(norm.split()) <= 6 and prev_topic in ("inventory_summary", "frozen_stock", "stock_by_species", "available_for_sale"):
        return {"query_key": "available_for_sale", "intent": "DB_QUERY"}

    # 4. "طب كام واحد منهم شغال النهارده؟" / "ومين غايب؟" following employees_detail
    if prev_topic == "employees_detail" and any(k in norm for k in ("شغال اليوم", "شغالين اليوم", "حاضر", "حضر", "موجود اليوم", "داوم", "غايب", "غياب", "working today", "present today", "absent")):
        return {"query_key": "attendance_detail", "intent": "DB_QUERY"}

    # 5. "حسب القسم" following employees_detail or attendance_detail
    if _GROUP_BY_DEPT_RE.search(norm) and prev_topic in ("employees_detail", "attendance_detail"):
        entities["group_by"] = "department"
        return {"query_key": prev_topic, "intent": "DB_QUERY"}

    # 6. Short date shift ("طب السنة دي؟" / "طب الشهر اللي فات؟") on previous DB topic
    if (
        prev_topic
        and entities.get("date_from")
        and len(norm.split()) <= 6
        and not nlu.get("primary_entity")
        and prev_topic in ("receiving_summary", "quality_summary", "production_summary", "movements_summary", "sales_summary", "costs_summary", "attendance_detail", "payroll_detail")
    ):
        return {"query_key": prev_topic, "intent": "DB_QUERY"}

    # 7. "كمل" / "تفاصيل أكتر"
    if _CONTINUE_RE.search(norm) and prev_topic in ("inventory_summary", "frozen_stock", "available_for_sale"):
        entities["group_by"] = "species"
        return {"query_key": prev_topic, "intent": "DB_QUERY"}

    return None


def suggest_one_followup(query_key: str, lang: str) -> str:
    """Return ONE concise, context-relevant follow-up prompt (never overwhelming lists)."""
    ar_map = {
        "employees_detail": "\n\nتحب أعرفك كام واحد منهم حاضر النهارده؟",
        "attendance_detail": "\n\nلو عاوز، أقدر أوريك ملخص الرواتب والسلف كمان.",
        "inventory_summary": "\n\nتحب تشوف المتاح للبيع بس، ولا نقسمه حسب نوع السمك؟",
        "frozen_stock": "\n\nتحب أعرفك المتاح للبيع منه؟",
        "available_for_sale": "\n\nلو حابب، أقدر أقسمهولك حسب نوع السمك.",
        "reserved_lots": "\n\nتحب افتح لك صفحة فواتير البيع لمتابعة الصرف؟",
        "receiving_summary": "\n\nتحب تشوف نتائج فحص الجودة لنفس الفترة؟",
        "sales_summary": "\n\nتحب أراجع لك الفواتير الآجلة اللي لسه ما اتسددتش؟",
    }
    en_map = {
        "employees_detail": "\n\nWant me to check how many of them are present today?",
        "attendance_detail": "\n\nWould you like a payroll & advances summary as well?",
        "inventory_summary": "\n\nWant to see only what's available for sale, or break it down by species?",
        "frozen_stock": "\n\nWant to know how much of it is available for sale?",
        "available_for_sale": "\n\nWant me to break that down by fish species?",
        "reserved_lots": "\n\nWant the direct link to Sales Invoices to manage dispatch?",
        "receiving_summary": "\n\nWant to check quality inspection results for the same period?",
        "sales_summary": "\n\nWant me to list the unpaid credit invoices?",
    }
    return (en_map if lang == "en" else ar_map).get(query_key, "")
