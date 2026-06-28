#!/usr/bin/env python3
"""Minimal mock AnkiConnect for testing make_cards.py without installing Anki.

Implements just enough of the AnkiConnect v6 JSON protocol (version, createDeck,
storeMediaFile, addNote) to exercise make_cards.py's live push path. It logs every
action to stderr and to test/out/mock_anki_log.json so the test can assert what was
sent. NOT a substitute for real Anki -- purely a protocol stand-in for CI/testing.
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

LOG = []
NEXT_ID = [1700000000000]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silence default access logging
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(length).decode("utf-8"))
        action, params = req.get("action"), req.get("params", {})
        result, error = None, None

        if action == "version":
            result = 6
        elif action == "createDeck":
            LOG.append({"action": "createDeck", "deck": params.get("deck")})
            result = 1
        elif action == "storeMediaFile":
            LOG.append({"action": "storeMediaFile",
                        "filename": params.get("filename"),
                        "bytes": len(params.get("data", ""))})
            result = params.get("filename")
        elif action == "addNote":
            note = params.get("note", {})
            LOG.append({"action": "addNote", "deck": note.get("deckName"),
                        "tags": note.get("tags"),
                        "front_head": note["fields"]["Front"][:60]})
            result = NEXT_ID[0]
            NEXT_ID[0] += 1
        else:
            error = f"unknown action {action}"

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"result": result, "error": error}).encode("utf-8"))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    httpd = HTTPServer(("127.0.0.1", port), Handler)
    print(f"mock AnkiConnect on :{port}", file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        Path("test/out").mkdir(parents=True, exist_ok=True)
        Path("test/out/mock_anki_log.json").write_text(
            json.dumps(LOG, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
