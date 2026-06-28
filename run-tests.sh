#!/usr/bin/env bash
# Watson Tutor — run the headless regression suite.
# Boots serve.py's handler on a free port, drives it with the cached Playwright
# chromium, exits non-zero on any failure. See test/README.md.
set -euo pipefail
cd "$(dirname "$0")"
exec node test/serve-and-test.mjs "$@"
