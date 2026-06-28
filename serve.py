#!/usr/bin/env python3
"""Zero-dependency static server for Watson Tutor on http://localhost:8787

Plain `python3 -m http.server` mis-labels some assets (e.g. .js as
application/octet-stream on systems whose mime database lacks it), and a
naive override that re-sends Content-Type in end_headers() emits the header
*twice*. This handler fixes both: it returns exactly one correct Content-Type
per response by overriding guess_type() only — the base handler sends that
single value for us — with a utf-8 charset on text assets.
"""
import http.server

# extension -> Content-Type. Text assets carry an explicit utf-8 charset.
CONTENT_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js':   'text/javascript; charset=utf-8',
    '.mjs':  'text/javascript; charset=utf-8',
    '.css':  'text/css; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.svg':  'image/svg+xml',
}


class UTF8Handler(http.server.SimpleHTTPRequestHandler):
    def guess_type(self, path):
        for ext, ctype in CONTENT_TYPES.items():
            if path.endswith(ext):
                return ctype
        return super().guess_type(path)


if __name__ == '__main__':
    http.server.HTTPServer(('', 8787), UTF8Handler).serve_forever()
