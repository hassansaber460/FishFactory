"""Synchronize FishFactory AI's live Django schema snapshot and report semantic coverage.

Usage:
    python manage.py sync_ai_schema
    python manage.py sync_ai_schema --json
"""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from assistant.services.schema_registry import save_schema_snapshot
from assistant.services.semantic_layer import get_semantic_coverage_report


class Command(BaseCommand):
    help = "Introspect all FishFactory Django models/relations, update schema_snapshot.json, and report coverage."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", help="Output JSON report.")

    def handle(self, *args, **options):
        result = save_schema_snapshot()
        snap = result["snapshot"]
        diff = result["diff"]
        cov = get_semantic_coverage_report()
        payload = {
            "fingerprint": snap["fingerprint"],
            "stats": snap["stats"],
            "diff": diff,
            "covered_models_count": cov["covered_count"],
            "missing_semantics_count": len(cov["missing_semantics"]),
            "outdated_semantics": cov["outdated_semantics"],
        }
        if options.get("json"):
            self.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2))
            return

        self.stdout.write(
            f"Schema snapshot synced! fingerprint={snap['fingerprint']}\n"
            f"Models: {snap['stats']['models_count']} | Fields: {snap['stats']['fields_count']} | "
            f"Forward relations: {snap['stats']['forward_relations_count']}\n"
            f"Schema changed: {diff['changed']} (added={len(diff['added_models'])}, removed={len(diff['removed_models'])})\n"
            f"Semantic layer covered: {cov['covered_count']} | Missing descriptions: {len(cov['missing_semantics'])}\n"
            f"Outdated semantic entries: {len(cov['outdated_semantics'])}"
        )
