"""Configurable, free-first AI provider layer for FishFactory Chat Assistant.

Default provider: `local`
- 100% permanently free, offline, no API keys, no paid tokens.
- Uses semantic Entity x Operation NLU + read-only Django ORM facts + verified Knowledge Base.

Optional provider: `ollama`
- 100% free local open-weights LLM (e.g. qwen2.5:7b, llama3.2:3b).
- Can select from APPROVED_TOOLS (never raw SQL, never direct DB access) and rephrase verified facts.
- Falls back gracefully to `local` if Ollama is unreachable or times out.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from django.conf import settings

from assistant.services.taxonomy import APPROVED_TOOLS

_OLLAMA_HEALTH_CACHE: dict[str, object] = {"ts": 0.0, "ok": False}


def get_active_provider() -> str:
    return (getattr(settings, "AI_ASSISTANT_PROVIDER", "local") or "local").strip().lower()


def _ollama_base_url() -> str:
    chat_url = getattr(settings, "AI_ASSISTANT_OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
    return chat_url.replace("/api/chat", "").rstrip("/")


def is_ollama_available(max_age: float = 30.0) -> bool:
    """Fast cached health check so stopped Ollama never slows down chat."""
    if get_active_provider() != "ollama":
        return False
    now = time.monotonic()
    if now - float(_OLLAMA_HEALTH_CACHE["ts"]) < max_age:
        return bool(_OLLAMA_HEALTH_CACHE["ok"])
    ok = False
    try:
        req = urllib.request.Request(f"{_ollama_base_url()}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            ok = resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        ok = False
    _OLLAMA_HEALTH_CACHE["ts"] = now
    _OLLAMA_HEALTH_CACHE["ok"] = ok
    return ok


def get_provider_label() -> str:
    p = get_active_provider()
    if p == "ollama":
        return f"Ollama Local ({getattr(settings, 'AI_ASSISTANT_MODEL', 'qwen2.5:3b')})"
    if p == "openai_compatible":
        return f"Custom Provider ({getattr(settings, 'AI_ASSISTANT_MODEL', 'configured')})"
    return "Local Free Engine (Semantic NLU)"


def reason_with_ollama(
    user_message: str,
    *,
    history: list[dict] | None = None,
    prev_context: dict | None = None,
    lang: str = "ar",
) -> dict | None:
    """Ask local Ollama to interpret ambiguous/casual messages safely.

    Returns a validated dict:
    - {"mode": "tool", "tool": "<approved_tool_key>"}
    - {"mode": "clarify", "reply": "<single short question>"}
    - {"mode": "chat", "reply": "<friendly conversational reply without inventing numbers>"}
    or None if Ollama is disabled/unavailable.
    """
    if get_active_provider() != "ollama" or not is_ollama_available():
        return None
    url = getattr(settings, "AI_ASSISTANT_OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
    model = getattr(settings, "AI_ASSISTANT_MODEL", "qwen2.5:3b")
    timeout = int(getattr(settings, "AI_ASSISTANT_TIMEOUT", 12))

    tool_list = "\n".join(f"- {k}: {v}" for k, v in APPROVED_TOOLS.items())
    topic = (prev_context or {}).get("topic") or "none"
    lang_hint = "English" if lang == "en" else "natural Egyptian Arabic (عامية مصرية لطيفة ومختصرة)"

    kb_context = ""
    try:
        from assistant.services.knowledge_retriever import format_knowledge_for_prompt, retrieve_relevant_knowledge
        kb_context = format_knowledge_for_prompt(retrieve_relevant_knowledge(user_message, top_k=2))
    except Exception:
        kb_context = ""

    kb_block = f"\nVerified FishFactory domain rules:\n{kb_context}\n" if kb_context else ""
    system_prompt = (
        f"You are a warm, smart FishFactory ERP colleague replying in {lang_hint}.\n"
        f"Current conversation topic: {topic}\n"
        f"{kb_block}"
        "Decide the best JSON response:\n"
        '1. If the user is asking for real factory data, pick ONE approved tool: {"mode":"tool","tool":"<tool_name>"}\n'
        '2. If genuinely ambiguous, ask ONE short question: {"mode":"clarify","reply":"<one short question>"}\n'
        '3. If casual chat / general explanation, reply naturally: {"mode":"chat","reply":"<short friendly reply>"}\n'
        "STRICT RULES: Never invent numbers, dates, records, or URLs. Never output SQL. "
        "Never claim you created, edited, or deleted any record.\n\nApproved tools:\n" + tool_list
    )
    conv_msgs = [{"role": "system", "content": system_prompt}]
    for h in (history or [])[-4:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            conv_msgs.append({"role": h["role"], "content": str(h["content"])[:220]})
    conv_msgs.append({"role": "user", "content": user_message})

    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "keep_alive": "15m",
        "options": {"num_predict": 120, "temperature": 0.2, "num_ctx": 1024},
        "messages": conv_msgs,
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            content = ((data.get("message") or {}).get("content") or "").strip()
            parsed = json.loads(content)
            mode = parsed.get("mode")
            if mode == "tool" and parsed.get("tool") in APPROVED_TOOLS:
                return {"mode": "tool", "tool": parsed["tool"]}
            if mode in ("clarify", "chat") and isinstance(parsed.get("reply"), str) and parsed["reply"].strip():
                return {"mode": mode, "reply": parsed["reply"].strip()}
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
        return None
    return None


def select_tool_with_ollama(user_message: str) -> str | None:
    """Optionally ask a local Ollama model to pick ONE approved read-only tool key."""
    if get_active_provider() != "ollama" or not is_ollama_available():
        return None
    res = reason_with_ollama(user_message)
    if res and res.get("mode") == "tool":
        return res["tool"]
    return None


def synthesize_response(
    *,
    user_message: str,
    draft_answer: str,
    facts: dict | None,
    lang: str,
    intent: str,
    history: list[dict] | None = None,
) -> tuple[str, str]:
    """Return (final_text, provider_used).

    CRITICAL ACCURACY RULE:
    Never pass verified numeric/financial database facts through a small local LLM
    for rewriting — 3B models frequently drop trailing zeros or corrupt decimals
    (e.g. 2,180.000 -> 2,18). Always return verified Django ORM answers verbatim
    for instant, 100% exact numeric accuracy.
    """
    provider = get_active_provider()
    if (
        provider == "local"
        or bool(facts)
        or intent in (
            "DB_QUERY",
            "FEATURE_VERIFICATION",
            "MISSING_FEATURE",
            "PERMISSION_INFO",
            "CLARIFICATION",
            "CREATE_ACTION",
            "UPDATE_ACTION",
            "DELETE_ACTION",
            "NAVIGATION_REQUEST",
        )
        or intent.startswith("ACTION_")
    ):
        return draft_answer, "local (verified exact)"

    system_prompt = (
        "You are a friendly, knowledgeable FishFactory colleague chatting naturally in Egyptian Arabic "
        "(or English if the user wrote English). Keep replies concise, warm, and human — never robotic. "
        "STRICT RULES: Only use the verified facts below. Never invent numbers, dates, records, or URLs. "
        "Never claim write actions succeeded. Keep every exact number unchanged."
    )
    conv_msgs = [{"role": "system", "content": system_prompt}]
    for h in (history or [])[-2:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            conv_msgs.append({"role": h["role"], "content": str(h["content"])[:220]})
    conv_msgs.append({"role": "user", "content": f"Question: {user_message}\n\nVerified facts & draft:\n{draft_answer}"})

    if provider == "ollama":
        url = getattr(settings, "AI_ASSISTANT_OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
        model = getattr(settings, "AI_ASSISTANT_MODEL", "qwen2.5:7b")
        timeout = int(getattr(settings, "AI_ASSISTANT_TIMEOUT", 12))
        payload = {
            "model": model,
            "stream": False,
            "keep_alive": "15m",
            "options": {"num_predict": 160, "temperature": 0.25, "num_ctx": 1024},
            "messages": conv_msgs,
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                content = ((data.get("message") or {}).get("content") or "").strip()
                if content:
                    return content, f"ollama:{model}"
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
            return draft_answer, "local (ollama fallback)"

    if provider == "openai_compatible":
        base_url = (getattr(settings, "AI_ASSISTANT_BASE_URL", "") or "").rstrip("/")
        api_key = getattr(settings, "AI_ASSISTANT_API_KEY", "") or ""
        model = getattr(settings, "AI_ASSISTANT_MODEL", "") or ""
        timeout = int(getattr(settings, "AI_ASSISTANT_TIMEOUT", 15))
        if base_url and model:
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Question: {user_message}\n\nVerified answer & numbers:\n{draft_answer}"},
                ],
                "temperature": 0.1,
            }
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            try:
                req = urllib.request.Request(
                    f"{base_url}/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    content = (data["choices"][0]["message"]["content"] or "").strip()
                    if content:
                        return content, f"openai_compatible:{model}"
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError, OSError):
                return draft_answer, "local (provider fallback)"

    return draft_answer, "local"
