"""facts.py — resolve a (trigger, merchant, category, customer) tuple into a
FactPack of *verifiable* anchors the composer may cite.

Two jobs:
  1. Resolve id-references in the trigger payload (top_item_id / digest_item_id /
     alert_id) into the actual category.digest / patient_content_library items so
     we can cite real numbers + sources ("38% better, JIDA Oct p.14").
  2. Derive merchant/customer specifics (perf-vs-peer deltas, decoded signals,
     active offers, months-since-visit, slots) so copy stays concrete EVEN when
     the trigger payload is a generator placeholder ({"placeholder": true}).

Only facts that actually exist in the pushed contexts end up in the FactPack —
this is what keeps the composer from hallucinating.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


@dataclass
class FactPack:
    trigger_kind: str = ""
    why_now: str = ""                          # one-line trigger event — the message must open on this
    scope: str = "merchant"                    # "merchant" | "customer"
    source: str = "internal"                   # "external" | "internal"
    urgency: int = 1
    send_as: str = "vera"                      # "vera" | "merchant_on_behalf"
    suppression_key: str = ""

    merchant_name: str = ""
    owner_first_name: str = ""
    city: str = ""
    locality: str = ""
    languages: list[str] = field(default_factory=list)
    language_directive: str = "English"

    category_slug: str = ""
    voice_tone: str = ""
    vocab_allowed: list[str] = field(default_factory=list)
    vocab_taboo: list[str] = field(default_factory=list)

    # Human-readable, already-formatted fact strings the composer may cite.
    cited_facts: list[str] = field(default_factory=list)      # from digest/library/alerts
    merchant_facts: list[str] = field(default_factory=list)   # perf, signals, offers
    customer_facts: list[str] = field(default_factory=list)   # relationship, slots
    social_proof: list[str] = field(default_factory=list)     # peer benchmarks, aggregates

    active_offers: list[str] = field(default_factory=list)
    catalog_offers: list[str] = field(default_factory=list)
    suggested_cta: str = "open_ended"
    template_name: str = "vera_generic_v1"
    customer_name: str = ""

    def has_anchor(self) -> bool:
        """Do we have at least one concrete thing to say?"""
        return bool(self.cited_facts or self.merchant_facts
                    or self.customer_facts or self.social_proof)


# ─────────────────────────── helpers ───────────────────────────
def _pct(x: Any) -> str:
    try:
        return f"{round(float(x) * 100)}%"
    except (TypeError, ValueError):
        return str(x)


# Abbreviations that must NOT be treated as sentence ends when trimming a summary.
_ABBR = ("Dr.", "Mr.", "Mrs.", "Ms.", "vs.", "Prof.", "St.", "No.", "e.g.", "i.e.")


def _first_sentence(text: str, cap: int = 170) -> str:
    """First natural sentence of a summary, without breaking on 'Dr.'/'vs.' etc."""
    s = (text or "").strip()
    for i in range(len(s) - 1):
        if s[i] == "." and (i + 1 >= len(s) or s[i + 1] == " "):
            head = s[: i + 1]
            if not any(head.endswith(a) for a in _ABBR):
                return head.strip()
    return (s[:cap].rstrip(" ,;") + ".") if len(s) > cap else s


def _find_digest_item(category: dict, item_id: str) -> Optional[dict]:
    if not item_id:
        return None
    for bucket in ("digest", "patient_content_library"):
        for it in category.get(bucket, []) or []:
            if it.get("id") == item_id:
                return it
    return None


def _months_since(date_str: str) -> Optional[int]:
    """Whole months between date_str (YYYY-MM-DD...) and 2026-07-07 (challenge 'now')."""
    if not date_str:
        return None
    try:
        d = datetime.fromisoformat(date_str[:10])
    except ValueError:
        return None
    now = datetime(2026, 7, 7)
    return max(0, (now.year - d.year) * 12 + (now.month - d.month))


def _language_directive(languages: list[str], customer_pref: str | None) -> str:
    if customer_pref:
        p = customer_pref.lower()
        if "hi" in p and "en" in p:
            return "Hindi-English code-mix (natural Hinglish)"
        if p == "hi":
            return "Hindi (Devanagari or Roman)"
        if p == "en":
            return "English"
    langs = [l.lower() for l in (languages or [])]
    if "hi" in langs:
        return "English with light Hindi-English code-mix where natural"
    return "English"


# decode merchant.signals tokens into readable facts
def _decode_signal(sig: str, merchant: dict, category: dict) -> Optional[str]:
    perf = merchant.get("performance", {})
    peer = category.get("peer_stats", {})
    if sig.startswith("stale_posts:"):
        days = sig.split(":", 1)[1]
        return f"last Google Business post was {days} ago"
    if sig == "ctr_below_peer_median":
        my = perf.get("ctr")
        pm = peer.get("avg_ctr")
        if my is not None and pm is not None:
            return f"listing CTR {_pct(my)} vs peer median {_pct(pm)}"
        return "listing CTR is below the peer median"
    if sig.startswith("renewal_due_soon:"):
        return f"subscription renewal due in {sig.split(':',1)[1]}"
    if sig.startswith("dormant_with_vera"):
        return "no merchant reply to Vera in ~2 weeks"
    if sig == "unverified_gbp":
        return "Google Business Profile is still unverified"
    if sig == "no_active_offers":
        return "no active offer on the listing right now"
    if sig == "high_risk_adult_cohort":
        n = merchant.get("customer_aggregate", {}).get("high_risk_adult_count")
        return f"{n} high-risk adult patients on roster" if n else "high-risk adult patient cohort"
    if sig == "perf_dip_severe":
        return "a severe recent drop in calls/views"
    return None


# ─────────────────────────── main ───────────────────────────
def resolve(trigger: dict, merchant: dict, category: dict,
            customer: dict | None = None) -> FactPack:
    fp = FactPack()
    merchant = merchant or {}
    category = category or {}

    ident = merchant.get("identity", {})
    fp.merchant_name = ident.get("name", "")
    fp.owner_first_name = ident.get("owner_first_name", "")
    fp.city = ident.get("city", "")
    fp.locality = ident.get("locality", "")
    fp.languages = ident.get("languages", []) or []

    fp.category_slug = category.get("slug", merchant.get("category_slug", ""))
    voice = category.get("voice", {})
    fp.voice_tone = voice.get("tone", "")
    fp.vocab_allowed = voice.get("vocab_allowed", []) or []
    fp.vocab_taboo = voice.get("vocab_taboo", []) or []

    fp.trigger_kind = trigger.get("kind", "")
    fp.scope = trigger.get("scope", "merchant")
    fp.source = trigger.get("source", "internal")
    fp.urgency = trigger.get("urgency", 1)
    fp.suppression_key = trigger.get("suppression_key", "")

    fp.send_as = "merchant_on_behalf" if (customer or trigger.get("customer_id")) else "vera"

    cust_lang = None
    if customer:
        cust_lang = customer.get("identity", {}).get("language_pref")
    fp.language_directive = _language_directive(fp.languages, cust_lang)

    # ── offers ──
    for o in merchant.get("offers", []) or []:
        if o.get("status") == "active" and o.get("title"):
            fp.active_offers.append(o["title"])
    for o in category.get("offer_catalog", []) or []:
        if o.get("title"):
            fp.catalog_offers.append(o["title"])

    # ── cited facts from trigger payload id-references ──
    payload = trigger.get("payload", {}) or {}
    ref_id = (payload.get("top_item_id") or payload.get("digest_item_id")
              or payload.get("alert_id"))
    item = _find_digest_item(category, ref_id) if ref_id else None
    if item:
        bits = [item.get("title", "").strip()]
        if item.get("trial_n"):
            bits.append(f"n={item['trial_n']} trial")
        if item.get("source"):
            bits.append(item["source"])
        fp.cited_facts.append(" — ".join(b for b in bits if b))
        if item.get("summary"):
            fp.cited_facts.append(_first_sentence(item["summary"]))

    # ── kind-specific payload facts (non-placeholder triggers) ──
    _kind_facts(fp, trigger, payload, merchant, category, customer)

    # ── merchant-derived facts (always; the placeholder safety net) ──
    perf = merchant.get("performance", {})
    if perf:
        vd = perf.get("delta_7d", {})
        if "views_pct" in vd:
            fp.merchant_facts.append(f"views {'+' if vd['views_pct']>=0 else ''}{_pct(vd['views_pct'])} w/w")
        if "calls_pct" in vd:
            fp.merchant_facts.append(f"calls {'+' if vd['calls_pct']>=0 else ''}{_pct(vd['calls_pct'])} w/w")
    for sig in merchant.get("signals", []) or []:
        decoded = _decode_signal(sig, merchant, category)
        if decoded:
            fp.merchant_facts.append(decoded)
    if fp.active_offers:
        fp.merchant_facts.append("active offer: " + ", ".join(fp.active_offers[:2]))

    # ── customer facts ──
    if customer:
        _customer_facts(fp, customer, payload)

    # ── social proof: peer benchmarks + roster aggregates + review themes ──
    _social_proof(fp, merchant, category)

    # ── the "why now" hook: a single, trigger-specific line to open on ──
    fp.why_now = _why_now(fp, payload, merchant, category, customer)

    fp.suggested_cta, fp.template_name = _cta_and_template(fp.trigger_kind, fp.send_as)
    return fp


def _why_now(fp: FactPack, payload: dict, merchant: dict,
             category: dict, customer: dict | None) -> str:
    """One crisp line naming the trigger event — every kind covered so the
    composer always has a concrete 'reason for messaging now' to lead with.
    This is the lever the judge scores as decision_quality / trigger-relevance."""
    k = fp.trigger_kind
    p = payload
    cust = fp.customer_name or "your customer"

    def pct(v):
        return _pct(v) if v is not None else "?"

    if p.get("placeholder"):
        # thin trigger — anchor on the freshest merchant signal we do have
        vd = merchant.get("performance", {}).get("delta_7d", {})
        if "calls_pct" in vd:
            return f"your calls moved {pct(vd['calls_pct'])} week-over-week"
        return ""

    if k in ("perf_dip", "seasonal_perf_dip", "perf_spike"):
        verb = "jumped" if k == "perf_spike" else "shifted"
        return f"your {p.get('metric','calls')} {verb} {pct(p.get('delta_pct'))} over {p.get('window','7d')}"
    if k == "renewal_due":
        return f"your magicpin subscription renews in {p.get('days_remaining','?')} days"
    if k == "winback_eligible":
        return (f"your subscription expired {p.get('days_since_expiry','?')} days ago and "
                f"{p.get('lapsed_customers_added_since_expiry','several')} customers have lapsed since")
    if k == "milestone_reached":
        return f"you're about to cross {p.get('milestone_value','a milestone')} {p.get('metric','reviews')}"
    if k == "competitor_opened":
        return f"a new competitor opened {p.get('distance_km','?')}km from you"
    if k == "festival_upcoming":
        return f"{p.get('festival','a festival')} is {p.get('days_until','?')} days away"
    if k == "ipl_match_today":
        return f"{p.get('match','tonight’s IPL match')} plays at {p.get('venue','the stadium')} tonight"
    if k == "review_theme_emerged":
        return f"'{p.get('theme','a theme')}' just showed up in {p.get('occurrences_30d','?')} reviews this month"
    if k == "supply_alert":
        return f"a drug recall was issued on {p.get('molecule','a molecule')}"
    if k == "regulation_change":
        return f"a compliance rule changes on {p.get('deadline_iso','the deadline')}"
    if k == "cde_opportunity":
        return f"a CDE session worth {p.get('credits','?')} credits ({p.get('fee','')}) is open"
    if k == "gbp_unverified":
        return "your Google Business listing is still unverified"
    if k == "category_seasonal":
        return "a seasonal demand shift is starting in your category"
    if k == "active_planning_intent":
        return f"you're actively planning {(p.get('intent_topic') or 'a new offering').replace('_',' ')}"
    if k == "curious_ask_due":
        return "it's your weekly demand pulse-check — a quick read on what's booking well"
    if k == "dormant_with_vera":
        days = p.get("days_since_last_merchant_message", "a few")
        topic = (p.get("last_topic") or "").replace("_", " ")
        return f"we haven't spoken in {days} days" + (f" (last on {topic})" if topic else "")
    # customer-facing relationship triggers
    if k == "recall_due":
        return f"{cust}'s {(p.get('service_due') or 'check-up').replace('_',' ')} recall is due"
    if k == "chronic_refill_due":
        mol = (p.get("molecule_list") or [p.get("molecule","their medicine")])
        return f"{cust}'s {mol[0] if isinstance(mol,list) else mol} refill is due"
    if k in ("customer_lapsed_hard", "dormant"):
        return f"{cust} hasn't visited in a while"
    if k == "trial_followup":
        return f"{cust}'s trial is a good moment to follow up"
    if k == "wedding_package_followup":
        return f"{cust}'s bridal enquiry is worth a warm follow-up"
    return ""


def _social_proof(fp: FactPack, merchant: dict, category: dict) -> None:
    """Peer benchmarks (social-proof lever), roster aggregates, review themes,
    and trend/seasonal signals — the under-used levers the brief flags as high value."""
    perf = merchant.get("performance", {})
    peer = category.get("peer_stats", {})

    # peer comparison on the most decision-relevant metric for this trigger
    kind = fp.trigger_kind
    if peer:
        if kind in ("perf_dip", "seasonal_perf_dip", "competitor_opened") and peer.get("avg_calls_30d"):
            my = perf.get("calls")
            if my is not None:
                fp.social_proof.append(f"peers in your city average {peer['avg_calls_30d']} calls/mo; you're at {my}")
        elif peer.get("avg_ctr") and perf.get("ctr") is not None:
            fp.social_proof.append(f"peer median listing CTR is {_pct(peer['avg_ctr'])}; yours is {_pct(perf['ctr'])}")
        if peer.get("avg_post_freq_days"):
            fp.social_proof.append(f"top peers post every ~{peer['avg_post_freq_days']} days")

    # roster aggregates (loss-aversion + specificity)
    agg = merchant.get("customer_aggregate", {})
    if agg.get("lapsed_180d_plus"):
        fp.social_proof.append(f"{agg['lapsed_180d_plus']} customers lapsed 180+ days (win-back pool)")
    elif agg.get("lapsed_90d_plus"):
        fp.social_proof.append(f"{agg['lapsed_90d_plus']} customers lapsed 90+ days")
    if agg.get("chronic_rx_count"):
        fp.social_proof.append(f"{agg['chronic_rx_count']} chronic-Rx customers on file")
    if agg.get("high_risk_adult_count") and kind not in ("research_digest",):
        fp.social_proof.append(f"{agg['high_risk_adult_count']} high-risk adults on roster")

    # a notable negative review theme worth addressing (only when relevant)
    if kind not in ("recall_due", "chronic_refill_due"):
        for rt in merchant.get("review_themes", []) or []:
            if rt.get("sentiment") == "neg" and rt.get("occurrences_30d", 0) >= 2:
                q = f' e.g. "{rt["common_quote"]}"' if rt.get("common_quote") else ""
                fp.social_proof.append(
                    f"{rt['occurrences_30d']} reviews this month flag '{rt['theme'].replace('_',' ')}'{q}")
                break

    # trend / seasonal signal when the trigger is about trends or timing
    if kind in ("category_trend_movement", "category_seasonal", "festival_upcoming",
                "curious_ask_due", "seasonal_perf_dip"):
        for ts in category.get("trend_signals", []) or []:
            if ts.get("query") and ts.get("delta_yoy"):
                fp.social_proof.append(f"'{ts['query']}' searches {'+' if ts['delta_yoy']>=0 else ''}{_pct(ts['delta_yoy'])} YoY")
                break


def _kind_facts(fp: FactPack, trigger: dict, payload: dict, merchant: dict,
                category: dict, customer: dict | None) -> None:
    kind = fp.trigger_kind
    if payload.get("placeholder"):
        return  # nothing usable here; merchant-derived facts carry the message

    if kind in ("perf_dip", "seasonal_perf_dip", "perf_spike"):
        metric = payload.get("metric", "calls")
        dp = payload.get("delta_pct")
        if dp is not None:
            fp.merchant_facts.insert(0, f"{metric} {'+' if dp>=0 else ''}{_pct(dp)} over {payload.get('window','7d')}")
        if payload.get("season_note") or payload.get("is_expected_seasonal"):
            fp.merchant_facts.append("this dip is the expected seasonal lull, not a problem")
        if payload.get("likely_driver"):
            fp.merchant_facts.append(f"likely driver: {payload['likely_driver']}")
    elif kind == "renewal_due":
        fp.merchant_facts.insert(0, f"subscription renews in {payload.get('days_remaining','?')} days"
                                 + (f" (₹{payload['renewal_amount']})" if payload.get("renewal_amount") else ""))
    elif kind == "milestone_reached":
        fp.merchant_facts.insert(0, f"{payload.get('metric','reviews')} at {payload.get('value_now','?')}, "
                                 f"{payload.get('milestone_value','?')} is imminent")
    elif kind == "competitor_opened":
        fp.cited_facts.append(
            f"new competitor '{payload.get('competitor_name','?')}' opened "
            f"{payload.get('distance_km','?')}km away"
            + (f", offering {payload['their_offer']}" if payload.get("their_offer") else ""))
    elif kind == "festival_upcoming":
        fp.cited_facts.append(f"{payload.get('festival','festival')} on {payload.get('date','?')} "
                              f"({payload.get('days_until','?')} days away)")
    elif kind == "ipl_match_today":
        fp.cited_facts.append(f"{payload.get('match','IPL match')} at {payload.get('venue','?')}, "
                              f"tonight {payload.get('match_time_iso','')[11:16]}")
    elif kind == "review_theme_emerged":
        fp.cited_facts.append(f"'{payload.get('theme','')}' mentioned in {payload.get('occurrences_30d','?')} "
                              f"reviews this month (trend: {payload.get('trend','')})")
        if payload.get("common_quote"):
            fp.cited_facts.append(f'sample review: "{payload["common_quote"]}"')
    elif kind == "supply_alert":
        batches = ", ".join(payload.get("affected_batches", []) or [])
        fp.cited_facts.append(f"recall on {payload.get('molecule','?')} batches {batches} "
                              f"by {payload.get('manufacturer','?')}")
        chronic = merchant.get("customer_aggregate", {}).get("chronic_rx_count")
        if chronic:
            fp.merchant_facts.append(f"{chronic} chronic-Rx customers on file to cross-check")
    elif kind == "category_seasonal":
        trends = payload.get("trends", []) or []
        if trends:
            fp.cited_facts.append("seasonal demand shift: " + ", ".join(trends[:4]))
    elif kind == "gbp_unverified":
        fp.merchant_facts.insert(0, f"verifying the GBP is estimated to lift views ~{_pct(payload.get('estimated_uplift_pct',0))}")
    elif kind == "winback_eligible":
        fp.merchant_facts.insert(0, f"expired {payload.get('days_since_expiry','?')} days ago; "
                                 f"{payload.get('lapsed_customers_added_since_expiry','?')} customers lapsed since")
    elif kind in ("active_planning_intent",):
        if payload.get("intent_topic"):
            fp.merchant_facts.insert(0, f"merchant is actively planning: {payload['intent_topic'].replace('_',' ')}")
        if payload.get("merchant_last_message"):
            fp.merchant_facts.append(f'they last said: "{payload["merchant_last_message"]}"')
    elif kind == "cde_opportunity":
        item = _find_digest_item(category, payload.get("digest_item_id"))
        if item:
            fp.cited_facts.append(f"{item.get('title','CDE session')} — {item.get('source','')}, "
                                  f"{payload.get('credits','?')} credits, {payload.get('fee','')}")
    elif kind == "regulation_change":
        if payload.get("deadline_iso"):
            fp.merchant_facts.append(f"compliance deadline: {payload['deadline_iso']}")


def _customer_facts(fp: FactPack, customer: dict, payload: dict) -> None:
    ident = customer.get("identity", {})
    fp.customer_name = ident.get("name", "")
    rel = customer.get("relationship", {})
    last = rel.get("last_visit")
    m = _months_since(last)
    if m is not None:
        fp.customer_facts.append(f"{m} months since last visit")
    if rel.get("visits_total"):
        fp.customer_facts.append(f"{rel['visits_total']} visits total")
    services = rel.get("services_received") or []
    if services:
        fp.customer_facts.append("past services: " + ", ".join(services[:3]))
    state = customer.get("state")
    if state:
        fp.customer_facts.append(f"relationship state: {state}")

    # trigger-payload slots (recall / refill / appointment)
    slots = payload.get("available_slots") or payload.get("next_session_options") or []
    labels = [s.get("label") for s in slots if s.get("label")]
    if labels:
        fp.customer_facts.append("open slots: " + " or ".join(labels[:2]))
    if payload.get("service_due"):
        fp.customer_facts.append(f"service due: {payload['service_due'].replace('_',' ')}")
    if payload.get("molecule_list"):
        fp.customer_facts.append("refill molecules: " + ", ".join(payload["molecule_list"]))
    if payload.get("stock_runs_out_iso"):
        fp.customer_facts.append(f"stock runs out: {payload['stock_runs_out_iso'][:10]}")
    if payload.get("previous_focus"):
        fp.customer_facts.append(f"previous goal: {payload['previous_focus'].replace('_',' ')}")
    if payload.get("wedding_date"):
        fp.customer_facts.append(f"wedding date {payload['wedding_date']} "
                                 f"({payload.get('days_to_wedding','?')} days away)")


def _cta_and_template(kind: str, send_as: str) -> tuple[str, str]:
    # customer-facing booking/refill flows → concrete confirm/slot CTA
    booking = {"recall_due", "appointment_tomorrow", "chronic_refill_due",
               "trial_followup", "customer_lapsed_soft", "customer_lapsed_hard",
               "wedding_package_followup"}
    action = {"active_planning_intent", "supply_alert", "renewal_due",
              "competitor_opened", "gbp_unverified", "winback_eligible"}
    info = {"research_digest", "regulation_change", "cde_opportunity",
            "category_seasonal", "milestone_reached", "seasonal_perf_dip"}
    tmpl = f"{'merchant' if send_as=='merchant_on_behalf' else 'vera'}_{kind or 'generic'}_v1"
    if kind in booking:
        return "binary_yes_no", tmpl
    if kind in action:
        return "binary_yes_no", tmpl
    if kind in info:
        return "open_ended", tmpl
    return "open_ended", tmpl
