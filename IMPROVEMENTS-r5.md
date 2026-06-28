# Watson Tutor — Round-5 Improvement Backlog

A **fresh** audit opening areas the R1–R4 backlog (`IMPROVEMENTS.md`) never covered: the **CEFR lesson
engine**, the **annotation copilot's** robustness, **PWA/offline** (`sw.js` + `manifest.json`),
**mobile/responsive**, **UI-chrome i18n**, and a **re-check of gamification parity**. Ranked by
ROI = (impact × likelihood) ÷ effort. Effort: **S** ≈ <30 min, **M** ≈ 1–3 h, **L** ≈ half-day+.

Line numbers are approximate (the file shifts as edits land; ~7050 lines as of this round). The voice
session is **sacred** — nothing here adds network calls or heavy work *during* a live conversation.

> **✅ SHIPPED this round** are the 4 quick-wins committed on `tutor-r5-audit` (annotation resilience ×4
> + sw.js cache hygiene). Everything else is **proposed**, not yet built. Severities are honest — several
> high-ranked items are *architectural* (the "adaptive CEFR engine" is adaptive in name only right now).

---

## Tier A — Headline correctness (high impact, the marquee feature is broken)

| # | Item | Why it matters | Effort | Where |
|---|------|----------------|--------|-------|
| **L1** | **The CEFR ladder is inert — every user is frozen at Newcomer / Unit 1 forever.** `buildLessonPrompt` picks the lesson via `getUserLevel()` → `lp.currentLevel` and `getUserUnit()` → `lp.currentUnit`. Both fields are **only ever written once, at profile init** (`currentLevel:'newcomer'`, `currentUnit:0`); grep confirms **zero** other assignments and **no** progression function of any name (`advanceLevel`/`levelUp`/`nextUnit` — none exist). So the 8×4=32-topic curriculum collapses to a single cell (A1, greetings) for *all* users regardless of skill or session count. | The "adaptive CEFR lesson engine" is the product's headline. In practice the injected lesson topic / target vocab / can-do goal never advances — only the live tutor's conversational adaptation carries the difficulty. Verified by direct grep, not inference. | **M** | `getUserLevel` 4113; `getUserUnit` 4120; consumed 4146–4149; init 6450–6451 |
| **L2** | **Assessment writes to a dead key — the first-3-session level test changes nothing.** `generateReview` parses `ASSESSED_LEVEL:` and calls `setLangLevel()` → `localStorage['watson_level_'+lang]` using a **different vocabulary** (`beginner\|intermediate\|heritage\|advanced`) than the curriculum's 8 keys. That value is read back only into `getSettings().level`, which **nothing consumes** (`grep settings.level` = 0 hits). So the tutor is told to spend 3–4 exchanges assessing the user, emits a level, the app stores it — and the lesson engine never looks at it. | The whole "first-session level assessment" system (a real Gemini cost every early session) is wired to nowhere. Fixing L1+L2 together is the single biggest quality win available. | **M** | parse 5091–5099; `setLangLevel`/`getLangLevel` 4269–4274; unused `settings.level` 4256 |
| **L3** | **The native-language picker is mostly cosmetic — explanations come back in English regardless.** `getNativeLang()` is called in exactly 3 places: its definition, the learn-list filter (so you can't "learn" your own language), and the onboarding gate. It is **never** passed to `buildLessonPrompt`, `analyzeAndAnnotate`, `generateReview`, or `enrichSrsCards`. The annotation prompts hardcode `meaning (English)` for most languages; two say "the student's native language" but never name *which*. So a 中文/한국어/العربية speaker who picks their language still gets **English** card glosses, English tutor explanations, and an English UI. | The onboarding's first question ("What language do you speak?") implies the app speaks back to you in it. It doesn't. Threading the chosen native language into the annotation/review/lesson prompts is a high-leverage M (no UI-translation table needed). | **M** | `getNativeLang` 4396; only uses 4431, 7001; annotation prompts 5680–5707; filter 4437 |

---

## Tier B — Robustness & UX (medium value)

| # | Item | Why it matters | Effort | Where |
|---|------|----------------|--------|-------|
| **A1** ✅ | **Annotation JSON parsing was fragile — multi-line fenced responses silently lost.** The fence-stripper kept only the first line of a ```json block; `responseMimeType` was never set (despite the doc calling it "JSON mode"). **Shipped:** add `responseMimeType:'application/json'`, multi-line-safe fence strip, `!response.ok` guard, isolated parse with warn-and-skip. | gemini-2.5-flash frequently pretty-prints fenced JSON → the old code truncated it → `JSON.parse` threw → annotation vanished with no trace. | **S** | `analyzeAndAnnotate` ~5715–5728 |
| **A2** ✅ | **`drainAnnotationQueue` could wedge permanently.** `annotationRunning` was set true and cleared only after the loop, no try/finally — one throw and annotations die for the rest of the session. **Shipped:** try/finally always releases the lock. | Silent, session-long loss of the live-copilot feature; very hard to diagnose. | **S** | `drainAnnotationQueue` ~4925 |
| **A3** ✅ | **`addCheatWord` / cheat-sheet load were unguarded.** `localStorage.setItem` could throw `QuotaExceededError` → scary generic toast; `JSON.parse` of saved words could throw on corrupt data → broke session start. **Shipped:** both try/caught (keep in-memory / start fresh + warn). | Long-running PWA installs and corrupted storage both degrade gracefully now. | **S** | `addCheatWord` ~5630; load ~4969 |
| **B1** | **Annotation queue can starve during a busy conversation.** `requestIdleCallback(..., {timeout:3000})` — during rapid back-and-forth, idle never arrives, so each queued turn waits up to 3 s; the queue grows and annotations lag well behind the audio. | The copilot is meant to be *live*. Consider a shorter timeout, or flush the queue on end-of-turn / when playback goes idle. | **M** | drain ~4933 |
| **B2** | **`watson_cheat_{lang}` grows unbounded.** `addCheatWord` dedups but never caps the array; a heavy user can approach the ~5–10 MB localStorage quota (now caught — A3 — but capacity is still lost). | Cap to e.g. newest 500 words/lang (keeps SRS card-building intact, since cards are built from this). | **S/M** | `addCheatWord` ~5627 |
| **B3** | **Maxed-out users hit a silent unit clamp.** `Math.min(unitIdx, units.length-1)` (4149) caps a finished learner to the last unit forever with no "you've completed the ladder" signal. (Mostly moot until L1 is fixed, but it's the same code path.) | Once progression works, the end-state needs a graceful "ladder complete" UX. | **S** | 4149 |

---

## Tier C — Polish / low-risk (low value)

| # | Item | Why it matters | Effort | Where |
|---|------|----------------|--------|-------|
| **C1** ✅ | **sw.js cached error responses.** Network-first handler cached every same-origin response incl. 404/5xx/non-GET → a stale error page could be served offline. **Shipped:** gate on `method==='GET' && response.ok`. | Avoids offline-cache poisoning. | **S** | `sw.js` fetch handler |
| **C2** | **manifest has no `maskable` icon.** Android adaptive icons letterbox the "any"-purpose PNG. Adding `"purpose":"any maskable"` risks clipping the current art (not padded for the safe zone) — needs a properly-padded 512 first. | Cosmetic install polish. | **S** (needs art) | `manifest.json` icons |
| **C3** | **`theme_color` mismatch.** manifest `theme_color:#c8943e` (brass) vs the in-page `<meta name="theme-color" content="#131110">` (dark). PWA title bar vs address bar disagree. Pick one (the dark matches the app shell). | Minor visual inconsistency on installed PWA. | **S** | `manifest.json` 10; index.html `<meta>` 12 |
| **C4** | **`orientation:"portrait"` locks installed PWA.** The app has a real desktop/tablet layout (`@media (min-width:900px)`), so a portrait lock on an installed tablet/desktop PWA is wrong. Consider `"any"`. | Tablet/desktop install ergonomics. | **S** | `manifest.json` 11 |
| **C5** | **JA can't do offline furigana.** `sw.js` APP_SHELL caches `kuroshiro-worker.js` but **not** `kuroshiro.min.js`, `kuroshiro-analyzer-kuromoji.min.js`, `jdict.json`, or `dict/*` — so the local JA path can't init offline. (Voice needs network anyway, so this is "JA annotation after one online visit", not full offline.) | Niche; full JA offline is ~14 MB of dict to precache. | **M** | `sw.js` APP_SHELL 3–14 |
| **C6** | **Annotation falls back to Spanish rules for unknown langs silently.** `langPrompts[lang] \|\| langPrompts.spanish` (5709) — if a future language is added to `LANGS` but not to the prompt table, a learner gets Spanish analysis rules with no warning. | Defensive; add a `console.warn` on the fallback. | **S** | 5709 |
| **C7** | **DRY nit:** `localStorage.setItem('watson_cheat_japanese', …)` hardcodes the key inside an `if (selectedLang==='japanese')` block instead of `'watson_cheat_'+selectedLang`. Functionally correct, refactor hazard. | Cleanliness only. | **S** | 4973 |
| **C8** | **Firebase sync doesn't validate `currentLevel`.** `pullFromFirebase` writes `watson_learning_profile` verbatim; a corrupt `currentLevel` would make `CURRICULUM[level]` undefined (handled — empty curriculum, no crash). | Low; add a schema guard if/when L1 lands. | **S** | 107; 4148 |

---

## Verified FINE this round (audited, no action needed)

- **Gamification parity (r4 claim holds).** All **8** languages have full 6-tier `RANKS` ladders (48 entries); `getRankForLang` can't return null in practice (LANGS/RANKS share keys) and callers null-check anyway. The **Elementary** ending fires once per language for all 8 (flag `watson_elementary_shown_{lang}`). Achievements all use `.unlocked` consistently (the old `.achieved` bug is gone) and reference only fields that exist. **Brand-new user** (0 sessions/words) renders ranks/achievements/streaks with no NaN/undefined/divide-by-zero (`getSessionStats` returns null, every consumer guards it).
- **Streak day-boundary logic** is **UTC-consistent** (`toISOString().slice(0,10)` + a `Set` to dedupe same-day). No off-by-one; contiguous/gap/same-day scenarios all correct. (Caveat: UTC, not local — a user near the dateline may find the boundary unintuitive. Design choice, not a bug.)
- **Mobile / responsive holds.** Verified live (headless Chromium) at 1280 / 390 / 360 px: **no horizontal overflow, 0 console errors** at any width. Breakpoints at 900/600/375 px are thorough — 44 px tap targets, hover→active swap for touch, Case Board slide-in drawer + backdrop, safe-area `env()` insets for standalone, paintings hidden on phone.
- **PWA basics are sound.** `manifest.json` is installable (192+512 "any" icons, valid `start_url`/`scope`/`display`). `sw.js` is **network-first** for the app shell → **no stale-build trap** (online users always get fresh `index.html`); versioned `CACHE_NAME` with activate-time cleanup of old caches. iOS standalone detection + `navigator.storage.persist()` are both present.
- **Annotation JA path** has no double-annotation (`selectedLang!=='japanese' || !kuroshiroReady` gate is correct) and `requestIdleCallback` already has a `setTimeout(200)` Safari fallback.

## Needs Sherloque / other lanes
- **L1+L2 (lesson progression)** and **L3 (native-language threading)** are core-engine changes — flagged for watson to schedule, not a safe drive-by.
- No findings landed in **alpha** (card-audio / `/tts`) or **bravo** (SRS scheduler/enrichment) regions; `enrichSrsCards` already sets `responseMimeType` correctly (6651), so the JSON-robustness class of bug doesn't recur there.
</content>
</invoke>
