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
  function buildShortSelection({ sid, theme = 'auto', mode, ids, skipped = [], images = null, script = '' }) {
    const out = { v: 2, sid, theme, mode, ids };
    if (script) out.script = script;
    if (images && Object.keys(images).length) {
      out.img = {};
      Object.keys(images).forEach((id) => {
        const im = images[id];
        out.img[id] = im.upload ? { u: im.upload } : { p: im.photoId };
      });
    }
    if (skipped.length) out.x = skipped.slice(0, 30);
    return JSON.stringify(out);
  }

  /* ---------- custom scripts (mirrors SCRIPT_SCHEMA in engine/short_mode_bank.py) ---------- */
  // number = max length of one string; [min, max, length] = list
  const SCRIPT_SCHEMA = {
    grammar_quiz: { question: 90, options: [3, 3, 30], rule: 120, example: 90 },
    fix_mistake: { wrong: 90, correct: 90, reason: 120, example: 90 },
    phrasal_verbs: { verb: 16, particle: 16, meaning: 100, examples: [2, 2, 80] },
    prepositions: { preposition: 20, meaning: 100, example: 90, image_query: 100 },
    dialogue: { scenario: 70, key_phrase: 60, turns: [2, 6, 90] },
  };
  const OPTIONAL_FIELDS = ['explain', 'tip', 'common_mistake', 'contrast', 'memory_trick', 'hook'];
  const SCRIPT_EXAMPLES = {
    grammar_quiz: { question: 'She _____ to school every day.', options: ['go', 'goes', 'going'], correct_index: 1, rule: 'Use -s or -es with he, she, and it.', example: 'He goes to work by bus.' },
    fix_mistake: { wrong: 'She are happy.', correct: 'She is happy.', reason: "Use 'is' with he, she, and it.", example: 'He is ready.' },
    phrasal_verbs: { verb: 'give', particle: 'up', meaning: 'to stop trying', examples: ["Don't give up.", 'He gave up smoking.'] },
    prepositions: { preposition: 'under', meaning: 'below something', example: 'The cat is under the table.', image_query: 'cat under a table' },
    dialogue: { scenario: 'Buying a coffee', key_phrase: 'Can I get ... ?', turns: [{ speaker: 'Barista', text: 'Hi, what can I get you?' }, { speaker: 'Customer', text: 'Can I get a latte, please?' }] },
  };

  const LEVEL_GUIDE = {
    A1: 'beginner: very common words, present simple, sentences of 4-8 words',
    A2: 'elementary: everyday situations, simple past and future, sentences of 5-10 words',
    B1: 'intermediate: natural daily and work English, some complex sentences, up to 14 words',
  };
  const MODE_GUIDE = {
    grammar_quiz: ['Test one clear grammar point per item.', 'Wrong options must be mistakes learners really make, and clearly wrong.', 'Do not always put the correct option in the same position.', '"rule" explains why the answer is right; "example" is a NEW sentence using the same rule.'],
    fix_mistake: ['"wrong" has exactly one realistic learner mistake; "correct" changes only that.', '"reason" says why, in simple words; "example" is a NEW correct sentence.'],
    phrasal_verbs: ['Choose common, useful phrasal verbs with one main meaning per item.', 'The two examples must sound like real life and use the verb naturally.'],
    prepositions: ['The meaning and example must be easy to picture.', '"image_query" describes a simple photo that clearly shows the preposition.'],
    dialogue: ['A short, realistic conversation between two people, 4 turns is best.', 'Each turn is short and natural, as people really speak.', '"key_phrase" is a reusable phrase from the dialogue.'],
  };

  function scriptPrompt(mode, count = 3, level = 'A2') {
    const schema = SCRIPT_SCHEMA[mode];
    const rules = Object.keys(schema).map((k) => (Array.isArray(schema[k])
      ? `- ${k}: ${schema[k][0] === schema[k][1] ? schema[k][0] : schema[k][0] + '-' + schema[k][1]} entries, each at most ${schema[k][2]} characters${k === 'turns' ? ' of "text", plus "speaker" (at most 16)' : ''}`
      : `- ${k}: at most ${schema[k]} characters`));
    if (mode === 'grammar_quiz') rules.push('- correct_index: 0, 1 or 2 (0 = first option)', '- question: mark the gap with _____');
    const example = { mode, items: [Object.assign({ id: 'custom_1', level }, SCRIPT_EXAMPLES[mode], { tip: 'One short, practical tip.' })] };
    return [
      'You are an award-winning English teacher AND a short-video scriptwriter (TikTok, Reels, Shorts). Your learners are Bangladeshi and other non-native adults who want English they can use at work, in shops, on the phone and with friends.',
      `Write exactly ${count} original lesson item(s). Mode: ${mode}. Level: CEFR ${level} (${LEVEL_GUIDE[level] || ''}).`,
      '', 'Make it good:',
      ...MODE_GUIDE[mode].map((x) => '- ' + x),
      '- Each item teaches something different and useful in daily life. Use real situations (office, bus, market, phone call, restaurant, family) and natural names, never textbook-boring sentences.',
      '- Make the learner feel something: a small surprise, a "now I get it" moment, a common embarrassing mistake, or a tiny story inside one sentence.',
      '- Add "tip" to EVERY item: one practical rule of thumb or memory hook that the learner can reuse tomorrow.',
      '- Add "memory_trick" when a picture, rhyme-free comparison or short story makes it stick (for example how to remember the difference). Skip it if it would be forced.',
      '- Add "common_mistake" when learners really get this wrong (say what they wrongly say and what is right), e.g. "Many learners say \'I am agree\'. Say \'I agree\'."',
      '- On the FIRST item only, add "hook": a curious or playful opening line, at most 48 characters, that makes people keep watching (for example "Do you make this mistake?"). Never reveal the answer in it.',
      '- Wrong options in quizzes must be tempting, the kind a real learner would choose; vary which letter is correct across items.',
      '- Examples must be different from the question and must sound like something a person would really say out loud.',
      '- Everything is read aloud by a voice, so keep it short, clear and natural.',
      '', 'Fields (shorter than the limit is better):', ...rules,
      '- id: custom_1, custom_2, ... ; level: "' + level + '"',
      `- optional, at most 160 characters each: ${OPTIONAL_FIELDS.join(', ')}. Each extra field adds about 8 seconds of voice, so use "tip" every time and the others only when they truly help (a video of 3 items should stay under about 2 minutes).`,
      '', 'Strict rules:',
      '- Plain ASCII English only: straight quotes, no emoji, no other languages.',
      '- Correct, family-friendly English. Exactly one right answer where there is a choice.',
      '- Text only: do not describe animations, sounds, layouts or subtitles.',
      '- Before replying, check every answer, spelling, character limit and the JSON itself.',
      '', 'How to reply (important):',
      '- Reply with ONE code block that starts with ```json so that I get a copy button.',
      '- Write nothing before or after the code block.',
      '- Do not put a backslash before [ ] or _ characters.',
      '', 'Use exactly this shape (the item below only shows the format, do not repeat it):',
      '```json', JSON.stringify(example, null, 1), '```',
    ].join('\n');
  }

  const toAscii = (v) => String(v).replace(/[\u2018\u2019]/g, "'").replace(/[\u201C\u201D]/g, '"')
    .replace(/[\u2013\u2014]/g, '-').replace(/\u2026/g, '...').replace(/\u00A0/g, ' ');

  /* -> { ok, items, errors } ; errors are Bengali */
  function validateScript(mode, text) {
    const fail = (...errors) => ({ ok: false, items: [], errors });
    const schema = SCRIPT_SCHEMA[mode];
    if (!schema) return fail('এই মোডে নিজের স্ক্রিপ্ট দেওয়া যায় না।');
    // chat apps often escape markdown characters when copying: \[ \] \_ (never valid JSON)
    const raw = String(text || '').replace(/(\\\\)|\\(?=[\[\]{}()_*#`~>+\-.!])/g, '$1').trim();
    if (!raw) return fail('স্ক্রিপ্ট খালি। আগে JSON পেস্ট করুন বা ফাইল দিন।');
    if (raw.length > 30000) return fail('স্ক্রিপ্ট অনেক বড়।');
    // keep only the code block if the AI wrote a sentence around it
    const fence = raw.match(/```[a-z]*\s*([\s\S]*?)(```|$)/i);
    const body = (fence ? fence[1] : raw).trim();
    let data;
    try { data = JSON.parse(body); } catch (first) {
      // second try: curly quotes as JSON quotes, trailing commas, text around the braces
      let fixed = body.replace(/[“”]/g, '"').replace(/,(\s*[}\]])/g, '$1');
      const a = fixed.search(/[{[]/), z = Math.max(fixed.lastIndexOf('}'), fixed.lastIndexOf(']'));
      if (a >= 0 && z > a) fixed = fixed.slice(a, z + 1);
      try { data = JSON.parse(fixed); } catch (e) { return fail('JSON ঠিক নেই। AI-কে বলুন কপি বাটনসহ কোড ব্লকে দিতে, তারপর সেই বাটনে কপি করুন। (' + first.message + ')'); }
    }
    if (data && !Array.isArray(data)) {
      if (data.mode && data.mode !== mode) return fail(`স্ক্রিপ্টটি অন্য মোডের (${data.mode})। উপরে সঠিক মোড বাছুন।`);
      data = data.items;
    }
    if (!Array.isArray(data) || !data.length || data.length > 10) return fail('"items" তালিকায় ১ থেকে ১০টি item থাকতে হবে।');
    const errors = [], ids = new Set();
    const items = data.map((entry, i) => {
      const where = `item ${i + 1}`;
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) { errors.push(`${where}: এটি { } অবজেক্ট হতে হবে।`); return null; }
      const out = { id: entry.id || `custom_${i + 1}`, level: String(entry.level || 'A2').toUpperCase() };
      if (typeof out.id !== 'string' || !/^[a-z0-9_]{1,60}$/.test(out.id)) errors.push(`${where}: id-তে শুধু a-z, 0-9 ও _ চলবে।`);
      else if (ids.has(out.id)) errors.push(`${where}: একই id দুবার আছে (${out.id})।`);
      ids.add(out.id);
      if (!['A1', 'A2', 'B1'].includes(out.level)) errors.push(`${where}: level হবে A1, A2 বা B1।`);
      const str = (v, max, name) => {
        const t = typeof v === 'string' ? toAscii(v).trim() : '';
        if (!t) errors.push(`${where}: "${name}" নেই বা খালি।`);
        else if (!/^[\x20-\x7E]*$/.test(t)) errors.push(`${where}: "${name}"-এ শুধু ইংরেজি অক্ষর (ASCII) চলবে।`);
        else if (t.length > max) errors.push(`${where}: "${name}" সর্বোচ্চ ${max} অক্ষর (এখন ${t.length})।`);
        return t;
      };
      Object.keys(schema).forEach((k) => {
        const rule = schema[k], v = entry[k];
        if (!Array.isArray(rule)) { out[k] = str(v, rule, k); return; }
        const [lo, hi, max] = rule;
        if (!Array.isArray(v) || v.length < lo || v.length > hi) { errors.push(`${where}: "${k}"-তে ${lo === hi ? lo : lo + '-' + hi}টি জিনিস লাগবে।`); return; }
        out[k] = k === 'turns'
          ? v.map((t) => ({ speaker: str(t && t.speaker, 16, 'speaker'), text: str(t && t.text, max, 'text') }))
          : v.map((x) => str(x, max, k));
      });
      if (mode === 'grammar_quiz') {
        if (out.options && new Set(out.options.map((x) => x.toLowerCase())).size !== out.options.length) errors.push(`${where}: options-এ একই উত্তর দুবার আছে।`);
        if (![0, 1, 2].includes(entry.correct_index)) errors.push(`${where}: correct_index হবে 0, 1 বা 2।`);
        out.correct_index = entry.correct_index;
      }
      OPTIONAL_FIELDS.forEach((k) => { if (entry[k] != null && entry[k] !== '') out[k] = str(entry[k], 160, k); });
      return out;
    });
    return errors.length ? fail(...errors.slice(0, 8)) : { ok: true, items, errors: [] };
  }

  const utf8B64 = (s) => (typeof Buffer !== 'undefined' ? Buffer.from(s, 'utf8').toString('base64')
    : btoa(unescape(encodeURIComponent(s))));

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
    buildShortSelection, SCRIPT_SCHEMA, scriptPrompt, validateScript, utf8B64, ERROR_MESSAGES, mapError, httpMessage, decodeB64Utf8,
    GitHub, GHError, round3 };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.WC = api;
})(typeof window !== 'undefined' ? window : globalThis);
