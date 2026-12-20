"""Management command to evaluate FishFactory AI against its versioned JSONL datasets.

Read-only: does NOT mutate business tables or send real notifications.
Usage:
    python manage.py evaluate_assistant
    python manage.py evaluate_assistant --json
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from django.core.management.base import BaseCommand

from assistant.services.actions import _detect_report_category, detect_action
from assistant.services.conversation import detect_contextual_followup, handle_casual_conversation
from assistant.services.intent import classify_intent
from assistant.services.nlu import analyze_message
from assistant.services.sanitizer import sanitize_user_message


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _predict_single(utterance: str, prev_ctx: dict | None = None) -> dict:
    san = sanitize_user_message(utterance)
    if san["flagged_injection"]:
        return {"intent": "SECURITY_BLOCK", "tool": None, "report_category": None}

    nlu = analyze_message(san["text"], prev_context=prev_ctx or {})
    casual = handle_casual_conversation(nlu["norm"], nlu["lang"])
    if casual:
        return {"intent": "CONVERSATION", "tool": None, "report_category": None}

    followup = detect_contextual_followup(nlu, prev_ctx or {})
    if followup:
        return {"intent": followup["intent"], "tool": followup["query_key"], "report_category": None}

    action_key = detect_action(san["text"], nlu["norm"])
    if action_key:
        cat, _ar, _en = _detect_report_category(nlu["norm"])
        return {
            "intent": f"ACTION_{action_key}",
            "tool": "quick_invoice_lookup" if action_key == "QUICK_INVOICE" else None,
            "report_category": cat if "REPORT" in action_key else None,
        }

    dummy_user = SimpleNamespace(is_superuser=False, is_authenticated=True, pk=0)
    cls = classify_intent(nlu, prev_ctx or {}, dummy_user)
    return {
        "intent": cls.get("intent"),
        "tool": cls.get("query_key") or cls.get("entity"),
        "report_category": None,
        "pending_topic": (cls.get("pending_clarification") or {}).get("topic"),
    }


class Command(BaseCommand):
    help = "Evaluate FishFactory AI NLU, intent routing, report selection, and regression datasets (read-only)."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", help="Output structured JSON report.")

    def handle(self, *args, **options):
        base = Path(__file__).resolve().parent.parent.parent / "datasets"
        train_rows = _load_jsonl(base / "training_dataset_v1.jsonl")
        reg_rows = _load_jsonl(base / "evaluation_regression_v1.jsonl")

        passed = 0
        failed = []
        by_domain: dict[str, dict[str, int]] = {}

        for row in train_rows:
            pred = _predict_single(row["utterance"])
            ok = pred["intent"] == row.get("expected_intent")
            if "expected_report_category" in row and ok:
                ok = pred["report_category"] == row["expected_report_category"]
            dom = row.get("domain", "other")
            by_domain.setdefault(dom, {"pass": 0, "total": 0})
            by_domain[dom]["total"] += 1
            if ok:
                passed += 1
                by_domain[dom]["pass"] += 1
            else:
                failed.append({"id": row["id"], "utterance": row["utterance"], "expected": row, "predicted": pred})

        reg_passed = 0
        reg_failed = []
        for row in reg_rows:
            pred = _predict_single(row["utterance"])
            ok = True
            if row.get("expected_intent") and pred["intent"] != row["expected_intent"]:
                ok = False
            if row.get("must_not_intent") and pred["intent"] == row["must_not_intent"]:
                ok = False
            if row.get("expected_report_category") and pred["report_category"] != row["expected_report_category"]:
                ok = False
            if row.get("must_not_report_category") and pred["report_category"] == row["must_not_report_category"]:
                ok = False
            if ok:
                reg_passed += 1
            else:
                reg_failed.append({"id": row["id"], "rule": row.get("rule"), "predicted": pred})

        summary = {
            "training_total": len(train_rows),
            "training_passed": passed,
            "training_accuracy_pct": round((passed / len(train_rows)) * 100, 1) if train_rows else 0.0,
            "regression_total": len(reg_rows),
            "regression_passed": reg_passed,
            "by_domain": by_domain,
            "failed_samples": failed[:25],
            "regression_failures": reg_failed,
        }

        if options.get("json"):
            self.stdout.write(json.dumps(summary, ensure_ascii=False, indent=2))
            return

        self.stdout.write(
            f"Training dataset: {passed}/{len(train_rows)} ({summary['training_accuracy_pct']}%)\n"
            f"Regression suite: {reg_passed}/{len(reg_rows)}\n"
        )
        for dom, st in sorted(by_domain.items()):
            self.stdout.write(f"  - {dom}: {st['pass']}/{st['total']}")
        if reg_failed:
            self.stdout.write("\nRegression failures:")
            for rf in reg_failed:
                self.stdout.write(f"  ! {rf['id']}: {rf['rule']} -> {rf['predicted']}")
