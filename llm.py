"""llm.py — hybrid provider chain over plain HTTP (no heavy SDKs).

Order: Groq (fast) → Gemini (backup) → None (caller uses deterministic template).
Always temperature=0 for determinism. Each call is time-boxed so a /v1/tick with
several triggers stays under the judge's budget.

Public API:
    complete_json(system, user) -> dict | None
        Returns the parsed JSON object the model was asked to emit, or None if
        every provider failed / no key is configured.
"""
from __future__ import annotations

import json
import re
from typing import Optional

import httpx

import config


def _extract_json(text: str) -> Optional[dict]:
    if not text:
        return None
    # strip code fences
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    # first balanced-looking object
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    try:
        return json.loads(m.group())
    except json.JSONDecodeError:
        # try trimming trailing junk
        frag = m.group()
        for end in range(len(frag), 1, -1):
            try:
                return json.loads(frag[:end])
            except json.JSONDecodeError:
                continue
    return None


def _groq(system: str, user: str) -> Optional[str]:
    if not config.GROQ_API_KEY:
        return None
    body = {
        "model": config.GROQ_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": config.LLM_TEMPERATURE,
        "max_tokens": config.LLM_MAX_TOKENS,
        "response_format": {"type": "json_object"},
    }
    try:
        r = httpx.post(config.GROQ_URL, json=body, timeout=config.LLM_TIMEOUT,
                       headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    except Exception:
        return None


def _gemini(system: str, user: str) -> Optional[str]:
    if not config.GEMINI_API_KEY:
        return None
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{config.GEMINI_MODEL}:generateContent?key={config.GEMINI_API_KEY}")
    body = {
        "contents": [{"parts": [{"text": f"{system}\n\n{user}"}]}],
        "generationConfig": {
            "temperature": config.LLM_TEMPERATURE,
            "maxOutputTokens": config.LLM_MAX_TOKENS,
            "responseMimeType": "application/json",
        },
    }
    try:
        r = httpx.post(url, json=body, timeout=config.LLM_TIMEOUT)
        r.raise_for_status()
        cand = r.json()["candidates"][0]
        return cand["content"]["parts"][0]["text"]
    except Exception:
        return None


def complete_json(system: str, user: str) -> Optional[dict]:
    for provider in (_groq, _gemini):
        raw = provider(system, user)
        if raw:
            parsed = _extract_json(raw)
            if parsed:
                return parsed
    return None


def available() -> bool:
    return bool(config.GROQ_API_KEY or config.GEMINI_API_KEY)
