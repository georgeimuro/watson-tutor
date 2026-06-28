#!/usr/bin/env bash
# Watson Tutor launcher (Linux): start the static server on :8787 and open the browser.
PORT=8787
URL="http://localhost:${PORT}"

# Work from the repo root (this script's own directory), resolving any symlink.
cd "$(dirname "$(readlink -f "$0")")" || exit 1

# Start the server unless something is already listening on the port.
SERVER_PID=""
if ss -ltn 2>/dev/null | grep -q ":${PORT} "; then
  echo "Watson Tutor is already serving on ${URL}"
else
  echo "Starting Watson Tutor on ${URL} ..."
  python3 serve.py &
  SERVER_PID=$!
  # Wait briefly (up to ~3s) for the port to come up before opening the browser.
  for _ in $(seq 1 15); do
    if ss -ltn 2>/dev/null | grep -q ":${PORT} "; then break; fi
    sleep 0.2
  done
fi

# Open the app in the default browser (Firefox/Chrome/...).
xdg-open "${URL}" >/dev/null 2>&1 || echo "Open ${URL} in your browser."

# If we started the server here, keep it in the foreground so closing this
# window (or Ctrl-C) stops it.
if [ -n "${SERVER_PID}" ]; then
  echo "Server running (PID ${SERVER_PID}). Press Ctrl-C to stop."
  wait "${SERVER_PID}"
fi
