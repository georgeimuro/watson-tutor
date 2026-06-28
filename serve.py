#!/usr/bin/env python3
"""Zero-dependency static server for Watson Tutor on http://localhost:8787

Plain `python3 -m http.server` mis-labels some assets (e.g. .js as
application/octet-stream on systems whose mime database lacks it), and a
naive override that re-sends Content-Type in end_headers() emits the header
*twice*. This handler fixes both: it returns exactly one correct Content-Type
per response by overriding guess_type() only — the base handler sends that
single value for us — with a utf-8 charset on text assets.

Optional high-quality flashcard TTS (r5):
  GET /tts?lang=<lang>&text=<word>  →  audio/mpeg

The endpoint synthesizes neural audio via the SAME voice map and synth code as
the legacy `make_cards.py` (edge-tts for 7 langs, gTTS for Japanese) and caches
each result to disk (`.tts-cache/<lang>/<sha1>.mp3`) so a word is synth'd once.
It is **best-effort and optional**: if neither edge-tts nor gTTS is installed
the endpoint returns 503 and the browser falls back to Web Speech. Install with
`pip install edge-tts gTTS` to enable it. Static serving works unchanged either
way — the server stays zero-dependency until you opt in.
"""
import hashlib
import http.server
import os
import urllib.parse
from pathlib import Path

# extension -> Content-Type. Text assets carry an explicit utf-8 charset.
CONTENT_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js':   'text/javascript; charset=utf-8',
    '.mjs':  'text/javascript; charset=utf-8',
    '.css':  'text/css; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.svg':  'image/svg+xml',
}

# On-disk cache for synthesized flashcard audio, next to this script so it
# survives wherever the server is launched from. Git-ignored.
CACHE_DIR = Path(__file__).resolve().parent / '.tts-cache'

# Reuse make_cards.py's voice map + synth function so there is ONE source of
# truth for the per-language neural voices. Importing it is side-effect-free
# (its CLI lives behind `if __name__ == "__main__"`). If make_cards or its libs
# are unavailable the proxy degrades to "no audio" and the browser uses Web
# Speech — never a hard failure.
try:
    from make_cards import LANGUAGES as TTS_VOICES, generate_audio as _synth
except Exception:  # noqa: BLE001 — any import problem just disables HQ audio
    TTS_VOICES, _synth = {}, None


class UTF8Handler(http.server.SimpleHTTPRequestHandler):
    def guess_type(self, path):
        for ext, ctype in CONTENT_TYPES.items():
            if path.endswith(ext):
                return ctype
        return super().guess_type(path)

    def do_GET(self):
        if self.path == '/tts' or self.path.startswith('/tts?'):
            return self._handle_tts()
        return super().do_GET()

    def _handle_tts(self):
        """Synthesize one word to neural mp3 (disk-cached) or 4xx/5xx so the
        browser can fall back to Web Speech. Never raises out of the handler."""
        try:
            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            lang = (params.get('lang') or [''])[0].strip().lower()
            text = (params.get('text') or [''])[0].strip()
            cfg = TTS_VOICES.get(lang)

            if not text:
                return self.send_error(400, 'missing text')
            if cfg is None:
                # Unknown language (or make_cards unavailable) -> let the client
                # fall back to Web Speech.
                return self.send_error(404, 'unknown language')
            if _synth is None:
                return self.send_error(503, 'tts engine unavailable')

            # Cache key folds in the voice id so a voice change re-synths.
            digest = hashlib.sha1(
                (cfg['voice'] + '|' + text).encode('utf-8')).hexdigest()
            out = CACHE_DIR / lang / (digest + '.mp3')

            if not (out.exists() and out.stat().st_size > 0):
                # generate_audio() is best-effort: it returns False (and warns to
                # stderr) if edge-tts/gTTS is missing or the synth fails.
                if not _synth(text, cfg, out):
                    return self.send_error(
                        503, 'tts synth failed (pip install edge-tts gTTS?)')

            data = out.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'audio/mpeg')
            self.send_header('Content-Length', str(len(data)))
            # The audio for a given word never changes; let the browser keep it.
            self.send_header('Cache-Control', 'public, max-age=31536000, immutable')
            self.end_headers()
            self.wfile.write(data)
        except BrokenPipeError:
            pass  # client navigated away mid-stream; nothing to do
        except Exception as e:  # noqa: BLE001 — a TTS error must not kill serving
            try:
                self.send_error(500, f'tts error: {e}')
            except Exception:
                pass


if __name__ == '__main__':
    port = int(os.environ.get('PORT', '8787'))
    # ThreadingHTTPServer so a 1–2s edge-tts synth never blocks page/asset loads.
    http.server.ThreadingHTTPServer(('', port), UTF8Handler).serve_forever()
