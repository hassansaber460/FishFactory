"""Lightweight offline knowledge retriever over FishFactory's structured domain KB.

Selects ONLY the top-K relevant domain entries (terminology distinctions + verified business rules)
for a user message so local Ollama prompts stay small, fast, and strictly grounded.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from assistant.services.nlu import normalize_text

_KB_PATH = Path(__file__).resolve().parent.parent / "knowledge" / "domain_kb.json"


@lru_cache(maxsize=1)
def load_domain_kb() -> dict:
    if not _KB_PATH.exists():
        return {"domains": []}
    with _KB_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def retrieve_relevant_knowledge(query: str, *, top_k: int = 2) -> list[dict]:
    """Return up to `top_k` domain entries matching the normalized query."""
    norm = normalize_text(query or "")
    if not norm:
        return []
    tokens = set(norm.split())
    kb = load_domain_kb()
    scored: list[tuple[int, dict]] = []

    for dom in kb.get("domains", []):
        score = 0
        for kw in dom.get("keywords", ()):
            kw_n = normalize_text(kw)
            if not kw_n:
                continue
            if " " in kw_n:
                if kw_n in norm:
                    score += 8
            elif kw_n in tokens:
                score += 5
            elif len(kw_n) >= 4 and kw_n in norm:
                score += 2
        if score > 0:
            scored.append((score, dom))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [d for _s, d in scored[:top_k]]


def format_knowledge_for_prompt(entries: list[dict], *, max_chars: int = 900) -> str:
    """Render concise verified domain facts for LLM grounding."""
    if not entries:
        return ""
    blocks: list[str] = []
    for e in entries:
        parts = [f"[{e.get('id')}] {e.get('title_en') or e.get('title_ar')}"]
        for t in (e.get("terminology_distinctions") or [])[:2]:
            parts.append(f"- {t}")
        for r in (e.get("business_rules") or [])[:2]:
            parts.append(f"- Rule: {r}")
        blocks.append("\n".join(parts))
    out = "\n\n".join(blocks)
    return out[:max_chars]
