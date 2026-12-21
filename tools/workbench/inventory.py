#!/usr/bin/env python3
"""Seat inventory for the Foundry bench (Tier M metered + Tier S subscription).

The inventory is a maintained harness artefact, not a document: every entry
cites the estate record it was seeded from, and `verify` re-reads that source
file and checks the cited fact (verify_string) is still present verbatim.
An entry whose fact has moved is STALE, not quietly wrong.

Usage:
  inventory.py verify   - re-check every entry against its source file
  inventory.py list     - print the inventory as recorded
  inventory.py check --class <class>  - capacity that could cover a work class
                                        (same engine subscription_tier.py uses)

Stdlib only. This module never calls a seat, never spends, and holds no
credential values (the bench register rule: no key values in records).
"""
import argparse, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
INVENTORY = os.path.join(HERE, "inventory.json")


def load(path=INVENTORY):
    with open(path) as f:
        return json.load(f)


def covering(cls, data=None):
    """Entries whose recorded work_classes include cls, ordered for the
    pre-spend rule: subscription seats first, then prepaid balances, then
    free tiers. Parked entries are reported separately (not cover)."""
    data = data or load()
    order = {"subscription": 0, "prepaid": 1, "credit": 1, "free-tier": 2}
    cover, parked = [], []
    for e in data["entries"]:
        if cls in e.get("work_classes", []):
            (parked if e["status"] == "parked" else cover).append(e)
    cover.sort(key=lambda e: order.get(e["kind"], 3))
    return cover, parked


def verify(data=None):
    data = data or load()
    ok = stale = missing = 0
    for e in data["entries"]:
        src = os.path.expanduser(e["source"]["file"])
        if not os.path.isfile(src):
            print(f"MISSING-SOURCE  {e['name']:28s} {src} not found")
            missing += 1
            continue
        with open(src, errors="replace") as f:
            text = f.read()
        if e["verify_string"] in text:
            print(f"OK              {e['name']:28s} [{e['kind']}/{e['status']}] fact still present in {e['source']['file']}")
            ok += 1
        else:
            print(f"STALE           {e['name']:28s} cited fact NOT found in {e['source']['file']}: {e['verify_string']!r}")
            stale += 1
    print(f"\n{ok} OK, {stale} STALE, {missing} MISSING-SOURCE of {len(data['entries'])} entries")
    return 0 if (stale == 0 and missing == 0) else 1


def main():
    ap = argparse.ArgumentParser(description="Foundry bench seat inventory (no spend, no seat calls)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("verify", help="re-read each entry's source file and check the cited fact is still there")
    sub.add_parser("list", help="print the inventory as recorded")
    p = sub.add_parser("check", help="capacity covering a work class")
    p.add_argument("--class", dest="cls", required=True)
    args = ap.parse_args()
    if args.cmd == "verify":
        return verify()
    if args.cmd == "list":
        print(json.dumps(load(), indent=2))
        return 0
    cover, parked = covering(args.cls)
    for e in cover:
        print(f"{e['kind']:12s} {e['name']:28s} [{e['status']}] {e['capacity'][:120]}")
    for e in parked:
        print(f"{'parked':12s} {e['name']:28s} [{e['status']}] not counted as cover")
    if not cover:
        print(f"no recorded capacity covers class '{args.cls}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
