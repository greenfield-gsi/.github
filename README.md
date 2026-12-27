# .github

[One or two sentences: what this is, who it serves, and what state it is in. Write it for a reader who knows nothing about the project.]

## About this template

This repo starts from the Greenfield GSI repo template. The template's
job is to pave the road and stabilise the environment, not to rigidise
it: the standard exists to enable what follows. Treat its files as a
supported default - keep what serves the repo, and where the repo must
diverge, record the divergence rather than quietly drifting. Note that
on GitHub Free, the standard's review and check rules are discipline
plus automation, not server-side enforcement for private repositories
(see CONTRIBUTING.md).

## Custody

- **Owner:** [Company entity] (company asset). **Repo of record:** company GitHub org `greenfield-gsi` → repo `[repo-name]`.
- **What this repo is:** [The single sentence of truth about this codebase: what it holds, what it does not hold, and where anything related lives if it is not here.]
- **Deployment:** [Where it runs, and from what. Deploy only from a committed state.]
- **Recovery:** `git clone` from the org (all branches) [plus any host or data copies, named].
- **Excluded from version control (by design):** `node_modules`, databases, `.env*`, build output.

## Layout

- `[folder]/` - [what lives there]

## Run

[The shortest path from clone to running: install, configure, start. Name the commands.]

## Status

[Live / in build / prototype / retired, and the date this line was last true.]
