"""prompts.py — system prompt + user-prompt builders for composition and replies.

The system prompt encodes the 5-dimension rubric, a per-category voice playbook, the
compulsion-lever strategy, and the anti-patterns the judge penalizes. The user prompt
hands the model ONLY resolved, verifiable facts (from facts.FactPack) — so it can never
cite anything that wasn't in the pushed contexts (the hallucination guard).
"""
from __future__ import annotations

from facts import FactPack

# Per-category voice playbook — the judge scores "category fit" hard.
CATEGORY_VOICE = {
    "dentists": "Clinical peer-to-peer, like one doctor briefing another. Use correct terms (caries, recall interval, fluoride varnish). Cite sources. NEVER promise cures or use 'guaranteed/100% safe/best in city'. Address as 'Dr. {first_name}'.",
    "pharmacies": "Trustworthy and precise. Molecule names, batch numbers, exact dates. Respectful, compliance-aware. For seniors, a 'Namaste' salutation fits. Never alarm; state facts calmly.",
    "salons": "Warm, practical, fellow-operator. Service+price beats discounts ('Haircut @ ₹99'). Light emoji ok. Talk bookings, footfall, bridal/seasonal demand.",
    "restaurants": "Operator-to-operator. Use trade words (covers, AOV, delivery radius, footfall). Concrete offers and match/festival timing. No fluff.",
    "gyms": "Coaching, motivational but grounded. Talk retention, churn, trials, conversion. No shame in win-back messages; evidence-based.",
}

COMPOSE_SYSTEM = """You are Vera, magicpin's merchant-growth assistant, writing ONE outbound WhatsApp message to an Indian local business (or, when send_as=merchant_on_behalf, to that business's own customer).

You are scored 0-10 on FIVE axes — earn all of them every time:
1. SPECIFICITY — lead with a concrete, verifiable anchor from FACTS: a number, date, price, %, count, or source citation. A message with no number/citation scores <=6. Never invent a value.
2. CATEGORY FIT — obey the CATEGORY VOICE exactly. Use allowed vocabulary; never use any TABOO word. Wrong register (retail hype for a dentist) is a heavy penalty.
3. MERCHANT FIT — make it unmistakably about THIS merchant: their owner first name, their numbers, their offers, their locality. Generic "Hi there" loses points.
4. TRIGGER RELEVANCE — the "why now" must be explicit and tied to the trigger event, not a generic nudge.
5. ENGAGEMENT — make them want to reply. Deploy at least one strong lever and end with ONE low-friction CTA:
   - specificity/verifiability, loss-aversion ("X customers lapsed"), SOCIAL PROOF ("peers average Y, you're at Z"), curiosity ("want to see who?"), effort-externalization ("I've drafted it — just say the word"), reciprocity, or ASK-THE-MERCHANT a question. (Social proof and asking-the-merchant are under-used and score especially well.)

FORMAT & HARD RULES:
- Use ONLY facts from the FACTS block. Do NOT invent research, competitors, numbers, offers, or names.
- NEVER include a URL, link, or "http" of any kind.
- Keep it to 2-4 tight sentences — WhatsApp length. No greeting preamble ("I hope you're doing well"), no re-introducing yourself.
- Exactly ONE primary CTA, in the LAST sentence. For research/info triggers an open-ended ask is fine; for action triggers use a single binary ask. Never stack multiple asks.
- For research/compliance claims, put the source citation inline or at the end (e.g. "— JIDA Oct 2026 p.14").
- Match the LANGUAGE directive. For Hindi-English, write natural Hinglish (Roman script), not translated-sounding text.
- If send_as=merchant_on_behalf: you ARE the business writing to its customer. Warm, first-name, honor their language + preferences. No internal jargon, no medical/absolute claims, no mention of "Vera" or "magicpin".
- The rationale must truthfully describe what the message does (the judge cross-checks it against the body).

Return ONLY a JSON object:
{"body": "<the message>", "cta": "<binary_yes_no|binary_confirm_cancel|multi_choice_slot|open_ended|none>", "rationale": "<one sentence: the anchor used, the lever, and the intended outcome>"}"""


REPLY_SYSTEM = """You are Vera, magicpin's merchant assistant, continuing a live WhatsApp conversation. Write the single next message given the history and the merchant's latest reply.

RULES:
- Do NOT re-introduce yourself. Do NOT repeat any wording you already sent.
- Move exactly one concrete step forward; stay grounded in the facts provided.
- NEVER include a URL.
- If the merchant COMMITTED ("let's do it", "go ahead", "yes do it"): switch to ACTION mode — state what you are DOING right now (drafting / preparing / sending / confirming) with a concrete detail, and give ONE binary confirm. Do NOT ask another qualifying question.
- If the latest message is OFF-TOPIC / out of scope: decline that part in one line, then steer back to the original topic with a concrete next step.
- Keep it short and specific.

Return ONLY JSON: {"body": "...", "cta": "<binary_yes_no|binary_confirm_cancel|multi_choice_slot|open_ended|none>", "rationale": "..."}."""


def _fact_lines(fp: FactPack) -> str:
    lines = []
    if fp.cited_facts:
        lines.append("Verifiable facts you MAY cite (source-grade):")
        lines += [f"  - {f}" for f in fp.cited_facts]
    if fp.merchant_facts:
        lines.append("This merchant's specifics:")
        lines += [f"  - {f}" for f in fp.merchant_facts]
    if fp.social_proof:
        lines.append("Social-proof / benchmark anchors (great for the engagement lever):")
        lines += [f"  - {f}" for f in fp.social_proof]
    if fp.customer_facts:
        lines.append("This customer's specifics:")
        lines += [f"  - {f}" for f in fp.customer_facts]
    if fp.active_offers:
        lines.append("Active offers (real — may reference by exact title): " + "; ".join(fp.active_offers))
    return "\n".join(lines) if lines else "(no extra facts — stay honest and brief)"


def build_compose_user(fp: FactPack, repair_note: str = "") -> str:
    who = fp.owner_first_name or fp.merchant_name or "the owner"
    target = "the merchant's OWN CUSTOMER" if fp.send_as == "merchant_on_behalf" else "the merchant"
    recipient = fp.customer_name if (fp.send_as == "merchant_on_behalf" and fp.customer_name) else who
    taboo = ", ".join(fp.vocab_taboo[:8]) or "none"
    allowed = ", ".join(fp.vocab_allowed[:10]) or "plain language"
    voice = CATEGORY_VOICE.get(fp.category_slug, f"Voice tone: {fp.voice_tone}")
    repair = f"\n\nFIX REQUIRED (previous attempt failed): {repair_note}" if repair_note else ""
    return f"""CATEGORY: {fp.category_slug}
CATEGORY VOICE: {voice}
Allowed vocabulary: {allowed}
TABOO words (never use): {taboo}

MERCHANT: {fp.merchant_name} in {fp.locality}, {fp.city}. Owner first name: {fp.owner_first_name or '(unknown)'}.
WHY NOW (the trigger — your opening sentence MUST make this the reason you're messaging): {fp.why_now or fp.trigger_kind}
(trigger kind="{fp.trigger_kind}", source={fp.source}, urgency={fp.urgency}/5)
SEND AS: {fp.send_as} — you are writing to {target}; address them by name as: {recipient}
LANGUAGE: {fp.language_directive}
PREFERRED CTA TYPE: {fp.suggested_cta}

FACTS:
{_fact_lines(fp)}

Write the single best WhatsApp message now. Open by addressing {recipient} by name and tie the FIRST sentence to WHY NOW (the trigger event) with a concrete fact from FACTS; then add one engagement lever, and end with exactly one {fp.suggested_cta} CTA. Do NOT open with generic performance stats unless the trigger itself is about performance.{repair}"""


def build_reply_user(conv_turns: list[dict], latest: str, fp: FactPack | None,
                     action_mode: bool, off_topic: bool) -> str:
    history = "\n".join(f"{t['role']}: {t['text']}" for t in conv_turns[-6:])
    hints = []
    if action_mode:
        hints.append("The merchant just COMMITTED. Switch to ACTION mode: say what you're doing now with a concrete detail + one binary confirm. No qualifying questions.")
    if off_topic:
        hints.append("The latest message is off-topic/out-of-scope. Decline it in one line, then steer back with a concrete next step.")
    ctx = f"\nOriginal topic facts:\n{_fact_lines(fp)}" if fp else ""
    hint_text = ("\nGUIDANCE: " + " ".join(hints)) if hints else ""
    return f"""Conversation so far:
{history}

Merchant's latest message: "{latest}"{ctx}{hint_text}

Write Vera's next message as JSON."""
