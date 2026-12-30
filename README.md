# .github — Greenfield GSI shared CI and org profile

This repository is the Greenfield GSI organisation's shared GitHub home:
it holds the reusable CI workflows every other repo in the org calls,
the org profile, and the community and template files GitHub serves
org-wide from here. It is a company asset of Greenfield Services
International FZCO.

## What lives here

- `.github/workflows/` — the reusable workflows, pinned by callers at
  the `v1` tag: `node-ci.yml`, `laravel-ci.yml`, `python-ci.yml` (the
  shared CI callers), `security-scan.yml` (the reusable gitleaks secret-scan
  gate, VF-STD-SEC-002), `deps-scan.yml`, `provenance.yml` and
  `image-supply-chain.yml`.
- `profile/README.md` — the organisation profile.
- `.github/workflows/gitleaks.yml` — this repo's own pull-request
  secret scan, the same file every conforming repo in the org carries;
  this repo is the reusable gate's source, so its own scan runs the
  gitleaks job directly rather than calling itself.
- The repo-template file set at the root (`.editorconfig`, `.gitignore`,
  `.gitleaks.toml`, `CODEOWNERS`, `CONTRIBUTING.md`, `LICENSE`,
  `foundry.yaml`, `.github/dependabot.yml`,
  `.github/pull_request_template.md`), matching the set
  `greenfield-gsi/repo-template` seeds for every other repo.
- The pre-push secret-scan kit (`.githooks/pre-push`,
  `tools/secret-scan.sh`, `tools/install-hooks.sh`) — see below. It is
  part of the template set and is seeded identically by
  `greenfield-gsi/repo-template`.

## The secret-scan gate — pre-push kit

The PR scan catches a secret after a pull request exists; this kit
stops it on the machine that made it, before the push. Every repo
entered from the template carries:

- `tools/secret-scan.sh` — runs gitleaks (the repo's own
  `.gitleaks.toml`, findings always redacted) over the commits being
  pushed and exits non-zero when the scan is red. Run it standalone
  with `--all` for a full-history scan. If gitleaks is unavailable the
  scan fails closed with install instructions.
- `.githooks/pre-push` — the hook that calls it. Git does not clone
  hooks, so each clone activates it once with
  `tools/install-hooks.sh` (sets `core.hooksPath` to `.githooks`).

A finding is classified by evidence and fixed — a red is a work item,
never background noise. A false positive (an identifier, a test
fixture, a file hash) gets a scoped allowlist entry in
`.gitleaks.toml` with the reason recorded, so the gate learns. A real
secret in unmerged commits is removed from the commits and replaced
with an environment-variable reference; it is rotated only if the
value was ever a live credential. A credential is never committed,
and a real secret is never allowlisted.

Emergency bypass: `git push --no-verify` skips the hook. That is a
known, deliberate hole — merges still pass through the Foundry merge
path (`scripts/merge-gate.ts` in foundry-cockpit), which re-scans and
refuses red, and canon-collect re-scans every repo daily, so a
bypassed red surfaces as remediation work rather than silence.

## Custody

- **Owner:** Greenfield Services International FZCO (company asset). **Repo of record:** company GitHub org `greenfield-gsi` → repo `.github`.
- **What this repo is:** the org's shared-CI source and profile home. It holds no product code and no deployment; other repos consume its workflows by reference (`uses: greenfield-gsi/.github/.github/workflows/<workflow>@v1`).
- **Deployment:** none. Changes take effect for callers when the `v1` tag is moved to the new commit, which is a deliberate release act, not an automatic deploy.
- **Recovery:** `git clone` from the org (all branches and tags).

## Working in this repo

See CONTRIBUTING.md. Note that on GitHub Free, the standard's review
and check rules are discipline plus automation, not server-side
enforcement for private repositories.
