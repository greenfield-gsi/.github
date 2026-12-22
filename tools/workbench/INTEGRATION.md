# Tier S integration patch for bench.py — for the coordinator to apply

bench.py was still receiving real runs from the workbench stream while the
Tier S extension was built (ledger real-runs at 15:31 UTC, 21 Dec 2026), so
bench.py was NOT edited. The Tier S modules are siblings and already work
standalone:

- `inventory.py` + `inventory.json` — seat inventory, `verify` re-checks sources.
- `subscription_tier.py` — `check-before-spend`, `dispatch`, `verify-return`, `routing`.
  It imports bench.py's VERIFIERS at verify-return time (no bench.py change
  needed) and appends Tier S lines to the same `ledger.jsonl`.

## The one integration worth making in bench.py (exact diff)

Purpose: encode Andrew's pre-spend rule inside Tier M itself — any bench run
that is about to call a PAID seat first surfaces the inventory check result,
so the check is attached to the spend rather than living only in Tier S tooling.

In `run_job`, immediately after the SDP 4.4 council gate and before
`seat_names = ...` is computed, insert:

```python
    # --- Pre-spend rule (Andrew, 6 Nov 2026): before a paid seat is called,
    # surface existing paid capacity covering this class (Tier S first).
    try:
        import inventory as _inv
        _cover, _parked = _inv.covering(cls)
        _subs = [e["name"] for e in _cover if e["kind"] == "subscription"]
        if _subs:
            print(f"PRE-SPEND NOTE: Tier S subscription capacity covers '{cls}' "
                  f"({', '.join(_subs)}). This Tier M run proceeds only as the "
                  f"automated-pipeline route; see subscription_tier.py check-before-spend.")
    except Exception:
        pass  # inventory is advisory here; never block a Tier M pipeline on it
```

And in the ledger row written at the end of `run_job`, add one field:

```python
                   "pre_spend_check": "attached (subscription_tier check-before-spend)" ,
```

placed alongside `"stamp": stamp` in the `append_ledger({...})` call.

That is the whole patch. Everything else — routing table, dispatch,
verify-return, inventory verify — is complete in the sibling modules and
needs no bench.py change.
