"""End-to-end 6-stage orchestrator for FishFactory AI Chat Assistant."""

from __future__ import annotations

from django.utils import timezone

from assistant.models import ChatConversation, ChatMessage, ChatRole, FailedInteractionCategory, FailedInteractionLog
from assistant.services.actions import detect_action, execute_action, execute_resolved_report_action
from assistant.services.ambiguity import execute_feature_check, resolve_pending_clarification
from assistant.services.conversation import (
    detect_contextual_followup,
    handle_casual_conversation,
    suggest_one_followup,
)
from assistant.services.db_queries import run_db_query
from assistant.services.intent import classify_intent
from assistant.services.knowledge_base import render_guide_response, render_missing_feature_response
from assistant.services.nlu import analyze_message
from assistant.services.providers import reason_with_ollama, synthesize_response
from assistant.services.sanitizer import sanitize_user_message
from assistant.services.workflow_map import build_workflow_response


def process_chat_message(conversation: ChatConversation, raw_text: str, user) -> ChatMessage:
    """Process one user message strictly read-only, persist both messages, and update context."""
    # 1. Sanitize & guardrails
    san = sanitize_user_message(raw_text)
    if san["empty"]:
        raise ValueError("يرجى كتابة سؤال أولاً.")

    clean_text = san["text"]
    now_str = timezone.localtime().strftime("%Y-%m-%d %H:%M")

    # Persist user message
    ChatMessage.objects.create(
        conversation=conversation,
        role=ChatRole.USER,
        content=clean_text,
    )

    # Auto-title new conversations from first user message
    if conversation.title == "محادثة جديدة":
        conversation.title = clean_text[:60]

    prev_ctx = dict(conversation.context_json or {})
    # Auto-expire stale context after 60 minutes of inactivity (prevents old topics bleeding into new sessions)
    last_ts_raw = prev_ctx.get("last_updated_at")
    if last_ts_raw:
        try:
            from datetime import datetime as _dt
            age_secs = (timezone.now() - _dt.fromisoformat(last_ts_raw)).total_seconds()
            if age_secs > 3600:
                prev_ctx = {}
        except (TypeError, ValueError):
            prev_ctx = {}

    # 2. NLU + context resolution
    nlu = analyze_message(clean_text, prev_context=prev_ctx)
    lang = nlu["lang"]

    calc_notes = ""
    facts: dict = {}
    context_update: dict = {}

    pending_to_save = None
    clarification_note = None

    if san["flagged_injection"]:
        intent_name = "SECURITY_BLOCK"
        if lang == "en":
            draft = (
                "For security reasons, I cannot execute raw SQL, reveal passwords/secrets, "
                "or bypass FishFactory system rules. Please ask a normal business data or usage question."
            )
        else:
            draft = (
                "لأسباب أمنية، لا يمكنني تنفيذ أوامر SQL مباشرة أو عرض كلمات المرور/الأسرار "
                "أو تجاوز قواعد نظام FishFactory. يمكنك طرح سؤال طبيعي عن بيانات المصنع أو طريقة الاستخدام."
            )
    else:
        # 2.1 Casual conversation & natural small talk (Egyptian Arabic / English)
        casual = handle_casual_conversation(nlu["norm"], lang)
        if casual:
            intent_name = "CONVERSATION"
            draft = casual
        else:
            # 2.2 Check if user is replying to a PENDING CLARIFICATION question
            resolved_opt = resolve_pending_clarification(nlu, prev_ctx.get("pending_clarification"))
            if (
                not resolved_opt
                and (prev_ctx.get("pending_clarification") or {}).get("topic") == "price_scope_disambiguation"
                and nlu["entities"].get("species_id")
                and prev_ctx.get("price_type")
            ):
                resolved_opt = {
                    "id": "specific_species",
                    "action_type": "price_action",
                    "target": prev_ctx["price_type"],
                    "payload": {
                        "price_type": prev_ctx["price_type"],
                        "species_id": nlu["entities"]["species_id"],
                        "species_name": nlu["entities"]["species_name"],
                    },
                }
            if resolved_opt:
                clarification_note = {
                    "question": prev_ctx["pending_clarification"].get("topic"),
                    "chosen": resolved_opt.get("id"),
                }
                if resolved_opt["action_type"] == "feature_check":
                    intent_name = "FEATURE_VERIFICATION"
                    fres = execute_feature_check(resolved_opt["target"], lang=lang)
                    draft = fres["answer"]
                    calc_notes = fres.get("calculation_notes", "")
                    facts = fres.get("facts", {})
                    context_update = fres.get("context_update", {})
                elif resolved_opt["action_type"] == "query":
                    intent_name = "DB_QUERY"
                    qres = run_db_query(resolved_opt["target"], nlu["entities"], lang=lang, user=user)
                    draft = qres["answer"] + suggest_one_followup(resolved_opt["target"], lang)
                    calc_notes = qres.get("calculation_notes", "")
                    facts = qres.get("facts", {})
                    context_update = qres.get("context_update", {})
                elif resolved_opt["action_type"] == "price_action":
                    payload = resolved_opt.get("payload") or {}
                    p_type = payload.get("price_type") or resolved_opt["target"]
                    sp_id = payload.get("species_id") or nlu["entities"].get("species_id")
                    sp_name = payload.get("species_name") or nlu["entities"].get("species_name")
                    if p_type == "all_products" or sp_id:
                        intent_name = "DB_QUERY"
                        q_ent = dict(nlu["entities"])
                        q_ent["price_type"] = payload.get("actual_price_type") or p_type
                        if sp_id:
                            q_ent["species_id"] = sp_id
                            q_ent["species_name"] = sp_name
                        qres = run_db_query("product_prices", q_ent, lang=lang, user=user)
                        draft = qres["answer"]
                        calc_notes = qres.get("calculation_notes", "")
                        facts = qres.get("facts", {})
                        context_update = qres.get("context_update", {})
                        if followup.get("is_correction"):
                            try:
                                FailedInteractionLog.objects.create(
                                    user=user if getattr(user, "is_authenticated", False) else None,
                                    conversation=conversation,
                                    utterance=clean_text,
                                    detected_intent=intent_name,
                                    selected_tool=followup.get("query_key") or "",
                                    failure_category=FailedInteractionCategory.CONTEXT_LOSS,
                                    assistant_reply=draft[:500],
                                    was_corrected=True,
                                    failure_reason="user_correction",
                                )
                            except Exception:
                                pass
                    else:
                        # Second narrow clarification slot: all species vs specific species
                        intent_name = "CLARIFICATION"
                        type_ar = {"selling": "أسعار البيع", "purchase": "أسعار الشراء", "historical": "أسعار البيع التاريخية"}.get(p_type, "الأسعار")
                        type_en = {"selling": "selling prices", "purchase": "purchase prices", "historical": "historical selling prices"}.get(p_type, "prices")
                        draft = (
                            f"هل تريد **{type_ar}** لكل أنواع السمك، ولا نوع معين؟"
                            if lang == "ar"
                            else f"Would you like current **{type_en}** for all fish species, or a specific one?"
                        )
                        pending_to_save = {
                            "topic": "price_scope_disambiguation",
                            "original_message": prev_ctx["pending_clarification"].get("original_message", clean_text),
                            "expected_response_type": "option_selection",
                            "attempts": 0,
                            "max_attempts": 2,
                            "question": draft,
                            "options": [
                                {
                                    "id": "all_products",
                                    "keywords": ("الكل", "كل", "جميع", "كل الانواع", "all", "everything", "all species"),
                                    "action_type": "price_action",
                                    "target": "all_products",
                                    "payload": {"actual_price_type": p_type},
                                    "label_ar": "كل أنواع السمك",
                                    "label_en": "All fish species",
                                },
                            ],
                        }
                        context_update = {"topic": "product_prices", "price_type": p_type}
                elif resolved_opt["action_type"] == "report_action":
                    intent_name = "ACTION_REPORT_RESOLVED"
                    rres = execute_resolved_report_action(
                        resolved_opt["target"],
                        resolved_opt.get("payload") or {},
                        lang=lang,
                        user=user,
                    )
                    draft = rres["answer"]
                    calc_notes = rres.get("calculation_notes", "")
                    facts = rres.get("facts", {})
                    context_update = rres.get("context_update", {})
                    if "pending_clarification" in context_update:
                        pending_to_save = context_update.pop("pending_clarification")
                else:
                    intent_name = "NAVIGATION_REQUEST"
                    draft = build_workflow_response("NAVIGATION_REQUEST", resolved_opt["target"], lang=lang, user=user)
            else:
                # 2.3 Contextual follow-ups & corrections ("اعمل تقرير", "صدره Excel", "طب كام واحد منهم شغال؟", "مش ده اللي أقصده...")
                followup = detect_contextual_followup(nlu, prev_ctx)
                if followup:
                    if followup.get("type") in ("followup_report", "followup_export"):
                        from django.urls import reverse
                        from assistant.models import DynamicReport
                        from assistant.services.dynamic_reports import (
                            build_spec_for_topic,
                            generate_dynamic_report,
                            render_dynamic_report_preview_md,
                        )

                        intent_name = followup["intent"]
                        dyn_rep = None
                        if followup.get("type") == "followup_export" and prev_ctx.get("last_dynamic_report_id"):
                            dyn_rep = DynamicReport.objects.filter(
                                pk=prev_ctx["last_dynamic_report_id"], created_by=user
                            ).first()
                        if dyn_rep is None and followup.get("topic"):
                            spec = build_spec_for_topic(followup["topic"], prev_ctx, lang=lang)
                            if spec:
                                dyn_rep = generate_dynamic_report(spec, clean_text, user)
                        if dyn_rep is not None:
                            view_url = reverse("assistant:dynamic_report_detail", args=[dyn_rep.pk])
                            xlsx_url = reverse("assistant:dynamic_report_export", args=[dyn_rep.pk, "xlsx"])
                            pdf_url = reverse("assistant:dynamic_report_export", args=[dyn_rep.pk, "pdf"])
                            if followup.get("type") == "followup_export":
                                fmt = followup["fmt"]
                                dl_url = pdf_url if fmt == "pdf" else xlsx_url
                                fmt_lbl = "PDF" if fmt == "pdf" else "Excel (XLSX)"
                                draft = (
                                    f"تمام! ده رابط تحميل التقرير **{dyn_rep.title}** بصيغة **{fmt_lbl}**:\n\n"
                                    f"[📥 تحميل {fmt_lbl}]({dl_url})  |  [👁️ عرض التقرير الكامل]({view_url})"
                                    if lang == "ar"
                                    else f"Here's your **{fmt_lbl}** export for **{dyn_rep.title}**:\n\n"
                                         f"[📥 Download {fmt_lbl}]({dl_url})  |  [👁️ View Full Report]({view_url})"
                                )
                            else:
                                req_fmt = followup.get("fmt")
                                preview_md = render_dynamic_report_preview_md(dyn_rep)
                                direct_dl = ""
                                if req_fmt == "xlsx":
                                    direct_dl = f"[📥 تحميل Excel مباشرة]({xlsx_url})  |  "
                                elif req_fmt == "pdf":
                                    direct_dl = f"[📄 تحميل PDF مباشرة]({pdf_url})  |  "
                                draft = (
                                    f"أكيد! عملتلك تقرير ديناميكي بناءً على موضوعنا (**{dyn_rep.title}**):\n\n{preview_md}\n\n"
                                    f"{direct_dl}[👁️ عرض التقرير الكامل]({view_url})  |  [📥 تحميل Excel]({xlsx_url})  |  [📄 تحميل PDF]({pdf_url})"
                                    if lang == "ar"
                                    else f"Done! I generated a dynamic report for our current topic (**{dyn_rep.title}**):\n\n{preview_md}\n\n"
                                         f"[👁️ View Full Report]({view_url})  |  [📥 Export Excel]({xlsx_url})  |  [📄 Export PDF]({pdf_url})"
                                )
                            context_update = {"last_dynamic_report_id": dyn_rep.pk}
                            facts = {"dynamic_report_id": dyn_rep.pk}
                            calc_notes = f"تم توليد/تصدير `DynamicReport` (#{dyn_rep.pk}) استكمالاً لسياق المحادثة (`{followup.get('topic')}`)."
                        else:
                            intent_name = "CLARIFICATION"
                            draft = (
                                "مفيش موضوع سابق واضح لسه أعمل منه تقرير — تحب تقرير عن إيه بالضبط (المخزون، الأسعار، الإنتاج، الاستلام، المبيعات)؟"
                                if lang == "ar"
                                else "Which topic would you like to generate a report for (inventory, prices, production, receiving, sales)?"
                            )
                    else:
                        intent_name = followup["intent"]
                        qres = run_db_query(followup["query_key"], nlu["entities"], lang=lang, user=user)
                        prefix = (
                            "تمام، وصلتني الفكرة المظبوطة!\n\n"
                            if (followup.get("is_correction") and lang == "ar")
                            else ("Got it, my mistake!\n\n" if followup.get("is_correction") else "")
                        )
                        draft = prefix + qres["answer"] + (
                            "" if nlu["entities"].get("group_by") == "species" else suggest_one_followup(followup["query_key"], lang)
                        )
                        calc_notes = qres.get("calculation_notes", "")
                        facts = qres.get("facts", {})
                        context_update = qres.get("context_update", {})
                        if followup.get("is_correction"):
                            try:
                                FailedInteractionLog.objects.create(
                                    user=user if getattr(user, "is_authenticated", False) else None,
                                    conversation=conversation,
                                    utterance=clean_text,
                                    detected_intent=intent_name,
                                    selected_tool=followup.get("query_key") or "",
                                    failure_category=FailedInteractionCategory.CONTEXT_LOSS,
                                    assistant_reply=draft[:500],
                                    was_corrected=True,
                                    failure_reason="user_correction",
                                )
                            except Exception:
                                pass
                else:
                    # 2.5 Check safe whitelisted action tasks (report scheduling, send report now, quick invoice)
                    action_key = detect_action(clean_text, nlu["norm"])
                    if action_key:
                        intent_name = f"ACTION_{action_key}"
                        try:
                            ares = execute_action(action_key, clean_text, nlu["norm"], lang=lang, user=user)
                            draft = ares["answer"]
                            calc_notes = ares.get("calculation_notes", "")
                            facts = ares.get("facts", {})
                            context_update = ares.get("context_update", {})
                            if "pending_clarification" in context_update:
                                pending_to_save = context_update.pop("pending_clarification")
                        except Exception as exc:
                            draft = (
                                f"معذرةً، تعذر تنفيذ المهمة حالياً: {exc}"
                                if lang == "ar"
                                else f"Sorry, could not execute the task: {exc}"
                            )
                    else:
                        # 3. Intent classification (confidence-based + explicit action priority)
                        cls = classify_intent(nlu, prev_ctx, user)
                        intent_name = cls["intent"]
                        pending_prev = prev_ctx.get("pending_clarification")
                        cand_pending = cls.get("pending_clarification")

                        if (
                            pending_prev
                            and cand_pending
                            and pending_prev.get("topic") == cand_pending.get("topic")
                        ):
                            attempts = int(pending_prev.get("attempts", 0)) + 1
                            max_att = int(pending_prev.get("max_attempts", 2))
                            if attempts >= max_att:
                                pending_to_save = None
                                opts_str = " / ".join(
                                    (o["label_en"] if lang == "en" else o["label_ar"])
                                    for o in cand_pending.get("options", [])
                                )
                                cls["clarification"] = (
                                    f"عشان أتأكد إني فاهمك صح، اكتب لي رقم الاختيار (`1` أو `2`) أو واحد من: **{opts_str}**."
                                    if lang == "ar"
                                    else f"Just to be sure, reply with `1` or `2`, or specify: **{opts_str}**."
                                )
                            else:
                                cand_pending["attempts"] = attempts
                                cand_pending["original_message"] = pending_prev.get("original_message") or cand_pending.get("original_message")
                                pending_to_save = cand_pending
                                opts_short = " أم ".join(
                                    (o["label_en"] if lang == "en" else o["label_ar"])
                                    for o in cand_pending.get("options", [])
                                )
                                cls["clarification"] = (
                                    f"للتأكيد بس: تقصد **{opts_short}**؟ تقدر تكتب `1` أو `2`."
                                    if lang == "ar"
                                    else f"Quick check: do you mean **{opts_short}**? You can reply with `1` or `2`."
                                )
                        else:
                            pending_to_save = cand_pending

                        # 4. Controlled read-only execution or verified guide lookup
                        if intent_name == "GREETING":
                            draft = (
                                "أهلاً بيك! أنا مساعدك في **FishFactory** — اسألني براحتك بالعامية أو الفصحى أو الإنجليزي عن المخزون أو العمال أو المبيعات، أو قولي لو عاوز تفتح صفحة أو تجهز تقرير."
                                if lang == "ar"
                                else "Hi! I'm your **FishFactory** assistant — ask me naturally about stock, employees, sales, receiving, or tell me what page or report you need."
                            )
                        elif intent_name == "PERMISSION_INFO":
                            draft = (
                                "حسابك عنده صلاحية **المشرف العام** وتقدر تفتح: [مراقبة النظام](/monitoring/) أو [إدارة Django](/admin/)."
                                if (cls.get("is_superuser") and lang == "ar")
                                else (
                                    "الصفحة دي موجودة فعلاً، بس متاحة لصلاحية **المشرف العام (Superuser)** فقط."
                                    if lang == "ar"
                                    else "That feature exists, but access is restricted to **Superuser** accounts only."
                                )
                            )
                        elif intent_name == "MISSING_FEATURE":
                            draft = render_missing_feature_response(cls["missing_feature"], lang=lang)
                        elif intent_name in ("CREATE_ACTION", "UPDATE_ACTION", "DELETE_ACTION", "NAVIGATION_REQUEST"):
                            draft = build_workflow_response(intent_name, cls.get("entity"), lang=lang, user=user)
                        elif intent_name == "SYSTEM_GUIDE":
                            if cls.get("query_key") == "config_info":
                                draft = (
                                    "تحديث أسعار الصرف موجود في [أسعار الصرف](/catalog/exchange-rates/) وبيعتمد على توفر الاتصال الخارجي أو الإدخال اليدوي."
                                    if lang == "ar"
                                    else "Exchange rates live at [Exchange Rates](/catalog/exchange-rates/) and rely on external API reachability or manual entry."
                                )
                            else:
                                draft = render_guide_response(cls["guide"], lang=lang)
                        elif intent_name == "DB_QUERY":
                            qres = run_db_query(cls["query_key"], nlu["entities"], lang=lang, user=user)
                            draft = qres["answer"] + (
                                "" if nlu["entities"].get("group_by") == "species" else suggest_one_followup(cls["query_key"], lang)
                            )
                            calc_notes = qres.get("calculation_notes", "")
                            facts = qres.get("facts", {})
                            context_update = qres.get("context_update", {})
                        else:
                            # First try the dynamic BFS multi-table QueryPlanner for unprogrammed cross-table queries
                            planned_res = None
                            if not pending_to_save:
                                try:
                                    from assistant.services.query_planner import plan_and_execute_semantic_query
                                    planned_res = plan_and_execute_semantic_query(clean_text, user, lang=lang)
                                except Exception:
                                    planned_res = None
                            if planned_res and planned_res.get("answer"):
                                intent_name = "DB_QUERY"
                                draft = planned_res["answer"]
                                calc_notes = planned_res.get("calculation_notes", "")
                                facts = planned_res.get("facts", {})
                                context_update = planned_res.get("context_update", {})
                            else:
                                # If no structured pending clarification, let local Ollama converse/route naturally
                                ollama_res = None
                                if not pending_to_save:
                                    recent_for_ctx = list(conversation.messages.order_by("-id")[:5])
                                    hist_ctx = [
                                        {"role": "user" if m.role == ChatRole.USER else "assistant", "content": m.content}
                                        for m in reversed(recent_for_ctx)
                                    ]
                                    ollama_res = reason_with_ollama(
                                        clean_text,
                                        history=hist_ctx,
                                        prev_context=prev_ctx,
                                        lang=lang,
                                    )
                                if ollama_res and ollama_res["mode"] == "tool":
                                    intent_name = "DB_QUERY"
                                    qres = run_db_query(ollama_res["tool"], nlu["entities"], lang=lang, user=user)
                                    draft = qres["answer"] + suggest_one_followup(ollama_res["tool"], lang)
                                    calc_notes = qres.get("calculation_notes", "")
                                    facts = qres.get("facts", {})
                                    context_update = qres.get("context_update", {})
                                elif ollama_res and ollama_res.get("reply"):
                                    intent_name = "CONVERSATION" if ollama_res["mode"] == "chat" else "CLARIFICATION"
                                    draft = ollama_res["reply"]
                                else:
                                    draft = cls.get("clarification") or (
                                        "Which part would you like to check: **employees**, **inventory**, **receiving**, **production**, **sales**, or **costs**?"
                                        if lang == "en"
                                        else "تقصد أنهي جزء تحديداً: **الموظفين**، **المخزون**، **الاستلام**، **الإنتاج**، **المبيعات**، ولا **التكاليف**؟"
                                    )

    # 5. Response synthesis via configured free provider (with recent conversation history)
    recent_msgs = list(conversation.messages.order_by("-id")[:5])
    history_payload = [
        {"role": "user" if m.role == ChatRole.USER else "assistant", "content": m.content}
        for m in reversed(recent_msgs)
    ]
    final_text, provider_used = synthesize_response(
        user_message=clean_text,
        draft_answer=draft,
        facts=facts,
        lang=lang,
        intent=intent_name,
        history=history_payload,
    )

    # 6. Persist assistant message & update conversation memory (including clarification state)
    merged_ctx = {**prev_ctx, **context_update}
    merged_ctx["pending_clarification"] = pending_to_save
    if clarification_note:
        hist = list(merged_ctx.get("clarification_history") or [])
        hist.append(clarification_note)
        merged_ctx["clarification_history"] = hist[-3:]
    if nlu["entities"].get("species_id"):
        merged_ctx["species_id"] = nlu["entities"]["species_id"]
        merged_ctx["species_name"] = nlu["entities"]["species_name"]
    if nlu["entities"].get("location_id"):
        merged_ctx["location_id"] = nlu["entities"]["location_id"]
        merged_ctx["location_name"] = nlu["entities"]["location_name"]
    if nlu["entities"].get("department_id"):
        merged_ctx["department_id"] = nlu["entities"]["department_id"]
        merged_ctx["department_name"] = nlu["entities"]["department_name"]
    new_topic = context_update.get("topic")
    if new_topic:
        if prev_ctx.get("topic") and prev_ctx.get("topic") != new_topic and "last_answer_entities" not in context_update:
            merged_ctx["last_answer_entities"] = []
        t_hist = list(merged_ctx.get("topic_history") or [])
        if not t_hist or t_hist[-1] != new_topic:
            t_hist.append(new_topic)
        merged_ctx["topic_history"] = t_hist[-5:]
    merged_ctx["last_updated_at"] = timezone.now().isoformat()
    conversation.context_json = merged_ctx
    conversation.save(update_fields=["title", "context_json", "updated_at"])

    assistant_msg = ChatMessage.objects.create(
        conversation=conversation,
        role=ChatRole.ASSISTANT,
        content=final_text,
        intent=intent_name,
        metadata_json={
            "provider": provider_used,
            "as_of": now_str,
            "calculation_notes": calc_notes,
            "lang": lang,
        },
    )
    if (intent_name == "CLARIFICATION" and not pending_to_save) or intent_name in ("SECURITY_BLOCK", "MISSING_FEATURE"):
        try:
            cat_map = {
                "CLARIFICATION": FailedInteractionCategory.UNKNOWN_INTENT,
                "SECURITY_BLOCK": FailedInteractionCategory.SECURITY_BLOCK,
                "MISSING_FEATURE": FailedInteractionCategory.UNSUPPORTED_FEATURE,
            }
            snapshot = [
                {"role": m.role, "content": m.content[:220], "intent": m.intent}
                for m in reversed(list(conversation.messages.order_by("-id")[:5]))
            ]
            FailedInteractionLog.objects.create(
                user=user if getattr(user, "is_authenticated", False) else None,
                conversation=conversation,
                utterance=clean_text,
                detected_intent=intent_name,
                entities_json={k: v for k, v in (nlu.get("entities") or {}).items() if v not in (None, False, "", [])},
                failure_category=cat_map.get(intent_name, FailedInteractionCategory.UNKNOWN_INTENT),
                assistant_reply=final_text[:1000],
                context_snapshot_json=snapshot,
                failure_reason=intent_name.lower(),
            )
        except Exception:
            pass
    return assistant_msg
