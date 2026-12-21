# Foundry AI Council — PR review tooling

Advisory AI council wired into the pull-request flow (Vantage Foundry, Programme Block G).

- `council.py <owner> <repo> <pr-number>` — fetches the PR head via git (`refs/pull/<n>/head`), diffs it against the PR base, calls three independent bench seats (Mistral `mistral-small-latest`, OpenAI `gpt-5.4-mini`, Anthropic `claude-haiku-4-5-20251001`) with the same review prompt (correctness, security, standards conformance; findings must cite file + line from the diff), **verifies every finding against the diff** (cited file must be in the diff; cited line must exist in the diff hunks — dropped findings are counted and reported), then posts ONE issue comment beginning `<!-- foundry-council:<head-sha> -->`, with findings attributed per seat, never merged into a fake consensus.
- `watch.py` — scans all `greenfield-gsi` repos for open PRs, skips PRs whose current head SHA already has a council marker comment, runs `council.py` for the rest, records state in `state.json` beside it. Idempotent.

## The council advises; it does not approve

Per Plan §4.4, the bench advises and reviews; it never approves its own output and is never the sole reviewer on security, money or personal-data changes. The council therefore posts **issue comments only** — never formal approvals, never reviews-with-verdict, never merges.

## Why this runs from the Foundry host, not GitHub-hosted runners

The bench seats are reached through Muse's registered connector store: each provider's API credential lives in that store and is swapped in by the Muse runtime only on approved requests to the registered provider hosts, via the per-provider CLI helpers in `~/workspace/custom-connectors/`. GitHub-hosted runners have no access to that credential store and cannot call the bench helpers — putting the keys in GitHub Actions secrets would duplicate credentials outside the governed store. So the watcher runs on the Foundry host (Muse VM) on a 15-minute estate cron (`foundry-council-watch`), where the connector route exists, and posts back to GitHub through the GitHub connector. This repo (`greenfield-gsi/.github`, `council/`) is the tooling's long-term versioned home; the running copy lives at `~/workspace/foundry-tools/council/` on the Foundry host.

## Cost discipline

Diff input is truncated to ~12,000 characters and each seat is prompted for at most 5 short findings (~800 output tokens), keeping runs far inside the bench spend caps (OpenAI $10/mo, Anthropic $10/mo, Mistral $15/mo).
