# Vera — magicpin Merchant AI Assistant

A stateful WhatsApp-style engagement bot for the magicpin AI Challenge. It composes
proactive merchant messages (and merchant-on-behalf customer messages) from the
4-context framework, and holds multi-turn conversations with auto-reply / intent /
hostile handling.

## Approach

**Fact-resolution first.** The scoring rubric rewards verifiable specificity above
all. Triggers only reference facts by id (`payload.top_item_id`, `digest_item_id`,
`alert_id`), so `facts.py` resolves those into the category's `digest` /
`patient_content_library` / `offer_catalog` and derives merchant/customer specifics
(perf-vs-peer deltas, decoded `signals`, active offers, months-since-visit, open
slots). The composer may cite **only** what the resolver returns — this is what keeps
it specific *and* hallucination-free. When a trigger payload is a generator
placeholder (`{"placeholder": true}`), the resolver falls back to merchant
performance/signals/offers so the message stays concrete.

**Dispatch by `trigger.kind`.** `facts.py` chooses the CTA shape and framing per kind
(research → open-ended source-cited; recall/refill → booking slots; competitor/renewal
→ binary action), and `templates.py` carries kind-specific deterministic copy.

**Hybrid generation.** `composer.py` calls an LLM (Groq → Gemini, temperature 0) with
a rubric-encoded system prompt and the resolved facts; on any failure/timeout/invalid
output it falls back to the deterministic template. `validate.py` then bans URLs (a
hard judge fail), enforces a single normalized CTA, and blocks repetition. Result:
high-quality copy when the LLM is up, and a correct message every single time even if
it isn't.

**Deterministic reply routing.** `responder.py` classifies each merchant reply by
content (auto-reply canned phrases, opt-out, hostile, intent-commitment, off-topic)
and picks `send` / `wait` / `end` with rules — so the operational replay tests pass
regardless of the LLM. Auto-reply escalates send → wait(4h) → end; an explicit
commitment switches to action-mode (states what it's *doing* + one confirm, never a
new qualifying question); opt-out/hostile end gracefully and suppress the merchant;
off-topic asks are declined in one line and redirected. The LLM writes the free-form
body for a `send`; a deterministic body is used if it's unavailable or off-contract.

**State.** `store.py` holds contexts (idempotent by `(scope, context_id, version)` →
200/409/400), conversations (with sent-body history for anti-repetition), and
per-merchant suppression. In-memory, as the brief allows.

## Endpoints

`GET /v1/healthz` · `GET /v1/metadata` · `POST /v1/context` · `POST /v1/tick` ·
`POST /v1/reply` (+ optional `POST /v1/teardown`). See `app.py`.

## Run locally

```bash
pip install -r requirements.txt
export GROQ_API_KEY=...            # optional; without it, deterministic templates are used
uvicorn app:app --host 0.0.0.0 --port 8080
python smoke_test.py              # end-to-end check against the running bot
```

## Build the submission

```bash
export GROQ_API_KEY=...            # set for best-quality copy; omit for deterministic
python build_submission.py        # writes submission.jsonl for the 30 canonical pairs
```

## Deploy (cloud)

Docker image is provided. On Render: **New → Blueprint**, point at `render.yaml`, set
`GROQ_API_KEY` (and optionally `GEMINI_API_KEY`) as secrets. Health check path is
`/v1/healthz`. Any platform that runs the `Dockerfile` and injects `$PORT` works
(Railway, Fly, Cloud Run).

## Tradeoffs

- **In-memory state** — simplest and fastest for a single-instance 90-minute test;
  would move to Redis for horizontal scale or restart-durability.
- **Rules-based reply classifier** — deterministic and reliable for the tested
  patterns; a borderline novel reply could be misrouted, so the LLM still writes the
  body and an action-mode contract is enforced post-hoc.
- **temperature 0** — trades surface variety for determinism (a challenge requirement);
  anti-repetition is handled explicitly in `validate.py` instead.

## What extra context would have helped most

1. **Real open slots / inventory on the merchant** for booking flows (recall, refill,
   appointment) — we synthesize from trigger payloads, but true availability would make
   customer-facing CTAs bookable rather than suggestive.
2. **A `customer_facing` sub-voice per category** — the taboo/vocab lists are tuned for
   merchant peer-talk; explicit customer-tone rules would sharpen on-behalf messages.
3. **Locality demand signals joined to the merchant** (e.g. "missed searches in Sector
   14") — a strong loss-aversion lever that isn't reliably present per merchant today.
4. **Coherent trigger↔category pairing in generated data** — some placeholder triggers
   land on mismatched categories (e.g. a chronic-refill trigger on a dentist); native
   payloads for every pair would let us always cite an event-specific anchor.
