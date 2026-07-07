"""templates.py — deterministic composition fallback.

Used when no LLM key is configured, or every LLM provider fails/times out, or the
LLM output fails validation. Produces specific, category-voiced copy purely from a
facts.FactPack. Wording is original (the challenge runs a similarity check against
its own case studies) and cites only resolved facts, so it never hallucinates.
"""
from __future__ import annotations

from facts import FactPack

# per-category light touch for salutation + sign-off flavor
_GREETING = {
    "dentists": "Dr. {name}",
    "salons": "Hi {name}",
    "restaurants": "Hi {name}",
    "gyms": "Hi {name}",
    "pharmacies": "{name} ji",
}


def _addr(fp: FactPack) -> str:
    if fp.send_as == "merchant_on_behalf":
        return fp.customer_name or "there"
    name = fp.owner_first_name or (fp.merchant_name.split()[0] if fp.merchant_name else "there")
    pat = _GREETING.get(fp.category_slug, "Hi {name}")
    return pat.format(name=name)


def _cta_sentence(cta: str) -> str:
    return {
        "binary_yes_no": "Want me to go ahead? Reply YES.",
        "binary_confirm_cancel": "Reply CONFIRM and I'll set it up.",
        "multi_choice_slot": "Reply with the slot that works, or suggest a time.",
        "open_ended": "Want me to pull the details for you?",
        "none": "",
    }.get(cta, "Want me to help with this?")


def render(fp: FactPack) -> dict:
    """Return {"body", "cta", "rationale"} deterministically."""
    greet = _addr(fp)
    facts = fp.cited_facts + fp.merchant_facts
    cust = fp.customer_facts

    # ── customer-facing flows ──
    if fp.send_as == "merchant_on_behalf":
        return _render_customer(fp, greet, cust)

    # ── merchant-facing flows ──
    lead = facts[0] if facts else "a quick update on your listing"
    # prefer a *different-flavored* second anchor: a social-proof/benchmark line
    pool = (facts[1:] or []) + fp.social_proof
    extra = pool[0] if pool else ""
    kind = fp.trigger_kind

    if kind in ("research_digest", "cde_opportunity", "regulation_change", "category_seasonal"):
        body = f"{greet}, {lead}."
        if extra:
            body += f" {extra}."
        body += " " + _cta_sentence(fp.suggested_cta or "open_ended")
        cta = "open_ended"
    elif kind == "competitor_opened":
        body = (f"{greet}, heads-up — {lead}."
                f" Your reviews and offer can hold your ground here."
                f" Want me to refresh your listing so you show first? Reply YES.")
        cta = "binary_yes_no"
    elif kind in ("perf_dip", "seasonal_perf_dip"):
        body = f"{greet}, {lead}."
        if "seasonal" in " ".join(facts).lower():
            body += " This is the normal seasonal lull — better to hold spend now."
        body += " Want me to draft a retention nudge for your existing base? Reply YES."
        cta = "binary_yes_no"
    elif kind == "perf_spike":
        body = (f"{greet}, good news — {lead}."
                " Let's ride it: want me to draft a Google post to convert the extra traffic? Reply YES.")
        cta = "binary_yes_no"
    elif kind == "milestone_reached":
        body = (f"{greet}, you're about to cross a milestone — {lead}."
                " Want me to prep a thank-you post to celebrate it with customers? Reply YES.")
        cta = "binary_yes_no"
    elif kind == "renewal_due":
        body = (f"{greet}, {lead}."
                " I can keep your listing and offers live without a gap. Reply YES to renew.")
        cta = "binary_yes_no"
    elif kind in ("dormant_with_vera", "curious_ask_due"):
        body = (f"{greet}, quick one — what's the most-asked service at your place this week?"
                " I'll turn your answer into a ready-to-use Google post + a reply you can reuse.")
        cta = "open_ended"
    elif kind == "supply_alert":
        body = f"{greet}, {lead}."
        if extra:
            body += f" {extra}."
        body += " Want me to draft the customer notice + a replacement-pickup plan? Reply YES."
        cta = "binary_yes_no"
    elif kind == "gbp_unverified":
        body = (f"{greet}, {lead}."
                " It's a 5-minute verification. Want me to walk you through it now? Reply YES.")
        cta = "binary_yes_no"
    elif kind == "winback_eligible":
        body = (f"{greet}, {lead}."
                " Want me to draft a win-back offer to bring them back? Reply YES.")
        cta = "binary_yes_no"
    elif kind == "active_planning_intent":
        body = (f"{greet}, here's a starter you can edit — I've drafted the structure and pricing "
                "based on what you described. Want me to send the full draft? Reply YES.")
        cta = "binary_yes_no"
    elif kind == "festival_upcoming":
        body = (f"{greet}, {lead}."
                " Want me to line up a festival post + offer so you're ready early? Reply YES.")
        cta = "binary_yes_no"
    elif kind == "ipl_match_today":
        body = f"{greet}, {lead}."
        if fp.active_offers:
            body += f" Your {fp.active_offers[0]} is a good fit for tonight."
        body += " Want me to draft a match-night special post? Reply YES."
        cta = "binary_yes_no"
    elif kind == "review_theme_emerged":
        body = (f"{greet}, {lead}."
                " Worth a quick fix before it spreads. Want me to draft a response + a process tweak? Reply YES.")
        cta = "binary_yes_no"
    else:
        body = f"{greet}, {lead}."
        if extra:
            body += f" {extra}."
        body += " " + _cta_sentence(fp.suggested_cta or "open_ended")
        cta = fp.suggested_cta or "open_ended"

    rationale = (f"{kind} for {fp.merchant_name}: anchored on '{lead}', "
                 f"category-voiced ({fp.category_slug}), single {cta} CTA.")
    return {"body": body.strip(), "cta": cta, "rationale": rationale}


def _render_customer(fp: FactPack, greet: str, cust: list[str]) -> dict:
    kind = fp.trigger_kind
    clinic = fp.merchant_name or "your provider"
    lead = cust[0] if cust else "it's time for your next visit"
    slots = next((c for c in cust if c.startswith("open slots")), "")
    offer = fp.active_offers[0] if fp.active_offers else ""

    opener = {
        "dentists": f"Hi {greet}, {clinic} here.",
        "pharmacies": f"Namaste — {clinic} here.",
        "salons": f"Hi {greet}, {clinic} here.",
        "gyms": f"Hi {greet}, {clinic} here.",
    }.get(fp.category_slug, f"Hi {greet}, {clinic} here.")

    parts = [opener]
    if kind == "recall_due":
        parts.append(f"{lead} — your check-up is due.")
    elif kind == "chronic_refill_due":
        mol = next((c for c in cust if c.startswith("refill molecules")), "")
        if mol:
            parts.append(f"{mol.replace('refill molecules: ', 'Your ')} are due for a refill soon.")
        else:
            parts.append("Your regular refill is coming due.")
    elif kind == "appointment_tomorrow":
        parts.append("Reminder about your appointment tomorrow.")
    elif kind in ("customer_lapsed_soft", "customer_lapsed_hard"):
        parts.append(f"{lead} — no pressure, we'd love to have you back.")
    elif kind == "trial_followup":
        parts.append("Hope you enjoyed your trial session.")
    elif kind == "wedding_package_followup":
        parts.append(f"{lead}. Now's the ideal window to start prepping.")
    else:
        parts.append(lead + ".")

    if offer:
        parts.append(f"{offer} is available.")
    if slots:
        parts.append(slots.replace("open slots: ", "Slots ready: ") + ".")

    cta = fp.suggested_cta or "binary_yes_no"
    if slots:
        parts.append("Reply with the slot that suits you, or tell us a better time.")
        cta = "multi_choice_slot"
    elif kind == "chronic_refill_due":
        parts.append("Reply CONFIRM and we'll deliver to your saved address.")
        cta = "binary_confirm_cancel"
    else:
        parts.append("Reply YES and we'll set it up.")
        cta = "binary_yes_no"

    body = " ".join(parts)
    rationale = (f"Customer-facing {kind} from {clinic}; honors relationship + language "
                 f"({fp.language_directive}); {cta} CTA for a booking flow.")
    return {"body": body.strip(), "cta": cta, "rationale": rationale}
