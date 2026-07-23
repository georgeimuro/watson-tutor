# Watson Tutor

Watson Tutor is a single-page voice app for practicing a language by talking with an AI tutor.
You speak, Gemini Live talks back in real time, the screen annotates what the tutor says, and at
the end you get an audio-based debrief plus a deck of review cards — all inside the app.

**This whole app is one file: `index.html`.** Everything below is implemented there (~6700 lines of
inline JS). The Python files just serve it (`serve.py` / `run.sh`); `make_cards.py` is a legacy
side-tool (see the bottom). When in doubt, the code in `index.html` is the source of truth — grep it.

**Privacy (the honest version):** Watson is **local-first** — your Gemini API key lives only in your
browser's `localStorage` (`watson_api_key`) and is **never synced**. But "nothing ever leaves your
computer" is **not** strictly true: the tutor's audio runs through Google's Gemini API, and there is an
**optional Google sign-in** that syncs your progress (name, level, sessions, review cards, learning
profile, preferences) across devices via Firebase/Firestore. Sign-in is off until you click it. Your
API key is excluded from that sync.

---

## Working with Claude Fable 5 (`claude-fable-5`)

**Route deliberately — Fable costs 2× Opus 4.8 ($10 in / $50 out per 1M tokens).** Treat it as a
BUILD tool (hard, well-specified, long-horizon coding/refactor/debug), not a default hammer and not
a runtime. Never point an always-on or biology/life-science workload at it: $50/1M output is
untenable for a per-turn app, and its safety classifiers false-positive on benign biology + cyber
content (returns `stop_reason: "refusal"`). Concretely — build Watson Tutor WITH Fable; run the
tutor itself on Gemini Live / local.

**Effort is the primary control; thinking is always-on (no thinking budget, omit the param).**
Default `high`. Reserve `xhigh` for the hardest capability-sensitive work — it's token-hungry and
often *worse* (Theo: "xhigh is token-hungry, max is a furnace with worse output"). low/medium still
beat older models' xhigh; use `low` for subagents and routine edits.

**Orchestrator pattern (the cost lever):** let Fable orchestrate and hand token-hungry grunt work
(bulk file reads, codebase analysis, computer-use) to the **local Qwen3.6 on :9000**, which reports
back. Fable's tokens are precious; the local tier is free.

**Prompt SHORTER, not longer** — prescriptive prompts/skills written for weaker models degrade
Fable's output. State the goal + constraints; delete step-by-step scaffolding. Don't tell it to
echo/reproduce its reasoning in the response (triggers a reasoning-extraction refusal → silent
fallback to Opus). For UI work, hand it the exact spec (hex/type) — it defaults to a persistent
cream/serif house style and will drift off a locked palette otherwise.

Drop these verbatim into system prompts as needed:

- **Anti-overplanning:** "When you have enough information to act, act. Do not re-derive facts
  already established, re-litigate a decision already made, or narrate options you won't pursue. If
  weighing a choice, give a recommendation, not a survey. This does not apply to thinking blocks."
- **No tidying at high effort:** "Don't add features, refactor, or introduce abstractions beyond
  what the task requires. Do the simplest thing that works well. Don't add error handling for
  scenarios that cannot happen; only validate at system boundaries. Don't use backwards-compat
  shims when you can just change the code."
- **Grounded progress (long runs):** "Before reporting progress, audit each claim against a tool
  result from this session. If tests fail, say so with the output; if a step was skipped, say that;
  when something is done and verified, state it plainly without hedging."
- **Checkpoint / when to pause:** "Pause for the user only when the work genuinely requires them: a
  destructive or irreversible action, a real scope change, or input only they can provide."
- **Memory file:** "Store one lesson per file with a one-line summary at the top. Record
  corrections and confirmed approaches alike, including why they mattered. Don't save what the repo
  already records; update an existing note rather than duplicating; delete notes that turn out wrong."

---

## How It Actually Works

The real pipeline, end to end:

1. **Talk** — Pick a language, hit start. A WebSocket to the Gemini Live API streams your mic up and the
   tutor's voice back. Each tutor turn gets **live on-screen annotation** (vocab, pronunciation,
   word-by-word breakdown) that runs in idle time so it never blocks the audio.
2. **End Session** (`endSession`, index.html:4823) — Watson:
   - saves a session record (for ranks/streaks/achievements),
   - generates an **audio-based review** (`generateReview`, :4845) by sending the session's recorded
     **Opus audio** (WAV fallback) to Gemini for a real debrief,
   - auto-downloads that review as `~/Downloads/watson_{language}_review_{date}.md`,
   - builds **in-app review cards** from the session's vocabulary and enriches them in the background.
3. **Review Cards** — An in-app spaced-repetition deck (the "Review Cards" screen). No external app.

There is **no external Anki step in the normal flow.** Cards live in the browser (`localStorage`,
optionally Firebase-synced), not in Anki. The old "open Claude and say 'make my cards'" workflow is
**dead** — see the legacy note at the bottom.

---

## The Tutors (8 languages)

Defined in `LANGS` (index.html:3957). Each has a named persona, a Gemini **voice**, and language rules:

| Language | Tutor    | Voice   |
|----------|----------|---------|
| Spanish  | Lorenzo  | `Orus`  |
| Arabic   | Khalid   | `Orus`  |
| Russian  | Dmitry   | `Orus`  |
| Japanese | Keita    | `Orus`  |
| Korean   | Minji    | `Kore`  |
| French   | Camille  | `Aoede` |
| English  | Emma     | `Aoede` |
| Chinese  | Wei      | `Orus`  |

The voice is **per language** — it is *not* one voice for all. (`Orus` for ES/AR/RU/JA/ZH, `Kore` for
Korean, `Aoede` for French/English.)

---

## The Real Systems (all built-in, not "modules to build")

### Adaptive CEFR lesson engine
`CURRICULUM` (index.html:3879) + `buildLessonPrompt` (:4034). **8 levels × 4 units** = 32 topics,
mapped to CEFR A1–B2: `newcomer` (A1 lower) → `traveler` → `local` → `resident` → `storyteller` →
`debater` → `insider` → `confidant` (B2 upper). `LEVEL_ORDER` (:3954) is the ladder.

`buildLessonPrompt` assembles the system prompt per session and injects:
- **First-session level assessment** — on a language's first session it tells the tutor to *escalate*
  difficulty conversationally ("do NOT ask 'what's your level?'") and infer the level in 3–4 exchanges.
  `generateReview` then parses an `ASSESSED_LEVEL:` line out of the debrief and stores it (first 3
  sessions per language).
- **Struggled words** — cards with `lapses > 0`, to weave back in silently.
- **Mastered words** — cards with `stability > 10`, to build on.
- **Gap analysis** + rolling **weekly / monthly insights** from the learning profile.
- **Mode**: guided (default), freeform, or a specific topic the user picked.

### Live annotation "copilot"
`analyzeAndAnnotate` (index.html:5474) — a **second Gemini call per tutor turn** (model
`gemini-2.5-flash`) returning JSON: vocabulary, a pronunciation line, and a word-by-word breakdown,
tailored per language. It's **idle-gated** through `annotationQueue` / `drainAnnotationQueue` (:4762)
using `requestIdleCallback`, so it never competes with the live audio. Discovered vocab is fed into
the per-language cheat sheet (`watson_cheat_{lang}`), which is what review cards are built from.

**Japanese is special:** when the local **kuroshiro** Web Worker is ready (`kuroshiroReady`), JA turns
are annotated **locally** — furigana + romaji + word tokens + dictionary meanings, off the main thread
(index.html:4547) — and the Gemini annotation call is skipped. Gemini only handles JA if kuroshiro
isn't ready (fallback) and is the primary path for the other seven languages.

### Audio-based review
`generateReview` (index.html:4845) prefers the session's **Opus** recording (`getSessionOpusBlob`,
< 20 MB), falling back to a built WAV (< 15 MB), and sends the **actual audio** to `gemini-2.5-flash`
for the debrief — deliberately *not* the Live API's text transcript (it's noisy ASR). If no audio was
captured, it falls back to a text-only review. Pitch/pronunciation feedback is folded into this single
audio review (per-language hints for JA/AR/RU/ES).

### In-app SRS (the review deck)
- `SRS_KEY = 'watson_srs_cards'` (index.html:6158), stored in `localStorage`.
- `generateSrsCardsFromSession` (:6211) — on End Session, turns the cheat-sheet words into cards
  (deduped by `word|lang`), each with `stability` / `difficulty` / `due` / `reps` / `lapses`.
- `enrichSrsCards` — background call to **`gemini-2.5-flash`** (JSON mode) that fills in
  etymology, a vivid mnemonic, and an example sentence, plus a `gap_analysis` it feeds back into the
  learning profile.
- `scheduleSrsCard` (:6176) — an **FSRS-style** scheduler (stability × rating multiplier, difficulty
  drift, next-due in days). Ratings: 1 = Forgot, 2 = Hard, 3 = Good, 4 = **Elementary** (the "easy"
  button, Sherlock-flavored). The Review screen (`showSrsReview`, :6529) takes keyboard 1–4.
- Cards are in `SYNC_KEYS`, so they sync across devices (merged by word, newest review wins) when
  Google sign-in is on.

### Cumulative learning profile + periodic analysis
`watson_learning_profile` tracks weaknesses, strengths, gap history, error trend, and current
level/unit. `runWeeklyAnalysis` (every 7 sessions) and `runMonthlyAnalysis` (every 30 sessions) — both
**`gemini-2.5-flash`** — summarize trends into `weeklyInsight` / `monthlyInsight`, which
`buildLessonPrompt` injects back into future sessions.

### Gamification (the Sherlock layer)
- **Ranks** (`RANKS`) — a 6-tier ladder per language (e.g. Spanish: Forastero → … → *Elementary*
  at 100 sessions / 500 words). As of r4 **all 8 languages** have ladders (Korean/French/English/Chinese
  added); `getRankForLang` no longer returns null for any tutor.
- **Evidence Board** (achievements, :5814/5845), **gaslight-lamp streaks**, **Watson's Observations**,
  and the **Case Board** sidebar.
- **The "Elementary" ending** (`checkElementaryRank` → `showElementaryEnding`, :5930) — a one-time
  typewriter screen signed "— Watson" when you hit the top rank ("Elementary, my dear Watson"). Fires
  for any language once you reach its top rank (all 8 since r4); flagged via `watson_elementary_shown_{lang}`.

### Firebase cloud sync (optional)
Imports at the top of `index.html` (Firebase 11.4.0 app/auth/firestore). Google sign-in via
popup/redirect; data written to Firestore `users/{uid}`. `SYNC_KEYS` (:35) is what syncs — name, level,
default mode, sessions, review cards, learning profile — plus per-language patterns (`watson_mode_`,
`watson_cheat_`, `watson_srs_gap_`, `watson_elementary_shown_`, `watson_media_`). **`watson_api_key` is
deliberately not in that list.** Merge strategy is newest-`_updatedAt`-wins, with custom union merges
for cards and sessions. The committed `firebaseConfig.apiKey` is a normal (non-secret) Firebase **web**
key, so sync is live out of the box for anyone who signs in.

### Models in use (one place to see them all)

| Use | Model | Where |
|-----|-------|-------|
| Live voice conversation | `gemini-2.5-flash-native-audio-preview-12-2025` | index.html:4500 |
| Session review (audio debrief) | `gemini-2.5-flash` | :4923 |
| Live per-turn annotation | `gemini-2.5-flash` | :5530 |
| SRS card enrichment | `gemini-2.5-flash` | `enrichSrsCards` |
| Weekly / monthly profile analysis | `gemini-2.5-flash` | `runWeeklyAnalysis` / `runMonthlyAnalysis` |

As of r4 **every text-gen path is unified on `gemini-2.5-flash`** (enrichment + weekly/monthly analysis
were bumped from the older `gemini-2.0-flash` to match review/annotation). Only the live voice path uses
the native-audio preview model.

> Note: the dead functions `analyzePitchAccent` and `fetchWordMeanings` (defined but never called) were
> **removed in r4**. Pitch/pronunciation feedback lives in the audio review; word meanings come from the
> kuroshiro/Gemini annotation paths.

---

## First-Time Setup (Linux)

You need a Gemini API key, Python 3, and (for Japanese only) the local dictionary. That's it for the
voice app — Anki is **not** required, and `edge-tts` is **optional** (step 6: it upgrades flashcard
pronunciation to neural voices; cards fall back to the built-in browser voice without it).

### 1. Get a Gemini API key (free)
- https://aistudio.google.com/apikey → sign in → **Create API Key** → copy it.

### 2. Python 3 (you almost certainly have it)
```
python3 --version
```
If missing: `sudo apt update && sudo apt install python3`.

### 3. Japanese dictionary (only if learning Japanese)
One-time download for the local kuroshiro reading support. Skip for other languages.
```
cd ~/watson-tutor && mkdir -p dict && cd dict
for f in base.dat.gz cc.dat.gz check.dat.gz tid.dat.gz tid_map.dat.gz tid_pos.dat.gz unk.dat.gz unk_char.dat.gz unk_compat.dat.gz unk_invoke.dat.gz unk_map.dat.gz unk_pos.dat.gz; do
  curl -sO "https://cdn.jsdelivr.net/npm/kuromoji@0.1.2/dict/$f"
done
cd ~/watson-tutor
```

### 4. Start the server
```
cd ~/watson-tutor && python3 serve.py
```
Serves on http://localhost:8787 with correct content types (use this, not `python3 -m http.server`,
which mislabels some assets). Leave the terminal open. Or run `./run.sh` (or launch **Watson Tutor**
from your apps menu), which starts the server and opens the browser for you.

### 5. Open it
Open **Firefox** or **Chrome** → http://localhost:8787 → paste your Gemini API key in settings → pick a
language → start talking. (Optional: click "Sign in with Google" to sync across devices.)

### 6. (Optional) High-quality flashcard audio
By default, **Review Cards** pronounce words with the browser's built-in **Web Speech** voice — zero
setup, works offline, but robotic. To upgrade review cards to **neural voices** (the same per-language
voices `make_cards.py` uses — `es-MX-JorgeNeural`, `ja` via gTTS, etc.), install the two TTS libraries:
```
pip install edge-tts gTTS
```
That's the whole setup. `serve.py` then exposes a small local endpoint —
`GET /tts?lang=<lang>&text=<word>` — that synthesizes the word with **edge-tts** (gTTS for Japanese),
returns `audio/mpeg`, and **caches each clip to `.tts-cache/`** so a word is only ever synthesized once
(no API key, no quota — edge-tts is free). The review screen fetches from it lazily and **falls back to
Web Speech automatically** if the libraries aren't installed, the server is down, or you're offline — so
this step is entirely optional and nothing breaks without it. (`edge-tts` needs network access the first
time it synthesizes a given word; after that the cached mp3 is served locally.)

---

## Daily Workflow

1. **Talk** — open the app, pick a language, have a conversation as long as you like. The tutor corrects
   you and teaches vocabulary, annotated live on screen.
2. **End Session** — Watson generates the audio debrief, auto-saves the review `.md` to `~/Downloads/`,
   and adds the session's new words to your **Review Cards** deck (enriched in the background).
3. **Review Cards** — open the in-app deck and rate each card (Forgot / Hard / Good / Elementary). The
   scheduler handles the rest.

No "make my cards" step. No Anki. It's all in the app.

---

## Troubleshooting

**"python3 not found"** — `sudo apt install python3`.

**Server won't start ("Address already in use")** — something else holds port 8787. Stop it with
`fuser -k 8787/tcp` (or `ss -ltnp | grep 8787` to see what), then restart. The port is set near the
bottom of `serve.py`.

**No annotations / no review** — both need a valid Gemini API key in settings. The free tier is small
(~20 text-gen requests/day on Flash); the Live API WebSocket has separate quota.

**Japanese furigana missing** — the local `dict/` files must be present (step 3) for the kuroshiro
worker; without them JA falls back to Gemini annotation.

**Flashcard audio sounds robotic** — that's the Web Speech fallback. Install the optional neural voices
with `pip install edge-tts gTTS` (step 6), then restart `serve.py`. If it still falls back, check the
server log for an `[audio] WARN` line (e.g. no network on first synth) and confirm `GET
/tts?lang=spanish&text=hola` returns `audio/mpeg`, not 503.

---

## Legacy: `make_cards.py`

`make_cards.py` is the **old** card pipeline: it parses a downloaded review `.md`, generates audio
(edge-tts for ES/AR/RU/KO/FR/EN/ZH, gTTS for JA), and pushes notes into **Anki via AnkiConnect**
(`localhost:8765`). It's **superseded by the in-app SRS deck** and is not part of the app runtime —
the browser app never calls it. Keep it only if you specifically want cards inside desktop Anki; it
needs Anki + the AnkiConnect add-on + edge-tts installed, none of which the voice app requires.

---

## NOT in this repo — historical / other project

The earlier docs described a much larger "Watson System" — **the Irregulars** (school-platform
scrapers), **Moriarty** (accountability agent), **Vik / OpenViking** (context DB), **Screenpipe / Sam**
(audio capture), a **Morning Dashboard**, and tiered "privacy levels." **None of that exists in this
repository.** It was a separate (Mac-era) system. Do not present those as features of Watson Tutor or
offer to "enable" them here — this repo is the voice tutor (`index.html`) and its server, nothing more.

---

## Technical Knowledge (for Claude — learned from building this system)

These are hard-won lessons. Read them before changing the app.

### Gemini Live API
- **NEVER use `contextWindowCompression` in the WebSocket setup.** It causes 10–30 second response
  delays. The voice works fine without it. (The code correctly omits it.)
- The WebSocket URL is: `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent?key={KEY}` (index.html:4489)
- Audio format: input 16kHz PCM mono, output 24kHz PCM mono.
- Transcriptions are a side channel (`inputAudioTranscription`, `outputAudioTranscription`) — they
  arrive separately from the audio, and the input ASR is noisy (hence audio-based review).
- Voices are **per language** (see the tutor table) — there is no single voice that's right for all.
- Free tier: ~20 requests/day for text generation (Flash). The Live API WebSocket uses separate quota.
- Paid tier is cheap (~$0.55/day for 35 min of conversation).

### Kuroshiro (Japanese text processing)
- Must run in a **Web Worker** — dictionary parsing blocks the main thread and freezes the WebSocket.
- The constructor is `self.Kuroshiro.default` (not `self.Kuroshiro`) — it's a UMD module.
- `KuromojiAnalyzer` is a direct constructor (no `.default`).
- Dictionary path must be **relative** (`/dict/`), not an absolute URL — kuromoji strips a slash from
  `http://`.
- Dictionary files must be served locally, not from CDN — downloading ~12 MB during a WebSocket session
  competes for bandwidth.
- The `unk_pos.dat.gz` file is needed but not always listed in examples — make sure to download it.
- Per-word `kuroshiro.convert()` is slow — use a katakana→romaji lookup table for individual words.

### Audio in the Browser
- Use `AudioWorklet` with an inline Blob URL for mic capture.
- Schedule playback chunks on a continuous `AudioContext` timeline (not individual `source.start()` per
  chunk) to avoid gaps.
- Echo cancellation: `{ echoCancellation: true, noiseSuppression: true }` on `getUserMedia`.
- Clean up previous sessions before starting new ones (close old WebSocket, stop old mic, close old
  AudioContext).

### What makes this system work
The core insight: **Gemini handles voice (fast, natural); everything else is post-processing or
idle-time work.** Don't add blocking API calls or heavy processing during the conversation — it slows
the voice. Annotation is idle-gated; review, enrichment, and profile analysis all happen after the
session. The voice session is sacred — never block it.

### Efficiency tips for Claude
- **Research before building.** Search for existing implementations before writing from scratch.
- **Test visually.** Screenshot before and after every change if you can.
- **When something breaks, build a minimal test page** to isolate it. Don't guess.
- **The user's instinct is usually right.** If they say "something feels off," investigate.
- **Finish one feature completely before starting the next.** Half-done features waste context.
