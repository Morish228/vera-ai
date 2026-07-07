"""build_submission.py — produce submission.jsonl for the 30 canonical test pairs.

Loads the expanded dataset + test_pairs.json and runs the SAME composer core the
live bot uses (composer.compose_offline), so the submission matches the deployed
behavior exactly.

Usage:
    python build_submission.py \
        --dataset ../dataset/expanded \
        --pairs   ../dataset/expanded/test_pairs.json \
        --out     submission.jsonl
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import composer


def _load_dir(path: Path, key: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for f in path.glob("*.json"):
        data = json.loads(f.read_text(encoding="utf-8"))
        out[data.get(key, f.stem)] = data
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="../dataset/expanded")
    ap.add_argument("--pairs", default="../dataset/expanded/test_pairs.json")
    ap.add_argument("--out", default="submission.jsonl")
    args = ap.parse_args()

    root = Path(args.dataset)
    categories = _load_dir(root / "categories", "slug")
    merchants = _load_dir(root / "merchants", "merchant_id")
    customers = _load_dir(root / "customers", "customer_id")
    triggers = _load_dir(root / "triggers", "id")

    pairs = json.loads(Path(args.pairs).read_text(encoding="utf-8"))["pairs"]

    lines = []
    for p in pairs:
        trig = triggers.get(p["trigger_id"], {})
        merch = merchants.get(p["merchant_id"], {})
        cat = categories.get(merch.get("category_slug", ""), {})
        cust = customers.get(p["customer_id"]) if p.get("customer_id") else None

        composed = composer.compose_offline(trig, merch, cat, cust)
        row = {"test_id": p["test_id"], **composed}
        lines.append(json.dumps(row, ensure_ascii=False))
        flag = "CUST" if cust else "    "
        print(f"[{flag}] {p['test_id']} {trig.get('kind','?'):<22} -> "
              f"{composed['body'][:70]}...")

    Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nWrote {len(lines)} lines to {args.out}")


if __name__ == "__main__":
    main()
