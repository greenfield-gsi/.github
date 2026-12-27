#!/usr/bin/env python3
"""Foundry supply-chain vulnerability policy evaluator (Foundry P3, ADD-01).

Reads one or more Trivy JSON reports and applies the estate's recorded
vulnerability policy (VF-SUPPLY-CHAIN-POLICY v1):

  GATE (verdict "blocked"): any CRITICAL vulnerability WITH a fix
    available, in any scan. A blocked build is never published and
    never signed.
  TRIAGE (SECL-03-style): any CRITICAL without a fix and any HIGH.
    Each triage item is recorded with a due date five working days
    from the scan date and closes only as (a) fixed (the vulnerable
    component updated and the rescan clean), (b) not applicable, with
    the evidence recorded, or (c) accepted risk, with the accepter
    and date recorded. An untriaged item past its due date is an open
    gap named in the owning repo's supply-chain record.
  RECORD-ONLY: MEDIUM and below — counted, not itemised.

Working days skip Saturday/Sunday only; no public-holiday calendar is
applied (recorded simplification, policy v1).

Usage:
  policy_eval.py --scan fs=trivy-fs.json --scan image=trivy-image.json \
      --out result.json [--date YYYY-MM-DD]

Writes result.json:
  {verdict, policy, evaluatedAt, counts: {<scan>: {CRITICAL: n, ...}},
   gateFindings: [...], triage: [...]}
Exit code: 0 when the verdict is "pass", 3 when "blocked", 2 on
usage/input errors.
"""
import argparse
import datetime
import json
import sys

POLICY_ID = "VF-SUPPLY-CHAIN-POLICY v1 (Foundry P3, 28 Dec 2026)"
SEVERITIES = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]


def add_working_days(start: datetime.date, days: int) -> datetime.date:
    d = start
    added = 0
    while added < days:
        d += datetime.timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    return d


def iter_vulns(report: dict):
    for result in report.get("Results", []) or []:
        for v in result.get("Vulnerabilities", []) or []:
            yield v


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="append", required=True,
                    help="NAME=path to a Trivy JSON report (repeatable)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default=None,
                    help="scan date YYYY-MM-DD (default: today, UTC)")
    args = ap.parse_args()

    if args.date:
        scan_date = datetime.date.fromisoformat(args.date)
    else:
        scan_date = datetime.datetime.now(datetime.timezone.utc).date()
    due = add_working_days(scan_date, 5).isoformat()

    counts: dict = {}
    gate: list = []
    triage: list = []
    for spec in args.scan:
        if "=" not in spec:
            print(f"bad --scan spec: {spec}", file=sys.stderr)
            return 2
        name, path = spec.split("=", 1)
        try:
            with open(path) as f:
                report = json.load(f)
        except Exception as e:  # missing/corrupt report is an input error
            print(f"cannot read scan {name} ({path}): {e}", file=sys.stderr)
            return 2
        c = {s: 0 for s in SEVERITIES}
        for v in iter_vulns(report):
            sev = (v.get("Severity") or "UNKNOWN").upper()
            if sev not in c:
                sev = "UNKNOWN"
            c[sev] += 1
            fixed = (v.get("FixedVersion") or "").strip()
            item = {
                "id": v.get("VulnerabilityID", ""),
                "pkg": v.get("PkgName", ""),
                "installed": v.get("InstalledVersion", ""),
                "fixed": fixed,
                "severity": sev,
                "scan": name,
            }
            if sev == "CRITICAL" and fixed:
                gate.append(item)
            elif sev in ("CRITICAL", "HIGH"):
                t = dict(item)
                t["state"] = "open"
                t["due"] = due
                triage.append(t)
        counts[name] = c

    verdict = "blocked" if gate else "pass"
    out = {
        "verdict": verdict,
        "policy": POLICY_ID,
        "evaluatedAt": scan_date.isoformat(),
        "counts": counts,
        "gateFindings": gate,
        "triage": triage,
    }
    with open(args.out, "w") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
    print(f"policy verdict: {verdict} "
          f"(gate findings: {len(gate)}, triage items: {len(triage)})")
    return 3 if verdict == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
