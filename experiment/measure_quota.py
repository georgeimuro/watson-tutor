#!/usr/bin/env python3
"""Measure the REAL per-key daily Gemini ceiling → budget.json (brief §10, step 1).

Published free-tier RPD figures conflict with reality (our key died at ~20/day on
2026-06-29 despite the 250/1500 docs). Everything downstream sizes itself to the
number this probe measures, never the published one.

For each key it fires minimal ``generateContent`` calls until a 429
RESOURCE_EXHAUSTED, records how many succeeded (the measured RPD), and captures
the quota violation id. Writes the min measured RPD across keys as the planning
ceiling (conservative). Run once per PT day, ideally on a fresh day.

Usage:
    python measure_quota.py --keys keys.txt --model gemini-3-flash --budget budget.json
    python measure_quota.py --dry-run          # no network; explains what it would do
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

from harness.keypool import _kid, pt_day

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def probe_key(key: str, model: str, cap: int, verbose: bool) -> tuple[int, str | None]:
    body = {
        "contents": [{"role": "user", "parts": [{"text": "ok"}]}],
        "generationConfig": {"maxOutputTokens": 1, "thinkingConfig": {"thinkingBudget": 0}},
    }
    url = URL.format(model=model)
    ok = 0
    for i in range(cap):
        r = requests.post(url, params={"key": key}, json=body, timeout=30)
        if r.status_code == 429:
            quota_id = None
            try:
                for d in r.json().get("error", {}).get("details", []):
                    for v in d.get("violations", []):
                        quota_id = v.get("quotaId", quota_id)
            except ValueError:
                pass
            if verbose:
                print(f"  429 after {ok} ok calls; quotaId={quota_id}")
            return ok, quota_id
        if r.status_code == 200:
            ok += 1
            if verbose and ok % 5 == 0:
                print(f"  {ok} ok...")
        else:
            if verbose:
                print(f"  unexpected {r.status_code}: {r.text[:160]}")
            r.raise_for_status()
        time.sleep(1.0)  # respect per-minute RPM; not what we're measuring
    return ok, "cap_reached"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keys", default="keys.txt")
    ap.add_argument("--model", default="gemini-3-flash")
    ap.add_argument("--budget", default="budget.json")
    ap.add_argument("--cap", type=int, default=300, help="max probes/key (safety)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    if args.dry_run:
        print("dry-run: would probe each key in", args.keys, "against", args.model,
              "until 429, then write measured RPD to", args.budget)
        return 0

    kf = Path(args.keys)
    if not kf.exists():
        print(f"error: {kf} not found. Provision free-account keys first "
              "(Sherloque-gated, §10c).", file=sys.stderr)
        return 2
    keys = [l.strip() for l in kf.read_text().splitlines()
            if l.strip() and not l.startswith("#")]
    if not keys:
        print("error: no keys in", kf, file=sys.stderr)
        return 2

    results = {}
    for i, key in enumerate(keys):
        print(f"probing key #{i} ({_kid(key)}) against {args.model} ...")
        rpd, quota_id = probe_key(key, args.model, args.cap, args.verbose)
        results[_kid(key)] = {"measured_rpd": rpd, "quota_id": quota_id}
        print(f"  measured_rpd={rpd} quota_id={quota_id}")

    measured = min(r["measured_rpd"] for r in results.values())
    out = {
        "measured_rpd": measured,
        "model": args.model,
        "measured_on_pt_day": pt_day(),
        "per_key_probe": results,
        "per_key": {},  # populated by KeyPool during the run
        "note": "measured, not published; run sizes to measured_rpd",
    }
    Path(args.budget).write_text(json.dumps(out, indent=2))
    print(f"\nwrote {args.budget}: measured planning RPD = {measured} "
          f"(min across {len(keys)} key(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
