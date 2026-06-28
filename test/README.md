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

## What is intentionally NOT covered

This suite runs in CI/headless with **no secrets and no hardware**. The
following are out of scope by design — covering them would require a real
Gemini API key and/or a microphone, which can't live in CI:

- **Live voice conversation** — the Gemini Live WebSocket (`BidiGenerateContent`),
  mic capture (`AudioWorklet`), and audio playback. No key, no mic, no test.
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

## Files

- `serve-and-test.mjs` — the harness (server boot + Playwright + assertions).
- `../run-tests.sh` — convenience wrapper (runs from repo root).

The other files in `test/` (`mock_ankiconnect.py`, `*_synthetic.md`,
`cards_spanish_enriched.json`) belong to the **legacy** `make_cards.py` pipeline,
not to this suite.
