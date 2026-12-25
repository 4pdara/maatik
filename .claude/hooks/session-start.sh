#!/usr/bin/env bash
# Git does not turn on a repository's hooks after a clone, and every cloud session is a new clone.
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-.}"
git config core.hooksPath .githooks
# On the owner's own computer only the hooks are turned on; the install there is by hand.
if [ "${CLAUDE_CODE_REMOTE:-}" = "true" ]; then bash scripts/setup.sh; fi
