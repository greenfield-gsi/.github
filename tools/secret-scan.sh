#!/usr/bin/env bash
# secret-scan.sh — the Foundry's pre-push secret scan (VF-STD-SEC-002).
#
# Runs gitleaks over the commits about to be pushed and fails the push
# when the scan is red, so a secret is stopped on the machine that made
# it, before a pull request exists. Findings are always printed
# REDACTED — this script never displays a secret value.
#
# Modes:
#   tools/secret-scan.sh pre-push   (called by .githooks/pre-push;
#                                    reads push ref lines on stdin)
#   tools/secret-scan.sh --all      (full-history scan of this repo)
#   tools/secret-scan.sh            (interactive run: full-history scan)
#
# gitleaks resolution order: $GITLEAKS_BIN, then `gitleaks` on PATH,
# then the pinned docker image the PR gate uses. If none is available
# the scan FAILS CLOSED with install instructions — a gate that cannot
# run must not wave a push through.
#
# Classification of a finding (the remediation loop — a red is a work
# item, never background noise):
#   * False positive (an identifier, a test fixture, a file hash):
#     add an allowlist entry to .gitleaks.toml scoped to the rule, the
#     path and the value's shape, with the reason recorded in a comment.
#     The gate learns; the scan goes green on evidence.
#   * A real secret in unmerged commits: remove it from the commits
#     (edit it out / rewrite the unmerged branch) and reference an
#     environment variable instead. Rotate the credential ONLY if the
#     value was ever a live credential.
#   * Never commit a credential to make the red go away, and never
#     allowlist a real secret.
set -u

cd "$(git rev-parse --show-toplevel)" || exit 1

ZERO=0000000000000000000000000000000000000000
CONFIG_ARGS=()
[ -f .gitleaks.toml ] && CONFIG_ARGS=(--config .gitleaks.toml)

gitleaks_cmd() {
  if [ -n "${GITLEAKS_BIN:-}" ] && [ -x "${GITLEAKS_BIN:-}" ]; then
    printf '%s\n' "$GITLEAKS_BIN"
    return 0
  fi
  if command -v gitleaks >/dev/null 2>&1; then
    command -v gitleaks
    return 0
  fi
  return 1
}

# run_gitleaks <log-opts> — returns gitleaks' exit code.
run_gitleaks() {
  local log_opts="$1" bin
  if bin=$(gitleaks_cmd); then
    if [ -n "$log_opts" ]; then
      "$bin" detect --source . "${CONFIG_ARGS[@]}" --redact \
        --log-opts="$log_opts" --exit-code 1
    else
      "$bin" detect --source . "${CONFIG_ARGS[@]}" --redact --exit-code 1
    fi
    return $?
  fi
  if command -v docker >/dev/null 2>&1; then
    if [ -n "$log_opts" ]; then
      docker run --rm -v "$PWD:/repo" -w /repo ghcr.io/gitleaks/gitleaks:latest \
        detect --source=/repo "${CONFIG_ARGS[@]}" --redact \
        --log-opts="$log_opts" --exit-code 1
    else
      docker run --rm -v "$PWD:/repo" -w /repo ghcr.io/gitleaks/gitleaks:latest \
        detect --source=/repo "${CONFIG_ARGS[@]}" --redact --exit-code 1
    fi
    return $?
  fi
  echo "secret-scan: gitleaks is not available (no \$GITLEAKS_BIN, no" >&2
  echo "gitleaks on PATH, no docker). The gate fails closed: install" >&2
  echo "gitleaks (https://github.com/gitleaks/gitleaks) or set" >&2
  echo "GITLEAKS_BIN to its path, then push again." >&2
  return 2
}

print_guidance() {
  cat >&2 <<'EOF'
secret-scan: the gate is RED — the push is stopped.

Classify each finding by evidence, then fix it (never leave a red as
background noise):
  * False positive (identifier, test fixture, file hash): add a scoped
    allowlist entry to .gitleaks.toml with the reason recorded.
  * Real secret in these unmerged commits: remove it from the commits
    and reference an environment variable instead. Rotate it only if
    the value was ever a live credential.
  * Never allowlist a real secret.

Emergency bypass: git push --no-verify skips this hook. That is a
known, deliberate hole — the Foundry merge path re-scans before any
merge, and canon-collect re-scans every repo daily, so a bypassed red
surfaces as remediation work, not silence.
EOF
}

mode="${1:-}"
status=0
if [ "$mode" = "pre-push" ]; then
  scanned=0
  while read -r local_ref local_sha remote_ref remote_sha; do
    [ -z "${local_ref:-}" ] && continue
    [ "$local_sha" = "$ZERO" ] && continue  # branch deletion: nothing to scan
    scanned=1
    if [ "$remote_sha" = "$ZERO" ]; then
      range="$local_sha --not --remotes"
    else
      range="$local_sha --not $remote_sha"
    fi
    echo "secret-scan: scanning $local_ref (${range})..."
    run_gitleaks "$range" || status=1
  done
  if [ "$scanned" = "0" ]; then
    echo "secret-scan: nothing to scan in this push."
  fi
else
  echo "secret-scan: full-history scan of $(basename "$PWD")..."
  run_gitleaks "" || status=1
fi

if [ "$status" != "0" ]; then
  print_guidance
  exit 1
fi
echo "secret-scan: clean."
exit 0
