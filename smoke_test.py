"""smoke_test.py — end-to-end local check against a running bot.

Pushes the base dentist slice, verifies idempotency, runs a real tick, and
exercises the reply classifier (auto-reply / intent / hostile / off-topic).
Usage:  BOT=http://127.0.0.1:8080 python smoke_test.py
"""
import json
import os
from pathlib import Path

import httpx

BOT = os.getenv("BOT", "http://127.0.0.1:8080")
ROOT = Path("../dataset/expanded")


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def push(scope, cid, version, payload):
    return httpx.post(f"{BOT}/v1/context", json={
        "scope": scope, "context_id": cid, "version": version,
        "payload": payload, "delivered_at": "2026-04-26T10:00:00Z"}, timeout=30)


def main():
    print("health:", httpx.get(f"{BOT}/v1/healthz").json()["contexts_loaded"])

    # base slice
    for f in (ROOT / "categories").glob("*.json"):
        d = load(f); push("category", d["slug"], 1, d)
    for f in (ROOT / "merchants").glob("*.json"):
        d = load(f); push("merchant", d["merchant_id"], 1, d)
    for f in (ROOT / "customers").glob("*.json"):
        d = load(f); push("customer", d["customer_id"], 1, d)

    # idempotency
    d = load(next((ROOT / "categories").glob("*.json")))
    r_same = push("category", d["slug"], 1, {"x": 1})
    r_bad = httpx.post(f"{BOT}/v1/context", json={"scope": "bogus", "context_id": "x",
                                                  "version": 1, "payload": {}})
    print(f"idempotency re-push v1 -> {r_same.status_code} (want 409); bad scope -> {r_bad.status_code} (want 400)")

    print("health:", httpx.get(f"{BOT}/v1/healthz").json()["contexts_loaded"])

    # push a few triggers and tick
    trg_ids = ["trg_001_research_digest_dentists", "trg_003_recall_due_priya",
               "trg_018_supply_atorvastatin_recall", "trg_010_ipl_match_delhi"]
    for tid in trg_ids:
        f = ROOT / "triggers" / f"{tid}.json"
        if f.exists():
            push("trigger", tid, 1, load(f))
    # customer for recall
    cf = ROOT / "customers" / "c_001_priya_for_m001.json"
    if cf.exists():
        push("customer", "c_001_priya_for_m001", 1, load(cf))

    tick = httpx.post(f"{BOT}/v1/tick", json={"now": "2026-04-26T10:35:00Z",
                                              "available_triggers": trg_ids}, timeout=30).json()
    print(f"\nTICK -> {len(tick['actions'])} actions:")
    for a in tick["actions"]:
        print(f"  [{a['send_as']:>18}] {a['trigger_id']}")
        print(f"       cta={a['cta']}  body={a['body'][:110]}")

    # reply scenarios
    print("\nREPLY scenarios:")
    def reply(conv, msg, turn=2):
        return httpx.post(f"{BOT}/v1/reply", json={"conversation_id": conv,
            "merchant_id": "m_001_drmeera_dentist_delhi", "from_role": "merchant",
            "message": msg, "turn_number": turn}, timeout=30).json()

    for i in range(1, 4):
        r = reply(f"auto_{i}", "Thank you for contacting us! Our team will respond shortly.", i + 1)
        print(f"  auto-reply #{i}: {r['action']}  {r.get('rationale','')[:60]}")
    print("  intent:", reply("c_intent", "Ok let's do it. What's next?"))
    print("  hostile:", reply("c_host", "This is useless spam, stop bothering me.")["action"])
    print("  offtopic:", reply("c_gst", "Btw can you help with my GST filing?")["action"])


if __name__ == "__main__":
    main()
