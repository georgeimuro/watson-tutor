#!/usr/bin/env python3
"""make_cards.py -- Watson Tutor: turn a session review into Anki flashcards.

The Watson pipeline is:  Talk -> Review (.md, auto-saved by the app) -> Cards -> Anki.
This script owns the second half. It is deliberately zero-magic and readable.

Two ways to feed it cards:

  1. Standalone (default): point it at a review markdown -- or let it pick the
     newest ~/Downloads/watson_*_review_*.md -- and it parses the vocabulary and
     grammar-correction lines out of the review prose.

  2. As Claude's tool: pass --cards cards.json with already-structured cards
     (etymology, mnemonic, context filled in). Claude does the language smarts;
     this script does the deterministic audio + Anki plumbing. Both paths share
     the exact same audio + push code below.

Audio:  edge-tts for Spanish/Arabic/Russian/Korean/French/English/Chinese,
        gTTS for Japanese (matches CLAUDE.md's documented voices).
Push:   AnkiConnect on http://localhost:8765 (storeMediaFile + addNote).
No Anki running?  Use --dry-run, or let it auto-fall-back: it still generates the
mp3s and writes the would-be notes to a JSON file so the pipeline stays testable.

Run it with the project venv (created during setup):
    ~/.venvs/watson-tutor/bin/python make_cards.py [REVIEW.md] [options]
If you launch it with a plain `python3` that lacks the TTS libs, it transparently
re-execs itself under that venv when present (see _ensure_runtime).
"""

from __future__ import annotations

import argparse
import base64
import datetime as _dt
import json
import os
import re
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

# Where the setup step installs edge-tts + gTTS. Used only for the convenience
# re-exec in _ensure_runtime(); the script works under any interpreter that has
# the libs importable.
DEFAULT_VENV = Path.home() / ".venvs" / "watson-tutor"

DEFAULT_ANKI_URL = "http://localhost:8765"
DEFAULT_DECK_PREFIX = "Watson::Languages"

# Per-language audio voice. `engine` picks the TTS backend; `name` is the
# human-readable label used for the Anki deck/tags and the review header.
# Spanish uses the Mexican voice (Jorge), NOT Chilean -- see CLAUDE.md.
LANGUAGES = {
    "spanish":  {"name": "Spanish",  "engine": "edge", "voice": "es-MX-JorgeNeural"},
    "arabic":   {"name": "Arabic",   "engine": "edge", "voice": "ar-SA-HamedNeural"},
    "russian":  {"name": "Russian",  "engine": "edge", "voice": "ru-RU-DmitryNeural"},
    "japanese": {"name": "Japanese", "engine": "gtts", "voice": "ja"},
    # Sensible defaults for the languages CLAUDE.md supports but doesn't pin a
    # voice for. All native male/neutral neural voices on the edge-tts catalog.
    "korean":   {"name": "Korean",   "engine": "edge", "voice": "ko-KR-InJoonNeural"},
    "french":   {"name": "French",   "engine": "edge", "voice": "fr-FR-HenriNeural"},
    "english":  {"name": "English",  "engine": "edge", "voice": "en-US-GuyNeural"},
    "chinese":  {"name": "Chinese",  "engine": "edge", "voice": "zh-CN-YunxiNeural"},
}

# Words that mark a parenthetical as a part-of-speech tag rather than a reading.
POS_WORDS = {
    "noun", "verb", "adjective", "adverb", "pronoun", "preposition", "conjunction",
    "interjection", "phrase", "expression", "idiom", "particle", "feminine",
    "masculine", "neuter", "transitive", "intransitive", "m.", "f.", "n.",
    "adj", "adj.", "adv", "adv.", "v.", "n", "pl.", "plural",
}

# Kana / CJK detection for telling a Japanese reading apart from a POS tag.
_KANA_RE = re.compile(r"[぀-ヿ一-鿿]")


# --------------------------------------------------------------------------- #
# Runtime bootstrap
# --------------------------------------------------------------------------- #

def _ensure_runtime() -> None:
    """If the TTS libs aren't importable but the project venv has them, re-exec
    under that venv. Keeps `python3 make_cards.py ...` working from anywhere.
    No-op when the libs are already present or the venv is absent."""
    try:
        import edge_tts  # noqa: F401
        import gtts      # noqa: F401
        return
    except ImportError:
        pass
    venv_py = DEFAULT_VENV / "bin" / "python"
    here = Path(sys.executable).resolve()
    if venv_py.exists() and here != venv_py.resolve():
        os.execv(str(venv_py), [str(venv_py), os.path.abspath(__file__), *sys.argv[1:]])
    # Otherwise carry on; audio generation degrades gracefully per-card.


# --------------------------------------------------------------------------- #
# Step 1 -- find and read the review
# --------------------------------------------------------------------------- #

def find_review(explicit: str | None) -> Path | None:
    """Return the review path: the explicit arg if given, else the newest
    ~/Downloads/watson_*_review_*.md by modification time."""
    if explicit:
        return Path(explicit).expanduser()
    downloads = Path.home() / "Downloads"
    candidates = sorted(
        downloads.glob("watson_*_review_*.md"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def detect_language(review_text: str, review_path: Path | None, override: str | None) -> str | None:
    """Figure out the target language key. Priority: --lang override, then the
    review header `**Language:** spanish`, then the `watson_{lang}_review_` filename."""
    if override:
        return override.lower()
    m = re.search(r"\*\*Language:\*\*\s*([A-Za-z]+)", review_text)
    if m and m.group(1).lower() in LANGUAGES:
        return m.group(1).lower()
    if review_path:
        m = re.search(r"watson_([a-z]+)_review_", review_path.name)
        if m and m.group(1) in LANGUAGES:
            return m.group(1)
    return None


# --------------------------------------------------------------------------- #
# Step 2 -- extract cards from the review markdown
# --------------------------------------------------------------------------- #
#
# The review is freeform markdown produced by Gemini. We don't try to be clever;
# we walk it section by section, and within the vocabulary / corrections sections
# we parse each bullet (or numbered) line into a card. Anything we can't parse is
# simply skipped -- enrichment (etymology/mnemonic) is Claude's job and arrives
# via the JSON sidecar path, not from here.

_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.*)$")
_NUM_HEADER_RE = re.compile(r"^\s*\d+[.)]\s+\*\*(.+?)\*\*\s*:?\s*$")
_BOLD_HEADER_RE = re.compile(r"^\s*\*\*(.+?)\*\*\s*:?\s*$")

_VOCAB_KEYS = ("vocab", "new word", "words", "phrase")
_MISTAKE_KEYS = ("mistake", "correction", "correct", "error", "grammar")

# Separators between a headword and its meaning.
_SEP = r"(?:\s+[—–-]\s+|\s*:\s+|\s*=\s+)"


def _section_kind(title: str) -> str | None:
    """Classify a section heading as 'vocab', 'mistake', or None (ignore)."""
    low = title.lower()
    if any(k in low for k in _VOCAB_KEYS):
        return "vocab"
    if any(k in low for k in _MISTAKE_KEYS):
        return "mistake"
    return None


def _detect_pos(text: str) -> str:
    """Pull a part-of-speech tag out of a parenthetical or trailing note."""
    for paren in re.findall(r"\(([^)]*)\)", text):
        low = paren.lower()
        if any(re.search(rf"\b{re.escape(w)}", low) for w in POS_WORDS):
            return paren.strip()
    return ""


def _detect_reading(text: str, lang: str) -> str:
    """For Japanese, a parenthetical that contains kana (or `kana / romaji`) is a
    reading rather than a POS tag."""
    if lang != "japanese":
        return ""
    for paren in re.findall(r"\(([^)]*)\)", text):
        if _KANA_RE.search(paren) or "/" in paren:
            return paren.strip()
    return ""


def _clean_text(s: str) -> str:
    """Strip markdown emphasis, surrounding punctuation, and collapse whitespace."""
    s = re.sub(r"\*+", "", s)
    s = s.strip(" .;:—–-\t\"“”")
    return re.sub(r"\s+", " ", s)


def _split_meaning_and_context(rest: str, word: str) -> tuple[str, str]:
    """From the text after the headword, return (meaning, context). The meaning is
    the first definition clause; the context is the first sentence that quotes the
    word back (an example), if any. Works even when the example has nested bold."""
    bare = re.sub(r"\*+", "", word).strip()
    last = bare.split()[-1] if bare.split() else bare
    # Drop markdown emphasis and parentheticals (pos/reading captured separately).
    plain = re.sub(r"\*+", "", rest)
    plain = re.sub(r"\([^)]*\)", " ", plain)
    plain = plain.strip(" :—–-\t")
    chunks = [c.strip() for c in re.split(r"(?<=[.!?。！？])\s+", plain) if c.strip()]
    context, meaning_chunks = "", []
    for c in chunks:
        if not context and last and re.search(re.escape(last), c) and len(c.split()) >= 3:
            context = c.strip()
        else:
            meaning_chunks.append(c)
    meaning = _clean_text(meaning_chunks[0]) if meaning_chunks else ""
    return meaning, context.strip()


def _detect_etymology(line: str) -> str:
    """Light grab: if the line mentions a Latin/Greek root or a cognate, keep that
    clause as a starter etymology. Real etymology enrichment is Claude's job."""
    m = re.search(r"((?:from\s+)?(?:Latin|Greek|Proto-|root|cognate|textile|related to)[^.;]*)",
                  line, re.IGNORECASE)
    return re.sub(r"\*+", "", m.group(1)).strip() if m else ""


def _parse_headword(content: str) -> tuple[str, str] | None:
    """Return (word, rest) from a bullet's content. Prefer a leading **bold**
    headword; else split on the first ` -- `/`:`/`=` separator."""
    bold = re.findall(r"\*\*(.+?)\*\*", content)
    if bold:
        word = bold[0].strip()
        # The text after the first bold headword is its definition.
        rest = content.split(f"**{bold[0]}**", 1)[1]
        return word, rest.lstrip(" :—–-")
    m = re.match(rf"^(.+?){_SEP}(.+)$", content)
    if m:
        return m.group(1).strip(" *\"“"), m.group(2)
    return None


_ARROW_RE = re.compile(r"→|->|⟶|=>")


def _correction_card(content: str, lang: str) -> dict | None:
    """A correction line like  `said "*X*" → correct: "**Y**" — why`  yields the
    corrected form Y as the word, with the explanation (after the final dash) as
    the meaning. Only the reliable arrow form is parsed; ambiguous phrasings are
    skipped rather than guessed."""
    m = _ARROW_RE.search(content)
    if not m:
        return None
    rhs = content[m.end():]
    bold = re.findall(r"\*\*(.+?)\*\*", rhs)
    if bold:
        word = bold[0].strip()
    else:
        q = re.search(r"[\"“'']([^\"”'']+)[\"”'']", rhs)
        if not q:
            return None
        word = q.group(1).strip(" *")
    word = re.sub(r"^(correct|correcto)[:\s]+", "", word, flags=re.IGNORECASE).strip()
    if not word:
        return None
    # The "why" is the clause after the last em/en dash on the line, if present.
    reason = ""
    for dash in ("—", "–"):
        if dash in content:
            reason = _clean_text(content.rsplit(dash, 1)[1])
            break
    meaning = f"correction: {reason}" if reason else "corrected form"
    return _build_card(word, meaning, lang,
                       pos=_detect_pos(content), reading=_detect_reading(content, lang))


def _vocab_card(content: str, lang: str) -> dict | None:
    """Parse one vocabulary bullet into a card, or None if it isn't parseable."""
    head = _parse_headword(content)
    if not head:
        return None
    word, rest = head
    meaning, context = _split_meaning_and_context(rest, word)
    if not meaning and not context:
        return None
    return _build_card(
        word, meaning, lang,
        reading=_detect_reading(content, lang), pos=_detect_pos(content),
        context=context, etymology=_detect_etymology(content),
    )


def _build_card(word: str, meaning: str, lang: str, *,
                reading: str = "", pos: str = "", context: str = "",
                etymology: str = "", mnemonic: str = "") -> dict:
    """Normalize a parsed card into the canonical dict shape (same fields the app
    and the JSON sidecar use)."""
    return {
        "word": word.strip(),
        "meaning": meaning.strip(),
        "pos": pos.strip(),
        "reading": reading.strip(),
        "etymology": etymology.strip(),
        "mnemonic": mnemonic.strip(),
        "context": context.strip(),
        "lang": lang,
    }


def _match_header(line: str) -> str | None:
    """If `line` is a section header, return its title text; else None."""
    for rx in (_HEADING_RE, _NUM_HEADER_RE, _BOLD_HEADER_RE):
        m = rx.match(line)
        if m:
            return m.group(1)
    return None


def _split_sections(text: str) -> list[tuple[str, list[str]]]:
    """Group the review's bullet lines under their section kind ('vocab' /
    'mistake'). Returns a list of (kind, [bullet_content, ...])."""
    sections: list[tuple[str, list[str]]] = []
    kind: str | None = None
    bullets: list[str] = []

    def flush():
        if kind is not None and bullets:
            sections.append((kind, list(bullets)))

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        title = _match_header(line)
        if title is not None:
            flush()
            kind, bullets = _section_kind(title), []
            continue
        b = _BULLET_RE.match(line)
        if b and kind is not None:
            bullets.append(b.group(1).strip())
    flush()
    return sections


def extract_cards(review_text: str, lang: str) -> list[dict]:
    """Return cards from the review. Two passes so vocabulary wins over a
    correction for the same word: vocab entries are richer (meaning, etymology,
    context); a correction only contributes a word the vocab list didn't list."""
    sections = _split_sections(review_text)

    vocab: dict[str, dict] = {}
    for kind, bullets in sections:
        if kind != "vocab":
            continue
        for content in bullets:
            card = _vocab_card(content, lang)
            if card and card["word"].lower() not in vocab:
                vocab[card["word"].lower()] = card

    corrections: dict[str, dict] = {}
    for kind, bullets in sections:
        if kind != "mistake":
            continue
        for content in bullets:
            card = _correction_card(content, lang)
            if not card:
                continue
            key = card["word"].lower()
            if key in vocab or key in corrections:
                continue
            corrections[key] = card

    return list(vocab.values()) + list(corrections.values())


def load_sidecar(path: str, lang: str) -> list[dict]:
    """Load already-structured cards from a JSON sidecar. Accepts either a bare
    list of cards or {"language": ..., "cards": [...]}. Missing fields are
    filled with blanks so the rest of the pipeline is uniform."""
    data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if isinstance(data, dict):
        lang = (data.get("language") or data.get("lang") or lang)
        data = data.get("cards", [])
    out = []
    for c in data:
        out.append(_build_card(
            c.get("word", ""), c.get("meaning", ""), c.get("lang", lang),
            reading=c.get("reading", ""), pos=c.get("pos", ""),
            context=c.get("context", ""), etymology=c.get("etymology", ""),
            mnemonic=c.get("mnemonic", ""),
        ))
    return [c for c in out if c["word"]]


# --------------------------------------------------------------------------- #
# Step 3 -- generate audio
# --------------------------------------------------------------------------- #

def _safe_filename(lang: str, word: str) -> str:
    """`watson_{lang}_{word}.mp3` with only filesystem-hostile characters removed.
    Unicode (araña, 蜘蛛) is preserved -- it's valid on Linux and Anki media."""
    cleaned = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "", word)
    cleaned = re.sub(r"\s+", "_", cleaned.strip())
    cleaned = unicodedata.normalize("NFC", cleaned)
    return f"watson_{lang}_{cleaned}.mp3"


def generate_audio(word: str, lang_cfg: dict, out_path: Path) -> bool:
    """Synthesize `word` to out_path using the language's configured engine.
    Returns True on a non-empty file, False (with a warning) on any failure --
    a missing mp3 just means the card ships without a [sound:] tag."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    engine = lang_cfg["engine"]
    try:
        if engine == "edge":
            # Call edge-tts as a module via the *current* interpreter so it uses
            # the same venv we re-exec'd into; fall back to the CLI on PATH.
            cmd = [sys.executable, "-m", "edge_tts",
                   "--voice", lang_cfg["voice"], "--text", word,
                   "--write-media", str(out_path)]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                r = subprocess.run(
                    ["edge-tts", "--voice", lang_cfg["voice"], "--text", word,
                     "--write-media", str(out_path)],
                    capture_output=True, text=True)
                if r.returncode != 0:
                    raise RuntimeError(r.stderr.strip() or "edge-tts failed")
        elif engine == "gtts":
            from gtts import gTTS  # imported lazily so --no-audio runs lib-free
            gTTS(word, lang=lang_cfg["voice"]).save(str(out_path))
        else:
            raise RuntimeError(f"unknown engine {engine!r}")
    except Exception as e:  # noqa: BLE001 -- audio is best-effort
        print(f"  [audio] WARN could not synthesize {word!r}: {e}", file=sys.stderr)
        return False
    return out_path.exists() and out_path.stat().st_size > 0


# --------------------------------------------------------------------------- #
# Step 4 -- build Anki notes and push via AnkiConnect
# --------------------------------------------------------------------------- #

def _esc(s: str) -> str:
    """Minimal HTML escaping for text dropped into card fields."""
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _bold_word_in_context(context: str, word: str) -> str:
    """Return a context sentence (no markdown bold) with the headword wrapped in
    <b> -- the first bare occurrence of the word, or its last token (e.g. the
    'araña' in 'la araña'). Called only for already-plain context; **markdown**
    spans are handled upstream in _render_context."""
    if not context:
        return ""
    bare = re.sub(r"\*+", "", word).strip()
    tokens = [bare] + ([bare.split()[-1]] if len(bare.split()) > 1 else [])
    esc = _esc(context)
    for tok in tokens:
        if tok and tok in context:
            return esc.replace(_esc(tok), f"<b>{_esc(tok)}</b>", 1)
    return esc


def build_note(card: dict, lang_cfg: dict, media_filename: str | None, tags: list[str]) -> dict:
    """Assemble the AnkiConnect note (Front/Back HTML per CLAUDE.md) for one card."""
    word = card["word"]
    sound = f"[sound:{media_filename}]\n" if media_filename else ""
    front = (
        f"{sound}"
        f'<div style="font-size:50px;font-weight:bold;text-align:center;">{_esc(word)}</div>'
    )

    # Back: meaning, then pos/reading subtitle, rule, then etymology/mnemonic/context.
    parts = [f'<div style="font-size:28px;"><b>{_esc(word)}</b> — {_esc(card["meaning"])}</div>']
    subtitle_bits = [b for b in (card.get("pos", ""), card.get("reading", "")) if b]
    if subtitle_bits:
        parts.append(f'<div style="font-size:16px;color:#888;"><i>{_esc(", ".join(subtitle_bits))}</i></div>')
    parts.append("<hr>")
    if card.get("etymology"):
        parts.append(f'<div style="font-size:18px;"><b>Etymology:</b> {_esc(card["etymology"])}</div>')
    if card.get("mnemonic"):
        parts.append(f'<div style="font-size:18px;"><b>Mnemonic:</b> {_esc(card["mnemonic"])}</div>')
    if card.get("context"):
        ctx_html = _render_context(card["context"], word)
        parts.append(f'<div style="font-size:16px;margin-top:8px;"><b>Context:</b> {ctx_html}</div>')
    back = "\n".join(parts)

    return {
        "deckName": f"{DEFAULT_DECK_PREFIX}::{lang_cfg['name']}",
        "modelName": "Basic",
        "fields": {"Front": front, "Back": back},
        "tags": tags,
        "options": {"allowDuplicate": False},
        "_media_filename": media_filename,  # internal; stripped before addNote
    }


def _render_context(context: str, word: str) -> str:
    """Render a context sentence to HTML with the headword bolded. Supports
    **markdown** bold from a sidecar and bare-word bolding from a parsed review."""
    if "**" in context:
        # Convert **...** spans to <b>...</b>, escaping the rest.
        out, last, i = [], 0, 0
        for m in re.finditer(r"\*\*(.+?)\*\*", context):
            out.append(_esc(context[last:m.start()]))
            out.append(f"<b>{_esc(m.group(1))}</b>")
            last = m.end()
        out.append(_esc(context[last:]))
        return "".join(out)
    return _bold_word_in_context(context, word)


def anki_request(url: str, action: str, **params):
    """Fire one AnkiConnect request. Raises urllib.error.URLError if Anki isn't
    listening, or RuntimeError if AnkiConnect returns an error payload."""
    payload = json.dumps({"action": action, "version": 6, "params": params}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if body.get("error") is not None:
        raise RuntimeError(body["error"])
    return body.get("result")


def anki_alive(url: str) -> int | None:
    """Return AnkiConnect's API version, or None if it's unreachable."""
    try:
        return anki_request(url, "version")
    except (urllib.error.URLError, OSError, RuntimeError):
        return None


def push_to_anki(url: str, notes: list[dict], media: dict[str, Path]) -> dict:
    """storeMediaFile for each mp3, then addNote for each note. Returns a summary
    with added/duplicate/error counts. Assumes anki_alive() already passed."""
    deck_names = {n["deckName"] for n in notes}
    for deck in deck_names:
        anki_request(url, "createDeck", deck=deck)

    added, duplicates, errors = [], [], []
    for note in notes:
        fname = note.get("_media_filename")
        if fname and fname in media:
            data_b64 = base64.b64encode(media[fname].read_bytes()).decode("ascii")
            anki_request(url, "storeMediaFile", filename=fname, data=data_b64)
        clean = {k: v for k, v in note.items() if not k.startswith("_")}
        try:
            note_id = anki_request(url, "addNote", note=clean)
            added.append(note_id)
        except RuntimeError as e:
            if "duplicate" in str(e).lower():
                duplicates.append(clean["fields"]["Front"][:40])
            else:
                errors.append(str(e))
    return {"added": len(added), "duplicates": len(duplicates),
            "errors": errors, "note_ids": added}


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #

def review_date(review_path: Path | None) -> str:
    """Pull YYYY-MM-DD from the review filename, else today's date."""
    if review_path:
        m = re.search(r"_(\d{4}-\d{2}-\d{2})", review_path.name)
        if m:
            return m.group(1)
    return _dt.date.today().isoformat()


def main() -> int:
    _ensure_runtime()

    ap = argparse.ArgumentParser(description="Watson Tutor: review -> Anki cards pipeline.")
    ap.add_argument("review", nargs="?", help="path to a review .md (default: newest in ~/Downloads)")
    ap.add_argument("--cards", help="JSON sidecar of already-structured cards (skips review parsing)")
    ap.add_argument("--lang", help="force language key (spanish, japanese, ...)")
    ap.add_argument("--dry-run", action="store_true", help="don't touch Anki; write notes to --out JSON")
    ap.add_argument("--out", help="output JSON path for --dry-run / Anki-unreachable fallback")
    ap.add_argument("--media-dir", help="where to write mp3s (default: ./media)")
    ap.add_argument("--anki-url", default=DEFAULT_ANKI_URL, help=f"AnkiConnect URL (default {DEFAULT_ANKI_URL})")
    ap.add_argument("--no-audio", action="store_true", help="skip audio generation")
    ap.add_argument("--limit", type=int, help="cap number of cards (handy for testing)")
    args = ap.parse_args()

    # ---- Step 1+2: get the cards (from a sidecar, or by parsing a review) ----
    review_path = None
    review_text = ""
    if args.cards:
        lang = (args.lang or "").lower()
        if not lang:
            # Let the sidecar carry its own language if --lang wasn't given.
            cards = load_sidecar(args.cards, "")
            lang = cards[0]["lang"] if cards and cards[0].get("lang") else ""
        else:
            cards = load_sidecar(args.cards, lang)
        if not lang and cards:
            lang = cards[0].get("lang", "")
        print(f"Loaded {len(cards)} card(s) from sidecar {args.cards}")
    else:
        review_path = find_review(args.review)
        if not review_path or not review_path.exists():
            print("No review file found. Pass a path, or end a Watson session so the app "
                  "saves one to ~/Downloads/. (Looked for watson_*_review_*.md)", file=sys.stderr)
            return 1
        review_text = review_path.read_text(encoding="utf-8")
        lang = detect_language(review_text, review_path, args.lang)
        if not lang:
            print(f"Could not detect language from {review_path.name}. "
                  f"Re-run with --lang spanish|japanese|...", file=sys.stderr)
            return 1
        cards = extract_cards(review_text, lang)
        print(f"Review: {review_path}")
        print(f"Language: {lang}  |  parsed {len(cards)} card(s)")

    if not cards:
        print("No cards could be extracted. Nothing to do.", file=sys.stderr)
        return 1
    if lang not in LANGUAGES:
        print(f"Unknown language {lang!r}. Known: {', '.join(LANGUAGES)}", file=sys.stderr)
        return 1
    if args.limit:
        cards = cards[: args.limit]

    lang_cfg = LANGUAGES[lang]
    date_str = review_date(review_path)
    tags = ["watson-tutor", f"watson-{lang}", date_str]

    # ---- Step 3: audio ----
    media_dir = Path(args.media_dir).expanduser() if args.media_dir else Path.cwd() / "media"
    media: dict[str, Path] = {}
    if not args.no_audio:
        print(f"Generating audio ({lang_cfg['engine']} / {lang_cfg['voice']}) -> {media_dir}")
        for card in cards:
            fname = _safe_filename(lang, card["word"])
            path = media_dir / fname
            if generate_audio(card["word"], lang_cfg, path):
                media[fname] = path
                card["_audio"] = fname
                print(f"  [audio] {fname}  ({path.stat().st_size} bytes)")
            else:
                card["_audio"] = None

    # ---- Step 4: build notes ----
    notes = [build_note(c, lang_cfg, c.get("_audio"), tags) for c in cards]

    # Decide destination: explicit dry-run, or live Anki, or graceful fallback.
    out_path = Path(args.out).expanduser() if args.out else (Path.cwd() / "out" / f"watson_{lang}_notes_{date_str}.json")

    def write_dry_run(reason: str) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        dump = {
            "language": lang, "deck": f"{DEFAULT_DECK_PREFIX}::{lang_cfg['name']}",
            "tags": tags, "generated": date_str, "reason": reason,
            "media_dir": str(media_dir),
            "notes": [{k: v for k, v in n.items() if k != "_media_filename"} | {"media": n.get("_media_filename")}
                      for n in notes],
        }
        out_path.write_text(json.dumps(dump, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote {len(notes)} note(s) -> {out_path}  ({reason})")

    if args.dry_run:
        write_dry_run("dry-run")
        print(f"\nDONE (dry-run): {len(notes)} note(s), {len(media)} mp3(s). No Anki write.")
        return 0

    if anki_alive(args.anki_url) is None:
        print(f"AnkiConnect not reachable at {args.anki_url}. Is Anki open with the "
              f"AnkiConnect add-on (code 2055492159)?", file=sys.stderr)
        write_dry_run("anki-unreachable-fallback")
        print(f"\nFell back to JSON so nothing is lost. Open Anki and re-run, or import "
              f"the JSON manually.", file=sys.stderr)
        return 3

    summary = push_to_anki(args.anki_url, notes, media)
    print(f"\nDONE: added {summary['added']} note(s) to "
          f"{DEFAULT_DECK_PREFIX}::{lang_cfg['name']}, "
          f"{summary['duplicates']} duplicate(s) skipped.")
    if summary["errors"]:
        print(f"  {len(summary['errors'])} error(s):", file=sys.stderr)
        for e in summary["errors"]:
            print(f"    - {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
