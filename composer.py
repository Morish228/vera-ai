"""composer.py — the tick composition path.

compose_for_trigger(trigger_id) resolves contexts, builds a FactPack, generates a
message (LLM with deterministic-template fallback), validates it (URL ban, dedup,
CTA), and returns a fully-formed action dict — or None if the bot should stay quiet.
"""
from __future__ import annotations

import hashlib
import re
from typing import Optional

import store
import facts
import llm
import prompts
import templates
import validate


def _conv_id(merchant_id: str, suppression_key: str, trigger_id: str) -> str:
    seed = suppression_key or trigger_id or merchant_id
    h = hashlib.sha1(f"{merchant_id}|{seed}".encode()).hexdigest()[:10]
    return f"conv_{merchant_id[:24]}_{h}"


def _template_params(fp: facts.FactPack, body: str) -> list[str]:
    # A sensible {{1}}/{{2}}/{{3}} decomposition for the first-touch template.
    who = fp.customer_name if fp.send_as == "merchant_on_behalf" else (fp.owner_first_name or fp.merchant_name)
    anchor = (fp.cited_facts or fp.merchant_facts or fp.customer_facts or fp.social_proof or [""])[0]
    return [who or fp.merchant_name, anchor, fp.suggested_cta]


_HAS_NUMBER = re.compile(r"\d")


def _has_verifiable_anchor(fp: facts.FactPack) -> bool:
    """Did the resolver give us any numeric/dated anchor at all?"""
    blob = " ".join(fp.cited_facts + fp.merchant_facts + fp.customer_facts + fp.social_proof)
    return bool(_HAS_NUMBER.search(blob))


def _evaluate(body: str, fp: facts.FactPack) -> tuple[bool, str]:
    """Return (ok, repair_note). Enforces the operational floor + a specificity floor."""
    if not body or len(body.strip()) < 15:
        return False, "the message was empty or too short."
    if validate.has_url(body):
        return False, "remove the URL/link entirely — links are not allowed."
    name = (fp.customer_name if fp.send_as == "merchant_on_behalf" else fp.owner_first_name)
    if name and name.split()[0].lower() not in body.lower():
        return False, f"address the recipient by name ({name.split()[0]})."
    if _has_verifiable_anchor(fp) and not _HAS_NUMBER.search(body):
        return False, "include at least one concrete number/date/price from the FACTS."
    return True, ""


def _generate(fp: facts.FactPack) -> dict:
    """LLM-first with one repair retry, deterministic-template fallback, always validated."""
    system = prompts.COMPOSE_SYSTEM
    repair_note = ""
    if llm.available():
        for attempt in range(2):  # initial + one repair
            user = prompts.build_compose_user(fp, repair_note)
            out = llm.complete_json(system, user)
            if out and isinstance(out.get("body"), str):
                body = validate.clean_body(out["body"])
                ok, note = _evaluate(body, fp)
                if ok:
                    return {
                        "body": body,
                        "cta": validate.normalize_cta(out.get("cta", ""), fp.suggested_cta),
                        "rationale": (out.get("rationale") or "").strip()[:400] or "Composed from resolved facts.",
                    }
                repair_note = note
    # deterministic fallback
    tpl = templates.render(fp)
    tpl["body"] = validate.clean_body(tpl["body"])
    tpl["cta"] = validate.normalize_cta(tpl.get("cta", ""), fp.suggested_cta)
    return tpl


def compose_for_trigger(trigger_id: str, *, respect_suppression: bool = True) -> Optional[dict]:
    trigger = store.get_trigger(trigger_id)
    if not trigger:
        return None

    merchant_id = trigger.get("merchant_id")
    customer_id = trigger.get("customer_id")
    merchant = store.get_merchant(merchant_id)
    if not merchant:
        return None
    category = store.get_category(merchant.get("category_slug", "")) or {}
    customer = store.get_customer(customer_id) if customer_id else None

    suppression_key = trigger.get("suppression_key", "")

    # restraint: don't repeat a suppression key or message a shut-down merchant
    if respect_suppression and suppression_key and store.already_sent(suppression_key):
        return None
    m_state = store.merchant_state(merchant_id) if merchant_id else {}
    if m_state.get("suppressed"):
        return None

    fp = facts.resolve(trigger, merchant, category, customer)
    if not fp.has_anchor():
        # nothing specific to say — stay silent rather than send filler
        return None

    gen = _generate(fp)
    body = gen["body"]

    conv_id = _conv_id(merchant_id, suppression_key, trigger_id)
    conv = store.get_conversation(conv_id)
    if conv and validate.is_repeat(body, conv.get("sent_bodies", [])):
        return None  # anti-repetition

    action = {
        "conversation_id": conv_id,
        "merchant_id": merchant_id,
        "customer_id": customer_id,
        "send_as": fp.send_as,
        "trigger_id": trigger_id,
        "template_name": fp.template_name,
        "template_params": _template_params(fp, body),
        "body": body,
        "cta": gen["cta"],
        "suppression_key": suppression_key,
        "rationale": gen["rationale"],
    }
    return action


def commit_action(action: dict) -> None:
    """Record a send so restraint + anti-repetition work on later ticks."""
    conv = store.get_or_create_conversation(
        action["conversation_id"], action.get("merchant_id"), action.get("customer_id"))
    conv["trigger_id"] = action.get("trigger_id")
    store.record_bot_send(action["conversation_id"], action["body"])
    store.mark_sent(action.get("suppression_key", ""))


def compose_offline(trigger: dict, merchant: dict, category: dict,
                    customer: dict | None) -> dict:
    """Pure function for submission.jsonl — no store, no suppression, always returns."""
    fp = facts.resolve(trigger, merchant or {}, category or {}, customer)
    gen = _generate(fp)
    return {
        "body": gen["body"],
        "cta": gen["cta"],
        "send_as": fp.send_as,
        "suppression_key": trigger.get("suppression_key", ""),
        "rationale": gen["rationale"],
    }
