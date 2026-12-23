#!/usr/bin/env bash
set -euo pipefail

# Install OpenCode CLI in the development container only.
# No API keys are read, written, or transmitted by this installer.
if ! command -v opencode >/dev/null 2>&1; then
  curl -fsSL https://opencode.ai/v2/install | bash
fi

if command -v opencode >/dev/null 2>&1; then
  opencode --version
else
  echo "OpenCode installation did not produce an executable on PATH." >&2
  exit 1
fi
