# Watson Tutor — test harness

A headless regression/verification suite that locks in the security, a11y,
resilience, and render guarantees shipped across rounds 1–4. Before this, every
"verified" claim was a one-off manual headless check; this makes them runnable
and repeatable so they don't silently regress on the next edit to `index.html`.

## How to run

```bash
./run-tests.sh
# or
node test/serve-and-test.mjs
```

Exit code `0` = all assertions passed, `1` = at least one assertion failed,
`2` = harness/infra error (couldn't boot the server or load Playwright).

### What it does mechanically

1. Boots the app's **real** static server — `serve.py`'s `UTF8Handler` — on an
   **OS-assigned free port** (port `0`), so it never collides with a dev server
   on `:8787` and the actual MIME handling is exercised. It does this **without
   editing `serve.py`** (it imports the handler class and binds a fresh port).
2. Drives the page with the **cached Playwright chromium**
   (`~/playwright-icloud/node_modules/playwright`, chromium-1223). No network
   download. Override the path with `PLAYWRIGHT_PATH=/abs/path/to/playwright/index.js`.
3. Tests two app states in isolated browser contexts (separate `localStorage`):
   - **fresh user** → the onboarding native-language picker;
   - **returning user** → home screen, seeded via `addInitScript` with a native
     language, two learning languages, and one due SRS card.
4. Tears the server down and exits non-zero on any failure.

## What's covered (20 assertions)

| Area | Assertion | Guards |
|------|-----------|--------|
| Load | 0 console errors, 0 page errors, 0 failed requests (fresh **and** returning) | silent-failure net |
| Landing | onboarding picker is the active screen; renders all 8 native languages (EN/ES/ZH/KO/AR/FR/JA/RU) | picker integrity |
| **Security** | `sanitizeHtml` strips `<script>`, `onerror=`/`on*=`, `javascript:` URLs + the `<img>` carrier; unwraps disallowed wrappers; removes nested `<iframe>`; **keeps** `<ruby>/<rt>` and `strong/em/code`; RUBY-only mode keeps ruby and drops everything else | **S2** — the only API-key-exfil / XSS defense |
| a11y | settings modal has `role="dialog"` + `aria-modal="true"`, **Esc** closes it, focus is **trapped** inside (20 Tabs never escape) | **A4** focus-trap, modal semantics |
| a11y | icon buttons (mic/end/settings/cheat/auto-breakdown/case-board) all carry `aria-label` or `title` | **A1** |
| a11y | `--text3` design token equals the AA value `#988b7c` | **A5** contrast |
| Resilience | `setConnStatus` shows the status dot with a `title` and hides it again on `off` — it is **not** permanently `display:none` | **B1** |
| Render | home renders Case Board / Review Cards / Progress / ⚙ controls + visible tab bar | layout integrity |
| Render | Review Cards deck renders a seeded card with **no live session** | SRS UI is session-independent |

Tests select by **id / role / text**, never by line number, so they survive
edits that shift line numbers in `index.html`.

## Headline-claim acceptance tests (8 more)

A second group proves the product's *promises* actually work — not just that the
code exists. These seed `localStorage` and call the real app functions
(`buildLessonPrompt`, `generateSrsCardsFromSession`, `advanceProgress`,
`generateErrorCardsFromReview`, …) directly in-page.

| # | Claim | Status on master | Lane that makes it green |
|---|-------|------------------|--------------------------|
| 1 | Steers toward weaknesses — `buildLessonPrompt` injects struggled (`lapses>0`) words and builds on mastered (`stability>10`) | **green** | already shipped |
| 2a | Adapts — prompt reflects a high stored `currentLevel` (Debater, not Newcomer) | **green** | already shipped |
| 2b | Adapts — `currentLevel` *advances* past Newcomer after progression (`advanceProgress(lang)`) | **red** | alpha `tutor-fix-cefr` |
| 3a | Remembers words — session vocab persists as SRS cards and dedupes on re-run | **green** | already shipped |
| 3b | Remembers words — `watson_srs_cards` + `watson_learning_profile` are in `SYNC_KEYS` | **green** | already shipped |
| 4 | Error cards — `generateErrorCardsFromReview` mints `source:'error'`, produce-direction, scheduled, deduped cards | **red** | bravo `tutor-r5-srs-scheduler` |
| 5a | Transcription integrity — `joinTranscriptionFragments` joins growing partials to clean text, drops empty/garbled | **red** | delta `tutor-fix-speech` |
| 5b | Feedback path excludes the noisy live text transcript (source-level guard present) | **green** | already shipped |

The three **red** tests are intentional and labelled `[RED until <lane>]`. They
encode the contract each lane agreed to (entrypoint name + behaviour, confirmed
over the team bus), so they flip to green the moment that lane merges — and the
full suite going green on master is the definition of "finished".

The error-card test (4) stubs the one thing that can't run in CI — the Gemini
JSON call (`srsGeminiWithRetry`) — and sets a throwaway `watson_api_key`, exactly
the seam bravo specified. Everything else is the real minting + dedup path.

## What is intentionally NOT covered

This suite runs in CI/headless with **no secrets and no hardware**. The
following are out of scope by design — covering them would require a real
Gemini API key and/or a microphone, which can't live in CI:

- **Live voice conversation** — the Gemini Live WebSocket (`BidiGenerateContent`),
  mic capture (`AudioWorklet`), and audio playback. There is an **opt-in** smoke
  test that connects a real session headless (chromium fake-mic flags) and asserts
  the in-session UI renders (status `Connected` + mic/end/timer controls, 0 errors).
  It runs **only** with `WATSON_LIVE=1` and a local key at `~/watson-tutor/.gemini-key`
  (rate-capped, read at runtime, never logged/committed); **skipped by default** so
  the default suite stays key-free and CI-safe. What it does NOT judge: actual ASR
  accuracy, audio quality, or conversation correctness — those still need a human ear.
- **Audio-based session review** (`generateReview`) — needs recorded session
  audio + a Gemini key.
- **Live per-turn annotation** (`analyzeAndAnnotate`) and **SRS enrichment**
  (`enrichSrsCards`) — both are live Gemini calls.
- **Weekly / monthly profile analysis** — live Gemini calls.
- **Firebase / Google sign-in sync** — needs a real Google account + Firestore;
  not exercised here.
- **Kuroshiro Japanese furigana** worker output — depends on the local `dict/`
  files and is timing/worker-dependent; not asserted.
- **Cross-browser** — only chromium is run (the cached build). No Firefox/WebKit.

In short: this harness verifies the app **shell** — every path that does *not*
need a secret or a microphone. The live-AI paths are deliberately excluded and
must still be checked manually with a real key. No "100% covered" claim is made.

The acceptance tests push this as far as it can honestly go without a key: they
verify the *deterministic* logic around each AI call (prompt assembly, card
minting/scheduling/dedup, level progression, fragment joining) by stubbing the
single Gemini call where one is unavoidable. What still genuinely needs a live
Gemini key and **cannot** be asserted here: the actual quality of the spoken
tutoring, real-world ASR accuracy of the live transcript, and whether Gemini's
error/level JSON is correct for a real conversation.

## Files

- `serve-and-test.mjs` — the harness (server boot + Playwright + assertions).
- `../run-tests.sh` — convenience wrapper (runs from repo root).

The other files in `test/` (`mock_ankiconnect.py`, `*_synthetic.md`,
`cards_spanish_enriched.json`) belong to the **legacy** `make_cards.py` pipeline,
not to this suite.
