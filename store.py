"""In-memory state: context store (idempotent by version) + conversation store.

The judge pushes contexts over /v1/context and expects the bot to persist them
for the whole test (no restarts). Everything here lives in process memory, which
the testing brief explicitly allows.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Optional

VALID_SCOPES = {"category", "merchant", "customer", "trigger"}

_lock = threading.RLock()
START_TS = time.time()

# (scope, context_id) -> {"version": int, "payload": dict}
_contexts: dict[tuple[str, str], dict[str, Any]] = {}

# conversation_id -> conversation record
_conversations: dict[str, dict[str, Any]] = {}

# per-merchant engagement bookkeeping (survives across conversation_ids)
_merchant_state: dict[str, dict[str, Any]] = {}

# suppression_keys we've already acted on (restraint / dedup across ticks)
_sent_suppression_keys: set[str] = set()


# ─────────────────────────── context store ───────────────────────────
def put_context(scope: str, context_id: str, version: int, payload: dict) -> dict:
    """Idempotent upsert. Returns a dict describing the outcome:
    {"ok": True, ...} on store, or {"ok": False, "reason": ...} on reject.
    """
    if scope not in VALID_SCOPES:
        return {"ok": False, "status": 400, "reason": "invalid_scope",
                "details": f"scope must be one of {sorted(VALID_SCOPES)}"}
    key = (scope, context_id)
    with _lock:
        cur = _contexts.get(key)
        if cur is not None and cur["version"] >= version:
            return {"ok": False, "status": 409, "reason": "stale_version",
                    "current_version": cur["version"]}
        _contexts[key] = {"version": version, "payload": payload}
    return {"ok": True, "status": 200}


def get_context(scope: str, context_id: str) -> Optional[dict]:
    with _lock:
        rec = _contexts.get((scope, context_id))
        return rec["payload"] if rec else None


def get_category(slug: str) -> Optional[dict]:
    return get_context("category", slug) if slug else None


def get_merchant(merchant_id: str) -> Optional[dict]:
    return get_context("merchant", merchant_id) if merchant_id else None


def get_customer(customer_id: str) -> Optional[dict]:
    return get_context("customer", customer_id) if customer_id else None


def get_trigger(trigger_id: str) -> Optional[dict]:
    return get_context("trigger", trigger_id) if trigger_id else None


def counts_by_scope() -> dict[str, int]:
    counts = {"category": 0, "merchant": 0, "customer": 0, "trigger": 0}
    with _lock:
        for (scope, _cid) in _contexts:
            counts[scope] = counts.get(scope, 0) + 1
    return counts


# ─────────────────────── suppression / restraint ───────────────────────
def already_sent(suppression_key: str) -> bool:
    if not suppression_key:
        return False
    with _lock:
        return suppression_key in _sent_suppression_keys


def mark_sent(suppression_key: str) -> None:
    if not suppression_key:
        return
    with _lock:
        _sent_suppression_keys.add(suppression_key)


# ─────────────────────────── merchant state ───────────────────────────
def merchant_state(merchant_id: str) -> dict[str, Any]:
    with _lock:
        st = _merchant_state.get(merchant_id)
        if st is None:
            st = {"auto_reply_hits": 0, "suppressed": False}
            _merchant_state[merchant_id] = st
        return st


# ─────────────────────────── conversations ───────────────────────────
def get_or_create_conversation(conv_id: str, merchant_id: str | None,
                               customer_id: str | None) -> dict[str, Any]:
    with _lock:
        conv = _conversations.get(conv_id)
        if conv is None:
            conv = {
                "conversation_id": conv_id,
                "merchant_id": merchant_id,
                "customer_id": customer_id,
                "turns": [],           # list of {"role", "text"}
                "sent_bodies": [],     # bodies we (the bot) have sent — anti-repetition
                "status": "open",      # open | ended
                "trigger_id": None,
            }
            _conversations[conv_id] = conv
        # keep ids fresh if they arrive later
        if merchant_id and not conv.get("merchant_id"):
            conv["merchant_id"] = merchant_id
        if customer_id and not conv.get("customer_id"):
            conv["customer_id"] = customer_id
        return conv


def get_conversation(conv_id: str) -> Optional[dict[str, Any]]:
    with _lock:
        return _conversations.get(conv_id)


def record_bot_send(conv_id: str, body: str) -> None:
    with _lock:
        conv = _conversations.get(conv_id)
        if conv is not None:
            conv["sent_bodies"].append(body)
            conv["turns"].append({"role": "bot", "text": body})


def record_incoming(conv_id: str, text: str) -> None:
    with _lock:
        conv = _conversations.get(conv_id)
        if conv is not None:
            conv["turns"].append({"role": "merchant", "text": text})


def end_conversation(conv_id: str) -> None:
    with _lock:
        conv = _conversations.get(conv_id)
        if conv is not None:
            conv["status"] = "ended"


def uptime_seconds() -> int:
    return int(time.time() - START_TS)


def reset_all() -> None:
    """Wipe everything (used by optional /v1/teardown)."""
    with _lock:
        _contexts.clear()
        _conversations.clear()
        _merchant_state.clear()
        _sent_suppression_keys.clear()
