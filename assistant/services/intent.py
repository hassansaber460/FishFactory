"""Explicit 9-category Intent Resolver prioritizing action verbs over DB queries.

Categories:
1. DB_QUERY
2. SYSTEM_GUIDE
3. NAVIGATION_REQUEST
4. CREATE_ACTION
5. UPDATE_ACTION
6. DELETE_ACTION
7. MISSING_FEATURE
8. PERMISSION_INFO
9. CLARIFICATION
(+ GREETING)
"""

from __future__ import annotations

import re

from assistant.services.ambiguity import detect_ambiguity
from assistant.services.knowledge_base import find_missing_feature, find_system_guide

_GREETING_RE = re.compile(
    r"^(مرحبا|اهلا|أهلاً|السلام عليكم|صباح الخير|مساء الخير|هاي|هلو|hi|hello|hey|good morning|good evening)\b",
    re.I,
)
_HOW_TO_RE = re.compile(
    r"\b(كيف|ازاي|إزاي|شلون|طريقه|خطوات|شرح|هل يمكن|how do|how can|how to|guide|tutorial|steps to|where do i|where can i|can i)\b",
    re.I,
)
_SUPERUSER_ONLY_RE = re.compile(
    r"\b(مراقبه النظام|سجل نشاط المستخدمين|superuser|monitoring|django admin|لوحه اداره django|/admin|/monitoring)\b",
    re.I,
)
_CONFIG_RE = re.compile(
    r"\b(تحديث العملات|سعر الصرف تلقائي|api العملات|exchange rate api|smtp|email config|redis|celery)\b",
    re.I,
)

# Explicit action verb patterns (Egyptian Arabic, MSA Arabic, English)
_DELETE_VERB_RE = re.compile(
    r"\b(احذف|حذف|امسح|مسح|الغي|إلغاء|الغاء|شيل|ازاله|ازالة|delete|remove|drop|erase|wipe|cancel)\b",
    re.I,
)
_UPDATE_VERB_RE = re.compile(
    r"\b(عدل|اعدل|تعديل|حدث|تحديث|غير|تغيير|صحح|تصحيح|edit|update|modify|change|fix)\b",
    re.I,
)
_CREATE_VERB_RE = re.compile(
    r"\b(سجل|اسجل|تسجيل|انشئ|انشاء|انشي|اعمل|عمل|اضف|اضيف|اضافه|إضافة|ادخل|ادخال|ارفع|جديد|جديده|create|add|register|new|record|issue|insert|log)\b",
    re.I,
)
_DESIRE_PREFIX_RE = re.compile(r"\b(اريد|عاوز|عايز|محتاج|ابي|بدي|ابغي|i want to|i need to|let me|please)\b", re.I)
_NAV_VERB_RE = re.compile(
    r"\b(افتح|افتحلي|وديني|اذهب|انتقل|توجه|صفحه|شاشه|قسم|open|go to|navigate to|take me to|show page)\b",
    re.I,
)
_EXPLICIT_DATA_QUERY_RE = re.compile(
    r"\b(كم|كام|عدد|مجموع|اجمالي|متوسط|معدل|احصائيات|احصاء|ملخص|آخر|اخر|اشوف|وريني|قائمه|how many|how much|count|total|sum|average|avg|stats|summary|latest|last|list)\b",
    re.I,
)

_ENTITY_TO_TOOL: dict[str, str] = {
    "employee": "employees_detail",
    "department": "employees_detail",
    "attendance": "attendance_detail",
    "payroll": "payroll_detail",
    "available_sale": "available_for_sale",
    "frozen_stock": "frozen_stock",
    "inventory": "inventory_summary",
    "storage_location": "locations_summary",
    "selling_price": "cold_storage_stock_prices",
    "receiving": "receiving_summary",
    "quality": "quality_summary",
    "production": "production_summary",
    "stock_movement": "movements_summary",
    "unpaid_invoice": "unpaid_invoices",
    "special_company": "special_companies_summary",
    "sales_invoice": "sales_summary",
    "supplier": "suppliers_summary",
    "customer": "customers_summary",
    "catalog": "catalog_summary",
    "profitability": "profitability_analysis",
    "accounting_ref": "accounting_guidance",
    "factory_cost": "costs_summary",
    "report": "reports_list",
}


def _clarification_for_context(nlu: dict) -> str:
    lang = nlu["lang"]
    op = nlu["operation"]
    if op == "COUNT":
        return (
            "هل تسأل عن عدد **الموظفين/العمال** أم **دفعات الاستلام** أم **الموردين** أم **العملاء** أم **الفواتير**؟"
            if lang == "ar"
            else "Would you like the count of **employees**, **receiving batches**, **suppliers**, **customers**, or **invoices**?"
        )
    if op in ("SUM", "AVERAGE"):
        return (
            "هل تريد الإجمالي/المتوسط الخاص بـ **المخزون** أم **الاستلام** أم **المبيعات** أم **تكاليف المصنع**؟"
            if lang == "ar"
            else "Do you want the total/average for **inventory**, **receiving**, **sales**, or **factory costs**?"
        )
    if lang == "en":
        return "Which module is your request about: **receiving**, **quality**, **production**, **inventory**, **sales**, **HR/employees**, or **factory costs**?"
    return "هل طلبك يخص **الاستلام** أم **الجودة** أم **الإنتاج** أم **المخزون** أم **المبيعات** أم **الموظفين**؟"


def classify_intent(nlu: dict, prev_context: dict, user) -> dict:
    norm = nlu["norm"]
    entities = nlu["entities"]
    primary_entity = nlu.get("primary_entity")
    entity_scores = nlu.get("entity_scores") or []
    op = nlu.get("operation", "GENERAL")
    prev_topic = prev_context.get("topic")

    if not norm:
        return {"intent": "CLARIFICATION", "entity": None, "query_key": None, "clarification": _clarification_for_context(nlu)}

    if _GREETING_RE.search(norm) and len(norm.split()) <= 5:
        return {"intent": "GREETING", "entity": None, "query_key": None}

    # 1. Permission restriction check
    if _SUPERUSER_ONLY_RE.search(norm):
        return {
            "intent": "PERMISSION_INFO",
            "entity": "monitoring",
            "query_key": "superuser_only",
            "is_superuser": bool(getattr(user, "is_superuser", False)),
        }

    # 2. Missing feature check
    missing = find_missing_feature(norm)
    if missing:
        return {"intent": "MISSING_FEATURE", "entity": None, "query_key": None, "missing_feature": missing}

    # 3. Explicit SYSTEM_GUIDE ("إزاي أسجل..." / "how do I...")
    guide = find_system_guide(norm)
    if _HOW_TO_RE.search(norm):
        if guide:
            return {"intent": "SYSTEM_GUIDE", "entity": primary_entity, "query_key": guide["key"], "guide": guide}
        if _CONFIG_RE.search(norm):
            return {"intent": "SYSTEM_GUIDE", "entity": None, "query_key": "config_info"}

    # 4. Configuration-dependent inquiry
    if _CONFIG_RE.search(norm):
        return {"intent": "SYSTEM_GUIDE", "entity": None, "query_key": "config_info"}

    # 5. EXPLICIT ACTION & NAVIGATION INTENTS (PRIORITIZED BEFORE DB_QUERY!)
    is_data_question = bool(_EXPLICIT_DATA_QUERY_RE.search(norm)) and not bool(_DESIRE_PREFIX_RE.search(norm))

    if _DELETE_VERB_RE.search(norm) and not _HOW_TO_RE.search(norm):
        return {"intent": "DELETE_ACTION", "entity": primary_entity, "query_key": None}

    if _UPDATE_VERB_RE.search(norm) and not _HOW_TO_RE.search(norm):
        return {"intent": "UPDATE_ACTION", "entity": primary_entity, "query_key": None}

    has_create_verb = bool(_CREATE_VERB_RE.search(norm))
    if has_create_verb and not is_data_question:
        # e.g. "عاوز أسجل دفعة استلام جديدة" / "سجل استلام جديد" / "I want to create a batch"
        if primary_entity or _DESIRE_PREFIX_RE.search(norm):
            return {"intent": "CREATE_ACTION", "entity": primary_entity, "query_key": None}

    if _NAV_VERB_RE.search(norm) and not is_data_question:
        return {"intent": "NAVIGATION_REQUEST", "entity": primary_entity, "query_key": None}

    # 5.4 Specific Customer / Supplier invoices & account lookup (PRIORITIZED over ambiguity!)
    if entities.get("customer_id") or entities.get("supplier_id"):
        if not _HOW_TO_RE.search(norm) and not _CREATE_VERB_RE.search(norm) and not _DELETE_VERB_RE.search(norm):
            return {"intent": "DB_QUERY", "entity": "sales_invoice", "query_key": "party_invoices_account"}

    # 5.5 Ambiguity check BEFORE running any DB query (medium confidence -> targeted clarification!)
    ambig = detect_ambiguity(nlu)
    if ambig:
        return {
            "intent": "CLARIFICATION",
            "confidence": "medium",
            "entity": primary_entity,
            "query_key": None,
            "pending_clarification": ambig,
            "clarification": ambig["question"],
        }

    # 6. Follow-up context resolution for DB_QUERY
    if entities["mentions_available_sale"] and (
        entities["is_followup"] or entities["mentions_frozen"] or prev_topic in ("frozen_stock", "inventory_summary", "stock_by_species")
    ):
        return {"intent": "DB_QUERY", "entity": "available_sale", "query_key": "available_for_sale"}

    # 6.8 Accounting standards / IAS 2 valuation / Oman tax guidance
    if "accounting_ref" in {e for e, _s in entity_scores}:
        return {"intent": "DB_QUERY", "entity": "accounting_ref", "query_key": "accounting_guidance"}

    # 6.9 Integrated profitability, forecast & sales planning (NEVER ask generic "sales vs costs?")
    if "profitability" in {e for e, _s in entity_scores}:
        return {"intent": "DB_QUERY", "entity": "profitability", "query_key": "profitability_analysis"}

    # 7. Multi-entity combined query resolution (BEFORE single-entity fallback!)
    entity_set = {e for e, _s in entity_scores}
    has_stock_dim = bool(
        entity_set & {"storage_location", "inventory", "frozen_stock", "available_sale"}
    ) or bool(entities.get("location_id"))
    has_price_dim = "selling_price" in entity_set or any(
        k in norm for k in ("سعر", "بكام", "بكم", "price")
    )

    if has_stock_dim and has_price_dim:
        return {"intent": "DB_QUERY", "entity": "storage_location", "query_key": "cold_storage_stock_prices"}
    if "historical_price" in entity_set:
        entities["price_type"] = "historical"
        return {"intent": "DB_QUERY", "entity": "catalog", "query_key": "product_prices"}
    if "purchase_price" in entity_set:
        entities["price_type"] = "purchase"
        return {"intent": "DB_QUERY", "entity": "catalog", "query_key": "product_prices"}
    if "selling_price" in entity_set and not (entity_set & {"sales_invoice", "special_company"}):
        entities["price_type"] = "selling"
        return {"intent": "DB_QUERY", "entity": "catalog", "query_key": "product_prices"}
    if "customer" in entity_set and any(k in norm for k in ("محجوز", "حجز", "حجوزات", "reserved", "allocation")):
        return {"intent": "DB_QUERY", "entity": "inventory", "query_key": "reserved_lots"}

    # 7.1 Species-specific stock query
    if entities.get("species_id") and primary_entity in ("inventory", "frozen_stock", "available_sale", "catalog", None):
        if has_price_dim:
            return {"intent": "DB_QUERY", "entity": "storage_location", "query_key": "cold_storage_stock_prices"}
        if primary_entity == "available_sale":
            return {"intent": "DB_QUERY", "entity": "available_sale", "query_key": "available_for_sale"}
        return {"intent": "DB_QUERY", "entity": "inventory", "query_key": "stock_by_species"}

    # 7.2 Semantic Entity x Operation resolution -> DB_QUERY (instant, <1ms)
    if primary_entity:
        if "sales_invoice" in entity_set and (op == "UNPAID" or "unpaid_invoice" in entity_set):
            return {"intent": "DB_QUERY", "entity": "unpaid_invoice", "query_key": "unpaid_invoices"}
        if "production" in entity_set and "frozen_stock" in entity_set and op in ("COUNT", "SUM"):
            return {"intent": "DB_QUERY", "entity": "frozen_stock", "query_key": "frozen_stock"}
        if "employee" in entity_set and "attendance" in entity_set:
            return {"intent": "DB_QUERY", "entity": "attendance", "query_key": "attendance_detail"}
        if "employee" in entity_set and "payroll" in entity_set:
            return {"intent": "DB_QUERY", "entity": "payroll", "query_key": "payroll_detail"}
        if "employee" in entity_set and "department" in entity_set:
            return {"intent": "DB_QUERY", "entity": "employee", "query_key": "employees_detail"}

        tool = _ENTITY_TO_TOOL.get(primary_entity)
        if tool:
            return {"intent": "DB_QUERY", "entity": primary_entity, "query_key": tool}

    # 8. Secondary fallback to System Guide
    if guide:
        return {"intent": "SYSTEM_GUIDE", "entity": primary_entity, "query_key": guide["key"], "guide": guide}

    # 9. Let orchestrator handle natural Ollama reasoning/clarification if available (avoid double calls)
    return {"intent": "CLARIFICATION", "entity": None, "query_key": None, "clarification": _clarification_for_context(nlu)}
