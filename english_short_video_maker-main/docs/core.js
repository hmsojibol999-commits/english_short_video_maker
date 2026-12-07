/* WordClip Studio - core logic (no DOM). Loaded by index.html, tested in Node. */
(function (root) {
  'use strict';

  /* ---------- geometry: must mirror engine/geometry.py + engine/config.py ---------- */
  const VIDEO = { W: 1080, H: 1920 };
  const CARD = { X: 90, Y: 350, W: 900, H: 840 };
  const SAFE = { x0: 60, x1: 940, y0: 200, y1: 1540 };
  const KB_END = 1.08;

  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const coverScale = (iw, ih) => Math.max(CARD.W / iw, CARD.H / ih);
  const needsUpscale = (iw, ih, zoom = 1) => coverScale(iw, ih) * zoom > 1 + 1e-9;

  function baseBox(iw, ih, off = [0.5, 0.5]) {
    const s = coverScale(iw, ih);
    const bw = CARD.W / s, bh = CARD.H / s;
    const x0 = (iw - bw) * clamp(off[0], 0, 1);
    const y0 = (ih - bh) * clamp(off[1], 0, 1);
    return [x0, y0, x0 + bw, y0 + bh];
  }
  /* card fractions (0..1) -> image fractions */
  function viewToImage(iw, ih, off, px, py) {
    const [x0, y0, x1, y1] = baseBox(iw, ih, off);
    return [clamp((x0 + px * (x1 - x0)) / iw, 0, 1), clamp((y0 + py * (y1 - y0)) / ih, 0, 1)];
  }
  /* image fractions -> card fractions (may fall outside 0..1 if cropped away) */
  function imageToView(iw, ih, off, fx, fy) {
    const [x0, y0, x1, y1] = baseBox(iw, ih, off);
    return [(fx * iw - x0) / (x1 - x0), (fy * ih - y0) / (y1 - y0)];
  }
  const round3 = (v) => Math.round(v * 1000) / 1000;

  /* ---------- ids / repo ---------- */
  function newSessionId(now = new Date(), rnd = Math.random) {
    const p = (n, l = 2) => String(n).padStart(l, '0');
    const d = `${now.getUTCFullYear()}${p(now.getUTCMonth() + 1)}${p(now.getUTCDate())}`;
    const t = `${p(now.getUTCHours())}${p(now.getUTCMinutes())}${p(now.getUTCSeconds())}`;
    const r = Math.floor(rnd() * 36 ** 4).toString(36).padStart(4, '0');
    return `${d}-${t}-${r}`;
  }
  const SID_RE = /^[A-Za-z0-9_-]{6,48}$/;

  /* github pages: https://owner.github.io/repo/ -> owner/repo */
  function detectRepo(loc) {
    const m = /^([a-z0-9-]+)\.github\.io$/i.exec(loc.hostname || '');
    if (!m) return '';
    const seg = (loc.pathname || '/').split('/').filter(Boolean)[0];
    return seg ? `${m[1]}/${seg}` : `${m[1]}/${m[1]}.github.io`;
  }

  
  /* ---------- Short Mode Selection (v2) ---------- */
  // images (optional): { <item id>: { photoId } | { upload } } for the image modes only
  function buildShortSelection({ sid, theme = 'auto', mode, ids, skipped = [], images = null, script = null }) {
    const out = { v: 2, sid, theme, mode, ids };
    if (images && Object.keys(images).length) {
      out.img = {};
      Object.keys(images).forEach((id) => {
        const im = images[id];
        out.img[id] = im.upload ? { u: im.upload } : { p: im.photoId };
      });
    }
    if (skipped.length) out.x = skipped.slice(0, 30);
    if (script) out.script = script;
    return JSON.stringify(out);
  }

  /* ---------- custom short-mode scripts (text only) ---------- */
  const SCRIPT_SCHEMA = {
    grammar_quiz: {
      fields: 'id, level, question, options (exactly 3 strings), correct_index (0, 1 or 2), rule, example',
      example: { id: 'grammar_a1_present_001', level: 'A1', question: 'She _____ a book now.',
        options: ['read', 'is reading', 'reads'], correct_index: 1,
        rule: 'Use the present continuous for actions happening now.', example: 'She is reading a book now.' },
    },
    fix_mistake: {
      fields: 'id, level, wrong, correct, reason, example',
      example: { id: 'fix_a1_third_person_001', level: 'A1', wrong: 'He go to school.',
        correct: 'He goes to school.', reason: 'Use -s with he, she and it in the present simple.',
        example: 'She works at a bank.' },
    },
    phrasal_verbs: {
      fields: 'id, level, verb, particle, meaning, examples (exactly 2 strings)',
      example: { id: 'phrasal_a2_give_up_001', level: 'A2', verb: 'give', particle: 'up',
        meaning: 'to stop trying', examples: ['Do not give up.', 'He gave up smoking.'] },
    },
    prepositions: {
      fields: 'id, level, preposition, meaning, example, image_query',
      example: { id: 'preposition_a1_on_001', level: 'A1', preposition: 'on',
        meaning: 'touching the top surface of something', example: 'The book is on the table.',
        image_query: 'a book on a table' },
    },
    dialogue: {
      fields: 'id, level, scenario, location, turns (at least 2 objects with speaker and text), key_phrase',
      example: { id: 'dialogue_a1_cafe_001', level: 'A1', scenario: 'Ordering at a cafe', location: 'cafe',
        turns: [{ speaker: 'Customer', text: 'Can I have a cup of tea, please?' },
          { speaker: 'Staff', text: 'Of course. Anything else?' }], key_phrase: 'Can I have ... please?' },
    },
  };
  const OPTIONAL_SCRIPT_FIELDS = ['explain', 'tip', 'common_mistake', 'contrast'];
  const SCRIPT_LEVELS = ['A1', 'A2', 'B1'];
  const SCRIPT_MODE_FIELDS = {
    grammar_quiz: ['question', 'rule', 'example'], fix_mistake: ['wrong', 'correct', 'reason', 'example'],
    phrasal_verbs: ['verb', 'particle', 'meaning'], prepositions: ['preposition', 'meaning', 'example', 'image_query'],
    dialogue: ['scenario', 'key_phrase'],
  };
  function buildScriptPrompt(mode, count, level = 'mixed') {
    const spec = SCRIPT_SCHEMA[mode];
    if (!spec) return '';
    const n = Math.max(1, Math.min(10, Number(count) || 3));
    const target = String(level || 'mixed').toUpperCase();
    const levelRule = target === 'MIXED' ? 'Use a balanced mix of A1, A2 and B1.' : `Set every item's level to ${target}.`;
    const sample = JSON.stringify({ items: [spec.example] }, null, 2);
    return [
      'Write an English short-video script for WordClip Studio.',
      `Mode: ${mode}. Return exactly ${n} items in a JSON object with this shape: {"items": [...]}.`,
      levelRule,
      `Each item must use these required fields: ${spec.fields}.`,
      `Optional fields: ${OPTIONAL_SCRIPT_FIELDS.join(', ')}. Omit them when not needed.`,
      'Rules: ASCII characters only; use natural, accurate, concise English; do not include Bengali or emoji;',
      'do not include animation, layout, subtitle, audio, sound or rendering instructions; do not add Markdown fences;',
      'use a unique lowercase id containing only a-z, 0-9 and underscores; level must be A1, A2 or B1;',
      'follow the item schema exactly and provide only JSON. For dialogue, use at least two turns.',
      'One valid example:', sample,
      'Now produce the complete script with exactly the requested number of items.',
    ].join('\n');
  }
  function validateCustomScript(mode, source, expectedCount) {
    const errors = [];
    const spec = SCRIPT_SCHEMA[mode];
    if (!spec) return { ok: false, errors: ['এই learning mode-এ custom script ব্যবহার করা যাবে না।'], items: [] };
    let data;
    if (typeof source === 'string' && source.length > 512000) {
      return { ok: false, errors: ['Script file সর্বোচ্চ ৫০০ KB হতে পারবে।'], items: [] };
    }
    try { data = typeof source === 'string' ? JSON.parse(source) : source; }
    catch (e) { return { ok: false, errors: ['JSON ফরম্যাট ঠিক নেই। কমা, উদ্ধৃতি চিহ্ন ও বন্ধনী পরীক্ষা করুন।'], items: [] }; }
    if (!data || typeof data !== 'object' || Array.isArray(data) || !Array.isArray(data.items)) {
      return { ok: false, errors: ['ফাইলের মূল অংশে items নামের একটি array থাকতে হবে।'], items: [] };
    }
    const items = data.items;
    const count = Math.max(1, Math.min(10, Number(expectedCount) || 3));
    if (items.length !== count) errors.push(`ঠিক ${count}টি item দিন। এখন আছে ${items.length}টি।`);
    const seen = new Set();
    const ascii = (v) => {
      if (typeof v === 'string') return /^[\x00-\x7F]*$/.test(v);
      if (Array.isArray(v)) return v.every(ascii);
      if (v && typeof v === 'object') return Object.keys(v).every((k) => ascii(k) && ascii(v[k]));
      return true;
    };
    if (data.mode !== undefined && data.mode !== mode) errors.push('JSON-এর mode নির্বাচিত learning mode-এর সঙ্গে মিলছে না।');
    if (!ascii(data)) errors.push('সব script text ASCII English হতে হবে; বাংলা অক্ষর বা emoji সরান।');
    items.forEach((it, ix) => {
      const prefix = `Item ${ix + 1}: `;
      if (!it || typeof it !== 'object' || Array.isArray(it)) { errors.push(prefix + 'প্রতিটি item object হতে হবে।'); return; }
      if (typeof it.id !== 'string' || !/^[a-z0-9_]+$/.test(it.id)) errors.push(prefix + 'id ছোট হাতের a-z, 0-9 ও underscore দিয়ে লিখুন।');
      else if (seen.has(it.id)) errors.push(prefix + 'id একাধিকবার ব্যবহার করা যাবে না।');
      else seen.add(it.id);
      if (!SCRIPT_LEVELS.includes(it.level)) errors.push(prefix + 'level অবশ্যই A1, A2 বা B1 হতে হবে।');
      const required = SCRIPT_MODE_FIELDS[mode];
      required.forEach((key) => {
        const v = it[key];
        if (typeof v !== 'string' || !v.trim()) errors.push(prefix + `${key} ফিল্ডটি লিখুন।`);
      });
      OPTIONAL_SCRIPT_FIELDS.forEach((key) => {
        if (it[key] !== undefined && (typeof it[key] !== 'string' || !it[key].trim())) errors.push(prefix + `${key} ফিল্ডটি ফাঁকা রাখা যাবে না।`);
      });
      if (mode === 'grammar_quiz') {
        if (!Array.isArray(it.options) || it.options.length !== 3 || !it.options.every((x) => typeof x === 'string' && x.trim())) errors.push(prefix + 'options-এ ঠিক ৩টি উত্তর দিন।');
        if (![0, 1, 2].includes(it.correct_index)) errors.push(prefix + 'correct_index অবশ্যই 0, 1 বা 2 হবে।');
      } else if (mode === 'phrasal_verbs') {
        if (!Array.isArray(it.examples) || it.examples.length !== 2 || !it.examples.every((x) => typeof x === 'string' && x.trim())) errors.push(prefix + 'examples-এ ঠিক ২টি বাক্য দিন।');
      } else if (mode === 'dialogue') {
        if (!Array.isArray(it.turns) || it.turns.length < 2 || !it.turns.every((t) => t && typeof t.speaker === 'string' && t.speaker.trim() && typeof t.text === 'string' && t.text.trim())) errors.push(prefix + 'turns-এ speaker ও text-সহ অন্তত ২টি সংলাপ দিন।');
      }
      if (!ascii(it)) errors.push(prefix + 'সব script text ASCII English হতে হবে; বাংলা অক্ষর বা emoji সরান।');
    });
    return { ok: errors.length === 0, errors, items };
  }

  /* ---------- selection sent to build.yml ---------- */
  function buildSelection({ sid, theme = 'auto', words, skipped = [] }) {
    const w = words.map((x) => {
      const o = { w: x.word };
      if (x.pick.upload) o.u = x.pick.upload; else o.p = x.pick.photoId;
      if (x.pick.focus) o.f = [round3(x.pick.focus[0]), round3(x.pick.focus[1])];   // no f = no arrow
      const off = x.pick.offset || [0.5, 0.5];
      if (Math.abs(off[0] - 0.5) > 1e-3 || Math.abs(off[1] - 0.5) > 1e-3) o.o = [round3(off[0]), round3(off[1])];
      return o;
    });
    const out = { v: 1, sid, theme, w };
    if (skipped.length) out.x = skipped.slice(0, 30);
    return JSON.stringify(out);
  }

  /* ---------- Bengali messages ---------- */
  const ERROR_MESSAGES = {
    groq_no_key: ['AI-এর চাবি (Cloudflare) নেই বা ভুল।', 'Settings → Secrets-এ CLOUDFLARE_API_TOKEN ও CLOUDFLARE_ACCOUNT_ID ঠিক করে আবার চেষ্টা করুন।'],
    groq_rate_limit: ['AI-এর ফ্রি সীমা আপাতত শেষ।', 'কয়েক মিনিট পরে আবার চেষ্টা করুন।'],
    groq_model_missing: ['মডেল পাওয়া যায়নি।', 'Settings থেকে “Setup পরীক্ষা” চালান, তালিকা দেখে Variables-এ মডেলের নাম ঠিক করুন।'],
    groq_terms: ['AI মডেলের শর্ত এখনো মানা হয়নি।', 'ভিডিও তবুও হবে, তবে edge-tts ভয়েসে।'],
    groq_bad_response: ['AI ঠিক উত্তর দেয়নি।', 'আবার Prepare চাপুন। শব্দ তখন আমাদের বাছাই করা তালিকা থেকে আসবে।'],
    pixabay_no_key: ['Pixabay key নেই বা ভুল।', 'Settings → Secrets-এ PIXABAY_API_KEY ঠিক করুন।'],
    pixabay_rate_limit: ['Pixabay সীমা শেষ।', 'প্রায় এক মিনিট পরে আবার চেষ্টা করুন।'],
    pixabay_empty: ['যথেষ্ট ভালো ছবি পাওয়া যায়নি।', 'আবার Prepare চাপুন (একই ক্যাটাগরিতেই চলবে, প্রতিবার নতুন শব্দ আসে)।'],
    bank_empty: ['এই মোড/লেভেলে যথেষ্ট নতুন item নেই।', 'অন্য level নির্বাচন করুন অথবা অন্য learning mode নিন। ব্যবহৃত item আবার দেখানো হবে না।'],
    selection_bad: ['বাছাই করা তথ্যে ভুল আছে।', 'পাতা রিফ্রেশ করে আবার বাছাই করুন।'],
    image_missing: ['ছবি নামানো যায়নি।', 'অন্য ছবি বাছুন অথবা “নিজের ছবি” দিন।'],
    image_low_res: ['ছবির মান খুব কম।', 'বড় মাপের অন্য ছবি বাছুন।'],
    image_mismatch: ['বাছা ছবি শব্দের সঙ্গে মিলছে না (নিচের বিবরণ দেখুন)।', 'ওই শব্দের অন্য ছবি বাছুন, না মিললে “বাদ দিন” চাপুন।'],
    tts_failed: ['ভয়েস তৈরি হয়নি (সব ভয়েস ইঞ্জিন ব্যর্থ)।', 'কিছুক্ষণ পরে আবার Build করুন।'],
    render_failed: ['ভিডিও রেন্ডার ব্যর্থ হয়েছে।', 'Actions লগ দেখুন (নিচের লিঙ্ক), তারপর আবার চেষ্টা করুন।'],
    quality_gate_failed: ['ভিডিওর মান-পরীক্ষায় আটকে গেছে।', 'Actions লগ দেখুন (নিচের লিঙ্ক)। ছবি বা শব্দ বদলে আবার Build করুন।'],
    state_branch_failed: ['state ব্রাঞ্চে লেখা যায়নি।', 'Token-এ Contents: Read and write আছে কি দেখুন, আর একসঙ্গে দুটো কাজ চালাবেন না।'],
    release_failed: ['Release তৈরি হয়নি।', 'Repo Settings → Actions → General → Workflow permissions-এ “Read and write” দিন।'],
    unknown: ['অজানা সমস্যা হয়েছে।', 'Actions লগ দেখুন (নিচের লিঙ্ক)।'],
  };
  function mapError(code) { return ERROR_MESSAGES[code] || ERROR_MESSAGES.unknown; }

  function httpMessage(status) {
    if (status === 401) return ['Token ভুল বা মেয়াদ শেষ।', 'Settings-এ নতুন token বসান।'];
    if (status === 403) return ['Token-এর অনুমতি কম।', 'Token-এ Actions ও Contents (Read and write) অনুমতি দিন।'];
    if (status === 404) return ['Repo বা ফাইল পাওয়া যায়নি।', 'Settings-এ repo-এর নাম (owner/repo) দেখুন; token অবশ্যই এই repo-র জন্য হতে হবে।'];
    if (status === 409 || status === 422) return ['GitHub কাজটি নিতে পারেনি।', 'একটু পরে আবার চেষ্টা করুন।'];
    return ['GitHub-এর সঙ্গে যোগাযোগ হয়নি।', 'ইন্টারনেট দেখে আবার চেষ্টা করুন।'];
  }

  /* ---------- base64 helpers ---------- */
  function decodeB64Utf8(b64) {
    const bin = atob(b64.replace(/\s/g, ''));
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder('utf-8').decode(bytes);
  }

  /* ---------- GitHub API client ---------- */
  class GHError extends Error {
    constructor(status, message, body) { super(message); this.status = status; this.body = body; }
  }

  class GitHub {
    constructor({ token, repo, fetchFn, branch }) {
      this.token = token; this.repo = repo; this.f = fetchFn || (typeof fetch !== 'undefined' ? fetch.bind(root) : null);
      this.branch = branch || ''; this.base = 'https://api.github.com';
    }
    async req(path, opts = {}) {
      const headers = { Accept: 'application/vnd.github+json', Authorization: `Bearer ${this.token}` };
      if (opts.body) headers['Content-Type'] = 'application/json';
      let res;
      try {
        res = await this.f(this.base + path, { method: opts.method || 'GET', headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
      } catch (e) { throw new GHError(0, 'network', String(e)); }
      if (res.status === 204) return null;
      let data = null;
      try { data = await res.json(); } catch (e) { /* empty */ }
      if (!res.ok) throw new GHError(res.status, (data && data.message) || `HTTP ${res.status}`, data);
      return data;
    }
    async defaultBranch() {
      if (this.branch) return this.branch;
      const r = await this.req(`/repos/${this.repo}`);
      this.branch = r.default_branch || 'main';
      return this.branch;
    }
    async lastRunId(file) {
      const r = await this.req(`/repos/${this.repo}/actions/workflows/${file}/runs?event=workflow_dispatch&per_page=5`);
      return (r.workflow_runs || []).reduce((m, x) => Math.max(m, x.id), 0);
    }
    /* dispatch and return the new run (found by id > lastRunId and matching title) */
    async dispatch(file, inputs = {}, titleHas = '', { tries = 45, waitMs = 2000, sleep } = {}) {
      const sl = sleep || ((ms) => new Promise((r) => setTimeout(r, ms)));
      const ref = await this.defaultBranch();
      const before = await this.lastRunId(file);
      await this.req(`/repos/${this.repo}/actions/workflows/${file}/dispatches`, { method: 'POST', body: { ref, inputs } });
      for (let i = 0; i < tries; i++) {
        await sl(waitMs);
        const r = await this.req(`/repos/${this.repo}/actions/workflows/${file}/runs?event=workflow_dispatch&per_page=10`);
        const fresh = (r.workflow_runs || []).filter((x) => x.id > before).sort((a, b) => a.id - b.id);
        let hit = fresh.find((x) => !titleHas || (x.display_title || x.name || '').includes(titleHas));
        if (!hit && i >= 10 && fresh.length) hit = fresh[0];   // title not shown yet: take the new run anyway
        if (hit) return hit;
      }
      throw new GHError(0, 'run-not-found', 'The workflow was dispatched but no run appeared');
    }
    async getRun(id) { return this.req(`/repos/${this.repo}/actions/runs/${id}`); }
    async waitRun(id, onTick, { intervalMs = 4000, timeoutMs = 45 * 60 * 1000, sleep } = {}) {
      const sl = sleep || ((ms) => new Promise((r) => setTimeout(r, ms)));
      const t0 = Date.now();
      for (;;) {
        const run = await this.getRun(id);
        if (onTick) onTick(run, Date.now() - t0);
        if (run.status === 'completed') return run;
        if (Date.now() - t0 > timeoutMs) throw new GHError(0, 'timeout', 'run took too long');
        await sl(intervalMs);
      }
    }
    async readState(path) {
      try {
        const r = await this.req(`/repos/${this.repo}/contents/${path}?ref=state&_=${Date.now()}`);
        if (Array.isArray(r)) return r;
        return decodeB64Utf8(r.content || '');
      } catch (e) { if (e.status === 404) return null; throw e; }
    }
    async readStateJson(path) {
      const t = await this.readState(path);
      if (t == null) return null;
      return Array.isArray(t) ? t : JSON.parse(t);
    }
    async putState(path, base64, message, tries = 3) {
      let last;
      for (let i = 0; i < tries; i++) {
        try {
          return await this.req(`/repos/${this.repo}/contents/${path}`, { method: 'PUT', body: { message, content: base64, branch: 'state' } });
        } catch (e) { last = e; if (e.status !== 409 && e.status !== 422) throw e; await new Promise((r) => setTimeout(r, 800 * (i + 1))); }
      }
      throw last;
    }
    async releaseByTag(tag) { return this.req(`/repos/${this.repo}/releases/tags/${encodeURIComponent(tag)}`); }
    async checkToken() {
      const out = [];
      const step = async (label, fn, hint) => {
        try { await fn(); out.push({ label, ok: true }); }
        catch (e) { out.push({ label, ok: false, hint: hint || httpMessage(e.status || 0).join(' '), status: e.status }); }
      };
      await step('Repo খোঁজা', () => this.req(`/repos/${this.repo}`));
      await step('Actions (workflow তালিকা)', () => this.req(`/repos/${this.repo}/actions/workflows`),
        'Token-এ Actions: Read and write অনুমতি দিন।');
      await step('Contents (ফাইল পড়া)', () => this.req(`/repos/${this.repo}/contents/`),
        'Token-এ Contents: Read and write অনুমতি দিন।');
      return out;
    }
  }

  const api = { VIDEO, CARD, SAFE, KB_END, clamp, coverScale, needsUpscale, baseBox, viewToImage, imageToView,
    newSessionId, SID_RE, detectRepo, buildSelection,
    buildShortSelection, buildScriptPrompt, validateCustomScript, ERROR_MESSAGES, mapError, httpMessage, decodeB64Utf8,
    GitHub, GHError, round3 };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.WC = api;
})(typeof window !== 'undefined' ? window : globalThis);
