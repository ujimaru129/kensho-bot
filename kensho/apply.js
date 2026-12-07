// 自動応募：応募ページを開き、フォームを解析して入力・送信する。
// 個人情報は LLM に送らない。LLM には {{SEI}} などのプレースホルダで対応付けだけさせ、
// 値の置換はこのプロセス内で行う。
//
// 使い方: node apply.js '<target JSON>' [--dry-run]
//   target = {url, organizer, title, prizes, note}
// 出力: 標準出力に結果 JSON 1行
const { chromium } = require('playwright');

const DRY = process.argv.includes('--dry-run');
const target = JSON.parse(process.argv[2]);
const MODEL = process.env.KENSHO_APPLY_MODEL || 'gemini-3.5-flash';
const MAX_STEPS = 12;

// ---------- プロフィール（環境変数） ----------
const env = (k, d = '') => (process.env[k] || d).trim();
const DUMMY = {
  KENSHO_SEI: '山田', KENSHO_MEI: '花子', KENSHO_SEI_KANA: 'ヤマダ', KENSHO_MEI_KANA: 'ハナコ',
  KENSHO_EMAIL: 'test@example.com', KENSHO_TEL: '090-0000-0000', KENSHO_ZIP: '100-0001',
  KENSHO_PREF: '東京都', KENSHO_CITY: '千代田区', KENSHO_ADDR1: '千代田1-1', KENSHO_ADDR2: '',
  KENSHO_BIRTH: '1990-01-01', KENSHO_GENDER: '女性',
};
const get = (k) => (DRY && !process.env[k] ? DUMMY[k] || '' : env(k));
const kata2hira = (s) => s.replace(/[ァ-ヶ]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0x60));

function buildProfile() {
  const p = {};
  for (const k of Object.keys(DUMMY)) p[k.replace('KENSHO_', '')] = get(k);
  const zip = p.ZIP.replace(/[^0-9]/g, '');
  const tel = p.TEL.split(/[-‐ー]/);
  const telDigits = p.TEL.replace(/[^0-9]/g, '');
  const [by, bm, bd] = (p.BIRTH || '--').split('-');
  Object.assign(p, {
    NAME: `${p.SEI} ${p.MEI}`, NAME_NOSPACE: `${p.SEI}${p.MEI}`,
    NAME_KANA: `${p.SEI_KANA} ${p.MEI_KANA}`,
    SEI_HIRA: kata2hira(p.SEI_KANA), MEI_HIRA: kata2hira(p.MEI_KANA),
    NAME_HIRA: `${kata2hira(p.SEI_KANA)} ${kata2hira(p.MEI_KANA)}`,
    ZIP_NOHYPHEN: zip, ZIP1: zip.slice(0, 3), ZIP2: zip.slice(3),
    TEL_NOHYPHEN: telDigits, TEL1: tel[0] || '', TEL2: tel[1] || '', TEL3: tel[2] || '',
    ADDRESS_FULL: `${p.PREF}${p.CITY}${p.ADDR1}${p.ADDR2 ? ' ' + p.ADDR2 : ''}`,
    CITY_ADDR1: `${p.CITY}${p.ADDR1}`,
    BIRTH_Y: by, BIRTH_M: String(+bm || ''), BIRTH_D: String(+bd || ''),
    BIRTH_MM: bm, BIRTH_DD: bd, BIRTH_SLASH: (p.BIRTH || '').replace(/-/g, '/'),
    AGE: p.BIRTH ? String(Math.floor((Date.now() - new Date(p.BIRTH)) / 31557600000)) : '',
  });
  p.EMAIL_CONFIRM = p.EMAIL;
  return p;
}
const PROFILE = buildProfile();
const PLACEHOLDERS = {
  SEI: '姓（漢字）', MEI: '名（漢字）', NAME: '氏名（姓 名、空白区切り）', NAME_NOSPACE: '氏名（空白なし）',
  SEI_KANA: '姓（全角カタカナ）', MEI_KANA: '名（全角カタカナ）', NAME_KANA: '氏名カナ（空白区切り）',
  SEI_HIRA: '姓（ひらがな）', MEI_HIRA: '名（ひらがな）', NAME_HIRA: '氏名ひらがな',
  EMAIL: 'メールアドレス', EMAIL_CONFIRM: 'メールアドレス（確認用）',
  TEL: '電話番号（ハイフンあり 090-1234-5678）', TEL_NOHYPHEN: '電話番号（数字のみ）',
  TEL1: '電話番号の1つ目の区切り', TEL2: '電話番号の2つ目', TEL3: '電話番号の3つ目',
  ZIP: '郵便番号（123-4567）', ZIP_NOHYPHEN: '郵便番号（数字7桁）', ZIP1: '郵便番号上3桁', ZIP2: '郵便番号下4桁',
  PREF: '都道府県（例: 東京都）', CITY: '市区町村', ADDR1: '町名番地', ADDR2: '建物名・部屋番号',
  CITY_ADDR1: '市区町村＋番地', ADDRESS_FULL: '住所全体（都道府県から）',
  BIRTH: '生年月日 YYYY-MM-DD', BIRTH_SLASH: '生年月日 YYYY/MM/DD', BIRTH_Y: '生まれ年 西暦4桁',
  BIRTH_M: '生まれ月（1〜12）', BIRTH_D: '生まれ日（1〜31）', BIRTH_MM: '生まれ月2桁', BIRTH_DD: '生まれ日2桁',
  AGE: '年齢（数字）', GENDER: '性別（男性/女性/回答しない のいずれか）',
};

function subst(v) {
  return String(v ?? '').replace(/\{\{(\w+)\}\}/g, (_, k) => {
    if (!(k in PROFILE)) throw new Error(`unknown placeholder ${k}`);
    return PROFILE[k];
  });
}

// ---------- LLM（Claude 既定 / Gemini） ----------
const PROVIDER = process.env.KENSHO_LLM || 'claude';
const CLAUDE_MODEL = process.env.KENSHO_APPLY_CLAUDE_MODEL || 'claude-sonnet-5-5';
const USAGE = { model: PROVIDER === 'claude' ? CLAUDE_MODEL : MODEL, in: 0, out: 0, calls: 0 };

function strictSchema(node) {
  if (Array.isArray(node)) return node.map(strictSchema);
  if (node && typeof node === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(node)) out[k] = strictSchema(v);
    if (out.type === 'object' && out.properties) {
      out.additionalProperties = false;
      out.required = Object.keys(out.properties);
    }
    return out;
  }
  return node;
}

let _client;
async function claude(prompt, schema) {
  const Anthropic = require('@anthropic-ai/sdk');
  _client ??= new Anthropic({
    apiKey: process.env.ANTHROPIC_API_KEY || process.env.GEO_ANTHROPIC_API_KEY, maxRetries: 4,
  });
  const params = {
    model: CLAUDE_MODEL,
    max_tokens: 8000,
    output_config: { effort: process.env.KENSHO_APPLY_EFFORT || 'medium', format: { type: 'json_schema', schema: strictSchema(schema) } },
    messages: [{ role: 'user', content: prompt }],
  };
  // Haiku 以外は拒否時に自動で別モデルへ切り替える（server-side fallback）
  const r = CLAUDE_MODEL.includes('haiku')
    ? await _client.messages.create(params)
    : await _client.beta.messages.create({ ...params, betas: ['server-side-fallback-2026-07-01'], fallbacks: 'default' });
  USAGE.calls++; USAGE.in += r.usage.input_tokens; USAGE.out += r.usage.output_tokens;
  if (r.stop_reason === 'refusal') throw new Error('refused');
  const text = r.content.find((b) => b.type === 'text')?.text || '';
  return JSON.parse(text);
}

async function gemini(prompt, schema) {
  const url = `https://generativelanguage.googleapis.com/v1beta/models/${MODEL}:generateContent`;
  for (let i = 0; i < 3; i++) {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'x-goog-api-key': process.env.GEMINI_API_KEY || 'dummy', 'Content-Type': 'application/json' },
      body: JSON.stringify({
        contents: [{ parts: [{ text: prompt }] }],
        generationConfig: { responseMimeType: 'application/json', responseSchema: schema },
      }),
    });
    if (r.ok) {
      const d = await r.json();
      const u = d.usageMetadata || {};
      USAGE.calls++; USAGE.in += u.promptTokenCount || 0;
      USAGE.out += (u.candidatesTokenCount || 0) + (u.thoughtsTokenCount || 0);
      return JSON.parse(d.candidates[0].content.parts.map((p) => p.text || '').join(''));
    }
    await new Promise((s) => setTimeout(s, 4000 * (i + 1)));
  }
  throw new Error('gemini failed');
}

const llm = (prompt, schema) => (PROVIDER === 'claude' ? claude(prompt, schema) : gemini(prompt, schema));

const PLAN_SCHEMA = {
  type: 'object',
  properties: {
    page_type: { type: 'string', enum: ['campaign_page', 'form', 'confirm', 'complete', 'error', 'login_required', 'closed', 'not_applicable'] },
    reason: { type: 'string', description: '判断理由（40字以内、個人情報を含めない）' },
    actions: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          op: { type: 'string', enum: ['fill', 'select', 'check', 'uncheck', 'click'] },
          value: { type: 'string' },
        },
        required: ['id', 'op'],
      },
    },
    next_click_id: { type: 'string', description: '最後に押すボタン/リンクの id。なければ空' },
  },
  required: ['page_type', 'reason', 'actions', 'next_click_id'],
};

// ---------- ページ解析 ----------
const CAPTCHA_FRAME_RE = /hcaptcha\.com|challenges\.cloudflare\.com|recaptcha\/api2\/(anchor\?(?!.*size=invisible)|bframe)/i;
const FORM_LINK_RE = /forms\.gle|docs\.google\.com\/forms|questant|enquete|\/form|form\.|entry|apply|oubo|toukou|regist|smp\.ne\.jp|webcas|form-mailer|formrun|form\.run|qualtrics|hsforms/i;

function snapFrame(frame, startN) {
  return frame.evaluate((startN) => {
    // 開いているシャドウDOMの中も含めて探す
    const deepAll = (sel) => {
      const out = []; const roots = [document];
      while (roots.length) {
        const r = roots.shift();
        out.push(...r.querySelectorAll(sel));
        for (const el of r.querySelectorAll('*')) if (el.shadowRoot) roots.push(el.shadowRoot);
      }
      return out;
    };
    const vis = (el) => {
      const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
      return (r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none') ||
        (el.type === 'checkbox' || el.type === 'radio'); // 装飾で隠された選択肢も対象
    };
    const labelOf = (el) => {
      let t = '';
      if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = l.innerText; }
      if (!t) { const l = el.closest('label'); if (l) t = l.innerText; }
      if (!t) t = el.getAttribute('aria-label') || '';
      // 表形式（th/td, dt/dd）や「見出しdiv + 入力div」の見出しを拾う
      if (!t) {
        let a = el.parentElement;
        for (let i = 0; a && i < 3 && !t; i++, a = a.parentElement) {
          const head = a.previousElementSibling;
          const ht = head ? (head.innerText || '').replace(/\s+/g, ' ').trim() : '';
          if (ht && ht.length <= 40 && !head.querySelector('input, select, textarea')) t = ht;
        }
      }
      // 近傍の見出しテキスト（表形式フォーム用）
      let ctx = '';
      const row = el.closest('[role=listitem], tr, dl, .form-group, .field, fieldset, li');
      if (row) ctx = row.innerText;
      // 近い div が小さすぎる場合は、設問文を含む程度まで親をたどる
      if (!row || ctx.replace(/\s+/g, '').length < 4) {
        let a = el.parentElement;
        for (let i = 0; a && i < 6; i++, a = a.parentElement) {
          const tx = (a.innerText || '').replace(/\s+/g, ' ').trim();
          if (tx.length >= 6) { ctx = tx; break; }
        }
      }
      ctx = (ctx || '').replace(/\s+/g, ' ').trim().slice(0, 120);
      if (!t) { const lb = el.getAttribute('aria-labelledby'); if (lb) t = lb.split(/\s+/).map((i) => document.getElementById(i)?.innerText || '').join(' '); }
      return { label: t.replace(/\s+/g, ' ').trim().slice(0, 80), ctx };
    };
    let n = startN; const fields = [], buttons = [];
    const sel = 'input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=image]):not([type=reset]), select, textarea, [role=radio], [role=checkbox]';
    for (const el of deepAll(sel)) {
      if (!vis(el)) continue;
      const id = 'f' + (n++); el.setAttribute('data-kb', id);
      const type = el.tagName === 'SELECT' ? 'select' : el.tagName === 'TEXTAREA' ? 'textarea'
        : el.getAttribute('role') || el.type || 'text';
      const f = { id, type, name: el.name || '', ...labelOf(el), placeholder: el.placeholder || '',
        required: el.required || el.getAttribute('aria-required') === 'true', value: (el.value || '').slice(0, 40) };
      if (type === 'select') f.options = [...el.options].slice(0, 80).map((o) => o.text.trim());
      if (type === 'checkbox' || type === 'radio') f.checked = el.checked;
      if (el.getAttribute('role')) f.checked = el.getAttribute('aria-checked') === 'true';
      if (type === 'password') f.password = true;
      fields.push(f);
    }
    const bsel = 'button, input[type=submit], input[type=button], input[type=image], a, [role=button]';
    for (const el of deepAll(bsel)) {
      const isSubmit = el.matches('input[type=submit], input[type=image], button[type=submit], form button:not([type])');
      if ((!vis(el) && !isSubmit) || el.hasAttribute('data-kb')) continue;
      const text = (el.innerText || el.value || el.alt || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
      const isLink = el.tagName === 'A' || el.getAttribute('role') === 'button' && !el.matches('button');
      if (isLink && !/応募|送信|確認|次へ|進む|エントリー|参加|回答|同意|submit|entry|apply|next|confirm|チャレンジ|はじめる|開始|form|enq|quiz|クイズ|アンケート/i.test(text + (el.href || ''))) continue;
      if (!text && !isLink && !el.matches('input[type=image]')) continue;
      const id = 'b' + (n++); el.setAttribute('data-kb', id);
      buttons.push({ id, text: text.slice(0, 40), href: (el.href || '').slice(0, 120) });
      if (buttons.length > 60) break;
    }
    const html = document.documentElement.innerHTML;
    const captcha = /g-recaptcha|recaptcha\/api|hcaptcha|challenges\.cloudflare\.com\/turnstile|captcha/i.test(html)
      && deepAll('iframe[src*=recaptcha], iframe[src*=hcaptcha], iframe[src*=turnstile], .g-recaptcha, .h-captcha, .cf-turnstile, [class*=captcha] input, img[src*=captcha]').length > 0;
    const formLinks = [...document.querySelectorAll('a[href]')].map((a) => a.href)
      .filter((h) => /^https?:/.test(h) && h.split('#')[0] !== location.href.split('#')[0]);
    return { url: location.href, title: document.title, text: (document.body ? document.body.innerText : '').replace(/\n{2,}/g, '\n').slice(0, 5000), fields, buttons, captcha, formLinks, n };
  }, startN);
}

// メインページ＋埋め込み枠（iframe）をまとめて1つのスナップショットにする
async function snapshot(page) {
  const main = await snapFrame(page.mainFrame(), 0);
  let n = main.n; let captcha = main.captcha;
  for (const f of page.frames()) {
    if (f === page.mainFrame()) continue;
    if (CAPTCHA_FRAME_RE.test(f.url())) { captcha = true; continue; }
    if (!/^https?:/.test(f.url())) continue;
    const sub = await snapFrame(f, n).catch(() => null);
    if (!sub || (!sub.fields.length && !sub.buttons.length)) continue;
    n = sub.n; captcha = captcha || sub.captcha;
    main.fields.push(...sub.fields); main.buttons.push(...sub.buttons);
    main.text += '\n[埋め込みフォーム]\n' + sub.text.slice(0, 2000);
  }
  main.captcha = captcha;
  main.formLinks = [...new Set(main.formLinks.filter((h) => FORM_LINK_RE.test(h)))].slice(0, 5);
  return main;
}

function planPrompt(snap, step) {
  return `あなたは懸賞の応募フォームを操作するアシスタントです。今日は${new Date().toISOString().slice(0, 10)}。
対象キャンペーン: ${target.organizer} / ${target.title} / 賞品: ${target.prizes}
ステップ${step}。現在のページを判定し、次に行う操作を返してください。

page_type:
- campaign_page: キャンペーン告知ページ。応募フォームへ進むボタン/リンクを next_click_id に。
- form: 入力フォーム。actions で全ての必須項目（と応募に必要な項目）を埋め、確認/送信/次へボタンを必ず next_click_id に入れる。
- confirm: 入力内容の確認画面。送信/応募ボタンを next_click_id に。
- complete: 応募完了（「応募を受け付けました」「ありがとうございました」等）。
- error: 入力エラーが表示されている（エラー内容を reason に）。フォームが再表示されていれば form として修正操作を返してよい。
- login_required: ログイン・会員登録・パスワードが必要。
- closed: 受付終了。
- not_applicable: 購入・レシート・クレジットカード・マイナンバー・SNS連携が必要、または応募フォームが見つからない。

value が不要な操作（click/check/uncheck）は空文字にする。
個人情報の入力は必ず次のプレースホルダのみを value に使い、実際の値を作らないこと（連結可: "{{SEI}} {{MEI}}"）:
${Object.entries(PLACEHOLDERS).map(([k, v]) => `{{${k}}}: ${v}`).join('\n')}
- select は選択肢の表示テキストをそのまま value に（都道府県なら "{{PREF}}"、生年月日なら "{{BIRTH_Y}}" 等も可）。
- 性別の選択肢は {{GENDER}} を基準に最も近い選択肢テキストを value に入れる（例: "女性"）。
- アンケート・クイズ・自由記述は、ページ内容から妥当な回答を日本語で作成（自由記述は30〜80字の自然な感想）。
- 「規約・個人情報の取扱いに同意」の必須チェックは check。メルマガ購読など任意の配信希望は uncheck。
- 希望賞品の選択がある場合は最も価値が高いものを選ぶ。
- 上記プレースホルダで表せない個人情報（職業、家族構成など）は一般的で無難な選択肢を選ぶ。

URL: ${snap.url}
タイトル: ${snap.title}
--- 入力項目 ---
${JSON.stringify(snap.fields)}
--- ボタン ---
${JSON.stringify(snap.buttons)}
--- ページ本文（抜粋） ---
${snap.text}`;
}

// 装飾で隠されたチェックボックス・ラジオ：通常の check → ラベルをクリック → JSで状態を設定、の順に試す
async function setChecked(loc, on) {
  try { await (on ? loc.check({ force: true, timeout: 3000 }) : loc.uncheck({ force: true, timeout: 3000 })); return; } catch {}
  const clicked = await loc.evaluate((el, on) => {
    if (el.checked === on) return true;
    const lab = (el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`)) || el.closest('label');
    if (lab) { lab.click(); if (el.checked === on) return true; }
    el.checked = on;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    el.dispatchEvent(new Event('click', { bubbles: true }));
    return el.checked === on;
  }, on);
  if (!clicked) throw new Error('checkbox state not set');
}

async function act(page, a) {
  let loc = page.locator(`[data-kb="${a.id}"]`).first();
  if (!(await loc.count())) {
    for (const f of page.frames()) {
      const l = f.locator(`[data-kb="${a.id}"]`).first();
      if (await l.count().catch(() => 0)) { loc = l; break; }
    }
  }
  const v = subst(a.value);
  switch (a.op) {
    case 'fill': await loc.fill(v, { timeout: 5000 }); break;
    case 'select': {
      try { await loc.selectOption({ label: v }, { timeout: 3000 }); }
      catch {
        const opts = await loc.evaluate((el) => [...el.options].map((o) => o.text.trim()));
        const hit = opts.find((o) => o.includes(v) || v.includes(o) && o.length > 0)
          || opts.find((o) => o.replace(/[^0-9]/g, '') === v.replace(/[^0-9]/g, '') && v.match(/\d/));
        if (!hit) throw new Error(`option not found for ${a.id}`);
        await loc.selectOption({ label: hit });
      }
      break;
    }
    case 'check': case 'uncheck': {
      const role = await loc.getAttribute('role', { timeout: 5000 });
      if (role) { const c = (await loc.getAttribute('aria-checked')) === 'true'; if (c !== (a.op === 'check')) await loc.click(); }
      else await setChecked(loc, a.op === 'check');
      break;
    }
    case 'click': {
      const t = await loc.getAttribute('type', { timeout: 5000 });
      if (t === 'radio' || t === 'checkbox') await setChecked(loc, true);
      else await loc.click({ timeout: 5000 }).catch(() => loc.click({ force: true, timeout: 5000 }));
      break;
    }
  }
}

async function main() {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({
    locale: 'ja-JP', timezoneId: 'Asia/Tokyo', viewport: { width: 1280, height: 1800 },
    userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
  });
  const page = await ctx.newPage();
  const log = [];
  let submitted = false;
  let lastSig = '', repeats = 0, followedLink = false;
  const done = (status, detail) => ({ status, detail, steps: log, final_url: page.url(), usage: USAGE });
  try {
    const resp = await page.goto(target.url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    if (resp && resp.status() >= 400) return done('not_applicable', `HTTP ${resp.status()}（事前チェック）`);
    for (let step = 1; step <= MAX_STEPS; step++) {
      await page.waitForLoadState('networkidle', { timeout: 8000 }).catch(() => {});
      // 新しいタブで開いた場合はそちらへ
      const pages = ctx.pages(); const cur = pages[pages.length - 1];
      if (cur !== page) { await cur.bringToFront(); }
      const p = cur;
      const snap = await snapshot(p);
      if (snap.fields.some((f) => f.password)) return done('login_required', 'パスワード欄あり');
      if (snap.captcha && snap.fields.length) return done('captcha', 'CAPTCHAあり');
      if (step === 1 && !snap.fields.length && snap.text.length < 400
          && /access denied|forbidden|ページが見つかりません|not found|アクセスが拒否|お探しのページ/i.test(snap.title + snap.text))
        return done('not_applicable', 'アクセス拒否・ページなし（事前チェック）');
      if (snap.fields.length && snap.fields.some((f) => /ログイン|login|パスワード|password/i.test(f.label + f.name + f.placeholder))
          && snap.fields.length <= 4)
        return done('login_required', 'ログインフォーム（事前チェック）');
      if (process.env.KENSHO_SNAPSHOT_ONLY) { console.error(JSON.stringify({ ...snap, text: snap.text.slice(0, 1500) }, null, 1)); return done('debug', 'snapshot only'); }
      const ids = new Set([...snap.fields.map((f) => f.id), ...snap.buttons.map((b) => b.id)]);
      let plan = await llm(planPrompt(snap, step), PLAN_SCHEMA);
      const bad = (pl) => (pl.next_click_id && !ids.has(pl.next_click_id)) || pl.actions.some((a) => !ids.has(a.id));
      if (bad(plan)) {
        plan = await llm(planPrompt(snap, step) + `\n\n注意: id は上の一覧にある値（f0, b12 など）だけを使うこと。前回の回答 ${JSON.stringify({ next: plan.next_click_id, ids: plan.actions.map((a) => a.id) })} には一覧にない id が含まれていた。`, PLAN_SCHEMA);
        if (bad(plan)) {
          plan.actions = plan.actions.filter((a) => ids.has(a.id));
          if (plan.next_click_id && !ids.has(plan.next_click_id)) plan.next_click_id = '';
        }
      }
      log.push({ step, url: snap.url, page_type: plan.page_type, reason: plan.reason, n_actions: plan.actions.length });
      if (plan.page_type === 'complete') return submitted ? done('success', plan.reason) : done('unverified', '送信前から完了表示（応募済みか確認が必要）');
      if (['login_required', 'closed', 'not_applicable'].includes(plan.page_type)) return done(plan.page_type, plan.reason);
      if (plan.page_type === 'error' && !plan.actions.length) return done('error', plan.reason);
      for (const a of plan.actions) {
        try { await act(p, a); } catch (e) { log.push({ step, warn: `${a.op} ${a.id}: ${e.message.slice(0, 80)}` }); }
      }
      if (!plan.next_click_id && ['form', 'confirm', 'error'].includes(plan.page_type)) {
        const cands = snap.buttons.filter((b) => !b.href && /送信|確認|次へ|応募|回答|進む|submit|next|confirm/i.test(b.text) && !/ログイン|login|戻る|検索|クリア|リセット/i.test(b.text));
        if (cands.length === 1) { plan.next_click_id = cands[0].id; log.push({ step, auto_click: cands[0].text }); }
      }
      if (!plan.next_click_id && !snap.fields.length && snap.formLinks.length && !followedLink) {
        followedLink = true;
        log.push({ step, follow: snap.formLinks[0] });
        await p.goto(snap.formLinks[0], { waitUntil: 'domcontentloaded', timeout: 30000 }).catch(() => {});
        continue;
      }
      if (!plan.next_click_id) return done('error', `次に押すボタンが見つからない（${plan.page_type}: ${(plan.reason || '').slice(0, 120)}）`);
      const btn = snap.buttons.find((b) => b.id === plan.next_click_id);
      const submitting = plan.page_type === 'form' || plan.page_type === 'confirm' || plan.page_type === 'error'
        || plan.actions.some((a) => a.op !== 'click')
        || (btn && /送信|応募する|応募確定|submit/i.test(btn.text) && !btn.href);
      if (DRY && submitting) {
        await p.screenshot({ path: (process.env.KENSHO_SHOT_DIR || '/tmp') + '/' + (target.organizer || 'x').replace(/[\\/\s]/g, '_').slice(0, 30) + '.png', fullPage: true }).catch(() => {});
        return done('dry_run_ready', `${plan.page_type} で送信直前まで到達`);
      }
      if (submitting) submitted = true;
      const before = p.url();
      await Promise.all([
        p.waitForLoadState('domcontentloaded', { timeout: 15000 }).catch(() => {}),
        act(p, { id: plan.next_click_id, op: 'click' }),
      ]);
      await p.waitForTimeout(2500);
      log.push({ step, clicked: plan.next_click_id, moved: p.url() !== before });
      const sig = `${before}|${btn ? btn.text : plan.next_click_id}|${snap.fields.length}|${snap.text.length}`;
      if (sig === lastSig && ++repeats >= 2) return done('error', `同じ画面から進めない（${plan.reason.slice(0, 100)}）`);
      if (sig !== lastSig) repeats = 0;
      lastSig = sig;
    }
    return done('error', 'ステップ上限');
  } catch (e) {
    return done('error', e.message.slice(0, 200));
  } finally {
    await browser.close();
  }
}

main().then((r) => process.stdout.write(JSON.stringify(r)));
