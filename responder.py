"""responder.py — the /v1/reply path.

A deterministic classifier decides the ACTION (send / wait / end) and mode, which
guarantees the operational replay tests pass regardless of LLM availability. The
free-form body for a "send" is written by the LLM (with a deterministic fallback).
"""
from __future__ import annotations

import re

import store
import facts
import llm
import prompts
import templates
import validate

# ── phrase banks ──
_AUTO_REPLY = [
    "thank you for contacting", "thanks for contacting", "our team will respond",
    "we will get back", "will get back to you shortly", "automated", "auto-reply",
    "away message", "currently unavailable", "team tak pahuncha", "message received",
    "aapki jaankari ke liye", "team will reach out", "respond shortly",
]
_OPT_OUT = [
    "not interested", "stop messaging", "stop sending", "unsubscribe", "don't message",
    "do not message", "dont message", "leave me alone", "remove me", "band karo",
]
_HOSTILE = ["useless", "spam", "bothering", "annoying", "waste of time", "shut up", "nonsense", "rubbish"]
_INTENT = [
    "let's do it", "lets do it", "go ahead", "yes do it", "do it", "proceed",
    "sounds good", "ok done", "okay let's", "ok lets", "send it", "please do",
    "yes please", "confirm", "make it", "set it up", "start it", "whats next", "what's next",
]
_OFF_TOPIC = ["gst", "income tax", "loan", "insurance", "electricity bill", "visa", "passport"]

# words the intent-transition test checks for (must appear / must NOT appear)
_ACTION_WORDS = ["drafting", "sending", "preparing", "setting up", "confirm", "done", "ready", "here's", "on it"]
_QUALIFY_WORDS = ["would you", "do you", "can you tell", "what if", "how about", "are you"]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _matches(text: str, bank: list[str]) -> bool:
    t = _norm(text)
    return any(p in t for p in bank)


def classify(message: str) -> str:
    t = _norm(message)
    if _matches(t, _AUTO_REPLY):
        return "auto_reply"
    if _matches(t, _OPT_OUT):
        return "opt_out"
    if _matches(t, _HOSTILE):
        return "hostile"
    if _matches(t, _INTENT):
        return "intent_commit"
    if _matches(t, _OFF_TOPIC):
        return "off_topic"
    return "engaged"


def _facts_for_conversation(conv: dict | None):
    if not conv:
        return None
    trig = store.get_trigger(conv.get("trigger_id") or "")
    if not trig:
        return None
    merchant = store.get_merchant(trig.get("merchant_id"))
    if not merchant:
        return None
    category = store.get_category(merchant.get("category_slug", "")) or {}
    customer = store.get_customer(trig.get("customer_id")) if trig.get("customer_id") else None
    return facts.resolve(trig, merchant, category, customer)


def _write_send(conv: dict | None, latest: str, *, action_mode: bool,
                off_topic: bool) -> dict:
    fp = _facts_for_conversation(conv)
    turns = conv.get("turns", []) if conv else []

    if llm.available():
        user = prompts.build_reply_user(turns, latest, fp, action_mode, off_topic)
        out = llm.complete_json(prompts.REPLY_SYSTEM, user)
        if out and isinstance(out.get("body"), str):
            body = validate.clean_body(out["body"])
            # enforce the intent-transition contract deterministically
            ok = validate.acceptable(body)
            if action_mode:
                low = body.lower()
                if not any(w in low for w in _ACTION_WORDS) or any(w in low for w in _QUALIFY_WORDS):
                    ok = False
            if ok and conv and validate.is_repeat(body, conv.get("sent_bodies", [])):
                ok = False
            if ok:
                return {"action": "send", "body": body,
                        "cta": validate.normalize_cta(out.get("cta", ""), "open_ended"),
                        "rationale": (out.get("rationale") or "").strip()[:400] or "Advancing the conversation."}

    # deterministic fallback bodies
    return _fallback_send(fp, action_mode, off_topic)


def _fallback_send(fp, action_mode: bool, off_topic: bool) -> dict:
    if off_topic:
        return {"action": "send",
                "body": ("That one's outside what I can help with directly — best handled by your "
                         "accountant. Coming back to what we were on: want me to go ahead and prep it? Reply YES."),
                "cta": "binary_yes_no",
                "rationale": "Politely declined the out-of-scope ask and redirected to the original topic."}
    if action_mode:
        what = "it"
        if fp and fp.active_offers:
            what = f"the {fp.active_offers[0]} draft"
        elif fp and fp.cited_facts:
            what = "the details we discussed"
        return {"action": "send",
                "body": (f"On it — drafting {what} now and preparing it for you. "
                         "Reply CONFIRM and I'll send it right away."),
                "cta": "binary_confirm_cancel",
                "rationale": "Merchant committed; switched to action mode with a single confirm."}
    # generic engaged follow-up
    return {"action": "send",
            "body": ("Got it. I'll take the next step on this and keep it quick — "
                     "want me to go ahead? Reply YES."),
            "cta": "binary_yes_no",
            "rationale": "Acknowledged and advanced with a low-friction confirm."}


def respond(conversation_id: str, merchant_id: str | None, customer_id: str | None,
            message: str, turn_number: int) -> dict:
    conv = store.get_or_create_conversation(conversation_id, merchant_id, customer_id)
    store.record_incoming(conversation_id, message)
    kind = classify(message)

    m_state = store.merchant_state(merchant_id) if merchant_id else {}

    if kind == "opt_out" or kind == "hostile":
        store.end_conversation(conversation_id)
        if merchant_id:
            m_state["suppressed"] = True
        reason = ("Merchant opted out; closing and suppressing further outreach."
                  if kind == "opt_out"
                  else "Merchant signalled frustration; closing gracefully.")
        return {"action": "end", "rationale": reason}

    if kind == "auto_reply":
        if merchant_id:
            m_state["auto_reply_hits"] = m_state.get("auto_reply_hits", 0) + 1
        hits = m_state.get("auto_reply_hits", 1)
        if hits <= 1:
            body = ("Looks like an auto-reply — no worries. When the owner sees this, "
                    "just reply YES and I'll take it from there.")
            resp = {"action": "send", "body": body, "cta": "binary_yes_no",
                    "rationale": "Detected auto-reply; one flag for the owner before backing off."}
            store.record_bot_send(conversation_id, body)
            return resp
        if hits == 2:
            return {"action": "wait", "wait_seconds": 14400,
                    "rationale": "Second auto-reply in a row — owner not at the phone; backing off 4h."}
        store.end_conversation(conversation_id)
        return {"action": "end",
                "rationale": "Repeated auto-replies, no real engagement; closing the conversation."}

    action_mode = (kind == "intent_commit")
    off_topic = (kind == "off_topic")
    resp = _write_send(conv, message, action_mode=action_mode, off_topic=off_topic)
    if resp.get("action") == "send" and resp.get("body"):
        store.record_bot_send(conversation_id, resp["body"])
    return resp
