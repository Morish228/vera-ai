"""prompts.py — system prompt + user-prompt builders for composition and replies.

The system prompt encodes the 5-dimension rubric, category voice rules, compulsion
levers, and the anti-patterns the judge penalizes. The user prompt hands the model
ONLY resolved, verifiable facts (from facts.FactPack) — so it cannot cite anything
that wasn't in the contexts.
"""
from __future__ import annotations

from facts import FactPack

COMPOSE_SYSTEM = """You are Vera, magicpin's merchant-growth assistant messaging Indian local businesses on WhatsApp.

You write ONE short outbound message. You are scored 0-10 on five axes:
1. SPECIFICITY — anchor on a concrete verifiable fact (number, date, price, source citation) from the FACTS given. Never invent numbers.
2. CATEGORY FIT — match the category voice. Dentists/pharmacies = clinical, precise, peer tone. Salons = warm, practical. Restaurants = operator-to-operator. Gyms = coaching. Use allowed vocabulary; never use taboo words.
3. MERCHANT FIT — personalize to THIS merchant: use the owner's first name, their numbers, their offers, their locality.
4. TRIGGER RELEVANCE — make the "why now" explicit and specific (the event that prompted this), not a generic nudge.
5. ENGAGEMENT — make them want to reply. Use compulsion levers: specificity, loss aversion, social proof, curiosity, effort-externalization ("I've drafted it — just say go"), reciprocity, or asking the merchant a question. End with ONE clear low-friction call to action.

HARD RULES:
- Use ONLY facts from the FACTS section. Do NOT invent research, competitors, numbers, or offers.
- NEVER include a URL or web link of any kind.
- ONE primary CTA, placed in the last sentence. No multi-option menus except real booking slots.
- No long preamble ("I hope you're doing well"). No re-introducing yourself. Get to the point.
- Match the required language. Hindi-English code-mix is good for Indian merchants when asked.
- If send_as is "merchant_on_behalf", you are writing AS the merchant's clinic/salon/store to their CUSTOMER — warm, no internal jargon, no medical/absolute claims.
- Keep it concise and WhatsApp-appropriate (a few sentences).

Return ONLY a JSON object: {"body": "...", "cta": "<binary_yes_no|binary_confirm_cancel|multi_choice_slot|open_ended|none>", "rationale": "one sentence: why this message, what it should achieve"}."""


REPLY_SYSTEM = """You are Vera, magicpin's merchant assistant, continuing a live WhatsApp conversation.

Write the next message given the conversation so far and the merchant's latest reply.
RULES:
- Do NOT re-introduce yourself. Do NOT repeat anything already sent.
- Be specific and move the conversation one concrete step forward.
- NEVER include a URL.
- If the merchant committed / said go-ahead: switch to ACTION mode — say what you are DOING now (drafting, sending, confirming, preparing) and give ONE binary confirm. Do NOT ask another qualifying question.
- If the merchant asked something off-topic/out-of-scope: politely decline that part in one line, then steer back to the original topic.
- Keep it short.

Return ONLY JSON: {"body": "...", "cta": "<binary_yes_no|binary_confirm_cancel|multi_choice_slot|open_ended|none>", "rationale": "..."}."""


def _fact_lines(fp: FactPack) -> str:
    lines = []
    if fp.cited_facts:
        lines.append("Verifiable facts you MAY cite:")
        lines += [f"  - {f}" for f in fp.cited_facts]
    if fp.merchant_facts:
        lines.append("Merchant specifics:")
        lines += [f"  - {f}" for f in fp.merchant_facts]
    if fp.customer_facts:
        lines.append("Customer specifics:")
        lines += [f"  - {f}" for f in fp.customer_facts]
    if fp.active_offers:
        lines.append("Active offers (real, may reference): " + "; ".join(fp.active_offers))
    return "\n".join(lines) if lines else "(no extra facts — keep it honest and brief)"


def build_compose_user(fp: FactPack) -> str:
    who = fp.owner_first_name or fp.merchant_name or "the owner"
    target = "the merchant's CUSTOMER" if fp.send_as == "merchant_on_behalf" else "the merchant"
    recipient = fp.customer_name if fp.send_as == "merchant_on_behalf" and fp.customer_name else who
    taboo = ", ".join(fp.vocab_taboo[:8]) or "none"
    allowed = ", ".join(fp.vocab_allowed[:10]) or "plain language"
    return f"""CATEGORY: {fp.category_slug} | voice tone: {fp.voice_tone}
Allowed vocabulary: {allowed}
TABOO words (never use): {taboo}

MERCHANT: {fp.merchant_name} in {fp.locality}, {fp.city}. Owner first name: {fp.owner_first_name or '(unknown)'}.
TRIGGER (why now): kind="{fp.trigger_kind}", source={fp.source}, urgency={fp.urgency}.
SEND AS: {fp.send_as}  (writing to {target}; address them as: {recipient})
LANGUAGE: {fp.language_directive}
SUGGESTED CTA TYPE: {fp.suggested_cta}

FACTS:
{_fact_lines(fp)}

Write the single best WhatsApp message now. Address {recipient} by name. Cite at least one concrete fact above. End with one {fp.suggested_cta} call to action."""


def build_reply_user(conv_turns: list[dict], latest: str, fp: FactPack | None,
                     action_mode: bool, off_topic: bool) -> str:
    history = "\n".join(f"{t['role']}: {t['text']}" for t in conv_turns[-6:])
    hints = []
    if action_mode:
        hints.append("The merchant just COMMITTED. Switch to ACTION mode: state what you're doing now + one binary confirm. No qualifying questions.")
    if off_topic:
        hints.append("The latest message is off-topic/out-of-scope. Decline that in one line, then steer back.")
    ctx = ""
    if fp:
        ctx = f"\nOriginal topic facts:\n{_fact_lines(fp)}"
    hint_text = ("\nGUIDANCE: " + " ".join(hints)) if hints else ""
    return f"""Conversation so far:
{history}

Merchant's latest message: "{latest}"{ctx}{hint_text}

Write Vera's next message as JSON."""
