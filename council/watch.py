#!/usr/bin/env python3
"""Foundry Council watcher: scan all greenfield-gsi repos for open PRs,
skip PRs whose current head SHA already carries a council marker comment,
run council.py for the rest, record state in state.json. Idempotent.
Stdlib only."""
import json, os, subprocess, sys, datetime

GH = "/opt/hatch/bin/github"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
OWNER = "greenfield-gsi"
# Optional env cap for a first/proof run: COUNCIL_MAX_PRS=1
MAX_PRS = int(os.environ.get("COUNCIL_MAX_PRS", "0") or 0)

def gh(cmd, name, args, timeout=180):
    r = subprocess.run([GH, cmd, "--name", name, "--arguments-json", json.dumps(args)],
                       capture_output=True, text=True, timeout=timeout)
    outer = json.loads(r.stdout)
    return json.loads(outer["result"]["content"][0]["text"])

def load_state():
    if os.path.exists(STATE):
        with open(STATE) as f: return json.load(f)
    return {"runs": [], "reviewed": {}}

def save_state(s):
    with open(STATE, "w") as f: json.dump(s, f, indent=2)

def main():
    state = load_state()
    run = {"started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "reviewed": [], "skipped": [], "errors": []}
    repos = gh("call-read-tool", "search_repositories", {"query": f"org:{OWNER}", "perPage": 100})
    names = [i["name"] for i in repos.get("items", [])]
    done = 0
    for repo in names:
        try:
            prs = gh("call-read-tool", "list_pull_requests",
                     {"owner": OWNER, "repo": repo, "state": "open", "perPage": 50,
                      "fields": ["number", "title", "head", "html_url"]})
        except Exception as e:
            run["errors"].append({"repo": repo, "stage": "list_prs", "error": str(e)[:400]}); continue
        if isinstance(prs, dict): prs = prs.get("items", [])
        for pr in prs:
            num = pr["number"]; head_sha = (pr.get("head") or {}).get("sha", "")
            key = f"{OWNER}/{repo}#{num}@{head_sha}"
            try:
                comments = gh("call-read-tool", "issue_read",
                              {"method": "get_comments", "owner": OWNER, "repo": repo, "issue_number": num, "perPage": 100})
                if isinstance(comments, dict): comments = comments.get("comments", comments.get("items", []))
                bodies = [c.get("body", "") for c in comments if isinstance(c, dict)]
                if any(f"<!-- foundry-council:{head_sha} -->" in b for b in bodies) or state["reviewed"].get(key):
                    run["skipped"].append(key); continue
            except Exception as e:
                run["errors"].append({"repo": repo, "pr": num, "stage": "comments", "error": str(e)[:400]}); continue
            if MAX_PRS and done >= MAX_PRS:
                run["skipped"].append(key + " (max-prs cap this run)"); continue
            r = subprocess.run([sys.executable, os.path.join(HERE, "council.py"), OWNER, repo, str(num)],
                               capture_output=True, text=True, timeout=1500)
            if r.returncode == 0:
                try: info = json.loads(r.stdout)
                except Exception: info = {"raw": r.stdout[:400]}
                state["reviewed"][key] = info; run["reviewed"].append({"key": key, **info}); done += 1
            else:
                run["errors"].append({"repo": repo, "pr": num, "stage": "council", "error": (r.stdout + r.stderr)[:800]})
    run["finished_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    state["runs"].append(run); save_state(state)
    print(json.dumps(run, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
