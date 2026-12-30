#!/usr/bin/env bash
# install-hooks.sh — activate this repo's Foundry git hooks in this
# clone (git does not clone hooks, so each clone opts in once).
# Sets core.hooksPath to .githooks, which carries the pre-push secret
# scan (VF-STD-SEC-002). Idempotent.
set -eu
cd "$(git rev-parse --show-toplevel)"
git config core.hooksPath .githooks
echo "core.hooksPath = .githooks — the pre-push secret scan is active for this clone."
