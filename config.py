"""Configuration — all runtime knobs come from environment variables.

Nothing here is required for the bot to *run*: with no keys set, the composer
falls back to deterministic templates (still produces good, specific copy).
"""
import os


def _clean(v: str | None) -> str:
    return (v or "").strip()


# ── LLM providers (hybrid chain: Groq → Gemini → deterministic templates) ──
GROQ_API_KEY = _clean(os.getenv("GROQ_API_KEY"))
GEMINI_API_KEY = _clean(os.getenv("GEMINI_API_KEY"))

# Swappable without code changes. Groq's 70B-class instruct model is fast + strong.
GROQ_MODEL = _clean(os.getenv("GROQ_MODEL")) or "llama-3.3-70b-versatile"
GEMINI_MODEL = _clean(os.getenv("GEMINI_MODEL")) or "gemini-2.0-flash"

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

# Per-LLM-call timeout (seconds). Kept low so a tick with several triggers
# stays comfortably under the judge's ~15s budget.
LLM_TIMEOUT = float(_clean(os.getenv("LLM_TIMEOUT")) or "8")

# Hard wall-clock guard for a single /v1/tick (seconds).
TICK_BUDGET = float(_clean(os.getenv("TICK_BUDGET")) or "12")

# temperature=0 for determinism (challenge requirement).
LLM_TEMPERATURE = 0.0
LLM_MAX_TOKENS = int(_clean(os.getenv("LLM_MAX_TOKENS")) or "700")


# ── Team identity (returned by /v1/metadata + used in submission.jsonl) ──
TEAM_NAME = _clean(os.getenv("TEAM_NAME")) or "Team Vera"
TEAM_MEMBERS = [m.strip() for m in (_clean(os.getenv("TEAM_MEMBERS")) or "Morish").split(",") if m.strip()]
CONTACT_EMAIL = _clean(os.getenv("CONTACT_EMAIL")) or "team@example.com"
BOT_VERSION = _clean(os.getenv("BOT_VERSION")) or "1.0.0"
SUBMITTED_AT = _clean(os.getenv("SUBMITTED_AT")) or "2026-07-07T00:00:00Z"

# Human-readable approach string for /v1/metadata.
APPROACH = (
    "Fact-resolving composer: resolves trigger id-references into the category's "
    "digest/offer_catalog for verifiable anchors, dispatches by trigger.kind, "
    "hybrid Groq->Gemini->deterministic-template generation with URL/dedup/CTA "
    "validation. Rules-based reply classifier for auto-reply/intent/hostile routing."
)


def model_label() -> str:
    """What we tell the judge we're running (best available in the chain)."""
    if GROQ_API_KEY:
        return f"groq/{GROQ_MODEL}"
    if GEMINI_API_KEY:
        return f"gemini/{GEMINI_MODEL}"
    return "deterministic-templates"
