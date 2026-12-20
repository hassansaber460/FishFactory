"""Reusable Conversation Entity Memory & Cross-Domain Reference Resolver for FishFactory AI.

Maintains structured references to entities, categories, groups, and record IDs introduced in
assistant responses — and ALSO resolves references against live Django TextChoices/labels
when a conversation predates structured memory or after context expiration.

Resolution priority (strictly BEFORE any generic department fallback):
1. `prev_context["last_answer_entities"]` (structured memory from previous assistant answer)
2. Live Django model choice groups referenced in the user's message (e.g., SupplierSourceType,
   CustomerSegment, FactoryCostGroup, StockLotStatus, ProductionBatchStatus)
"""

from __future__ import annotations

from assistant.services.nlu import normalize_text


def _get_live_choice_groups() -> list[dict]:
    """Dynamically build choice-group definitions from ACTUAL FishFactory TextChoices models."""
    from core.models import FactoryCostGroup
    from inventory.models import ProductionBatchStatus, StockLotStatus
    from parties.models import CustomerSegment, SupplierSourceType

    groups: list[dict] = []

    for val, lbl in SupplierSourceType.choices:
        lbl_str = str(lbl)
        groups.append({
            "entity_type": "supplier_source_type",
            "entity_label": lbl_str,
            "related_model": "parties.Supplier",
            "filter_key": "supplier_source_type",
            "filter_value": str(val),
            "target_query": "suppliers_detail",
            "aliases": [lbl_str, lbl_str.replace(" الغلاني", "").strip()],
        })

    for val, lbl in CustomerSegment.choices:
        lbl_str = str(lbl)
        groups.append({
            "entity_type": "customer_segment",
            "entity_label": lbl_str,
            "related_model": "parties.Customer",
            "filter_key": "customer_segment",
            "filter_value": str(val),
            "target_query": "customers_summary",
            "aliases": [lbl_str],
        })

    for val, lbl in FactoryCostGroup.choices:
        lbl_str = str(lbl)
        groups.append({
            "entity_type": "cost_group",
            "entity_label": lbl_str,
            "related_model": "core.FactoryCostEntry",
            "filter_key": "cost_group_filter",
            "filter_value": str(val),
            "target_query": "costs_summary",
            "aliases": [lbl_str],
        })

    for val, lbl in StockLotStatus.choices:
        lbl_str = str(lbl)
        groups.append({
            "entity_type": "stock_lot_status",
            "entity_label": lbl_str,
            "related_model": "inventory.StockLot",
            "filter_key": "lot_status",
            "filter_value": str(val),
            "target_query": "inventory_summary",
            "aliases": [lbl_str, str(val)],
        })

    for val, lbl in ProductionBatchStatus.choices:
        lbl_str = str(lbl)
        groups.append({
            "entity_type": "production_batch_status",
            "entity_label": lbl_str,
            "related_model": "inventory.ProductionBatch",
            "filter_key": "prod_status_filter",
            "filter_value": str(val),
            "target_query": "production_summary",
            "aliases": [lbl_str, str(val)],
        })

    return groups


def resolve_against_live_choices(norm: str, entities: dict) -> dict | None:
    """Fallback entity resolver using ACTUAL Django TextChoices labels (never hardcoded per phrase)."""
    if not norm:
        return None
    tokens = set(norm.split())
    best = None
    best_score = 0

    for grp in _get_live_choice_groups():
        sc = 0
        for alias in grp.get("aliases", ()):
            an = normalize_text(alias)
            if not an or len(an) < 3:
                continue
            if an in norm:
                sc += 12 + len(an)
            else:
                atoks = {t for t in an.split() if len(t) >= 3 and t not in ("من", "في", "عن", "ال")}
                overlap = tokens & atoks
                if len(overlap) >= 2:
                    sc += len(overlap) * 6
        if sc > best_score:
            best_score = sc
            best = grp

    if best and best_score >= 12:
        entities[best["filter_key"]] = best["filter_value"]
        return {"query_key": best["target_query"], "intent": "DB_QUERY", "resolved_entity": best["entity_label"]}
    return None
