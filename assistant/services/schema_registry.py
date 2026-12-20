"""Automatic Django Schema Introspection & Relationship Graph for FishFactory AI.

Inspects all installed FishFactory Django models live via `django.apps.apps.get_models()`,
extracts fields, choices, constraints, forward/reverse relationships, builds a bidirectional
BFS shortest-path relationship graph, and persists versioned snapshots to detect schema drift.
"""

from __future__ import annotations

import hashlib
import json
from collections import deque
from functools import lru_cache
from pathlib import Path

from django.apps import apps
from django.db import models

BUSINESS_APPS = frozenset({
    "accounts",
    "catalog",
    "core",
    "hr",
    "inventory",
    "parties",
    "receiving",
    "sales",
    "assistant",
})

SENSITIVE_MODELS = frozenset({
    "accounts.AppUser",
    "core.LiveUserSession",
    "core.UserActivityLog",
    "assistant.ChatConversation",
    "assistant.ChatMessage",
    "assistant.AnswerFeedback",
    "assistant.FailedInteractionLog",
})

SNAPSHOT_PATH = Path(__file__).resolve().parent.parent / "knowledge" / "schema_snapshot.json"


def _field_type_name(field) -> str:
    return field.__class__.__name__


def introspect_schema() -> dict:
    """Introspect every FishFactory model, field, constraint, and forward/reverse relation."""
    entities: dict[str, dict] = {}
    edges: dict[str, list[dict]] = {}
    total_fields = 0
    total_rels = 0

    for model in apps.get_models():
        app_label = model._meta.app_label
        if app_label not in BUSINESS_APPS:
            continue
        label = f"{app_label}.{model.__name__}"
        opts = model._meta

        fields_info: list[dict] = []
        forward_rels: list[dict] = []
        reverse_rels: list[dict] = []
        edges.setdefault(label, [])

        for f in opts.get_fields():
            if f.auto_created and not f.concrete:
                # Reverse relation
                related = f.related_model
                if related and related._meta.app_label in BUSINESS_APPS:
                    tgt_label = f"{related._meta.app_label}.{related.__name__}"
                    accessor = f.get_accessor_name()
                    rel_kind = (
                        "reverse_o2o" if f.one_to_one
                        else ("reverse_m2m" if f.many_to_many else "reverse_fk")
                    )
                    reverse_rels.append({
                        "accessor": accessor,
                        "related_model": tgt_label,
                        "rel_type": rel_kind,
                    })
                    edges[label].append({
                        "via": accessor,
                        "target": tgt_label,
                        "rel_type": rel_kind,
                        "forward": False,
                    })
                continue

            if not f.concrete:
                continue

            total_fields += 1
            choices = None
            if getattr(f, "choices", None):
                choices = [{"value": str(k), "label": str(v)} for k, v in f.choices]

            f_entry = {
                "name": f.name,
                "type": _field_type_name(f),
                "verbose_name": str(getattr(f, "verbose_name", f.name)),
                "null": bool(getattr(f, "null", False)),
                "blank": bool(getattr(f, "blank", False)),
                "primary_key": bool(getattr(f, "primary_key", False)),
                "unique": bool(getattr(f, "unique", False)),
            }
            if choices:
                f_entry["choices"] = choices

            if isinstance(f, (models.ForeignKey, models.OneToOneField, models.ManyToManyField)):
                related = f.related_model
                if related and related._meta.app_label in BUSINESS_APPS:
                    tgt_label = f"{related._meta.app_label}.{related.__name__}"
                    rel_kind = (
                        "o2o" if isinstance(f, models.OneToOneField)
                        else ("m2m" if isinstance(f, models.ManyToManyField) else "fk")
                    )
                    f_entry["related_model"] = tgt_label
                    f_entry["rel_type"] = rel_kind
                    forward_rels.append({
                        "field": f.name,
                        "related_model": tgt_label,
                        "rel_type": rel_kind,
                    })
                    edges[label].append({
                        "via": f.name,
                        "target": tgt_label,
                        "rel_type": rel_kind,
                        "forward": True,
                    })
                    total_rels += 1

            fields_info.append(f_entry)

        constraints = [c.name for c in getattr(opts, "constraints", ())]
        indexes = [i.name for i in getattr(opts, "indexes", ())]

        entities[label] = {
            "label": label,
            "app_label": app_label,
            "model_name": model.__name__,
            "db_table": opts.db_table,
            "verbose_name": str(opts.verbose_name),
            "verbose_name_plural": str(opts.verbose_name_plural),
            "sensitive": label in SENSITIVE_MODELS,
            "fields": fields_info,
            "forward_relations": forward_rels,
            "reverse_relations": reverse_rels,
            "constraints": constraints,
            "indexes": indexes,
        }

    # Canonical deterministic fingerprint for schema drift detection
    fp_payload = {
        k: sorted(f["name"] for f in v["fields"])
        for k, v in sorted(entities.items())
    }
    fingerprint = hashlib.sha256(json.dumps(fp_payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]

    return {
        "fingerprint": fingerprint,
        "stats": {
            "models_count": len(entities),
            "fields_count": total_fields,
            "forward_relations_count": total_rels,
        },
        "entities": entities,
        "graph": edges,
    }


@lru_cache(maxsize=1)
def get_live_schema() -> dict:
    return introspect_schema()


def find_relationship_path(source_label: str, target_label: str, *, max_hops: int = 5) -> list[dict] | None:
    """Find the shortest valid ORM relationship path between two FishFactory models using BFS.

    Prefers forward FK/O2O joins (clean select_related) over reverse joins when lengths tie.
    """
    if source_label == target_label:
        return []
    schema = get_live_schema()
    graph = schema.get("graph") or {}
    if source_label not in graph or target_label not in graph:
        return None

    queue: deque[tuple[str, list[dict]]] = deque([(source_label, [])])
    visited = {source_label}

    while queue:
        cur, path = queue.popleft()
        if len(path) >= max_hops:
            continue
        neighbors = sorted(graph.get(cur, ()), key=lambda e: (0 if e["forward"] else 1, e["via"]))
        for edge in neighbors:
            nxt = edge["target"]
            if nxt in visited:
                continue
            new_path = path + [{"from": cur, "via": edge["via"], "to": nxt, "forward": edge["forward"], "rel_type": edge["rel_type"]}]
            if nxt == target_label:
                return new_path
            visited.add(nxt)
            queue.append((nxt, new_path))
    return None


def diff_schemas(old_snap: dict | None, new_snap: dict) -> dict:
    """Compute added/removed models and fields between two schema snapshots."""
    if not old_snap:
        return {
            "changed": True,
            "added_models": sorted(new_snap["entities"].keys()),
            "removed_models": [],
            "added_fields": {},
            "removed_fields": {},
        }
    old_e = old_snap.get("entities") or {}
    new_e = new_snap.get("entities") or {}
    old_keys = set(old_e.keys())
    new_keys = set(new_e.keys())
    added_models = sorted(new_keys - old_keys)
    removed_models = sorted(old_keys - new_keys)
    added_fields: dict[str, list[str]] = {}
    removed_fields: dict[str, list[str]] = {}
    for k in sorted(old_keys & new_keys):
        of = {f["name"] for f in old_e[k].get("fields", ())}
        nf = {f["name"] for f in new_e[k].get("fields", ())}
        if nf - of:
            added_fields[k] = sorted(nf - of)
        if of - nf:
            removed_fields[k] = sorted(of - nf)
    changed = bool(added_models or removed_models or added_fields or removed_fields)
    return {
        "changed": changed,
        "added_models": added_models,
        "removed_models": removed_models,
        "added_fields": added_fields,
        "removed_fields": removed_fields,
    }


def save_schema_snapshot(snapshot: dict | None = None) -> dict:
    snap = snapshot or introspect_schema()
    old_snap = None
    if SNAPSHOT_PATH.exists():
        try:
            old_snap = json.loads(SNAPSHOT_PATH.read_text("utf-8"))
        except (ValueError, OSError):
            old_snap = None
    diff = diff_schemas(old_snap, snap)
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    get_live_schema.cache_clear()
    return {"snapshot": snap, "diff": diff}
