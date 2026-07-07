"""app.py — FastAPI surface for the magicpin judge harness (5 endpoints + teardown).

Run: uvicorn app:app --host 0.0.0.0 --port 8080
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import config
import store
import composer
import responder

app = FastAPI(title="Vera Merchant Assistant", version=config.BOT_VERSION)


# ─────────────────────────── schemas ───────────────────────────
class ContextBody(BaseModel):
    scope: str
    context_id: str
    version: int
    payload: dict[str, Any]
    delivered_at: Optional[str] = None


class TickBody(BaseModel):
    now: Optional[str] = None
    available_triggers: list[str] = []


class ReplyBody(BaseModel):
    conversation_id: str
    merchant_id: Optional[str] = None
    customer_id: Optional[str] = None
    from_role: str = "merchant"
    message: str
    received_at: Optional[str] = None
    turn_number: int = 1


# ─────────────────────────── endpoints ───────────────────────────
@app.get("/v1/healthz")
async def healthz():
    return {
        "status": "ok",
        "uptime_seconds": store.uptime_seconds(),
        "contexts_loaded": store.counts_by_scope(),
    }


@app.get("/v1/metadata")
async def metadata():
    return {
        "team_name": config.TEAM_NAME,
        "team_members": config.TEAM_MEMBERS,
        "model": config.model_label(),
        "approach": config.APPROACH,
        "contact_email": config.CONTACT_EMAIL,
        "version": config.BOT_VERSION,
        "submitted_at": config.SUBMITTED_AT,
    }


@app.post("/v1/context")
async def push_context(body: ContextBody):
    result = store.put_context(body.scope, body.context_id, body.version, body.payload)
    if result["ok"]:
        return {
            "accepted": True,
            "ack_id": f"ack_{body.context_id}_v{body.version}",
            "stored_at": _now_iso(),
        }
    status = result.get("status", 400)
    resp: dict[str, Any] = {"accepted": False, "reason": result["reason"]}
    if "current_version" in result:
        resp["current_version"] = result["current_version"]
    if "details" in result:
        resp["details"] = result["details"]
    return JSONResponse(status_code=status, content=resp)


@app.post("/v1/tick")
async def tick(body: TickBody):
    trigger_ids = (body.available_triggers or [])[:20]  # judge caps at 20/tick

    def _compose_all() -> list[dict]:
        from concurrent.futures import ThreadPoolExecutor
        # Compose concurrently (each may make up to 2 LLM calls); commit sequentially.
        composed: list[Optional[dict]] = [None] * len(trigger_ids)
        if trigger_ids:
            with ThreadPoolExecutor(max_workers=min(8, len(trigger_ids))) as ex:
                futs = {ex.submit(composer.compose_for_trigger, tid): i
                        for i, tid in enumerate(trigger_ids)}
                for fut, i in futs.items():
                    try:
                        composed[i] = fut.result()
                    except Exception:
                        composed[i] = None
        actions: list[dict] = []
        seen_conv: set[str] = set()
        for action in composed:  # preserve trigger order, dedup per conversation
            if not action:
                continue
            key = action["conversation_id"]
            if key in seen_conv:
                continue
            seen_conv.add(key)
            composer.commit_action(action)
            actions.append(action)
        return actions

    try:
        actions = await asyncio.wait_for(
            asyncio.to_thread(_compose_all), timeout=config.TICK_BUDGET
        )
    except asyncio.TimeoutError:
        actions = []  # never blow the judge's budget
    return {"actions": actions}


@app.post("/v1/reply")
async def reply(body: ReplyBody):
    def _run() -> dict:
        return responder.respond(
            body.conversation_id, body.merchant_id, body.customer_id,
            body.message, body.turn_number,
        )
    try:
        result = await asyncio.wait_for(asyncio.to_thread(_run), timeout=config.TICK_BUDGET)
    except asyncio.TimeoutError:
        result = {"action": "wait", "wait_seconds": 60,
                  "rationale": "Composition exceeded budget; backing off briefly."}
    return result


@app.post("/v1/teardown")
async def teardown():
    store.reset_all()
    return {"status": "wiped"}


def _now_iso() -> str:
    # store.uptime uses time; we avoid Date.now-style nondeterminism concerns here
    import datetime
    return datetime.datetime.utcnow().isoformat() + "Z"
