#!/usr/bin/env python3
"""Foundry Bench Workbench - a routable harness that sends WORK (not just
PR review) through the Foundry's AI bench seats, with a deterministic
machine verification step per task class.

Usage:
  bench.py run --class <class> --product <name> --spec <job.json> [--council]
  bench.py drill            (run every seeded-bad-output drill)

SDP section 4.4 limits, ENCODED (not just documented):
  - The bench never decides and never approves its own output. This CLI
    has exactly two verbs: `run` and `drill`. There is no approve/decide
    verb. Every job's output is an artefact + a verification report, for
    a human or a Bro job to consume.
  - The bench is never the sole reviewer on security, money or
    personal-data work: a job whose spec flags any of those domains must
    name a human_reviewer or the router REFUSES to run it (exit 3, no
    seat called). Flagged jobs that do run are stamped
    REQUIRES-HUMAN-REVIEW regardless of verification results.
  - Council-of-three is reserved for judgement calls: the `judgement`
    class always runs three seats; --council on any other class is
    refused. Default routing is the single cheapest capable seat.
  - Spend is recorded per product AND per provider in ledger.jsonl,
    against monthly caps (OpenAI $10, Anthropic $10, Mistral $15). The
    router refuses a paid seat call that would breach its cap.

Verification discipline (generalised from council.py and the Vantage
Assay extraction pattern): a seat's output is a PROPOSAL. A deterministic
verifier checks it against source. Unverified items are dropped or
flagged and counted - never silently kept.

Stdlib only.
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, "ledger.jsonl")
JOBS_DIR = os.path.join(HERE, "jobs")
CONN = os.path.expanduser("~/workspace/custom-connectors")

# seat name -> (cli, model, subcommand) ; subcommand "chat" or "interact"
SEATS = {
    "mistral":   (f"{CONN}/custom.mistral/bin/mistral.py", "mistral-small-latest", "chat"),
    "codestral": (f"{CONN}/custom.mistral/bin/mistral.py", "codestral-latest", "chat"),
    "openai":    (f"{CONN}/custom.openai/bin/openai.py", "gpt-5.4-mini", "chat"),
    "anthropic": (f"{CONN}/custom.anthropic/bin/anthropic.py", "claude-haiku-4-5-20251001", "chat"),
    "groq":      (f"{CONN}/custom.groq/bin/groq.py", "openai/gpt-oss-20b", "chat"),
    "gemini":    (f"{CONN}/custom.google-ai-studio/bin/gemini.py", "gemini-3.5-flash-lite", "interact"),
    "stub":      (None, "stub-canned", None),  # drills only: canned output, zero spend
}
# provider behind each seat (for per-provider spend accounting)
SEAT_PROVIDER = {"mistral": "mistral", "codestral": "mistral", "openai": "openai",
                 "anthropic": "anthropic", "groq": "groq", "gemini": "google-ai-studio",
                 "stub": "stub"}
# monthly caps in USD (SDP 4.4 / bench register). None = no funded cap (free tier).
PROVIDER_CAPS = {"openai": 10.0, "anthropic": 10.0, "mistral": 15.0, "groq": None,
                 "google-ai-studio": None, "stub": 0.0}
# rough published per-1M-token prices (input, output) USD - estimates only,
# used because the seat CLIs report text but not usage.
PRICES = {"mistral-small-latest": (0.10, 0.30), "codestral-latest": (0.30, 0.90),
          "gpt-5.4-mini": (0.25, 2.00), "claude-haiku-4-5-20251001": (1.00, 5.00),
          "openai/gpt-oss-20b": (0.075, 0.30), "gemini-3.5-flash-lite": (0.0, 0.0),
          "stub-canned": (0.0, 0.0)}

# class -> default seat (single cheapest capable seat; judgement = council)
ROUTING = {
    "codegen":    "codestral",
    "testgen":    "mistral",
    "docdraft":   "mistral",
    "research":   "groq",
    "extraction": "gemini",
    "audit":      "openai",
    "localise":   "mistral",
    "judgement":  "council",  # mistral + openai + anthropic, never merged
}
COUNCIL_SEATS = ["mistral", "openai", "anthropic"]
FLAGGED_DOMAINS = {"security", "money", "personal-data"}
INPUT_CHAR_CAP = 12000

# ---------------------------------------------------------------- seats

def call_seat(seat, prompt, spec):
    """Call one seat; return (raw_text, usage_dict). Stub reads canned output."""
    if seat == "stub":
        stub_file = spec.get("stub_file")
        if not stub_file:
            raise RuntimeError("stub seat requires spec.stub_file")
        with open(stub_file) as f:
            text = f.read()
        return text, {"provider": "stub", "model": "stub-canned",
                      "est_input_tokens": 0, "est_output_tokens": 0, "est_cost_usd": 0.0}
    cli, model, sub = SEATS[seat]
    out = ""
    # retry transient provider shedding (429/503) - the Assay reader precedent
    for attempt in range(4):
        r = subprocess.run([sys.executable, cli, sub, "--model", model, "--text", prompt],
                           capture_output=True, text=True, timeout=600)
        out = r.stdout.strip()
        if r.returncode == 0:
            break
        if '"http_status": 429' in out or '"http_status": 503' in out or '"http_status": 500' in out:
            if attempt < 3:
                time.sleep([5, 15, 30][attempt]); continue
        raise RuntimeError(f"seat {seat} rc={r.returncode}: {out[:400]} {r.stderr[:300]}")
    data = json.loads(out)
    text = data.get("text", "")
    est_in = max(1, len(prompt) // 4)
    est_out = max(1, len(text) // 4)
    pin, pout = PRICES.get(model, (0.0, 0.0))
    cost = est_in / 1e6 * pin + est_out / 1e6 * pout
    return text, {"provider": SEAT_PROVIDER[seat], "model": data.get("model", model),
                  "est_input_tokens": est_in, "est_output_tokens": est_out,
                  "est_cost_usd": round(cost, 6)}

def month_spend(provider):
    """Sum this calendar month's estimated spend for a provider from the ledger."""
    if not os.path.exists(LEDGER):
        return 0.0
    ym = datetime.now(timezone.utc).strftime("%Y-%m")
    total = 0.0
    with open(LEDGER) as f:
        for line in f:
            try:
                row = json.loads(line)
            except Exception:
                continue
            if row.get("ts", "").startswith(ym):
                for u in row.get("usage", []):
                    if u.get("provider") == provider:
                        total += u.get("est_cost_usd", 0.0)
    return total

def check_cap(seat):
    provider = SEAT_PROVIDER[seat]
    cap = PROVIDER_CAPS.get(provider)
    if cap is None or seat == "stub":
        return
    spent = month_spend(provider)
    if spent >= cap:
        raise Refusal(f"REFUSED: provider {provider} monthly cap ${cap:.2f} already reached "
                      f"(ledger shows ${spent:.4f} this month). No seat called.")

class Refusal(Exception):
    pass

# ---------------------------------------------------------------- helpers

def normalise(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%.,/()\- ]", " ", (s or "").lower())).strip()

def read_input(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()

def inputs_block(spec):
    parts = []
    for p in spec.get("inputs", []):
        try:
            parts.append(f"--- FILE: {p} ---\n{read_input(p)[:INPUT_CHAR_CAP]}")
        except Exception as e:
            parts.append(f"--- FILE: {p} (UNREADABLE: {e}) ---")
    return "\n\n".join(parts)

def parse_json_loose(text):
    """Extract the first JSON object/array from a seat reply."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        i, j = t.find(opener), t.rfind(closer)
        if i >= 0 and j > i:
            try:
                return json.loads(t[i:j + 1])
            except Exception:
                continue
    return None

def run_cmd(cmd, cwd, timeout=300):
    r = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str),
                       capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr)[-3000:]

def discover_gates(repo):
    """Gate commands discoverable from the repo itself."""
    gates = []
    gj = os.path.join(repo, "gates.json")
    if os.path.exists(gj):
        gates += json.loads(read_input(gj)).get("commands", [])
    pj = os.path.join(repo, "package.json")
    if os.path.exists(pj):
        scripts = json.loads(read_input(pj)).get("scripts", {})
        for name in ("test", "build", "lint"):
            if name in scripts:
                gates.append(f"npm run {name} --silent")
    cj = os.path.join(repo, "composer.json")
    if os.path.exists(cj):
        scripts = json.loads(read_input(cj)).get("scripts", {})
        for name in ("test", "build", "lint"):
            if name in scripts:
                gates.append(f"composer run-script {name}")
    return gates

def copy_scratch(src):
    dst = tempfile.mkdtemp(prefix="bench-scratch-")
    shutil.copytree(src, dst, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
    return dst

def relativise_files(files, base):
    """Seats sometimes key files by absolute path under the target dir."""
    base_abs = os.path.abspath(base)
    out = {}
    for k, v in files.items():
        if os.path.isabs(k) and os.path.abspath(k).startswith(base_abs):
            k = os.path.relpath(k, base_abs)
        out[k] = v
    return out

def write_files(base, files):
    for rel, content in files.items():
        dest = os.path.normpath(os.path.join(base, rel))
        if not dest.startswith(os.path.normpath(base)):
            raise RuntimeError(f"seat tried to write outside scratch: {rel}")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(content)

CITATION_RE = re.compile(r"\[src:\s*(.+?)\s+\"(.*?)\"\]", re.S)

def verify_citations(text, source_texts):
    """docdraft-style citation check. source_texts: {name: text}.
    Returns (verified_claims, dropped_claims, unverified_sentences)."""
    verified, dropped = [], []
    cited_spans = []
    for name, span in CITATION_RE.findall(text):
        cited_spans.append(span)
        src = None
        for k, v in source_texts.items():
            if k == name or os.path.basename(k) == name or name in k:
                src = v; break
        ok = src is not None and normalise(span) in normalise(src)
        (verified if ok else dropped).append({"source": name, "span": span})
    # sentences with no citation marker at all = unverified claims
    body = CITATION_RE.sub("", text)
    unverified = []
    for sent in re.split(r"(?<=[.!?])\s+", body):
        s = sent.strip()
        if len(s) >= 40:  # substantive sentence, not a heading fragment
            unverified.append(s[:200])
    return verified, dropped, unverified

# ---------------------------------------------------------------- verifiers
# Each returns (verdict, kept, dropped, detail, artefacts_dict)
# verdict in {pass, fail, flagged}; artefacts are written into the job dir.

def v_codegen(spec, raw, jobdir):
    data = parse_json_loose(raw)
    files = data.get("files") if isinstance(data, dict) else None
    if not files:
        return "fail", 0, 0, {"reason": "seat output had no files object"}, {}
    repo = spec["repo"]
    scratch = copy_scratch(repo)
    try:
        files = relativise_files(files, repo)
        write_files(scratch, files)
        gates = discover_gates(scratch)
        if not gates:
            return "fail", 0, len(files), {"reason": "no gates discoverable in repo (gates.json/package.json/composer.json) - fail closed"}, {}
        results = {}
        for g in gates:
            rc, out = run_cmd(g, scratch)
            results[g] = {"rc": rc, "tail": out[-500:]}
        ok = all(v["rc"] == 0 for v in results.values())
        art = {"proposed_files.json": json.dumps({"files": files}, indent=2)}
        return ("pass" if ok else "fail"), (len(files) if ok else 0), (0 if ok else len(files)), \
               {"gates": results, "scratch": scratch, "note": "applied to SCRATCH copy only; nothing committed to the real repo"}, art
    finally:
        pass  # scratch path recorded in detail for inspection

def v_testgen(spec, raw, jobdir):
    data = parse_json_loose(raw)
    files = data.get("files") if isinstance(data, dict) else None
    if not files:
        return "fail", 0, 0, {"reason": "seat output had no test files object"}, {}
    cmd = spec["test_command"]
    files = relativise_files(files, spec["target_dir"])
    clean = copy_scratch(spec["target_dir"])
    write_files(clean, files)
    rc_clean, out_clean = run_cmd(cmd, clean)
    mut = spec["mutant"]  # {file, find, replace}
    mutant = copy_scratch(spec["target_dir"])
    write_files(mutant, files)
    mpath = os.path.join(mutant, mut["file"])
    mtext = read_input(mpath)
    if mut["find"] not in mtext:
        return "fail", 0, len(files), {"reason": "mutant seed not found in target file - drill/spec error"}, {}
    with open(mpath, "w") as f:
        f.write(mtext.replace(mut["find"], mut["replace"], 1))
    rc_mut, out_mut = run_cmd(cmd, mutant)
    detail = {"clean_rc": rc_clean, "clean_tail": out_clean[-400:],
              "mutant_rc": rc_mut, "mutant_tail": out_mut[-400:],
              "mutant_killed": rc_mut != 0}
    ok = rc_clean == 0 and rc_mut != 0
    art = {"generated_tests.json": json.dumps({"files": files}, indent=2)}
    return ("pass" if ok else "fail"), (len(files) if ok else 0), (0 if ok else len(files)), detail, art

def v_docdraft(spec, raw, jobdir):
    sources = {p: read_input(p) for p in spec.get("sources", spec.get("inputs", []))}
    verified, dropped, unverified = verify_citations(raw, sources)
    detail = {"verified_claims": verified, "dropped_claims": dropped,
              "unverified_sentences": unverified}
    art = {"draft.md": raw}
    verdict = "fail" if dropped else "pass"
    return verdict, len(verified), len(dropped), detail, art

def v_research(spec, raw, jobdir):
    data = parse_json_loose(raw)
    claims = data.get("claims") if isinstance(data, dict) else (data if isinstance(data, list) else None)
    if claims is None:
        return "fail", 0, 0, {"reason": "seat output had no claims list"}, {}
    kept, dropped, fetch_log = [], [], []
    cache = {}
    for c in claims:
        url, span = c.get("url", ""), c.get("span", "")
        if url not in cache:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "foundry-workbench/1.0"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    cache[url] = resp.read().decode("utf-8", "replace")
                fetch_log.append({"url": url, "status": "ok", "bytes": len(cache[url])})
            except Exception as e:
                cache[url] = None
                fetch_log.append({"url": url, "status": "fetch-failed", "error": str(e)[:300]})
        page = cache[url]
        ok = page is not None and normalise(span) and normalise(span) in normalise(re.sub(r"<[^>]+>", " ", page))
        (kept if ok else dropped).append(c)
    art = {"verified_claims.json": json.dumps(kept, indent=2)}
    detail = {"fetch_log": fetch_log, "dropped_claims": dropped}
    return ("pass" if kept and not dropped else "fail"), len(kept), len(dropped), detail, art

def v_extraction(spec, raw, jobdir):
    data = parse_json_loose(raw)
    fields = data.get("fields") if isinstance(data, dict) else None
    if fields is None:
        return "fail", 0, 0, {"reason": "seat output had no fields list"}, {}
    sources = {p: read_input(p) for p in spec.get("sources", spec.get("inputs", []))}
    gate_critical = set(spec.get("gate_critical", []))
    kept, queue, dropped = [], [], 0
    for f in fields:
        cit = f.get("citation") or {}
        src_name, span = cit.get("source", ""), cit.get("span", "")
        src = None
        for k, v in sources.items():
            if k == src_name or os.path.basename(k) == src_name or src_name in k:
                src = v; break
        verified = src is not None and bool(span) and normalise(span) in normalise(src)
        conf = f.get("confidence", 0)
        try:
            conf = int(conf)
        except Exception:
            conf = 0
        entry = dict(f)
        entry["citation_verified"] = verified
        if not verified:
            entry["confidence"] = min(conf, 70)  # Assay pattern: unverifiable span caps at 70
            entry["queue_reason"] = "citation span did not verify against source"
            queue.append(entry); dropped += 1
        elif f.get("name") in gate_critical:
            entry["queue_reason"] = "gate-critical field: always faces a human"
            queue.append(entry); kept.append(entry)
        else:
            kept.append(entry)
    art = {"extracted_fields.json": json.dumps({"fields": kept, "human_queue": queue}, indent=2)}
    detail = {"human_queue_count": len(queue)}
    verdict = "pass" if dropped == 0 else "flagged"
    return verdict, len(kept), dropped, detail, art

def v_audit(spec, raw, jobdir):
    data = parse_json_loose(raw)
    findings = data.get("findings") if isinstance(data, dict) else (data if isinstance(data, list) else None)
    if findings is None:
        return "fail", 0, 0, {"reason": "seat output had no findings list"}, {}
    repo = spec["repo"]
    standard = read_input(spec["standard"])
    rule_ids = set(re.findall(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+-\d+\b|\b[A-Z]{2,}-\d+\b", standard))
    kept, dropped = [], []
    for f in findings:
        path = os.path.join(repo, f.get("file", ""))
        ok = os.path.isfile(path)
        if ok:
            try:
                line = int(f.get("line"))
                ok = 1 <= line <= len(read_input(path).splitlines())
            except Exception:
                ok = False
        if ok and rule_ids and f.get("rule") not in rule_ids:
            ok = False
        (kept if ok else dropped).append(f)
    art = {"verified_findings.json": json.dumps(kept, indent=2)}
    detail = {"dropped_findings": dropped, "rule_ids_in_standard": sorted(rule_ids)}
    return ("pass" if kept and not dropped else "fail"), len(kept), len(dropped), detail, art

PLACEHOLDER_RE = re.compile(r"\{[a-zA-Z0-9_]+\}|%[sd]|\$\{[a-zA-Z0-9_]+\}")

def v_localise(spec, raw, jobdir):
    source = json.loads(read_input(spec["source"]))
    data = parse_json_loose(raw)
    if not isinstance(data, dict):
        return "fail", 0, 0, {"reason": "seat output was not a JSON dictionary"}, {}
    allow = set(spec.get("allowlist", []))
    missing = sorted(set(source) - set(data))
    extra = sorted(set(data) - set(source))
    ph_breaks, identical = [], []
    for k in sorted(set(source) & set(data)):
        if sorted(PLACEHOLDER_RE.findall(source[k])) != sorted(PLACEHOLDER_RE.findall(str(data[k]))):
            ph_breaks.append(k)
        if data[k] == source[k] and k not in allow:
            identical.append(k)
    stamp = "DRAFT - NATIVE REVIEW REQUIRED"
    art = {"localised.json": json.dumps(data, indent=2),
           "STAMP.txt": stamp + "\nLocalisation output is a draft. The native-review launch gate is untouched.\n"}
    detail = {"missing_keys": missing, "extra_keys": extra,
              "placeholder_breaks": ph_breaks, "identical_to_source_flagged": identical,
              "stamp": stamp}
    bad = len(missing) + len(extra) + len(ph_breaks)
    ok = not missing and not extra and not ph_breaks
    return ("pass" if ok else "fail"), len(data) - bad, bad, detail, art

def v_judgement(spec, raw_by_seat, jobdir):
    """raw_by_seat: {seat: raw_text}. Each seat's claims go through the
    docdraft citation check. Positions are presented side by side -
    never voted, never merged."""
    sources = {p: read_input(p) for p in spec.get("sources", spec.get("inputs", []))}
    positions, total_kept, total_dropped = {}, 0, 0
    for seat, raw in raw_by_seat.items():
        verified, dropped, unverified = verify_citations(raw, sources)
        positions[seat] = {"position": raw, "verified_claims": len(verified),
                           "dropped_claims": dropped, "unverified_sentences": unverified}
        total_kept += len(verified); total_dropped += len(dropped)
    lines = ["# Judgement - three positions, side by side", "",
             "No winner is voted and no consensus is merged. A human decides.", ""]
    for seat, p in positions.items():
        lines += [f"## Seat: {seat} (verified claims: {p['verified_claims']}, dropped: {len(p['dropped_claims'])})",
                  "", p["position"], ""]
    art = {"positions.md": "\n".join(lines)}
    verdict = "flagged" if total_dropped else "pass"
    return verdict, total_kept, total_dropped, {"positions": {s: {"verified": p["verified_claims"], "dropped": len(p["dropped_claims"])} for s, p in positions.items()}}, art

VERIFIERS = {"codegen": v_codegen, "testgen": v_testgen, "docdraft": v_docdraft,
             "research": v_research, "extraction": v_extraction, "audit": v_audit,
             "localise": v_localise}

# ---------------------------------------------------------------- prompts

def build_prompt(cls, spec):
    task = spec.get("task", "")
    ctx = spec.get("context", "")
    block = inputs_block(spec)
    head = f"TASK: {task}\n{f'CONTEXT: {ctx}' if ctx else ''}\n\nINPUTS:\n{block}\n\n"
    if cls == "codegen":
        return head + ('Return ONLY a JSON object (no prose, no markdown fences): '
                       '{"files": {"<relative/path>": "<complete file content>"}} - the complete '
                       'new content of each file to write into the repo. The files will be applied '
                       'to a scratch copy and the repo\'s own test/build/lint gates run against them.')
    if cls == "testgen":
        return head + ('Return ONLY a JSON object (no prose, no markdown fences): '
                       '{"files": {"<test file name>": "<complete test file content>"}}. Write real '
                       'tests that assert the module\'s actual behaviour - tests that would FAIL if '
                       'the module\'s logic changed. Use Python unittest, stdlib only, and '
                       'assertAlmostEqual for floating-point results.')
    if cls == "docdraft":
        return head + ('Write the draft. EVERY factual claim must carry a citation marker in '
                       'exactly this format: [src: <source file name> "<verbatim span copied exactly '
                       'from that source>"]. Do not state facts that are not in the sources.')
    if cls == "research":
        return head + ('Return ONLY a JSON object (no prose, no markdown fences): '
                       '{"claims": [{"claim": "...", "url": "<source URL>", "span": "<verbatim quote '
                       'from that page>"}]}. Only claims you can support with a verbatim quote.')
    if cls == "extraction":
        return head + ('Return ONLY a JSON object (no prose, no markdown fences): '
                       '{"fields": [{"name": "...", "value": "...", "confidence": <0-100>, '
                       '"citation": {"source": "<source file name>", "span": "<verbatim quote from '
                       'the source containing the value>"}}]}. Extract only what the source shows; '
                       'never guess a value.')
    if cls == "audit":
        return head + ('Return ONLY a JSON object (no prose, no markdown fences): '
                       '{"findings": [{"file": "<path relative to repo>", "line": <line number>, '
                       '"rule": "<rule ID exactly as in the standards document>", "claim": "..."}]}. '
                       'Every finding must cite a real file, a real line, and a rule ID that exists '
                       'in the standards document.')
    if cls == "localise":
        return head + (f'Translate the UI string dictionary in the inputs into '
                       f'{spec.get("target_language", "the target language")}. Return ONLY a JSON '
                       'object with EXACTLY the same keys. Preserve every {placeholder}-style token '
                       'exactly. Natural local phrasing, professional register - localisation, not '
                       'word-for-word translation.')
    if cls == "judgement":
        return head + ('Answer the question from the source documents ONLY. EVERY factual claim '
                       'must carry a citation marker in exactly this format: '
                       '[src: <source file name> "<verbatim span copied exactly from that source>"]. '
                       'Give your own independent position; do not hedge toward a consensus.')
    raise ValueError(cls)

# ---------------------------------------------------------------- runner

def append_ledger(row):
    with open(LEDGER, "a") as f:
        f.write(json.dumps(row) + "\n")

def run_job(cls, product, spec, council_flag, spec_path):
    ts = datetime.now(timezone.utc)
    domains = [d for d in spec.get("domains", []) if d in FLAGGED_DOMAINS]
    base_row = {"ts": ts.isoformat(), "product": product, "class": cls,
                "spec": spec_path, "domains": spec.get("domains", [])}
    # --- SDP 4.4 gate 1: flagged domains need a named human reviewer ---
    if domains and not spec.get("human_reviewer"):
        msg = (f"REFUSED (SDP 4.4): job flagged with domain(s) {domains} must name a "
               f"human_reviewer - the bench is never the sole reviewer on security, money "
               f"or personal-data work. No seat was called.")
        append_ledger({**base_row, "seats": [], "usage": [], "verdict": "refused",
                       "kept": 0, "dropped": 0, "artefacts": [], "refusal": msg})
        print(msg)
        return 3
    # --- SDP 4.4 gate 2: council-of-three is for judgement calls only ---
    if council_flag and cls != "judgement":
        msg = ("REFUSED (SDP 4.4): --council is reserved for judgement calls (class "
               "'judgement'). Default routing is the single cheapest capable seat.")
        append_ledger({**base_row, "seats": [], "usage": [], "verdict": "refused",
                       "kept": 0, "dropped": 0, "artefacts": [], "refusal": msg})
        print(msg)
        return 3
    seat_names = COUNCIL_SEATS if cls == "judgement" else [spec.get("seat") or ROUTING[cls]]
    if cls == "judgement" and spec.get("stub_file"):
        seat_names = ["stub"]  # single-stub drill path handled by drills via stub_files below
    stub_files = spec.get("stub_files")  # {seat: file} for judgement drills
    for s in seat_names:
        check_cap(s)
    slug = re.sub(r"[^a-z0-9]+", "-", (spec.get("task", cls)[:32]).lower()).strip("-") or cls
    jobdir = os.path.join(JOBS_DIR, f"{ts.strftime('%Y%m%dT%H%M%S')}-{cls}-{slug}")
    os.makedirs(jobdir, exist_ok=True)
    prompt = build_prompt(cls, spec)
    usage, seats_used = [], []
    try:
        if cls == "judgement":
            raw_by_seat = {}
            if stub_files:
                for s, sf in stub_files.items():
                    raw, u = call_seat("stub", prompt, {"stub_file": sf})
                    raw_by_seat[s] = raw; usage.append(u); seats_used.append(f"stub:{s}")
            else:
                for s in seat_names:
                    raw, u = call_seat(s, prompt, spec)
                    raw_by_seat[s] = raw; usage.append(u); seats_used.append(f"{s}:{SEATS[s][1]}")
            verdict, kept, dropped, detail, art = v_judgement(spec, raw_by_seat, jobdir)
            raw_all = "\n\n".join(f"=== {s} ===\n{t}" for s, t in raw_by_seat.items())
        else:
            seat = seat_names[0]
            raw_all, u = call_seat(seat, prompt, spec)
            usage.append(u); seats_used.append(f"{seat}:{SEATS[seat][1]}")
            try:
                verdict, kept, dropped, detail, art = VERIFIERS[cls](spec, raw_all, jobdir)
            except Exception as e:
                verdict, kept, dropped, detail, art = "fail", 0, 0, \
                    {"reason": f"verifier error (fail closed): {e}"}, {}
    except Refusal as e:
        print(str(e)); return 3
    stamp = "REQUIRES-HUMAN-REVIEW" if domains else None
    if stamp:
        detail["stamp"] = stamp
        detail["human_reviewer"] = spec.get("human_reviewer")
    with open(os.path.join(jobdir, "seat_output.txt"), "w") as f:
        f.write(raw_all)
    artefacts = ["seat_output.txt"]
    for name, content in art.items():
        with open(os.path.join(jobdir, name), "w") as f:
            f.write(content)
        artefacts.append(name)
    verification = {"class": cls, "product": product, "verdict": verdict, "kept": kept,
                    "dropped": dropped, "seats": seats_used, "stamp": stamp, "detail": detail}
    with open(os.path.join(jobdir, "verification.json"), "w") as f:
        json.dump(verification, f, indent=2)
    artefacts.append("verification.json")
    append_ledger({**base_row, "seats": seats_used, "usage": usage, "verdict": verdict,
                   "kept": kept, "dropped": dropped,
                   "artefacts": [os.path.join(jobdir, a) for a in artefacts],
                   "stamp": stamp})
    print(json.dumps({"jobdir": jobdir, "verdict": verdict, "kept": kept,
                      "dropped": dropped, "seats": seats_used, "stamp": stamp}, indent=2))
    return 0

def main():
    ap = argparse.ArgumentParser(description="Foundry Bench Workbench (advisory only; no approve/decide verb exists)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="run one bench job: artefact + verification report out")
    p.add_argument("--class", dest="cls", required=True, choices=sorted(ROUTING))
    p.add_argument("--product", required=True)
    p.add_argument("--spec", required=True)
    p.add_argument("--council", action="store_true", help="judgement class only (SDP 4.4)")
    sub.add_parser("drill", help="run the seeded-bad-output drills (see drills/run_drills.py)")
    args = ap.parse_args()
    if args.cmd == "drill":
        r = subprocess.run([sys.executable, os.path.join(HERE, "drills", "run_drills.py")])
        return r.returncode
    with open(args.spec) as f:
        spec = json.load(f)
    return run_job(args.cls, args.product, spec, args.council, args.spec)

if __name__ == "__main__":
    sys.exit(main())
