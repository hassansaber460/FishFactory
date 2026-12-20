"""Intelligent Multi-Table Query Planner & Safe Django ORM Executor for FishFactory AI.

How it answers previously unprogrammed questions:
1. Identifies all mentioned business models from `MODEL_SEMANTICS` aliases.
2. Uses BFS (`schema_registry.find_relationship_path`) to discover shortest valid ORM join paths.
3. Validates every model, field, join hop, and user permission before touching the DB.
4. Executes strictly READ-ONLY Django ORM queries (no raw SQL, hard row limit <= 25).
5. Formats the result as a clean table with explicit join-path transparency.
"""

from __future__ import annotations

from django.apps import apps

from assistant.services.nlu import normalize_text
from assistant.services.sanitizer import sanitize_db_text
from assistant.services.schema_registry import (
    SENSITIVE_MODELS,
    find_relationship_path,
    get_live_schema,
)
from assistant.services.semantic_layer import MODEL_SEMANTICS


def _score_semantic_models(norm: str) -> list[tuple[str, int]]:
    tokens = set(norm.split())
    scored: list[tuple[str, int]] = []
    for label, meta in MODEL_SEMANTICS.items():
        sc = 0
        for alias in meta.get("aliases", ()):
            an = normalize_text(alias)
            if not an:
                continue
            if " " in an:
                if an in norm:
                    sc += 10 + len(an)
            elif an in tokens:
                sc += 6
            elif len(an) >= 4 and an in norm:
                sc += 2
        if sc > 0:
            scored.append((label, sc))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored


def build_query_plan(raw_text: str, user) -> dict | None:
    """Build and validate a structured multi-table QueryPlan from a natural-language question."""
    norm = normalize_text(raw_text or "")
    if not norm:
        return None
    matched = _score_semantic_models(norm)
    if not matched:
        return None

    schema = get_live_schema()
    entities = schema["entities"]
    root_label = matched[0][0]
    target_labels = [lbl for lbl, _sc in matched[1:4]]

    if root_label not in entities:
        return None

    # Enforce permissions before planning
    for lbl in [root_label] + target_labels:
        if lbl in SENSITIVE_MODELS and not getattr(user, "is_superuser", False):
            return {
                "valid": False,
                "reason": "permission_denied",
                "blocked_model": lbl,
            }

    join_paths: list[dict] = []
    select_related_paths: list[str] = []
    for tgt in target_labels:
        path = find_relationship_path(root_label, tgt, max_hops=4)
        if path:
            join_paths.append({"target": tgt, "hops": path})
            if all(h["forward"] and h["rel_type"] in ("fk", "o2o") for h in path):
                orm_path = "__".join(h["via"] for h in path)
                if orm_path and orm_path not in select_related_paths:
                    select_related_paths.append(orm_path)

    valid_field_names = {f["name"] for f in entities[root_label]["fields"]}
    display_fields = [
        fn for fn in MODEL_SEMANTICS.get(root_label, {}).get("display_fields", [])
        if fn in valid_field_names
    ]
    if not display_fields:
        display_fields = [f["name"] for f in entities[root_label]["fields"][:4]]

    return {
        "valid": True,
        "root_model": root_label,
        "target_models": target_labels,
        "join_paths": join_paths,
        "select_related": select_related_paths,
        "display_fields": display_fields,
        "limit": 15,
        "read_only": True,
    }


def _safe_field_str(obj, field_name: str) -> str:
    val = getattr(obj, field_name, None)
    if val is None:
        return "—"
    display_fn = getattr(obj, f"get_{field_name}_display", None)
    if callable(display_fn):
        try:
            return sanitize_db_text(str(display_fn()))
        except Exception:
            pass
    return sanitize_db_text(str(val))[:60]


def execute_query_plan(plan: dict, lang: str = "ar") -> dict:
    """Execute a validated read-only QueryPlan using Django ORM only."""
    if not plan.get("valid"):
        if plan.get("reason") == "permission_denied":
            return {
                "answer": (
                    "البيانات المطلوبة محمية بصلاحية المشرف العام فقط."
                    if lang == "ar"
                    else "The requested data is restricted to Superuser accounts."
                ),
                "calculation_notes": f"Blocked sensitive model: {plan.get('blocked_model')}",
                "facts": {"status": "permission_denied"},
                "context_update": {},
            }
        return {"answer": "", "calculation_notes": "", "facts": {}, "context_update": {}}

    root_label = plan["root_model"]
    app_label, model_name = root_label.split(".", 1)
    model_cls = apps.get_model(app_label, model_name)

    qs = model_cls.objects.all()
    if plan.get("select_related"):
        qs = qs.select_related(*plan["select_related"])
    total_cnt = qs.count()
    rows = list(qs.order_by("-pk")[: plan.get("limit", 15)])

    fields = plan["display_fields"]
    headers = [str(model_cls._meta.get_field(fn).verbose_name) for fn in fields]
    md_rows = [
        "| " + " | ".join(_safe_field_str(r, fn) for fn in fields) + " |"
        for r in rows
    ]

    path_notes = []
    for jp in plan.get("join_paths", ()):
        chain = " → ".join(f"{h['via']} ({h['to'].split('.')[-1]})" for h in jp["hops"])
        path_notes.append(f"{root_label.split('.')[-1]} → {chain}")
    rel_note = ("\n**مسار الربط المكتشف تلقائياً:** `" + " | ".join(path_notes) + "`") if path_notes else ""

    if not rows:
        text = (
            f"لا توجد سجلات حالياً في **{model_cls._meta.verbose_name_plural}**."
            if lang == "ar"
            else f"No records currently exist in **{model_cls._meta.verbose_name_plural}**."
        )
    else:
        hdr = "| " + " | ".join(headers) + " |\n| " + " | ".join("---" for _ in headers) + " |"
        text = (
            f"عرض **{len(rows)}** من أصل **{total_cnt}** سجل في **{model_cls._meta.verbose_name_plural}**"
            + (f" (مربوط مع: {', '.join(plan['target_models'])})" if plan["target_models"] else "")
            + f":{rel_note}\n\n{hdr}\n"
            + "\n".join(md_rows)
        )

    return {
        "answer": text,
        "calculation_notes": f"Dynamic BFS QueryPlan on `{root_label}` (joins: {', '.join(path_notes) or 'none'}).",
        "facts": {"root_model": root_label, "total_count": total_cnt, "returned": len(rows)},
        "context_update": {"topic": f"model:{root_label}"},
    }


def plan_and_execute_semantic_query(raw_text: str, user, lang: str = "ar") -> dict | None:
    plan = build_query_plan(raw_text, user)
    if not plan:
        return None
    if not plan.get("valid"):
        return execute_query_plan(plan, lang=lang)
    # Only fire automatically for multi-table plans (2+ models) so simple queries keep specialized tools
    if len(plan.get("target_models") or ()) >= 1 and plan.get("join_paths"):
        return execute_query_plan(plan, lang=lang)
    return None
