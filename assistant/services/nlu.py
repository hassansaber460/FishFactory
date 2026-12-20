"""Natural-language understanding (MSA Arabic, Egyptian Arabic, English) for FishFactory ERP."""

from __future__ import annotations

import re
from datetime import date, timedelta

from django.utils import timezone

from assistant.services.taxonomy import ENTITY_SYNONYMS, OPERATION_SYNONYMS

_AR_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_CODE_RE = re.compile(r"\b([A-Za-z]{2,8}[-/]\d[\w/-]*)\b")


def normalize_text(text: str) -> str:
    t = (text or "").strip().lower()
    t = _AR_DIACRITICS.sub("", t)
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    t = t.replace("ة", "ه").replace("ى", "ي")
    # Egyptian Arabic colloquial normalizations
    t = t.replace("كام", "كم")
    t = t.replace("عاوز", "اريد").replace("عايز", "اريد")
    t = t.replace("النهارده", "اليوم").replace("امبارح", "امس")
    t = t.replace("قد ايه", "كم")
    t = re.sub(r"[^\w\s\u0600-\u06FF/-]", " ", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    return t


def _strip_ar_prefix(tok: str) -> str:
    """Light Arabic definite-article / preposition stripping for flexible matching."""
    if len(tok) <= 3:
        return tok
    for pref in ("وال", "بال", "كال", "فال", "لل", "ال"):
        if tok.startswith(pref) and len(tok) - len(pref) >= 2:
            return tok[len(pref):]
    return tok


def _build_token_variants(norm: str) -> set[str]:
    variants = set()
    for tok in norm.split():
        variants.add(tok)
        variants.add(_strip_ar_prefix(tok))
    return variants


def detect_language(text: str) -> str:
    ar_chars = sum(1 for ch in text if "\u0600" <= ch <= "\u06FF")
    en_chars = sum(1 for ch in text if ("a" <= ch.lower() <= "z"))
    if en_chars > ar_chars and en_chars >= 4:
        return "en"
    return "ar"


def extract_date_range(text: str, norm: str) -> tuple[date | None, date | None, str | None]:
    today = timezone.localdate()

    explicit = _DATE_RE.findall(text)
    if len(explicit) >= 2:
        try:
            d1, d2 = date.fromisoformat(explicit[0]), date.fromisoformat(explicit[1])
            if d2 < d1:
                d1, d2 = d2, d1
            return d1, d2, f"{d1} → {d2}"
        except ValueError:
            pass
    elif len(explicit) == 1:
        try:
            d1 = date.fromisoformat(explicit[0])
            return d1, d1, str(d1)
        except ValueError:
            pass

    if any(k in norm for k in ("اليوم", "today")):
        return today, today, f"اليوم ({today})"
    if any(k in norm for k in ("امس", "البارحه", "yesterday")):
        y = today - timedelta(days=1)
        return y, y, f"أمس ({y})"
    if any(k in norm for k in ("هذا الاسبوع", "الاسبوع الحالي", "this week", "last 7 days", "اخر 7 ايام", "اخر اسبوع")):
        start = today - timedelta(days=6)
        return start, today, f"آخر 7 أيام ({start} → {today})"
    if any(k in norm for k in ("الشهر الماضي", "الشهر اللي فات", "last month")):
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        return last_prev.replace(day=1), last_prev, f"الشهر الماضي ({last_prev.replace(day=1)} → {last_prev})"
    if any(k in norm for k in ("هذا الشهر", "الشهر الحالي", "this month")):
        start = today.replace(day=1)
        return start, today, f"هذا الشهر ({start} → {today})"
    if any(k in norm for k in ("هذه السنه", "السنه الحاليه", "this year")):
        start = today.replace(month=1, day=1)
        return start, today, f"هذه السنة ({start} → {today})"
    if any(k in norm for k in ("اخر 30 يوم", "last 30 days")):
        start = today - timedelta(days=29)
        return start, today, f"آخر 30 يوماً ({start} → {today})"

    return None, None, None


def score_entities(norm: str, token_variants: set[str]) -> list[tuple[str, int]]:
    """Score every canonical business entity against normalized phrase & stemmed tokens."""
    scores: list[tuple[str, int]] = []
    for entity, synonyms in ENTITY_SYNONYMS.items():
        score = 0
        for syn in synonyms:
            syn_n = normalize_text(syn)
            if " " in syn_n:
                if syn_n in norm:
                    score += 10 + len(syn_n)
            else:
                if syn_n in token_variants:
                    score += 5 + len(syn_n)
                elif len(syn_n) >= 4 and syn_n in norm:
                    score += 2
        if score > 0:
            scores.append((entity, score))
    scores.sort(key=lambda x: x[1], reverse=True)
    return scores


def detect_operation(norm: str, token_variants: set[str]) -> str:
    best_op = "GENERAL"
    best_score = 0
    for op, syns in OPERATION_SYNONYMS.items():
        sc = 0
        for syn in syns:
            sn = normalize_text(syn)
            if " " in sn:
                if sn in norm:
                    sc += 10
            elif sn in token_variants:
                sc += 5
        if sc > best_score:
            best_score = sc
            best_op = op
    return best_op


def extract_entities(text: str, norm: str) -> dict:
    from catalog.models import FishSpecies, StorageLocation
    from core.models import FactoryCostCategory
    from hr.models import Department
    from parties.models import Customer, Supplier

    matched_customer_id = None
    matched_customer_name = None
    matched_customer_segment = None
    for cust in Customer.objects.only("id", "name", "customer_segment"):
        cn = normalize_text(cust.name or "")
        cn_clean = cn.replace("شركه ", "").replace("مؤسسه ", "").strip()
        if (cn and len(cn) >= 3 and cn in norm) or (cn_clean and len(cn_clean) >= 3 and cn_clean in norm):
            matched_customer_id = cust.id
            matched_customer_name = cust.name
            matched_customer_segment = cust.customer_segment
            break

    matched_supplier_id = None
    matched_supplier_name = None
    for sup in Supplier.objects.only("id", "name"):
        sn = normalize_text(sup.name or "")
        sn_clean = sn.replace("شركه ", "").replace("مؤسسه ", "").strip()
        if (sn and len(sn) >= 3 and sn in norm) or (sn_clean and len(sn_clean) >= 3 and sn_clean in norm):
            matched_supplier_id = sup.id
            matched_supplier_name = sup.name
            break

    matched_species_id = None
    matched_species_name = None
    for sp in FishSpecies.objects.only("id", "name_ar", "name_en", "code"):
        ar_n = normalize_text(sp.name_ar or "")
        en_n = normalize_text(sp.name_en or "")
        code_n = normalize_text(sp.code or "")
        if (ar_n and len(ar_n) >= 2 and ar_n in norm) or (en_n and len(en_n) >= 3 and en_n in norm) or (code_n and len(code_n) >= 3 and code_n in norm):
            matched_species_id = sp.id
            matched_species_name = sp.name_ar
            break

    matched_location_id = None
    matched_location_name = None
    for loc in StorageLocation.objects.only("id", "name", "code"):
        ln = normalize_text(loc.name or "")
        lc = normalize_text(loc.code or "")
        if (lc and len(lc) >= 2 and re.search(rf"\b{re.escape(lc)}\b", norm)) or (ln and len(ln) >= 3 and ln in norm):
            matched_location_id = loc.id
            matched_location_name = f"{loc.name} ({loc.code})"
            break

    matched_dept_id = None
    matched_dept_name = None
    for dept in Department.objects.only("id", "name", "code"):
        dn = normalize_text(dept.name or "")
        dn_short = dn.replace("قسم ", "").strip()
        if (dn and len(dn) >= 3 and dn in norm) or (dn_short and len(dn_short) >= 4 and dn_short in norm):
            matched_dept_id = dept.id
            matched_dept_name = dept.name
            break

    matched_cost_cat_id = None
    matched_cost_cat_name = None
    for cc in FactoryCostCategory.objects.only("id", "name"):
        ccn = normalize_text(cc.name or "")
        if ccn and len(ccn) >= 3 and ccn in norm:
            matched_cost_cat_id = cc.id
            matched_cost_cat_name = cc.name
            break

    cost_group_filter = None
    cost_item_terms: list[str] = []
    # General subcategory/item concept extraction (never silently conflated with overall total)
    _COST_TERM_CANDIDATES = (
        ("اثاث", "أثاث"), ("مكاتب", "مكاتب"), ("مكتب", "مكتب"), ("كراسي", "كراسي"), ("طاولات", "طاولات"),
        ("معدات", "معدات"), ("تجميد", "تجميد"), ("تبريد", "تبريد"), ("اجهزه", "أجهزة"), ("الات", "آلات"),
        ("ماكينات", "ماكينات"), ("مباني", "مباني"), ("مرافق", "مرافق"), ("كهرباء", "كهرباء"),
        ("مياه", "مياه"), ("ايجار", "إيجار"), ("خامات", "خامات"), ("صناديق", "صناديق"),
        ("furniture", "furniture"), ("office", "office"), ("equipment", "equipment"),
        ("refrigeration", "refrigeration"), ("machinery", "machinery"), ("building", "building"),
        ("electricity", "electricity"), ("water", "water"), ("rent", "rent"), ("boxes", "boxes"),
    )
    for norm_tok, disp_tok in _COST_TERM_CANDIDATES:
        if norm_tok in norm and disp_tok not in cost_item_terms:
            cost_item_terms.append(disp_tok)

    if any(k in norm for k in ("اصول", "الاصل", "اثاث", "مكاتب", "معدات", "الات", "ماكينات", "مباني", "asset", "assets", "furniture", "equipment", "machinery")):
        cost_group_filter = "ASSETS"
    elif any(k in norm for k in ("تشغيليه", "تشغيل", "يوميه", "يومي", "operating", "daily")):
        cost_group_filter = "DAILY"
    elif any(k in norm for k in ("شهريه", "شهري", "كهرباء", "مياه", "ايجار", "فواتير شهريه", "monthly", "utility", "utilities")):
        cost_group_filter = "MONTHLY"
    elif any(k in norm for k in ("خامات", "صناديق", "مستلزمات", "materials", "boxes")):
        cost_group_filter = "MATERIALS"

    active_filter = None
    if any(k in norm for k in ("غير نشط", "موقوف", "inactive", "suspended")):
        active_filter = False
    elif any(k in norm for k in ("نشط", "شغالين حاليا", "على راس العمل", "active")):
        active_filter = True

    d_from, d_to, d_label = extract_date_range(text, norm)
    is_followup = bool(
        re.search(
            r"\b(منها|منه|منهم|فيها|فيه|عنها|عنه|دي|دا|it|its|of\s+it|them|of\s+them|those|that|from\s+it|available\s+for\s+sale)\b",
            norm,
        )
    )
    mentions_available_sale = any(
        k in norm for k in ("متاح للبيع", "المتاح للبيع", "جاهز للبيع", "available for sale", "ready for sale", "sellable")
    )
    mentions_frozen = any(
        k in norm for k in ("مجمد", "المجمد", "مجمده", "تجميد", "frozen", "freeze", "freezer", "فريزر", "فريزرات", "ثلاجه", "ثلاجات", "تلاجه", "تلاجات")
    )

    return {
        "customer_id": matched_customer_id,
        "customer_name": matched_customer_name,
        "customer_segment": matched_customer_segment,
        "supplier_id": matched_supplier_id,
        "supplier_name": matched_supplier_name,
        "species_id": matched_species_id,
        "species_name": matched_species_name,
        "location_id": matched_location_id,
        "location_name": matched_location_name,
        "department_id": matched_dept_id,
        "department_name": matched_dept_name,
        "cost_category_id": matched_cost_cat_id,
        "cost_category_name": matched_cost_cat_name,
        "cost_group_filter": cost_group_filter,
        "cost_item_terms": cost_item_terms,
        "_raw_norm": norm,
        "active_filter": active_filter,
        "codes": _CODE_RE.findall(text)[:3],
        "date_from": d_from.isoformat() if d_from else None,
        "date_to": d_to.isoformat() if d_to else None,
        "date_label": d_label,
        "is_followup": is_followup,
        "mentions_available_sale": mentions_available_sale,
        "mentions_frozen": mentions_frozen,
    }


def analyze_message(raw_text: str, prev_context: dict | None = None) -> dict:
    prev = prev_context or {}
    lang = detect_language(raw_text)
    norm = normalize_text(raw_text)
    token_variants = _build_token_variants(norm)
    entity_scores = score_entities(norm, token_variants)
    operation = detect_operation(norm, token_variants)
    entities = extract_entities(raw_text, norm)

    # Conversation memory carry-over for follow-up questions
    if entities["is_followup"] or (entities["mentions_available_sale"] and not entities["species_id"] and not entities["mentions_frozen"]):
        if not entities["species_id"] and prev.get("species_id"):
            entities["species_id"] = prev.get("species_id")
            entities["species_name"] = prev.get("species_name")
        if not entities["location_id"] and prev.get("location_id"):
            entities["location_id"] = prev.get("location_id")
            entities["location_name"] = prev.get("location_name")
        if not entities["department_id"] and prev.get("department_id"):
            entities["department_id"] = prev.get("department_id")
            entities["department_name"] = prev.get("department_name")
        if not entities["mentions_frozen"] and prev.get("topic") in ("frozen_stock", "inventory_summary"):
            entities["mentions_frozen"] = prev.get("mentions_frozen", False)
        if not entities["date_from"] and prev.get("date_from"):
            entities["date_from"] = prev.get("date_from")
            entities["date_to"] = prev.get("date_to")
            entities["date_label"] = prev.get("date_label")

    return {
        "raw": raw_text,
        "norm": norm,
        "lang": lang,
        "token_variants": token_variants,
        "entity_scores": entity_scores,
        "primary_entity": entity_scores[0][0] if entity_scores else None,
        "operation": operation,
        "entities": entities,
    }
