#!/usr/bin/env python3
"""Tier S - the subscription tier of the Foundry bench.

Tier M (bench.py) is the metered API bench: prepaid balances, monthly caps,
automated verified pipelines. Tier S is Andrew's flat-rate paid capacity -
his Claude subscription seat(s) and his paid Gemini Pro subscription -
harnessed ONLY through their own agentic surfaces (Claude Code-class tooling
signed into the seat; Gemini via AI Studio) as RESIDENT WORKERS for heavy
interactive build / review / draft labour at $0 marginal cost.

Hard boundaries (encoded, not just documented):
  - A subscription is NOT an API key. This module never scrapes, proxies or
    automates a consumer subscription surface, never handles a credential,
    and never routes subscription capacity into the API bench. `dispatch`
    PREPARES a resident task pack and RECORDS it; a human/resident session
    signed into the seat does the work.
  - SDP 4.4 holds unchanged: the bench never decides, never approves its own
    output, and is never the sole reviewer on security / money /
    personal-data work. A dispatch whose spec flags any of those domains
    must name a human_reviewer or it is REFUSED (exit 3, nothing written
    except the refusal ledger line). Returned resident output faces the SAME
    class verifiers as Tier M (see verify-return, which imports bench.py).
  - Pre-spend rule (Andrew, standing 6 Nov 2026): before any NEW metered
    spend is proposed or loaded, consult the inventory and report existing
    paid capacity that could cover the work class. `check-before-spend`
    is that consultation; bench tooling that proposes spend must attach
    its output.

Usage:
  subscription_tier.py check-before-spend --class <class>
  subscription_tier.py dispatch --class <class> --product <name> --spec <job.json>
  subscription_tier.py verify-return --class <class> --spec <job.json> --output <file>
  subscription_tier.py routing

Stdlib only.
"""
import argparse, importlib.util, json, os, shutil, sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, "ledger.jsonl")
RESIDENT_DIR = os.path.join(HERE, "resident-jobs")
sys.path.insert(0, HERE)
import inventory as inv  # noqa: E402

FLAGGED_DOMAINS = {"security", "money", "personal-data"}

# Routing table. Two forces decide:
#  (a) heavy interactive labour prefers Tier S when a resident seat covers it
#      (flat rate; the seat's agentic surface is built for long, iterative work);
#  (b) automated pipelines stay Tier M regardless (per-call cost is small and
#      automation - not a resident session - is the point).
ROUTING_TABLE = {
    "codegen":    {"prefer": "S", "mode": "resident for large changes; Tier M (codestral) for small automated patches",
                   "why": "heavy interactive build labour; iterative, repo-scale work suits a resident agentic seat"},
    "testgen":    {"prefer": "M", "mode": "automated pipeline stays Tier M",
                   "why": "programmatic gate (clean run + mutant kill) is the point; per-call cost small"},
    "docdraft":   {"prefer": "S", "mode": "resident for long-form; Tier M for short automated drafts",
                   "why": "long-form drafting is heavy interactive labour; citation verifier applies to both tiers"},
    "research":   {"prefer": "S", "mode": "resident for deep research passes; Tier M for automated claim checks",
                   "why": "deep research is heavy interactive labour; the claim verifier applies to both tiers"},
    "extraction": {"prefer": "M", "mode": "automated pipeline stays Tier M regardless",
                   "why": "named automated pipeline (Assay pattern); per-call cost small, automation is the point"},
    "audit":      {"prefer": "S", "mode": "resident for deep passes; Tier M for automated sweeps",
                   "why": "deep audit passes are heavy interactive labour; findings verifier applies to both tiers"},
    "localise":   {"prefer": "M", "mode": "automated pipeline stays Tier M",
                   "why": "mechanical, key-by-key, programmatically verified; per-call cost small"},
    "judgement":  {"prefer": "S", "mode": "resident seats give independent positions; Tier M council-of-three remains the automated route",
                   "why": "judgement calls are the heaviest interactive labour; positions are never voted or merged in either tier"},
}

# Expected return format per class - copied from bench.py's build_prompt /
# verifier contracts, so a resident worker's output drops straight into the
# Tier M verifier unchanged.
EXPECTED_OUTPUT = {
    "codegen": 'A single JSON object, no prose, no markdown fences: {"files": {"<relative/path>": "<complete file content>"}} - the complete new content of each file. The files are applied to a SCRATCH copy and the repo\'s own gates are run against them.',
    "testgen": 'A single JSON object, no prose, no markdown fences: {"files": {"<test file name>": "<complete test file content>"}}. Tests must assert real behaviour (they are run clean and against a mutant).',
    "docdraft": 'The draft in markdown. EVERY factual claim carries a citation marker in exactly this format: [src: <source file name> "<verbatim span copied exactly from that source>"]. Facts not in the sources are not stated.',
    "research": 'A single JSON object, no prose, no markdown fences: {"claims": [{"claim": "...", "url": "<source URL>", "span": "<verbatim quote from that page>"}]}. Only claims supported by a verbatim quote.',
    "extraction": 'A single JSON object, no prose, no markdown fences: {"fields": [{"name": "...", "value": "...", "confidence": <0-100>, "citation": {"source": "<source file name>", "span": "<verbatim quote from the source containing the value>"}}]}. Extract only what the source shows.',
    "audit": 'A single JSON object, no prose, no markdown fences: {"findings": [{"file": "<path relative to repo>", "line": <line number>, "rule": "<rule ID exactly as in the standards document>", "claim": "..."}]}. Every finding cites a real file, a real line, a real rule ID.',
    "localise": 'A single JSON object with EXACTLY the same keys as the source dictionary. Every {placeholder}-style token preserved exactly. Natural local phrasing, professional register.',
    "judgement": 'Your independent position in markdown. EVERY factual claim carries a citation marker in exactly this format: [src: <source file name> "<verbatim span copied exactly from that source>"]. Positions are presented side by side - never voted, never merged.',
}


def append_ledger(row):
    with open(LEDGER, "a") as f:
        f.write(json.dumps(row) + "\n")


def check_before_spend(cls):
    """The pre-spend rule, encoded: consult the inventory BEFORE any new
    metered spend is proposed or loaded, and report existing paid capacity
    that could cover the work class - subscription seats first, then
    prepaid balances, then free tiers."""
    if cls not in ROUTING_TABLE:
        print(f"unknown class '{cls}'; known: {', '.join(sorted(ROUTING_TABLE))}")
        return 2
    cover, parked = inv.covering(cls)
    subs = [e for e in cover if e["kind"] == "subscription"]
    prepaid = [e for e in cover if e["kind"] in ("prepaid", "credit")]
    free = [e for e in cover if e["kind"] == "free-tier"]
    print(f"PRE-SPEND CHECK (Andrew's standing rule, 6 Nov 2026) - class: {cls}")
    print(f"Routing: Tier {ROUTING_TABLE[cls]['prefer']} preferred - {ROUTING_TABLE[cls]['mode']}")
    print()
    print("Existing paid capacity that could cover this class, before any new metered spend:")
    if subs:
        print("  Tier S - subscription seats (flat rate, $0 marginal):")
        for e in subs:
            print(f"    - {e['name']} [{e['status']}]: {e['capacity']}")
    if prepaid:
        print("  Tier M - prepaid balances already loaded (auto-reload off everywhere):")
        for e in prepaid:
            print(f"    - {e['name']} [{e['status']}]: {e['capacity']}")
    if free:
        print("  Free tiers in active use:")
        for e in free:
            print(f"    - {e['name']} [{e['status']}]: {e['capacity']}")
    for e in parked:
        print(f"  Parked (NOT cover): {e['name']} - {e['capacity']}")
    if not cover:
        print("  (none recorded)")
    print()
    if subs:
        verdict = (f"VERDICT: Tier S subscription capacity covers '{cls}' at $0 marginal cost. "
                   "New metered spend for this class is NOT justified until that capacity is shown insufficient for the specific job.")
    elif prepaid:
        verdict = (f"VERDICT: prepaid Tier M balances already cover '{cls}'. "
                   "New metered spend is NOT justified until those balances are shown insufficient for the specific job.")
    elif free:
        verdict = f"VERDICT: free-tier capacity covers '{cls}'. No new spend is justified for this class."
    else:
        verdict = (f"VERDICT: no recorded capacity covers '{cls}'. A spend proposal may proceed - "
                   "and must attach this check result.")
    print(verdict)
    print("Bench tooling that proposes spend must attach this check result to the proposal.")
    return 0


def dispatch(cls, product, spec_path):
    if cls not in ROUTING_TABLE:
        print(f"unknown class '{cls}'; known: {', '.join(sorted(ROUTING_TABLE))}")
        return 2
    with open(spec_path) as f:
        spec = json.load(f)
    ts = datetime.now(timezone.utc)
    domains = [d for d in spec.get("domains", []) if d in FLAGGED_DOMAINS]
    base = {"ts": ts.isoformat(), "tier": "S", "seat": "subscription",
            "product": product, "class": cls, "spec": spec_path, "domains": spec.get("domains", [])}
    # SDP 4.4 gate, inherited by Tier S dispatch unchanged.
    if domains and not spec.get("human_reviewer"):
        msg = (f"REFUSED (SDP 4.4): job flagged with domain(s) {domains} must name a "
               f"human_reviewer - the bench is never the sole reviewer on security, money "
               f"or personal-data work. No task pack was prepared.")
        append_ledger({**base, "status": "refused", "spend": "flat-rate $0 marginal", "refusal": msg})
        print(msg)
        return 3
    cover, _parked = inv.covering(cls)
    subs = [e["name"] for e in cover if e["kind"] == "subscription"]
    job_id = f"{ts.strftime('%Y%m%dT%H%M%S')}-{cls}-resident"
    pack = os.path.join(RESIDENT_DIR, job_id)
    os.makedirs(os.path.join(pack, "inputs"), exist_ok=True)
    # Copy the spec and every referenced input that exists on disk.
    shutil.copyfile(spec_path, os.path.join(pack, "job.json"))
    copied = []
    for key in ("inputs", "sources"):
        for p in spec.get(key, []) or []:
            if isinstance(p, str) and os.path.isfile(p):
                dest = os.path.join(pack, "inputs", os.path.basename(p))
                shutil.copyfile(p, dest)
                copied.append(f"inputs/{os.path.basename(p)}")
    for key in ("repo", "target_dir", "source", "standard"):
        if isinstance(spec.get(key), str):
            copied.append(f"{key}: {spec[key]} (referenced in place, not copied)")
    stamp = "REQUIRES-HUMAN-REVIEW" if domains else None
    lines = [
        f"# Resident Task Pack - {cls} for {product}",
        "",
        f"- Job ID: {job_id}",
        f"- Tier: S (subscription, flat rate, $0 marginal spend)",
        f"- Covering subscription seat(s) on record: {', '.join(subs) if subs else 'NONE RECORDED - check inventory before proceeding'}",
        f"- Routing: {ROUTING_TABLE[cls]['mode']} ({ROUTING_TABLE[cls]['why']})",
        f"- Stamp: {stamp or 'none'}",
        (f"- Human reviewer (SDP 4.4, flagged domains {domains}): {spec.get('human_reviewer')}" if domains else "- Human reviewer: not required by domain flags; output is still a proposal for review, never an approval."),
        "",
        "## How this pack is worked",
        "",
        "This pack is worked INSIDE the subscription seat's own agentic surface",
        "(Claude Code-class tooling signed into the company Claude seat, or Gemini",
        "via AI Studio) by a resident session. It is never automated from the API",
        "bench, never proxied, and no credential is handled by the workbench.",
        "Physical home for resident seats, once stood up: the NUC home endpoint",
        "(runbook: ~/workspace/proactivity/nuc-home-endpoint/).",
        "",
        "## Task",
        "",
        spec.get("task", "(no task text in spec - see job.json)"),
        "",
    ]
    if spec.get("context"):
        lines += ["## Context", "", spec["context"], ""]
    lines += ["## Inputs", ""]
    lines += [f"- {c}" for c in copied] or ["- (none referenced)"]
    lines += ["", "## Expected output format (the Tier M class verifier consumes exactly this)", "",
              EXPECTED_OUTPUT[cls], "",
              "Return the output as a single file in this pack directory named `return.txt`",
              "(or the artefact name the verifier writes, per bench.py). Then verify it with:",
              f"  python3 subscription_tier.py verify-return --class {cls} --spec job.json --output return.txt",
              "run from the workbench directory with input paths resolvable (inputs are in ./inputs/).",
              "",
              "## Limits (SDP 4.4)",
              "",
              "- Your output is a PROPOSAL. It is verified deterministically against source",
              "  by the same class verifier Tier M uses; unverified items are dropped or flagged.",
              "- You do not decide, approve, merge, send or spend. A human consumes the",
              "  verification report.",
              ""]
    with open(os.path.join(pack, "task.md"), "w") as f:
        f.write("\n".join(lines))
    row = {**base, "status": "dispatched-resident", "spend": "flat-rate $0 marginal",
           "job_id": job_id, "pack": pack, "seats_on_record": subs, "stamp": stamp}
    append_ledger(row)
    print(json.dumps({"job_id": job_id, "pack": pack, "status": "dispatched-resident",
                      "tier": "S", "spend": "flat-rate $0 marginal", "stamp": stamp}, indent=2))
    return 0


def verify_return(cls, spec_path, output_path):
    """Run the SAME Tier M class verifier (imported from bench.py) against a
    resident worker's returned output. Tier S changes who does the labour,
    never what counts as verified."""
    spec_mod = importlib.util.spec_from_file_location("bench", os.path.join(HERE, "bench.py"))
    bench = importlib.util.module_from_spec(spec_mod)
    spec_mod.loader.exec_module(bench)
    with open(spec_path) as f:
        spec = json.load(f)
    with open(output_path) as f:
        raw = f.read()
    if cls == "judgement":
        verdict, kept, dropped, detail, art = bench.v_judgement(spec, {"resident": raw}, output_path + ".jobdir")
    else:
        fn = bench.VERIFIERS.get(cls)
        if fn is None:
            print(f"bench.py has no verifier for class '{cls}'")
            return 2
        verdict, kept, dropped, detail, art = fn(spec, raw, os.path.dirname(os.path.abspath(output_path)))
    print(json.dumps({"class": cls, "tier_of_labour": "S (resident subscription seat)",
                      "verifier": f"bench.py Tier M verifier for '{cls}'",
                      "verdict": verdict, "kept": kept, "dropped": dropped, "detail": detail}, indent=2, default=str))
    return 0


def main():
    ap = argparse.ArgumentParser(description="Foundry bench Tier S - subscription seats as resident workers (dispatch = prepare + record; never automates a subscription surface)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check-before-spend", help="pre-spend rule: report existing paid capacity covering a class")
    p.add_argument("--class", dest="cls", required=True)
    p = sub.add_parser("dispatch", help="prepare a resident task pack + ledger line (does not run the seat)")
    p.add_argument("--class", dest="cls", required=True)
    p.add_argument("--product", required=True)
    p.add_argument("--spec", required=True)
    p = sub.add_parser("verify-return", help="run the Tier M class verifier against a resident worker's returned output")
    p.add_argument("--class", dest="cls", required=True)
    p.add_argument("--spec", required=True)
    p.add_argument("--output", required=True)
    sub.add_parser("routing", help="print the Tier S / Tier M routing table")
    args = ap.parse_args()
    if args.cmd == "check-before-spend":
        return check_before_spend(args.cls)
    if args.cmd == "dispatch":
        return dispatch(args.cls, args.product, args.spec)
    if args.cmd == "verify-return":
        return verify_return(args.cls, args.spec, args.output)
    for cls, r in ROUTING_TABLE.items():
        print(f"{cls:12s} prefer Tier {r['prefer']}  {r['mode']}\n{'':12s}  why: {r['why']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
