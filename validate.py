"""validate.py — post-generation safety + quality gate.

The judge hard-fails URLs (-3 each per examples/api-call-examples.md F.4) and
penalizes repetition and empty bodies. This module cleans/repairs a candidate
body and reports whether it's usable.
"""
from __future__ import annotations

import re

_URL_RE = re.compile(r"""(?xi)
    \b(
        https?://\S+           |   # http(s) links
        www\.\S+               |   # www.
        \b[\w.-]+\.(?:com|in|org|net|io|co|gov|edu)(?:/\S*)?   # bare domains
    )
""")

# strip stray markdown link syntax [text](url)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]+\)")


def strip_urls(body: str) -> str:
    body = _MD_LINK_RE.sub(r"\1", body)
    body = _URL_RE.sub("", body)
    # collapse whitespace left behind
    body = re.sub(r"[ \t]{2,}", " ", body)
    body = re.sub(r"\s+([.,!?])", r"\1", body)
    return body.strip()


def has_url(body: str) -> bool:
    return bool(_URL_RE.search(body or "") or _MD_LINK_RE.search(body or ""))


def clean_body(body: str) -> str:
    if not body:
        return ""
    body = strip_urls(body)
    # normalize newlines / trailing space
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return body


def is_repeat(body: str, prior_bodies: list[str]) -> bool:
    norm = re.sub(r"\s+", " ", (body or "").strip().lower())
    for pb in prior_bodies:
        if re.sub(r"\s+", " ", pb.strip().lower()) == norm:
            return True
    return False


def acceptable(body: str) -> bool:
    """Minimum bar: non-empty, no URL survived, reasonable length."""
    if not body or len(body.strip()) < 12:
        return False
    if has_url(body):
        return False
    return True


# CTA values the challenge recognizes.
VALID_CTAS = {"binary_yes_no", "binary_confirm_cancel", "multi_choice_slot",
              "open_ended", "none"}


def normalize_cta(cta: str, fallback: str = "open_ended") -> str:
    if not cta:
        return fallback
    c = cta.strip().lower().replace("-", "_").replace(" ", "_")
    if c in VALID_CTAS:
        return c
    if "confirm" in c:
        return "binary_confirm_cancel"
    if "slot" in c or "choice" in c:
        return "multi_choice_slot"
    if "yes" in c or "binary" in c:
        return "binary_yes_no"
    if c in ("none", "no_cta", "informational"):
        return "none"
    return fallback
