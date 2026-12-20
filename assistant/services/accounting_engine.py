"""Comprehensive Accounting Intelligence Service for FishFactory AI.

Capabilities (strictly READ-ONLY, grounded in real Django ORM data & versioned accounting_kb.json):
1. Searchable IFRS, Cost Accounting, Management Accounting & Oman Tax reference lookup.
2. Target-profit sales planning ("كم نحتاج نبيع لتحقيق ربح 10,000 ريال؟") capped at AVAILABLE stock.
3. IAS 2 Inventory Valuation proxy (cost basis vs NRV indicator, separating AVAILABLE / QUARANTINE / BLOCKED).
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

from assistant.services.nlu import normalize_text
from assistant.services.sanitizer import sanitize_db_text

_ACCOUNTING_KB_PATH = Path(__file__).resolve().parent.parent / "knowledge" / "accounting_kb.json"
_TARGET_NUM_RE = re.compile(
    r"(?:ربح|مكسب|profit|target)\s*(?:قدره|بقيمه|بقيمة|صافي|مستهدف|of)?\s*(\d+(?:[,\s]\d{3})*(?:\.\d+)?)",
    re.I,
)


@lru_cache(maxsize=1)
def load_accounting_kb() -> dict:
    if not _ACCOUNTING_KB_PATH.exists():
        return {"topics": []}
    return json.loads(_ACCOUNTING_KB_PATH.read_text("utf-8"))


def retrieve_accounting_guidance(query: str, *, top_k: int = 2) -> list[dict]:
    norm = normalize_text(query or "")
    if not norm:
        return []
    tokens = set(norm.split())
    scored: list[tuple[int, dict]] = []
    for topic in load_accounting_kb().get("topics", []):
        sc = 0
        for kw in topic.get("keywords", ()):
            kwn = normalize_text(kw)
            if not kwn:
                continue
            if " " in kwn:
                if kwn in norm:
                    sc += 10
            elif kwn in tokens:
                sc += 6
            elif len(kwn) >= 4 and kwn in norm:
                sc += 2
        if sc > 0:
            scored.append((sc, topic))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [t for _s, t in scored[:top_k]]


def parse_target_profit_amount(raw_text: str) -> Decimal | None:
    m = _TARGET_NUM_RE.search(raw_text or "")
    if not m:
        return None
    raw_num = m.group(1).replace(",", "").replace(" ", "")
    try:
        val = Decimal(raw_num)
        return val if val > 0 else None
    except InvalidOperation:
        return None


def _fmt(val, places: int = 3) -> str:
    d = val if isinstance(val, Decimal) else Decimal(str(val or 0))
    return f"{d:,.{places}f}"


def compute_inventory_valuation_ias2(lang: str = "ar") -> dict:
    """IAS 2 proxy valuation using actual StockBalance + Product.purchase_price / selling_price."""
    from catalog.models import Currency
    from inventory.models import StockBalance, StockLotStatus

    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur_code = base_cur.code if base_cur else "OMR"

    qs = StockBalance.objects.filter(quantity_on_hand__gt=0).select_related(
        "stock_lot__product__fish_size__fish_species",
        "stock_lot__product__fish_size__size",
        "stock_lot__product__fish_grade",
    )
    avail_cost = Decimal("0")
    avail_nrv = Decimal("0")
    other_cost = Decimal("0")
    avail_kg = Decimal("0")
    other_kg = Decimal("0")
    unpriced_lots = 0
    rows_md: list[str] = []

    by_prod: dict[int, dict] = {}
    for bal in qs:
        lot = bal.stock_lot
        prod = lot.product
        qty = bal.quantity_on_hand or Decimal("0")
        buy = prod.purchase_price or Decimal("0")
        sell = prod.selling_price or Decimal("0")
        if buy <= 0:
            unpriced_lots += 1

        if lot.status == StockLotStatus.AVAILABLE:
            avail_kg += qty
            avail_cost += qty * buy
            avail_nrv += qty * sell
        else:
            other_kg += qty
            other_cost += qty * buy

        rec = by_prod.setdefault(
            prod.pk,
            {
                "name": f"{sanitize_db_text(prod.fish_size.fish_species.name_ar)} — {sanitize_db_text(prod.fish_size.size.name_ar)} — {sanitize_db_text(prod.fish_grade.name_ar)}",
                "qty": Decimal("0"),
                "buy": buy,
                "sell": sell,
            },
        )
        rec["qty"] += qty

    for item in sorted(by_prod.values(), key=lambda x: -x["qty"])[:15]:
        qty, buy, sell = item["qty"], item["buy"], item["sell"]
        cost_val = qty * buy if buy > 0 else None
        nrv_val = qty * sell if sell > 0 else None
        lcnrv = (
            min(cost_val, nrv_val)
            if (cost_val is not None and nrv_val is not None)
            else cost_val
        )
        rows_md.append(
            f"| {item['name']} | {_fmt(qty)} | {_fmt(buy) if buy > 0 else 'غير محدد'} | "
            f"{_fmt(sell) if sell > 0 else 'غير محدد'} | {_fmt(lcnrv) if lcnrv is not None else '—'} | {cur_code} |"
        )

    hdr = (
        "| المنتج | الكمية (كجم) | التكلفة/كجم | مؤشر NRV (البيع)/كجم | الأقل بينهما (تقديري) | العملة |\n"
        "| --- | --- | --- | --- | --- | --- |"
    )
    text = (
        f"📘 **تقييم المخزون وفق مؤشر معيار `IAS 2` (الأقل بين التكلفة وصافي القيمة القابلة للتحقق NRV):**\n\n"
        f"- **المخزون المتاح (`AVAILABLE`):** **{_fmt(avail_kg)} كجم** — تكلفة تقديرية: **{_fmt(avail_cost)} {cur_code}** | مؤشر NRV (البيع): **{_fmt(avail_nrv)} {cur_code}**\n"
        f"- **المخزون تحت الحجر/المحظور:** **{_fmt(other_kg)} كجم** — تكلفة تقديرية: **{_fmt(other_cost)} {cur_code}**\n"
        + (f"\n\n{hdr}\n" + "\n".join(rows_md) if rows_md else "")
        + (f"\n\n- *تنبيه:* يوجد **{unpriced_lots}** رصيد بدون `purchase_price` محدد." if unpriced_lots else "")
        + "\n- *قيد محاسبي:* لا يوجد حالياً سجل تكلفة لكل بالتة (`FIFO / Weighted Average`) أو توزيع مصاريف التجميد غير المباشرة — القيم أعلاه تقديرية باستخدام `Product.purchase_price`."
    )
    return {
        "answer": text,
        "calculation_notes": "IAS 2 proxy valuation: `StockBalance` × `Product.purchase_price` vs `Product.selling_price` (AVAILABLE separated from QUARANTINE/BLOCKED).",
        "facts": {"avail_kg": str(avail_kg), "avail_cost": str(avail_cost), "avail_nrv": str(avail_nrv), "currency": cur_code},
        "context_update": {"topic": "inventory_valuation_ias2"},
    }


def compute_target_profit_plan(target_profit: Decimal, lang: str = "ar") -> dict:
    """Compute required kg/revenue to achieve `target_profit` from AVAILABLE stock contribution margin."""
    from catalog.models import Currency
    from inventory.models import StockBalance, StockLotStatus

    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur_code = base_cur.code if base_cur else "OMR"

    qs = StockBalance.objects.filter(
        quantity_on_hand__gt=0, stock_lot__status=StockLotStatus.AVAILABLE
    ).select_related("stock_lot__product")

    total_kg = Decimal("0")
    total_pot_rev = Decimal("0")
    total_pot_cm = Decimal("0")
    for bal in qs:
        prod = bal.stock_lot.product
        buy = prod.purchase_price or Decimal("0")
        sell = prod.selling_price or Decimal("0")
        qty = bal.quantity_on_hand or Decimal("0")
        if buy > 0 and sell > buy:
            total_kg += qty
            total_pot_rev += qty * sell
            total_pot_cm += qty * (sell - buy)

    if total_kg <= 0 or total_pot_cm <= 0:
        return {
            "answer": (
                f"لتحقيق ربح مستهدف قدره **{_fmt(target_profit)} {cur_code}**، لا يتوفر حالياً مخزون `AVAILABLE` مسعّر بالكامل (`purchase_price` و`selling_price` أكبر من التكلفة) لحساب هامش المساهمة بدقة."
                if lang == "ar"
                else f"Cannot compute a reliable target-profit plan for **{_fmt(target_profit)} {cur_code}** because priced `AVAILABLE` stock with positive margin is missing."
            ),
            "calculation_notes": "Insufficient priced AVAILABLE stock with positive contribution margin.",
            "facts": {"target_profit": str(target_profit), "feasible": False},
            "context_update": {"topic": "profitability_analysis"},
        }

    avg_cm_per_kg = total_pot_cm / total_kg
    avg_sell_per_kg = total_pot_rev / total_kg
    req_kg = target_profit / avg_cm_per_kg
    req_rev = req_kg * avg_sell_per_kg
    feasible = req_kg <= total_kg

    feas_note = (
        f"✅ **متاح داخل المخزون الحالي** (يتبقى **{_fmt(total_kg - req_kg)} كجم** بعد تحقيق الهدف)."
        if feasible
        else f"⚠️ **المخزون المتاح حالياً غير كافٍ وحده** (ينقصنا نحو **{_fmt(req_kg - total_kg)} كجم** إضافية أو رفع متوسط سعر البيع)."
    )
    text = (
        f"🎯 **خطة تحقيق ربح إجمالي مستهدف: {_fmt(target_profit)} {cur_code}**\n\n"
        f"- متوسط هامش المساهمة المرجّح للمخزون المتاح: **{_fmt(avg_cm_per_kg)} {cur_code}/كجم**\n"
        f"- متوسط سعر البيع المرجّح: **{_fmt(avg_sell_per_kg)} {cur_code}/كجم**\n"
        f"- الكمية المطلوب بيعها: **{_fmt(req_kg)} كجم**\n"
        f"- المبيعات المطلوبة: **{_fmt(req_rev)} {cur_code}**\n"
        f"- أقصى كمية متاحة فعلياً (`AVAILABLE`): **{_fmt(total_kg)} كجم**\n\n"
        f"{feas_note}\n\n"
        "*ملاحظة محاسبية: الحساب يعتمد على هامش المساهمة التقديري (`selling_price - purchase_price`) قبل المصاريف الثابتة والضرائب.*"
    )
    return {
        "answer": text,
        "calculation_notes": "Target profit quantity = target_profit / weighted avg contribution margin per kg on AVAILABLE stock.",
        "facts": {"target_profit": str(target_profit), "required_kg": str(req_kg), "required_revenue": str(req_rev), "feasible": feasible},
        "context_update": {"topic": "profitability_analysis"},
    }


def render_accounting_guidance(query: str, lang: str = "ar") -> dict:
    """Return structured, honest IFRS / Cost / Oman Tax guidance mapped to FishFactory's real codebase."""
    topics = retrieve_accounting_guidance(query, top_k=2)
    if not topics:
        return {
            "answer": (
                "أقدر أساعدك في معايير **IFRS** (مثل `IAS 2`, `IAS 16`, `IAS 19`, `IAS 21`, `IFRS 15`)، محاسبة التكاليف، التحليل الإداري، والضرائب العُمانية (`VAT` / `CIT`) مع ربطها بحالة نظام FishFactory الفعلية."
            ),
            "calculation_notes": "General accounting reference fallback.",
            "facts": {},
            "context_update": {"topic": "accounting_guidance"},
        }

    status_ar = {"IMPLEMENTED": "منفّذ", "PARTIAL": "جزئي", "NOT_IMPLEMENTED": "غير منفّذ", "REFERENCE_ONLY": "مرجع فقط"}
    blocks = []
    for t in topics:
        st = status_ar.get(t.get("fishfactory_status", ""), t.get("fishfactory_status", ""))
        models_txt = ", ".join(f"`{m}`" for m in (t.get("mapped_models") or [])) or "لا توجد جداول مطبقة حالياً"
        blocks.append(
            f"📘 **{t['title']}** *(حالة FishFactory: **{st}**)*\n"
            f"- **النطاق:** {t.get('scope', '')}\n"
            f"- **الارتباط بالنظام:** {t.get('fishfactory_application', '')}\n"
            f"- **الجداول الفعلية:** {models_txt}\n"
            f"- **البيانات الناقصة:** {t.get('missing_data', '—')}\n"
            f"- **السريان / التحقق:** {t.get('effective_date', '—')} (`{t.get('verification_status', '')}`)"
        )
    disclaimer = "\n\n*تنبيه مهني: هذا الشرح مرجعي تحليلي فقط ولا يُعد ادعاءً بالامتثال الكامل لمعايير IFRS أو تشريعات جهاز الضرائب العُماني بدون مراجعة محاسب/مراجع قانوني معتمد.*"
    return {
        "answer": "\n\n".join(blocks) + disclaimer,
        "calculation_notes": "Retrieved from versioned `assistant/knowledge/accounting_kb.json`.",
        "facts": {"topics": [t["id"] for t in topics]},
        "context_update": {"topic": "accounting_guidance"},
    }
