# Polish audit — SPEAK loop (alpha)

Judged on the REAL rendered experience (not green tests), both form factors:
**390×844 (mobile)** + **1280×860 (desktop)**. Drove a **real Gemini Live connect**
(fake mic, Sherloque's capped key) to judge the actual in-session UI + a real debrief,
not just pre-connect. 0 console errors on every screen; both form factors connected.

Shots: `/tmp/claude-1000/-home-sherloque-wt-tutor-alpha/dc479b49-338a-4424-bd44-ef0d255bbd20/scratchpad/polish-shots/`
Harness: `…/scratchpad/polish-live.mjs` (live) + `…/polish-walk.mjs` (static states).

## Two false alarms I falsified before reporting (scientist pass)
- **"Begin button is invisible/missing"** → FALSE. `.btn-primary { animation: fadeUp 0.7s ease 0.35s both }`
  holds it at `opacity:0` for 0.35s, full at ~1.05s. My 300ms screenshots caught it pre-fade.
  After a 1300ms settle it's a prominent amber CTA (`mobile-20-ready-settled.png`). Real finding = **sluggish CTA entrance** (#3 below).
- **"Debrief bleeds through the ready screen"** (`mobile-25-debrief-real.png`) → SYNTHETIC artifact.
  My run force-called `endSession()` after a flaky fake-mic connect, leaving TWO screens `.active`,
  which stack (they're `flex:1` siblings). Not reachable in normal flow. Root cause still worth a cheap
  hardening — see Obs A.

---

## P0 — the void at the heart of a voice app (rubric #1, #3)

**1. Live session canvas is an empty black void — BOTH form factors.**
The core screen shows ~90% empty black with only a bottom control bar. No "Listening…" state, no
waveform/level meter, no tutor name/presence, no first-turn prompt — nothing until a transcript turn
arrives. On desktop it's a full-bleed black rectangle (Case Board sidebar disappears too).
Shots: `mobile-23-live-greeting.png`, `desktop-23-live-greeting.png`, `mobile-21-live-connecting.png`.
→ Ambient "listening" state: tutor name + calm pulsing mic/waveform + a first-turn prompt
("Say hello to Lorenzo" / "Lorenzo will greet you…") so the canvas is never blank pre-first-turn.

**2. No "connecting" feedback; ready→session is an abrupt cut to black.**
WS opens <450ms, so there's effectively no "Connecting to Lorenzo…" state — the user jumps from the
ready screen straight into the void. No transition/motion. (rubric #1 status+reason, #4 motion)
→ Brief "Connecting to Lorenzo…" state (labeled status dot) + eased cross-fade ready→session, not a hard cut.

## P1 — motion & microcopy (rubric #4, #5)

**3. Primary CTA entrance is sluggish.** BEGIN SESSION invisible ~0.35s, not fully present until ~1.05s
after the ready screen appears — the most important button is absent for ~1s. (rubric #4: feedback ≤100ms)
→ Shorten to ~250–350ms and drop/reduce the 0.35s delay for the primary CTA.

**4. Connection indicator is a tiny unlabeled dot** (top-right). Connected vs connecting only differ by a
pulse; no text. (rubric #1 legibility) → Pair the dot with a transient "Connected"/"Connecting…" label.

**5. In-session control icons read as off-brand emoji** — 📋 (cheat), 文 (cryptic), red ■ (end) — against the
refined serif/amber brand. (rubric #5 / SMELLS CHEAP: inconsistent iconography)
→ Consistent line-icon set or labeled buttons; clarify 文.

## P2 — whitespace & empty-states

**6. Ready screen has large vertical voids** above/below the centered block (both sizes). Desktop's
atmospheric library background mitigates it; mobile is bare. Shots: `mobile-20-ready-settled.png`,
`desktop-05-ready-withkey.png`. → Tighten vertical rhythm or add subtle ambient framing on mobile
(desktop bg treatment is the model).

**7. Empty/short debrief = cold monospace line, no CTA.** "No conversation to review." in mono, no inline
"Start another session." Shot: `mobile-25-debrief-real.png`. (rubric #1 status+reason+ONE cta; #5 warmth)
→ Warm Watson-voice copy + one CTA ("Nothing to review yet — let's have a quick conversation first." [Begin a session]).

## Observations (not confirmed bugs)

- **Obs A — screen hardening:** screen containers (`.ready/.session/.review/.setup`) set **no opaque
  background**; mutual exclusion is display-toggle only. Any double-active state (or a future cross-fade)
  composites. A 1-line `background: var(--bg)` backstop per screen hardens it cheaply. Low risk in normal flow.
- **Obs B — keep this:** the "Couldn't connect — check your API key and internet connection, then try
  again. [Try again]" error card is GOOD adult microcopy (solution-oriented, #5). Only its placement
  (overlaps the tab bar) needs a nudge — that's delta's chrome area.
- **Magic moment (#3):** the live screen gives no in-session sign that a correction/card is being captured.
  Front-loading "first correction → first card" is product work beyond CSS — flag as the big lever, not a CSS fix.
