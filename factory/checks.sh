#!/usr/bin/env bash
# The repo's checks: set up the worktree, then run the repo's hooks on the
# files the branch changed.
#
# factory/bin/gate runs this script from the main checkout with the job's
# worktree as the working directory. It sets FACTORY_BASE to the base ref, for
# example origin/main. Keep the script non-interactive.
#
# No test runs here. The gate runs the project's test command itself, on the
# test scope in the job's spec. Hooks may rewrite files; the gate then fails
# and names them.
#
# INSTALL.md replaces the two commands below with this repo's own sync command
# and hook runner (pre-commit or prek).
: "${FACTORY_BASE:?run through factory/bin/gate}"
set -euo pipefail

uv sync --frozen
uv run pre-commit run --from-ref "$FACTORY_BASE" --to-ref HEAD
