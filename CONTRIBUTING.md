# Working in this repo

This repo follows the Greenfield GSI house standard. The standard's job
is to pave the road and stabilise the environment, not to rigidise it:
it exists to enable what follows. It is a supported default, not a cage -
where a repo genuinely needs to diverge, it records the divergence and
owns it.

- Work on short-lived branches off the trunk; merge small and often.
- Deploy only from a committed state. If it is not committed, it does not ship.
- Keep the README's Custody section true. When what this repo is, where it deploys, or how it is recovered changes, update the Custody section in the same change.
- No secrets in commits, ever. If one lands, rotate it first, then clean up. Pull requests are scanned with gitleaks (see .github/workflows/gitleaks.yml) because GitHub's own secret scanning is not available for private repos on the Free plan.

## Enforcement, honestly

On GitHub Free, branch protection, required reviews, required status
checks and CODEOWNERS enforcement are not available for private
repositories. This standard is therefore discipline plus automation:
templates, CI that runs visibly on every pull request, and the merge
discipline above. Nothing in these files should be read as claiming a
server-side gate exists. The rules are written so that, if the org moves
to a paid plan, the same rules become enforceable with no redesign.

## Accounts

One person, one account: work is attributed to the person who did it,
and shared human accounts break that attribution. Flagged exception, for
the owner's decision: the VANTAGEDEVELOPERS shared account still holds
access across the estate. Do not create new shared accounts.
