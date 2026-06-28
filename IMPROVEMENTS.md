# Watson Tutor — Frontend Improvement Backlog

Audit of `index.html` (the entire frontend: ~6550 lines, HTML+CSS+JS inline). Scope is **frontend only**
(`serve.py`, repo hygiene, docs, and the Anki pipeline are other lanes). Ranked by ROI = (user impact × likelihood)
÷ effort. Effort: **S** ≈ <30 min, **M** ≈ 1–3 h, **L** ≈ half-day+.

Line numbers are approximate (the file shifts as edits land). The voice session is **sacred** — none of these
should add network calls or heavy work *during* a live conversation (see the hard-won-lessons in `CLAUDE.md`).

> **Items marked ✅ SHIPPED are merged to master**, across rounds 1–3 (resilience, security hardening,
> accessibility/privacy, perf cleanup, and render/UX). Per-round detail lives in the round reports
> (`report-delta.md`, `report-alpha-r3.md`, …). Unticked items are not yet merged.

---

## Tier 0 — Silent failures & dead UI (highest ROI, mostly shipped)

These are bugs where the app *appears* to work but gives the user zero feedback when something breaks. Cheapest,
highest-impact fixes in the whole file.

| # | Item | Why it matters | Effort | Where |
|---|------|----------------|--------|-------|
| **B1** ✅ | **The connection status dot is dead UI.** `#statusDot` has inline `display:none` and is *never* unhidden — the `connected`/`error` classes get toggled on an invisible element, so the user has no connection indicator at all. | The single most-visible state in a real-time voice app (am I connected?) is completely hidden. Pure waste — the styling already exists. | S | dot markup ~3368; toggles 4368/4467/4472/4651/4932; CSS 519–533 |
| **B2** ✅ | **`startMic()` has no error handling.** `await navigator.mediaDevices.getUserMedia(...)` (~4479) can reject (permission denied, no device, insecure context). It's called un-awaited inside the ws `open` handler, so a rejection is an unhandled promise: the WebSocket opens, the session screen shows, but **nothing is captured and the user is never told.** | Classic "dead session." A first-time user who clicks "Block" on the mic prompt sees a frozen-looking tutor with no explanation. | S/M | `startMic` ~4478 |
| **B3** ✅ | **WebSocket disconnect/error mid-session is silent.** `ws.onerror`/`onclose` (~4466–4474) only toggle the (invisible) dot + `updateGaslightLamp()`. The mic button keeps showing "listening," the timer keeps ticking, but audio goes nowhere. No toast, no reconnect, no guidance. | Network blips, quota exhaustion, and Live-API idle timeouts all drop the socket. The user keeps talking to a dead line. (Good news: session audio is buffered locally, so "End Session" *still* produces a review after a drop — worth telling the user.) | M | ws handlers ~4466–4474 |
| **U4** ✅ | **`alert('No audio recorded.')`** (~4907) is a jarring native dialog, inconsistent with the app's aesthetic. | Cheap consistency win; folds into the toast system from B3. | S | `downloadSessionAudio` ~4907 |
| **B4** ✅ | **Status dot `.error` class is never cleared.** Once `error` is added, later success only removes `connected`, leaving `error` stuck. | Stale state. Folded into the B1 centralized `setConnStatus()` helper. | S | 4468 |

---

## Tier 1 — UX & resilience (high value, low/medium effort)

| # | Item | Why it matters | Effort | Where |
|---|------|----------------|--------|-------|
| **U5** ✅ | **No keyboard shortcuts during a session.** Shipped `M` = toggle mute, `Esc` = close settings modal. | Power-user ergonomics; mute-by-keyboard is faster than aiming for the button mid-sentence. | S | new keydown listener |
| **U3** ✅ | **Settings modal can't be dismissed by `Esc` or backdrop click** — only the Cancel button. | Universal modal expectation; trivial. | S | `settingsModal` ~3566 |
| **R2** ✅ | **No reconnect path for a dropped Live WebSocket.** A transient drop kills the session permanently. Add a "Reconnect" action (restart `startSession` reusing the same lang/topic) surfaced from the disconnect toast. | Turns a fatal drop into a one-tap recovery. (Live API can't resume a dropped Bidi stream, so this is a clean restart, not true resume — acceptable.) | M/L | `startSession`; disconnect toast |
| **U2** ✅ | **No "tutor is speaking" indicator.** The mic button shows listening/muted, but there's no cue that the tutor is mid-utterance vs idle. | Closes the last gap in "who's talking now." **Must be done carefully** — drive it off playback scheduling without per-chunk DOM thrash (e.g. set a class when `scheduleAudioChunk` runs and clear it ~250 ms after the last chunk via a debounced timer). Do NOT add work per audio frame. | M | `scheduleAudioChunk` ~3761 |
| **R1** ✅ | **No global `unhandledrejection`/`error` or `online`/`offline` listeners.** Failures vanish into the console; offline state is invisible. | A single global handler → toast would catch every future silent failure for free. | S | init IIFE ~6506 |
| **R3** ✅ | **`JSON.parse(event.data)` in the ws message handler is unwrapped** (~4378). A malformed/partial frame throws inside the async handler (unhandled rejection) and can wedge the message loop. | Defensive parse → skip-and-continue keeps the session alive through one bad frame. | S | ws `message` ~4376 |
| **R4** ✅ | **`generateReview()` fetch has no timeout.** If Gemini hangs, the review spinner spins forever with no escape. | Add an `AbortController` timeout (~60 s) + retry/"try again" button in the review pane. | S | `generateReview` ~4732 |
| **U7** ✅ | `goHome()` used native `confirm()` mid-session. Replaced with a styled, focus-trapped `styledConfirm()` (Esc=cancel, focus restored); the clear-local-data confirm was converted too, so the app has no native `confirm()` left. | Consistency + a11y. | S | `styledConfirm`/`goHome` |

---

## Tier 2 — Security of API-key handling

The Gemini key lives in `localStorage` (`watson_api_key`) — this is by design for the local-first model (CLAUDE.md
"Level 1"). Both key inputs are correctly `type="password"`, and the Firebase sync **correctly excludes the key**
(`SYNC_KEYS`, line 34–38 — good). The remaining concerns:

| # | Item | Why it matters | Effort | Where |
|---|------|----------------|--------|-------|
| **S2** ✅ | **Model-returned text is injected via `innerHTML` without sanitization.** The Japanese annotation path injects `result.pronunciation` raw (to allow `<ruby>` tags, ~5304); `markdownToHtml()` output is also `innerHTML`'d into the review pane. A hallucinated/compromised response containing `<img onerror=...>`/`<script>` could run JS and read `localStorage` → **the one realistic path to exfiltrate the API key.** | Likelihood is low (trusted Google endpoint), but this is the highest-severity *security* item because it's the only key-leak vector in the client. Restrict the JP path to an allowlist of `<ruby>/<rt>` tags; sanitize markdown HTML (strip `<script>`, `on*=`, `javascript:`). | M | 5304, `markdownToHtml` ~4852, review render ~4756 |
| **S1** ✅ | **API key is passed in URL query strings** (`?key=...`) on every REST call (~4733, 4833, 5274, 6125, 6160…) and in the WebSocket URL (~4348). Query-string secrets leak via proxy logs, browser history, and `Referer`. | The **REST** calls can move the key to the `x-goog-api-key` header (no behavior change). The **WebSocket** key-in-URL is currently unavoidable for the Live API — document that. | M (REST) | all `?key=` sites |
| **S4** ✅ | **No in-UI "delete my key / wipe local data" affordance.** The key can only be overwritten, never cleared; sign-out doesn't wipe it. | Privacy hygiene on shared machines. Add a "Clear local data" button in Settings. | S | Settings modal ~3565 |
| **S3** | **Firebase web config is hardcoded** (lines 22–29). This is *normal* (Firebase web keys aren't secrets), but security rests entirely on Firestore rules. **Out of frontend lane — flag for George:** confirm Firestore rules restrict `users/{uid}` reads/writes to the authenticated owner, else one user's synced sessions/cards are world-readable. | note | 22–29 |

---

## Tier 3 — Performance

| # | Item | Why it matters | Effort | Where |
|---|------|----------------|--------|-------|
| **P1** | **Double audio buffering.** `sessionAudioChunks.push(new Int16Array(...))` keeps the *entire* raw PCM of the session in memory (~1.9 MB/min) **in addition to** the Opus MediaRecorder stream. A 30-min session holds ~57 MB of PCM purely as a fallback that's only used when Opus is unavailable. | Drop/skip PCM buffering while `mediaRecorder` is active (Opus is the preferred review source anyway). Frees tens of MB on long sessions, especially on mobile. | M | mic `onmessage` ~4495 |
| **P3** ✅ | JP annotation did `annotatedText.replace(new RegExp(escaped))` per word in a loop over the bubble's growing `innerHTML` — O(words × html) string rebuilds, and `.replace` without `/g` only hits the first match. | Build the annotated string once; correctness + speed. | S | ~4435–4443 |
| **P2** | One Gemini REST annotation call **per tutor turn** (post-turn, idle-gated — by design, not during voice). On a long session that's many calls = quota burn. | Optionally batch N turns per call during idle. By-design; low priority. | M | `queueAnnotation`/`drainAnnotationQueue` ~4581 |

---

## Tier 4 — Accessibility

| # | Item | Why it matters | Effort | Where |
|---|------|----------------|--------|-------|
| **A1** ✅ | **Icon-only buttons have no `aria-label`** (mic, end, settings ⚙, cheat 📑, auto-breakdown, case-board toggle 🔍, audio download). Screen readers announce nothing or just the emoji codepoint. | Broad but purely mechanical — add `aria-label`/`title` to each. Big a11y win for tiny effort. | S | controls ~3506–3512, header ~3357–3369 |
| **A4** ✅ | **Settings modal lacks `role="dialog"`/`aria-modal`, focus is not moved into it on open, and there's no focus trap.** | Keyboard/SR users can't tell the modal is open or get stuck behind it. (The same dialog/focus-trap pattern was reused for the U7 `styledConfirm`.) | M | ~3566 |
| **A3** ✅ | New toasts are built as `aria-live="polite"` `role="status"` so SR users hear connection/mic errors. | Resilience + a11y in one. | S | new toast host |
| **A2** ✅ | Status dot now carries a `title` (Connecting…/Connected/Connection lost) instead of color-only. | Don't convey state by color alone. | S | `setConnStatus` |
| **A5** ✅ | **Low-contrast help text — lifted to AA.** `--text3` raised `#8a7e72 → #988b7c`; now clears WCAG AA (4.5:1) on **every** surface — worst case **4.57:1** on `--parchment-light`, 5.67:1 on `--bg`. (The audit's "~3.5:1 on `--bg`" was off; the real failure was 3.84:1 on the lighter surfaces.) | Readability for everyone, esp. low-vision. | S | `:root` `--text3` |

---

## Tier 5 — Code health / dead code

| # | Item | Why it matters | Effort | Where |
|---|------|----------------|--------|-------|
| **B5** ✅ | **`escapeHtml()` is defined twice** — once ~4553 and again in the SRS block (~6343). Same script scope; the later declaration wins. Harmless today but confusing and a footgun if the two ever diverge. | Delete the duplicate. | S | 4553 & ~6343 |
| **B6** ✅ | **`addTranscript` same-role concatenation collided with annotation rewrites.** On split tutor turns, `lastBubble.innerHTML += escapeHtml(text)` appended after the JP path had already rewritten the bubble with ruby/breakdown HTML, and that path re-read `bbl.innerHTML` to `.replace()` words — double-annotation / malformed markup on multi-chunk turns. | Fixed: bubbles carry canonical raw text in `data-raw`; the JP path builds from `escapeHtml(data-raw)` and sets `innerHTML` once (idempotent). | M | `addTranscript`; JP path |
| **C1** | The first `<script type="module">` (Firebase) and the main `<script>` don't share a strict mode or any module boundary; ~2900 lines of globals in one IIFE-less script. | Long-term maintainability only; not worth churning the diff now. | L | whole main script |

---

## Remaining (not yet merged)

Rounds 1–3 shipped Tier 0 + the resilience set (R1–R4), security (S1/S2/S4), accessibility (A1–A5),
the perf cleanup (P3), and the render/UX lane (B5, B6, U2, U7). What's left:

1. **P1 (drop double PCM buffer)** — in flight this round (perf lane); matters on long/mobile sessions.
2. **P2 (batch idle annotation calls)** — by-design, low priority; only worth it if quota burn bites.
3. **S3 (Firestore rules)** — **out of frontend lane; flag for George** — confirm `users/{uid}` is owner-only.
4. **C1 (module/strict-mode boundary)** — long-term maintainability only; not worth churning the diff now.
