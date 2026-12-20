# Security Policy

## Reporting a vulnerability

Do not open a public issue for a security problem.

Report it privately to the repository's maintainers or the
organisation owners through the group's internal channels, with:

- a description of the issue and its possible impact;
- the repository and, if known, the file or commit involved;
- steps to reproduce, if applicable.

You will get an acknowledgement, and the issue will be assessed and
fixed on a priority basis. Please give the team a reasonable window to
remediate before discussing the issue anywhere else.

## Handling secrets

Credentials, keys and tokens never belong in a repository — including
in history, issues or pull requests. Repositories are scanned for
secrets in CI and by periodic history audits. If a secret is found to
have been committed, treat it as compromised: rotate it first, then
clean up.
