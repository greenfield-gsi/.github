#!/usr/bin/env python3
"""Foundry AI Council - PR reviewer (advisory comments only, never approvals).

Usage: council.py <owner> <repo> <pr_number>
Fetches PR head via git (refs/pull/<n>/head), diffs against PR base,
calls three independent seats (Mistral, OpenAI, Anthropic) with the same
review prompt, VERIFIES each finding against the diff (cited file must be
in the diff; cited line must exist in the diff hunks), then posts ONE
issue comment via the GitHub connector.
Stdlib only.
"""
import json, os, re, subprocess, sys

GH = "/opt/hatch/bin/github"
CACHE = os.path.expanduser("~/workspace/.envbuild2/council-cache")
SSH = "ssh -i /home/hatch/.ssh/id_ed25519 -o UserKnownHostsFile=/home/hatch/.ssh/known_hosts_github -o IdentitiesOnly=yes"
SEATS = [
    ("Mistral", os.path.expanduser("~/workspace/custom-connectors/custom.mistral/bin/mistral.py"), "mistral-small-latest"),
    ("OpenAI", os.path.expanduser("~/workspace/custom-connectors/custom.openai/bin/openai.py"), "gpt-5.4-mini"),
    ("Anthropic", os.path.expanduser("~/workspace/custom-connectors/custom.anthropic/bin/anthropic.py"), "claude-haiku-4-5-20251001"),
]
DIFF_LIMIT = 12000

def gh(cmd, name, args, timeout=180):
    r = subprocess.run([GH, cmd, "--name", name, "--arguments-json", json.dumps(args)],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"github {name} failed rc={r.returncode}: {r.stdout[:500]} {r.stderr[:500]}")
    outer = json.loads(r.stdout)
    if not outer.get("ok", True):
        raise RuntimeError(f"github {name} not ok: {r.stdout[:500]}")
    content = outer["result"]["content"]
    return json.loads(content[0]["text"])

def git(args, cwd, timeout=300):
    env = dict(os.environ, GIT_SSH_COMMAND=SSH)
    r = subprocess.run(["git"] + args, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr[:800]}")
    return r.stdout

def get_diff(owner, repo, pr_number):
    pr = gh("call-read-tool", "pull_request_read",
            {"method": "get", "owner": owner, "repo": repo, "pullNumber": pr_number})
    head_sha = pr["head"]["sha"]; base_sha = pr["base"]["sha"]
    base_ref = pr["base"]["ref"]
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, repo)
    if not os.path.isdir(os.path.join(path, ".git")):
        os.makedirs(path, exist_ok=True)
        git(["init", "-q"], path)
        git(["remote", "add", "origin", f"git@github.com:{owner}/{repo}.git"], path)
    git(["fetch", "-q", "origin", f"refs/pull/{pr_number}/head:refs/council/head",
         f"+refs/heads/{base_ref}:refs/council/base"], path)
    # Prefer exact SHAs from the API for the diff base/head
    diff = git(["diff", f"{base_sha}...{head_sha}"], path)
    return pr, head_sha, diff

def parse_diff(diff):
    """Return {file: set(new-file line numbers present in hunks)}"""
    files = {}
    cur = None; new_line = None
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            cur = line[6:]; files.setdefault(cur, set())
        elif line.startswith("+++ "):
            cur = None
        elif line.startswith("@@") and cur:
            m = re.search(r"\+(\d+)(?:,(\d+))?", line)
            new_line = int(m.group(1)) if m else None
        elif cur is not None and new_line is not None:
            if line.startswith("+") and not line.startswith("+++"):
                files[cur].add(new_line); new_line += 1
            elif line.startswith("-") and not line.startswith("---"):
                pass
            elif line.startswith("\\"):
                pass
            else:
                files[cur].add(new_line); new_line += 1
    return files

PROMPT = """You are one independent seat on a code-review council. Review the pull-request diff below for correctness, security, and standards conformance.

Return ONLY a JSON array (no prose, no markdown fences) of at most 5 findings, each:
{{"file": "<path exactly as in the diff>", "line": <new-file line number from the diff hunks, or null>, "severity": "high|medium|low", "category": "correctness|security|standards", "message": "<one or two sentences>"}}
Every finding MUST cite a file that appears in the diff and, where you cite a line, that exact line must appear in the diff hunks. If there are no real findings, return [].

DIFF:
{diff}
"""

def call_seat(helper, model, prompt):
    r = subprocess.run([sys.executable, helper, "chat", "--model", model, "--text", prompt],
                       capture_output=True, text=True, timeout=300)
    out = r.stdout.strip()
    if r.returncode != 0:
        raise RuntimeError(f"rc={r.returncode}: {out[:600]} {r.stderr[:300]}")
    data = json.loads(out)
    return data.get("text", "")

def extract_findings(text):
    text = text.strip()
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return []
    try:
        arr = json.loads(m.group(0))
    except Exception:
        return []
    return [f for f in arr if isinstance(f, dict) and f.get("file") and f.get("message")]

def verify(findings, diff_files):
    kept, dropped = [], 0
    for f in findings:
        if f["file"] not in diff_files:
            dropped += 1; continue
        line = f.get("line")
        if line is not None:
            try: line = int(line)
            except Exception: dropped += 1; continue
            if line not in diff_files[f["file"]]:
                dropped += 1; continue
            f["line"] = line
        kept.append(f)
    return kept, dropped

def main():
    if len(sys.argv) != 4:
        print(__doc__); return 2
    owner, repo, pr_number = sys.argv[1], sys.argv[2], int(sys.argv[3])
    pr, head_sha, diff = get_diff(owner, repo, pr_number)
    diff_files = parse_diff(diff)
    truncated = diff[:DIFF_LIMIT]
    prompt = PROMPT.format(diff=truncated)
    sections = []; total_kept = 0; total_dropped = 0; seat_status = {}
    for seat_name, helper, model in SEATS:
        try:
            raw = call_seat(helper, model, prompt)
            findings = extract_findings(raw)
            kept, dropped = verify(findings, diff_files)
            seat_status[seat_name] = {"model": model, "status": "ok", "kept": len(kept), "dropped": dropped}
        except Exception as e:
            kept, dropped = [], 0
            seat_status[seat_name] = {"model": model, "status": "error", "error": str(e)[:600], "kept": 0, "dropped": 0}
        total_kept += len(kept); total_dropped += dropped
        lines = [f"### {seat_name} ({seat_status[seat_name]['model']})"]
        if seat_status[seat_name]["status"] == "error":
            lines.append(f"_Seat error: {seat_status[seat_name]['error']}_")
        elif not kept:
            lines.append("No verified findings.")
        else:
            for f in kept:
                loc = f["file"] + (f":{f['line']}" if f.get("line") else "")
                lines.append(f"- **{f.get('severity','?')} / {f.get('category','?')}** `{loc}` — {f['message']}")
        sections.append("\n".join(lines))
    marker = f"<!-- foundry-council:{head_sha} -->"
    body = "\n".join([
        marker, "",
        "## Foundry AI Council — advisory review",
        "",
        f"PR head: `{head_sha}` · Seats: " + ", ".join(f"{n} ({m})" for n, _, m in SEATS),
        "",
        "**This council advises and does not approve.** It is not a formal review, not an approval, and never the sole reviewer — especially on security, money or personal-data changes. A human reviewer must verify before merging.",
        "",
        f"Verification against source: {total_kept} finding(s) kept, {total_dropped} dropped (cited file/line not present in the diff). Findings are listed per seat, attributed, never merged into a consensus.",
        "",
        "\n\n".join(sections), "",
    ])
    res = gh("call-tool", "add_issue_comment",
             {"owner": owner, "repo": repo, "issue_number": pr_number, "body": body})
    print(json.dumps({"pr": f"{owner}/{repo}#{pr_number}", "head_sha": head_sha,
                      "url": f"https://github.com/{owner}/{repo}/pull/{pr_number}",
                      "kept": total_kept, "dropped": total_dropped,
                      "seats": seat_status, "comment_result": str(res)[:400]}, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
