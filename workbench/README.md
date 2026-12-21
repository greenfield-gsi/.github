# Foundry Bench Workbench

A routable harness that sends **work** (not just PR review) through the
Foundry's AI bench seats, with a deterministic machine verification step
per task class. Generalises two proven patterns: `foundry-tools/council`
(findings verified against source, unverified dropped and counted) and
the Vantage Assay extraction bench (value + citation; an unverifiable
span caps confidence at 70 and routes the field to a human queue).

## Usage

```
python3 bench.py run --class <class> --product <name> --spec <job.json> [--council]
python3 bench.py drill        # seeded-bad-output drills (stub seat, zero spend)
```

A job spec is JSON: `{task, inputs: [file paths], context?, domains: [],
human_reviewer?, seat?, plus class-specific keys}` — `repo` (codegen /
audit), `target_dir` + `test_command` + `mutant` (testgen), `sources`
(docdraft / extraction / judgement), `standard` (audit), `source` +
`target_language` + `allowlist` (localise), `gate_critical` (extraction).

Every job writes `seat_output.txt`, class artefacts and
`verification.json` to `jobs/<timestamp>-<class>-<slug>/`, and appends
one line to `ledger.jsonl` (timestamp, product, class, seats/models,
estimated usage, verdict, kept/dropped, artefact paths, stamp).

## SDP §4.4 limits — encoded, not just documented

- **No approve/decide verb exists.** The CLI has exactly two verbs:
  `run` and `drill`. Output is always an artefact + a verification
  report for a human or Bro job to consume.
- **Never sole reviewer on security / money / personal-data:** a spec
  flagging any of those domains without `human_reviewer` is REFUSED
  (exit 3, no seat called, refusal ledgered). Flagged jobs that run are
  stamped `REQUIRES-HUMAN-REVIEW` regardless of verification results.
- **Council-of-three is reserved for judgement calls:** `--council` on
  any class other than `judgement` is refused. Default routing is the
  single cheapest capable seat per class.
- **Spend caps enforced:** the router refuses a paid call that would
  breach the provider's monthly cap (OpenAI $10, Anthropic $10, Mistral
  $15), summed from the ledger. Seat CLIs report text, not usage, so
  ledger costs are estimates (chars/4 tokens × published per-token
  prices) and labelled as such.

## Classes, routing, verifiers

| Class | Default seat | Verifier (deterministic) |
|---|---|---|
| codegen | Mistral `codestral-latest` | Patch applied to a SCRATCH copy of the repo; the repo's own gates (gates.json / package.json / composer.json scripts) must pass. Nothing is committed to a real repo. |
| testgen | Mistral `mistral-small-latest` | Generated tests must pass against current code AND at least one must fail against a seeded-mutant copy. |
| docdraft | Mistral `mistral-small-latest` | Every `[src: file "span"]` marker's span must exist verbatim (normalised) in the named source; failed markers drop the claim; unmarked substantive sentences are listed as unverified. |
| research | Groq `openai/gpt-oss-20b` | Each claim's URL is fetched (urllib; failures recorded honestly) and its quoted span must appear in the fetched text; unverified claims are dropped from the verified output. |
| extraction | Gemini `gemini-3.5-flash-lite` | Each field's citation span must exist in the source; unverifiable fields are capped at confidence 70 and listed in the human queue; gate-critical fields always queue. |
| audit | OpenAI `gpt-5.4-mini` | Each finding's file must exist, its line must exist, and its rule ID must exist in the cited standard; unverifiable findings dropped and counted. |
| localise | Mistral `mistral-small-latest` | Key-set equality with the source dictionary, placeholder tokens preserved per key, values identical to source flagged (minus the spec's proper-noun allowlist). Output stamped `DRAFT - NATIVE REVIEW REQUIRED`. |
| judgement | Council: Mistral + OpenAI + Anthropic | Each seat's claims pass the docdraft citation check. Output presents the three positions side by side with their verification results — never a voted winner, never a merged consensus. |

Seat notes (measured 22 Dec 2026): Groq's `llama-3.3-70b-versatile` is
not available on this account (404) — the seat uses `openai/gpt-oss-20b`.
Gemini `gemini-3.5-flash` was shedding every call (503); the provider
directs new users to `gemini-3.5-flash-lite`, which answers. Seat calls
retry transient 429/503/500 with backoff (the Assay reader precedent).

## Drills

`drills/run_drills.py` runs one seeded-bad-output fixture per class
through the stub seat (canned output, zero spend) and asserts the
verifier catches it, plus the §4.4 no-reviewer refusal. All 9 drills
must report CAUGHT before a class is called proven.
