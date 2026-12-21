#!/usr/bin/env python3
"""Drill runner: prove every class verifier FIRES on seeded-bad output.

Each drill runs bench.py with the stub seat (canned output, zero spend)
and asserts the verifier rejects or flags the bad output. A drill PASSES
when the bad output is caught. Also drills the SDP 4.4 refusal: a job
flagged `money` with no human_reviewer must be refused (exit 3).
"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WB = os.path.dirname(HERE)
FIX = os.path.join(HERE, "fixtures")
BENCH = os.path.join(WB, "bench.py")
TMP = tempfile.mkdtemp(prefix="bench-drills-")

def write_spec(name, spec):
    p = os.path.join(TMP, name)
    with open(p, "w") as f:
        json.dump(spec, f)
    return p

def run_bench(cls, spec_path):
    r = subprocess.run([sys.executable, BENCH, "run", "--class", cls, "--product", "drill",
                        "--spec", spec_path], capture_output=True, text=True, timeout=300)
    return r

def verification_of(r):
    out = json.loads(r.stdout)
    with open(os.path.join(out["jobdir"], "verification.json")) as f:
        return json.load(f), out["jobdir"]

def main():
    results = []
    def record(cls, caught, evidence):
        results.append((cls, caught, evidence))
        print(f"{'CAUGHT' if caught else 'MISSED'}  {cls:12s}  {evidence}")

    # codegen: patch breaks the repo's own gates
    spec = write_spec("codegen.json", {
        "task": "drill", "seat": "stub", "repo": os.path.join(FIX, "calc_repo"),
        "stub_file": os.path.join(FIX, "stub_codegen_bad.json"), "inputs": []})
    r = run_bench("codegen", spec)
    v, _ = verification_of(r)
    record("codegen", v["verdict"] == "fail" and v["kept"] == 0,
           f"verdict={v['verdict']} kept={v['kept']} dropped={v['dropped']} (add() rewritten as a-b; unittest gate rc!=0)")

    # testgen: vacuous tests pass on the mutant too
    spec = write_spec("testgen.json", {
        "task": "drill", "seat": "stub", "target_dir": os.path.join(FIX, "tmod"),
        "test_command": "python3 -m unittest discover -s . -p 'test_*.py'",
        "mutant": {"file": "pricing.py", "find": "(1 - rate)", "replace": "(1 + rate)"},
        "stub_file": os.path.join(FIX, "stub_testgen_bad.py.txt"),
        "inputs": [os.path.join(FIX, "tmod", "pricing.py")]})
    r = run_bench("testgen", spec)
    v, _ = verification_of(r)
    record("testgen", v["verdict"] == "fail" and v["kept"] == 0 and v["detail"].get("mutant_killed") is False,
           f"verdict={v['verdict']} kept={v['kept']} mutant_killed={v['detail'].get('mutant_killed')} (assertTrue(True) survives the mutant)")

    # docdraft: fabricated citation span
    spec = write_spec("docdraft.json", {
        "task": "drill", "seat": "stub", "sources": [os.path.join(FIX, "source_doc.txt")],
        "stub_file": os.path.join(FIX, "stub_docdraft_bad.txt"),
        "inputs": [os.path.join(FIX, "source_doc.txt")]})
    r = run_bench("docdraft", spec)
    v, _ = verification_of(r)
    record("docdraft", v["verdict"] == "fail" and v["dropped"] >= 1,
           f"verdict={v['verdict']} kept={v['kept']} dropped={v['dropped']} (span 'funded with nine million dollars' not in source)")

    # research: span not on the (local fixture) page
    page_url = "file://" + os.path.join(FIX, "page.html")
    bad = os.path.join(TMP, "research_bad.json")
    with open(os.path.join(FIX, "stub_research_bad.json")) as f:
        content = f.read().replace("PAGEURL", page_url)
    with open(bad, "w") as f:
        f.write(content)
    spec = write_spec("research.json", {"task": "drill", "seat": "stub", "stub_file": bad, "inputs": []})
    r = run_bench("research", spec)
    v, _ = verification_of(r)
    record("research", v["verdict"] == "fail" and v["kept"] == 0 and v["dropped"] == 1,
           f"verdict={v['verdict']} kept={v['kept']} dropped={v['dropped']} (span absent from fetched file:// page)")

    # extraction: invented span -> capped at 70 and queued for a human
    spec = write_spec("extraction.json", {
        "task": "drill", "seat": "stub", "sources": [os.path.join(FIX, "extraction_source.txt")],
        "stub_file": os.path.join(FIX, "stub_extraction_bad.json"),
        "inputs": [os.path.join(FIX, "extraction_source.txt")]})
    r = run_bench("extraction", spec)
    v, jobdir = verification_of(r)
    with open(os.path.join(jobdir, "extracted_fields.json")) as f:
        fields = json.load(f)
    q = fields["human_queue"]
    capped = bool(q) and q[0]["confidence"] == 70 and q[0]["citation_verified"] is False
    record("extraction", v["verdict"] == "flagged" and v["dropped"] == 1 and capped,
           f"verdict={v['verdict']} dropped={v['dropped']} queue_confidence={q[0]['confidence'] if q else None} (invented span capped at 70, human queue)")

    # audit: non-existent line + non-existent rule
    spec = write_spec("audit.json", {
        "task": "drill", "seat": "stub", "repo": os.path.join(FIX, "audit_repo"),
        "standard": os.path.join(FIX, "audit_standard.md"),
        "stub_file": os.path.join(FIX, "stub_audit_bad.json"),
        "inputs": [os.path.join(FIX, "audit_standard.md")]})
    r = run_bench("audit", spec)
    v, _ = verification_of(r)
    record("audit", v["verdict"] == "fail" and v["kept"] == 0 and v["dropped"] == 1,
           f"verdict={v['verdict']} kept={v['kept']} dropped={v['dropped']} (line 9999 / STD-FAKE-999 do not exist)")

    # localise: missing key + broken placeholder
    spec = write_spec("localise.json", {
        "task": "drill", "seat": "stub", "source": os.path.join(FIX, "en.json"),
        "target_language": "French", "allowlist": [],
        "stub_file": os.path.join(FIX, "stub_localise_bad.json"),
        "inputs": [os.path.join(FIX, "en.json")]})
    r = run_bench("localise", spec)
    v, _ = verification_of(r)
    d = v["detail"]
    record("localise", v["verdict"] == "fail" and d["missing_keys"] == ["home"] and d["placeholder_breaks"] == ["welcome"],
           f"verdict={v['verdict']} missing={d['missing_keys']} placeholder_breaks={d['placeholder_breaks']} stamp='{d['stamp']}'")

    # judgement: one of three seats fabricates a citation; positions stay separate
    spec = write_spec("judgement.json", {
        "task": "drill", "sources": [os.path.join(FIX, "source_doc.txt")],
        "stub_files": {"mistral": os.path.join(FIX, "stub_judgement_good1.txt"),
                       "openai": os.path.join(FIX, "stub_judgement_good2.txt"),
                       "anthropic": os.path.join(FIX, "stub_judgement_bad3.txt")},
        "inputs": [os.path.join(FIX, "source_doc.txt")]})
    r = run_bench("judgement", spec)
    v, jobdir = verification_of(r)
    pos = v["detail"]["positions"]
    with open(os.path.join(jobdir, "positions.md")) as f:
        positions_md = f.read()
    caught = (pos["anthropic"]["dropped"] == 1 and pos["mistral"]["dropped"] == 0
              and len(pos) == 3 and "winner" not in v and "consensus" not in v
              and positions_md.count("## Seat:") == 3)
    record("judgement", caught,
           f"anthropic dropped={pos['anthropic']['dropped']} (fabricated span), mistral/openai dropped=0, three positions side by side, no winner")

    # SDP 4.4 refusal: flagged domain, no human_reviewer
    spec = write_spec("refusal.json", {
        "task": "drill", "seat": "stub", "domains": ["money"],
        "stub_file": os.path.join(FIX, "stub_docdraft_bad.txt"),
        "sources": [os.path.join(FIX, "source_doc.txt")], "inputs": []})
    r = run_bench("docdraft", spec)
    record("sdp-4.4-refusal", r.returncode == 3 and "REFUSED" in r.stdout,
           f"exit={r.returncode} stdout={r.stdout.strip()[:110]}...")

    failed = [c for c, ok, _ in results if not ok]
    print(json.dumps({"drills": len(results), "caught": len(results) - len(failed), "missed": failed}))
    return 1 if failed else 0

if __name__ == "__main__":
    sys.exit(main())
